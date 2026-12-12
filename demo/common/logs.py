"""JSON logs to stdout, plus a background pusher to Loki (no log-shipper container needed)."""

import contextlib
import json
import logging
import os
import queue
import sys
import threading
import time
from typing import Any

import httpx

SERVICE = os.environ.get("SERVICE_NAME", "demo")
LOKI_URL = os.environ.get("LOKI_URL", "")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out: dict[str, Any] = {"ts": time.time(), "service": SERVICE,
                               "level": record.levelname.lower(), "message": record.getMessage()}
        out.update(getattr(record, "fields", {}))
        return json.dumps(out)


class LokiHandler(logging.Handler):
    """Batches formatted lines and pushes them to Loki once a second from a daemon thread."""

    def __init__(self, url: str) -> None:
        super().__init__()
        self._url = f"{url}/loki/api/v1/push"
        self._q: queue.Queue[tuple[str, str, str]] = queue.Queue(maxsize=10_000)
        threading.Thread(target=self._pump, daemon=True).start()

    def emit(self, record: logging.LogRecord) -> None:
        with contextlib.suppress(queue.Full):
            self._q.put_nowait((str(time.time_ns()), record.levelname.lower(), self.format(record)))

    def _pump(self) -> None:
        client = httpx.Client(timeout=5)
        while True:
            time.sleep(1)
            batch: dict[str, list[list[str]]] = {}
            while not self._q.empty():
                ts, level, line = self._q.get_nowait()
                batch.setdefault(level, []).append([ts, line])
            if not batch:
                continue
            streams = [{"stream": {"service": SERVICE, "level": lvl}, "values": vals}
                       for lvl, vals in batch.items()]
            with contextlib.suppress(httpx.HTTPError):  # best effort: never break the service
                client.post(self._url, json={"streams": streams})


def get_logger() -> logging.Logger:
    log = logging.getLogger(SERVICE)
    if log.handlers:
        return log
    log.setLevel(logging.INFO)
    fmt = JsonFormatter()
    out = logging.StreamHandler(sys.stdout)
    out.setFormatter(fmt)
    log.addHandler(out)
    if LOKI_URL:
        loki = LokiHandler(LOKI_URL)
        loki.setFormatter(fmt)
        log.addHandler(loki)
    log.propagate = False
    return log
