# -*- coding: utf-8 -*-
# Offline test for YouTube videos with several audio languages (a dubbed video has itag 140 in every language):
# YoutubeIE._pickAudioTrack takes the original or the box language after "Audio track" (ytAudioLang), never the DRC
# or audio-description copy while another exists, and hands the other of the two along as extra_audios for a
# download. Before, the itag map kept whichever language came last.
import sys
import types

from test_hls_subtitles import PKG, _stubModule, env  # noqa: F401 - env is the fixture
from test_youtube_live_hls import _youtube

BASE = "https://rr1.googlevideo.com/videoplayback?itag=140&xtags=%s&id=1"


def _fmt(trackId, name, acont, default=False, drc=False, lang=None):
    xtags = "acont%3D" + acont + ("%3Adrc%3D1" if drc else "") + "%3Alang%3D" + (lang or trackId.split(".")[0])
    fmt = {"itag": 140, "url": BASE % xtags, "mimeType": "audio/mp4", "audioTrack": {"id": trackId, "displayName": name, "audioIsDefault": default}}
    if drc:
        fmt["isDrc"] = True
    return fmt


FORMATS = [
    _fmt("ar.3", "Arabic", "dubbed"),
    _fmt("de.3", "Deutsch", "dubbed", default=True),
    _fmt("en-US.4", "English (US) (Original)", "original", drc=True, lang="en-US"),
    _fmt("en-US.4", "English (US) (Original)", "original", lang="en-US"),
    _fmt("fr.3", "French", "dubbed"),
]
VIDEO = {"itag": 137, "url": "https://rr1.googlevideo.com/videoplayback?itag=137&id=1", "mimeType": "video/mp4"}


def _pick(env, pref, formats=FORMATS, boxLang="de"):  # noqa: F811 - the fixture of test_hls_subtitles
    ie = _youtube(env)
    yt = sys.modules[PKG + ".libs.youtube_dl.extractor.youtube"]
    yt.GetDefaultLang = lambda *a: boxLang
    _stubModule("Components.config", config=types.SimpleNamespace(plugins=types.SimpleNamespace(
        iptvplayer=types.SimpleNamespace(ytAudioLang=types.SimpleNamespace(value=pref)))))
    urls, isM3u8 = ie._extractFormatUrls({"streamingData": {"adaptiveFormats": formats + [VIDEO]}}, {}, "abc", False)
    return dict(urls)["140"]


def test_original_with_the_box_language_as_extra(env):  # noqa: F811
    item = _pick(env, "original")
    assert "acont%3Doriginal%3Alang" in item["url"]  # the original, not its DRC copy
    assert (item["audio_lang"], item["audio_label"]) == ("en", "English (US) (Original)")
    assert [(e["lang"], e["title"]) for e in item["extra_audios"]] == [("de", "Deutsch")]


def test_box_language_with_the_original_as_extra(env):  # noqa: F811
    item = _pick(env, "system")
    assert (item["audio_lang"], item["audio_label"]) == ("de", "Deutsch")
    assert [(e["lang"], e["title"]) for e in item["extra_audios"]] == [("en", "English (US) (Original)")]
    assert "drc" not in item["extra_audios"][0]["url"]


def test_box_language_missing_or_the_original_itself(env):  # noqa: F811
    item = _pick(env, "system", boxLang="pl")  # no Polish track: the original, no extra
    assert item["audio_lang"] == "en" and "extra_audios" not in item
    item = _pick(env, "system", boxLang="en")  # the box language is the original
    assert item["audio_label"] == "English (US) (Original)" and "extra_audios" not in item


def test_without_original_the_default(env):  # noqa: F811
    formats = [f for f in FORMATS if f["audioTrack"]["id"] != "en-US.4"]
    item = _pick(env, "original", formats, boxLang="fr")
    assert item["audio_label"] == "Deutsch"  # YouTube's default when no track is marked original
    assert [e["lang"] for e in item["extra_audios"]] == ["fr"]


def test_single_language_video_unchanged(env):  # noqa: F811
    single = {"itag": 140, "url": "https://rr1.googlevideo.com/videoplayback?itag=140&id=1", "mimeType": "audio/mp4"}
    item = _pick(env, "original", [single])
    assert item == {"url": single["url"]}


def test_player_audios_for_the_audio_menu(env):  # noqa: F811
    # playback: the chosen track first, then original / box language / English / default, one per language, no DRC
    item = _pick(env, "system")
    assert [(a["lang"], a["title"]) for a in item["player_audios"]] == [("de", "Deutsch"), ("en", "English (US) (Original)")]
    assert all("drc" not in a["url"] for a in item["player_audios"])
    item = _pick(env, "original", boxLang="fr")
    assert [a["lang"] for a in item["player_audios"]] == ["en", "fr", "de"]  # original, box language, default
    item = _pick(env, "system", boxLang="en")
    assert [a["lang"] for a in item["player_audios"]] == ["en", "de"]  # the box language is the original: + default
