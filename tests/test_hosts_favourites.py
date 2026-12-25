# What a folder or video needs when it is opened from the favourites / the download list: the login, the right cache, the
# saved keys and a title that still names the show.
import json
from unittest import mock

import pytest

from host_stub_loader import loadHost

SHOW = "My Show"


def _host(name, cls):
    module = loadHost(name)
    host = getattr(module, cls)()
    host.cm.iriToUri = lambda url: url
    return module, host


def test_maxtvgo_favourite_logs_in():
    module, host = _host("maxtvgo", "MaxtvGO")
    settings = module.config.plugins.iptvplayer
    settings.maxtvgo_login.value, settings.maxtvgo_password.value = "me", "secret"
    host.sessionEx = mock.MagicMock()
    host.cm.pages = [("/ajax/login.php", json.dumps({"success": True})), ("/video", "x")]
    host.cm.ph.getDataBeetwenMarkers.return_value = host.cm.ph.getDataBeetwenNodes.return_value = (True, "")
    host.cm.ph.getAllItemsBeetwenMarkers.return_value = []
    host.getLinksForVideo({"url": "https://maxtvgo.com/video"})
    assert host.loggedIn and host.cm.requests[-1].endswith("/video")
    host.getLinksForVideo({"url": "https://maxtvgo.com/video"})
    assert len([x for x in host.cm.requests if "login" in x]) == 1


def test_maxtvgo_refused_login_is_sent_once():
    module, host = _host("maxtvgo", "MaxtvGO")
    settings = module.config.plugins.iptvplayer
    settings.maxtvgo_login.value, settings.maxtvgo_password.value = "me", "wrong"
    host.sessionEx = mock.MagicMock()
    host.cm.pages = [("/ajax/login.php", json.dumps({"success": False, "message": "no"}))]
    for _i in range(2):
        assert host.getLinksForVideo({"url": "https://maxtvgo.com/video"}) == []
    assert len(host.cm.requests) == 1


def test_kisskh_list_row_keeps_its_address():
    assert "api" in loadHost("kisskh").KissKH.FAV_FIELDS


def test_hdfilme_season_of_another_series():
    module, host = _host("hdfilme", "HDFilme")
    host.getPage = lambda url, *args: (True, url)
    host._story = lambda data: ""
    host._resolveMeineCloud = lambda data: ("series", data)
    host._meineCloud = lambda: mock.MagicMock(seriesEpisodes=lambda imdb: [(1, [{"episode": 1, "title": "of " + imdb, "desc": "", "url": "u"}]), (2, [])])
    host.watchedHelper = mock.MagicMock()
    first, second = "https://hdfilme.example/a", "https://hdfilme.example/b"
    host.listSeasons({"url": first, "title": "A"})
    calls = []
    load = host._loadSeriesCache
    host._loadSeriesCache = lambda *args: calls.append(args[2]) or load(*args)
    host.currList = []
    host.listEpisodes({"url": first, "season_id": "1", "s_title": "A"})
    assert "of " + first in host.currList[0]["title"] and calls == []
    host.currList = []
    host.listEpisodes({"url": second, "season_id": "1", "s_title": "B"})
    assert "of " + second in host.currList[0]["title"] and calls == [second]


def _onionplay(host):
    host._seasons = lambda data: {1: [], 2: []}
    return "listSeries"


def _m4ustream(host):
    host._episodes = lambda data: [(1, 1, "a"), (2, 1, "b")]
    return "listSeries"


def _byNumber(host):
    host._episodes = lambda data: {1: [()], 2: [()]}
    return "listSeasons"


def _primewire(host):
    host.onMain = lambda url: url
    host._episodes = lambda data: {0: [()], 1: [()]}
    return "listSeasons"


def _moviesjoytv(host):
    host._seriesConfig = lambda url: {"tvid": "1", "tvapikey": "k"}
    host._tmdb = lambda cfg, path: {"seasons": [{"season_number": 1}, {"season_number": 2}]}
    return "listSeries"


def _movix(host):
    host.cm.pages = [("", "posterUrl: 'a' > Saison 1 </button> posterUrl: 'b' > Saison 2 </button>")]
    return "listSeasons"


def _kinox(host):
    host._seasons = lambda data: ("", [("1", ["1"]), ("2", ["1"])])
    return "listSeasons"


def _kinogo(host):
    host._seasonList = lambda url: ([{"season": 1, "episodes": []}, {"season": 2, "episodes": []}], {}, "")
    return "listSeasons"


def _laroza(host):
    host._rebase = lambda url: url
    host.cm.pages = [("", '<section class="ls-season-panel" data-season="1"></section><section class="ls-season-panel" data-season="2"></section>')]
    return "listSeries"


@pytest.mark.parametrize("name, cls, prepare", [
    ("onionplay", "OnionPlay", _onionplay), ("m4ustream", "M4uStream", _m4ustream), ("moiflix", "Moiflix", _byNumber),
    ("primewire", "PrimeWire", _primewire), ("moviesjoytv", "MoviesJoy", _moviesjoytv), ("movix", "Movix", _movix),
    ("kinox", "Kinox", _kinox), ("kinogo", "KinoGo", _kinogo), ("laroza", "Laroza", _laroza)], ids=lambda x: x if isinstance(x, str) else "")
def test_season_row_names_the_show(name, cls, prepare):
    host = _host(name, cls)[1]
    host.MAIN_URL = "https://site.example/"
    host.getPage = lambda url, *args: (True, host.cm.getPage(url)[1])
    getattr(host, prepare(host))({"url": "https://site.example/show", "title": SHOW, "category": "x"})
    assert len(host.currList) == 2
    for row in host.currList:
        assert row["title"].startswith(SHOW + " - "), row["title"]
        assert row["s_title"] == SHOW
    assert len(set(row["title"] for row in host.currList)) == 2


def test_kinogo_seasons_of_both_players():
    # numbers and texts mixed
    host = _host("kinogo", "KinoGo")[1]
    host._players = lambda url: ({"nextembed": "n", "collaps": ["c"]}, "")
    host._embedPage = lambda url: ""
    host._embedSeasons = lambda embed: [{"season": "10", "episodes": []}, {"season": "2", "episodes": []}]
    host._collapsUrl = lambda url: url
    host.up.getCollapsPlaylist = lambda url: {"seasons": [{"season": 3, "episodes": []}]}
    assert [x["season"] for x in host._seasonList("u")[0]] == ["2", 3, "10"]
