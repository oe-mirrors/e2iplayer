# pCommon: getPageCFProtection's urllib requests get a total deadline (common._getURLRequestDataDeadline). The
# timeout only bounds each socket step, a server that keeps sending a byte now and then is never cut off - after a
# MyE2i release FaselHD hung 8 minutes. pCommon itself needs enigma2, so the method and _givenUp are taken out of
# the source and run against a stand-in for getURLRequestData that does a real urllib request.
import ast
import copy
import os
import socket
import threading
import time
from urllib.error import HTTPError
from urllib.request import urlopen

import pytest

SOURCE = os.path.join(os.path.dirname(__file__), "..", "IPTVPlayer", "libs", "pCommon.py")


def _load():
    with open(SOURCE, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_givenUp"]
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "common")
    method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "_getURLRequestDataDeadline")
    holder = ast.ClassDef(name="Deadline", bases=[], keywords=[], body=[method], decorator_list=[])
    logs = []
    namespace = {"copy": copy, "threading": threading, "time": time, "printDBG": logs.append, "maskSecrets": lambda u: u}
    exec(compile(ast.fix_missing_locations(ast.Module(body=nodes + [holder], type_ignores=[])), SOURCE, "exec"), namespace)
    return namespace, logs


class _Server(object):
    """HTTP server on localhost: 'trickle' sends the headers and then one byte every 0.3 s for a long time"""

    def __init__(self, mode):
        self.mode = mode
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.port = self.sock.getsockname()[1]
        self.stop = threading.Event()
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while not self.stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            conn.recv(4096)
            if self.mode == "trickle":
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n")
                for _i in range(200):
                    if self.stop.is_set():
                        break
                    try:
                        conn.sendall(b"x")
                    except OSError:
                        break
                    time.sleep(0.3)
            elif self.mode == "403":
                conn.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 2\r\ncf-mitigated: challenge\r\n\r\nno")
            else:
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nhello")
            conn.close()

    def close(self):
        self.stop.set()
        self.sock.close()


def _common(ns, server, seen):
    class Common(ns["Deadline"]):
        def __init__(self):
            self.meta = {}

        def getURLRequestData(self, params, post_data=None):
            seen.append(params)
            self.meta = {"status_code": 200}
            with urlopen("http://127.0.0.1:%d/" % server.port, timeout=params["timeout"]) as r:
                return r.read().decode()
    return Common()


@pytest.fixture()
def ns_logs():
    return _load()


def test_trickling_server_is_given_up(ns_logs):
    ns, logs = ns_logs
    server = _Server("trickle")
    seen = []
    try:
        common = _common(ns, server, seen)
        start = time.time()
        out = common._getURLRequestDataDeadline({"timeout": 1, "url": "https://www.faselhd.cc/main"})
        took = time.time() - start
    finally:
        server.close()
    assert out is None
    assert 1.8 < took < 4  # 2 x timeout, although every byte came well within the 1 s socket timeout
    assert ns["_givenUp"](seen[0])  # the request still running must not save its cookie jar any more
    assert common.meta == {}  # the given-up request's meta is not taken over
    assert any("given up" in m for m in logs)


def test_quick_answer_comes_through(ns_logs):
    ns, logs = ns_logs
    server = _Server("ok")
    seen = []
    try:
        common = _common(ns, server, seen)
        out = common._getURLRequestDataDeadline({"timeout": 5, "url": "http://x/"})
    finally:
        server.close()
    assert out == "hello"
    assert common.meta == {"status_code": 200}
    assert not ns["_givenUp"](seen[0])


def test_http_error_is_raised_to_the_caller(ns_logs):
    ns, logs = ns_logs
    server = _Server("403")
    try:
        common = _common(ns, server, [])
        with pytest.raises(HTTPError) as err:
            common._getURLRequestDataDeadline({"timeout": 5, "url": "http://x/"})
    finally:
        server.close()
    assert err.value.code == 403
    assert err.value.headers.get("cf-mitigated") == "challenge"  # getPage reads the protection from it


def test_given_up_without_event(ns_logs):
    ns, _logs = ns_logs
    assert not ns["_givenUp"]({})
