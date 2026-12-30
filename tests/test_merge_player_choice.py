# -*- coding: utf-8 -*-
# Offline test: which player gets a merge:// link (separate video / audio, YouTube) although the user chose it "without
# buffering". Only the two methods are taken out of iptvplayerwidget.py, the rest of it needs Enigma2.
import ast
import os

import pytest

SOURCE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "IPTVPlayer", "components", "iptvplayerwidget.py")
NAMES = ("_playsMergeDirectly", "_chosenPlayerCannotMerge")


class Url(str):
    meta = {"video_url": "https://x/videoplayback?itag=299", "audio_url": "https://x/videoplayback?itag=140"}


class HlsUrl(str):
    meta = {"video_url": "https://x/v.m3u8?a=1", "audio_url": "https://x/a.m3u8"}


class HlsNoExtUrl(str):
    # VixSrc: only iptv_proto tells that the parts are playlists
    meta = {"iptv_proto": "m3u8", "video_url": "https://x/playlist/1?type=video", "audio_url": "https://x/playlist/1?type=audio"}


class DashUrl(str):
    meta = {"iptv_proto": "mpd", "video_url": "https://x/v.mpd", "audio_url": "https://x/a.mpd?a=1"}


class MixedUrl(str):
    meta = {"iptv_proto": "m3u8", "video_url": "https://x/v.m3u8", "audio_url": "https://x/a.m4a"}


class NoAudioUrl(str):
    meta = {"iptv_proto": "m3u8", "video_url": "https://x/v.m3u8"}


class YouTubeUrl(str):
    meta = dict(Url.meta, iptv_proto="merge")


def _widget(player, exteVersion=0, xaudio=0, xlists=0):
    with open(SOURCE, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    nodes = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name in NAMES]
    assert len(nodes) == len(NAMES)
    scope = {"ExtePlayer3Version": lambda: exteVersion, "GstPlayer2Cap": lambda name: {"xaudio": xaudio, "xlists": xlists}.get(name, 0)}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), SOURCE, "exec"), scope)
    methods = {name: scope[name] for name in NAMES}
    methods["_directPlayerValue"] = lambda self: player
    return type("Widget", (), methods)()


@pytest.mark.parametrize("version", [0, 69, 187, 188, 189])
def test_exteplayer3_of_any_version_keeps_the_choice(version):
    # 0: a build without EPLAYER3_EXTENDED
    for cls in (Url, HlsUrl):
        assert _widget("exteplayer", version)._chosenPlayerCannotMerge(cls("merge://audio_url|video_url")) is False


@pytest.mark.parametrize("player, xaudio, cls, buffered", [
    ("extgstplayer", 0, Url, True),
    ("extgstplayer", 1, Url, False),
    ("extgstplayer", 1, HlsUrl, True),
    ("extgstplayer", 1, HlsNoExtUrl, True),
    ("extgstplayer", 1, DashUrl, True),
    ("extgstplayer", 1, YouTubeUrl, False),
    ("mini", 1, Url, True),
    ("standard", 1, Url, True),
])
def test_other_players(player, xaudio, cls, buffered):
    assert _widget(player, 189, xaudio)._chosenPlayerCannotMerge(cls("merge://audio_url|video_url")) is buffered


@pytest.mark.parametrize("cls, buffered", [
    (Url, False),
    (YouTubeUrl, False),
    (HlsUrl, False),
    (HlsNoExtUrl, False),
    (DashUrl, False),
    (MixedUrl, True),
    (NoAudioUrl, True),
])
def test_gstplayer2_with_xlists(cls, buffered):
    assert _widget("extgstplayer", 189, 1, 1)._chosenPlayerCannotMerge(cls("merge://audio_url|video_url")) is buffered


def test_other_links_are_not_touched():
    assert _widget("mini")._chosenPlayerCannotMerge(Url("https://x/video.mp4")) is False
