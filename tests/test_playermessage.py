# Offline test of the status line parser of the movie player (components/iptvextmovieplayer.py LoadPlayerMessage):
# the module needs Enigma2, so the function is taken from the source
import ast
import json
import os

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "IPTVPlayer")


@pytest.fixture(scope="module")
def load():
    src = open(os.path.join(ROOT, "components", "iptvextmovieplayer.py"), encoding="utf-8").read()
    node = [n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "LoadPlayerMessage"][0]
    ns = {"json": json}
    exec(compile(ast.Module(body=[node], type_ignores=[]), "iptvextmovieplayer.py", "exec"), ns)
    return ns["LoadPlayerMessage"]


# exteplayer3 cut its PLAYBACK_OPEN of a long Pluto TV url and put it in front of every later message (box log 28.10.)
CUT = '{"PLAYBACK_OPEN":{"OutputName":"Output", "file":"https://stitcher.pluto.tv/v2/stitch/hls/channel/x/playlist.m3u8?jwt=' + 'eyJhbGciOi' * 200


def test_plain_messages(load):
    assert load('{"PLAYBACK_PLAY":{"sts":0}}') == {"PLAYBACK_PLAY": {"sts": 0}}
    assert load('{"v_c":{"id":1,"e":"V_MPEG4/ISO/AVC","w":1216}}') == {"v_c": {"id": 1, "e": "V_MPEG4/ISO/AVC", "w": 1216}}


def test_message_behind_a_cut_playback_open(load):
    assert load(CUT + '{"PLAYBACK_PLAY":{"sts":0}}') == {"PLAYBACK_PLAY": {"sts": 0}}
    # a nested message: the outer one, not its inner object
    assert load(CUT + '{"v_c":{"id":1,"e":"V_MPEG4/ISO/AVC","n":"und"}}') == {"v_c": {"id": 1, "e": "V_MPEG4/ISO/AVC", "n": "und"}}
    assert load(CUT + '{"a_l": [{"id":0,"e":"A_AAC","n":"und"}]}') == {"a_l": [{"id": 0, "e": "A_AAC", "n": "und"}]}


def test_broken_line_still_fails(load):
    with pytest.raises(ValueError):
        load(CUT)


def _player(load):
    # eplayer3DataAvailable on a stand-in player: records the length / position / stop messages it understood
    src = open(os.path.join(ROOT, "components", "iptvextmovieplayer.py"), encoding="utf-8").read()
    cls = [n for n in ast.parse(src).body if isinstance(n, ast.ClassDef) and n.name == "IPTVExtMoviePlayer"][0]
    node = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "eplayer3DataAvailable"][0]
    ns = {"LoadPlayerMessage": load, "ensure_str": lambda d: d.decode("utf-8") if isinstance(d, bytes) else d,
          "printDBG": lambda *a: None, "printExc": lambda *a: None, "MessageBox": type("MessageBox", (), {"TYPE_INFO": 1, "TYPE_ERROR": 3})}
    exec(compile(ast.Module(body=[node], type_ignores=[]), "iptvextmovieplayer.py", "exec"), ns)

    class Player(object):
        isClosing, responseData = False, ""
        playerBinaryInfo = {"version": "188", "data": ""}
        feed = ns["eplayer3DataAvailable"]

        def __init__(self):
            self.seen = []

        def playbackUpdateInfo(self, info):
            self.seen.append(info)

        def onLeavePlayer(self):
            self.seen.append("stop")
    return Player()


POSITION = b'{"PLAYBACK_CURRENT_TIME":{"sts":0,"sec":%d}}\n'


def test_cut_text_does_not_stay_in_front_of_later_lines(load):
    player = _player(load)
    player.feed(b"(gst:1): GLib-WARN")
    player.feed(b"ING **: x\n" + POSITION % 5)
    player.feed(POSITION % 6)
    player.feed(b'{"PLAYBACK_STOP":{"sts":0}}\n')
    assert player.seen == [{"CurrentTime": 5}, {"CurrentTime": 6}, "stop"]
    assert player.responseData == ""


def test_message_in_several_chunks(load):
    player = _player(load)
    message = POSITION % 7
    for part in (message[:10], message[10:20], message[20:]):
        player.feed(part)
    player.feed(POSITION % 8 + (POSITION % 9)[:12])
    player.feed((POSITION % 9)[12:])
    assert player.seen == [{"CurrentTime": 7}, {"CurrentTime": 8}, {"CurrentTime": 9}]
