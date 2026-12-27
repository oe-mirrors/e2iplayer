# The list skins in IPTVPlayer/skins/*/playlist.xml: readable, every widget the list screen writes to is there,
# their pictures exist, and nothing fixed lies where the poster grid grows to (_growGridIntoConsole in
# components/iptvplayerwidget.py moves the "separator" line along).
import glob
import os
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


def test_skins_found():
    assert len(SKINS) > 20
