"""Standalone extraction worker: ``python -m app.worker`` (use with EMBEDDED_WORKER=false on the web)."""

from __future__ import annotations

import logging
import signal
import threading

from app.config import get_settings
from app.extraction.pipeline import ExtractionWorker


def main() -> None:
    logging.basicConfig(
        level=get_settings().log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    worker = ExtractionWorker()
    worker.start()
    logging.getLogger("invoicepilot").info("extraction worker started")
    stop.wait()
    worker.stop()


if __name__ == "__main__":
    main()
