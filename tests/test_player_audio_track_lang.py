# Offline test of IPTVExtMoviePlayer._restoreAudioTrack (components/iptvextmovieplayer.py): the remembered audio track
# is found by its language tag + title, not by its index - YouTube puts the chosen language first ("Audio track"
# option), so index 0 pointed at another language after the option changed. The methods are taken from the source
# and run on a stand-in player (the module needs Enigma2).
import ast
import os

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "IPTVPlayer")


def _methods():
    src = open(os.path.join(ROOT, "components", "iptvextmovieplayer.py"), encoding="utf-8").read()
    cls = [n for n in ast.parse(src).body if isinstance(n, ast.ClassDef) and n.name == "IPTVExtMoviePlayer"][0]
    nodes = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in ("_audioTrackKey", "_restoreAudioTrack")]
    for node in nodes:
        node.decorator_list = []
    ns = {"printDBG": lambda *a: None}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "iptvextmovieplayer.py", "exec"), ns)
    return type("_Player", (object,), {"_audioTrackKey": staticmethod(ns["_audioTrackKey"]), "_restoreAudioTrack": ns["_restoreAudioTrack"]})


class _Meta(object):
    def __init__(self, key):
        self.key, self.idx = key, -1

    def getAudioTrackLang(self):
        return self.key

    def setAudioTrackIdx(self, idx):
        self.idx = idx


class _Dispatcher(object):
    def __init__(self):
        self.switched = []

    def setAudioTrack(self, trackId):
        self.switched.append(trackId)


def _player(key, tracks, currentId, currentTime=5):
    player = _methods()()
    player.audioTrackRestored = False
    player.pendingAudioTrack = None
    player.metaHandler = _Meta(key)
    player.extPlayerCmddDispatcher = _Dispatcher()
    player.playback = {"AudioTracks": tracks, "AudioTrack": {"id": currentId} if currentId is not None else {}, "CurrentTime": currentTime}
    return player


ARTE = [{"id": 0, "name": "ger", "t": "Deutsch"}, {"id": 2, "name": "fre", "t": "Französisch"},
        {"id": 3, "name": "ger", "t": "Deutsch (Klare Sprache)"}, {"id": 4, "name": "fre", "t": "Französisch (Klare Sprache)"}]


def test_other_order_switches_to_the_remembered_language():
    # chosen English at index 1, the next start lists German first and starts index 1 = German
    player = _player("en|", [{"id": 1, "name": "en"}, {"id": 2, "name": "de"}], 2)
    player.playback["AudioTracks"] = [{"id": 1, "name": "de"}, {"id": 2, "name": "en"}]
    player.playback["AudioTrack"] = {"id": 2}
    player._restoreAudioTrack()
    assert player.extPlayerCmddDispatcher.switched == []
    player = _player("en|", [{"id": 1, "name": "de"}, {"id": 2, "name": "en"}], 1)
    player._restoreAudioTrack()
    assert player.extPlayerCmddDispatcher.switched == [2] and player.metaHandler.idx == 1


def test_title_tells_two_tracks_of_one_language_apart():
    player = _player("ger|Deutsch (Klare Sprache)", ARTE, 0)
    player._restoreAudioTrack()
    assert player.extPlayerCmddDispatcher.switched == [3] and player.metaHandler.idx == 2


def test_same_language_other_title_and_only_once():
    player = _player("fre|French", ARTE, 0)
    player._restoreAudioTrack()
    assert player.extPlayerCmddDispatcher.switched == [2]
    player.playback["AudioTrack"] = {"id": 0}
    player._restoreAudioTrack()
    assert player.extPlayerCmddDispatcher.switched == [2]


def test_nothing_remembered_unknown_language_or_no_current_track():
    for key, tracks, current in (("", ARTE, 0), ("ita|", ARTE, 0), ("und|", [{"id": 0, "name": "und"}, {"id": 1, "name": "und"}], 1)):
        player = _player(key, tracks, current)
        player._restoreAudioTrack()
        assert player.extPlayerCmddDispatcher.switched == []
    player = _player("ger|Deutsch", ARTE, None)
    player._restoreAudioTrack()
    assert player.audioTrackRestored is False


GERMAN = {"German": "Deutsch", "French": "Franz\u00f6sisch", "English": "Englisch"}


def _label(box=GERMAN):
    # _trackLabel with the language list of subtitlesmatch, the box language through the _() stand-in
    import importlib.util
    spec = importlib.util.spec_from_file_location("subtitlesmatch_t", os.path.join(ROOT, "libs", "subtitlesmatch.py"))
    sm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sm)
    langCode, langName = sm.langCode, sm.langName
    src = open(os.path.join(ROOT, "components", "iptvextmovieplayer.py"), encoding="utf-8").read()
    cls = [n for n in ast.parse(src).body if isinstance(n, ast.ClassDef) and n.name == "IPTVExtMoviePlayer"][0]
    node = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "_trackLabel"][0]
    node.decorator_list = []
    ns = {"_": lambda t: box.get(t, t), "langCode": langCode, "langName": langName}
    exec(compile(ast.Module(body=[node], type_ignores=[]), "iptvextmovieplayer.py", "exec"), ns)
    return ns["_trackLabel"]


def test_track_title_tells_the_kind():
    label = _label()
    rows = [({"name": "ger", "t": "Deutsch", "encode": "AAC"}, "[AAC] Deutsch"),
            ({"name": "ger", "t": "Deutsch (Klare Sprache)", "encode": "AAC"}, "[AAC] Deutsch (Klare Sprache)"),
            ({"name": "fre", "t": "Franz\u00f6sisch (Audiodeskription) AD", "encode": "AAC"}, "[AAC] Franz\u00f6sisch (Audiodeskription) AD"),
            ({"name": "eng", "t": "Commentary", "encode": "AC3"}, "[AC3] Englisch (Commentary)"),
            ({"name": "eng", "t": "SoundHandler", "encode": "AAC"}, "[AAC] Englisch"),
            ({"name": "eng", "t": "eng", "encode": "AAC"}, "[AAC] Englisch"),
            ({"name": "eng", "encode": "AAC"}, "[AAC] Englisch"),
            ({"name": "und", "t": "Director's cut", "encode": "AAC"}, "[AAC] Director's cut"),
            ({"name": "und", "encode": "AAC"}, "[AAC] 2")]
    for track, expected in rows:
        assert label(track, 1, 3) == expected, track
    # an English box: the title of another language stays readable after the translated name
    assert _label({})({"name": "ger", "t": "Deutsch (Klare Sprache)", "encode": "AAC"}, 0, 2) == "[AAC] German (Deutsch (Klare Sprache))"


def test_switch_waits_for_the_first_position():
    # the track list comes before the first packet: a switch then loses the --start position of a resume (exteplayer3
    # starts at 0), the track id waits for the first CurrentTime (playbackUpdateInfo)
    player = _player("de|", [{"id": 1, "name": "en"}, {"id": 2, "name": "de"}], 1, currentTime=0)
    player._restoreAudioTrack()
    assert player.extPlayerCmddDispatcher.switched == [] and player.pendingAudioTrack == 2 and player.metaHandler.idx == 1
