# The subtitle lines of the player (IPTVExtMoviePlayer.setSubtitlesText, goSubKey): the "{\an8}" cues at the top and the
# UP / DOWN keys. The module needs Enigma2, so the methods are taken from the source and run with stand-in labels.
import ast
import os
from types import SimpleNamespace

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "IPTVPlayer", "components", "iptvextmovieplayer.py")
METHODS = ("setSubtitlesText", "_effectiveSubLineHeight", "_placeTransparentSubtitle", "goSubKey", "disableSubtitles")


class Label(object):
    def __init__(self):
        self.text, self.visible, self.pos, self.instance = '', False, None, self

    def setText(self, text):
        self.text = text

    def getSize(self):
        # 20 pixels a character, the longest line
        return (max(len(line) for line in self.text.split('\n')) * 20, 40)

    def resize(self, size):
        pass

    def move(self, pos):
        self.pos = pos

    def show(self):
        self.visible = True

    def hide(self):
        self.visible = False


class Timer(object):
    def __init__(self):
        self.running = True

    def stop(self):
        self.running = False


def _player(lines=4, background='#ff000000'):
    with open(SRC, encoding="utf-8") as f:
        cls = next(n for n in ast.parse(f.read()).body if isinstance(n, ast.ClassDef) and n.name == "IPTVExtMoviePlayer")
    cls.body = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in METHODS]
    cls.bases = [ast.Name(id="dict", ctx=ast.Load())]
    size = SimpleNamespace(width=lambda: 1280, height=lambda: 720)
    ns = {"getDesktop": lambda idx: SimpleNamespace(size=lambda: size), "eSize": lambda w, h: (w, h), "ePoint": lambda x, y: (x, y),
          "printDBG": lambda *a: None, "printExc": lambda *a: None}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[cls], type_ignores=[])), SRC, "exec"), ns)
    player = ns["IPTVExtMoviePlayer"]()
    player.update(dict(("subLabel%d" % (idx + 1), Label()) for idx in range(4)))
    player.subLinesNum = lines
    player.subConfig = {'pos': 50, 'box_height': 200, 'background': background, 'line_height': 40, 'line_spacing': 4, 'font_size': 30}
    player.subHandler = {'pos_y_offset': 0, 'enabled': True, 'synchro': {'visible': False}, 'current_sub_time_ms': -1, 'timer': Timer(),
                         'embedded_handler': SimpleNamespace(flushSubtitles=lambda: None)}
    player.metaHandler = SimpleNamespace(getSubtitleTrack=lambda: {})
    player.infoPanel = SimpleNamespace(scrollText=lambda direction: False)
    player._subtitleScale = lambda: 1.0
    player.setSubOffsetFromInfoBar = lambda: None
    return player


def _shown(player):
    return [(label.text, label.pos[1]) for label in player.values() if label.visible]


def test_short_top_cue():
    player = _player()
    player.setSubtitlesText('{\\an8}Hello')
    assert _shown(player) == [('Hello', 50)]


def test_long_top_cue_stays_at_the_top_when_it_is_split():
    player = _player()
    player.setSubtitlesText('{\\an8}' + ' '.join(['word'] * 20))
    lines = _shown(player)
    assert len(lines) == 2 and lines[0][1] == 50 and lines[1][1] < 200
    assert not any('an8' in text for text, y in lines)
    # without the tag at the bottom, as before
    player.setSubtitlesText(' '.join(['word'] * 20))
    assert all(y > 500 for text, y in _shown(player))


def test_tag_is_no_text_in_the_wrapping_mode():
    player = _player(1, 'transparent')
    player.setSubtitlesText('{\\an8}Hello')
    assert player['subLabel1'].text == 'Hello' and player['subLabel1'].visible


def test_up_and_down_stay_in_the_range_of_the_setting():
    player = _player()
    for _ in range(15):
        player.goSubKey(1)
    assert player.subConfig['pos'] == 0 and player.subConfig['orig_pos'] == 50
    for _ in range(100):
        player.goSubKey(-1)
    assert player.subConfig['pos'] == 400


def test_up_moves_the_box_of_the_wrapping_mode():
    player = _player(1, 'transparent')
    player.goSubKey(-1)
    assert player.subConfig['pos'] == 55 and player['subLabel1'].pos == (10, 720 - 55 - 200)


def test_timer_stops_with_the_subtitles():
    player = _player()
    player.playback, player.extPlayerCmddDispatcher = {}, SimpleNamespace(setSubtitleTrack=lambda idx: None)
    player.flushGraphicSubtitles = player.hideSubtitles = player.updateSubSynchroControl = player.subtitlesChanged = lambda: None
    player.disableSubtitles()
    assert not player.subHandler['timer'].running and not player.subHandler['enabled']
