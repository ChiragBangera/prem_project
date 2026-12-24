"""What happens when the port that was asked for is already taken: Prem Lab moves on to the next free one, and never runs twice on the same data."""

from __future__ import annotations

import contextlib
import http.server
import json
import os
import socket
import subprocess
import sys
import threading

import pytest

from app import ports
from app.config import Settings


def run(args: list[str], tmp_path, **env) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "app.cli", *args], capture_output=True, text=True, timeout=90, env={**os.environ, "PREM_DATA_DIR": str(tmp_path), **env})


@contextlib.contextmanager
def listening(answer: str, port: int = 0):
    """A program on a port that gives every request this answer, as many development servers do."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(answer.encode())

        def log_message(self, *_a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()


def health(data: str | None) -> str:
    return json.dumps({"status": "ok", "version": "3.1.0", **({"data": data} if data else {})})


def test_a_free_port_is_used_as_asked():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert ports.choose("127.0.0.1", port, "mine") == (port, False)


@pytest.mark.parametrize("answer", ["<html>another program</html>", '{"status": "ok"}', "[]", health("someone else's data")])
def test_a_port_another_program_has_is_passed_over(answer):
    with listening(answer) as port:
        chosen, running = ports.choose("127.0.0.1", port, "mine")
    assert chosen > port and not running


def test_prem_lab_on_the_same_data_is_found_also_on_the_port_it_moved_to():
    with listening("another program") as port:
        try:
            with listening(health("mine"), port + 1):
                assert ports.choose("127.0.0.1", port, "mine") == (port + 1, True)
        except OSError:
            pytest.skip("the port next to it is taken on this computer")
    with listening(health(None)) as port:                                    # a version from before the app said which data it runs on
        assert ports.choose("127.0.0.1", port, "mine") == (port, True)


def test_a_first_copy_that_moved_is_found_after_the_other_program_has_gone():
    with listening(health("mine")) as port:
        if not ports.is_free("127.0.0.1", port - 1):
            pytest.skip("the port before it is taken on this computer")
        assert ports.choose("127.0.0.1", port - 1, "mine") == (port, True)       # port - 1 is free, but a second copy must not start


def test_no_free_port_is_said_plainly(tmp_path, monkeypatch):
    monkeypatch.setattr(ports, "is_free", lambda *_a: False)
    monkeypatch.setattr(ports, "running_here", lambda *_a: False)
    assert ports.choose("127.0.0.1", 8010, "mine") == (None, False)


def test_a_second_start_opens_the_copy_that_runs_instead_of_starting_another(tmp_path):
    data = Settings(data_dir=tmp_path, demo=True).data_id
    with listening(health(data)) as port:
        done = run(["serve", "--demo", "--no-open", "--port", str(port)], tmp_path)
    assert done.returncode == ports.ALREADY_RUNNING and f"already running at http://127.0.0.1:{port}/" in done.stdout


def test_the_app_starts_on_the_next_port_says_so_and_names_its_data(tmp_path):
    with listening("another program") as port:
        app = subprocess.Popen([sys.executable, "-u", "-m", "app.cli", "serve", "--demo", "--no-open", "--port", str(port)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, env={**os.environ, "PREM_DATA_DIR": str(tmp_path)})
        try:
            assert app.stdout is not None
            said = ""
            while "Ctrl+C to stop" not in said:
                line = app.stdout.readline()
                assert line, said
                said += line
            assert f"Port {port} is used by another program" in said
            moved = int(said.split("http://127.0.0.1:")[1].split("/")[0])
            assert moved > port
            for _ in range(300):
                if ports.running_here("127.0.0.1", moved, Settings(data_dir=tmp_path, demo=True).data_id):
                    break
                threading.Event().wait(0.1)
            else:
                pytest.fail("it did not answer on the port it moved to")
        finally:
            app.kill()
            app.communicate()
