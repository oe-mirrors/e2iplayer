# The subtitle fonts of the player: loaded fonts + font files of the image, only the chosen file is loaded. The module
# needs Enigma2, so the class is taken from the source.
import ast
import os
import re
import sys
import types

SOURCE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "IPTVPlayer", "components", "configextmovieplayer.py")


def _fonts(monkeypatch, tmp_path, faces, broken=()):
    for name in ("DejaVuSans.ttf", "sub/Roboto.OTF", "sub/dejavusans.ttf", "nmsbd.ttf", "wqy.ttc", "analog.ttf", "fontawesome.ttf", "readme.txt"):
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"x")
    added = []

    def addFont(path, name, scale, replacement):
        added.append(name)
        if faces is not None and os.path.basename(path) not in broken:
            faces.append(name)

    enigma = types.ModuleType("enigma")
    if faces is not None:
        enigma.getFontFaces = lambda: list(faces)
    monkeypatch.setitem(sys.modules, "enigma", enigma)
    with open(SOURCE, encoding="utf-8") as f:
        cls = next(n for n in ast.parse(f.read()).body if isinstance(n, ast.ClassDef) and n.name == "SubtitleFonts")
    ns = {"os": os, "re": re, "addFont": addFont, "printExc": lambda *a: None,
          "skin": types.SimpleNamespace(fonts={"Body": ("Regular", 18, 22, 16), "Title": ("FNCRegular", 20, 24, 18)})}
    exec(compile(ast.Module(body=[cls], type_ignores=[]), SOURCE, "exec"), ns)
    ns["SubtitleFonts"].FONT_DIR = str(tmp_path)
    return ns["SubtitleFonts"], added


def test_choices(monkeypatch, tmp_path):
    fonts, added = _fonts(monkeypatch, tmp_path, ["nmsbd", "enigma2icons", "Fallback", "MetrixLogos", "infobar_text", "Regular", "Arial", "E2iSub_old_ttf"])
    choices = fonts.getChoices()
    assert [x[1].lower() for x in choices] == ["regular", "arial", "dejavusans", "fncregular", "nmsbd", "roboto", "wqy"]
    # the font of the skin and the loaded one by name, the others (also "nmsbd", loaded by a plugin) as files
    assert [x[0] for x in choices if not os.path.isfile(x[0])] == ["Regular", "Arial", "FNCRegular"]
    assert added == []


def test_choices_without_getfontfaces_and_folder(monkeypatch, tmp_path):
    fonts, _added = _fonts(monkeypatch, tmp_path, None)
    fonts.FONT_DIR = str(tmp_path / "missing")
    assert fonts.getChoices() == [("Regular", "Regular"), ("FNCRegular", "FNCRegular")]


def test_a_file_is_loaded_once(monkeypatch, tmp_path):
    for faces in (["Regular"], None):
        fonts, added = _fonts(monkeypatch, tmp_path, faces)
        assert fonts.faceName("Arial") == "Arial"
        # a path of the box starts with "/", one of Windows does not
        monkeypatch.setattr(os.path, "isfile", lambda p: True)
        value = "/usr/share/fonts/DejaVuSans.ttf"
        fonts.FONT_DIR = "/usr/share/fonts"
        assert fonts.faceName(value) == fonts.faceName(value) == "E2iSub_DejaVuSans_ttf"
        assert added == ["E2iSub_DejaVuSans_ttf"]
        monkeypatch.undo()


def test_missing_or_broken_file_is_regular(monkeypatch, tmp_path):
    fonts, added = _fonts(monkeypatch, tmp_path, ["Regular"], broken=("bad.ttf",))
    fonts.FONT_DIR = "/usr/share/fonts"
    assert fonts.faceName("/usr/share/fonts/gone.ttf") == "Regular"
    assert added == []
    monkeypatch.setattr(os.path, "isfile", lambda p: True)
    assert fonts.faceName("/usr/share/fonts/bad.ttf") == "Regular"
