# kinox.to: the hoster behind /redirect/<id> comes from the user's browser (MyE2i), a mirror without that page needs none
import json
import re
import sys
from base64 import b64encode
from unittest import mock

import pytest

from host_stub_loader import loadHost

PAGE = "https://kinox.to/Stream/Film.html"
MIRROR = "https://kinox.to/aGET/Mirror/Film&Hoster=92"
GATE = "https://kinox.to/redirect/123?t=ab"
HOSTER = "https://voe.sx/e/abc123"


def _answer(url):
    return b64encode(json.dumps({"url": url}).encode()).decode()


@pytest.fixture
def kinox(monkeypatch):
    module = loadHost("kinox")
    host = module.Kinox()
    host.up = mock.MagicMock()
    host.up.checkHostSupport.side_effect = lambda url: int("voe.sx" in url)
    host.cm.isValidUrl = lambda url: str(url).startswith("http")
    host.cm.ph.getSearchGroups = lambda data, pattern, *args: [(re.findall(pattern, data) or [""])[0]]
    host.getFullUrl = lambda url, *args: url if url.startswith("http") else "https://kinox.to" + url
    host.stream = '<iframe src="/redirect/123?t=ab"></iframe>'
    host.getPage = lambda *args: (True, json.dumps({"Stream": host.stream, "HosterHome": "https://voe.sx/"}))
    solver = mock.MagicMock()
    monkeypatch.setitem(sys.modules, "Plugins.Extensions.IPTVPlayer.libs.recaptcha_mye2i", solver)
    monkeypatch.setattr(module, "decorateResolvedLinkItems", lambda links, sidecar: links)
    monkeypatch.setattr(module, "SetIPTVPlayerLastHostError", mock.MagicMock())
    monkeypatch.setattr(module, "b64Decode", lambda text: __import__("base64").b64decode(text).decode())
    monkeypatch.setattr(module, "_jsonLoads", json.loads)
    host.up.getVideoLinkExt.side_effect = lambda url: [{"name": "v", "url": str(url)}]
    return module, host, solver.UnCaptchaReCaptcha.return_value.processCaptcha


def test_gate_is_solved_in_the_browser_once(kinox):
    module, host, ask = kinox
    ask.return_value = _answer(HOSTER)
    for _i in range(2):
        assert host.getVideoLinks(module.strwithmeta(MIRROR, {"Referer": PAGE}))[0]["url"] == HOSTER
    assert ask.call_count == 1
    assert ask.call_args[0][1] == MIRROR and ask.call_args[1]["captchaType"] == "NAV"
    job = json.loads(ask.call_args[1]["captchaData"])
    assert job["load"] == 1
    answer = '{"Stream":"<iframe src=\\"\\/redirect\\/123?t=17\\"\\" width=1>"}'.replace("\\/", "/")
    assert re.search(job["open"], answer).group(0) == "/redirect/123?t=17"


@pytest.mark.parametrize("answer", ["", "no base64 json", _answer("")])
def test_cancelled_gate_gives_a_message(kinox, answer):
    module, host, ask = kinox
    ask.return_value = answer
    assert host.getVideoLinks(module.strwithmeta(MIRROR, {"Referer": PAGE})) == []
    assert ask.call_count == 1 and module.SetIPTVPlayerLastHostError.called and not host.solvedLinks


def test_changing_domain_of_the_hoster_becomes_its_main_domain(kinox):
    module, host, ask = kinox
    ask.return_value = _answer("https://ogbnequ.vip/e/abc123")
    assert host.getVideoLinks(module.strwithmeta(MIRROR, {"Referer": PAGE}))[0]["url"] == HOSTER
    assert host.solvedLinks == {MIRROR: HOSTER}


def test_advert_address_is_not_kept(kinox):
    module, host, ask = kinox
    ask.return_value = _answer("https://advert.example/landing1")
    host.getVideoLinks(module.strwithmeta(MIRROR, {"Referer": PAGE}))
    assert not host.solvedLinks


def test_mirror_without_gate_asks_nobody(kinox):
    module, host, ask = kinox
    host.stream = '<iframe src="%s"></iframe>' % HOSTER
    assert host.getVideoLinks(module.strwithmeta(MIRROR, {"Referer": PAGE}))[0]["url"] == HOSTER
    assert not ask.called


@pytest.mark.parametrize("url, found", [
    (HOSTER, True), ("https://vidara.to/e/x?t=1", True), (GATE, False), ("https://www.kinox.to/Stream/a.html", False),
    ("https://kinox.to/", False), ("https://other.example/", False)])
def test_pattern_takes_only_foreign_pages(kinox, url, found):
    assert bool(re.search(kinox[0].NAV_JOB["pattern"], url)) == found
