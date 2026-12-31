# Offline tests for the moviemeta details in download sidecars: the query hosts put into the link meta
# (IPTVPlayer/libs/urlmetahelper.py) and its lookup in a thread when a download starts
# (IPTVPlayer/iptvdm/downloaderhelpers.py SidecarMixin). The enigma2 / E2iPlayer imports and moviemeta are
# stubbed; strwithmeta is the real one.
import gzip
import importlib.util
import os
import sys
import threading
import types

import pytest

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "IPTVPlayer")

META = {"title": "The Wolf and the Lamb", "plot": "A wolf meets a lamb.", "poster": "https://img/poster.jpg",
        "info": {"year": "2026", "imdb_rating": "6.5/10", "genres": "Thriller, Western", "duration": "1h 36min",
                 "directors": "Michael Schiff", "cast": "A, B", "source": "TMDb (themoviedb.org)"}}


def _stubModule(name, **attrs):
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    sys.modules[name] = mod
    return mod


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def env():
    saved = dict(sys.modules)
    calls = []

    def getMeta(mediaType, title, year="", skip=(), maxYearDiff=None):
        calls.append(("title", mediaType, title, year, tuple(skip), maxYearDiff))
        return dict(META) if title == "The Wolf and the Lamb" else {}

    def getMetaByImdbId(mediaType, imdbId):
        calls.append(("imdb", mediaType, imdbId))
        return dict(META) if imdbId == "tt1234567" else {}

    def isLatinTitle(title):
        # as moviemeta's: no letters at all counts as Latin
        letters = [c for c in title if c.isalpha()]
        return not letters or any("a" <= c.lower() <= "z" for c in letters)

    for pkg in ("Plugins", "Plugins.Extensions", "Plugins.Extensions.IPTVPlayer", "Plugins.Extensions.IPTVPlayer.tools",
                "Plugins.Extensions.IPTVPlayer.libs", "Plugins.Extensions.IPTVPlayer.components", "Plugins.Extensions.IPTVPlayer.iptvdm",
                "Tools", "Components"):
        _stubModule(pkg)
    tools = set()  # the executables the box has (IsExecutable)
    _stubModule("Plugins.Extensions.IPTVPlayer.tools.iptvtools", AtomicWriteBytes=lambda p, d: open(p, 'wb').write(d), AtomicWriteText=lambda p, t, e='utf-8', er='replace': open(p, 'wb').write(t.encode(e, er)), printDBG=lambda *a: None, printExc=lambda *a: None,
                eConnectCallback=lambda *a: None, GetNice=lambda *a: 0, E2PrioFix=lambda cmd, *a: cmd,
                GetTmpDir=lambda name="": name, GetDefaultLang=lambda *a: "en", IsExecutable=lambda path: path in tools)
    off = types.SimpleNamespace(value="off")
    _stubModule("Components.config", config=types.SimpleNamespace(plugins=types.SimpleNamespace(iptvplayer=types.SimpleNamespace(
        download_subtitles=off, download_subtitles_lang=types.SimpleNamespace(value="auto")))))
    _load("Plugins.Extensions.IPTVPlayer.tools.iptvtypes", os.path.join(ROOT, "tools", "iptvtypes.py"))
    infoQueries = {}
    images169 = {"on": False, "url": "https://img/still.jpg", "calls": []}
    _stubModule("Plugins.Extensions.IPTVPlayer.libs.moviemeta", getMeta=getMeta, getMetaByImdbId=getMetaByImdbId,
                LATIN_ONLY=("IMDb", "Cinemeta", "OMDb"), isLatinTitle=isLatinTitle,
                getInfoQuery=lambda cItem: infoQueries.get(cItem.get("url")),
                isImages169=lambda: images169["on"], getImage169=lambda *a, **k: images169["calls"].append(a + (k.get("artwork"),)) or images169["url"])
    labels = {"imdb_rating": "IMDb Rating:", "genres": "Genres:", "duration": "Duration:", "directors": "Directors:", "cast": "Cast:"}
    _stubModule("Plugins.Extensions.IPTVPlayer.components.ihost", ArticleContent=types.SimpleNamespace(RICH_DESC_LABELS=labels))
    _stubModule("Plugins.Extensions.IPTVPlayer.components.iptvplayerinit", TranslateTXT=lambda text: text)

    def IsConvertibleImage(path):
        # as libs/pCommon: WebP (RIFF....WEBP) or AVIF (ftyp brand at offset 4)
        with open(path, "rb") as f:
            head = f.read(12)
        return (head[:4] == b"RIFF" and head[8:12] == b"WEBP") or head[4:12] in (b"ftypavif", b"ftypavis")

    def UngzipFile(path):
        with open(path, "rb") as f:
            if f.read(2) != b"\x1f\x8b":
                return False
        with open(path, "rb") as f:
            data = gzip.decompress(f.read())
        with open(path, "wb") as f:
            f.write(data)
        return True
    converted = []  # the files handed to common().convertWebp (the Pillow fallback without ffmpeg)

    class common(object):
        HOST = "UA"

        def convertWebp(self, path):
            converted.append(path)
    _stubModule("Plugins.Extensions.IPTVPlayer.libs.pCommon", common=common, maskSecrets=lambda value: value, IsConvertibleImage=IsConvertibleImage, UngzipFile=UngzipFile)
    _stubModule("Plugins.Extensions.IPTVPlayer.iptvdm.iptvdh", DMHelper=types.SimpleNamespace(GET_FFMPEG_PATH=lambda: "/usr/bin/ffmpeg"))
    _stubModule("Tools.BoundFunction", boundFunction=lambda f, *a: f)
    consoles = []  # the console runs (sidecar picture download, its conversion), newest last

    class Console(object):
        appClosed = None
        stderrAvail = None

        def __init__(self):
            self.cmd = None
            self.killed = False
            consoles.append(self)

        def execute(self, cmd):
            self.cmd = cmd

        def sendCtrlC(self):
            self.killed = True
    _stubModule("enigma", eConsoleAppContainer=Console)

    def AsyncMethod(fnc):
        # as components/asynccall: a work thread named after the function (pCommon needs its kill state)
        def start(*args):
            thread = threading.Thread(target=fnc, name=fnc.__name__, args=args)
            thread._iptvplayer_ext = {"kill_lock": threading.Lock(), "killable": True, "terminated": False}
            thread.start()
        return start
    _stubModule("Plugins.Extensions.IPTVPlayer.components.asynccall", AsyncMethod=AsyncMethod)
    umh = _load("Plugins.Extensions.IPTVPlayer.libs.urlmetahelper", os.path.join(ROOT, "libs", "urlmetahelper.py"))
    dh = _load("Plugins.Extensions.IPTVPlayer.iptvdm.downloaderhelpers", os.path.join(ROOT, "iptvdm", "downloaderhelpers.py"))
    yield types.SimpleNamespace(umh=umh, dh=dh, calls=calls, infoQueries=infoQueries, images169=images169, tools=tools, consoles=consoles, converted=converted)
    sys.modules.clear()
    sys.modules.update(saved)


def test_query_from_item(env):
    item = {"title": "The Wolf (2026)", "desc": "site text", "icon": "https://img/site.jpg",
            "meta_type": "movie", "meta_title": "The Wolf and the Lamb", "meta_year": "2026"}
    sidecar = env.umh.buildSidecarFromItem(item, True, "")
    assert sidecar["meta"] == {"type": "movie", "title": "The Wolf and the Lamb", "year": "2026"}
    assert sidecar["txt"] == "site text"
    assert sidecar["img"] == "https://img/site.jpg"
    # disabled sidecar / item without meta keys / explicit {} -> no query
    assert "meta" not in env.umh.buildSidecarFromItem(item, False, "")
    assert "meta" not in env.umh.buildSidecarFromItem({"desc": "x"}, True, "")
    assert "meta" not in env.umh.buildSidecarFromItem(item, True, "", {})


def test_info_query_goes_first(env):
    # the lookup that answered on the item's INFO beats the host's own query and the item's meta keys
    item = {"url": "https://site/wolf", "title": "Wolf", "meta_type": "movie", "meta_title": "Wolf"}
    env.infoQueries["https://site/wolf"] = {"type": "movie", "title": "", "year": "", "imdb": "tt1234567"}
    assert env.umh.buildSidecarFromItem(item, True, "")["meta"] == {"type": "movie", "title": "", "year": "", "imdb": "tt1234567"}
    assert env.umh.buildSidecarFromItem(item, True, "", {"type": "movie", "title": "Wolf", "year": ""})["meta"]["imdb"] == "tt1234567"
    assert "meta" not in env.umh.buildSidecarFromItem(item, False, "")
    assert env.umh.infoSidecarMetaQuery({"url": "https://site/other"}, {"x": 1}) == {"x": 1}


def test_query_rules(env):
    q = env.umh.sidecarMetaQuery
    assert q("tv", u"المداح", "2021") == {"type": "tv", "title": u"المداح", "year": "2021", "skip": ["IMDb", "Cinemeta", "OMDb"]}
    assert q("movie", "Heat", "1995 HD", "tt0113277", skip=(), maxYearDiff=1) == {"type": "movie", "title": "Heat", "year": "1995", "imdb": "tt0113277", "maxYearDiff": 1}
    assert q("movie", "", "", "tt0113277") == {"type": "movie", "title": "", "year": "", "imdb": "tt0113277"}
    assert q("movie", "Heat", imdbId="12345") == {"type": "movie", "title": "Heat", "year": ""}
    assert q("episode", "Heat") == {}
    assert q("movie", "") == {}


def test_query_travels_through_url_meta(env):
    umh = env.umh
    sidecar = umh.buildSidecar(True, "site text", "https://img/site.jpg", umh.sidecarMetaQuery("movie", "The Wolf and the Lamb"))
    links = umh.applySidecarToLinks([{"name": "a", "url": "https://host/video/1"}], sidecar)
    meta = umh.getUrlMeta(links[0]["url"])
    assert meta["e2i_sidecar_meta"] == {"type": "movie", "title": "The Wolf and the Lamb", "year": ""}
    # getVideoLinks reads it back and hands it on to the resolved links
    again = umh.sidecarFromUrlMeta(links[0]["url"])
    resolved = umh.decorateResolvedLinkItems([{"name": "b", "url": "https://cdn/file.mp4"}], again)
    assert umh.getUrlMeta(resolved[0]["url"])["e2i_sidecar_meta"]["title"] == "The Wolf and the Lamb"
    # a sidecar without a query clears an old one
    plain = umh.decorateUrl(links[0]["url"], sidecar=umh.buildSidecar(True, "t", ""))
    assert "e2i_sidecar_meta" not in umh.getUrlMeta(plain)
    assert umh.mergeSidecar(sidecar, txt="new")["meta"]["title"] == "The Wolf and the Lamb"
    assert "meta" not in umh.mergeSidecar(sidecar, meta={})


def test_lookup_formats_text_and_poster(env):
    txt, img = env.umh.lookupSidecarMeta({"type": "movie", "title": "The Wolf and the Lamb", "year": "2026"}, "site text", "https://img/site.jpg")
    assert txt == ("The Wolf and the Lamb (2026)\nIMDb Rating: 6.5/10\nGenres: Thriller, Western\nDuration: 1h 36min\n"
                   "Directors: Michael Schiff\nCast: A, B\n\nA wolf meets a lamb.")
    assert img == "https://img/poster.jpg"
    # the IMDb id first, the title when the id is unknown; nothing found -> the site's sidecar stays
    assert env.umh.lookupSidecarMeta({"type": "movie", "title": "Nope", "imdb": "tt1234567"}, "s", "i")[1] == "https://img/poster.jpg"
    assert env.umh.lookupSidecarMeta({"type": "movie", "title": "Nope", "imdb": "tt7654321"}, "s", "i") == ("s", "i")
    assert env.calls[-2:] == [("imdb", "movie", "tt7654321"), ("title", "movie", "Nope", "", (), None)]


def test_16_9_picture_replaces_the_poster_when_switched_on(env):
    query = {"type": "tv", "title": "The Wolf and the Lamb", "year": "2026", "imdb": "tt1234567", "season": "1", "episode": "3"}
    assert env.umh.lookupSidecarMeta(query, "s", "https://img/site.jpg")[1] == "https://img/poster.jpg"  # off: as before
    env.images169["on"] = True
    assert env.umh.lookupSidecarMeta(query, "s", "https://img/site.jpg")[1] == "https://img/still.jpg"
    assert env.images169["calls"][-1] == ("tv", "The Wolf and the Lamb", "2026", "1", "3", "tt1234567", True)
    # keep_img: the host's own picture stays; no 16:9 picture from any service: the poster
    assert env.umh.lookupSidecarMeta(dict(query, keep_img=True), "s", "https://img/site.jpg")[1] == "https://img/site.jpg"
    env.images169["url"] = ""
    assert env.umh.lookupSidecarMeta(query, "s", "https://img/site.jpg")[1] == "https://img/poster.jpg"


def test_sidecar_query_carries_season_and_episode(env):
    q = env.umh.sidecarMetaQuery("tv", "Show", imdbId="tt1234567", season="2", episode="5")
    assert (q["season"], q["episode"]) == ("2", "5")
    assert "season" not in env.umh.sidecarMetaQuery("tv", "Show", season="2")  # both or none
    item = {"meta_type": "tv", "meta_title": "Show", "meta_season": "1", "meta_episode": "4"}
    assert env.umh.sidecarMetaQueryFromItem(item)["episode"] == "4"


def test_alt_titles(env):
    q = env.umh.sidecarMetaQuery
    arabic = u"الذئب"
    # each alternative title gets its own automatic skip; the main title and doubles are left out
    query = q("movie", arabic, "2026", altTitles=["The Wolf and the Lamb", arabic, "", "The Wolf and the Lamb"])
    assert query["skip"] == ["IMDb", "Cinemeta", "OMDb"]
    assert query["alt"] == [["The Wolf and the Lamb", []]]
    # an explicit skip holds for all titles
    assert q("movie", "Der Wolf", altTitles=["The Wolf"], skip=())["alt"] == [["The Wolf", []]]
    txt, img = env.umh.lookupSidecarMeta(query, "s", "i")
    assert img == "https://img/poster.jpg"
    assert env.calls == [("title", "movie", arabic, "2026", ("IMDb", "Cinemeta", "OMDb"), None),
                         ("title", "movie", "The Wolf and the Lamb", "2026", (), None)]


class _Downloader(object):
    allowFinalRename = True  # a download of the download manager

    def onFinish(self):
        pass

    def _cleanUp(self):
        pass


def _downloader(env, query):
    dl = type("Dl", (_Downloader, env.dh.SidecarMixin), {})()
    dl._initSidecarState()
    meta = {"e2i_sidecar_enabled": True, "e2i_sidecar_txt": "site text", "e2i_sidecar_img": "https://img/site.jpg"}
    if query:
        meta["e2i_sidecar_meta"] = query
    return dl, meta


def _join():
    for thread in threading.enumerate():
        if thread.name == "sidecarMetaLookup":
            thread.join(5)


def test_download_writes_moviemeta_sidecar(env, tmp_path):
    dl, meta = _downloader(env, {"type": "movie", "title": "The Wolf and the Lamb", "year": "2026"})
    dl._prepareSidecarData(meta)
    _join()
    dl._writeTxtSidecar(str(tmp_path / "film.mp4"))
    text = (tmp_path / "film.txt").read_text(encoding="utf-8")
    assert text.startswith("The Wolf and the Lamb (2026)\nIMDb Rating: 6.5/10")
    assert text.endswith("A wolf meets a lamb.")
    assert dl.sidecarImg == "https://img/poster.jpg"


def test_lookup_runs_in_a_work_thread(env, tmp_path):
    # pCommon's pycurl requests read the kill state of an E2iPlayer work thread
    seen = []
    lookup = env.umh.lookupSidecarMeta

    def checkingLookup(*args):
        seen.append(hasattr(threading.current_thread(), "_iptvplayer_ext"))
        return lookup(*args)
    env.umh.lookupSidecarMeta = checkingLookup
    dl, meta = _downloader(env, {"type": "movie", "title": "The Wolf and the Lamb", "year": ""})
    dl._prepareSidecarData(meta)
    _join()
    assert seen == [True]


def test_series_keeps_the_episode_text(env):
    # moviemeta knows the show's plot only: an episode keeps the site's text under the show's details
    txt = env.umh.lookupSidecarMeta({"type": "tv", "title": "The Wolf and the Lamb", "year": ""}, "Episode 2: the lamb runs.", "i")[0]
    assert txt.startswith("The Wolf and the Lamb (2026)\n")
    assert txt.endswith("\n\nEpisode 2: the lamb runs.")
    # no site text: the show's plot
    assert env.umh.lookupSidecarMeta({"type": "tv", "title": "The Wolf and the Lamb", "year": ""}, "", "i")[0].endswith("A wolf meets a lamb.")


def test_poster_gets_the_download_time(env, tmp_path):
    # wget keeps the server's date of the picture: the saved .jpg gets the time of the download
    dl, meta = _downloader(env, None)
    tmp = tmp_path / "film.jpg.new"
    tmp.write_bytes(b"\xff\xd8poster")
    os.utime(str(tmp), (1600000000, 1600000000))
    dl.sidecarImgTmpPath = str(tmp)
    dl._imgSidecarFinished(str(tmp_path / "film.jpg"), 0)
    assert (tmp_path / "film.jpg").read_bytes() == b"\xff\xd8poster"
    assert os.path.getmtime(str(tmp_path / "film.jpg")) > 1700000000


def test_download_without_query_keeps_site_sidecar(env, tmp_path):
    dl, meta = _downloader(env, None)
    dl._prepareSidecarData(meta)
    dl._writeTxtSidecar(str(tmp_path / "film.mp4"))
    assert (tmp_path / "film.txt").read_text(encoding="utf-8") == "site text"
    assert dl.sidecarImg == "https://img/site.jpg"
    assert env.calls == []


def test_late_answer_rewrites_txt(env, tmp_path):
    gate = threading.Event()
    lookup = env.umh.lookupSidecarMeta

    def slowLookup(*args):
        gate.wait(5)
        return lookup(*args)
    env.umh.lookupSidecarMeta = slowLookup
    dl, meta = _downloader(env, {"type": "movie", "title": "The Wolf and the Lamb", "year": ""})
    dl._prepareSidecarData(meta)
    dl._writeTxtSidecar(str(tmp_path / "film.mp4"))
    assert (tmp_path / "film.txt").read_text(encoding="utf-8") == "site text"
    gate.set()
    _join()
    assert (tmp_path / "film.txt").read_text(encoding="utf-8").startswith("The Wolf and the Lamb (2026)")


WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 thumb"


def _finishedPicture(env, tmp_path, data, code=0):
    # the sidecar picture download (wget, exit code) ended with data in the temp file
    dl, meta = _downloader(env, None)
    tmp = tmp_path / "film.jpg.new"
    tmp.write_bytes(data)
    dl.sidecarImgTmpPath = str(tmp)
    dl.waitingForSidecar = True
    dl._imgSidecarFinished(str(tmp_path / "film.jpg"), code)
    return dl, tmp


def test_webp_poster_is_converted_with_ffmpeg(env, tmp_path):
    # a WebP under the .jpg name (the thumbnails of FYXXR): ffmpeg makes a JPEG of it before the picture is saved
    env.tools.add("/usr/bin/ffmpeg")
    dl, tmp = _finishedPicture(env, tmp_path, WEBP)
    assert dl.waitingForSidecar and not (tmp_path / "film.jpg").exists()
    quoted = env.dh.shellQuote(str(tmp))
    assert env.consoles[-1].cmd.startswith('/usr/bin/ffmpeg -y -i "%s" -frames:v 1 -update 1 -q:v 2 "%s.jpg"' % (quoted, quoted))
    (tmp_path / "film.jpg.new.jpg").write_bytes(b"\xff\xd8converted")
    dl._imgSidecarConverted(str(tmp_path / "film.jpg"), str(tmp) + ".jpg", 0)
    assert (tmp_path / "film.jpg").read_bytes() == b"\xff\xd8converted"
    assert not dl.waitingForSidecar and dl.sidecarImgTmpPath == ""
    assert sorted(p.name for p in tmp_path.iterdir()) == ["film.jpg"]


def test_failed_conversion_keeps_the_picture_as_it_came(env, tmp_path):
    env.tools.add("/usr/bin/ffmpeg")
    dl, tmp = _finishedPicture(env, tmp_path, WEBP)
    dl._imgSidecarConverted(str(tmp_path / "film.jpg"), str(tmp) + ".jpg", 1)
    assert (tmp_path / "film.jpg").read_bytes() == WEBP
    assert sorted(p.name for p in tmp_path.iterdir()) == ["film.jpg"]


def test_without_ffmpeg_pillow_is_tried_then_the_picture_is_saved_as_it_came(env, tmp_path):
    dl, tmp = _finishedPicture(env, tmp_path, WEBP)
    assert env.converted == [str(tmp)]  # convertWebp (Pillow) got it; the stub changes nothing
    assert (tmp_path / "film.jpg").read_bytes() == WEBP
    assert env.consoles == [] and not dl.waitingForSidecar


def test_failed_wget_leaves_no_picture(env, tmp_path):
    # wget code 4 (network): what it left is a part of the picture, an old good poster stays
    env.tools.add("/usr/bin/ffmpeg")
    (tmp_path / "film.jpg").write_bytes(b"\xff\xd8old")
    dl, tmp = _finishedPicture(env, tmp_path, WEBP[:8], code=4)
    assert (tmp_path / "film.jpg").read_bytes() == b"\xff\xd8old"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["film.jpg"] and env.consoles == []


def test_corrupt_gzip_is_saved_as_it_came(env, tmp_path):
    env.tools.add("/usr/bin/ffmpeg")
    dl, tmp = _finishedPicture(env, tmp_path, b"\x1f\x8bnot really gzip")
    assert (tmp_path / "film.jpg").read_bytes() == b"\x1f\x8bnot really gzip"
    assert env.consoles == [] and not dl.waitingForSidecar and dl.sidecarConsole is None


def test_jpeg_poster_goes_straight_through(env, tmp_path):
    env.tools.add("/usr/bin/ffmpeg")
    dl, tmp = _finishedPicture(env, tmp_path, b"\xff\xd8poster")
    assert (tmp_path / "film.jpg").read_bytes() == b"\xff\xd8poster" and env.consoles == []


def test_gzip_encoded_poster_is_decoded(env, tmp_path):
    env.tools.add("/usr/bin/ffmpeg")
    dl, tmp = _finishedPicture(env, tmp_path, gzip.compress(b"\xff\xd8poster"))
    assert (tmp_path / "film.jpg").read_bytes() == b"\xff\xd8poster" and env.consoles == []
    # gzip around a WebP: decoded, then converted
    dl, tmp = _finishedPicture(env, tmp_path, gzip.compress(WEBP))
    assert tmp.read_bytes() == WEBP and len(env.consoles) == 1


def test_stop_during_conversion_removes_the_temp_files(env, tmp_path):
    env.tools.add("/usr/bin/ffmpeg")
    dl, tmp = _finishedPicture(env, tmp_path, WEBP)
    (tmp_path / "film.jpg.new.jpg").write_bytes(b"half")
    dl._terminateSidecar()
    assert env.consoles[-1].killed
    assert list(tmp_path.iterdir()) == [] and dl.sidecarImgTmpPath == ""


@pytest.mark.parametrize("icon", ["file:///usr/lib/enigma2/python/Plugins/Extensions/IPTVPlayer/icons/PlayerSelector/qoranway180.png",
                                  "/usr/lib/enigma2/python/Plugins/Extensions/IPTVPlayer/icons/logos/qoranwaylogo.png"])
def test_local_host_icon_is_no_cover(env, tmp_path, icon):
    # wget can not read file://, and the host's own icon is no cover of the video: no .jpg, the download finishes
    dl, meta = _downloader(env, None)
    dl.sidecarImg = icon
    finished = []
    dl._finishDownloadFlow = lambda: finished.append(True)
    dl._startImgSidecarDownload(str(tmp_path / "film.mp3"))
    assert finished == [True]
    assert dl.sidecarConsole is None
    assert not (tmp_path / "film.jpg").exists()


def test_buffered_playback_writes_no_sidecar(env, tmp_path):
    # the buffering screen's downloader (allowFinalRename off): no .txt / .jpg next to .iptv_buffering.flv - they
    # stayed behind as ".iptv_buffering 2.txt" ... in the movie folder
    dl, meta = _downloader(env, None)
    dl.allowFinalRename = False
    dl._prepareSidecarData(meta)
    dl._writeTxtSidecar(str(tmp_path / ".iptv_buffering.flv"))
    finished = []
    dl._finishDownloadFlow = lambda: finished.append(True)
    dl._startImgSidecarDownload(str(tmp_path / ".iptv_buffering.flv"))
    assert finished == [True] and dl.sidecarConsole is None
    assert list(tmp_path.iterdir()) == []
