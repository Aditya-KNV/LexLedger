"""FastAPI application factory: health probes, metrics, request IDs and logging."""

import logging
import re
import time
import uuid
from collections.abc import Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, Histogram, generate_latest

from lexcommon.logging import configure_logging, request_id_var

log = logging.getLogger("lexcommon.web")

# Same metric and label names as Spring Boot's Micrometer, so one dashboard fits all services.
HTTP_REQUESTS = Histogram(
    "http_server_requests_seconds",
    "HTTP server request duration",
    ["method", "uri", "status"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 1.0, 2.0, 5.0),
)

_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_QUIET_PATHS = ("/health", "/metrics")


def create_app(
    service: str,
    *,
    ready: Callable[[], bool] = lambda: True,
    log_level: str = "INFO",
    **fastapi_kwargs,
) -> FastAPI:
    configure_logging(service, log_level)
    app = FastAPI(title=service, version="1.0.0", **fastapi_kwargs)

    @app.middleware("http")
    async def observe(request: Request, call_next):
        incoming = request.headers.get("x-request-id", "")
        request_id = incoming if _REQUEST_ID.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
        except Exception:
            log.exception("unhandled error")
            response = JSONResponse({"detail": "internal server error"}, status_code=500)
        finally:
            elapsed = time.perf_counter() - started
            route = request.scope.get("route")
            # The route template keeps label cardinality bounded.
            uri = getattr(route, "path", "UNKNOWN")
            if not request.url.path.startswith(_QUIET_PATHS):
                HTTP_REQUESTS.labels(request.method, uri, str(status)).observe(elapsed)
                log.info("%s %s %s %.1fms", request.method, uri, status, elapsed * 1000)
            request_id_var.reset(token)
        response.headers["x-request-id"] = request_id
        return response

    @app.get("/health/liveness", include_in_schema=False)
    def liveness():
        return {"status": "UP"}

    @app.get("/health/readiness", include_in_schema=False)
    def readiness():
        try:
            ok = ready()
        except Exception:
            log.warning("readiness check failed", exc_info=True)
            ok = False
        return JSONResponse({"status": "UP" if ok else "DOWN"}, status_code=200 if ok else 503)

    @app.get("/metrics", include_in_schema=False)
    def metrics():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app
