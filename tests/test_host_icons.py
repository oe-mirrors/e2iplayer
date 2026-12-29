# Host and group icons: one file each (180x180), the grid modes of every "Service icon size"
import ast
import glob
import os
import struct
import xml.etree.ElementTree as ET

import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "IPTVPlayer")
ICONS = os.path.join(ROOT, "icons", "PlayerSelector")
SIZES = (100, 120, 135, 160, 180)


def _source(name):
    with open(os.path.join(ROOT, "components", name), encoding="utf-8") as f:
        return f.read()


def test_one_file_per_icon():
    files = glob.glob(os.path.join(ICONS, "*.png")) + glob.glob(os.path.join(ICONS, "groups", "*.png"))
    assert len(files) > 300
    assert [path for path in files if not path.endswith("180.png")] == []


def test_icon_format():
    # 8 bit RGBA, or 8 bit palette with tRNS: older images draw nothing else
    wrong = []
    for path in glob.glob(os.path.join(ICONS, "**", "*180.png"), recursive=True):
        with open(path, "rb") as f:
            data = f.read()
        width, height, depth, kind = struct.unpack(">IIBB", data[16:26])
        if (width, height, depth) != (180, 180, 8) or not (kind == 6 or (kind == 3 and b"tRNS" in data)):
            wrong.append((os.path.basename(path), width, height, depth, kind))
    assert wrong == []


def test_grid_mode_of_every_size():
    tree = ast.parse(_source("playerselector.py"))
    text = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "_GRID_TEMPLATES")
    template = ET.fromstring(text).find("template")
    fonts = template.get("fonts").split(",")
    modes = {mode.get("name"): mode for mode in template}
    assert sorted(modes) == sorted(["default"] + [str(size) for size in SIZES[1:]])
    for size in SIZES:
        mode = modes["default" if size == 100 else str(size)]
        assert mode.get("itemHeight") == mode.get("itemWidth") == str(size + 45)
        assert mode.find("pixmap").get("size") == "%d,%d" % (size, size)
        for label in mode.findall("text"):
            assert int(label.get("font")) < len(fonts)
            x, y, w, h = [int(v) for v in (label.get("position") + "," + label.get("size")).split(",")]
            assert x + w <= 22 + size
            assert y + h <= 24 + size


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("name", ["marker", "markerSel"])
def test_frame_of_every_size(name, size):
    with open(os.path.join(ICONS, "marker", "%s%d.png" % (name, size + 45)), "rb") as f:
        assert struct.unpack(">II", f.read(24)[16:]) == (size + 45, size + 45)
