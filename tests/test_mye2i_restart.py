# Offline tests: the result of an earlier MyE2i job (scripts/mye2iserver.py) and the restart in the window on the box
import base64
import http.client
import importlib.util
import json
import os
import socket
import subprocess
import sys
import threading
import time
import types

import pytest

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "IPTVPlayer")
PKG = "Plugins.Extensions.IPTVPlayer"


class _Server(object):
    def __init__(self, port, token="", siteKey="2"):
        self.port = port
        data = {"siteKey": siteKey, "siteUrl": "https://site/", "captchaType": "CF", "token": token, "pin": ""}
        payload = base64.b64encode(json.dumps(data).encode()).decode()
        self.errors = []
        self.proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "scripts", "mye2iserver.py"), payload, "127.0.0.1", str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        self.reader = threading.Thread(target=lambda: self.errors.extend(self.proc.stderr), daemon=True)
        self.reader.start()
        for _i in range(100):
            try:
                self.get("/version")
                return
            except OSError:
                time.sleep(0.1)
        raise AssertionError("server did not start")

    def get(self, path, method="GET", body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, path, body=body)
            answer = conn.getresponse()
            return answer.status, answer.read().decode("utf-8")
        finally:
            conn.close()

    def stop(self):
        self.proc.kill()
        self.proc.wait()
        self.reader.join(5)
        self.proc.stderr.close()
        return "".join(self.errors)


@pytest.fixture
def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _result(job):
    return base64.urlsafe_b64encode(json.dumps({"url": "https://site/#e2itcf_sep_c=%s" % job, "cookie": []}).encode()).decode().replace("-", "%2B").replace("_", "%2F")


def test_result_of_an_older_job_is_refused_and_said_so(port):
    server = _Server(port)
    try:
        assert server.get("/response?c=1&token=" + _result(1)) == (200, "OLD_JOB")
        assert server.get("/response?c=1", "POST", _result(1).replace("%2B", "+").replace("%2F", "/")) == (200, "OLD_JOB")
        assert server.get("/response?c=1&token=" + _result(2)) == (200, "OK")
        assert server.get("/response?c=1&token=captcha-token") == (200, "OK")
        assert server.get("/response?c=1") == (200, "OK")
    finally:
        errors = server.stop()
    assert errors.count('"captcha_result"') == 2
    assert errors.count("result of an older job - reload the start page") == 2


def test_every_run_has_its_own_job_and_the_page_asks_for_it(port):
    jobs = []
    for _i in range(2):
        server = _Server(port, siteKey="same")
        try:
            status, job = server.get("/job?t=&_=1")
            assert status == 200 and len(job) == 16
            assert "var job = '%s'" % job in server.get("/e2it.html")[1]
            jobs.append(job)
        finally:
            assert "/job" not in server.stop()  # asked every 3 s: not in the log
    assert jobs[0] != jobs[1]


def test_job_is_only_told_to_the_own_session(port):
    server = _Server(port, token="new")
    try:
        assert server.get("/job?t=old")[0] == 403
        assert server.get("/job?t=new")[0] == 200
    finally:
        server.stop()


class _Any(object):
    def __init__(self, *args, **kwargs):
        self.text, self.calls = "", []

    def __getattr__(self, name):
        return lambda *args, **kwargs: self.calls.append(name)

    def setText(self, text):
        self.text = text


class _Screen(dict):
    def __init__(self, session):
        self.onShown, self.onClose, self.onLayoutFinish, self.closed = [], [], [], []

    def setTitle(self, title):
        pass

    def close(self, *args):
        self.closed.append(args)


class _Container(object):
    def __init__(self):
        self.commands, self.alive, self.ctrlC = [], False, 0
        self.appClosed = self.stderrAvail = self.stdoutAvail = None

    def execute(self, cmd):
        self.commands.append(cmd)
        self.alive = True

    def running(self):
        return self.alive

    def sendCtrlC(self):
        self.ctrlC += 1


@pytest.fixture
def window(monkeypatch):
    def module(name, **attrs):
        mod = types.ModuleType(name)
        mod.__path__ = []
        mod.__dict__.update(attrs)
        monkeypatch.setitem(sys.modules, name, mod)

    def load(name):
        spec = importlib.util.spec_from_file_location("%s.components.%s" % (PKG, name), os.path.join(ROOT, "components", name + ".py"))
        mod = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, spec.name, mod)
        spec.loader.exec_module(mod)
        return mod
    for name in ("Plugins", "Plugins.Extensions", PKG, PKG + ".libs", PKG + ".tools", PKG + ".p2p3", "Components", "Components.Sources", "Screens", "Tools"):
        module(name)
    option = types.SimpleNamespace(value="", getText=lambda: "")
    options = types.SimpleNamespace(mye2i_security=option, mye2i_browser=option, mye2i_launcher_uri=option, mye2i_close_start_page=option)
    chrome = types.SimpleNamespace(getIconBase=lambda: "", build_header_auto=lambda **kw: "", build_footer_auto=lambda *a, **kw: "")
    module(PKG + ".components", skinchrome=chrome)
    module(PKG + ".components.iptvplayerinit", TranslateTXT=lambda text: text, GetIPTVPlayerActiveHostName=lambda: "host")
    module(PKG + ".libs.web_qr", make_qr_png=lambda *a, **kw: None)
    module(PKG + ".libs.mye2i_launcher", getLauncherUrl=lambda url, *a: url)
    module(PKG + ".p2p3.manipulateStrings", ensure_str=lambda s: s if isinstance(s, str) else s.decode(), ensure_binary=lambda s: s.encode())
    module(PKG + ".tools.iptvtools", printDBG=lambda t: None, printExc=lambda *a: None, rm=lambda p: None, GetTmpDir=lambda n="": "/tmp/" + n, GetPyScriptCmd=lambda n: n,
           get_ip=lambda: "10.0.0.2", is_port_in_use=lambda ip, port: False, eConnectCallback=lambda signal, callback: callback)
    module("enigma", eConsoleAppContainer=_Container, eTimer=lambda: types.SimpleNamespace(timeout=None, start=lambda *a: None, stop=lambda: None))
    module("Components.ActionMap", ActionMap=lambda contexts, actions, prio: actions)
    module("Components.config", config=types.SimpleNamespace(plugins=types.SimpleNamespace(iptvplayer=options)))
    module("Components.Label", Label=_Any)
    module("Components.Pixmap", Pixmap=_Any)
    module("Components.Sources.StaticText", StaticText=_Any)
    module("Screens.MessageBox", MessageBox=_Any)
    module("Screens.Screen", Screen=_Screen)
    module("Tools.LoadPixmap", LoadPixmap=lambda path: None)
    load("captchascriptwidget")
    win = load("recaptcha_mye2i_widget").UnCaptchaReCaptchaMyE2iWidget(None, "title", 1.5, "https://site/", "CF")
    win.onStart()
    return win


def _settings(cmd):
    return json.loads(base64.b64decode(cmd.split('"')[1]))


def _send(win, **line):
    win._scriptStderrAvail(("\n%s\n" % json.dumps(line)).encode())


def test_restart_waits_for_the_old_server_and_takes_a_new_job(window):
    console = window.workconsole["console"]
    assert _settings(console.commands[0])["siteKey"] == 1.5
    window["helpactions"]["green"]()
    window["helpactions"]["green"]()  # a second press while it ends
    assert console.ctrlC == 1 and len(console.commands) == 1
    console.alive = False
    window._scriptClosed(-1)
    assert window.workconsole["console"] is console and len(console.commands) == 2
    assert _settings(console.commands[1])["siteKey"] > 1.5
    assert window.closed == [] and "10.0.0.2:9001" in window["console"].text


def test_restart_after_the_script_failed(window):
    console = window.workconsole["console"]
    console.alive = False
    window._scriptClosed(1)
    assert "Error code: 1" in window["console"].text
    window["helpactions"]["green"]()
    assert console.ctrlC == 0 and len(console.commands) == 2


def test_no_restart_once_the_result_is_there(window):
    console = window.workconsole["console"]
    window["helpactions"]["green"]()
    _send(window, type="captcha_result", data="abc")  # came while the old server ended
    window._scriptClosed(-1)
    window["helpactions"]["green"]()
    assert len(console.commands) == 1 and window.result == "abc" and window.closed == []


def test_captcha_job_keeps_the_key_of_the_site(window):
    window.captchaType, window.sitekey = "cf_re", "0xKEY"
    window.workconsole["console"].alive = False
    window["helpactions"]["green"]()
    assert _settings(window.workconsole["console"].commands[-1])["siteKey"] == "0xKEY"


def test_note_of_the_server_keeps_the_address(window):
    _send(window, type="status", data="a note")
    assert window["console"].text == "http://10.0.0.2:9001\n\na note"


def test_script_ends_normally(window):
    window._scriptClosed(0)
    assert window.closed == [("",)]
