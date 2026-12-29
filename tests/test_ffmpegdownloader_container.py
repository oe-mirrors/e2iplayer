# Offline tests for the output container of IPTVPlayer/iptvdm/ffmpegdownloader.py: which -f a
# download gets (host meta, DASH setting, default Matroska) and the ffmpeg command it writes.
# The enigma2 / E2iPlayer imports are stubbed; strwithmeta is the real one.
import importlib.util
import io
import os
import sys
import types

import pytest

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "IPTVPlayer")


class _Value(object):
    def __init__(self, value):
        self.value = value


def _stubModule(name, **attrs):
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    sys.modules[name] = mod
    return mod


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Base(object):
    CODE_OK = 0

    def __init__(self):
        pass

    def onStart(self):
        pass


class _Sidecar(object):
    def _initSidecarState(self):
        pass

    def _prepareSidecarData(self, meta):
        pass


class _Console(object):
    def __init__(self):
        self.appClosed = self.stderrAvail = None

    def execute(self, cmd):
        self.cmd = cmd


@pytest.fixture
def ff():
    saved = dict(sys.modules)
    cfg = types.SimpleNamespace(plugins=types.SimpleNamespace(iptvplayer=types.SimpleNamespace(dash_out_container=_Value("matroska"), hls_out_container=_Value("auto"), file_out_container=_Value("auto"))))
    written = {}
    for pkg in ("Components", "Tools", "Plugins", "Plugins.Extensions", "Plugins.Extensions.IPTVPlayer",
                "Plugins.Extensions.IPTVPlayer.tools", "Plugins.Extensions.IPTVPlayer.iptvdm",
                "Plugins.Extensions.IPTVPlayer.components", "Plugins.Extensions.IPTVPlayer.p2p3",
                "Plugins.Extensions.IPTVPlayer.libs"):
        _stubModule(pkg)
    # the local filtered MPD of a DASH link with a chosen quality
    _stubModule("Plugins.Extensions.IPTVPlayer.libs.pCommon", maskSecrets=lambda value: value)
    _stubModule("Plugins.Extensions.IPTVPlayer.libs.dashmpd",
                localManifestUrl=lambda url, startDelay=0: "http://127.0.0.1:8001/dash/t%s.mpd" % (startDelay or "") if getattr(url, "meta", {}).get("iptv_dash_sel") else None)
    types_mod = _load("Plugins.Extensions.IPTVPlayer.tools.iptvtypes", os.path.join(ROOT, "tools", "iptvtypes.py"))
    sys.modules["Plugins.Extensions.IPTVPlayer.tools.iptvtypes"] = types_mod
    _stubModule("Plugins.Extensions.IPTVPlayer.tools.iptvtools", printDBG=lambda *a: None, printExc=lambda *a: None,
                iptv_system=None, eConnectCallback=lambda *a: None, rm=lambda p: None,
                WriteTextFile=written.__setitem__, GetNice=lambda: 0, KeepDebugArtifact=lambda *a: False)
    _stubModule("Plugins.Extensions.IPTVPlayer.iptvdm.basedownloader", BaseDownloader=_Base)
    helper = types.SimpleNamespace(GET_FFMPEG_PATH=lambda: "ffmpeg", STS=types.SimpleNamespace(DOWNLOADING=1),
                                   getDownloaderParamFromUrlWithMeta=lambda url, b=False: (str(url), {}))
    _stubModule("Plugins.Extensions.IPTVPlayer.iptvdm.iptvdh", DMHelper=helper)
    _stubModule("Plugins.Extensions.IPTVPlayer.iptvdm.downloaderhelpers", SidecarMixin=_Sidecar, shellQuote=lambda s: s,
                H264_FIX_OPTS=("-bsf:v", "h264_metadata=zero_new_constraint_set_flags=1"),
                h264FixOpts=lambda level="": ("-bsf:v", "h264_metadata=zero_new_constraint_set_flags=1" + (":level=%s" % level if level else "")),
                h264FixRefused=lambda t: "bitstream filter" in t or "zero_new_constraint_set_flags" in t,
                fixMkvH264Header=lambda p: False, fixMkvH264HeaderWhenDone=lambda p: None, MKV_LANG_CODES={"de": "ger"})
    _stubModule("Plugins.Extensions.IPTVPlayer.components.iptvplayerinit", TranslateTXT=lambda t: t)
    started = []
    _stubModule("Plugins.Extensions.IPTVPlayer.components.asynccall", AsyncMethod=lambda fnc: (lambda *a: started.append(fnc)))
    _stubModule("Plugins.Extensions.IPTVPlayer.p2p3.UrlParse", urljoin=__import__("urllib.parse").parse.urljoin)
    _stubModule("Plugins.Extensions.IPTVPlayer.p2p3.manipulateStrings", strDecode=lambda t: t.decode("utf-8") if isinstance(t, bytes) else t)
    _stubModule("Tools.BoundFunction", boundFunction=lambda *a: None)
    _stubModule("Components.config", config=cfg)
    _stubModule("enigma", eConsoleAppContainer=_Console)
    module = _load("ffmpegdownloader_under_test", os.path.join(ROOT, "iptvdm", "ffmpegdownloader.py"))
    module.cfg = cfg.plugins.iptvplayer
    module.strwithmeta = types_mod.strwithmeta
    module.written = written
    module.started = started
    yield module
    sys.modules.clear()
    sys.modules.update(saved)


def _dl(ff, url, meta=None, download=True):
    dl = ff.FFMPEGDownloader()
    dl.allowFinalRename = download
    dl.url = ff.strwithmeta(url, meta or {})
    return dl


def test_dash_download_uses_setting(ff):
    for value in ("matroska", "mp4", "mpegts"):
        ff.cfg.dash_out_container.value = value
        assert _dl(ff, "https://cdn/x/manifest.mpd")._outContainer() == value
        assert _dl(ff, "https://cdn/x/play", {"iptv_proto": "mpd"})._outContainer() == value
        assert _dl(ff, "merge://audio_url|video_url", {"audio_url": "https://cdn/a.mpd", "video_url": "https://cdn/v.mpd"})._outContainer() == value


def test_host_create_mkv_wins_over_auto(ff):
    # urlmetahelper's "Create MKV" meta (S.to & co.): HLS with "auto" became .ts before
    mkv = {"e2i_postprocess_ffmpeg": "1", "e2i_postprocess_container": "mkv", "e2i_download_ext": "mkv"}
    ff.cfg.hls_out_container.value = "auto"
    assert _dl(ff, "https://cdn/x/master.m3u8", mkv)._outContainer() == "matroska"
    assert _dl(ff, "https://cdn/x/video.mp4", mkv)._outContainer() == "matroska"
    assert _dl(ff, "https://cdn/x/master.m3u8", dict(mkv, e2i_postprocess_container="mp4"))._outContainer() == "mp4"
    # without the switch the setting still decides
    assert _dl(ff, "https://cdn/x/master.m3u8", {"e2i_postprocess_container": "mkv"})._outContainer() == "mpegts"
    # box 15.11. (S.to -> VOE with its own audio playlist): the resolver's ff_out_container mpegts of the merge://
    # made the download .ts - "Create MKV" wins in a download, buffered playback stays MPEG-TS
    voe = dict(mkv, audio_url="https://cdn/index-a1.m3u8", video_url="https://cdn/index-v1-a1.m3u8", iptv_proto="m3u8", ff_out_container="mpegts")
    assert _dl(ff, "merge://audio_url|video_url", voe)._outContainer() == "matroska"
    assert _dl(ff, "merge://audio_url|video_url", voe, download=False)._outContainer() == "mpegts"
    assert _dl(ff, "https://cdn/x/video.mp4", dict(mkv, ff_out_container="mpegts"), download=False)._outContainer() == "mpegts"


def test_host_container_wins_and_playback_stays_matroska(ff):
    ff.cfg.dash_out_container.value = "mp4"
    ff.cfg.file_out_container.value = "mp4"
    assert _dl(ff, "https://cdn/x/manifest.mpd", {"ff_out_container": "mpegts"})._outContainer() == "mpegts"
    assert _dl(ff, "https://cdn/x/video.mp4", {"ff_out_container": "matroska"})._outContainer() == "matroska"
    # buffered playback keeps Matroska: the player holds the file under its name
    assert _dl(ff, "https://cdn/x/manifest.mpd", download=False)._outContainer() == "matroska"
    assert _dl(ff, "https://cdn/x/video.mp4", download=False)._outContainer() == "matroska"


def test_buffered_hls_is_always_mpegts(ff):
    # box 01.11. (TED): a growing Matroska has no CodecPrivate for ADTS audio yet, exteplayer3 played no sound
    merge = {"audio_url": "https://cdn/a.m3u8", "video_url": "https://cdn/v.m3u8", "iptv_proto": "m3u8", "ff_out_container": "matroska"}
    assert _dl(ff, "merge://audio_url|video_url", merge, download=False)._outContainer() == "mpegts"
    noProto = {"audio_url": "https://cdn/a.m3u8", "video_url": "https://cdn/v.m3u8", "ff_out_container": "matroska"}
    assert _dl(ff, "merge://audio_url|video_url", noProto, download=False)._outContainer() == "mpegts"
    assert _dl(ff, "https://cdn/x/master.m3u8", download=False)._outContainer() == "mpegts"
    # the download keeps the host's container, DASH (codec data in its init segment) stays Matroska when buffered
    assert _dl(ff, "merge://audio_url|video_url", merge)._outContainer() == "matroska"
    dash = {"audio_url": "https://cdn/a.mpd", "video_url": "https://cdn/v.mpd", "ff_out_container": "matroska"}
    assert _dl(ff, "merge://audio_url|video_url", dash, download=False)._outContainer() == "matroska"


def test_auto_follows_the_source(ff):
    assert _dl(ff, "https://www.porntrex.com/get_file/19/ab/3359675_1080p.mp4/")._outContainer() == "mp4"
    assert _dl(ff, "https://cdn/x/clip.webm?token=1")._outContainer() == "webm"
    assert _dl(ff, "https://cdn/x/index.m3u8")._outContainer() == "mpegts"
    assert _dl(ff, "https://cdn/x/play", {"iptv_proto": "m3u8", "iptv_livestream": True})._outContainer() == "mpegts"
    # separate audio/video parts, a live single file and unknown sources stay Matroska
    assert _dl(ff, "merge://audio_url|video_url", {"audio_url": "https://cdn/a.m3u8", "video_url": "https://cdn/v.m3u8"})._outContainer() == "matroska"
    assert _dl(ff, "https://cdn/x/live.mp4", {"iptv_livestream": True})._outContainer() == "matroska"
    assert _dl(ff, "https://cdn/x/play?id=5")._outContainer() == "matroska"


def test_fixed_settings_per_source(ff):
    hlsMerge = {"audio_url": "https://cdn/a.m3u8", "video_url": "https://cdn/v.m3u8"}
    for value in ("matroska", "mp4", "mpegts"):
        # single files follow the file setting, HLS (also a merge of HLS parts) the HLS setting
        ff.cfg.file_out_container.value = value
        ff.cfg.hls_out_container.value = "auto"
        assert _dl(ff, "https://cdn/x/video.mp4")._outContainer() == value
        assert _dl(ff, "https://cdn/x/index.m3u8")._outContainer() == "mpegts"
        assert _dl(ff, "merge://audio_url|video_url", hlsMerge)._outContainer() == "matroska"
        ff.cfg.file_out_container.value = "auto"
        ff.cfg.hls_out_container.value = value
        assert _dl(ff, "https://cdn/x/video.mp4")._outContainer() == "mp4"
        assert _dl(ff, "https://cdn/x/index.m3u8")._outContainer() == value
        assert _dl(ff, "https://cdn/x/play", {"iptv_proto": "m3u8"})._outContainer() == value
        assert _dl(ff, "merge://audio_url|video_url", hlsMerge)._outContainer() == value
    # DASH keeps its own setting
    ff.cfg.dash_out_container.value = "matroska"
    assert _dl(ff, "https://cdn/x/manifest.mpd")._outContainer() == "matroska"


def test_command_line(ff):
    ff.cfg.dash_out_container.value = "mp4"
    dl = _dl(ff, "https://cdn/x/manifest.mpd")
    dl.start(dl.url, "/hdd/movie/Film.mp4")
    cmd = ff.written["/hdd/movie/Film.mp4.iptv.cmd"].split("|")
    assert cmd[-5:] == ["-movflags", "+faststart", "-f", "mp4", "/hdd/movie/Film.mp4"]
    assert cmd[cmd.index("-c:v"):cmd.index("-c:v") + 4] == ["-c:v", "copy", "-c:a", "copy"]
    ff.cfg.dash_out_container.value = "matroska"
    dl = _dl(ff, "https://cdn/x/manifest.mpd")
    dl.start(dl.url, "/hdd/movie/Film2.mp4")
    cmd = ff.written["/hdd/movie/Film2.mp4.iptv.cmd"].split("|")
    assert "-movflags" not in cmd and cmd[-3:] == ["-f", "matroska", "/hdd/movie/Film2.mp4"]
    assert ff.FFMPEGDownloader.CONTAINER_EXT["mpegts"] == ".ts"


def test_dash_quality_reads_the_local_filtered_mpd(ff):
    # a chosen DASH quality: the input is the local MPD with only that video / audio, no -video_rep_index
    # (an option of an old ffmpeg patch - ffmpeg 9 stops with "Unrecognized option")
    dl = _dl(ff, "https://cdn/x/manifest.mpd", {"iptv_proto": "mpd", "iptv_dash_sel": "v=720|vi=0.1|vh=720|a=en|ai=1.0"})
    dl.start(dl.url, "/hdd/movie/Dash.mkv")
    cmd = ff.written["/hdd/movie/Dash.mkv.iptv.cmd"].split("|")
    assert cmd[cmd.index("-i") + 1] == "http://127.0.0.1:8001/dash/t.mpd"
    assert not [c for c in cmd if "rep_index" in c]
    dl = _dl(ff, "https://cdn/x/manifest.mpd", {"iptv_proto": "mpd"})
    dl.start(dl.url, "/hdd/movie/Dash2.mkv")
    cmd = ff.written["/hdd/movie/Dash2.mkv.iptv.cmd"].split("|")
    assert cmd[cmd.index("-i") + 1] == "https://cdn/x/manifest.mpd"
    assert "-re" not in cmd
    # live DASH at its own pace (dashdec would run past the live edge: 425 Too Early)
    dl = _dl(ff, "https://cdn/x/live.mpd", {"iptv_proto": "mpd", "iptv_livestream": True, "iptv_dash_sel": "v=1|vi=0.0|vh=720"})
    dl.start(dl.url, "/hdd/movie/Live.mkv")
    cmd = ff.written["/hdd/movie/Live.mkv.iptv.cmd"].split("|")
    assert cmd[cmd.index("-i") - 1] == "-re"


def test_live_dash_buffering_reads_a_start_at_once(ff):
    live = {"iptv_proto": "mpd", "iptv_livestream": True, "iptv_dash_sel": "v=1|vi=0.0|vh=720"}
    # ffmpeg -version tells the version (isWorkingCorrectly)
    dl = ff.FFMPEGDownloader()
    dl._checkWorkingCallBack(lambda sts, reason: None, 0, "ffmpeg version 9.0.2 Copyright (c) 2000-2026 the FFmpeg developers")
    assert ff.FFMPEGDownloader.FFMPEG_VERSION == (9, 0)
    # buffering (no final rename): 30 s behind the edge, read at once, then at its own pace
    dl = _dl(ff, "https://cdn/x/live.mpd", live, download=False)
    dl.start(dl.url, "/hdd/movie/.iptv_buffering.flv")
    cmd = ff.written["/hdd/movie/.iptv_buffering.flv.iptv.cmd"].split("|")
    assert cmd[cmd.index("-i") - 4:cmd.index("-i")] == ["-readrate", "1", "-readrate_initial_burst", "30"]
    assert cmd[cmd.index("-i") + 1] == "http://127.0.0.1:8001/dash/t30.mpd" and "-re" not in cmd
    # a recording in the download manager keeps -re (and the plain local MPD)
    dl = _dl(ff, "https://cdn/x/live.mpd", live, download=True)
    dl.start(dl.url, "/hdd/movie/Rec.mkv")
    cmd = ff.written["/hdd/movie/Rec.mkv.iptv.cmd"].split("|")
    assert cmd[cmd.index("-i") - 1] == "-re" and cmd[cmd.index("-i") + 1] == "http://127.0.0.1:8001/dash/t.mpd"
    # an ffmpeg before 6.1 (or a git build) does not know the option: -re
    dl._checkWorkingCallBack(lambda sts, reason: None, 0, "ffmpeg version 4.4.2")
    dl = _dl(ff, "https://cdn/x/live.mpd", live, download=False)
    dl.start(dl.url, "/hdd/movie/.iptv_buffering.flv")
    cmd = ff.written["/hdd/movie/.iptv_buffering.flv.iptv.cmd"].split("|")
    assert cmd[cmd.index("-i") - 1] == "-re" and "-readrate" not in cmd
    ff.FFMPEGDownloader.FFMPEG_VERSION = (0, 0)


def _finished(ff, live, terminated, size=5000, url="https://cdn/x/live.m3u8", meta=None):
    # _cmdFinished of a download with `size` bytes on disk; which steps it takes
    ff.DMHelper.STS.DOWNLOADED, ff.DMHelper.STS.INTERRUPTED, ff.DMHelper.STS.ERROR = "DOWNLOADED", "INTERRUPTED", "ERROR"
    ff.DMHelper.getFileSize = lambda path: size
    dl = _dl(ff, url, {"iptv_proto": "m3u8"} if meta is None else meta)
    dl.filePath, dl.fileCmdPath, dl.console, dl.localFileSize, dl.sidecarEnabled = "/hdd/rec/Cam.mp4", "", None, 0, False
    dl.liveStream = live
    steps = []
    dl._fixFileExtension = lambda: steps.append("rename")
    dl._finishDownloadFlow = lambda: steps.append("finish")
    dl._cmdFinished(-1 if terminated else 0, terminated)
    return dl.status, steps


def test_stopping_a_live_recording_finishes_it(ff):
    # stopping is how a live recording ends: a finished file, named after its container (MPEG-TS -> .ts)
    # (terminate() reports the finish itself: no finish flow of its own)
    assert _finished(ff, live=True, terminated=True) == ("DOWNLOADED", ["rename"])
    # a stopped video download stays interrupted (resume / download again), nothing renamed
    assert _finished(ff, live=False, terminated=True) == ("INTERRUPTED", [])
    # a live stop without any data is no recording
    assert _finished(ff, live=True, terminated=True, size=0)[0] == "INTERRUPTED"


def _fastFinished(ff, download, outData=""):
    # a clean ffmpeg exit whose last progress line said 22:17 of 23:07 (96.4 %, below DURATION_COMPLETE_RATIO)
    ff.DMHelper.STS.DOWNLOADED, ff.DMHelper.STS.INTERRUPTED, ff.DMHelper.STS.ERROR = "DOWNLOADED", "INTERRUPTED", "ERROR"
    ff.DMHelper.getFileSize = lambda path: 252182906
    dl = _dl(ff, "merge://audio_url|video_url", {"audio_url": "https://cdn/a.m3u8", "video_url": "https://cdn/v.m3u8"}, download=download)
    dl.filePath, dl.fileCmdPath, dl.console, dl.localFileSize, dl.sidecarEnabled = "/hdd/movie/.iptv_buffering.flv", "", None, 0, False
    dl.liveStream, dl.headerReceived, dl.totalDuration, dl.downloadDuration = False, True, 1387, 1337
    dl.outData, dl.loggedErrors = outData, set()
    dl._fixFileExtension = lambda: None
    dl._finishDownloadFlow = lambda: None
    dl._cmdFinished(0, False)
    return dl.status


def test_fast_download_counts_as_finished(ff):
    # box log 24.10.2026 (cda + ffmpeg 9: a 23 min episode in 9 s): buffered playback plays what a clean exit left
    assert _fastFinished(ff, download=False) == "DOWNLOADED"
    # the download manager keeps the strict check ...
    assert _fastFinished(ff, download=True) == "INTERRUPTED"
    # ... but the final progress line still held back in outData is parsed first
    last = "frame=33293 fps=4173 q=-1.0 Lsize=  246272KiB time=00:23:07.12 bitrate=1454.4kbits/s speed= 174x"
    assert _fastFinished(ff, download=True, outData=last) == "DOWNLOADED"


_FF9_HEADER = ("Input #0, hls, from 'https://cdn/v.m3u8':\n  Duration: 00:22:23.17, start: -0.021333, bitrate: 0 kb/s\n"
               "Input #1, hls, from 'https://cdn/a.m3u8':\n  Duration: 00:22:23.34, start: 0.065983, bitrate: 0 kb/s\n"
               "Stream mapping:\n  Stream #0:0 -> #0:0 (copy)\n  Stream #1:0 -> #0:1 (copy)\n")
_FF9_LINE = "frame=%d fps=5422 q=-1.0 size=  %dKiB time=%s bitrate=1430.4kbits/s speed= %sx elapsed=0:00:04.11    \r"


def _ff9Finished(ff, times, speed, code=0, terminated=False, age=0, withFrame=True):
    # box log 25.10.2026 (cda merge://, ffmpeg 9.0.2, VU+): a 22:23 episode in ~9 s; the final "Lsize=" line never
    # arrived, the last progress line said 21:41 (96.9 %). The real parser reads the stderr, then ffmpeg exits
    import datetime
    ff.DMHelper.STS.DOWNLOADED, ff.DMHelper.STS.INTERRUPTED, ff.DMHelper.STS.ERROR = "DOWNLOADED", "INTERRUPTED", "ERROR"
    ff.DMHelper.getFileSize = lambda path: 230000000
    dl = _dl(ff, "merge://audio_url|video_url", {"audio_url": "https://cdn/a.m3u8", "video_url": "https://cdn/v.m3u8"})
    dl.filePath, dl.fileCmdPath, dl.console, dl.localFileSize, dl.sidecarEnabled = "/hdd/movie/Slayers - S01E13.mkv", "", None, 0, False
    dl.outData, dl.loggedErrors = "", set()
    dl._fixFileExtension = lambda: None
    dl._finishDownloadFlow = lambda: None
    dl._dataAvail(_FF9_HEADER)
    for idx, time in enumerate(times):
        line = _FF9_LINE % (1000 * (idx + 1), 10000 * (idx + 1), time, speed)
        # VTi ffmpeg 7.0.2 with -c copy (and audio only): the same line without "frame= fps= q="
        dl._dataAvail(line if withFrame else line[line.index("size="):])
    assert dl.totalDuration == 1343
    if age:
        dl.progressTime -= datetime.timedelta(seconds=age)
    dl._cmdFinished(code, terminated)
    return dl.status


def test_progress_lines_without_frame(ff):
    # box test 06.12.2026 (VTi 16, ffmpeg 7.0.2, ARTE download -c copy): only "size= time=" lines, the complete file
    # ended as interrupted; the end time of such a line counts like one with frame=
    assert _ff9Finished(ff, ["00:20:10.00", "00:22:23.00"], "40", withFrame=False) == "DOWNLOADED"
    assert _ff9Finished(ff, ["00:05:00.00"], "40", code=-1, terminated=True, withFrame=False) == "INTERRUPTED"


def test_fast_clean_exit_near_the_end_counts_as_finished(ff):
    # last progress line 21:41 = 96.9 % (< DURATION_COMPLETE_RATIO), 167x: + 167 s -> the end is reached
    assert _ff9Finished(ff, ["00:20:10.00", "00:21:41.50"], "167") == "DOWNLOADED"
    # a non-zero exit keeps the strict check (an ffmpeg failure), a stop in the download manager stays interrupted
    assert _ff9Finished(ff, ["00:20:10.00", "00:21:41.50"], "167", code=1) == "ERROR"
    assert _ff9Finished(ff, ["00:20:10.00", "00:21:41.50"], "167", code=-1, terminated=True) == "INTERRUPTED"
    # a stalled download: the last line is too old to extrapolate from
    assert _ff9Finished(ff, ["00:20:10.00", "00:21:41.50"], "167", age=10) == "INTERRUPTED"


def test_truncated_clean_exit_stays_interrupted(ff):
    # an HLS that ended at 60 %: neither a slow nor a fast run reaches the end with one more second
    assert _ff9Finished(ff, ["00:12:00.00", "00:13:26.00"], "1.02") == "INTERRUPTED"
    assert _ff9Finished(ff, ["00:12:00.00", "00:13:26.00"], "167") == "INTERRUPTED"
    # 90 % at 180x: one second of that speed would reach the end, but it is below the extrapolation floor
    assert _ff9Finished(ff, ["00:18:40.00", "00:20:09.00"], "180") == "INTERRUPTED"
    # without a speed in the line (speed=N/A) nothing is extrapolated
    assert _ff9Finished(ff, ["00:20:10.00", "00:21:41.50"], "N/A") == "INTERRUPTED"


def test_speed_from_the_file_without_bitrate(ff):
    import datetime
    dl = _dl(ff, "https://cdn/x/live.m3u8")
    dl.filePath, dl.localFileSize, dl.lastUpadateTime, dl.downloadSpeed = "/hdd/rec/Cam.ts", 0, None, 0
    sizes = [1000000, 3000000]
    ff.DMHelper.getFileSize = lambda path: sizes[0]
    dl.updateStatistic()
    dl.sizeSample = (dl.sizeSample[0] - datetime.timedelta(seconds=2), dl.sizeSample[1])
    ff.DMHelper.getFileSize = lambda path: sizes[1]
    dl.updateStatistic()
    assert 900000 <= dl.downloadSpeed <= 1100000  # 2 MB in 2 s
    # ffmpeg's own speed (bitrate x speed) wins when its progress line has it
    dl.speedFromProgress, dl.downloadSpeed = True, 123
    dl.updateStatistic()
    assert dl.downloadSpeed == 123


def _pages(answers):
    # getPage stand-in: url -> playlist text
    return lambda url, params: (url in answers, answers.get(url, ''))


def test_manifest_live_check(ff):
    live = "#EXTM3U\n#EXT-X-TARGETDURATION:2\n#EXTINF:2,\nseg1.ts\n"
    vod = live + "#EXT-X-ENDLIST\n"
    master = "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nvideo/720.m3u8\n"
    assert ff.manifestIsLive("https://c/live.m3u8", _pages({"https://c/live.m3u8": live})) is True
    assert ff.manifestIsLive("https://c/vod.m3u8", _pages({"https://c/vod.m3u8": vod})) is False
    assert ff.manifestIsLive("https://c/x.m3u8", _pages({"https://c/x.m3u8": "#EXTM3U\n#EXT-X-PLAYLIST-TYPE:VOD\n"})) is False
    # master playlist: its first variant decides
    assert ff.manifestIsLive("https://c/m.m3u8", _pages({"https://c/m.m3u8": master, "https://c/video/720.m3u8": vod})) is False
    assert ff.manifestIsLive("https://c/m.m3u8", _pages({"https://c/m.m3u8": master, "https://c/video/720.m3u8": live})) is True
    mpd = '<?xml version="1.0"?>\n<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="%s" profiles="x">'
    assert ff.manifestIsLive("https://c/a.mpd", _pages({"https://c/a.mpd": mpd % "dynamic"})) is True
    assert ff.manifestIsLive("https://c/a.mpd", _pages({"https://c/a.mpd": mpd % "static"})) is False
    # unreadable / an error page: no answer
    assert ff.manifestIsLive("https://c/gone.m3u8", _pages({})) is None
    assert ff.manifestIsLive("https://c/x.m3u8", _pages({"https://c/x.m3u8": "<html>403</html>"})) is None


def test_manifest_live_check_reads_a_local_playlist(ff, monkeypatch):
    # a playlist a resolver wrote to a local file is read from there, never requested like a web address
    vod = b"#EXTM3U\n#EXTINF:2,\nhttps://c/seg1.ts\n#EXT-X-ENDLIST\n"
    files = {"/tmp/vod.m3u8": vod, "/tmp/live.m3u8": vod.replace(b"#EXT-X-ENDLIST\n", b""),
             "/tmp/master.m3u8": b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nhttps://c/720.m3u8\n"}
    monkeypatch.setattr(ff, "open", lambda path, mode: io.BytesIO(files[path]), raising=False)
    pages = _pages({"https://c/720.m3u8": vod.decode()})
    assert ff.manifestIsLive("/tmp/vod.m3u8", _pages({})) is False
    assert ff.manifestIsLive("/tmp/live.m3u8", _pages({})) is True
    assert ff.manifestIsLive("/tmp/master.m3u8", pages) is False


def test_manifest_live_check_reads_no_media_file(ff):
    # the read stops after MANIFEST_MAX_BYTES (pCommon max_data_size); what fills the limit is no playlist (a film
    # behind the url) or a cut one whose end mark may be missing: no answer, never "live"
    seen = []

    def getPage(url, params):
        seen.append(params.get('max_data_size'))
        return True, "#EXTM3U\n" + "x" * ff.MANIFEST_MAX_BYTES

    assert ff.manifestIsLive("https://c/film.mp4", getPage) is None
    assert seen == [ff.MANIFEST_MAX_BYTES]


def test_live_decision(ff):
    # a single file is never live, also without a duration from ffmpeg
    dl = _dl(ff, "https://cdn/x/video.mp4")
    dl._startLiveCheck(dl.url.meta)
    dl.liveStream = True
    assert dl.liveState == {"live": False} and dl._isLiveRecording() is False
    # HLS: checked in a work thread; until it answers ffmpeg's missing duration decides, then the playlist
    dl = _dl(ff, "https://cdn/x/play.m3u8", {"iptv_proto": "m3u8"})
    dl._startLiveCheck(dl.url.meta)
    assert dl.liveState == {"live": None} and ff.started
    dl.liveStream = True
    assert dl._isLiveRecording() is True
    dl.liveState["live"] = False  # a VOD whose duration ffmpeg could not read
    assert dl._isLiveRecording() is False
    # merge:// checks its video part; the link's own live mark always wins
    dl = _dl(ff, "merge://audio_url|video_url", {"audio_url": "https://c/a.m3u8", "video_url": "https://c/v.m3u8"})
    del ff.started[:]
    dl._startLiveCheck(dl.url.meta)
    assert dl.liveState == {"live": None} and len(ff.started) == 1
    dl = _dl(ff, "https://cdn/x/video.mp4", {"iptv_livestream": True})
    dl._startLiveCheck(dl.url.meta)
    assert dl._isLiveRecording() is True
    # buffered playback: no check at all
    dl = _dl(ff, "https://cdn/x/play.m3u8", {"iptv_proto": "m3u8"}, download=False)
    dl._startLiveCheck(dl.url.meta)
    assert dl.liveState == {}


def test_live_stop_keeps_the_name_of_mp4(ff):
    # MP4 / MOV: ffmpeg, stopped just now, still reopens the file by name for the index (+faststart) - no rename
    assert _finished(ff, live=True, terminated=True, url="https://cdn/x/live.mp4", meta={}) == ("DOWNLOADED", [])
    ff.cfg.hls_out_container.value = "mp4"
    assert _finished(ff, live=True, terminated=True) == ("DOWNLOADED", [])
    ff.cfg.hls_out_container.value = "auto"


def test_live_check_failure_does_not_stop_the_download(ff):
    dl = _dl(ff, "https://cdn/x/manifest.mpd")

    def broken(meta):
        raise ValueError("unexpected")
    dl._startLiveCheck = broken
    dl.start(dl.url, "/hdd/movie/Live.mkv")
    assert "/hdd/movie/Live.mkv.iptv.cmd" in ff.written and dl.liveState == {}


def _mergeMeta():
    return {"audio_url": "https://edge/chunklist_4_audio.m3u8", "video_url": "https://edge/chunklist_3_video.m3u8",
            "iptv_master_url": "https://edge/master.m3u8?token=fresh", "iptv_master_program": "3",
            "iptv_master_referer": "https://chaturbate.com/embed/room/", "iptv_master_origin": "https://chaturbate.com"}


def test_download_takes_the_master_playlist(ff, monkeypatch):
    # the link's headers as the real DMHelper hands them on: the master's Referer / Origin must reach its input
    monkeypatch.setattr(ff.DMHelper, "getDownloaderParamFromUrlWithMeta", lambda url, b=False: (str(url), dict(getattr(url, "meta", {}))))
    dl = _dl(ff, "merge://audio_url|video_url", _mergeMeta())
    dl.start(dl.url, "/hdd/rec/Cam.mp4")
    cmd = ff.written["/hdd/rec/Cam.mp4.iptv.cmd"].split("|")
    assert cmd.count("-i") == 1 and cmd[cmd.index("-i") + 1] == "https://edge/master.m3u8?token=fresh"
    assert cmd[cmd.index("-map"):cmd.index("-map") + 4] == ["-map", "0:p:3:v:0?", "-map", "0:p:3:a:0?"]
    assert cmd[cmd.index("-referer") + 1] == "https://chaturbate.com/embed/room/"
    assert "Origin: https://chaturbate.com" in cmd[cmd.index("-headers") + 1]


def test_proxy_is_an_ffmpeg_option_not_a_header(ff, monkeypatch):
    # a host's http_proxy meta: ffmpeg's -http_proxy (it was dropped before), never an "http_proxy:" header
    monkeypatch.setattr(ff.DMHelper, "getDownloaderParamFromUrlWithMeta", lambda url, b=False: (str(url), dict(getattr(url, "meta", {}))))
    dl = _dl(ff, "https://cdn/x/video.m3u8", {"http_proxy": "http://user:pw@proxy.example:3128", "Referer": "https://site/"})
    dl.start(dl.url, "/hdd/rec/Proxy.mp4")
    cmd = ff.written["/hdd/rec/Proxy.mp4.iptv.cmd"].split("|")
    assert cmd[cmd.index("-http_proxy") + 1] == "http://user:pw@proxy.example:3128"
    assert "-headers" not in cmd and "http_proxy" not in " ".join(cmd).replace("-http_proxy", "")


def test_master_without_program_lets_ffmpeg_pick(ff):
    meta = _mergeMeta()
    del meta["iptv_master_program"]
    dl = _dl(ff, "merge://audio_url|video_url", meta)
    dl.start(dl.url, "/hdd/rec/Cam2.mp4")
    cmd = ff.written["/hdd/rec/Cam2.mp4.iptv.cmd"].split("|")
    assert cmd.count("-i") == 1 and "-map" not in cmd


def test_used_up_master_runs_again_with_the_variant(ff):
    # the master link gave nothing (a restart in the download manager): the same download with the two variant inputs
    ff.DMHelper.getFileSize = lambda path: 0
    dl = _dl(ff, "merge://audio_url|video_url", _mergeMeta())
    dl.downloaderParams = {}
    dl.start(dl.url, "/hdd/rec/Cam3.mp4")
    dl.filePath, dl.localFileSize = "/hdd/rec/Cam3.mp4", 0
    dl._cmdFinished(1, False)
    cmd = ff.written["/hdd/rec/Cam3.mp4.iptv.cmd"].split("|")
    assert cmd.count("-i") == 2 and "https://edge/master.m3u8?token=fresh" not in cmd and dl.masterFallback is None


def test_playback_keeps_the_merge_inputs(ff):
    dl = _dl(ff, "merge://audio_url|video_url", _mergeMeta(), download=False)
    dl.start(dl.url, "/tmp/.iptv_buffering.flv")
    cmd = ff.written["/tmp/.iptv_buffering.flv.iptv.cmd"].split("|")
    assert cmd.count("-i") == 2 and "https://edge/master.m3u8?token=fresh" not in cmd


def test_hls_skip_lines_are_not_logged(ff):
    assert ff.FFMPEGDownloader.ERROR_SPAM.search("[hls @ 0xb4c0d0] Skip ('#EXT-X-PART:DURATION=0.5,URI=\"x\"')")
    assert not ff.FFMPEGDownloader.ERROR_SPAM.search("[hls @ 0xb4c0d0] Opening 'https://edge/x.m3u8' for reading")


H264_FIX = ["-bsf:v", "h264_metadata=zero_new_constraint_set_flags=1"]


def _hasH264Fix(cmd):
    return any(cmd[i:i + 2] == H264_FIX for i in range(len(cmd)))


def test_download_fixes_constrained_high_h264(ff):
    # BongaCams "Constrained High" (constraint_set4/5): the download sets both flags to 0, buffered playback does not
    ff.FFMPEGDownloader.FFMPEG_VERSION = (0, 0)
    dl = _dl(ff, "https://cdn/x/live.m3u8", {"iptv_proto": "m3u8"})
    dl.start(dl.url, "/hdd/rec/Bonga.mkv")
    cmd = ff.written["/hdd/rec/Bonga.mkv.iptv.cmd"].split("|")
    assert _hasH264Fix(cmd) and cmd.index("-bsf:v") < cmd.index("-f")
    dl = _dl(ff, "https://cdn/x/live.m3u8", {"iptv_proto": "m3u8"}, download=False)
    dl.start(dl.url, "/tmp/.iptv_buffering.flv")
    assert not _hasH264Fix(ff.written["/tmp/.iptv_buffering.flv.iptv.cmd"].split("|"))
    # ffmpeg before 5.0 has no such option
    ff.FFMPEGDownloader.FFMPEG_VERSION = (4, 4)
    dl = _dl(ff, "https://cdn/x/live.m3u8", {"iptv_proto": "m3u8"})
    dl.start(dl.url, "/hdd/rec/Old.mkv")
    assert not _hasH264Fix(ff.written["/hdd/rec/Old.mkv.iptv.cmd"].split("|"))
    ff.FFMPEGDownloader.FFMPEG_VERSION = (9, 0)
    dl = _dl(ff, "https://cdn/x/live.m3u8", {"iptv_proto": "m3u8"})
    dl.start(dl.url, "/hdd/rec/New.mkv")
    assert _hasH264Fix(ff.written["/hdd/rec/New.mkv.iptv.cmd"].split("|"))
    ff.FFMPEGDownloader.FFMPEG_VERSION = (0, 0)


def test_link_h264_level_is_rewritten_also_when_buffered(ff):
    # wexiostream: 720p50 marked level 6.0 - the box decoders keep the last picture; the link asks for level 4.2
    ff.FFMPEGDownloader.FFMPEG_VERSION = (9, 0)
    level = ["-bsf:v", "h264_metadata=zero_new_constraint_set_flags=1:level=4.2"]
    dl = _dl(ff, "https://cdn/x/master.m3u8", {"iptv_proto": "m3u8", "iptv_h264_level": "4.2"}, download=False)
    dl.start(dl.url, "/tmp/.iptv_buffering.flv")
    cmd = ff.written["/tmp/.iptv_buffering.flv.iptv.cmd"].split("|")
    assert any(cmd[i:i + 2] == level for i in range(len(cmd))) and cmd.index("-bsf:v") < cmd.index("-f")
    # ffmpeg before 5.0: without it
    ff.FFMPEGDownloader.FFMPEG_VERSION = (4, 4)
    dl = _dl(ff, "https://cdn/x/master.m3u8", {"iptv_proto": "m3u8", "iptv_h264_level": "4.2"}, download=False)
    dl.start(dl.url, "/tmp/.iptv_buffering.flv")
    assert "-bsf:v" not in ff.written["/tmp/.iptv_buffering.flv.iptv.cmd"].split("|")
    ff.FFMPEGDownloader.FFMPEG_VERSION = (0, 0)


def test_refused_h264_fix_runs_again_without_it(ff):
    # HEVC: ffmpeg stops before writing anything -> the same download again without the filter, once
    ff.DMHelper.getFileSize = lambda path: 0
    ff.DMHelper.STS.ERROR = "ERROR"
    dl = _dl(ff, "https://cdn/x/hevc.m3u8", {"iptv_proto": "m3u8"})
    dl.downloaderParams, dl.localFileSize, dl.sidecarEnabled = {}, 0, False
    dl._finishDownloadFlow = lambda: None
    dl.start(dl.url, "/hdd/rec/Hevc.mkv")
    dl._dataAvail("[vost#0:0/copy @ 0x1] Codec 'hevc' (173) is not supported by the bitstream filter 'h264_metadata'. Supported codecs are: h264 (27) \n")
    dl.localFileSize = 0
    dl._cmdFinished(234, False)
    cmd = ff.written["/hdd/rec/Hevc.mkv.iptv.cmd"].split("|")
    assert not _hasH264Fix(cmd) and not dl.h264Fix
    # the second run without it does not start a third one
    dl._dataAvail("Error initializing bitstream filter: Invalid argument\n")
    dl.localFileSize = 0
    dl._cmdFinished(1, False)
    assert dl.status == "ERROR"


def test_h264_fix_is_not_retried_after_data_or_a_stop(ff):
    # a stopped download, or one that wrote data, keeps its file: no run again
    ff.DMHelper.getFileSize = lambda path: 5000
    ff.DMHelper.STS.DOWNLOADED, ff.DMHelper.STS.INTERRUPTED, ff.DMHelper.STS.ERROR = "DOWNLOADED", "INTERRUPTED", "ERROR"
    dl = _dl(ff, "https://cdn/x/live.m3u8", {"iptv_proto": "m3u8"})
    dl.downloaderParams, dl.localFileSize = {}, 0
    dl.start(dl.url, "/hdd/rec/Data.mkv")
    starts = []
    dl.start = lambda *a: starts.append(a)
    dl._dataAvail("Error applying bitstream filters to a packet: Invalid data found\n")
    dl._finishDownloadFlow = lambda: None
    dl._fixFileExtension = lambda: None
    dl.sidecarEnabled = False
    dl._cmdFinished(0, False)
    assert starts == [] and dl.h264Fix
