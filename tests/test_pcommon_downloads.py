# File downloads of pCommon (saveWebFile): what stops a transfer on purpose is told apart from what makes the file
# unusable, on the pycurl path (fake pycurl) and on the urllib path (a server on localhost). Also the cache of the
# parsed cookie files and the parameters getPage() must not share between callers.
import gzip
import http.cookiejar
import http.server
import os
import threading

import pytest

from test_impersonate import pc  # noqa: F401 - the real pCommon with stubbed enigma2 modules

JPEG = b"\xff\xd8\xff" + b"x" * 500


class _CurlError(Exception):
    pass


class _Curl(object):
    """answer: dict(status, headers, chunks); works like libcurl: a callback that returns 0 stops with error 23"""

    def __init__(self, answer):
        self.answer, self.options = answer, {}

    def setopt(self, option, value):
        self.options[option] = value

    def reset(self):
        self.options = {}

    def close(self):
        pass

    def getinfo(self, name):
        return {"HTTP_CODE": self.answer.get("status", 200), "EFFECTIVE_URL": "http://a.example/f",
                "SIZE_DOWNLOAD": sum(len(c) for c in self.answer["chunks"])}.get(name, 0)

    def perform(self):
        lines = ["HTTP/1.1 %d X\r\n" % self.answer.get("status", 200)]
        lines += ["%s: %s\r\n" % item for item in self.answer.get("headers", {}).items()] + ["\r\n"]
        for line in lines:
            if self.options["HEADERFUNCTION"](line.encode()) == 0:
                raise _CurlError(23, "Failed writing header")
        for chunk in self.answer["chunks"]:
            if "WRITEFUNCTION" not in self.options:
                self.options["WRITEDATA"].write(chunk)
            elif self.options["WRITEFUNCTION"](chunk) == 0:
                raise _CurlError(23, "Failed writing body")


class _Pycurl(object):
    error = _CurlError
    E_WRITE_ERROR = 23

    def __init__(self, answer):
        self.Curl = lambda: _Curl(answer)

    def __getattr__(self, name):
        return name


@pytest.fixture
def curl(pc, monkeypatch, tmp_path):  # noqa: F811
    def load(answer, params=None):
        monkeypatch.setattr(pc, "pycurl", _Pycurl(answer), raising=False)
        monkeypatch.setattr(pc.common, "usePyCurl", lambda self: True)
        path = str(tmp_path / "file.bin")
        return pc.common().saveWebFile(path, "http://a.example/f", params or {}), path
    return load


def test_curl_whole_file(curl):
    ret, path = curl({"headers": {"Content-Type": "image/jpeg"}, "chunks": [JPEG[:2], JPEG[2:]]},
                     {"maintype": "image", "check_first_bytes": [b"\xff\xd8", b"\x89PNG"]})
    assert ret["sts"] is True and ret["fsize"] == len(JPEG)
    with open(path, "rb") as f:
        assert f.read() == JPEG


@pytest.mark.parametrize("answer, params", [
    ({"headers": {"Content-Type": "text/html"}, "chunks": [b"<html>"]}, {"maintype": "image"}),
    ({"headers": {"Content-Type": "image/svg"}, "chunks": [b"<svg>"]}, {"maintype": "image", "subtypes": ["jpeg", "png"]}),
    ({"headers": {"Content-Type": "image/jpeg"}, "chunks": [b"<html>"]}, {"check_first_bytes": [b"\xff\xd8"]}),
    ({"status": 404, "chunks": [b"not found"]}, {}),
    ({"status": 200, "chunks": []}, {}),
])
def test_curl_refused_answer_is_no_success(curl, answer, params):
    # 404 is in the default "ignore_http_code_ranges": only the pages of a site may use that, a file is missing
    ret, _path = curl(answer, params)
    assert ret["sts"] is False and ret["reason"]


@pytest.mark.parametrize("method", ["write", "close"])
def test_curl_full_disk_is_no_success(curl, pc, monkeypatch, method):  # noqa: F811
    real = open

    class _FullDisk(object):
        def __init__(self, f):
            self.f = f

        def __getattr__(self, name):
            return getattr(self.f, name)

        def write(self, data):
            if method == "write":
                raise OSError(28, "No space left on device")
            return self.f.write(data)

        def close(self):
            self.f.close()
            if method == "close":
                raise OSError(28, "No space left on device")

    monkeypatch.setattr(pc, "open", lambda name, mode="r", *a, **k: _FullDisk(real(name, mode, *a, **k)) if str(name).endswith("file.bin") and "w" in mode
                        else real(name, mode, *a, **k), raising=False)
    ret, _path = curl({"chunks": [JPEG]})
    assert ret["sts"] is False and "No space left" in ret["reason"]


@pytest.mark.parametrize("size", [0, 5])
def test_curl_wanted_stop_stays_a_success(pc, monkeypatch, size):  # noqa: F811
    monkeypatch.setattr(pc, "pycurl", _Pycurl({"headers": {"Content-Type": "video/mp4"}, "chunks": [b"0123456789", b"0123456789"]}), raising=False)
    monkeypatch.setattr(pc.common, "usePyCurl", lambda self: True)
    cm = pc.common()
    sts, _data = cm.getPage("http://a.example/f", {"max_data_size": size})
    assert sts is True and cm.meta["content-type"] == "video/mp4" and "abort_reason" not in cm.meta


def test_first_bytes_list_of_the_caller_is_kept(curl):
    first = [b"\xff\xd8", b"\x89PNG"]
    curl({"headers": {}, "chunks": [JPEG]}, {"check_first_bytes": first})
    assert first == [b"\xff\xd8", b"\x89PNG"]


class _Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        body, length, extra = JPEG, len(JPEG), []
        if self.path == "/short":
            length += 100  # the connection breaks off before the end
        elif self.path == "/gzip":
            body = gzip.compress(JPEG)
            length, extra = len(body), [("Content-Encoding", "gzip")]
        elif self.path == "/nolength":
            length = None
        elif self.path == "/badlength":
            length = "x"
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        for item in extra:
            self.send_header(*item)
        if length is not None:
            self.send_header("Content-Length", str(length))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def server():
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield "http://127.0.0.1:%d" % httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


@pytest.mark.parametrize("name", ["whole", "gzip", "nolength", "badlength"])
def test_urllib_whole_file(pc, server, tmp_path, name):  # noqa: F811
    path = str(tmp_path / "pic.bin")
    ret = pc.common().saveWebFile(path, "%s/%s" % (server, name), {"maintype": "image"})
    assert ret["sts"] is True, ret
    with open(path, "rb") as f:
        assert f.read() == JPEG


def test_urllib_broken_off_download_is_no_success(pc, server, tmp_path):  # noqa: F811
    path = str(tmp_path / "pic.bin")
    ret = pc.common().saveWebFile(path, server + "/short", {"maintype": "image"})
    assert ret["sts"] is False and ret["reason"]
    assert not os.path.exists(path)
    # a caller that knows the site's header to be wrong
    assert pc.common().saveWebFile(path, server + "/short", {"ignore_content_length": True})["sts"] is True


def test_getpage_leaves_the_params_of_the_caller_alone(pc, server):  # noqa: F811
    params = {"header": {"User-Agent": "x"}}
    assert pc.common().getPage(server + "/whole", params)[0]
    assert params == {"header": {"User-Agent": "x"}}
    assert pc.common.getPage.__defaults__[0] == {}


def _jar(path, value, expires=4102444800, name="id"):
    jar = http.cookiejar.MozillaCookieJar()
    jar.set_cookie(http.cookiejar.Cookie(0, name, value, None, False, ".a.example", True, True, "/", True, False, expires, False, None, None, {}))
    jar.save(path, ignore_discard=True, ignore_expires=True)


def test_cookie_file_is_parsed_once(pc, tmp_path, monkeypatch):  # noqa: F811
    path = str(tmp_path / "site.cookie")
    _jar(path, "one")
    cm, parsed = pc.common(), []
    real = pc.common.getCookie
    monkeypatch.setattr(pc.common, "getCookie", lambda self, *a, **k: parsed.append(1) or real(self, *a, **k))
    for _i in range(50):
        assert "id=one" in cm.getCookieHeader(path)
    assert len(parsed) == 1
    # the caller may change what it got
    cm.getCookieItems(path)["id"] = "changed"
    assert cm.getCookieItems(path) == {"id": "one"}


def test_cookie_file_change_is_noticed(pc, tmp_path):  # noqa: F811
    # same size, same file time: two answers within one tick of the file system's clock
    path = str(tmp_path / "site.cookie")
    cm = pc.common()
    _jar(path, "one")
    os.utime(path, (1000000000, 1000000000))
    assert cm.getCookieItems(path) == {"id": "one"}
    _jar(path, "two")
    os.utime(path, (1000000000, 1000000000))
    assert cm.getCookieItems(path) == {"id": "two"}
    os.remove(path)
    assert cm.getCookieItems(path) == {}


def test_cached_cookie_expires(pc, tmp_path, monkeypatch):  # noqa: F811
    path = str(tmp_path / "site.cookie")
    now = pc.time.time()
    _jar(path, "one", expires=int(now) + 100)
    cm = pc.common()
    assert cm.getCookieItems(path) == {"id": "one"}
    monkeypatch.setattr(pc.time, "time", lambda: now + 200)
    assert cm.getCookieItems(path) == {}


def test_secrets_of_requests_are_not_logged(pc, server):  # noqa: F811
    cm = pc.common()
    cm.getPage(server + "/whole", {"header": {"User-Agent": "x", "Cookie": "session=COOKIESECRET", "X-API-Key": "KEYSECRET"},
                                   "use_cookie": True, "cookie_items": {"sid": "ITEMSECRET"}, "cookiefile": "none"},
               {"userpassword": "PWSECRET", "password_login": "PW2SECRET", "login": "me"})
    log = "\n".join(pc.logs)
    assert "session=***" in log and "SECRET" not in log


def test_curl_impersonate_command_line(pc):  # noqa: F811
    args = pc.ci.buildArgs("/usr/bin/ci", "chrome150", "https://a.example/", {"Cookie": "a=HIDE1; b=HIDE2", "Authorization": "Bearer HIDE3", "Referer": "r"},
                           cookieIn="/tmp/in", cookieString="cf=HIDE4", proxy="http://user:HIDE@5@p:1", headerFile="/tmp/h")
    line = " ".join(pc.ci.loggableArgs(args))
    assert "HIDE" not in line
    for part in ("Cookie: a=***; b=***", "-b /tmp/in", "-b cf=***", "-x http://***@p:1", "Referer: r", "Authorization: ***"):
        assert part in line
