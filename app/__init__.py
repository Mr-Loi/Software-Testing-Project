"""LabTrack: Laboratory Equipment and Maintenance Management System."""
import os
import secrets

from flask import Flask, g, jsonify, render_template, request

from . import api, observability, web
from .auth import create_user, load_current_user
from .clock import uk_now
from .db import close_db, connect, init_db

ERROR_TEXT = {
    403: ("Access denied", "You do not have permission to view this page."),
    404: ("Page not found", "We could not find that page or item. It may have been deleted."),
    413: ("Request too large", "The data you sent was too large."),
    500: ("Something went wrong", "An unexpected error occurred. Please try again."),
}


def error_response(code, api_message):
    """DEF-08/09: browsers get a styled HTML page; API clients get JSON."""
    rid = g.get("request_id")
    if request.path.startswith("/api/"):
        body = {"error": api_message}
        if code == 500:
            body["request_id"] = rid
        return jsonify(body), code
    title, message = ERROR_TEXT[code]
    return render_template("error.html", title=title, message=message,
                           request_id=rid if code == 500 else None), code


def create_app(config=None):
    app = Flask(__name__)
    app.config.update(
        DATABASE=os.environ.get("LABTRACK_DB", os.path.join(app.instance_path, "labtrack.sqlite")),
        SECRET_KEY=os.environ.get("LABTRACK_SECRET", secrets.token_hex(32)),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        CLOCK=uk_now,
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

    @app.before_request
    def reconcile_booked_status():
        # ISS-04: time passes between requests, so bookings start and end
        # without any write. Reconcile before every request so every page and
        # API response shows the true status.
        from .db import get_db
        from .services import sync_booking_status
        sync_booking_status(get_db(), app.config["CLOCK"]())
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

    @app.errorhandler(403)
    def forbidden(_e):
        return error_response(403, "Forbidden")

    @app.errorhandler(404)
    def not_found(_e):
        return error_response(404, "Not found")

    @app.errorhandler(413)
    def too_large(_e):
        return error_response(413, "Request too large")

    @app.errorhandler(500)
    def server_error(_e):
        # Never leak stack traces; the request id lets us find the log entry.
        return error_response(500, "Internal server error")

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
