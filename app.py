import os
from datetime import datetime

from flask import Flask, flash, g, redirect, render_template, request, session, url_for
from flask_wtf.csrf import CSRFProtect
from werkzeug.exceptions import RequestEntityTooLarge

from config import Config
from database import DATABASE_ERRORS, get_user_by_id, initialize_database
from services.document_storage import FileStorageUnavailableError


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)
        if (
            "DATABASE_URL" not in test_config
            and (app.testing or "DATABASE_PATH" in test_config)
        ):
            app.config["DATABASE_URL"] = None
            app.config["DATABASE_URL_UNPOOLED"] = None

    secret_key = app.config.get("SECRET_KEY")
    if not secret_key or secret_key.startswith("replace-with-"):
        raise RuntimeError(
            "Set FLASK_SECRET_KEY in .env before starting the application. "
            "See README.md for setup instructions."
        )

    if not app.testing:
        initialize_database(app)

    CSRFProtect(app)

    @app.get("/")
    def landing():
        return render_template("index.html")

    @app.before_request
    def load_logged_in_user():
        user_id = session.get("user_id")
        g.current_user = get_user_by_id(user_id) if user_id else None
        if user_id and g.current_user is None:
            session.clear()

    @app.context_processor
    def inject_current_user():
        return {"current_user": getattr(g, "current_user", None), "now": datetime.now}

    @app.get("/health")
    def health():
        return {"status": "ok"}

    def handle_database_unavailable(error):
        app.logger.exception("Database operation failed: %s", error)
        return render_template("service_unavailable.html"), 503

    for database_error in DATABASE_ERRORS:
        app.register_error_handler(database_error, handle_database_unavailable)

    @app.errorhandler(FileStorageUnavailableError)
    def handle_storage_unavailable(error):
        app.logger.exception("Document storage operation failed: %s", error)
        return render_template("service_unavailable.html"), 503

    @app.errorhandler(RequestEntityTooLarge)
    def handle_upload_too_large(error):
        flash("The uploaded file exceeds the 15 MB limit.", "error")
        if request.endpoint == "documents.scan":
            return redirect(url_for("documents.scan"))
        return redirect(url_for("documents.create"))

    from routes.auth import auth_bp
    from routes.assistant import assistant_bp
    from routes.dashboard import dashboard_bp
    from routes.documents import documents_bp
    from routes.reminders import reminders_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(assistant_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(documents_bp)
    app.register_blueprint(reminders_bp)

    return app


if __name__ == "__main__":
    app = create_app()
    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "5000")),
        debug=app.config["DEBUG"],
    )
