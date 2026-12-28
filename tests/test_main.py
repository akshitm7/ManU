import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pytest

import united.__main__ as app
from united.store import Store


@pytest.fixture
def opened(monkeypatch):
    urls = []
    monkeypatch.setattr(app.webbrowser, "open", urls.append)
    return urls


def serve(monkeypatch, body):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(app, "PORT", server.server_port)
    return server


def test_second_start_opens_browser_and_exits(monkeypatch, opened):
    server = serve(monkeypatch, json.dumps({"app": "united", "snapshot": 1, "live": None}).encode())
    assert app.main([]) == 0 and opened == [f"http://127.0.0.1:{server.server_port}"]
    server.shutdown()


def test_second_quiet_start_opens_nothing(monkeypatch, opened):
    server = serve(monkeypatch, b'{"app": "united"}')
    assert app.main(["--no-browser"]) == 0 and opened == []
    server.shutdown()


def test_port_used_by_another_program(monkeypatch, opened, capsys):
    server = serve(monkeypatch, b"<html>something else</html>")
    monkeypatch.setattr(app, "PROBE_FOR", 0.5)
    assert app.main([]) == 1
    assert str(server.server_port) in capsys.readouterr().err and opened == []
    server.shutdown()


def test_refresher_survives_a_crash(monkeypatch, tmp_path):
    calls, again = [], threading.Event()

    def broken(*args):
        calls.append(1)
        if len(calls) > 1:
            again.set()
        raise RuntimeError("bug")
    monkeypatch.setattr(app, "run_due", broken)
    monkeypatch.setattr(app, "CHECK_EVERY", 0.01)
    stop = threading.Event()
    t = threading.Thread(target=app.refresh_forever, args=(Store(tmp_path / "t.db"), stop))
    t.start()
    assert again.wait(20)
    stop.set()
    t.join(20)
    assert not t.is_alive()


def test_app_starts_and_answers(monkeypatch, tmp_path, opened):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    monkeypatch.setattr(app, "PORT", port)
    monkeypatch.setattr(app, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(app, "run_due", lambda *a: [])
    threading.Thread(target=app.main, args=([],), daemon=True).start()
    for _ in range(100):
        try:
            state = httpx.get(f"http://127.0.0.1:{port}/api/state").json()
            break
        except httpx.TransportError:
            time.sleep(0.1)
    assert state["app"] == "united"
    time.sleep(0.5)
    assert opened == [f"http://127.0.0.1:{port}"]
