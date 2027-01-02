# Offline tests for IPTVPlayer/libs/recaptcha_mye2i.py: one MyE2i window at a time, none in a run that must not wait for a browser
import importlib.util
import os
import sys
import threading
import time
import types

import pytest

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "IPTVPlayer")
PKG = "Plugins.Extensions.IPTVPlayer"


class _Session(object):
    # stands in for MainSessionWrapper: notes the windows that are open at the same time
    now, most, opened, answer = 0, 0, [], ("token",)

    def waitForFinishOpen(self, screen, **kwargs):
        cls = _Session
        cls.now += 1
        cls.most = max(cls.most, cls.now)
        cls.opened.append(kwargs["referer"])
        time.sleep(0.05)
        cls.now -= 1
        return cls.answer


@pytest.fixture
def mye2i(monkeypatch):
    def module(name, **attrs):
        mod = types.ModuleType(name)
        mod.__path__ = []
        mod.__dict__.update(attrs)
        monkeypatch.setitem(sys.modules, name, mod)
    for name in ("Plugins", "Plugins.Extensions", PKG, PKG + ".components", PKG + ".libs", PKG + ".tools"):
        module(name)
    module(PKG + ".components.iptvplayerinit", TranslateTXT=lambda text: text)
    module(PKG + ".components.asynccall", MainSessionWrapper=_Session, IsThreadTerminated=lambda: threading.current_thread()._iptvplayer_ext["terminated"])
    module(PKG + ".components.recaptcha_mye2i_widget", UnCaptchaReCaptchaMyE2iWidget=object)
    module(PKG + ".tools.iptvtools", printDBG=lambda text: None)
    _Session.now, _Session.most, _Session.opened, _Session.answer = 0, 0, [], ("token",)
    spec = importlib.util.spec_from_file_location("mye2i_under_test", os.path.join(ROOT, "libs", "recaptcha_mye2i.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _ask(mye2i, url):
    return mye2i.UnCaptchaReCaptcha().processCaptcha("1", url, captchaType="CF")


def _inThread(function, **attrs):
    result = []
    thread = threading.Thread(target=lambda: result.append(function()))
    thread.__dict__.update(attrs)
    thread.start()
    return thread, result


def test_windows_open_one_after_the_other(mye2i):
    threads = [_inThread(lambda i=i: _ask(mye2i, "https://site%d/" % i)) for i in range(4)]
    for thread, _result in threads:
        thread.join(5)
    assert [result for _thread, result in threads] == [["token"]] * 4
    assert _Session.most == 1 and len(_Session.opened) == 4


def test_a_terminated_thread_stops_waiting(mye2i):
    with mye2i._windowLock:
        thread, result = _inThread(lambda: _ask(mye2i, "https://site/"), _iptvplayer_ext={"terminated": True})
        thread.join(5)
        assert result == [""] and _Session.opened == []
    assert _ask(mye2i, "https://site/") == "token"  # the lock is free again


def test_web_interface_does_not_wait_for_the_window(mye2i):
    with mye2i._windowLock:
        thread, result = _inThread(lambda: _ask(mye2i, "https://site/"), e2iWebNotices=[])
        thread.join(5)
        assert result == ["token"]
    assert not mye2i._windowLock.locked()


def test_run_without_windows(mye2i):
    run = {"open": False, "sites": []}
    thread, result = _inThread(lambda: _ask(mye2i, "https://site/a"), e2iMyE2iRun=run)
    thread.join(5)
    assert result == [""] and _Session.opened == [] and run["sites"] == ["https://site/a"]


def test_cancelled_window_is_not_opened_again_for_the_site(mye2i):
    _Session.answer = ()
    run = {"open": True, "sites": []}
    thread, result = _inThread(lambda: [_ask(mye2i, "https://site/a"), _ask(mye2i, "https://site/b")], e2iMyE2iRun=run)
    thread.join(5)
    assert result == [["", ""]] and _Session.opened == ["https://site/a"] and run["open"] is False


def test_window_waiting_for_its_turn_stays_closed_after_a_cancel(mye2i):
    # global search: the helpers share one run, the second one already waits while the first window is cancelled
    run = {"open": True, "sites": []}
    with mye2i._windowLock:
        thread, result = _inThread(lambda: _ask(mye2i, "https://site/b"), e2iMyE2iRun=run)
        time.sleep(0.1)
        run["open"] = False
    thread.join(5)
    assert result == [""] and _Session.opened == [] and not mye2i._windowLock.locked()
