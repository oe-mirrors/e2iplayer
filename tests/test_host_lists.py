# Offline tests of list helpers taken from the host sources (they need Enigma2 to import): live rows, paging, the
# favourite of a season, the login, and what is kept after a request that failed.
import ast
import json
import os
import re
import time
import types
from urllib.parse import quote

import pytest

HOSTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "IPTVPlayer", "hosts")


class Text(str):
    """a page / url with metadata"""
    meta = {}


def _strwithmeta(text, meta=None):
    res = Text(text)
    res.meta = dict(meta or {})
    return res


class Ph(object):

    @staticmethod
    def getSearchGroups(data, pattern, groups=1, ignoreCase=False):
        m = re.search(pattern, data)
        return [m.group(i + 1) or "" if m else "" for i in range(groups)]

    @staticmethod
    def getAllItemsBeetwenMarkers(data, start, end, _with=True):
        return [part.split(end)[0] for part in data.split(start)[1:]]

    @staticmethod
    def getDataBeetwenMarkers(data, start, end, _with=True):
        parts = (data or "").split(start, 1)
        return (True, parts[1].split(end)[0]) if len(parts) > 1 and end in parts[1] else (False, "")


class Base(object):
    MAIN_URL = "https://site.example/"
    DEFAULT_ICON_URL = ""
    LAST_ERROR = []

    def __init__(self):
        self.cm = types.SimpleNamespace(ph=Ph, meta={}, isValidUrl=lambda url: url.startswith("http"), getFullUrl=lambda url, _base=None: url)
        self.currList, self.currItem, self.defaultParams, self.HEADER = [], {}, {}, {}
        self.watchedHelper = types.SimpleNamespace(updateHostItemFlag=lambda *a: None)

    def handleService(self, *_args):
        pass

    def getFavouriteData(self, cItem):
        return json.dumps(cItem)

    def getFavouriteFieldsData(self, cItem):
        return json.dumps(dict((key, cItem[key]) for key in self.FAV_FIELDS if key in cItem))

    def addDir(self, params):
        self.currList.append(dict(params, type="category"))

    def addVideo(self, params):
        self.currList.append(dict(params, type="video"))

    def addAudio(self, params):
        self.currList.append(dict(params, type="audio"))

    def getMainUrl(self):
        return self.MAIN_URL

    def getFullUrl(self, url, _base=None):
        return url if "://" in url else self.MAIN_URL + url.lstrip("/")

    getFullIconUrl = getFullUrl

    @staticmethod
    def cleanHtmlStr(text):
        return re.sub(r"<[^>]*>", "", text).strip()


def _load(host, *names, **attrs):
    """an object of the class that has the method names[0], with these methods and the simple constants of its file"""
    with open(os.path.join(HOSTS, "host%s.py" % host), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    cls = [n for n in tree.body if isinstance(n, ast.ClassDef) and any(getattr(m, "name", "") == names[0] for m in n.body)][0]
    cls.bases, cls.decorator_list = [ast.Name(id="CBaseHostClass", ctx=ast.Load())], []
    methods = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in names]
    ns = {"re": re, "time": time, "json": json, "json_loads": json.loads, "json_dumps": json.dumps, "_": lambda t: t, "printDBG": lambda *a: None,
          "printExc": lambda *a: None, "ensure_str": lambda t: t, "ensure_binary": lambda t: t.encode("utf-8"), "strwithmeta": _strwithmeta, "CBaseHostClass": Base, "E2ColoR": lambda _c: "",
          "SetIPTVPlayerLastHostError": Base.LAST_ERROR.append, "addPagingItems": lambda *a: None, "urllib_quote_plus": quote,
          "stripPagerKeys": lambda params, extra=(): dict((k, v) for k, v in params.items() if k not in ("page",) + tuple(extra))}
    constants = [n for n in tree.body if isinstance(n, ast.Assign)] + [n for n in cls.body if isinstance(n, ast.Assign)]
    for node in constants:
        try:
            exec(compile(ast.Module(body=[node], type_ignores=[]), host, "exec"), ns)
        except Exception:
            continue
    fields = dict((n.targets[0].id, ns[n.targets[0].id]) for n in cls.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") in ns)
    cls.body = methods
    exec(compile(ast.fix_missing_locations(ast.Module(body=[cls], type_ignores=[])), host, "exec"), ns)
    obj = type(cls.name, (ns[cls.name],), fields)()
    ns.update(dict((k, v) for k, v in attrs.items() if k[0].isupper() or k in ns))
    for key, value in attrs.items():
        setattr(obj, key, value)
    obj.ns = ns
    return obj


###################################################
# live rows
###################################################
def _rowsOf(host):
    if host == "aloula":
        channel = {"id": 7, "title": "Al Oula", "livestream_available": True}
        obj = _load(host, "listChannels", _api=lambda path: [channel], _guest=None)
        obj.ns["_guest"] = lambda item: True
        obj.listChannels({})
    elif host == "shoutcast":
        obj = _load(host, "_addStations")
        obj._addStations({}, [{"ID": 5, "Name": "Radio"}])
    elif host == "yacinetv":
        obj = _load(host, "listCategory", _api=lambda path: [{"id": 3, "name": "Sport 1"}], _icon=lambda url: "")
        obj.listCategory({"cat_id": "1", "title": "Sport"})
    elif host == "witv":
        obj = _load(host, "listSearchResult", _getCatalog=lambda: [{"t": "TF1", "u": "/chaines-live/1-tf1.html"}], _isPlayable=lambda url: True)
        obj.listSearchResult({}, "tf1", "")
        card = '<a href="https://site.example/chaines-live/1-tf1.html" class="match-watch-btn"><div class="match-teams">A VS B</div>'
        page = '<x id="section-today"><div class="match-card">%s<!-- Section' % card
        more = _load(host, "listSchedule", "_channelRow", _isPlayable=lambda url: True, getPage=lambda url: (True, page), _siteUrl=lambda url: url)
        more.listSchedule({"url": "https://site.example/matchs-du-jour"})
        obj.currList += more.currList
        obj.currList.append(dict(more._channelRow('<a class="x" href="https://site.example/chaines-live/1-tf1.html"><div class="ann-short_price">TF1</div>', ""), type="video"))
        assert len(obj.currList) == 3
    elif host == "streamstat":
        page = 'Select playlist link:</li><li><a target="_blank" href="/a.m3u"><p class="allomasnev_sorszam hidden-sm hidden-md hidden-lg">Radio</p>'
        obj = _load(host, "listItems", getPage=lambda url: (True, page))
        obj.listItems({"url": "https://site.example/?page=1&fp=50", "page": 1})
        obj.currList = [row for row in obj.currList if row["type"] != "category"]
    else:
        obj = _load(host, "_row", _icon=lambda url: "", _streams=lambda entry: [], _info=lambda *a: [], _localTime=lambda *a: "20:00")
        obj.ns["_etToTimestamp"] = lambda value: 1
        obj.currList = [dict(obj._row(kind, {"url": "x", "name": "Match"}, {}), type="video") for kind in ("channel", "event")]
        assert "live" not in obj._row("replay", {"url": "x", "name": "Match"}, {})
    return obj


@pytest.mark.parametrize("host", ("aloula", "shoutcast", "streamstat", "timstreams", "witv", "yacinetv"))
def test_live_rows_and_their_favourites_are_live(host):
    obj = _rowsOf(host)
    assert obj.currList
    for row in obj.currList:
        assert row["type"] in ("video", "audio") and row.get("live") is True
        fields = getattr(obj, "FAV_FIELDS", None)
        assert fields is None or "live" in fields


def test_live_row_of_a_twitch_channel():
    with open(os.path.join(HOSTS, "hosttwitchtv.py"), encoding="utf-8") as f:
        assert re.search(r"'video_type': 'live', 'live': True", f.read())


###################################################
# lists
###################################################
def test_yle_package_of_one_list_pages_as_a_list():
    seen = []
    obj = _load("yleareena", "listView", _getView=lambda cItem: {"tabs": [{}]}, _viewLists=lambda tab: [{"title": "", "source": "src", "geo_filter": False}],
                listItems=seen.append)
    obj.listView({"category": "yle_view", "view_url": "x"})
    # "Next page" is a copy of this item: its category must be the one that lists a source
    assert (seen[0]["category"], seen[0]["source"]) == ("yle_list", "src")


def test_playlist_of_wpolscepl_has_a_next_page():
    items = [{"type": "video", "title": "Teil 1", "url": "https://yt/1"}, {"type": "more", "url": "https://yt/continue", "page": "2"}]
    obj = _load("wpolscepl", "listProgramme", ytp=types.SimpleNamespace(getVideosApiPlayList=lambda *a: items))
    obj.listProgramme({"category": "list_programme", "url": "https://yt/playlist?list=x", "good_for_fav": True})
    assert [row["type"] for row in obj.currList] == ["video", "category"]
    row = obj.currList[1]
    assert (row["category"], row["url"], row["page"], row["good_for_fav"]) == ("list_programme", "https://yt/continue", "2", False)


def test_witv_favourite_of_an_old_domain():
    pages = []
    obj = _load("witv", "getLinksForVideo", "_siteUrl", _playerMap=lambda data: {}, getPage=lambda url: (pages.append(url), (False, ""))[1])
    obj.getLinksForVideo({"url": "https://old.example/chaines-live/1-tf1.html"})
    assert pages == ["https://site.example/chaines-live/1-tf1.html"]


def test_season_favourite_of_the_zdf_loads_its_episodes_again():
    page = {"cluster": [{"type": "teaser", "name": "Staffel 1", "teaser": [{"titel": "old"}, {"titel": "x"}]},
                        {"type": "teaser", "name": "Staffel 2", "teaser": [{"titel": "new"}, {"titel": "y"}]}]}
    obj = _load("zdfmediathek", "_listCluster", "listContent", "_clusterContent", "getFavouriteData", "_getList", wfNormalizeUrlKey=lambda url: url,
                getPage=lambda url: (True, json.dumps(page)), _addItem=lambda cItem, item: rows.append(item["titel"]))
    obj._listCluster({"category": "list_cluster", "url": "https://zdf/show", "good_for_fav": True}, page["cluster"])
    row = obj.currList[1]
    assert row["good_for_fav"] is True
    favourite = json.loads(obj.getFavouriteData(row))
    assert "content" not in favourite and "content" in row
    rows = []
    obj.listContent(favourite)
    assert rows == ["new", "y"]
    # a row of the start page has no address of its own
    obj._listCluster({"category": "list_start", "url": "https://zdf/start", "good_for_fav": True}, page["cluster"])
    assert obj.currList[-1]["good_for_fav"] is False


def test_jump_row_of_serienstreamto_stays_a_jump_row():
    row = {"category": "jump_to_page", "name": "category-JUMP", "url": "https://s.to/serien?page=2", "max_page": 9, "current_page": 2, "image_type": "JUMP"}
    before, listed = dict(row), []
    obj = _load("serienstreamto", "jumpToPage", listItems=listed.append)
    obj.ns.update({"takePresetJumpPage": lambda: 5, "GetNumericKeyboard": None})
    obj.currItem = row
    obj.jumpToPage(row)
    assert row == before
    assert obj.currItem is listed[0] and listed[0]["url"] == "https://s.to/serien?page=5"
    # a refresh lists page 5 instead of asking again
    assert (obj.currItem["category"], obj.currItem["name"]) == ("list_items", "category")


def test_titles_of_serienstreamto_do_not_inherit_the_page():
    page = '<div class="col-6"><a href="/serie/x" title="X"></a></div>'
    obj = _load("serienstreamto", "listItems", getPage=lambda url: (True, page), getMaxPageFromPagination=lambda data: None, _getWatchedKeyForItem=None)
    obj.listItems({"category": "list_items", "url": "https://s.to/serien?page=3", "page": 3, "max_page": 9, "current_page": 3})
    assert obj.currList and not set(("page", "max_page", "current_page")) & set(obj.currList[0])


###################################################
# login
###################################################
def _tvp(premium=True, login="me", password="pw", answer=(True, "")):
    calls = []
    option = lambda value: types.SimpleNamespace(value=value)  # noqa: E731
    cp = types.SimpleNamespace(tvpvod_premium=option(premium), tvpvod_login=option(login), tvpvod_password=option(password))
    obj = _load("tvpvod", "handleService", "_loginOnce", loggedIn=None, loginMessage="", tryTologin=lambda: (calls.append(1), answer)[1],
                informAboutGeoBlockingIfNeeded=lambda *a: None, listsTab=lambda tab, cItem: calls.append(cItem["desc"]), searchItems=lambda: [])
    obj.ns.update({"config": types.SimpleNamespace(plugins=types.SimpleNamespace(iptvplayer=cp)), "isJumpItem": lambda item: False})
    Base.endHandleService = lambda *a: None
    obj.currItem = {"name": None}
    del Base.LAST_ERROR[:]
    return obj, calls


def test_tvp_logs_in_once_when_the_host_is_opened():
    obj, calls = _tvp()
    obj.handleService(-1)
    obj.handleService(-1)
    assert calls == [1, "", ""] and obj.loggedIn is True


def test_tvp_shows_a_failed_login():
    obj, calls = _tvp(answer=(False, "Login\nfailed"))
    obj.handleService(-1)
    assert calls == [1, "Login[/br]failed"] and Base.LAST_ERROR == ["Login\nfailed"]


@pytest.mark.parametrize("settings", ({"premium": False}, {"login": ""}, {"password": ""}))
def test_tvp_does_not_log_in_without_an_account(settings):
    obj, calls = _tvp(**settings)
    obj.handleService(-1)
    assert calls == [""]


def test_tvp_image_without_a_usable_file_name():
    obj = _load("tvpvod", "getImageUrl")
    assert obj.getImageUrl({"image": [{"file_name": "abcdef.jpg"}]}) == obj.IMAGE_URL % ("a", "b", "c", "abcdef", "jpg")
    for name in ("abcdef", "a", "", None):
        assert obj.getImageUrl({"image": [{"file_name": name}]}) == ""


###################################################
# a failed request is not kept
###################################################
def test_docchi_asks_again_for_the_adult_titles():
    answers = {"data": None}
    obj = _load("docchi", "_getAdultSlugs", getApi=lambda url: answers["data"], adultSlugs=None)
    obj.ns.update({"_isAdult": lambda item: True, "_s": lambda text: text})
    assert obj._getAdultSlugs() == set()
    answers["data"] = [{"slug": "x"}]
    assert obj._getAdultSlugs() == set(["x"])
    answers["data"] = None
    assert obj._getAdultSlugs() == set(["x"])


def test_cimatn_asks_again_for_the_page_list():
    answers = {"data": {}}
    obj = _load("cimatn", "_pages", _json=lambda url: answers["data"], pagesCache={}, _entryLink=lambda entry: entry, _entryId=lambda entry: "1")
    obj.ns["_slug"] = lambda url: url
    assert obj._pages("host") == []
    answers["data"] = {"feed": {"entry": ["film"]}}
    assert obj._pages("host") == [("film", "1", "film")]


def test_tbngo_asks_again_for_the_programmes():
    answers = {"data": None}
    obj = _load("tbngopl", "_getVideos", _json=lambda url: answers["data"], videosCache=None)
    assert obj._getVideos() == []
    answers["data"] = [{"id": 1}]
    assert obj._getVideos() == [{"id": 1}]


def test_tv8_keeps_only_a_complete_show_list():
    failing = set(["dizi"])

    def getPage(url):
        return (False, "") if any(word in url for word in failing) else (True, "card")

    obj = _load("tv8", "_loadShows", "_programmeCards", getPage=getPage, showsCache=None)
    obj.ns.update({"PROGRAM_CARD_RE": types.SimpleNamespace(findall=lambda data: [("show", "", "Show")]), "_fold": lambda text: text})
    assert [show["slug"] for show in obj._loadShows()["all"]] == ["show"] and obj.showsCache is None
    failing.clear()
    assert len(obj._loadShows()["menus"]["dizi"]) == 1 and obj.showsCache is not None


def test_vavoo_keeps_only_a_complete_group():
    pages = [{"items": [{"url": "a"}], "nextCursor": 2}, None]
    obj = _load("vavooto", "_fetchGroup", _apiPost=lambda *a: pages.pop(0), _catalogBody=lambda *a: "", _groupChannels=lambda items: [i["url"] for i in items],
                groups=["x"], cache={("old", ""): (0, ["old"])})
    assert obj._fetchGroup("Germany") == ["a"] and list(obj.cache) == [("old", "")]
    pages = [{"items": [{"url": "a"}], "nextCursor": 2}, {"items": [{"url": "b"}]}]
    # the expired entry goes when a new one is stored
    assert obj._fetchGroup("Germany") == ["a", "b"] and list(obj.cache) == [("Germany", "")]


@pytest.mark.parametrize("host", ("dizipal", "dizipalorjinal"))
def test_dizipal_looks_for_its_domain_again_after_a_failure(host):
    online, asked = [], []

    def getPage(url, params):
        asked.append(params["timeout"])
        return bool(online), _strwithmeta("".join(online), {"url": url})

    obj = _load(host, "_checkDomain", domainChecked=False, userDomain="", domainRetryAt=0, MAIN_URL="https://dizipal100.com/")
    obj.cm.getPage = getPage
    obj.ns["detectProtection"] = lambda *a: None
    obj._checkDomain()
    count = len(asked)
    assert count and not obj.domainChecked
    obj._checkDomain()
    assert len(asked) == count  # not again for every page of the same list
    obj.domainRetryAt = 0
    online.append(obj.ns.get("SITE_MARKER", "x"))
    obj._checkDomain()
    assert obj.domainChecked and len(asked) == count + 1


@pytest.mark.parametrize("error, shown", (("Error reading file \"x\".\n", ["Error reading file \"x\"."]), ("", [])))
def test_favourites_say_which_file_could_not_be_read(error, shown):
    state = {"load": False, "groups": [{"title": "Films", "group_id": "films"}]}
    helper = types.SimpleNamespace(load=lambda: state["load"], getGroups=lambda: state["groups"], getGroupItems=lambda group: (False, []), getLastError=lambda: error)
    listed = []
    obj = _load("favourites", "listGroups", "listFavourites", "_showReadError", helper=helper, listsTab=lambda tab, cItem: listed.extend(tab))

    def errorsOf(func, *args):
        del Base.LAST_ERROR[:]
        func(*args)
        return list(Base.LAST_ERROR)

    # the list of groups is broken / a single group is broken / the list of groups holds no usable group
    assert errorsOf(obj.listGroups, "x") == shown and listed == []
    assert errorsOf(obj.listFavourites, {"group_id": "films"}) == shown
    state["load"] = True
    assert errorsOf(obj.listGroups, "x") == [] and len(listed) == 1
    state["groups"] = []
    assert errorsOf(obj.listGroups, "x") == shown


###################################################
# files
###################################################
def test_capitanstrims_keeps_the_files_of_a_running_recording(tmp_path):
    class Feed(object):
        def __init__(self, name, used):
            self.path, self.used, self.stopped = str(tmp_path / name), used, False

        def _playlistInUse(self):
            return self.used

        def stop(self):
            self.stopped = True

    obj = _load("capitanstrims", "stopUnused", "removeStaleFiles")
    cls = type(obj)
    names = ["%s%s" % (cls.FILE_PREFIX, name) for name in ("rec.m3u8", "rec.m3u8.part", "rec.m3u8.7.ts", "old.m3u8", "dead.m3u8")]
    for name in names + ["other.txt"]:
        (tmp_path / name).write_text("x")
    recording, watched = Feed(names[0], True), Feed(names[3], False)

    class Lock(object):
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    cls._lock, cls._active = Lock(), [recording, watched]
    obj.ns.update({"os": os, "GetTmpDir": lambda: str(tmp_path)})
    cls.stopUnused()
    assert (recording.stopped, watched.stopped, cls._active) == (False, True, [recording])
    assert sorted(os.listdir(str(tmp_path))) == sorted(names[:3] + ["other.txt"])


def test_webhuplayer_works_without_an_answer_of_the_server(tmp_path):
    answers, updates = [False, None], []
    (tmp_path / "full").write_text("x")
    obj = _load("webhuplayer", "check", _update=lambda: updates.append(1), getversion=lambda: "5", path_webh=str(tmp_path), path_full=str(tmp_path / "full"),
                path_aktual=str(tmp_path / "aktual"))
    obj.cm.getPage = lambda *a: tuple(answers)
    obj.ns["os"] = os
    assert obj.check() is False and updates == [1]  # incomplete: install
    (tmp_path / "aktual").write_text("x")
    assert obj.check() is True and updates == [1]
    answers[:] = [True, "<p>Version: 5</p>"]
    assert obj.check() is True and updates == [1]
    answers[:] = [True, "<p>Version: 6</p>"]
    assert obj.check() is False and updates == [1, 1]


def test_seasons_of_altadefinizione_with_brackets_in_the_text():
    obj = _load("altadefinizione01", "_jsonArray")
    text = '{"seasons":[{"number":1,"title":"A ] [ \\" b"}],"x":[2]}'
    assert json.loads(obj._jsonArray(text, text.index("["))) == [{"number": 1, "title": 'A ] [ " b'}]
    assert obj._jsonArray('"seasons":[{"number":1', 10) == ""
