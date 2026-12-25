# The picture player (components/iptvpictureplayer.py): a dead audio link or a failed refresh is tried again after a
# pause, closing does not block the GUI. Enigma2 is needed for the module, so the parts are taken from the source.
import ast
import os
from types import SimpleNamespace

import pytest

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "IPTVPlayer", "components", "iptvpictureplayer.py")


class Timer(object):
    def __init__(self):
        self.timeout, self.delay, self.callback = self, None, None

    def start(self, delay, single=False):
        assert single
        self.delay = delay

    def stop(self):
        self.delay = None

    def fire(self):
        self.delay = None
        self.callback()


class Console(object):
    def __init__(self):
        self.appClosed, self.callback, self.sent = self, None, []
        Console.last = self
        Console.count += 1

    def execute(self, cmd):
        pass

    def write(self, data):
        self.sent.append(data)

    def sendCtrlC(self):
        self.sent.append('CtrlC')


def _connect(signal, callback):
    signal.callback = callback
    return callback


@pytest.fixture
def module():
    with open(SRC, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    widget = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "IPTVPicturePlayerWidget")
    widget.body = [n for n in widget.body if isinstance(n, ast.FunctionDef) and n.name in ("_refreshFailed", "decodePictureEnd", "downloaderEnd")]
    widget.bases = [ast.Name(id="dict", ctx=ast.Load())]
    body = [n for n in tree.body if getattr(n, 'name', '') in ("retryDelay", "IPTVSimpleAudioPlayer")] + [widget]
    clock = SimpleNamespace(now=0.0)
    Console.count = 0
    ns = {"eTimer": Timer, "eConnectCallback": _connect, "eConsoleAppContainer": Console, "printDBG": lambda *a: None,
          "GetGstPlayerPath": lambda: "/usr/bin/gstplayer2", "shellQuote": lambda t: t, "strwithmeta": lambda u: SimpleNamespace(meta={}),
          "DMHelper": SimpleNamespace(getDownloaderParamFromUrl=lambda u: (u, {}), STS=SimpleNamespace(DOWNLOADED='ok')), "E2PrioFix": lambda c: c, "maskSecrets": lambda t: t,
          "time": SimpleNamespace(monotonic=lambda: clock.now), "lcdSetInfo": lambda *a, **k: None}
    exec(compile(ast.fix_missing_locations(ast.Module(body=body, type_ignores=[])), SRC, "exec"), ns)
    return SimpleNamespace(clock=clock, **{name: ns[name] for name in ("retryDelay", "IPTVSimpleAudioPlayer", "IPTVPicturePlayerWidget")})


def test_dead_link_is_started_again_after_a_growing_pause(module):
    player = module.IPTVSimpleAudioPlayer()
    player.start("http://x.y/a.mp3")
    delays = []
    for _ in range(7):
        Console.last.callback(1)
        delays.append(player.restartTimer.delay)
        player.restartTimer.fire()
    assert delays == [1000, 2000, 4000, 8000, 16000, 30000, 30000] and Console.count == 8


def test_a_played_file_loops_at_once(module):
    player = module.IPTVSimpleAudioPlayer()
    player.start("http://x.y/a.mp3")
    module.clock.now += 180
    Console.last.callback(0)
    assert Console.count == 2 and player.restartTimer.delay is None


def test_stop_during_the_pause(module):
    player = module.IPTVSimpleAudioPlayer()
    player.start("http://x.y/a.mp3")
    Console.last.callback(1)
    player.stop()
    assert player.restartTimer.delay is None and Console.last.sent == []
    player.start("http://x.y/a.mp3")
    player.stop()
    assert Console.last.sent == ["q\n"]
    Console.last.callback(0)
    assert player.restartTimer.delay is None and Console.count == 2


def test_close_gives_the_player_a_second_without_blocking(module):
    player = module.IPTVSimpleAudioPlayer()
    player.start("http://x.y/a.mp3")
    console = Console.last
    player.close()
    assert console.sent == ["q\n"] and player.closeTimer.delay == 1000 and player in player.closing
    player.closeTimer.fire()
    assert console.sent == ["q\n", "CtrlC"] and player.console is None and not player.closing
    # ended by itself meanwhile
    player = module.IPTVSimpleAudioPlayer()
    player.start("http://x.y/a.mp3")
    console = Console.last
    player.close()
    console.callback(0)
    player.closeTimer.fire()
    assert console.sent == ["q\n"] and player.console is None and not player.closing
    # nothing was ever played
    player = module.IPTVSimpleAudioPlayer()
    player.close()
    assert player.closeTimer.delay is None and not player.closing


def _widget(module, autoRefresh=True, seqMode=False):
    label = SimpleNamespace(hide=lambda: None, show=lambda: None, setText=lambda t: None, updatePixmap=lambda *a: None)
    widget = module.IPTVPicturePlayerWidget(status=label, console=label, icon=label, picture=label)
    widget.addParams, widget.autoRefresh, widget.refreshCount, widget.refreshFailures = {'seq_mode': seqMode}, autoRefresh, 1, 0
    widget.refreshTimer, widget.filePath, widget.url, widget.starts = Timer(), "/tmp/x", "http://x.y/a.jpg", []
    widget._doStart = lambda: widget.starts.append(1)
    widget.setMainTimerSts = widget.onEnd = lambda *a: None
    widget.downloader = object()
    return widget


def test_failed_refresh_waits(module):
    widget = _widget(module)
    widget.downloaderEnd('error')
    widget.decodePictureEnd()
    assert widget.starts == [] and widget.refreshTimer.delay == 2000
    # a picture came: the next one at once, the pauses start anew
    widget.decodePictureEnd({'Pixmap': 'x'})
    assert widget.starts == [1] and widget.refreshFailures == 0


def test_without_auto_refresh_nothing_waits(module):
    for widget in (_widget(module, autoRefresh=False), _widget(module, seqMode=True)):
        widget.downloaderEnd('error')
        assert widget.starts == [1] and widget.refreshTimer.delay is None
