# The INFO key of the player (IPTVExtMoviePlayer.doInfo / doExit) with both values of extplayer_info_key. The module
# needs Enigma2, so the two methods are taken from the source.
import ast
import os
from types import SimpleNamespace

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "IPTVPlayer", "components", "iptvextmovieplayer.py")


class Panel:
    visible, page = False, 0

    def show(self):
        self.visible, self.page = True, 1

    def showTech(self):
        self.page = 2

    def hide(self):
        self.visible, self.page = False, 0


def _player(value, status="Play"):
    with open(SRC, encoding="utf-8") as f:
        cls = next(n for n in ast.parse(f.read()).body if isinstance(n, ast.ClassDef) and n.name == "IPTVExtMoviePlayer")
    cls = ast.ClassDef(name="Player", bases=[], keywords=[], decorator_list=[], type_params=[],
                       body=[n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in ("doInfo", "doExit")])
    plugin = SimpleNamespace(extplayer_info_key=SimpleNamespace(value=value))
    ns = {"config": SimpleNamespace(plugins=SimpleNamespace(iptvplayer=plugin))}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[cls], type_ignores=[])), SRC, "exec"), ns)
    player = ns["Player"]()
    bar = player.playbackInfoBar = {"visible": status == "Pause", "blocked": False}
    player.playback = {"Status": status}
    player.subHandler = {"synchro": {"visible": False}}
    player.isStarted, player.isClosing, player.infoPanel = True, False, Panel()
    player.showPlaybackInfoBar = lambda: bar.update(visible=True)
    player.hidePlaybackInfoBar = lambda: bar.update(visible=False)
    return player


def _press(player):
    player.doInfo()
    return player.playbackInfoBar["visible"], player.infoPanel.page


def test_both_at_once():
    player = _player("both")
    assert [_press(player) for _ in range(3)] == [(True, 1), (True, 2), (False, 0)]


def test_infobar_first():
    player = _player("infobar")
    assert [_press(player) for _ in range(4)] == [(True, 0), (True, 1), (True, 2), (False, 0)]
    assert _press(player) == (True, 0)
    player.doExit()
    assert (player.playbackInfoBar, player.infoPanel.page) == ({"visible": False, "blocked": False}, 0)


def test_infobar_first_that_is_only_passing_by():
    # shown for a few seconds (start, a jump): the first press keeps it, no window yet
    player = _player("infobar")
    player.playbackInfoBar["visible"] = True
    assert _press(player) == (True, 0) and player.playbackInfoBar["blocked"]


def test_infobar_first_while_paused():
    assert _press(_player("infobar", "Pause")) == (True, 1)
