"""Start the app: `python -m united`. A second start just opens the one already running."""
import argparse
import logging
import socket
import sys
import threading
import time
import webbrowser
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler

import httpx
import uvicorn

from united.config import DB_PATH, HOST, PORT
from united.jobs import run_due
from united.store import Store
from united.web import create_app

CHECK_EVERY = 15.0
PROBE_FOR = 10.0
log = logging.getLogger("united")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def refresh_forever(store: Store, stop: threading.Event) -> None:
    """Look for overdue jobs until told to stop. After sleep, the next look catches up."""
    with httpx.Client() as client:
        while not stop.is_set():
            try:
                run_due(store, client, utc_now())
            except Exception:  # noqa: BLE001 - keep refreshing whatever happens
                log.exception("Refresh failed")
            stop.wait(CHECK_EVERY)


def _claim_port() -> socket.socket | None:
    sock = socket.socket()
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        sock.bind((HOST, PORT))
        return sock
    except OSError:
        sock.close()
        return None


def _already_running(url: str) -> bool:
    """Whether the program on our port is this app. It may still be starting, so ask for a while."""
    end = time.monotonic() + PROBE_FOR
    while time.monotonic() < end:
        try:
            answer = httpx.get(f"{url}/api/state", timeout=2)
            return answer.json().get("app") == "united"
        except httpx.TransportError:
            time.sleep(0.25)
        except (ValueError, AttributeError):
            return False
    return False


def _set_up_logging() -> None:
    handlers: list[logging.Handler] = [
        RotatingFileHandler(DB_PATH.with_name("united.log"), maxBytes=500_000, backupCount=1, encoding="utf-8")]
    if sys.stderr:  # missing when started at login without a window
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.WARNING, handlers=handlers, format="%(asctime)s %(levelname)s %(message)s")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="united", description="United command centre")
    parser.add_argument("--no-browser", action="store_true", help="start without opening the page")
    show = not parser.parse_args(argv).no_browser
    url = f"http://{HOST}:{PORT}"
    sock = _claim_port()
    if sock is None:
        if _already_running(url):
            if show:
                webbrowser.open(url)
            return 0
        if sys.stderr:
            print(f"Port {PORT} is used by another program. Close it and try again.", file=sys.stderr)
        return 1
    store = Store(DB_PATH)
    _set_up_logging()
    stop = threading.Event()
    server = uvicorn.Server(uvicorn.Config(create_app(store, utc_now), log_config=None))

    def open_when_ready() -> None:
        while not server.started and not stop.is_set():
            time.sleep(0.1)
        if server.started:
            webbrowser.open(url)

    threading.Thread(target=refresh_forever, args=(store, stop), daemon=True).start()
    if show:
        threading.Thread(target=open_when_ready, daemon=True).start()
        if sys.stdout:
            print(f"United command centre is running at {url}. Press Ctrl+C to stop.")
    try:
        server.run(sockets=[sock])
    except KeyboardInterrupt:  # Ctrl+C is the normal way to stop
        pass
    finally:
        stop.set()
    return 0


if __name__ == "__main__":
    sys.exit(main())
