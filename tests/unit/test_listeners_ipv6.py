"""Route probes find IPv4 and IPv6 loopback listeners, and connect on an address that reaches each one."""
from types import SimpleNamespace

import psutil

from tachyonpulse.monitoring import pid_http


def _conn(ip, port, status=psutil.CONN_LISTEN):
    return SimpleNamespace(laddr=SimpleNamespace(ip=ip, port=port), status=status)


def test_listeners_cover_ipv4_and_ipv6(monkeypatch):
    conns = [_conn("127.0.0.1", 8001), _conn("::1", 8002), _conn("::", 8003), _conn("0.0.0.0", 8004),
             _conn("::1", 8001),  # dual listener on one port: IPv4 wins
             _conn("::ffff:127.0.0.1", 8005), _conn("10.0.0.5", 8006), _conn("::1", 8007, psutil.CONN_ESTABLISHED)]
    kinds = []

    class FakeProcess:
        def __init__(self, pid):
            pass

        def net_connections(self, kind):
            kinds.append(kind)
            return conns

    monkeypatch.setattr(pid_http, "still_same_process", lambda target: True)
    monkeypatch.setattr(pid_http.psutil, "Process", FakeProcess)
    found = pid_http.listeners(SimpleNamespace(pid=1))
    assert kinds == ["tcp"]
    assert found == {8001: "127.0.0.1", 8002: "::1", 8003: "::1", 8004: "127.0.0.1", 8005: "127.0.0.1"}
    assert pid_http.sockets(SimpleNamespace(pid=1)) == [8001, 8002, 8003, 8004, 8005]


def test_base_url_brackets_ipv6():
    assert pid_http.base_url("127.0.0.1", 80) == "http://127.0.0.1:80"
    assert pid_http.base_url("::1", 8002) == "http://[::1]:8002"
