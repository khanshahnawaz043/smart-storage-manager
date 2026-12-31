# Smart Storage Manager (SSM)

A local-first Flask web app that connects multiple Google accounts via Google OAuth 2.0 to monitor combined Google Drive storage, detect duplicate & large files, and smartly route file uploads using a lightweight **local scikit-learn classifier**.

**Live Interactive Web Demo (Privacy-Safe Sample Data):** https://khanshahnawaz043.github.io/smart-storage-manager/

> **100% Free Stack:** Python, Flask, `pywebview`, SQLite, Fernet encryption, Google Drive API v3 (free quota), and `scikit-learn` (offline TF-IDF + LogisticRegression). No paid APIs or subscriptions required.

---

## Key Features

- **Encrypted Multi-Account Storage (SQLite + Fernet):** Replaces the 4 KB browser cookie limit so you can safely connect many of your own Google accounts.
- **Hardened Google OAuth 2.0:** Least-privilege Drive scopes, CSRF `state` validation, and automatic refresh-token rotation.
- **Storage Dashboard:** Combined and per-account usage bars, live quota refresh, and one-click disconnect.
- **Scan & Analyze (Read-Only):** Scans up to 2,000 Drive files per run to find **duplicate files** (by MD5 checksum, fallback to name + size) and **large files** (`100 MB+`), showing total reclaimable space and direct Drive links.
- **Smart Upload (AI/ML Router):** Predicts the best category (`PHOTOS ONLY`, `VIDEOS`, `COLLEGE`, `DOCUMENTS`, `GAMING`, `EXTRA`) from filename + MIME type using a local `TF-IDF + LogisticRegression` model with keyword guardrails, routes to the matching account with free space (or falls back to the account with the most free space), and retrains when you override its choice.

---

## Architecture

```text
Browser UI (HTML/CSS/JS)
        │
        ▼
Flask App (app.py)
   ├── Config (.env via config.py)
   ├── TokenCipher (services/crypto.py — Fernet encryption)
   ├── Database (services/db.py — parameterized SQLite)
   ├── Drive Service (services/drive_service.py — OAuth, quota, scan, upload)
   └── SmartFileRouter (services/ml_router.py — scikit-learn + rules)
        │
        ▼
Google Drive API v3
```

---

## Project Structure

```text
SSM/
├── app.py                  # Flask application factory & routes
├── config.py               # Environment config loader & validation
├── requirements.txt        # Python dependencies (Python 3.14 / Apple Silicon compatible)
├── .env.example            # Safe template for secrets
├── .gitignore              # Blocks .env, client_secret*.json, *.db, venv/
├── services/
│   ├── crypto.py           # Fernet encrypt/decrypt helpers
│   ├── db.py               # SQLite schema & CRUD helpers
│   ├── drive_service.py    # Google OAuth, quota, MD5 scan & upload
│   └── ml_router.py        # Local scikit-learn smart upload router
├── templates/              # Jinja2 HTML templates
├── static/logo.png         # App logo
└── tests/test_ssm.py       # Automated unit & route tests
```

---

## Setup & Run (macOS / Linux)

1. **Create and activate a virtual environment:**
   ```bash
   python3 -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Create `.env` from `.env.example`:**
   ```bash
   cp .env.example .env
   ```
   Generate secure keys for `FLASK_SECRET_KEY` and `TOKEN_ENCRYPTION_KEY`:
   ```bash
   python -c "import secrets; print(secrets.token_hex(32))"
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```

3. **Add Google OAuth credentials:**
   - Create an OAuth 2.0 Client ID (Web application) in Google Cloud Console.
   - Enable **Google Drive API**.
   - Add authorized redirect URI: `http://localhost:5000/callback` (one single URI works for all 99 account slots).
   - Save the downloaded JSON as `client_secret.json` in the project root (already ignored by `.gitignore`).
   - *Free-tier note:* While the OAuth consent screen is in **Testing** mode, Google allows up to 100 test users and refresh tokens expire every **7 days**.

4. **Run the app:**
   ```bash
   python app.py
   ```
   Open `http://localhost:5000` (must use `localhost`, not `127.0.0.1`, to match the Google OAuth redirect URI).

5. **Run automated tests:**
   ```bash
   python -m unittest discover -s tests -v
   ```

---

## Security Notes

- Never commit `.env`, `client_secret*.json`, or `*.db` files.
- Keep `OAUTHLIB_INSECURE_TRANSPORT=1` **only** for local HTTP development; set it to `0` behind HTTPS in production.
- Scan is intentionally **read-only** so no Drive file is ever deleted automatically.
- Intended strictly for managing your **own existing Google accounts** in compliance with Google's Terms of Service.
