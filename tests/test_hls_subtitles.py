# -*- coding: utf-8 -*-
# Offline tests for HLS subtitle renditions: getDirectM3U8Playlist (IPTVPlayer/libs/urlparserhelper.py) lists them
# with their media playlist url marked 'hls' (no request per track), the helpers of
# IPTVPlayer/iptvdm/downloaderhelpers.py turn such a playlist into its segment urls and the fetched segments into
# one WebVTT text, and a download's subtitle fetch runs the segments as a second wget step. The enigma2 /
# E2iPlayer imports are stubbed; strwithmeta and the vendored m3u8 parser are the real ones.
import importlib.util
import os
import shutil
import subprocess
import sys
import types

import pytest

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "IPTVPlayer")
PKG = "Plugins.Extensions.IPTVPlayer"

MASTER = """#EXTM3U
#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="sub1",LANGUAGE="fi",NAME="Suomi",AUTOSELECT=YES,DEFAULT=YES,URI="subs/fi/index.m3u8"
#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="sub1",LANGUAGE="sv",NAME="Svenska",URI="https://cdn.example/subs/sv.m3u8?t=1"
#EXT-X-STREAM-INF:BANDWIDTH=1000000,RESOLUTION=1280x720,CODECS="avc1.64001f,mp4a.40.2",SUBTITLES="sub1"
v720/index.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=500000,RESOLUTION=640x360,CODECS="avc1.64001e,mp4a.40.2",SUBTITLES="sub1"
v360/index.m3u8
"""

SUB_PLAYLIST = """#EXTM3U
#EXT-X-TARGETDURATION:6
#EXT-X-VERSION:3
#EXT-X-MEDIA-SEQUENCE:0
#EXT-X-PLAYLIST-TYPE:VOD
#EXTINF:6.00000,
seg0.vtt
#EXTINF:6.00000,
seg1.vtt?tok=a
#EXTINF:6.00000,
https://other.example/seg2.vtt
#EXT-X-ENDLIST
"""

SEG0 = "WEBVTT\nX-TIMESTAMP-MAP=MPEGTS:900000,LOCAL:00:00:00.000\n\nSTYLE\n::cue { color: yellow }\n\n1\n00:00:01.000 --> 00:00:02.000\nHello\n\n2\n00:00:05.500 --> 00:00:06.500\nacross the boundary\n"
SEG1 = "﻿WEBVTT\nX-TIMESTAMP-MAP=MPEGTS:900000,LOCAL:00:00:00.000\n\nSTYLE\n::cue { color: red }\n\n1\n00:00:05.500 --> 00:00:06.500\nacross the boundary\n\n2\n00:00:07.000 --> 00:00:08.000\nWorld"
SEG2 = "WEBVTT\r\nX-TIMESTAMP-MAP=MPEGTS:900000,LOCAL:00:00:00.000\r\n\r\n1\r\n00:00:13.000 --> 00:00:14.000\r\nBye\r\n"


def _stubModule(name, **attrs):
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    sys.modules[name] = mod
    return mod


def _load(name, path, package=False):
    spec = importlib.util.spec_from_file_location(name, path, submodule_search_locations=[os.path.dirname(path)] if package else None)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class _FakeCommon(object):
    pages = {}
    requests = []

    @staticmethod
    def getParamsFromUrlWithMeta(url, baseHeaderOutParams=None):
        meta = getattr(url, "meta", {})
        return {"header": dict((k, v) for k, v in meta.items() if k in ("User-Agent", "Referer", "Origin", "Cookie"))}, None

    def getPage(self, url, params={}, post_data=None):
        _FakeCommon.requests.append(url)
        if url not in _FakeCommon.pages:
            self.meta = {"status_code": _FakeCommon.failStatus} if getattr(_FakeCommon, "failStatus", None) else {}
            return False, ""
        return True, sys.modules[PKG + ".tools.iptvtypes"].strwithmeta(_FakeCommon.pages[url], {"url": url})


class _Config(object):
    def __init__(self, mode="srt", lang="all"):
        self.plugins = types.SimpleNamespace(iptvplayer=types.SimpleNamespace(
            download_subtitles=types.SimpleNamespace(value=mode), download_subtitles_lang=types.SimpleNamespace(value=lang)))


class _Console(object):
    instances = []

    def __init__(self):
        self.appClosed = object()
        self.cmds = []
        _Console.instances.append(self)

    def execute(self, cmd):
        self.cmds.append(cmd)


def _script(d):
    # the wget lines of the running fetch: the console only starts their script file
    assert _Console.instances[-1].cmds[0].startswith('sh "')
    with open(d.subScript, encoding="utf-8") as f:
        return f.read().splitlines()


@pytest.fixture
def env(tmp_path):
    saved = dict(sys.modules)
    for pkg in ("Plugins", "Plugins.Extensions", PKG, PKG + ".tools", PKG + ".libs", PKG + ".components", PKG + ".iptvdm",
                "Tools", "Components"):
        _stubModule(pkg)
    _stubModule(PKG + ".tools.iptvtools", AtomicWriteBytes=lambda p, d: open(p, 'wb').write(d), AtomicWriteText=lambda p, t, e='utf-8', er='replace': open(p, 'wb').write(t.encode(e, er)), printDBG=lambda *a: None, printExc=lambda *a: None, CSelOneLink=object,
                eConnectCallback=lambda *a: a, GetNice=lambda *a: 0, E2PrioFix=lambda cmd, *a: cmd,
                GetTmpDir=lambda name="": str(tmp_path / name), GetDefaultLang=lambda *a: "en")
    _stubModule("Components.config", config=_Config())
    _stubModule("Tools.BoundFunction", boundFunction=lambda f, *a: f)
    _stubModule("enigma", eConsoleAppContainer=_Console)
    hostErrors = []
    _stubModule(PKG + ".components.iptvplayerinit", TranslateTXT=lambda text: text, SetIPTVPlayerLastHostError=hostErrors.append)
    _stubModule(PKG + ".libs.pCommon", common=_FakeCommon, maskSecrets=lambda value: value, CParsingHelper=object)
    _stubModule(PKG + ".libs.curlimpersonate")
    try:
        import six  # noqa: F401 - urlparserhelper imports it; the CI runner has no six installed
    except ImportError:
        _stubModule("six", ensure_binary=lambda s, *a: s.encode("utf-8") if isinstance(s, str) else s,
                    ensure_str=lambda s, *a: s.decode("utf-8") if isinstance(s, bytes) else s)
    _load(PKG + ".tools.iptvtypes", os.path.join(ROOT, "tools", "iptvtypes.py"))
    _load(PKG + ".libs.dashmpd", os.path.join(ROOT, "libs", "dashmpd.py"))
    m3u8 = _load(PKG + ".libs.m3u8", os.path.join(ROOT, "libs", "m3u8", "__init__.py"), package=True)
    sys.modules[PKG + ".libs"].m3u8 = m3u8
    _stubModule(PKG + ".iptvdm.iptvdh", DMHelper=types.SimpleNamespace(
        getDownloaderParamFromUrl=lambda url: (url, dict(getattr(url, "meta", {}))),
        getBaseWgetCmd=lambda params: "wget" + "".join(' --header "%s: %s"' % kv for kv in sorted(params.items()) if kv[0] in ("User-Agent", "Referer", "Origin")),
        STS=types.SimpleNamespace(DOWNLOADED="DOWNLOADED")))
    dh = _load(PKG + ".iptvdm.downloaderhelpers", os.path.join(ROOT, "iptvdm", "downloaderhelpers.py"))
    uph = _load(PKG + ".libs.urlparserhelper", os.path.join(ROOT, "libs", "urlparserhelper.py"))
    _FakeCommon.pages = {}
    _FakeCommon.requests = []
    _FakeCommon.failStatus = None
    _Console.instances = []
    yield types.SimpleNamespace(dh=dh, uph=uph, strwithmeta=sys.modules[PKG + ".tools.iptvtypes"].strwithmeta, tmp=tmp_path, hostErrors=hostErrors)
    sys.modules.clear()
    sys.modules.update(saved)


def test_master_lists_hls_tracks_without_fetching_them(env):
    master = "https://vod.example/a/master.m3u8"
    _FakeCommon.pages[master] = MASTER
    links = env.uph.getDirectM3U8Playlist(env.strwithmeta(master, {"User-Agent": "UA", "Referer": "https://site/"}), checkExt=False)
    assert links
    tracks = links[0]["url"].meta["external_sub_tracks"]
    assert [(t["lang"], t["format"], t["hls"]) for t in tracks] == [("fi", "vtt", True), ("sv", "vtt", True)]
    assert tracks[0]["url"] == "https://vod.example/a/subs/fi/index.m3u8"
    assert tracks[0]["url"].meta["Referer"] == "https://site/"
    assert _FakeCommon.requests == [master]  # the master only, no subtitle playlist


def test_is_hls_track(env):
    dh = env.dh
    assert dh.isHlsSubtitleTrack({"url": "https://x/sub.vtt", "hls": True})
    assert dh.isHlsSubtitleTrack({"url": "https://x/subs/en.M3U8?token=1"})
    assert not dh.isHlsSubtitleTrack({"url": "https://x/sub.vtt?f=.m3u8"})
    assert not dh.isHlsSubtitleTrack({"url": "https://x/sub.srt"})


def test_segment_urls_resolved_and_deduplicated(env):
    dh = env.dh
    base = "https://vod.example/a/subs/fi/index.m3u8?sig=1"
    assert dh.hlsSubtitleSegmentUrls(SUB_PLAYLIST, base) == ["https://vod.example/a/subs/fi/seg0.vtt", "https://vod.example/a/subs/fi/seg1.vtt?tok=a",
                                                               "https://other.example/seg2.vtt"]
    same = "#EXTM3U\n#EXT-X-TARGETDURATION:6\n" + "#EXTINF:6,\nfull.vtt\n" * 50 + "#EXT-X-ENDLIST\n"
    assert dh.hlsSubtitleSegmentUrls(same.encode("utf-8"), base) == ["https://vod.example/a/subs/fi/full.vtt"]
    assert dh.hlsSubtitleSegmentUrls(SEG0, base) == []
    assert dh.hlsSubtitleSegmentUrls("<html>403</html>", base) == []
    assert dh.hlsSubtitleSegmentUrls(MASTER, base) == []


def test_join_keeps_one_header_and_cue_order(env):
    dh = env.dh
    for parts in ([SEG0, SEG1, SEG2], SEG0 + SEG1 + SEG2):  # list of texts, or wget's -O file
        text = dh.joinWebVttSegments(parts)
        assert text.startswith("WEBVTT\nX-TIMESTAMP-MAP=MPEGTS:900000,LOCAL:00:00:00.000\n\nSTYLE\n::cue { color: yellow }\n\n1\n")
        assert text.count("WEBVTT") == 1 and text.count("X-TIMESTAMP-MAP") == 1 and "color: red" not in text
        assert text.count("across the boundary") == 1
        cues = [line for line in text.split("\n") if "-->" in line]
        assert cues == ["00:00:01.000 --> 00:00:02.000", "00:00:05.500 --> 00:00:06.500", "00:00:07.000 --> 00:00:08.000",
                        "00:00:13.000 --> 00:00:14.000"]
        assert "\r" not in text and "﻿" not in text and text.endswith("Bye\n")
        srt, ext = dh.subtitleToSrt(text)
        assert ext == "srt" and srt.count("-->") == 4
    assert dh.joinWebVttSegments([]) == ""


def test_youtube_automatic_captions_to_srt(env):
    dh = env.dh
    head = "WEBVTT\nKind: captions\nLanguage: en\n\n"
    # no word times: the cues start with a line of one blank, the ones between are empty
    music = head + ("00:00:07.340 --> 00:00:24.840 align:start position:0%\n \n[Music]\n\n"
                    "00:00:24.840 --> 00:00:24.850 align:start position:0%\n \n \n\n"
                    "00:00:24.850 --> 00:00:30.270 align:start position:0%\n \n[Music]\n\n")
    assert dh.subtitleToSrt(music) == ("1\n00:00:07,340 --> 00:00:24,840\n[Music]\n\n2\n00:00:24,850 --> 00:00:30,270\n[Music]\n", "srt")
    # word times: every line once, a line really said twice stays
    speech = head + ("00:00:12.559 --> 00:00:14.350 align:start position:0%\n \nso<00:00:12.759><c> in</c>\n\n"
                     "00:00:14.350 --> 00:00:14.360 align:start position:0%\nso in\n \n\n"
                     "00:00:14.360 --> 00:00:17.029 align:start position:0%\nso in\ncollege<00:00:15.360><c> I</c>\n\n"
                     "00:00:17.029 --> 00:00:17.039 align:start position:0%\ncollege I\n \n\n"
                     "00:00:17.039 --> 00:00:19.000 align:start position:0%\ncollege I\ncollege<00:00:18.000><c> I</c>\n\n"
                     "00:00:19.000 --> 00:00:19.010 align:start position:0%\ncollege I\n \n\n"
                     "00:00:19.010 --> 00:00:21.000 align:start position:0%\n \ncollege<00:00:20.000><c> I</c>\n")
    assert dh.subtitleToSrt(speech)[0] == ("1\n00:00:12,559 --> 00:00:14,350\nso in\n\n2\n00:00:14,360 --> 00:00:17,029\ncollege I\n\n"
                                           "3\n00:00:17,039 --> 00:00:19,000\ncollege I\n\n4\n00:00:19,010 --> 00:00:21,000\ncollege I\n")


def test_blank_line_between_srt_cues(env):
    # SubRip with blanks in the separator line, with and without cue numbers
    for number in ("2\n", ""):
        srt = "1\n00:00:01,000 --> 00:00:02,000\nOne\n \n" + number + "00:00:03,000 --> 00:00:04,000\nTwo\nlines\n"
        assert env.dh.subtitleToSrt(srt) == ("1\n00:00:01,000 --> 00:00:02,000\nOne\n\n2\n00:00:03,000 --> 00:00:04,000\nTwo\nlines\n", "srt")


def test_download_subtitle_fetch_follows_hls_playlist(env):
    dh = env.dh

    class Downloader(dh.SidecarMixin):
        allowFinalRename = True

        def __init__(self):
            self._initSidecarState()
            self.finished = 0

        def _finishDownloadFlow(self):
            self.finished += 1

    d = Downloader()
    playlist = env.strwithmeta("https://vod.example/a/subs/fi/index.m3u8", {"Referer": "https://site/"})
    d._startSubtitleFetch({"User-Agent": "UA", "external_sub_tracks": [{"title": "Suomi", "lang": "fi", "url": playlist, "format": "vtt", "hls": True}]})
    assert d.subFetching and len(_Console.instances) == 1
    job = d.subJobs[0]
    assert "index.m3u8" in _script(d)[0]
    # wget wrote the playlist: a second run fetches its segments into the same file
    with open(job["tmp"], "w") as f:
        f.write(SUB_PLAYLIST)
    d.subWaiting = True
    d._subtitleFetchFinished(0)
    assert d.subFetching and d.finished == 0 and len(_Console.instances) == 2 and job["hls"]
    cmd = _script(d)[0]
    tmpQuoted = dh.shellQuote(job["tmp"])  # the temp path of Windows test runs has backslashes
    assert '-i "%s.list"' % tmpQuoted in cmd and '-O "%s"' % tmpQuoted in cmd and 'Referer: https://site/' in cmd and 'User-Agent: UA' in cmd
    with open(job["tmp"] + ".list") as f:
        assert f.read().split() == dh.hlsSubtitleSegmentUrls(SUB_PLAYLIST, playlist)
    with open(job["tmp"], "w", encoding="utf-8", newline="") as f:  # the bytes as wget wrote them (SEG2: CRLF)
        f.write(SEG0 + SEG1 + SEG2)
    d._subtitleFetchFinished(0)
    assert not d.subFetching and d.finished == 1 and len(_Console.instances) == 2
    video = str(env.tmp / "Movie.mp4")
    files = d._writeSubtitleFiles(video)
    assert [f["path"] for f in files] == [str(env.tmp / "Movie.fi.srt")]
    with open(files[0]["path"], encoding="utf-8") as f:
        srt = f.read()
    assert srt.count("-->") == 4 and srt.startswith("1\n00:00:01,000 --> 00:00:02,000\nHello\n")
    d._clearSubtitleData()
    assert not os.path.exists(job["tmp"] + ".list") and not os.path.exists(job["tmp"] + ".sh")


def test_plain_vtt_track_needs_no_second_run(env):
    dh = env.dh

    class Downloader(dh.SidecarMixin):
        allowFinalRename = True

        def _finishDownloadFlow(self):
            pass

    d = Downloader()
    d._initSidecarState()
    d._startSubtitleFetch({"external_sub_tracks": [{"title": "English", "lang": "en", "url": "https://x/en.vtt"}]})
    with open(d.subJobs[0]["tmp"], "w") as f:
        f.write(SEG0)
    d._subtitleFetchFinished(0)
    assert not d.subFetching and len(_Console.instances) == 1 and not d.subJobs[0]["hls"]


def test_video_origin_only_when_the_plain_fetch_fails(env):
    # VOE's subtitle server answers 404 to any Origin: the first wget goes without it, the next with the track's own
    # headers only, the last with the video's Origin; a track with its own Origin keeps it
    dh = env.dh

    class Downloader(dh.SidecarMixin):
        allowFinalRename = True

        def _finishDownloadFlow(self):
            pass

    d = Downloader()
    d._initSidecarState()
    own = env.strwithmeta("https://subs.example/c.srt", {"Origin": "https://own.example"})
    d._startSubtitleFetch({"User-Agent": "UA", "Referer": "https://voe.sx/e/1", "Origin": "https://voe.sx/", "external_sub_tracks": [
        {"title": "German", "lang": "de", "url": "https://subs.example/a_de.srt"},
        {"title": "English", "lang": "en", "url": own}]})
    first, ownCmd = _script(d)
    plain, bare, retry = first.split(" || ")
    assert all("a_de.srt" in cmd and "[ -s " in cmd for cmd in (plain, bare, retry))
    assert "Origin" not in plain and "Referer: https://voe.sx/e/1" in plain and "User-Agent: UA" in plain
    assert "Origin" not in bare and "Referer" not in bare and "User-Agent: UA" not in bare
    assert "Origin: https://voe.sx/" in retry and "Referer: https://voe.sx/e/1" in retry
    assert ownCmd.count(" || ") == 1 and ownCmd.count("Origin: https://own.example") == 2 and "voe.sx/\"" not in ownCmd
    assert first.endswith(" > /dev/null 2>&1") and ownCmd.endswith(" > /dev/null 2>&1")
    # the segments of an HLS playlist fetched that way: the same fallback
    job = d.subJobs[0]
    with open(job["tmp"], "w") as f:
        f.write(SUB_PLAYLIST)
    with open(d.subJobs[1]["tmp"], "w") as f:
        f.write(SEG0)
    d._subtitleFetchFinished(0)
    seg = _script(d)[0]
    assert job["hls"] and seg.count("-i ") == 3 and seg.split(" || ")[0].count("Origin") == 0 and "Origin: https://voe.sx/" in seg
    d._clearSubtitleData()
    # no headers from the video: one wget per track
    d = Downloader()
    d._initSidecarState()
    d._startSubtitleFetch({"external_sub_tracks": [{"title": "English", "lang": "en", "url": "https://x/en.vtt"}]})
    assert " || " not in _script(d)[0]


@pytest.mark.skipif(not shutil.which("sh"), reason="needs a shell")
def test_empty_answer_is_tried_again(env):
    # the script run by a real shell with a wget that answers 200 without a body to the video's Referer
    dh = env.dh

    class Downloader(dh.SidecarMixin):
        allowFinalRename = True

        def _finishDownloadFlow(self):
            pass

    d = Downloader()
    d._initSidecarState()
    tracks = [{"title": "Slovak", "lang": "slk", "url": "https://x/%d.srt" % i} for i in range(25)]
    d._startSubtitleFetch({"Referer": "https://site/", "Origin": "https://site", "external_sub_tracks": tracks})
    lines = _script(d)
    wget = ('wget() { echo x >> calls; for a in "$@"; do last="$a"; done; : > "$last"; '
            'case "$*" in *Referer*) return 0;; esac; echo text > "$last"; }\n')
    script = wget + "\n".join(lines)
    with open(str(env.tmp / "run.sh"), "w", newline="\n") as f:
        f.write(script)
    subprocess.run([shutil.which("sh"), "run.sh"], cwd=str(env.tmp), check=True, timeout=50)
    assert len(d.subJobs) == len(lines)
    assert all(os.path.getsize(job["tmp"]) == 5 for job in d.subJobs)
    with open(str(env.tmp / "calls")) as f:
        assert len(f.readlines()) == 2 * len(lines)  # the third step is not needed
    path = d.subScript
    d._subtitleFetchFinished(0)
    assert not os.path.exists(path) and not d.subFetching


def test_language_codes(env):
    for name, code, mkv in (("Indonesian", "id", "ind"), ("may", "ms", "may"), ("slk", "sk", "slo"), ("Thai", "th", "tha"), ("vie", "vi", "vie")):
        assert env.dh.subtitleLangCode(name) == code and env.dh.MKV_LANG_CODES[code] == mkv


def test_failed_mpd_request_tells_why(env):
    # an MPD the site refused: the empty link list gets the HTTP status as message (livesim: 429)
    _FakeCommon.failStatus = 429
    assert env.uph.getMPDLinksWithMeta("https://livesim.example/live/Manifest.mpd", checkExt=False) == []
    assert env.hostErrors == ["Loading livesim.example failed due to following error: HTTP 429 (Too Many Requests)"]
    # no answer at all (no status): no message
    _FakeCommon.failStatus = None
    del env.hostErrors[:]
    assert env.uph.getMPDLinksWithMeta("https://down.example/a.mpd", checkExt=False) == []
    assert env.hostErrors == []


def test_drm_only_mpd_tells_why(env):
    # an MPD with encrypted representations only: no links, the DRM message
    url = "https://drm.example/a.mpd"
    _FakeCommon.pages[url] = ('<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" mediaPresentationDuration="PT1M"><Period>'
                              '<AdaptationSet contentType="video" mimeType="video/mp4"><ContentProtection schemeIdUri="urn:mpeg:dash:mp4protection:2011"/>'
                              '<Representation id="v" bandwidth="1" width="1280" height="720" codecs="avc1.4d401f"/></AdaptationSet></Period></MPD>')
    assert env.uph.getMPDLinksWithMeta(url, checkExt=False) == []
    assert env.hostErrors == ["Video with DRM protection."]


def test_vp9_last_also_without_sorting(env):
    # the URL list asks without sortWithMaxBandwidth: VP9 still behind every H.264 link (Shaka angel-one had it from
    # row 6 on, between the audio tracks - box log 28.10.)
    url = "https://vp9.example/a.mpd"
    sets = ''.join('<AdaptationSet contentType="audio" mimeType="audio/mp4" lang="%s" codecs="mp4a.40.2"><Representation id="%s" bandwidth="1"/></AdaptationSet>' % (lang, lang)
                   for lang in ("de", "en"))
    _FakeCommon.pages[url] = ('<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" mediaPresentationDuration="PT1M"><Period>'
                              '<AdaptationSet contentType="video" mimeType="video/mp4">'
                              '<Representation id="h" bandwidth="2" width="720" height="576" codecs="avc1.4d401e"/>'
                              '<Representation id="v" bandwidth="1" width="720" height="576" codecs="vp09.00.30.08"/></AdaptationSet>'
                              + sets + '</Period></MPD>')
    names = [lk["name"] for lk in env.uph.getMPDLinksWithMeta(url, checkExt=False)]
    assert [n.split()[-1] for n in names] == ["H.264", "H.264", "VP9", "VP9"], names


def test_subtitle_mux_flags_default_and_forced(env):
    dh = env.dh
    sys.modules[PKG + ".iptvdm.iptvdh"].DMHelper.GET_FFMPEG_PATH = lambda: "ffmpeg"

    class Downloader(dh.SidecarMixin):
        allowFinalRename = True

        def __init__(self):
            self._initSidecarState()
            self.filePath = str(env.tmp / "Film.mkv")

    files = [{"path": str(env.tmp / "Film.en.srt"), "lang": "en", "title": "English (forced)"},
             {"path": str(env.tmp / "Film.en.2.srt"), "lang": "en", "title": "English"},
             {"path": str(env.tmp / "Film.fr.srt"), "lang": "fr", "title": "Fran\u00e7ais (automatique)"}]
    assert Downloader()._startSubtitleEmbed(files)
    cmd = _Console.instances[-1].cmds[0]
    # the full English track is the default one (box language en), the forced one flagged forced, the rest 0
    assert "-disposition:s:0 forced " in cmd and "-disposition:s:1 default " in cmd and "-disposition:s:2 0 " in cmd
    assert dh.subtitleIsForced({"title": "Deutsch [Erzwungen]"}) and not dh.subtitleIsForced({"title": "Deutsch (SDH)"})
