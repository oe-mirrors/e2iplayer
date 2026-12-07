# -*- coding: utf-8 -*-
# Offline test for YouTube live streams (issue #906): YoutubeIE._extract_hls_variants reads every variant of the
# hlsManifestUrl master by RESOLUTION / FRAME-RATE / CODECS, so 720p60 / 1080p60 (itag 300 / 301, not in the old
# itag list) are offered instead of stopping at 480p. One link per height (60 fps, AVC, bitrate first), no AV1, VP9
# only when allowed; a variant with a separate AUDIO rendition becomes a merge:// link. getDirectM3U8Playlist and the
# m3u8 parser are the real ones, the HTTP layer is the fake of test_hls_subtitles.
import os
import sys
import types

from test_hls_subtitles import PKG, ROOT, _FakeCommon, _load, _stubModule, env  # noqa: F401 - env is the fixture

BASE = "https://manifest.googlevideo.com/api/manifest/hls_playlist/id/abc.1/itag/%s/source/yt_live_broadcast/playlist/index.m3u8"
MASTER = "\n".join([
    "#EXTM3U",
    "#EXT-X-INDEPENDENT-SEGMENTS",
    '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aud1",NAME="English",LANGUAGE="en",DEFAULT=YES,URI="%s"' % (BASE % "234"),
    '#EXT-X-STREAM-INF:BANDWIDTH=1282517,CODECS="mp4a.40.2,avc1.4D401F",RESOLUTION=854x480,FRAME-RATE=30',
    BASE % "94",
    '#EXT-X-STREAM-INF:BANDWIDTH=2447970,CODECS="mp4a.40.2,avc1.4D401F",RESOLUTION=1280x720,FRAME-RATE=30',
    BASE % "95",
    '#EXT-X-STREAM-INF:BANDWIDTH=2922155,CODECS="mp4a.40.2,avc1.4D4020",RESOLUTION=1280x720,FRAME-RATE=60',
    BASE % "300",
    '#EXT-X-STREAM-INF:BANDWIDTH=4000000,CODECS="mp4a.40.2,vp09.00.40.08",RESOLUTION=1920x1080,FRAME-RATE=60',
    BASE % "302",
    '#EXT-X-STREAM-INF:BANDWIDTH=3000000,CODECS="mp4a.40.2,av01.0.08M.08",RESOLUTION=1920x1080,FRAME-RATE=60',
    BASE % "399",
    '#EXT-X-STREAM-INF:BANDWIDTH=5552610,CODECS="avc1.64002A",RESOLUTION=1920x1080,FRAME-RATE=60,AUDIO="aud1"',
    BASE % "270",
    '#EXT-X-STREAM-INF:BANDWIDTH=9000000,CODECS="mp4a.40.2,avc1.640033",RESOLUTION=1440x2560,FRAME-RATE=30',
    BASE % "311",
    "",
])
MASTER_URL = "https://manifest.googlevideo.com/api/manifest/hls_variant/id/abc.1/file/index.m3u8"


def _youtube(env):  # noqa: F811 - the fixture of test_hls_subtitles
    tools = sys.modules[PKG + ".tools.iptvtools"]
    tools.byteify = lambda x, *a, **k: x
    tools.GetCookieDir = lambda name="": name
    _stubModule(PKG + ".p2p3")
    _load(PKG + ".p2p3.pVer", os.path.join(ROOT, "p2p3", "pVer.py"))
    _load(PKG + ".p2p3.manipulateStrings", os.path.join(ROOT, "p2p3", "manipulateStrings.py"))
    sys.modules[PKG + ".libs"].ph = _load(PKG + ".libs.ph", os.path.join(ROOT, "libs", "ph.py"))
    _stubModule(PKG + ".libs.e2ijson", loads=None, dumps=None)
    _stubModule(PKG + ".tools.e2ijs", js_execute_ext=None, is_js_cached=None)
    for pkg in ("youtube_dl", "youtube_dl.extractor"):
        _stubModule(PKG + ".libs." + pkg)
    yt = _load(PKG + ".libs.youtube_dl.extractor.youtube", os.path.join(ROOT, "libs", "youtube_dl", "extractor", "youtube.py"))
    ie = object.__new__(yt.YoutubeIE)
    ie.cm = _FakeCommon()
    _FakeCommon.pages = {MASTER_URL: MASTER}
    return ie


def test_60fps_variants_one_per_height(env):  # noqa: F811
    links = _youtube(env)._extract_hls_variants(MASTER_URL)
    # 1440x2560 (portrait) counts as 1440p; 1080p: AV1 and VP9 dropped, the AVC one with its own audio rendition
    assert [(itag, item["format"]) for itag, item in links] == [("311", "1440p"), ("270", "1080p"), ("300", "720p"), ("94", "480p")]
    assert all(item["ext"] == "mp4" for itag, item in links)
    assert str(links[2][1]["url"]) == BASE % "300"  # 60 fps before the 30 fps 720p (itag 95)
    assert links[2][1]["url"].meta["iptv_proto"] == "m3u8"


def test_separate_audio_rendition_is_merged(env):  # noqa: F811
    links = dict(_youtube(env)._extract_hls_variants(MASTER_URL))
    url = links["270"]["url"]
    assert str(url) == "merge://audio_url|video_url"
    assert str(url.meta["video_url"]) == BASE % "270"
    assert str(url.meta["audio_url"]) == BASE % "234"
    # getDirectM3U8Playlist: a variant after the merged one no longer inherits its audio_url / video_url
    later = links["311"]["url"]
    assert str(later) == BASE % "311" and not set(later.meta) & set(("audio_url", "video_url", "iptv_extra_audios"))


def test_vp9_only_when_allowed(env):  # noqa: F811
    links = dict(_youtube(env)._extract_hls_variants(MASTER_URL, allowVP9=True))
    assert "302" not in links and "270" in links  # AVC still before VP9 at the same height and fps
    ie = _youtube(env)
    _FakeCommon.pages = {MASTER_URL: MASTER.replace("RESOLUTION=1920x1080,FRAME-RATE=60,AUDIO", "RESOLUTION=1920x1080,FRAME-RATE=30,AUDIO")}
    assert dict(ie._extract_hls_variants(MASTER_URL, allowVP9=True))["302"]["format"] == "1080p"  # 60 fps VP9 before 30 fps AVC
    assert dict(ie._extract_hls_variants(MASTER_URL))["270"]["format"] == "1080p"


def test_build_results_take_the_variant_label(env):  # noqa: F811
    ie = _youtube(env)
    ie._extract_caption_tracks = lambda *a: []
    res = ie._buildResults("abc", {}, ie._extract_hls_variants(MASTER_URL), 0, "yes", False, "")
    assert [(r["itag"], r["format"], r["ext"]) for r in res][:3] == [("311", "1440p", "mp4"), ("270", "1080p", "mp4"), ("300", "720p", "mp4")]
