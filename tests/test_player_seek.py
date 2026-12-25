# The skip keys (IPTVExtMoviePlayer.doSeek) and the remaining time on the LCD (updateLcdInfo). The module needs Enigma2,
# so the methods are taken from the source.
import ast
import os
from datetime import timedelta
from types import SimpleNamespace

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "IPTVPlayer", "components", "iptvextmovieplayer.py")


class Label(object):
    text = value = None

    def setText(self, text):
        self.text = text


def _player(**playback):
    with open(SRC, encoding="utf-8") as f:
        cls = next(n for n in ast.parse(f.read()).body if isinstance(n, ast.ClassDef) and n.name == "IPTVExtMoviePlayer")
    cls.body = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in ("doSeek", "bufferedEnd", "updateLcdInfo")]
    cls.bases = [ast.Name(id="dict", ctx=ast.Load())]

    def raiseIt(*args):
        raise
    ns = {"printDBG": lambda *a: None, "printExc": raiseIt, "timedelta": timedelta, "lcdTimeHM": str, "_": lambda t: t}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[cls], type_ignores=[])), SRC, "exec"), ns)
    player = ns["IPTVExtMoviePlayer"]()
    player.playback = dict({"CurrentTime": 0, "BufferCTime": 0, "BufferFill": 0, "Length": 0}, **playback)
    player.seeks, player.notices = [], []
    player.extPlayerCmddDispatcher = SimpleNamespace(doGoToSeek=lambda pos: player.seeks.append(int(pos)), doSeek=lambda val: player.seeks.append('%+d' % val))
    player.showSeekLimitNotice = player.notices.append
    player.downloader = None
    return player


def _seek(current, val, length=100, fill=0, duration=True):
    player = _player(CurrentTime=current, Length=length, BufferFill=fill)
    player.downloader = SimpleNamespace(hasDurationInfo=lambda: duration)
    player.doSeek(val)
    return player.seeks


def test_skip_keys():
    assert _seek(50, 10) == [60]
    assert _seek(50, -60) == [0]
    assert _seek(85, 10) == [90]
    # in the last 10 seconds: forward stays, back goes back
    assert _seek(95, 10) == []
    assert _seek(95, -10) == [85]
    # buffering: up to the downloaded part, never back with a forward key
    assert _seek(100, 300, length=1000, fill=20000) == [195]
    assert _seek(198, 30, length=1000, fill=20000) == []


def test_skip_keys_of_a_completely_buffered_film():
    # no duration from the downloader: a skip key does not end the film and there is no "Only loaded up to"
    for current, expected in ((1206, [1490]), (1492, [])):
        player = _player(CurrentTime=current, Length=1500, BufferFill=100000)
        player.downloader = SimpleNamespace(hasDurationInfo=lambda: False)
        player.doSeek(300)
        assert player.seeks == expected and player.notices == []
    # partly loaded: the notice stays
    player = _player(CurrentTime=100, Length=1500, BufferFill=20000)
    player.downloader = SimpleNamespace(hasDurationInfo=lambda: False)
    player.doSeek(300)
    assert player.seeks == [295] and player.notices == [295]


def test_skip_keys_without_buffering():
    player = _player(CurrentTime=95, Length=100)
    player.doSeek(10)
    assert player.seeks == ['+10']


def test_remaining_time_of_exactly_a_minute():
    for current, expected in ((540, "1"), (541, "+59s"), (539, "1"), (480, "2")):
        player = _player(CurrentTime=current, Length=600)
        for name in ("Progress", "CurrTime", "CurrTimeHM", "Remained", "RemainedHM", "RemainedMin", "RemainedShort", "Length", "LengthHM", "Percent"):
            player["lcd" + name] = Label()
        player.fileSRC = SimpleNamespace(meta={})
        player.lcdLastState, player.lcdLastLength, player.lcdLengthGrowth = None, 0, 0
        player.updateLcdInfo()
        assert player["lcdRemainedMin"].text == expected
