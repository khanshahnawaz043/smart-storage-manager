import os
import re
from pathlib import Path
from typing import Any

import joblib
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline

# Lightweight bootstrap examples so the classifier works out-of-the-box before user uploads.
BOOTSTRAP_SAMPLES: list[tuple[str, str]] = [
    # PHOTOS ONLY
    ("vacation_goa.jpg image/jpeg", "PHOTOS ONLY"),
    ("IMG_20260412.png image/png", "PHOTOS ONLY"),
    ("family_dinner.heic image/heic", "PHOTOS ONLY"),
    ("screenshot_dashboard.webp image/webp", "PHOTOS ONLY"),
    ("portrait_raw.dng image/x-adobe-dng", "PHOTOS ONLY"),
    ("wedding_album_01.jpeg image/jpeg", "PHOTOS ONLY"),
    # VIDEOS
    ("birthday_clip.mp4 video/mp4", "VIDEOS"),
    ("drone_footage.mov video/quicktime", "VIDEOS"),
    ("movie_trailer.mkv video/x-matroska", "VIDEOS"),
    ("screen_recording.webm video/webm", "VIDEOS"),
    ("vlog_edit_final.avi video/x-msvideo", "VIDEOS"),
    ("reel_export.mp4 video/mp4", "VIDEOS"),
    # COLLEGE
    ("os_lecture_notes_unit3.pdf application/pdf", "COLLEGE"),
    ("dbms_assignment_2.docx application/vnd.openxmlformats-officedocument.wordprocessingml.document", "COLLEGE"),
    ("sem5_project_presentation.pptx application/vnd.openxmlformats-officedocument.presentationml.presentation", "COLLEGE"),
    ("compiler_lab_manual.pdf application/pdf", "COLLEGE"),
    ("exam_timetable_be.pdf application/pdf", "COLLEGE"),
    ("machine_learning_thesis.pdf application/pdf", "COLLEGE"),
    # DOCUMENTS
    ("resume_2026.pdf application/pdf", "DOCUMENTS"),
    ("bank_statement_march.pdf application/pdf", "DOCUMENTS"),
    ("electricity_bill.pdf application/pdf", "DOCUMENTS"),
    ("rental_agreement_signed.docx application/vnd.openxmlformats-officedocument.wordprocessingml.document", "DOCUMENTS"),
    ("budget_tracker.xlsx application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "DOCUMENTS"),
    ("passport_scan.pdf application/pdf", "DOCUMENTS"),
    # GAMING
    ("minecraft_world_backup.zip application/zip", "GAMING"),
    ("valorant_highlight_ace.mp4 video/mp4", "GAMING"),
    ("steam_savegame.sav application/octet-stream", "GAMING"),
    ("elden_ring_mod_pack.rar application/x-rar-compressed", "GAMING"),
    ("gta_clip_fps.mp4 video/mp4", "GAMING"),
    ("game_installer.dmg application/x-apple-diskimage", "GAMING"),
    # EXTRA
    ("archive_backup_2026.tar.gz application/gzip", "EXTRA"),
    ("misc_notes.txt text/plain", "EXTRA"),
    ("dataset_export.csv text/csv", "EXTRA"),
    ("config_dump.json application/json", "EXTRA"),
    ("old_files_bundle.zip application/zip", "EXTRA"),
    ("temp_data.bin application/octet-stream", "EXTRA"),
]

# Fast MIME-extension guardrails for obvious cases
EXTENSION_HINTS = {
    "PHOTOS ONLY": {".jpg", ".jpeg", ".png", ".heic", ".webp", ".gif", ".bmp", ".dng", ".raw"},
    "VIDEOS": {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"},
    "DOCUMENTS": {".pdf", ".doc", ".docx", ".xlsx", ".xls", ".csv", ".txt", ".rtf"},
    "GAMING": {".sav", ".rom", ".iso", ".pak"},
}

COLLEGE_KEYWORDS = re.compile(
    r"(lecture|assignment|lab|exam|sem\d|semester|syllabus|thesis|notes|project|ppt|college|university|unit\d)",
    re.IGNORECASE,
)
GAMING_KEYWORDS = re.compile(
    r"(game|gaming|steam|valorant|minecraft|gta|elden|mod|savegame|highlight|replay|twitch)",
    re.IGNORECASE,
)


def _build_pipeline() -> Pipeline:
    return Pipeline(
        [
            (
                "tfidf",
                TfidfVectorizer(
                    analyzer="char_wb",
                    ngram_range=(2, 4),
                    lowercase=True,
                    sublinear_tf=True,
                ),
            ),
            (
                "clf",
                LogisticRegression(
                    max_iter=1000,
                    alpha=0.5,
                ),
            ),
        ]
    )


def _normalize_text(filename: str, mime_type: str) -> str:
    cleaned = re.sub(r"[_\-.]+", " ", filename or "")
    return f"{cleaned} {filename or ''} {mime_type or ''}".strip().lower()


class SmartFileRouter:
    """
    Hybrid rule + scikit-learn (TF-IDF + LogisticRegression) file router.
    Recommends a role category and picks the best connected Google account.
    """

    def __init__(self, model_path: str):
        self.model_path = model_path
        self.pipeline: Pipeline | None = None
        self.load_or_train()

    def load_or_train(self, extra_samples: list[tuple[str, str]] | None = None) -> None:
        if extra_samples is None and Path(self.model_path).exists():
            try:
                self.pipeline = joblib.load(self.model_path)
                return
            except Exception:
                pass
        self.retrain(extra_samples or [])

    def retrain(self, extra_samples: list[tuple[str, str]]) -> dict[str, Any]:
        combined = list(BOOTSTRAP_SAMPLES) + list(extra_samples)
        texts = [_normalize_text(t, "") for t, _ in combined]
        labels = [lbl.upper().strip() for _, lbl in combined]
        pipeline = _build_pipeline()
        pipeline.fit(texts, labels)
        self.pipeline = pipeline
        try:
            joblib.dump(pipeline, self.model_path)
        except OSError:
            pass
        return {"samples_used": len(combined), "classes": sorted(set(labels))}

    def predict_role(self, filename: str, mime_type: str = "") -> tuple[str, float, str]:
        """Returns (predicted_role, confidence_0_to_1, reason)."""
        name = filename or ""
        ext = os.path.splitext(name.lower())[1]

        # Strong domain keyword overrides first
        if COLLEGE_KEYWORDS.search(name):
            return "COLLEGE", 0.90, "Matched college/academic keyword"
        if GAMING_KEYWORDS.search(name):
            return "GAMING", 0.88, "Matched gaming keyword"

        # ML prediction
        ml_role = "EXTRA"
        ml_conf = 0.35
        if self.pipeline is not None:
            text = _normalize_text(name, mime_type)
            probs = self.pipeline.predict_proba([text])[0]
            best_idx = int(probs.argmax())
            ml_role = str(self.pipeline.classes_[best_idx])
            ml_conf = float(probs[best_idx])

        # Gentle MIME/extension sanity check if ML confidence is low
        if ml_conf < 0.45:
            for role, exts in EXTENSION_HINTS.items():
                if ext in exts:
                    return role, 0.72, f"Matched file extension ({ext})"
            if (mime_type or "").startswith("image/"):
                return "PHOTOS ONLY", 0.75, "Matched image MIME type"
            if (mime_type or "").startswith("video/"):
                return "VIDEOS", 0.75, "Matched video MIME type"

        return ml_role, round(ml_conf, 2), "Predicted by local TF-IDF + LogisticRegression model"

    def choose_account(
        self,
        accounts: list[dict[str, Any]],
        filename: str,
        mime_type: str = "",
        file_size_bytes: int = 0,
        preferred_role: str | None = None,
    ) -> dict[str, Any]:
        """
        Picks the best connected account:
        1. Exact/partial role match with enough free space (or largest free space among matches)
        2. Fallback to the connected account with the most free space
        """
        predicted_role, confidence, reason = self.predict_role(filename, mime_type)
        target_role = (preferred_role or predicted_role).upper().strip()

        if not accounts:
            return {
                "predicted_role": predicted_role,
                "target_role": target_role,
                "confidence": confidence,
                "reason": reason,
                "account": None,
                "fallback_used": True,
            }

        def has_space(acc: dict[str, Any]) -> bool:
            free_b = int(acc.get("free_bytes", 0))
            return free_b >= file_size_bytes if file_size_bytes > 0 else free_b > 0

        # Match role (exact or substring like "PHOTOS" matching "PHOTOS ONLY")
        target_token = target_role.split()[0]
        matching = [
            a
            for a in accounts
            if a.get("role", "").upper().strip() == target_role
            or target_token in a.get("role", "").upper()
        ]
        matching_with_space = [a for a in matching if has_space(a)]

        if matching_with_space:
            chosen = max(matching_with_space, key=lambda a: a.get("free_bytes", 0))
            return {
                "predicted_role": predicted_role,
                "target_role": target_role,
                "confidence": confidence,
                "reason": reason,
                "account": chosen,
                "fallback_used": False,
            }

        # Fallback: account with the most free space
        with_space = [a for a in accounts if has_space(a)]
        pool = with_space if with_space else accounts
        chosen = max(pool, key=lambda a: a.get("free_bytes", 0))
        return {
            "predicted_role": predicted_role,
            "target_role": target_role,
            "confidence": confidence,
            "reason": f"{reason}; fallback to account with most free space",
            "account": chosen,
            "fallback_used": True,
        }
