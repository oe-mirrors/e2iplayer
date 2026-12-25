# Answers a host keeps, texts it reads for a list and what it writes into the log.
import os

import pytest

from host_stub_loader import loadHost


@pytest.mark.parametrize("name, cls", [("xtream", "XtreamApiHost"), ("stalker", "StalkerPortalHost")])
def test_expired_answers_are_dropped(name, cls):
    module = loadHost(name)
    host = getattr(module, cls)()
    now = [1000.0]
    module.time = type("Time", (object,), {"time": staticmethod(lambda: now[0])})
    host.cache = {}
    assert host.cached("a", 10, lambda: 1) == 1
    now[0] += 5
    assert host.cached("b", 60, lambda: 2) == 2
    assert host.cached("a", 10, lambda: 9) == 1
    now[0] += 5
    assert host.cached("c", 60, lambda: 3) == 3
    assert sorted(host.cache) == ["b", "c"]


def test_xtream_mask_does_not_read_the_accounts():
    host = loadHost("xtream").XtreamApiHost()
    host.getAccounts = lambda: pytest.fail("the account files are read for a log line")
    acc = {"user": "me@home", "pwd": "pass word"}
    masked = host.mask(acc, "http://x/live/me%40home/pass%20word/1.ts?username=me@home&password=pass%20word&a=1")
    assert masked == "http://x/live/***/***/1.ts?username=***&password=***&a=1"


def test_mp3quran_refresh_asks_again():
    module = loadHost("mp3quran")
    host = module.MP3Quran()
    module.CBaseHostClass.handleService = lambda *args: None
    module.CBaseHostClass.endHandleService = lambda *args: None
    module.isJumpItem = lambda item: False
    host.currItem = {"name": "category", "category": "none"}
    host._cache = {"u": 1}
    host.handleService(0, 0)
    assert host._cache == {"u": 1}
    host.handleService(0, 1)
    assert host._cache == {}


def test_localmedia_text_of_a_row(tmp_path):
    module = loadHost("localmedia")
    desc = module.LocalMedia._sidecarDesc
    module.ReadTextFile = lambda path: pytest.fail("the whole file is read")
    movie = str(tmp_path / "Film.mkv")
    assert desc(movie) == ""
    text = os.path.splitext(movie)[0] + ".txt"
    with open(text, "wb") as f:
        f.write(b"\xef\xbb\xbf" + u"Zeile \u00fc\r\nzwei\n".encode("utf-8"))
    assert desc(movie) == u"Zeile \u00fc[/br]zwei"
    for char in (u"a", u"\u00fc", u"\u0641", u"\U0001f600"):
        with open(text, "wb") as f:
            f.write((u"x" + char * 5000).encode("utf-8"))
        assert desc(movie) == u"x" + char * 399 + u"..."


def test_localmedia_log_does_not_carry_the_group():
    module = loadHost("localmedia")
    lines = []
    module.printDBG = lines.append
    host = module.LocalMedia()
    host._getPage = lambda items, page: ([], 1, 1)
    host._getChildItem = dict
    host.listM3uGroups({"f_group": "News", "f_group_items": [{"title": "channel"}], "f_base_url": ""})
    assert lines and not [x for x in lines if "channel" in x]
