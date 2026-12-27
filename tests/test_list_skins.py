# The list skins in IPTVPlayer/skins/*/playlist.xml: readable, every widget the list screen writes to is there,
# their pictures exist, and nothing fixed lies where the poster grid grows to (_growGridIntoConsole in
# components/iptvplayerwidget.py moves the "separator" line along).
import ast
import glob
import os
import re
import xml.etree.ElementTree as ET

import pytest

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "IPTVPlayer")
PLUGIN = "/usr/lib/enigma2/python/Plugins/Extensions/IPTVPlayer/"
SKINS = sorted(glob.glob(os.path.join(ROOT, "skins", "*", "playlist.xml")))


def _geometry(attrib, screen):
    # x, y, width, height of an element, None without both attributes
    if "position" not in attrib or "size" not in attrib:
        return None
    size = [int(v) for v in attrib["size"].split(",")]
    pos = [(full - own) // 2 if v.strip() == "center" else int(v) for v, full, own in zip(attrib["position"].split(","), screen, size)]
    return pos + size


@pytest.mark.parametrize("path", SKINS, ids=[os.path.basename(os.path.dirname(path)) for path in SKINS])
def test_list_skin(path):
    root = ET.parse(path).getroot()
    screen = [int(v) for v in root.get("size").split(",")]
    named = {e.get("name"): _geometry(e.attrib, screen) for e in root if e.get("name")}
    for name in ("list", "console", "cover", "headertext", "statustext", "sequencer", "playerlogo"):
        assert name in named, name
        x, y, width, height = named[name]
        assert 0 <= x and 0 <= y and x + width <= screen[0] and y + height <= screen[1], name
    for e in root.iter():
        for key in ("pixmap", "selectionPixmap"):
            if e.get(key, "").startswith(PLUGIN):
                assert os.path.isfile(os.path.join(ROOT, *e.get(key)[len(PLUGIN):].split("/"))), e.get(key)
    x, y, width, height = named["list"]
    if "separator" in named:
        consoleY = named["console"][1]
        assert y + height <= named["separator"][1] <= consoleY
        bottom = consoleY + int(named["console"][3] * 0.45)
        for e in root:
            box = _geometry(e.attrib, screen)
            if e.tag in ("ePixmap", "eLabel") and box and box[0] < x + width and box[0] + box[2] > x:
                assert not y + height <= box[1] < bottom, e.attrib


@pytest.mark.parametrize("path", SKINS, ids=[os.path.basename(os.path.dirname(path)) for path in SKINS])
def test_skin_scales_itself(path):
    # drawn once: resolution="..." scales positions, sizes and fonts, scale="1" the fixed pictures
    root = ET.parse(path).getroot()
    canvas = [int(v) for v in root.get("resolution").split(",")]
    if canvas == [int(v) for v in root.get("size").split(",")]:
        # with a title bar the screen moves down and loses its last rows
        assert root.get("flags") == "wfNoBorder"
    size = [int(v) for v in root.get("size").split(",")]
    assert canvas[0] * 9 == canvas[1] * 16
    assert size[0] <= canvas[0] * 1.01 and size[1] <= canvas[1] * 1.01
    for e in root.iter():
        if e.get("pixmap"):
            assert e.get("scale") == "1", e.attrib
        if e.get("selectionPixmap"):
            # never scaled by Enigma2: one picture for each other screen width (_selectionPixmapForScreen)
            picture = os.path.join(ROOT, *e.get("selectionPixmap")[len(PLUGIN):-len(".png")].split("/"))
            for width in (1280, 1920, 2560):
                assert width == canvas[0] or os.path.isfile("%s_%d.png" % (picture, width)), width


def _skinFunctions(folders):
    # the skin list functions of tools/iptvtools.py with a given set of skin folders
    with open(os.path.join(ROOT, "tools", "iptvtools.py"), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    names = ("GetMergedSkin", "GetSkinTitle", "GetSkinsList")
    tree.body = [n for n in tree.body if (isinstance(n, ast.FunctionDef) and n.name in names) or
                 (isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "MERGED_SKINS")]

    class FakeOs(object):
        path = type("path", (), {"isdir": staticmethod(lambda name: name in folders)})
        listdir = staticmethod(lambda path: list(folders))
    space = {"re": re, "os": FakeOs, "GetSkinsDir": lambda name: name, "printDBG": lambda *args: None, "_": lambda text: text,
             "resolveFilename": lambda *args: "", "SCOPE_PLUGINS": 0}
    exec(compile(tree, "iptvtools", "exec"), space)
    return space


@pytest.mark.parametrize("path", SKINS)
def test_colour_keys_have_translated_labels(path):
    # labels of the screen, not texts painted into the background picture
    root = ET.parse(path).getroot()
    sources = [widget.get("source") or widget.get("name") for widget in root.iter("widget")]
    assert [key for key in ("key_red", "key_green", "key_yellow", "key_blue") if sources.count(key) != 1] == []


def test_merged_skins_and_titles():
    folders = [os.path.basename(os.path.dirname(path)) for path in SKINS]
    space = _skinFunctions(folders)
    assert len(space["MERGED_SKINS"]) == 5
    for old, new in space["MERGED_SKINS"].items():
        assert new in folders
        assert space["GetMergedSkin"](old) == new
    assert space["GetMergedSkin"]("Adam_1080p") == space["GetMergedSkin"]("") == space["GetMergedSkin"](None) == ""
    titles = dict(space["GetSkinsList"]())
    assert titles[""] == "Default"
    assert titles["Halidri_Left_1080p2"] == "Halidri Left 2"
    assert titles["MiniTV_black_1080p"] == "MiniTV black"
    assert len(set(titles.values())) == len(titles)


def test_a_kept_hd_folder_stays_selectable():
    space = _skinFunctions(["Adam_1080p", "Adam_720p", "Sky_1080p"])
    assert space["GetMergedSkin"]("Adam_720p") == ""
    assert space["GetSkinsList"]()[1:] == [("Adam_1080p", "Adam_1080p"), ("Adam_720p", "Adam_720p"), ("Sky_1080p", "Sky")]


def test_skins_found():
    assert len(SKINS) > 20
