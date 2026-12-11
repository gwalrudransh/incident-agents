"""RED metrics for every demo service. The `service` label is added by Prometheus' scrape
config (one target per service), so app code never repeats it."""

import time
from collections import deque
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from prometheus_client import Counter, Gauge, Histogram, make_asgi_app

REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "path", "status"])
LATENCY = Histogram("http_request_duration_seconds", "HTTP request latency", ["path"],
                    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5))


def instrument(app: FastAPI) -> None:
    app.mount("/metrics", make_asgi_app())

    @app.middleware("http")
    async def measure(request: Request,
                      call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        if request.url.path.startswith(("/metrics", "/admin", "/health")):
            return await call_next(request)
        start = time.perf_counter()
        status = 500
        try:
            resp = await call_next(request)
            status = resp.status_code
            return resp
        finally:
            route = request.scope.get("route")
            path = getattr(route, "path", request.url.path)
            REQUESTS.labels(request.method, path, str(status)).inc()
            LATENCY.labels(path).observe(time.perf_counter() - start)


class WindowMax:
    """A gauge that reports the max value seen in the last `window_s` seconds (0 when idle)."""

    def __init__(self, name: str, doc: str, window_s: float = 10.0) -> None:
        self._window = window_s
        self._values: deque[tuple[float, float]] = deque()
        Gauge(name, doc).set_function(self.value)

    def observe(self, v: float) -> None:
        self._values.append((time.monotonic(), v))

    def value(self) -> float:
        cutoff = time.monotonic() - self._window
        while self._values and self._values[0][0] < cutoff:
            self._values.popleft()
        return max((v for _, v in self._values), default=0.0)
