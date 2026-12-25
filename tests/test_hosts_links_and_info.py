# Links, lists and INFO fields of single hosts.
import json
from unittest import mock

import pytest

from host_stub_loader import loadHost


@pytest.mark.parametrize("preferHls, protocol, isHls", [(True, "HTTPS", False), (False, "HLS", True)])
def test_playrtsiw_other_protocol_is_complete(preferHls, protocol, isHls):
    # the video has nothing of the protocol chosen in the settings
    module = loadHost("playrtsiw")
    module.config.plugins.iptvplayer.playrtsiw_hls.value = preferHls
    host = module.PlayRTSIW()
    host._akamaiToken = lambda url: url + "?token"
    host.up.decorateUrl = lambda url, meta: (url, meta)
    host._json = lambda url: {"chapterUrn": "u", "chapterList": [{
        "urn": "u", "subtitleList": [{"url": "https://s/x.vtt", "format": "VTT"}],
        "resourceList": [{"url": "https://s/x", "protocol": protocol, "quality": "HD", "tokenType": "AKAMAI"}]}]}
    links = host.getLinksForVideo({"urn": "urn:srf:video:1", "live": True})
    assert [x["url"][0] for x in links] == ["https://s/x?token"]
    meta = links[0]["url"][1]
    assert meta["external_sub_tracks"] and meta.get("iptv_proto") == ("m3u8" if isHls else None)


def test_playrtsiw_setting_still_chooses():
    module = loadHost("playrtsiw")
    host = module.PlayRTSIW()
    host.up.decorateUrl = lambda url, meta: url
    host._json = lambda url: {"chapterUrn": "u", "chapterList": [{"urn": "u", "resourceList": [
        {"url": "https://s/a.mp4", "protocol": "HTTPS"}, {"url": "https://s/b.m3u8", "protocol": "HLS"}]}]}
    for preferHls, url in ((True, "https://s/b.m3u8"), (False, "https://s/a.mp4")):
        module.config.plugins.iptvplayer.playrtsiw_hls.value = preferHls
        assert [x["url"] for x in host.getLinksForVideo({"urn": "urn:srf:video:1", "live": True})] == [url]


def test_stalker_failed_server_page_keeps_the_page_count():
    module = loadHost("stalker")
    host = module.StalkerPortalHost()
    pages = {"1": {"data": [{"id": n} for n in range(14)], "total_items": 1400, "max_page_items": 14}}
    host.apiCached = lambda acc, query, *args: pages.get(dict(query)["p"])
    rows, lastPage = host.pagedList({}, [], 1)
    assert len(rows) == 14 and lastPage == (100 + module.SERVER_PAGES - 1) // module.SERVER_PAGES
    assert host.pagedList({}, [], 2) == (None, 0)


def test_majedkoora_info_fields():
    host = loadHost("majedkoora").MajedKoora()
    host._findMatch = lambda cItem: {"home_team": {"name": "A"}, "away_team": {"name": "B"}, "tournament": {"name": "Cup"},
                                     "broadcast": {"channel": "One", "commentator": "Someone"}, "stadium": "Arena"}
    article = host.getArticleContent({"title": "A - B"})[0]
    assert article["other_info"] == {"station": "One"}
    for text in ("Cup", "Someone", "Arena"):
        assert text in article["text"]


def test_movizland_seasons_of_one_show_have_own_watched_keys():
    host = loadHost("movizland").MovizLand()
    keys = [host._getWatchedKeyForItem(dict({"category": "mz_series", "s_title": "Show"}, **x)) for x in ({}, {"s_season": 1}, {"s_season": 2})]
    assert len(set(keys)) == 3


def _rtbf(answers):
    module = loadHost("rtbfbe")
    host = module.RTBFBE()
    host.tryTologin = lambda: False
    host.loggedIn = False
    host._embed = lambda cItem: ("asset", {})
    tokens = []

    def getJson(url, params=None, post=None):
        if "/play" in url:
            return answers.pop(0)
        tokens.append("t%d" % len(tokens))
        return {"sessionToken": tokens[-1]}

    host._getJson = getJson
    return host, tokens


GOOD = {"formats": [{"format": "HLS", "mediaLocator": "https://x/a.m3u8"}]}


def test_rtbfbe_expired_session_is_renewed_once():
    host, tokens = _rtbf([GOOD, {"message": "INVALID_SESSION_TOKEN"}, GOOD, None, None])
    assert host.getLinksForVideo({"url": "1"}) and len(tokens) == 1
    assert host.getLinksForVideo({"url": "2"}) and len(tokens) == 2
    assert host.getLinksForVideo({"url": "3"}) == [] and len(tokens) == 3


def test_rtbfbe_other_refusal_is_not_repeated():
    host, tokens = _rtbf([GOOD, {"message": "NOT_ENTITLED"}])
    host.getLinksForVideo({"url": "1"})
    assert host.getLinksForVideo({"url": "2"}) == [] and len(tokens) == 1


@pytest.mark.parametrize("name, url", [("plain.mp3", "plain.mp3"), ("a b #1 50%?.mp3", "a%20b%20%231%2050%25%3F.mp3")])
def test_radioe_archive_file_names(name, url):
    host = loadHost("radioe").RadioECtWs()
    host.getJson = lambda url: {"files": [{"name": name, "format": "VBR MP3", "source": "original", "size": "1"}]}
    host._isDead = lambda url: False
    host.listEpisodesArchive({"url": "https://archive.org/details/ident", "title": "P"})
    assert host.currList[0]["url"] == "https://archive.org/download/ident/" + url


def test_plutotv_episode_number_is_shown():
    host = loadHost("plutotv").PlutoTV()
    host._api = mock.MagicMock(return_value=[])
    item = {"kind": "episode", "item_id": "1", "title": "Pilot", "season": "1", "episode": "2", "desc": "x[/br]Story"}
    article = host.getArticleContent(item)[0]
    assert article["text"] == "S01E02[/br]Story" and "season" not in article["other_info"]
    assert host.getArticleContent(dict(item, title="Show - S01E02 - Pilot"))[0]["text"] == "Story"


def test_greektv_show_name_is_shown():
    host = loadHost("greektv").GreekTV()
    host.getPage = lambda url, *args: (True, "")
    host._metaInfo = lambda data: ("Part 1", "Story", "")
    host._ant1PlayerData = lambda cid, url: json.loads('{"title": "Part 1", "Show": "The Show"}')
    text, info = host._ant1Info({"type": "video", "cid": "1", "url": "https://x/watch/1"})[1::2]
    assert text == "The Show[/br]Story" and "program" not in info
