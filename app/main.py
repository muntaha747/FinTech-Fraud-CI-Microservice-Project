"""Fraud Detection Service — FastAPI application.

Run locally:
    uvicorn app.main:app --host 0.0.0.0 --port 8080

Observability is first-class here because the service is used to practise
monitoring/troubleshooting on EKS:
- /healthz and /readyz for Kubernetes probes
- /metrics for Prometheus (kube-prometheus-stack)
- one JSON log line per request on stdout for Loki
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import time
import uuid
from contextvars import ContextVar

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.config import Settings
from app.metrics import (
    FRAUD_DECISIONS_TOTAL,
    FRAUD_RISK_SCORE,
    HTTP_REQUEST_DURATION_SECONDS,
    HTTP_REQUESTS_TOTAL,
)
from app.models import DecisionListResponse, ScoreRequest, ScoreResponse
from app.scoring import FraudScoringEngine, IdempotencyConflict

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")
logger = logging.getLogger("fraud-service")


class JsonLogFormatter(logging.Formatter):
    """One JSON object per log line — easy for Loki/LogQL to parse."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": request_id_var.get(),
        }
        # Extra fields attached by the middleware / endpoints.
        for field in ("method", "path", "status", "duration_ms", "decision", "risk_score"):
            if hasattr(record, field):
                payload[field] = getattr(record, field)
        return json.dumps(payload)


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLogFormatter())
    logger.handlers = [handler]
    logger.setLevel(level)
    logger.propagate = False


def error_response(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, "request_id": request_id_var.get()}},
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    configure_logging(settings.log_level)
    engine = FraudScoringEngine(settings)

    app = FastAPI(
        title="Fraud Detection Service",
        version=settings.model_version,
        description="Rule-based fraud scoring shaped like an ML service. See docs/SERVICE.md.",
    )
    app.state.settings = settings
    app.state.engine = engine

    # ------------------------------------------------------------ middleware
    @app.middleware("http")
    async def observability_middleware(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        request_id_var.set(request_id)

        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > settings.max_body_bytes:
                    response = error_response(
                        413, "payload_too_large",
                        f"Request body exceeds {settings.max_body_bytes} bytes",
                    )
                    response.headers["x-request-id"] = request_id
                    return response
            except ValueError:
                pass  # malformed header: let the framework handle it

        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            logger.exception("unhandled error", extra={"method": request.method, "path": request.url.path, "status": 500})
            response = error_response(500, "internal_error", "Internal server error")

        duration = time.perf_counter() - start
        # Route pattern (with {transaction_id}) keeps metric labels bounded.
        route = request.scope.get("route")
        path_label = getattr(route, "path", "unmatched")
        HTTP_REQUESTS_TOTAL.labels(request.method, path_label, str(response.status_code)).inc()
        HTTP_REQUEST_DURATION_SECONDS.labels(request.method, path_label).observe(duration)
        logger.info(
            "request completed",
            extra={
                "method": request.method,
                "path": path_label,
                "status": response.status_code,
                "duration_ms": round(duration * 1000, 2),
            },
        )
        response.headers["x-request-id"] = request_id
        return response

    # ---------------------------------------------------------- error format
    @app.exception_handler(RequestValidationError)
    async def validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        field = ".".join(str(p) for p in first.get("loc", []) if p != "body")
        message = f"{field}: {first.get('msg', 'invalid request')}" if field else "invalid request"
        return error_response(422, "validation_error", message)

    @app.exception_handler(StarletteHTTPException)
    async def http_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
        return error_response(exc.status_code, code, str(exc.detail))

    # --------------------------------------------------------------- probes
    @app.get("/healthz", tags=["ops"])
    async def healthz() -> dict:
        """Liveness probe: process is up. Never check dependencies here."""
        return {"status": "ok", "service": settings.service_name}

    @app.get("/readyz", tags=["ops"])
    async def readyz() -> dict:
        """Readiness probe: safe to send traffic. In-memory store is always ready."""
        return {"status": "ready", "environment": settings.environment, "model_version": settings.model_version}

    @app.get("/metrics", tags=["ops"], include_in_schema=False)
    async def metrics() -> PlainTextResponse:
        return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    # ------------------------------------------------------------------ API
    @app.post("/api/v1/fraud/score", response_model=ScoreResponse, tags=["fraud"])
    async def score_transaction(txn: ScoreRequest) -> ScoreResponse:
        try:
            result, is_replay = engine.score(txn)
        except IdempotencyConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if not is_replay:
            FRAUD_DECISIONS_TOTAL.labels(result.decision.value).inc()
            FRAUD_RISK_SCORE.observe(result.risk_score)
        logger.info(
            "transaction scored",
            extra={"decision": result.decision.value, "risk_score": result.risk_score},
        )
        return result

    @app.get(
        "/api/v1/fraud/decisions/{transaction_id}",
        response_model=ScoreResponse,
        tags=["fraud"],
    )
    async def get_decision(transaction_id: str) -> ScoreResponse:
        result = engine.get_decision(transaction_id)
        if result is None:
            raise HTTPException(status_code=404, detail=f"No decision for transaction_id {transaction_id!r}")
        return result

    @app.get("/api/v1/fraud/decisions", response_model=DecisionListResponse, tags=["fraud"])
    async def list_decisions(
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ) -> DecisionListResponse:
        items, total = engine.list_decisions(limit=limit, offset=offset)
        return DecisionListResponse(items=items, total=total, limit=limit, offset=offset)

    # ------------------------------------------- debug (troubleshooting lab)
    if settings.enable_debug_endpoints:

        @app.get("/debug/error", tags=["debug"], include_in_schema=False)
        async def debug_error() -> JSONResponse:
            return error_response(500, "debug_error", "Intentional error for troubleshooting practice")

        @app.get("/debug/slow", tags=["debug"], include_in_schema=False)
        async def debug_slow() -> dict:
            await asyncio.sleep(2)
            return {"status": "slow response completed"}

    logger.info(
        "fraud service started",
        extra={"path": "-", "status": 0},
    )
    return app


app = create_app()
