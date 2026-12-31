import os
import webbrowser
from io import BytesIO
from pathlib import Path

from flask import (
    Flask,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.utils import secure_filename

from config import Config
from services.crypto import TokenCipher
from services.db import Database, format_account_view
from services.drive_service import (
    build_oauth_flow,
    credentials_from_encrypted,
    fetch_account_email,
    fetch_storage_quota,
    scan_drive_files,
    upload_file_to_drive,
)
from services.ml_router import SmartFileRouter


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)

    if test_config:
        app.config.update(test_config)
        secret_key = app.config["SECRET_KEY"]
        encryption_key = app.config["TOKEN_ENCRYPTION_KEY"]
        db_path = app.config["DATABASE_PATH"]
        model_path = app.config["ML_MODEL_PATH"]
    else:
        Config.validate()
        app.config["SECRET_KEY"] = Config.SECRET_KEY
        app.config["MAX_CONTENT_LENGTH"] = Config.MAX_CONTENT_LENGTH
        secret_key = Config.SECRET_KEY
        encryption_key = Config.TOKEN_ENCRYPTION_KEY
        db_path = Config.DATABASE_PATH
        model_path = Config.ML_MODEL_PATH

    app.secret_key = secret_key
    db = Database(db_path)
    db.init_db()
    cipher = TokenCipher(encryption_key)
    router = SmartFileRouter(model_path)

    # Attach services for tests & extensions
    app.extensions["db"] = db
    app.extensions["cipher"] = cipher
    app.extensions["router"] = router
    app.extensions["pending_oauth"] = {}
    app.extensions["oauth_results"] = {}

    def _current_user() -> dict | None:
        user_id = session.get("user_id")
        if not user_id:
            return None
        return db.get_user(int(user_id))

    def _require_user_id() -> int | None:
        user = _current_user()
        return int(user["id"]) if user else None

    def _load_credentials_and_refresh(account_row: dict):
        creds, refreshed = credentials_from_encrypted(cipher, account_row["encrypted_token"])
        new_encrypted = cipher.encrypt(creds.to_json()) if refreshed else None
        return creds, new_encrypted

    # --- LOGIN / PROFILE ---
    @app.route("/welcome")
    def welcome():
        return render_template("login.html")

    @app.route("/save-name", methods=["POST"])
    def save_name():
        name = request.form.get("user_name", "User")
        email = request.form.get("user_email", "")
        user = db.create_or_update_user(name=name, email=email)
        session["user_id"] = user["id"]
        session["user_name"] = user["name"]
        return redirect(url_for("index"))

    # --- DASHBOARD ---
    @app.route("/")
    def index():
        user = _current_user()
        if not user:
            return redirect(url_for("welcome"))

        raw_accounts = db.list_accounts(user_id=user["id"])
        accounts = [format_account_view(r) for r in raw_accounts]
        total_used_bytes = sum(a["used_bytes"] for a in accounts)
        total_limit_bytes = sum(a["limit_bytes"] for a in accounts)
        total_used = round(total_used_bytes / (1024 ** 3), 2)
        total_limit = round(total_limit_bytes / (1024 ** 3), 2)
        total_left = round(max(total_limit - total_used, 0.0), 2)
        total_percent = round((total_used_bytes / total_limit_bytes * 100) if total_limit_bytes > 0 else 0)
        recent_uploads = db.list_recent_uploads(limit=6)

        return render_template(
            "index.html",
            accounts=accounts,
            total_used=total_used,
            total_limit=total_limit,
            total_left=total_left,
            total_percent=total_percent,
            user_name=user["name"],
            recent_uploads=recent_uploads,
            roles=Config.DEFAULT_ROLES,
        )

    # --- ADD ACCOUNT ---
    @app.route("/add-account", methods=["GET", "POST"])
    def add_account():
        if not _require_user_id():
            return redirect(url_for("welcome"))
        if request.method == "POST":
            custom_role = (request.form.get("custom_role") or "EXTRA").strip().upper()
            session["pending_role"] = custom_role
            try:
                next_slot = db.next_available_slot(max_slots=99)
            except RuntimeError as exc:
                flash(str(exc), "error")
                return redirect(url_for("index"))
            return redirect(url_for("login", account_no=next_slot))
        return render_template("add_account.html")

    # --- GOOGLE OAUTH ---
    @app.route("/login/<int:account_no>")
    def login(account_no: int):
        user_id = _require_user_id()
        if not user_id:
            return redirect(url_for("welcome"))
        if not Path(Config.GOOGLE_CLIENT_SECRETS_FILE).exists():
            flash("client_secret.json not found. Place your Google OAuth secret file in the project root.", "error")
            return redirect(url_for("index"))
        redirect_uri = url_for("callback", _external=True)
        flow = build_oauth_flow(redirect_uri=redirect_uri)
        auth_url, state = flow.authorization_url(
            access_type="offline",
            include_granted_scopes="true",
            prompt="consent",
        )
        role = session.get("pending_role", f"MAIL {account_no}").upper()
        code_verifier = getattr(flow, "code_verifier", None)
        app.extensions["pending_oauth"][state] = {
            "user_id": user_id,
            "slot_no": account_no,
            "role": role,
            "code_verifier": code_verifier,
            "desktop": os.environ.get("SSM_DESKTOP_MODE") == "1",
        }
        session["oauth_state"] = state
        session["pending_slot_no"] = account_no
        if code_verifier:
            session["oauth_code_verifier"] = code_verifier

        if os.environ.get("SSM_DESKTOP_MODE") == "1":
            webbrowser.open(auth_url)
            return render_template("oauth_waiting.html", auth_url=auth_url, oauth_state=state)
        return redirect(auth_url)

    @app.route("/api/oauth-status/<state>")
    def oauth_status(state: str):
        result = app.extensions["oauth_results"].get(state)
        if result:
            return jsonify(result)
        if state in app.extensions["pending_oauth"]:
            return jsonify({"status": "pending"})
        return jsonify({"status": "unknown"})

    @app.route("/callback")
    def callback():
        received_state = request.args.get("state", "")
        pending = app.extensions["pending_oauth"].pop(received_state, None)
        session_state = session.pop("oauth_state", None)
        session_slot = int(session.pop("pending_slot_no", 0) or 0)
        session_verifier = session.pop("oauth_code_verifier", None)

        # In desktop mode, the system browser does not share cookies with WKWebView;
        # we validate strictly against the single-use server-side pending_oauth entry.
        is_desktop = bool(pending and pending.get("desktop"))
        if pending and received_state:
            user_id = int(pending["user_id"])
            account_no = int(pending["slot_no"])
            role = pending["role"]
            code_verifier = pending.get("code_verifier")
            expected_state = received_state
        else:
            user_id = _require_user_id()
            if not user_id:
                return redirect(url_for("welcome"))
            expected_state = session_state
            account_no = session_slot
            code_verifier = session_verifier
            role = session.pop("pending_role", f"MAIL {account_no}").upper()
            if not expected_state or expected_state != received_state:
                flash("OAuth state verification failed. Please try connecting the account again.", "error")
                return redirect(url_for("index"))

        if request.args.get("error"):
            msg = f"Google authorization cancelled or denied: {request.args.get('error')}"
            if is_desktop:
                app.extensions["oauth_results"][received_state] = {"status": "error", "message": msg}
                return render_template(
                    "oauth_result.html",
                    status="error",
                    title="Sign-In Cancelled",
                    heading="Sign-In Cancelled",
                    error_message=msg,
                ), 400
            flash(msg, "warning")
            return redirect(url_for("index"))

        if account_no <= 0:
            account_no = db.next_available_slot(max_slots=99)

        try:
            redirect_uri = url_for("callback", _external=True)
            flow = build_oauth_flow(redirect_uri=redirect_uri, state=expected_state)
            if code_verifier:
                flow.code_verifier = code_verifier
            flow.fetch_token(authorization_response=request.url)
            creds = flow.credentials

            email = fetch_account_email(creds)
            used_bytes, limit_bytes = fetch_storage_quota(creds)
            encrypted_token = cipher.encrypt(creds.to_json())

            db.upsert_account(
                user_id=user_id,
                slot_no=account_no,
                email=email,
                role=role,
                used_bytes=used_bytes,
                limit_bytes=limit_bytes,
                encrypted_token=encrypted_token,
            )
            if is_desktop:
                app.extensions["oauth_results"][received_state] = {"status": "done", "email": email, "role": role}
                return render_template(
                    "oauth_result.html",
                    status="success",
                    title="Connected Successfully",
                    email=email,
                    role=role,
                )
            flash(f"Connected {email} as {role}!", "success")
        except Exception as exc:
            if is_desktop:
                app.extensions["oauth_results"][received_state] = {"status": "error", "message": str(exc)}
                return render_template(
                    "oauth_result.html",
                    status="error",
                    title="Connection Failed",
                    heading="Connection Failed",
                    error_message=str(exc),
                ), 500
            flash(f"Failed to connect account: {exc}", "error")

        return redirect(url_for("index"))

    # --- REFRESH QUOTA ---
    @app.route("/refresh/<int:account_no>", methods=["POST"])
    def refresh_account(account_no: int):
        if not _require_user_id():
            return redirect(url_for("welcome"))
        account = db.get_account_by_slot(account_no)
        if not account:
            flash(f"Mail {account_no} not found.", "error")
            return redirect(url_for("index"))
        try:
            creds, new_encrypted = _load_credentials_and_refresh(account)
            used_bytes, limit_bytes = fetch_storage_quota(creds)
            db.update_account_quota(account["id"], used_bytes, limit_bytes, new_encrypted)
            flash(f"Refreshed storage quota for {account['email']}.", "success")
        except Exception as exc:
            flash(f"Could not refresh Mail {account_no}: {exc}", "error")
        return redirect(url_for("index"))

    # --- DISCONNECT ACCOUNT ---
    @app.route("/account/<int:account_no>/delete", methods=["POST"])
    def delete_account(account_no: int):
        if not _require_user_id():
            return redirect(url_for("welcome"))
        deleted = db.delete_account_by_slot(account_no)
        if deleted:
            flash(f"Disconnected Mail {account_no} from local database.", "success")
        else:
            flash(f"Mail {account_no} was not found.", "warning")
        return redirect(url_for("index"))

    # --- SCAN & CLEAN (READ-ONLY) ---
    @app.route("/scan/<int:account_no>")
    def scan(account_no: int):
        if not _require_user_id():
            return redirect(url_for("welcome"))
        account = db.get_account_by_slot(account_no)
        if not account:
            flash(f"Mail {account_no} not found.", "error")
            return redirect(url_for("index"))
        try:
            creds, new_encrypted = _load_credentials_and_refresh(account)
            if new_encrypted:
                db.update_account_quota(account["id"], account["used_bytes"], account["limit_bytes"], new_encrypted)
            result = scan_drive_files(creds)
            db.log_scan(
                account_id=account["id"],
                total_files=result["total_files"],
                duplicate_count=len(result["duplicates"]),
                large_file_count=len(result["large_files"]),
                reclaimable_bytes=result["reclaimable_bytes"],
            )
            return render_template(
                "scan.html",
                account_no=account_no,
                account_email=account["email"],
                account_role=account["role"],
                **result,
            )
        except Exception as exc:
            flash(f"Scan failed for Mail {account_no}: {exc}", "error")
            return redirect(url_for("index"))

    # --- ML PREDICTION PREVIEW API ---
    @app.route("/api/predict-account", methods=["POST"])
    def predict_account():
        user_id = _require_user_id()
        if not user_id:
            return jsonify({"error": "Not logged in"}), 401

        payload = request.get_json(silent=True) or {}
        filename = (payload.get("filename") or "").strip()
        mime_type = (payload.get("mime_type") or "").strip()
        size_bytes = int(payload.get("size_bytes") or 0)
        if not filename:
            return jsonify({"error": "filename is required"}), 400

        accounts = [format_account_view(r) for r in db.list_accounts(user_id=user_id)]
        decision = router.choose_account(
            accounts=accounts,
            filename=filename,
            mime_type=mime_type,
            file_size_bytes=size_bytes,
        )
        selected = decision["account"]
        return jsonify(
            {
                "predicted_role": decision["predicted_role"],
                "confidence": decision["confidence"],
                "reason": decision["reason"],
                "fallback_used": decision["fallback_used"],
                "recommended_slot": selected["no"] if selected else None,
                "recommended_email": selected["email"] if selected else None,
                "recommended_role": selected["role"] if selected else None,
                "recommended_left_gb": selected["left"] if selected else None,
            }
        )

    # --- SMART UPLOAD ---
    @app.route("/upload", methods=["POST"])
    def upload():
        user_id = _require_user_id()
        if not user_id:
            return redirect(url_for("welcome"))

        uploaded = request.files.get("file")
        if not uploaded or not uploaded.filename:
            flash("Please choose a file to upload.", "warning")
            return redirect(url_for("index"))

        raw_accounts = db.list_accounts(user_id=user_id)
        if not raw_accounts:
            flash("Connect at least one Google account before uploading.", "warning")
            return redirect(url_for("index"))

        filename = secure_filename(uploaded.filename) or "uploaded_file"
        mime_type = uploaded.mimetype or "application/octet-stream"
        data = uploaded.read()
        size_bytes = len(data)
        if size_bytes == 0:
            flash("Cannot upload an empty file.", "warning")
            return redirect(url_for("index"))

        accounts = [format_account_view(r) for r in raw_accounts]
        decision = router.choose_account(
            accounts=accounts,
            filename=filename,
            mime_type=mime_type,
            file_size_bytes=size_bytes,
        )

        # Optional user override from the dropdown
        manual_slot = request.form.get("target_slot", "auto").strip()
        target_view = decision["account"]
        if manual_slot and manual_slot != "auto":
            matched = [a for a in accounts if str(a["no"]) == manual_slot]
            if matched:
                target_view = matched[0]

        if not target_view:
            flash("No suitable account found for upload.", "error")
            return redirect(url_for("index"))

        target_row = db.get_account_by_slot(target_view["no"])
        if not target_row:
            flash("Selected account no longer exists.", "error")
            return redirect(url_for("index"))

        try:
            creds, new_encrypted = _load_credentials_and_refresh(target_row)
            created = upload_file_to_drive(
                creds=creds,
                filename=filename,
                mime_type=mime_type,
                stream=BytesIO(data),
            )
            used_bytes, limit_bytes = fetch_storage_quota(creds)
            db.update_account_quota(target_row["id"], used_bytes, limit_bytes, new_encrypted)

            chosen_role = target_row["role"].upper()
            db.log_upload(
                account_id=target_row["id"],
                filename=filename,
                mime_type=mime_type,
                size_bytes=size_bytes,
                predicted_role=decision["predicted_role"],
                chosen_role=chosen_role,
                drive_file_id=created.get("id", ""),
            )

            # Retrain ML router if the user overrode the suggestion so it learns!
            if manual_slot != "auto" and chosen_role != decision["predicted_role"]:
                router.retrain(db.get_training_samples())

            flash(
                f"Uploaded '{filename}' to Mail {target_row['slot_no']} ({target_row['email']} • {chosen_role}).",
                "success",
            )
        except Exception as exc:
            flash(f"Upload failed: {exc}", "error")

        return redirect(url_for("index"))

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        return redirect(url_for("welcome"))

    return app


if __name__ == "__main__":
    application = create_app()
    port = int(os.environ.get("PORT", "5000"))
    application.run(host="localhost", debug=os.environ.get("FLASK_DEBUG", "0") == "1", port=port)
