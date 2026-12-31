import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from cryptography.fernet import Fernet

from app import create_app
from services.crypto import TokenCipher
from services.db import Database
from services.ml_router import SmartFileRouter


class TestTokenCipher(unittest.TestCase):
    def test_encrypt_decrypt_roundtrip(self):
        key = Fernet.generate_key().decode()
        cipher = TokenCipher(key)
        secret = '{"token": "abc", "refresh_token": "xyz"}'
        encrypted = cipher.encrypt(secret)
        self.assertNotEqual(encrypted, secret)
        self.assertEqual(cipher.decrypt(encrypted), secret)

    def test_wrong_key_raises_value_error(self):
        c1 = TokenCipher(Fernet.generate_key().decode())
        c2 = TokenCipher(Fernet.generate_key().decode())
        token = c1.encrypt("sensitive-data")
        with self.assertRaises(ValueError):
            c2.decrypt(token)


class TestSmartFileRouter(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.model_path = os.path.join(self.tmpdir.name, "router.joblib")
        self.router = SmartFileRouter(self.model_path)

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_predicts_core_categories(self):
        cases = [
            ("goa_beach_photo.jpg", "image/jpeg", "PHOTOS ONLY"),
            ("drone_video.mp4", "video/mp4", "VIDEOS"),
            ("dbms_assignment_3.pdf", "application/pdf", "COLLEGE"),
            ("valorant_highlight.mp4", "video/mp4", "GAMING"),
            ("bank_statement.pdf", "application/pdf", "DOCUMENTS"),
        ]
        for filename, mime, expected in cases:
            role, conf, _ = self.router.predict_role(filename, mime)
            self.assertEqual(role, expected, f"Expected {expected} for {filename}, got {role}")
            self.assertGreater(conf, 0.0)

    def test_choose_account_falls_back_to_most_free_space(self):
        accounts = [
            {"no": 1, "email": "photos@gmail.com", "role": "PHOTOS ONLY", "free_bytes": 100},
            {"no": 2, "email": "extra@gmail.com", "role": "EXTRA", "free_bytes": 10_000_000},
        ]
        decision = self.router.choose_account(
            accounts,
            filename="sunset.jpg",
            mime_type="image/jpeg",
            file_size_bytes=5_000,
        )
        self.assertTrue(decision["fallback_used"])
        self.assertEqual(decision["account"]["no"], 2)


class TestSSMApp(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test.db")
        self.model_path = os.path.join(self.tmpdir.name, "router.joblib")
        self.key = Fernet.generate_key().decode()
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-secret-key",
                "TOKEN_ENCRYPTION_KEY": self.key,
                "DATABASE_PATH": self.db_path,
                "ML_MODEL_PATH": self.model_path,
            }
        )
        self.client = self.app.test_client()
        self.db: Database = self.app.extensions["db"]
        self.cipher: TokenCipher = self.app.extensions["cipher"]

    def tearDown(self):
        self.tmpdir.cleanup()

    def _login_and_seed_account(self, slot_no=1, email="a1@gmail.com", role="PHOTOS ONLY"):
        self.client.post("/save-name", data={"user_name": "Demo User", "user_email": "demo@example.com"})
        user = self.db.create_or_update_user("Demo User", "demo@example.com")
        enc = self.cipher.encrypt('{"token": "fake", "refresh_token": "fake_r"}')
        self.db.upsert_account(
            user_id=user["id"],
            slot_no=slot_no,
            email=email,
            role=role,
            used_bytes=2 * 1024 ** 3,
            limit_bytes=15 * 1024 ** 3,
            encrypted_token=enc,
        )

    def test_redirects_to_welcome_when_logged_out(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/welcome", resp.headers["Location"])

    def test_login_and_dashboard_render(self):
        self._login_and_seed_account()
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Smart Storage Manager", resp.data)
        self.assertIn(b"a1@gmail.com", resp.data)
        self.assertIn(b"PHOTOS ONLY", resp.data)

    def test_oauth_callback_rejects_bad_state(self):
        self._login_and_seed_account()
        with self.client.session_transaction() as sess:
            sess["oauth_state"] = "expected-state-123"
            sess["pending_slot_no"] = 2
        resp = self.client.get("/callback?state=wrong-state", follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"state verification failed", resp.data)

    def test_predict_api_returns_recommendation(self):
        self._login_and_seed_account(slot_no=1, email="photos@gmail.com", role="PHOTOS ONLY")
        resp = self.client.post(
            "/api/predict-account",
            json={"filename": "holiday.jpg", "mime_type": "image/jpeg", "size_bytes": 1024},
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["predicted_role"], "PHOTOS ONLY")
        self.assertEqual(data["recommended_slot"], 1)

    @patch("app.credentials_from_encrypted")
    @patch("app.scan_drive_files")
    def test_scan_route_renders_results(self, mock_scan, mock_creds):
        self._login_and_seed_account()
        mock_creds.return_value = (MagicMock(), False)
        mock_scan.return_value = {
            "total_files": 42,
            "total_size": 1.5,
            "duplicates": [
                {
                    "id": "1",
                    "name": "dup.jpg",
                    "size": 5 * 1024 ** 2,
                    "size_mb": 5.0,
                    "match_type": "MD5",
                    "copies": 2,
                    "web_link": "https://drive.google.com/file/d/1",
                }
            ],
            "large_files": [],
            "reclaimable_bytes": 5 * 1024 ** 2,
            "reclaimable_mb": 5.0,
            "truncated": False,
        }
        resp = self.client.get("/scan/1")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"dup.jpg", resp.data)
        self.assertIn(b"MD5", resp.data)

    @patch("app.credentials_from_encrypted")
    @patch("app.upload_file_to_drive")
    @patch("app.fetch_storage_quota")
    def test_upload_route_logs_and_redirects(self, mock_quota, mock_upload, mock_creds):
        self._login_and_seed_account()
        mock_creds.return_value = (MagicMock(), False)
        mock_upload.return_value = {"id": "drive_123"}
        mock_quota.return_value = (2 * 1024 ** 3 + 100, 15 * 1024 ** 3)

        resp = self.client.post(
            "/upload",
            data={
                "file": (io.BytesIO(b"hello image bytes"), "trip.jpg"),
                "target_slot": "auto",
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Uploaded", resp.data)
        self.assertNotIn(b"Upload failed", resp.data)
        self.assertIn(b"trip.jpg", resp.data)
        uploads = self.db.list_recent_uploads()
        self.assertEqual(len(uploads), 1)
        self.assertEqual(uploads[0]["drive_file_id"], "drive_123")

    def test_delete_account_and_logout(self):
        self._login_and_seed_account()
        resp = self.client.post("/account/1/delete", follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(self.db.get_account_by_slot(1))

        out = self.client.post("/logout", follow_redirects=False)
        self.assertEqual(out.status_code, 302)
        self.assertIn("/welcome", out.headers["Location"])


if __name__ == "__main__":
    unittest.main()
