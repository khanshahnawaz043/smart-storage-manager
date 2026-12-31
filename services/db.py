import sqlite3
from contextlib import contextmanager
from typing import Any, Iterator


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT DEFAULT '',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    slot_no INTEGER UNIQUE NOT NULL,
    email TEXT UNIQUE NOT NULL,
    role TEXT NOT NULL,
    used_bytes INTEGER DEFAULT 0,
    limit_bytes INTEGER DEFAULT 0,
    encrypted_token TEXT NOT NULL,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS uploads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    mime_type TEXT DEFAULT '',
    size_bytes INTEGER NOT NULL,
    predicted_role TEXT DEFAULT '',
    chosen_role TEXT NOT NULL,
    drive_file_id TEXT DEFAULT '',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS scan_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    total_files INTEGER DEFAULT 0,
    duplicate_count INTEGER DEFAULT 0,
    large_file_count INTEGER DEFAULT 0,
    reclaimable_bytes INTEGER DEFAULT 0,
    scanned_at TEXT DEFAULT CURRENT_TIMESTAMP
);
"""


class Database:
    """Thin, parameterized SQLite data-access layer for Smart Storage Manager."""

    def __init__(self, db_path: str):
        self.db_path = db_path

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_db(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)

    # --- Users ---
    def create_or_update_user(self, name: str, email: str = "") -> dict[str, Any]:
        clean_name = (name or "User").strip() or "User"
        clean_email = (email or "").strip()
        with self.connect() as conn:
            existing = conn.execute("SELECT * FROM users ORDER BY id ASC LIMIT 1").fetchone()
            if existing:
                conn.execute(
                    "UPDATE users SET name = ?, email = ? WHERE id = ?",
                    (clean_name, clean_email, existing["id"]),
                )
                row = conn.execute("SELECT * FROM users WHERE id = ?", (existing["id"],)).fetchone()
            else:
                cur = conn.execute(
                    "INSERT INTO users (name, email) VALUES (?, ?)",
                    (clean_name, clean_email),
                )
                row = conn.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row)

    def get_user(self, user_id: int) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            return dict(row) if row else None

    # --- Accounts ---
    def next_available_slot(self, max_slots: int = 99) -> int:
        with self.connect() as conn:
            rows = conn.execute("SELECT slot_no FROM accounts ORDER BY slot_no ASC").fetchall()
            used = {r["slot_no"] for r in rows}
            for i in range(1, max_slots + 1):
                if i not in used:
                    return i
            raise RuntimeError(f"Maximum of {max_slots} connected accounts reached.")

    def upsert_account(
        self,
        *,
        user_id: int,
        slot_no: int,
        email: str,
        role: str,
        used_bytes: int,
        limit_bytes: int,
        encrypted_token: str,
    ) -> dict[str, Any]:
        with self.connect() as conn:
            existing = conn.execute(
                "SELECT * FROM accounts WHERE email = ? OR slot_no = ?",
                (email, slot_no),
            ).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE accounts
                    SET role = ?, used_bytes = ?, limit_bytes = ?,
                        encrypted_token = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (role, used_bytes, limit_bytes, encrypted_token, existing["id"]),
                )
                row = conn.execute("SELECT * FROM accounts WHERE id = ?", (existing["id"],)).fetchone()
            else:
                cur = conn.execute(
                    """
                    INSERT INTO accounts
                        (user_id, slot_no, email, role, used_bytes, limit_bytes, encrypted_token)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (user_id, slot_no, email, role, used_bytes, limit_bytes, encrypted_token),
                )
                row = conn.execute("SELECT * FROM accounts WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row)

    def list_accounts(self, user_id: int | None = None) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if user_id is not None:
                rows = conn.execute(
                    "SELECT * FROM accounts WHERE user_id = ? ORDER BY slot_no ASC",
                    (user_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM accounts ORDER BY slot_no ASC").fetchall()
            return [dict(r) for r in rows]

    def get_account_by_slot(self, slot_no: int) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE slot_no = ?", (slot_no,)).fetchone()
            return dict(row) if row else None

    def update_account_quota(
        self, account_id: int, used_bytes: int, limit_bytes: int, encrypted_token: str | None = None
    ) -> None:
        with self.connect() as conn:
            if encrypted_token is not None:
                conn.execute(
                    """
                    UPDATE accounts
                    SET used_bytes = ?, limit_bytes = ?, encrypted_token = ?,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (used_bytes, limit_bytes, encrypted_token, account_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE accounts
                    SET used_bytes = ?, limit_bytes = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (used_bytes, limit_bytes, account_id),
                )

    def delete_account_by_slot(self, slot_no: int) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM accounts WHERE slot_no = ?", (slot_no,))
            return cur.rowcount > 0

    # --- Uploads & ML Feedback ---
    def log_upload(
        self,
        *,
        account_id: int,
        filename: str,
        mime_type: str,
        size_bytes: int,
        predicted_role: str,
        chosen_role: str,
        drive_file_id: str,
    ) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO uploads
                    (account_id, filename, mime_type, size_bytes, predicted_role, chosen_role, drive_file_id)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (account_id, filename, mime_type, size_bytes, predicted_role, chosen_role, drive_file_id),
            )
            return int(cur.lastrowid)

    def get_training_samples(self) -> list[tuple[str, str]]:
        """Returns (feature_text, chosen_role) pairs from real user upload history."""
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT filename, mime_type, chosen_role FROM uploads WHERE chosen_role != ''"
            ).fetchall()
            return [(f"{r['filename']} {r['mime_type']}", r["chosen_role"]) for r in rows]

    def list_recent_uploads(self, limit: int = 10) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT u.*, a.slot_no, a.email AS account_email
                FROM uploads u
                JOIN accounts a ON a.id = u.account_id
                ORDER BY u.id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    # --- Scan Logs ---
    def log_scan(
        self,
        *,
        account_id: int,
        total_files: int,
        duplicate_count: int,
        large_file_count: int,
        reclaimable_bytes: int,
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO scan_logs
                    (account_id, total_files, duplicate_count, large_file_count, reclaimable_bytes)
                VALUES (?, ?, ?, ?, ?)
                """,
                (account_id, total_files, duplicate_count, large_file_count, reclaimable_bytes),
            )


def format_account_view(row: dict[str, Any]) -> dict[str, Any]:
    """Formats a raw DB account row into clean GB/percent values for Jinja templates."""
    used_bytes = int(row.get("used_bytes") or 0)
    limit_bytes = int(row.get("limit_bytes") or 0)
    used_gb = round(used_bytes / (1024 ** 3), 2)
    limit_gb = round(limit_bytes / (1024 ** 3), 2)
    left_gb = round(max(limit_gb - used_gb, 0.0), 2)
    percent = round((used_bytes / limit_bytes * 100) if limit_bytes > 0 else 0)
    return {
        "id": row["id"],
        "no": row["slot_no"],
        "email": row["email"],
        "role": row["role"],
        "used_bytes": used_bytes,
        "limit_bytes": limit_bytes,
        "free_bytes": max(limit_bytes - used_bytes, 0),
        "used": used_gb,
        "limit": limit_gb,
        "left": left_gb,
        "percent": percent,
        "updated_at": row.get("updated_at", ""),
    }
