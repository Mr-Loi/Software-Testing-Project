"""Observability: structured JSON logs with request IDs, latency and a
lightweight /metrics endpoint. Used during defect investigation to correlate
a failing request with its log line and timing."""
import json
import logging
import time
import uuid
from collections import Counter, defaultdict

from flask import g, jsonify, request


class JsonFormatter(logging.Formatter):
    RESERVED = set(vars(logging.makeLogRecord({})).keys()) | {"message", "asctime"}

    def format(self, record):
        payload = {"ts": round(record.created, 3), "level": record.levelname, "event": record.getMessage()}
        for k, v in vars(record).items():
            if k not in self.RESERVED:
                payload[k] = v
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


METRICS = {"requests": Counter(), "errors": Counter(), "latency_ms": defaultdict(list)}


def init_app(app):
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    app.logger.handlers = [handler]
    app.logger.setLevel(logging.INFO)
    app.logger.propagate = False

    @app.before_request
    def start():
        g.request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
        g.t0 = time.perf_counter()

    @app.after_request
    def finish(resp):
        ms = (time.perf_counter() - g.get("t0", time.perf_counter())) * 1000
        route = request.url_rule.rule if request.url_rule else "<unmatched>"
        key = f"{request.method} {route}"
        METRICS["requests"][key] += 1
        if resp.status_code >= 500:
            METRICS["errors"][key] += 1
        lat = METRICS["latency_ms"][key]
        lat.append(ms)
        if len(lat) > 1000:
            del lat[:500]
        resp.headers["X-Request-ID"] = g.request_id
        user = g.get("user")
        app.logger.info("request", extra={
            "request_id": g.request_id, "method": request.method, "path": request.path,
            "status": resp.status_code, "ms": round(ms, 2), "user": user["username"] if user else None,
        })
        return resp

    @app.get("/health")
    def health():
        from .db import get_db
        get_db().execute("SELECT 1").fetchone()
        return jsonify(status="ok")

    @app.get("/metrics")
    def metrics():
        out = {}
        for key, vals in METRICS["latency_ms"].items():
            s = sorted(vals)
            out[key] = {
                "count": METRICS["requests"][key],
                "errors": METRICS["errors"][key],
                "p50_ms": round(s[len(s) // 2], 2),
                "p95_ms": round(s[min(len(s) - 1, int(len(s) * 0.95))], 2),
            }
        return jsonify(out)
