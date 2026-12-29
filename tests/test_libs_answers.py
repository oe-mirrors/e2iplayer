# Offline tests for the small libraries and subtitle providers: what they make of an unusual, a broken or no answer.
# The modules are the real ones on the real pCommon (fixture pc), the enigma2 modules are stubbed.
import base64
import functools
import importlib.abc
import importlib.machinery
import importlib.util
import json
import os
import re
import sys
import threading
import time
import types
import urllib.error
import urllib.request

import pytest

from test_impersonate import PKG, pc  # noqa: F401 - the real pCommon with stubbed enigma2 modules


class _Anything(object):
    """stands in for every enigma2 class / config element"""
    TYPE_ERROR = 0

    def __init__(self, *args, **kwargs):
        self.value = kwargs.get("default", "")

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        value = _Anything()
        setattr(self, name, value)
        return value

    def __call__(self, *args, **kwargs):
        return _Anything()


def _stubSix():
    # urlparserhelper and libs/ecdsa import it; the CI runner has no six installed
    six = sys.modules["six"] = types.ModuleType("six")
    six.PY2, six.integer_types, six.text_type, six.next = False, (int,), str, next
    six.int2byte = lambda number: bytes((number,))
    six.b = lambda s: s.encode("latin-1")
    six.python_2_unicode_compatible = lambda cls: cls
    six.ensure_binary = lambda s, *a: s.encode("utf-8") if isinstance(s, str) else s
    six.ensure_str = lambda s, *a: s.decode("utf-8") if isinstance(s, bytes) else s
    six.moves = sys.modules["six.moves"] = types.ModuleType("six.moves")
    six.moves.reduce = functools.reduce


@pytest.fixture
def load(pc):  # noqa: F811
    def _missing(attr):
        if attr.startswith("__"):
            raise AttributeError(attr)
        return _Anything

    class _Enigma2(importlib.abc.MetaPathFinder, importlib.abc.Loader):
        # every module of enigma2 and the plugin's screens / settings
        def find_spec(self, name, path=None, target=None):
            if name.split(".")[0] in ("Components", "Screens", "Tools", "enigma", "skin") or name in (PKG + ".components.captcha_helper", PKG + ".components.configsecret", PKG + ".components.isubprovider"):
                return importlib.machinery.ModuleSpec(name, self, is_package=True)
            return None

        def create_module(self, spec):
            return None

        def exec_module(self, module):
            module.__getattr__ = _missing

    finder = _Enigma2()
    sys.meta_path.insert(0, finder)
    config = _Anything()
    for name in ("Components.config", PKG + ".tools.iptvtools", PKG + ".components.iptvplayerinit", PKG + ".components.asynccall"):
        sys.modules[name].__getattr__ = _missing
    sys.modules["Components.config"].config = config
    tools = sys.modules[PKG + ".tools.iptvtools"]
    tools.GetCookieDir, tools.rm = tools.GetTmpDir, lambda path: os.path.isfile(path) and os.remove(path)
    if importlib.util.find_spec("six") is None:
        _stubSix()
    secrets = []
    sys.modules[PKG + ".tools.iptvtools"].registerLogSecret = lambda *values: secrets.extend(values)

    def _load(name):
        return importlib.import_module(PKG + "." + name)
    _load.config, _load.secrets, _load.logs = config.plugins.iptvplayer, secrets, pc.logs
    yield _load
    sys.meta_path.remove(finder)


class _Cm(object):
    """pCommon stand-in: the answers one after the other, each (sts, data) or a function(url, params, post)"""

    def __init__(self, real, *answers):
        self.real, self.ph, self.answers, self.requests, self.meta = real, real.ph, list(answers), [], {}

    def __getattr__(self, name):
        return getattr(self.real, name)

    def getPage(self, url, params={}, post=None):
        self.requests.append((url, params, post))
        answer = self.answers.pop(0)
        return answer(url, params, post) if callable(answer) else answer


# ---- packed scripts, playlists

PACKED = "eval(function(p,a,c,k,e,d){while(c--)if(k[c])p=p.replace(new RegExp('\\\\b'+c.toString(a)+'\\\\b','g'),k[c]);return p}('0=\"1\";',2,2,'%s|%s'.split('|'),0,{}))"


def test_unreadable_packed_block_does_not_hide_the_others(load):
    jsunpack = load("libs.jsunpack")
    good = "<script>%s</script>" % (PACKED % ("file", "movie"))
    assert "movie" in jsunpack.get_packed_data(good)
    broken = "<script>%s</script>" % (PACKED % ("a", "b")).replace(",2,2,", ",2,3,")
    assert "movie" in jsunpack.get_packed_data(broken + good)


def test_playlist_of_queries_and_bad_tags(load):
    m3u8 = load("libs.m3u8")
    master = m3u8.inits("#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1000\n?quality=720&t=1\n#EXT-X-STREAM-INF:BANDWIDTH=2000\nhd/index.m3u8\n"
                        "#EXT-X-STREAM-INF:BANDWIDTH=3000\n/root.m3u8\n", "https://a.example/dir/play.php?id=5&x=a/b")
    assert [p.absolute_uri for p in master.playlists] == [
        "https://a.example/dir/play.php?quality=720&t=1", "https://a.example/dir/hd/index.m3u8", "https://a.example/root.m3u8"]
    media = m3u8.inits("#EXTM3U\n#EXT-X-VERSION\n#EXT-X-TARGETDURATION:abc\n#EXTINF:,\na.ts\n#EXTINF:4.5,\nb.ts\n#EXT-X-ENDLIST\n", "https://a.example/dir/v.m3u8")
    assert [s.absolute_uri for s in media.segments] == ["https://a.example/dir/a.ts", "https://a.example/dir/b.ts"]
    assert [s.duration for s in media.segments] == [0.0, 4.5]


# ---- subtitle providers

def _provider(module, name, **attrs):
    cls = getattr(module, name)
    p = cls.__new__(cls)
    p.__dict__.update(attrs)
    return p


def test_opensubtitles_org_login_is_registered_for_the_log(load, pc):  # noqa: F811
    module = load("subproviders.subprov_opensubtitlesorg")
    answer = ("<methodResponse><params><param><value><struct><member><name>token</name><value><string>TOKENSECRET</string></value></member>"
              "<member><name>status</name><value><string>200 OK</string></value></member></struct></value></param></params></methodResponse>")
    p = _provider(module, "OpenSubOrgProvider", cm=_Cm(pc.common(), (True, answer)), defaultParams={}, MAIN_URL="https://api.example/", USER_AGENT="UA", loginToken="")
    seen = []
    p.cm.answers[0] = lambda url, params, post: (seen.append(list(load.secrets)), (True, answer))[1]
    p._doLogin("me", "PLAINSECRET")
    md5 = "%s" % module.hex_md5("PLAINSECRET")
    assert p.loginToken == "TOKENSECRET"
    assert md5 in p.cm.requests[0][2] and md5 in seen[0]  # known before pCommon logs the request
    assert "TOKENSECRET" in load.secrets
    assert not any(md5 in line or "TOKENSECRET" in line for line in load.logs)


def test_opensubtitles_org_rest_login_is_registered_for_the_log(load, pc):  # noqa: F811
    module = load("subproviders.subprov_opensubtitlesorg3")
    answer = "<name>token</name><value><string>TOKENSECRET</string></value><name>status</name><value><string>200 OK</string></value>"
    p = _provider(module, "OpenSubtitlesRest", cm=_Cm(pc.common(), (True, answer)), HTTP_HEADER={}, USER_AGENT="UA")
    assert p._getLoginToken("me", "PLAINSECRET") == "TOKENSECRET"
    assert load.secrets == [module.hex_md5("PLAINSECRET"), "TOKENSECRET"]


def test_napiprojekt_list_title(load, pc):  # noqa: F811
    module = load("subproviders.subprov_napiprojektpl")
    row = ('<tr title="Release"><td><a href="napiprojekt:0123abcd">Movie</a></td><td>1</td><td>23.976</td><td>01:40:00</td><td>x</td><td>y</td><td>9</td></tr>')
    page = '<table class="t"><tbody>%s</tbody></table>' % row
    p = _provider(module, "NapiProjektProvider", cm=_Cm(pc.common(), (True, page)), defaultParams={}, currList=[], dInfo={}, params={})
    p.cleanHtmlStr = pc.common.ph.clean_html if hasattr(pc.common.ph, "clean_html") else load("libs.ph").clean_html
    p.getFullUrl, p.addSubtitle, p.addDir = lambda u: u, p.currList.append, p.currList.append
    p.sortSubtitlesByDurationMatch = lambda: None
    p.listSubtitles({"url": "x", "title": "Movie"})
    assert [item["title"] for item in p.currList] == ["Movie 01:40:00"]


def test_napiprojekt_converts_with_the_language_of_the_file(load, pc, monkeypatch):  # noqa: F811
    # without uchardet the code page comes from the language: the file is Polish, the GUI may be not
    module = load("subproviders.subprov_napiprojektpl")
    monkeypatch.setitem(sys.modules, PKG + ".libs.iptvsubparser", types.SimpleNamespace(_subparser=types.SimpleNamespace(parse=lambda *a: {"type": "subrip"})))
    for name, value in (("IsSubtitlesParserExtensionCanBeUsed", lambda: True), ("GetTmpDir", lambda f="": f), ("GetSubtitlesDir", lambda f="": f), ("rm", lambda f: None)):
        monkeypatch.setattr(module, name, value)
    answer = "<x><fps>25</fps><content><![CDATA[%s]]></content></x>" % base64.b64encode(b"1").decode()
    converted = []
    p = _provider(module, "NapiProjektProvider", cm=_Cm(pc.common(), (True, answer), (True, answer)), defaultParams={}, TMP_FILE_NAME="t")
    p.getFullUrl, p.writeFile, p._getFileName = lambda u: u, lambda *a: True, lambda *a: "out.srt"
    p.converFileToUtf8 = lambda *a: converted.append(a) or True
    assert p.downloadSubtitleFile({"title": "Movie", "lang": "pl", "sub_id": "0123", "imdbid": ""})["path"] == "out.srt"
    assert converted == [("t", "out.srt", "pl")]


# ---- metadata, YouTube

def test_youtube_sign_in_survives_a_network_error(load, monkeypatch):
    oauth = load("libs.youtube_oauth")
    monkeypatch.setattr(oauth.time, "sleep", lambda s: None)
    auth = oauth.YouTubeOAuth.__new__(oauth.YouTubeOAuth)
    answers = [None, {}, {"error": "authorization_pending"}, {"error": "access_denied"}]
    asked = []
    auth._post = lambda url, data: (asked.append(1), answers.pop(0))[1]
    assert auth.pollForToken("CODE", 5, 1800) is False
    assert len(asked) == 4  # only the refusal ends it


def test_channel_feed_caches_are_limited(load, monkeypatch):
    feed = load("libs.ytchannelfeed")
    monkeypatch.setattr(feed, "CACHE_MAX_ENTRIES", 3)
    cache = {}
    for i in range(10):
        feed._remember(cache, i, i)
    feed._remember(cache, 8, "new")
    assert cache == {7: 7, 9: 9, 8: "new"} and list(cache) == [7, 9, 8]


def _videoRenderer(**extra):
    return dict({"videoId": "abcdefghijk", "title": {"runs": [{"text": "One"}]}}, **extra)


def test_youtube_rows_of_streams_on_air_are_marked(load):
    yt = load("libs.youtubeparser")
    parser = yt.YouTubeParser.__new__(yt.YouTubeParser)

    def overlay(style):
        return {"thumbnailOverlayTimeStatusRenderer": {"style": style, "text": {"simpleText": "x"}}}

    def tile(style):
        return {"onSelectCommand": {"watchEndpoint": {"videoId": "abcdefghijk"}}, "metadata": {"tileMetadataRenderer": {"title": {"simpleText": "One"}}},
                "header": {"tileHeaderRenderer": {"thumbnailOverlays": [{"other": {}}, overlay(style)]}}}

    def lockup(style):
        return {"contentId": "abcdefghijk", "contentType": "LOCKUP_CONTENT_TYPE_VIDEO", "metadata": {"lockupMetadataViewModel": {"title": {"content": "One"}}},
                "contentImage": {"thumbnailViewModel": {"overlays": [{"thumbnailBottomOverlayViewModel": {"badges": [{"thumbnailBadgeViewModel": {"text": "x", "badgeStyle": style}}]}}]}}}
    # row of the TV feed, of the search / a channel page (overlay or badge), of the newer pages
    assert parser._tvTileToVideo(tile("LIVE")).get("live") is True
    assert parser.getVideoData(_videoRenderer(thumbnailOverlays=[overlay("LIVE")])).get("live") is True
    assert parser.getVideoData(_videoRenderer(badges=[{"metadataBadgeRenderer": {"style": "BADGE_STYLE_TYPE_LIVE_NOW", "label": "LIVE"}}])).get("live") is True
    assert parser.getLockupVideoData(lockup("THUMBNAIL_OVERLAY_BADGE_STYLE_LIVE")).get("live") is True
    # a film, a stream only announced
    assert "live" not in parser._tvTileToVideo(tile("DEFAULT")) and "live" not in parser._tvTileToVideo(tile("UPCOMING"))
    assert "live" not in parser.getVideoData(_videoRenderer(thumbnailOverlays=[overlay("UPCOMING")], badges=[{"metadataBadgeRenderer": {"style": "BADGE_STYLE_TYPE_SIMPLE", "label": "4K"}}]))
    assert "live" not in parser.getLockupVideoData(lockup("THUMBNAIL_OVERLAY_BADGE_STYLE_DEFAULT"))


@pytest.mark.parametrize("age", ["vor 3 Tagen", "3 days ago", "3 dni temu"])
def test_youtube_row_age_in_every_language(load, age):
    yt = load("libs.youtubeparser")
    rows = [{"metadataParts": [{"text": {"content": "Channel"}}]}, {"metadataParts": [{"text": {"content": "5 views"}}, {"text": {"content": age}}]}]
    item = yt.YouTubeParser.__new__(yt.YouTubeParser).getLockupVideoData({"contentId": "abcdefghijk", "contentType": "LOCKUP_CONTENT_TYPE_VIDEO", "metadata": {"lockupMetadataViewModel": {
        "title": {"content": "One"}, "metadata": {"contentMetadataViewModel": {"metadataRows": rows}}}}})
    assert item["time"] == age and item["desc"] == "Channel | 5 views | " + age


# ---- urlparser

@pytest.fixture
def parsers(load, pc, monkeypatch):  # noqa: F811
    module = load("libs.urlparser")

    def make(*answers):
        pp = module.pageParser.__new__(module.pageParser)
        pp.cm = _Cm(pc.common(), *answers)
        return module, pp
    return make


def test_dead_api_host_is_asked_once(parsers):
    module, pp = parsers(*[(False, "")] * 12)
    assert pp.parserVIDNEST("https://vidnest.fun/movie/5") == []
    assert len(pp.cm.requests) == 1
    # an HTTP error of one server: the others are asked
    module, pp = parsers(*[(False, "")] * 12)
    pp.cm.meta = {"status_code": 404}
    assert pp.parserVIDNEST("https://vidnest.fun/movie/5") == []
    assert len(pp.cm.requests) == 12


def test_hosters_are_not_resolved_without_an_end(parsers, monkeypatch):
    module, pp = parsers()
    clock, asked = [1000.0], []
    monkeypatch.setattr(module, "time", types.SimpleNamespace(time=lambda: clock[0]))
    embeds = ["https://h%d.example/e/1" % i for i in range(20)]
    monkeypatch.setitem(sys.modules, PKG + ".libs.meinecloud", types.SimpleNamespace(MAIN_URL="https://m.example/", MeineCloud=type("MeineCloud", (), {
        "__init__": lambda self, *a: None, "imdbFromUrl": staticmethod(lambda url: "tt1"), "movieLinks": lambda self, imdb: embeds})))

    def run(links):
        def getVideoLinkExt(self, url):
            asked.append(url)
            clock[0] += 25
            return [{"name": "x", "url": url}] if links else []
        monkeypatch.setattr(module, "urlparser", type("urlparser", (), {"checkHostSupport": lambda self, url: 1, "getHostName": lambda self, url, nameOnly: "h", "getVideoLinkExt": getVideoLinkExt}))
        del asked[:]
        return len(pp.parserMEINECLOUD("https://m.example/movie/tt1")), len(asked)
    assert run(True) == (3, 3)
    assert run(False) == (0, 5)


def test_filehost_plays_what_the_browser_sends_back(parsers, monkeypatch, tmp_path):
    module, pp = parsers()
    playlist = '#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="blob:https://filehost.net/1-2",IV=0x01\n#EXTINF:6,\n%s\n#EXT-X-ENDLIST\n'
    segment, answers, jobs = "https://a.example/v/1.js", [], []

    def answer(line, key="000102030405060708090a0b0c0d0eff"):
        return base64.b64encode(json.dumps({"url": "u", "user_agent": "UA", "media": {"playlist": playlist % line, "key": key}}).encode()).decode()

    def processCaptcha(self, sitekey, referer, **kwargs):
        jobs.append((referer, kwargs["captchaType"], json.loads(kwargs["captchaData"])["media"]["playlist"]))
        return answers.pop(0)
    monkeypatch.setitem(sys.modules, PKG + ".libs.recaptcha_mye2i", types.SimpleNamespace(UnCaptchaReCaptcha=type("UnCaptchaReCaptcha", (), {"processCaptcha": processCaptcha})))
    monkeypatch.setattr(module, "GetTmpDir", lambda name="": str(tmp_path / name))
    # closed without a result, a key that is none, a segment only the browser can read, only the first segments with an
    # address: no link, nothing is kept
    answers[:] = ["", answer(segment, "00"), answer("blob:https://filehost.net/3"), answer(segment + "\n#EXTINF:6,\nhttps://segment.invalid/0/11")]
    for _i in range(4):
        assert pp.parserFILEHOST("https://filehost.net/e/abc-1") == []
    assert list(tmp_path.iterdir()) == []
    answers[:] = [answer(segment)]
    links = pp.parserFILEHOST("https://filehost.net/e/abc-1")
    text = (tmp_path / "filehost_abc-1.m3u8").read_text()
    assert len(links) == 1 and links[0]["url"].meta["User-Agent"] == "UA"
    assert segment in text and "blob:" not in text and str(tmp_path / "filehost_abc-1.key") in text
    assert (tmp_path / "filehost_abc-1.key").read_bytes() == bytes(list(range(15)) + [255])
    # the players get playlist and key over the local server, the key as raw bytes
    url = links[0]["url"]
    assert url.startswith("http://127.0.0.1:") and url.endswith(".m3u8") and url.meta["iptv_buffering_reason"] == "hlsseg1"
    served = urllib.request.urlopen(str(url), timeout=5).read().decode()
    keyUrl = re.search(r'URI="(http://127[^"]+[.]key)"', served).group(1)
    assert segment in served and urllib.request.urlopen(keyUrl, timeout=5).read() == bytes(list(range(15)) + [255])
    # started again: without the browser, until the files are 45 minutes old
    assert pp.parserFILEHOST("https://filehost.net/e/abc-1") and len(jobs) == 5
    old = time.time() - 46 * 60
    os.utime(str(tmp_path / "filehost_abc-1.ua"), (old, old))
    answers[:] = [""]
    assert pp.parserFILEHOST("https://filehost.net/e/abc-1") == [] and len(jobs) == 6
    assert jobs[0] == ("https://filehost.net/e/abc-1", "NAV", "preparedManifestUrl")


def test_pixeldrain_folder_links(parsers):
    file = {"type": "file", "path": "/abc/a b.mp4", "name": "a b.mp4", "file_type": "video/mp4"}
    folder = {"type": "dir", "path": "/abc", "name": "abc", "file_type": ""}
    api = "https://pixeldrain.com/api/filesystem"
    for link, answer in (("abc/a%20b.mp4", {"path": [folder, file], "children": []}),
                         ("abc", {"path": [folder], "children": [file, dict(file, file_type="image/png")]})):
        _module, pp = parsers((True, json.dumps(answer)))
        assert [str(x["url"]) for x in pp.parserPIXELDRAIN("https://pixeldrain.com/d/" + link)] == [api + "/abc/a%20b.mp4"]
    _module, pp = parsers((True, '{"success":false,"value":"not_found"}'))
    assert pp.parserPIXELDRAIN("https://pixeldrain.com/d/abc") == []


def test_krakenfiles_video_page(parsers):
    page = '<video><source src="https://hs1.krakencloud.net/play/video/AbC" type="video/mp4" /></video>'
    module, pp = parsers((True, page), (True, "xx"))
    links = pp.parserKRAKENFILES("https://krakenfiles.com/view/a/file.html")
    assert [str(x["url"]) for x in links] == ["https://hs1.krakencloud.net/play/video/AbC"]
    # the storage server is down: no link the player would wait for
    module, pp = parsers((True, page), (False, ""))
    assert pp.parserKRAKENFILES("https://krakenfiles.com/view/a/file.html") == []


def test_loadvid_playlist_over_the_local_server(parsers, monkeypatch, tmp_path):
    page = "videoHash: 'aB1', videoUrl: '', videoToken: 'tok'"
    module, pp = parsers((True, page), (True, "#EXTM3U\n#EXTINF:6,\nhttps://a.example/1.png\n"))
    monkeypatch.setattr(module, "GetTmpDir", lambda name="": str(tmp_path / name))
    url = pp.parserLOADVID(module.strwithmeta("https://cdn.loadvid.com/videos/play/aB1"))[0]["url"]
    assert url.startswith("http://127.0.0.1:") and url.meta["iptv_buffering_reason"] == "hlsseg1"
    assert b"https://a.example/1.png" in urllib.request.urlopen(str(url), timeout=5).read()


@pytest.mark.parametrize("bits, scheme, reason", [(3, "http://127.0.0.1:", "hlsseg1,hlsseg2"), (0, "", None)])
def test_fastplay_without_the_buffer_only_with_exteplayer3_188(parsers, monkeypatch, tmp_path, bits, scheme, reason):
    master = '#EXTM3U\n#EXT-X-MEDIA:TYPE=AUDIO,NAME="tr",DEFAULT=YES,URI="a.txt"\n#EXT-X-STREAM-INF:RESOLUTION=1280x720\nv.txt\n'
    media = "#EXTM3U\n#EXTINF:6,\nhttps://a.example/%s.jpg\n"
    module, pp = parsers((True, 'STF_KOPRU = {src: "/m.txt"}'), (True, master), (True, media % "v"), (True, media % "a"))
    monkeypatch.setattr(module, "GetTmpDir", lambda name="": str(tmp_path / name))
    monkeypatch.setattr(module, "extePlayer3PlaysAnyHls", lambda: bits == 3)
    links = pp.parserFASTPLAY(module.strwithmeta("https://fastplay.mom/video/1"))
    meta = links[0]["url"].meta
    assert len(links) == 1 and meta.get("iptv_buffering_reason") == reason and meta["iptv_buffering"] == "required"
    for key, name in (("video_url", "v"), ("audio_url", "a")):
        assert meta[key].startswith(scheme or str(tmp_path))
        text = urllib.request.urlopen(str(meta[key]), timeout=5).read().decode() if scheme else open(meta[key]).read()
        assert media % name == text


def test_old_local_playlists_are_removed(parsers, tmp_path):
    module, _pp = parsers()
    old, new, other = tmp_path / "loadvid_a.m3u8", tmp_path / "loadvid_b.m3u8", tmp_path / "peestream_a_key"
    for path in (old, new, other):
        path.write_text("x")
    os.utime(str(old), (time.time() - 5 * 3600,) * 2)
    os.utime(str(other), (time.time() - 5 * 3600,) * 2)
    module._removeOldPlaylists("loadvid_")
    assert not old.exists() and new.exists() and other.exists()


def test_failed_first_request_of_a_hoster(parsers):
    module, pp = parsers((False, None))
    assert not pp.parserUSERSCLOUDCOM("https://userscloud.com/x")
    module, pp = parsers((False, None))
    assert pp.parserSTREAMTAPE(module.strwithmeta("https://streamtape.com/e/x")) == []


def test_external_service_stays_off_when_the_setting_cannot_be_read(parsers, monkeypatch):
    _module, pp = parsers()

    def broken():
        raise RuntimeError("x")
    monkeypatch.setitem(sys.modules, PKG + ".components.iptvconfigmenu", types.SimpleNamespace(IsExternalResolveAllowed=broken))
    assert pp._externalResolveAllowed("x") is False


def test_playlist_lines_are_not_logged(parsers, load):
    # an IPTV provider's address holds the login, the function runs for every line of the list
    module, _pp = parsers()
    url = module.urlparser.decorateParamsFromUrl("http://tv.example/live/USERSECRET/PWSECRET/1.ts|User-Agent=UA&Referer=http://r.example/?password=PWSECRET")
    assert url.meta["User-Agent"] == "UA"
    assert not any("SECRET" in line for line in load.logs)


# ---- captcha services

@pytest.mark.parametrize("name, cls", [("recaptcha_v2_2captcha", "UnCaptchaReCaptcha")])
def test_2captcha_final_error_ends_the_polling(load, pc, monkeypatch, name, cls):  # noqa: F811
    module = load("libs." + name)
    cls = cls if hasattr(module, cls) else next(n for n in dir(module) if n.startswith("UnCaptcha"))
    monkeypatch.setattr(module, "time", types.SimpleNamespace(sleep=lambda s: None))
    left = [300]
    monkeypatch.setattr(module, "GetIPTVSleep", lambda: types.SimpleNamespace(Sleep=lambda *a: None, Reset=lambda: None, getTimeout=lambda: left[0]))
    messages = []
    answers = [(True, '{"status": 1, "request": "77"}'), (True, '{"status": 0, "request": "CAPCHA_NOT_READY"}'),
               (True, '{"status": 0, "request": "ERROR_CAPTCHA_UNSOLVABLE"}')]

    def last(url, params, post):
        left[0] = 0
        return True, '{"status": 0, "request": "ERROR_CAPTCHA_UNSOLVABLE"}'
    solver = getattr(module, cls).__new__(getattr(module, cls))
    solver.MAIN_URL = "https://2captcha.com/"
    if name.startswith("hcaptcha"):
        answers.insert(0, (True, "192.0.2.1"))
    solver.cm = _Cm(pc.common(), *(answers + [last]))
    solver.sessionEx = types.SimpleNamespace(waitForFinishOpen=lambda *a, **k: messages.append(a[1]))
    assert solver.processCaptcha("sitekey", "https://a.example/") == ""
    assert solver.cm.answers == [last], messages  # not asked on
    assert "ERROR_CAPTCHA_UNSOLVABLE" in messages[0]


def test_altcha_number_near_the_maximum(load):
    helper = load("libs.urlparserhelper")
    from hashlib import sha256
    number = 60000
    params = {"algorithm": "SHA-256", "salt": "abc", "challenge": sha256(("abc%d" % number).encode()).hexdigest(), "maxnumber": number}
    assert json.dumps(helper.altchaSolve(params)).find(str(number)) >= 0


# ---- live TV

def test_weebtv_channel_with_more_viewers(load, monkeypatch):
    weeb = load("libs.weebtv")
    api = weeb.WeebTvApi.__new__(weeb.WeebTvApi)
    channel = {"channel_name": "one", "channel_title": "One", "channel_description": "", "channel_logo_url": "", "rank": "1", "multibitrate": "0", "user_name": "u", "channel_tags": ""}
    api._getJsonFromAPI = lambda url: {"0": dict(channel, channel_online="0"), "1": dict(channel, channel_online="1"), "2": dict(channel, channel_online="2")}
    items = api.getChannelsList("x")
    assert [(i["title"].rsplit(" ", 1)[-1], i["url"]) for i in items] == [("offline", ""), ("online", "one"), ("online", "one")]


def test_filmon_second_try_uses_the_new_session(load):
    filmon = load("libs.filmonapi")
    api = filmon.FilmOnComApi.__new__(filmon.FilmOnComApi)
    api.middleware, api.session_key, api.jsonData = "https://m.example", "old", {"groups": []}
    asked = []

    def getPage(url, *args):
        asked.append(url)
        return (True, '[{"id": 1}]') if "session_key=new" in url else (False, "")

    def initSession(force=False):
        if force:
            api.session_key = "new"
        return True
    api.cm, api.initSession = types.SimpleNamespace(getPage=getPage), initSession
    assert api._getJsonData("groups") and api.jsonData["groups"] == [{"id": 1}]
    assert [u.rsplit("=", 1)[-1] for u in asked] == ["old", "new"]


# ---- local relays

def _get(url):
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, b""


@pytest.mark.parametrize("error, status", [(urllib.error.HTTPError("u", 404, "gone", {}, None), 404), (urllib.error.URLError("no route"), 502), (ValueError("x"), 502)])
def test_vidxgo_relay_answers_when_the_cdn_does_not(load, monkeypatch, error, status):
    relay = load("libs.vidxgorelay")

    def _open(url, headers, timeout=20):
        raise error
    monkeypatch.setattr(relay, "_open", _open)
    monkeypatch.setitem(relay._entries, "tok", {"lock": threading.Lock(), "expire": time.time() + 1000, "dir": "https://cdn.example/", "query": "t=1", "path": "1"})
    server = relay.ThreadingHTTPServer(("127.0.0.1", 0), relay._Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        assert _get("http://127.0.0.1:%d/vx/tok/seg1.ts" % server.server_address[1])[0] == status
        assert _get("http://127.0.0.1:%d/vx/tok/index.m3u8" % server.server_address[1])[0] == status
    finally:
        server.shutdown()
        server.server_close()
    assert not any("closed by the player" in line for line in load.logs)


def test_dash_subtitle_second_request_after_a_failed_one(load, monkeypatch):
    # two requests at the same time, the first one fails: the second loads the text itself
    dash = load("libs.dashmpd")
    running, go, calls = threading.Event(), threading.Event(), []

    def loadSubtitle(self, entry, started=False):
        calls.append(started)
        if len(calls) == 1:
            running.set()
            go.wait(10)
            self.send_error(502)
            return
        if not started:
            self._startVtt()
            self._write("WEBVTT\n\n")
        self._write("CUE")
        entry["vtt"] = "WEBVTT\n\nCUE"
    monkeypatch.setattr(dash._Handler, "_loadSubtitle", loadSubtitle)
    monkeypatch.setattr(dash, "SUBTITLE_KEEPALIVE", 0.05)
    entry = {}
    monkeypatch.setattr(dash._Handler, "do_GET", lambda self: self._serveSubtitle(entry))
    server = dash.ThreadingHTTPServer(("127.0.0.1", 0), dash._Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d/x.vtt" % server.server_address[1]
    results = {}
    try:
        first = threading.Thread(target=lambda: results.update(first=_get(url)))
        first.start()
        assert running.wait(10)
        second = threading.Thread(target=lambda: results.update(second=_get(url)))
        second.start()
        time.sleep(0.3)
        go.set()
        first.join(10)
        second.join(10)
    finally:
        go.set()
        server.shutdown()
        server.server_close()
    assert results["first"][0] == 502
    body = results["second"][1].decode()
    assert results["second"][0] == 200 and body.startswith("WEBVTT\n\n") and body.count("WEBVTT") == 1 and body.endswith("CUE")
    assert calls == [False, True]
