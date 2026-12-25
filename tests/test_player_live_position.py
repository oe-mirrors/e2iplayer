# "Remember last watched position" and the position after a rebuffering: both only for films, a live stream has no
# position to come back to. The modules need Enigma2, so the methods are taken from the source.
import ast
import os
from types import SimpleNamespace

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "IPTVPlayer")


def _cls(path, clsName, names, ns):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        cls = next(n for n in ast.parse(f.read()).body if isinstance(n, ast.ClassDef) and n.name == clsName)
    cls.body = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in names]
    cls.bases = []
    exec(compile(ast.Module(body=[cls], type_ignores=[]), path[-1], "exec"), ns)
    return ns[clsName]


class Url(str):
    def __new__(cls, url, **meta):
        obj = str.__new__(cls, url)
        obj.meta = meta
        return obj


class Meta(object):
    def __init__(self, position):
        self.position = position

    def getLastPosition(self):
        return self.position

    def setLastPosition(self, position):
        self.position = position


def _player(src, position=1200, length=3600, saved=-1, live=False, downloader=None, buffered=False, remember=True, local=False):
    plugin = SimpleNamespace(remember_last_position=SimpleNamespace(value=remember), remember_last_position_time=SimpleNamespace(value=5))
    ns = {"config": SimpleNamespace(plugins=SimpleNamespace(iptvplayer=plugin)), "printDBG": lambda *a: None}
    player = _cls(("components", "iptvextmovieplayer.py"), "IPTVExtMoviePlayer", ("isLivePlayback", "saveLastPlaybackTime", "loadLastPlaybackTime"), ns)()
    player.playback = {"ConfirmedCTime": position, "Length": length, "LengthFromPlayerReceived": True, "LiveDetected": live}
    player.fileSRC, player.downloader, player.bufferedLive, player.lastPosition = src, downloader, buffered, 0
    player.metaHandler = Meta(saved)
    player.getLocalFilePath = lambda: str(src) if local else ''
    return player


def _saved(*args, **kwargs):
    player = _player(*args, **kwargs)
    player.saveLastPlaybackTime()
    return player.metaHandler.position


def _resumed(*args, **kwargs):
    player = _player(*args, **kwargs)
    player.loadLastPlaybackTime()
    return player.lastPosition


FILM = Url("https://x.y/film.mp4")
VOD_DOWNLOADER = SimpleNamespace(hasDurationInfo=lambda: True)


def test_film_position_is_saved_and_resumed():
    assert _saved(FILM) == 1200
    assert _saved(FILM, position=3590) == -1  # watched to the end
    assert _saved(FILM, saved=600, position=0) == 600
    assert _saved(FILM, saved=600, length=120) == 600  # a short clip
    assert _saved(FILM, saved=600, remember=False) == 600
    assert _saved(Url("/hdd/.iptv_buffering.flv"), downloader=VOD_DOWNLOADER) == 1200
    assert _resumed(FILM, saved=600) == 600
    assert _resumed(Url("/hdd/.iptv_buffering.flv"), saved=600, downloader=VOD_DOWNLOADER) == 600


def test_buffered_film_without_duration_info():
    for fill, expected in ((100000, -1), (60000, 3590)):
        player = _player(Url("/hdd/.iptv_buffering.flv"), position=3590, downloader=SimpleNamespace(hasDurationInfo=lambda: False), local=True)
        player.playback["BufferFill"] = fill
        player.saveLastPlaybackTime()
        assert player.metaHandler.position == expected


def test_link_marked_as_a_film_or_a_growing_local_file():
    # the length only looked like the one of a live stream
    assert _saved(Url("https://x.y/film.mpd", iptv_livestream=False), live=True) == 1200
    assert _saved(Url("/hdd/movie/film.ts"), live=True, local=True) == 1200


def test_live_stream_has_no_position():
    channel = Url("https://x.y/live.m3u8")
    marked = Url("https://x.y/live.m3u8", iptv_livestream=True)
    buffer = Url("/hdd/.iptv_buffering.flv")
    # found out while it plays, marked by the link, buffered
    assert _saved(channel, live=True) == -1
    assert _saved(marked) == -1
    assert _saved(buffer, downloader=VOD_DOWNLOADER, buffered=True, local=True) == -1
    assert _saved(buffer, downloader=VOD_DOWNLOADER, live=True, local=True) == -1
    # a position of an older version is dropped / not used
    assert _saved(channel, live=True, saved=600) == -1
    assert _resumed(marked, saved=600) == 0
    assert _resumed(buffer, saved=600, downloader=VOD_DOWNLOADER, buffered=True) == 0


def _bufferScreen(live):
    screen = _cls(("iptvdm", "iptvbuffui.py"), "E2iPlayerBufferingWidget", ("confirmExitCallBack",), {})()
    screen.calls = []
    screen._isInLiveMode = lambda: live
    screen._stats = lambda *a: None
    screen.onEnd = lambda: screen.calls.append("end")
    screen.onStart = lambda: screen.calls.append("start")
    screen.setMainTimerSts = lambda sts: screen.calls.append("timer")
    screen.lastPosition, screen.lastSize = 600, 5000
    screen.confirmExitCallBack()
    return screen


def test_rebuffered_live_stream_starts_without_the_old_position():
    screen = _bufferScreen(True)
    assert (screen.calls, screen.lastPosition, screen.lastSize) == (["end", "start"], None, 0)


def test_rebuffered_film_goes_on_where_it_stopped():
    screen = _bufferScreen(False)
    assert (screen.calls, screen.lastPosition, screen.lastSize) == (["timer"], 600, 5000)
