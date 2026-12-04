"""LabTrack: Laboratory Equipment and Maintenance Management System."""
import os
import secrets
from datetime import datetime, timezone

from flask import Flask, g, jsonify

from . import api, observability, web
from .auth import create_user, load_current_user
from .db import close_db, connect, init_db


def utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None, second=0, microsecond=0)


def create_app(config=None):
    app = Flask(__name__)
    app.config.update(
        DATABASE=os.environ.get("LABTRACK_DB", os.path.join(app.instance_path, "labtrack.sqlite")),
        SECRET_KEY=os.environ.get("LABTRACK_SECRET", secrets.token_hex(32)),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        CLOCK=utc_now,
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    if config:
        app.config.update(config)
    os.makedirs(app.instance_path, exist_ok=True)

    conn = connect(app.config["DATABASE"])
    init_db(conn)
    conn.close()

    observability.init_app(app)
    app.before_request(load_current_user)
    app.teardown_appcontext(close_db)
    app.register_blueprint(api.bp)
    app.register_blueprint(web.bp)

    @app.after_request
    def security_headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
        return resp

    @app.errorhandler(404)
    def not_found(_e):
        return jsonify(error="Not found"), 404

    @app.errorhandler(413)
    def too_large(_e):
        return jsonify(error="Request too large"), 413

    @app.errorhandler(500)
    def server_error(_e):
        # Never leak stack traces; the request id lets us find the log entry.
        return jsonify(error="Internal server error", request_id=g.get("request_id")), 500

    @app.cli.command("seed")
    def seed_cmd():
        """Create demo users and equipment."""
        from .seed import seed
        c = connect(app.config["DATABASE"])
        seed(c, app.config["CLOCK"]())
        c.close()
        print("Seeded demo data.")

    return app


__all__ = ["create_app", "create_user"]
