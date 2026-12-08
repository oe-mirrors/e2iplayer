# Offline test of the subtitle files next to a played download in IPTVExtMoviePlayer (components/iptvextmovieplayer.py):
# their order (name.srt first, then the box language, name.fr.srt before name.fr.2.srt), the language taken from their
# name and the rows of the subtitle menu. The module needs Enigma2, so the methods are taken from the source and run on
# a stand-in player.
import ast
import os
import re
import types

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "IPTVPlayer")
METHODS = ("_localVideoBase", "_sidecarSubtitleFiles", "_subtitleFileLang", "_subtitleTrackIdx", "_subtitleRowLabel",
           "_subtitleFileTitle", "_detectSubtitleFile")
SRT = "1\n00:00:01,000 --> 00:00:02,000\nHallo\n"


def _sidecarFunc():
    src = open(os.path.join(ROOT, "iptvdm", "downloaderhelpers.py"), encoding="utf-8").read()
    tree = ast.parse(src)
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ("ensureText", "fsPath", "subtitleSidecarFiles")]
    nodes += [n for n in tree.body if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "SUBTITLE_SIDECAR_EXT" for t in n.targets)]
    ns = {"os": os, "re": re, "printExc": lambda *a: None, "text_type": str, "binary_type": bytes}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "downloaderhelpers.py", "exec"), ns)
    return ns["subtitleSidecarFiles"]


def _player(video, boxLang="de", tracks=None):
    src = open(os.path.join(ROOT, "components", "iptvextmovieplayer.py"), encoding="utf-8").read()
    cls = [n for n in ast.parse(src).body if isinstance(n, ast.ClassDef) and n.name == "IPTVExtMoviePlayer"][0]
    nodes = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in METHODS]
    assert len(nodes) == len(METHODS)

    def getSearchGroups(data, pattern, grupsNum=1, ignoreCase=False):
        match = re.search(pattern, data)
        return [match.group(1) if match else ""]
    ns = {"printDBG": lambda *a: None, "printExc": lambda *a: None, "fileExists": os.path.isfile, "os_path": os.path,
          "re": re, "ensure_str": lambda d: d.decode("utf-8"), "GetDefaultLang": lambda: boxLang,
          "subtitleSidecarFiles": _sidecarFunc(), "CParsingHelper": types.SimpleNamespace(getSearchGroups=getSearchGroups),
          "IPTVSubtitlesHandler": types.SimpleNamespace(getSupportedFormats=lambda: ["srt", "vtt", "mpl"])}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "iptvextmovieplayer.py", "exec"), ns)
    player = types.SimpleNamespace(fileSRC=str(video), NON_SUBTITLE_SIDE_EXTENSIONS=["txt", "sub", "srt", "vtt"],
                                   metaHandler=types.SimpleNamespace(getSubtitlesTracks=lambda: tracks or []))
    for name in METHODS:
        func = ns[name]
        # _subtitleRowLabel is a staticmethod: the plain function, the others bound to the stand-in
        setattr(player, name, func.__func__ if isinstance(func, staticmethod) else types.MethodType(func, player))
    return player


def _files(tmp_path, names):
    video = tmp_path / "Film.mkv"
    video.write_bytes(b"x")
    (tmp_path / "Film.txt").write_text("the description sidecar", encoding="utf-8")
    for name in names:
        (tmp_path / name).write_text(SRT, encoding="utf-8")
    return video


def test_order_name_srt_first_then_box_language(tmp_path):
    video = _files(tmp_path, ["Film.srt", "Film.fr.2.srt", "Film.fr.srt", "Film.en.srt", "Film.de.srt", "Film.2023.srt"])
    names = [os.path.basename(p) for p in _player(video, "de")._sidecarSubtitleFiles()]
    assert names == ["Film.srt", "Film.de.srt", "Film.en.srt", "Film.fr.srt", "Film.fr.2.srt"]
    names = [os.path.basename(p) for p in _player(video, "fr")._sidecarSubtitleFiles()]
    assert names == ["Film.srt", "Film.fr.srt", "Film.fr.2.srt", "Film.en.srt", "Film.de.srt"]


def test_stream_has_no_sidecars(tmp_path):
    assert _player("https://example.com/master.m3u8")._sidecarSubtitleFiles() == []
    buffering = tmp_path / ".iptv_buffering.flv"
    buffering.write_bytes(b"x")
    assert _player(buffering)._sidecarSubtitleFiles() == []


def test_language_from_the_name(tmp_path):
    video = _files(tmp_path, ["Film.srt", "Film.fr.srt", "Film.fr.2.srt"])
    player = _player(video)
    assert player._subtitleFileLang(str(tmp_path / "Film.fr.srt")) == "fr"
    assert player._subtitleFileLang(str(tmp_path / "Film.fr.2.srt")) == "fr"
    assert player._subtitleFileLang(str(tmp_path / "Film.srt")) == ""
    # the subtitle download's own names keep working
    assert player._subtitleFileLang("/tmp/Some_Title_de_123_456_789.srt") == "de"
    # another video's file is no language
    assert player._subtitleFileLang(str(tmp_path / "Other.fr.srt")) == ""


def test_menu_label_and_track_lookup(tmp_path):
    video = _files(tmp_path, ["Film.srt", "Film.fr.srt"])
    player = _player(video, tracks=[{"path": str(tmp_path / "Film.srt")}, {"path": str(tmp_path / "gone.srt")}])
    assert player._subtitleRowLabel("fr", "Film.fr.srt") == "[fr] Film.fr.srt"
    assert player._subtitleRowLabel("", "Film.srt") == "Film.srt"
    assert player._subtitleTrackIdx(str(tmp_path / "Film.srt")) == 0
    assert player._subtitleTrackIdx(str(tmp_path / "Film.fr.srt")) == -1


def test_menu_name_without_the_film_title(tmp_path):
    # a long film title hid the language at the end of the row: only what follows "Film."
    video = tmp_path / "Ein sehr langer Filmtitel (2024).mkv"
    video.write_bytes(b"x")
    player = _player(video)
    base = str(tmp_path / "Ein sehr langer Filmtitel (2024)")
    assert player._subtitleFileTitle(base + ".fr.srt") == "fr.srt"
    assert player._subtitleFileTitle(base + ".fr.2.srt") == "fr.2.srt"
    assert player._subtitleFileTitle(base + ".2.srt") == "2.srt"
    # nothing to tell apart: the name stays
    assert player._subtitleFileTitle(base + ".srt") == "Ein sehr langer Filmtitel (2024).srt"
    # another video's file and a stream keep the name
    assert player._subtitleFileTitle(str(tmp_path / "Other.fr.srt")) == "Other.fr.srt"
    assert _player("https://example.com/master.m3u8")._subtitleFileTitle("/tmp/Film.de.srt") == "Film.de.srt"
