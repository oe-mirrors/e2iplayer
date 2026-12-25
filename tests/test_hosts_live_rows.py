# A row of a live channel / radio station must carry "live" (iptvdm/batchdownload.isLiveRow): without it the batch download
# queues a stream that never ends and the list shows the video icon. The rows are built by the real host code, offline.
from unittest import mock

import pytest

from host_stub_loader import loadHost


def _host(name, cls):
    module = loadHost(name)
    host = getattr(module, cls)()
    host.isLive = module.batchdownload.isLiveRow
    return module, host


def _allLive(host, count=1):
    rows = [x for x in host.currList if x["type"] in ("video", "audio")]
    assert len(rows) == count and all(host.isLive(row) for row in rows), rows
    # a favourite keeps the mark
    assert "live" in getattr(host, "FAV_FIELDS", ("live",))
    return rows


def test_xtream_and_stalker_channels():
    _module, host = _host("xtream", "XtreamApiHost")
    host.addLive({"slot": 1, "id": "a"}, {"stream_id": 5, "name": "News HD"})
    _allLive(host)
    _module, host = _host("stalker", "StalkerPortalHost")
    host.hideMac = lambda acc, cmd: cmd
    host.addLive({"slot": 1, "id": "a"}, {"id": 5, "name": "News HD", "cmd": "ffrt http://x"})
    _allLive(host)


def test_greektv_channels():
    module, host = _host("greektv", "GreekTV")
    group, channels = module.LIVE_CHANNELS[0]
    host.listLiveGroup({"group": group})
    _allLive(host, len(channels))


def test_livewatch_channels():
    _module, host = _host("livewatch", "LiveWatch")
    host._channels = lambda country: [{"id": "1", "name": "A"}, {"id": "2", "name": "B"}]
    host.listChannels({"country": "Spain"})
    _allLive(host, 2)


@pytest.mark.parametrize("media, radio", [(False, False), (False, True), (True, False)])
def test_m3upt_channels_but_not_its_films(media, radio):
    _module, host = _host("m3upt", "M3UPT")
    host.addChannel({"group": "g", "id": "", "name": "n", "url": "http://x", "icon": "", "hdrs": {}, "drm_keys": "", "media": media, "radio": radio}, {})
    assert [bool(host.isLive(x)) for x in host.currList] == [not media]
    assert host.currList[0]["type"] == ("audio" if radio else "video")
    assert "live" in host.FAV_FIELDS


@pytest.mark.parametrize("state", ["live", "scheduled"])
def test_majedkoora_matches(state):
    _module, host = _host("majedkoora", "MajedKoora")
    row = host._row({"id": 1, "state": state, "timestamp": 1000, "home_team": {"name": "A"}, "away_team": {"name": "B"}}, 0)
    assert host.isLive(row) and "live" in host.FAV_FIELDS


def test_ostoratv_only_channels():
    module, host = _host("ostoratv", "OstoraTV")
    module._parseSource = lambda source, drm: ([("a", "b")], False)
    rows = [host._streamRow({"cat_id": "1", "title": "c"}, {"id": 1, "name": "n", "type": kind}, 1, False, False) for kind in ("live", "movie", "series", None)]
    assert [bool(host.isLive(row)) for row in rows] == [True, False, False, True]
    assert "live" in host.FAV_FIELDS


def test_radio_stations():
    _module, host = _host("radioe", "RadioECtWs")
    host.getSafeIcon = lambda url: ""
    host._cleanHtml = lambda text, *args: text
    assert host.isLive(host._stationParams({"title": "R", "src": "http://x"}))
    _module, host = _host("radiostacja", "RadiostacjaPl")
    assert host.isLive(host._stationParams({"name": "R", "stream": "http://x"}, "g")) and "live" in host.FAV_FIELDS


def test_ritsatv_channels():
    _module, host = _host("ritsatv", "RitsaTv")
    data = '<script type="application/ld+json">[{"@type": "ItemList", "itemListElement": [{"item": {"name": "A", "url": "http://x/a"}}]}]</script>'
    for genre in ("RADIO", "KIDSTV"):
        host._addChannels({"genre": genre}, data)
    assert [x["type"] for x in _allLive(host, 2)] == ["audio", "video"]


def test_royatv_channels():
    _module, host = _host("royatv", "RoyaTV")
    host._json = lambda url: {"data": {"rows": [{"type": "channels", "items": [{"id": 1, "url": "http://x/1.m3u8", "title": "A"}]}]}}
    host.listChannels({})
    _allLive(host)


def test_rdlive_matches():
    _module, host = _host("rdlive", "RdLive")
    host.cm.pages = [("", "feed")]
    host._parseFeed = lambda data: [{"AA": "1", "AB": _module.STATUS_LIVE, "CX": "A", "AF": "B"}]
    host._getJson = lambda url: {"items": [{"match_id": "FS:1"}]}
    host.listMatches({"sport_id": 1, "sport": "football"})
    _allLive(host)


def test_rtbfbe_live_and_radio_but_not_media():
    _module, host = _host("rtbfbe", "RTBFBE")
    host._icon = lambda item: ""
    host._addContent({}, {"resourceType": "LIVE", "title": "A", "path": "/live/a"})
    host._addContent({}, {"resourceType": "RADIO_LIVE", "title": "A", "channel": {"streamAssetId": "x", "label": "R"}})
    _allLive(host, 2)
    host._addContent({}, {"resourceType": "MEDIA", "title": "A", "path": "/media/a"})
    assert not host.isLive(host.currList[-1])


def test_idokep_cameras():
    _module, host = _host("idokep", "Idokep")
    host.listLegacy({"category": "picture_camera", "title": "c", "url": "https://idokep.hu/webkamera/cam"})
    _allLive(host)


def test_moviebox_football_live_but_not_the_replay():
    _module, host = _host("moviebox", "MovieBox")
    host.currList = []
    item = {"match_status": "MatchIng", "match_play_path": "http://x/live.m3u8", "match_play_source": [{"path": "http://x/2.m3u8"}],
            "match_replay": [{"path": "http://x/r.mp4", "duration": 60}]}
    host.listFootballLiveStreams(item)
    assert [bool(host.isLive(x)) for x in host.currList] == [True, True, False]


def test_rtpplay_radio_is_audio():
    _module, host = _host("rtpplay", "RTPPlay")
    host.listLive({"kind": "radio"})
    rows = _allLive(host, len(host.currList))
    assert rows and set(x["type"] for x in rows) == {"audio"}
    host.currList = []
    host.listLive({"kind": "tv"})
    assert host.currList and set(x["type"] for x in host.currList) == {"video"}


def test_youtube_live_search():
    _module, host = _host("youtube", "Youtube")
    host.ytp = mock.MagicMock()
    host._describeVideos = host._injectChannelNameToItem = lambda *args: None
    for searchType, live in (("live", True), ("video", False)):
        host.ytp.getSearchResult.side_effect = lambda *args: [{"type": "video", "title": "a", "url": "u"}]
        host.currList = []
        host.listSearchResult({}, "x", searchType)
        host._listSearchBasedFeed({"pattern": "x", "search_type": searchType})
        assert [bool(host.isLive(x)) for x in host.currList] == [live, live]


def test_webstream_sources():
    _module, host = _host("webstream", "WebStreamHost")
    host._parseM3U = lambda data: [{"title": "a", "url": "http://x", "icon": "", "group": "", "headers": {}}]
    host.cm.pages = [("", "m3u")]
    host._addM3UList("http://x/list.m3u", "iptvorg_video")
    host._addM3UList("http://x/list.m3u", "radiohq_audio", asAudio=True)
    host.addVideo({"name": "worldcam_video", "title": "cam"})
    _allLive(host, 3)
    # a feed entry is a file, a finished match a recording
    host.addVideo({"name": "feed_entry", "title": "x"})
    host.addVideo({"name": "nhl24all.ir", "title": "x", "live": False})
    assert [bool(host.isLive(x)) for x in host.currList[3:]] == [False, False]
