"""`python -m app.jobs` runs a worker until SIGTERM or Ctrl+C."""

import signal
import threading

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.metrics import start_metrics_server
from app.jobs.worker import run_worker


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    start_metrics_server(
        settings.metrics_port,
        process="worker",
        environment=settings.environment,
        version=settings.app_version,
    )
    stop = threading.Event()
    for name in (signal.SIGINT, signal.SIGTERM):
        signal.signal(name, lambda *_: stop.set())
    # A thread of its own: a signal handler that sets an event its own thread is waiting on can deadlock.
    worker = threading.Thread(target=run_worker, args=(stop,), name="worker")
    worker.start()
    while worker.is_alive():
        # Windows only handles signals between waits, so the waits are short.
        worker.join(timeout=0.5)


if __name__ == "__main__":
    main()
