"""Network guards for unattended runs. launchd fires jobs right after wake, often before Wi-Fi/DNS is back,
and a request without a timeout can hang forever (which then blocks every later launchd run of that job)."""

from __future__ import annotations

import socket
import time

CONNECT_TIMEOUT_S = 10
READ_TIMEOUT_S = 90
SOCKET_DEFAULT_TIMEOUT_S = 120  # backstop for any library call that sets no timeout of its own


def install_default_timeout() -> None:
    socket.setdefaulttimeout(SOCKET_DEFAULT_TIMEOUT_S)


def wait_for_dns(host: str, max_wait_s: float = 180, every_s: float = 15, resolve=socket.getaddrinfo,
                 sleep=time.sleep) -> bool:
    """Block until `host` resolves or `max_wait_s` passes. True if it resolved. Never raises."""
    waited = 0.0
    while True:
        try:
            resolve(host, 443)
            return True
        except OSError:
            if waited >= max_wait_s:
                return False
            sleep(every_s)
            waited += every_s
