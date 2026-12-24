"""Which port the app runs on: the one asked for, or the next free one when another program has it.

Two copies on the same data must not run side by side (each would fetch the same pages into the same file), and one that moved to another port
is not where the next start looks for it. So the ports in reach are searched for a running copy first; it is told apart from any other
program, and from a copy with other data, by what ``/api/health`` says.
"""

from __future__ import annotations

import json
import socket
import sys
import urllib.request

IN_REACH = 20             # ports looked at, the one asked for included
ALREADY_RUNNING = 10      # what ``prem serve`` exits with when it opened the copy that runs instead of starting (the launchers read it)


def is_free(host: str, port: int) -> bool:
    """Whether a server could listen here. Also false for a port Windows keeps for itself, which no program is seen to use."""
    with socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET, socket.SOCK_STREAM) as s:
        if sys.platform != "win32":       # as the server does: a port whose last connections are still closing is free. On Windows it means "take it over"
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
        except OSError:
            return False
    return True


def reachable(host: str) -> str:
    """The address this computer reaches a server on that listens on ``host``."""
    return "127.0.0.1" if host in ("", "0.0.0.0") else f"[{host}]" if ":" in host else host


def running_here(host: str, port: int, data: str) -> bool:
    """Whether what answers on this port is Prem Lab on this data (or one from before 3.1, which does not say on which)."""
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # never through a company's proxy: it is this computer
    try:
        with direct.open(f"http://{reachable(host)}:{port}/api/health", timeout=2) as answer:
            said = json.loads(answer.read(2000))
    except (OSError, ValueError):
        return False
    except Exception:  # noqa: BLE001 - a program that does not speak HTTP can answer with anything
        return False
    return isinstance(said, dict) and said.get("status") == "ok" and "version" in said and said.get("data", data) == data


def choose(host: str, port: int, data: str) -> tuple[int | None, bool]:
    """``(port, True)`` where Prem Lab runs on this data already, else ``(the first free port from the one asked for, False)``; None when none is."""
    first = None
    for candidate in range(port, min(port + IN_REACH, 65536)):
        if is_free(host, candidate):
            first = candidate if first is None else first
        elif running_here(host, candidate, data):
            return candidate, True
    return first, False
