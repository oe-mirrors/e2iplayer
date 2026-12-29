# The symbols in icons/skin_default (keys, colour dots, buffering ring, PIN fields, keyboard keys): every file the code
# names is there, and each one holds only what Enigma2's SVG loader (nanosvg) can draw.
import ast
import glob
import os
import re
import xml.etree.ElementTree as ET

import pytest

BASE = "IPTVPlayer/icons/skin_default"
FILES = sorted(path.replace(os.sep, "/") for path in glob.glob(BASE + "/**/*.svg", recursive=True))
PLAYER_FILES = sorted(path.replace(os.sep, "/") for path in glob.glob("IPTVPlayer/playerskins/*/*.svg"))
SKINS = sorted(glob.glob("IPTVPlayer/skins/*/*.xml"))
SOURCES = sorted(glob.glob("IPTVPlayer/components/*.py") + glob.glob("IPTVPlayer/iptvdm/*.py"))
DRAWN = {"svg", "g", "path", "rect", "circle", "ellipse", "linearGradient", "stop"}


def _strings(path):
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    return [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)]


def test_named_files_exist():
    named = set()
    for path in SOURCES:
        for text in _strings(path):
            named.update(re.findall(r"([\w/%-]*\w)\.svg", text))
    for path in SKINS:
        with open(path, encoding="utf-8") as f:
            named.update(re.findall(r"icons/skin_default/([\w/-]+)\.svg", f.read()))
    named = {name.split("skin_default/")[-1].lstrip("/") for name in named}
    assert len(named) > 30
    # a name built with "%s" has no file of its own
    missing = {name for name in named if not any(path.endswith("/%s.svg" % name) for path in FILES)}
    assert not {name for name in missing if "%" not in name}, missing


@pytest.mark.parametrize("name", ["ok", "exit", "menu", "info", "red", "green", "yellow", "blue", "radio_button_on", "radio_button_off", "smallshadowline",
                                  "minitv_frame", "pin/PinFnSn", "pin/PinFnSy", "pin/PinFySn", "pin/PinFySy", "e2ivk/k", "e2ivk/k_m", "e2ivk/k_s", "e2ivk/k2_m",
                                  "e2ivk/k2_s", "e2ivk/k3", "e2ivk/k3_m", "e2ivk/e", "e2ivk/e_m", "e2ivk/b"] + ["buffering/buffering_%d" % n for n in range(1, 9)])
def test_names_put_together_in_the_code(name):
    assert os.path.isfile("%s/%s.svg" % (BASE, name))


@pytest.mark.parametrize("path", FILES + PLAYER_FILES)
def test_only_what_nanosvg_draws(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    assert text.startswith("<svg ")  # enigma2 finds the type by these bytes
    root = ET.fromstring(text)
    assert {element.tag.split("}")[-1] for element in root.iter()} <= DRAWN
    assert float(root.get("width")) > 0
    assert float(root.get("height")) > 0


def test_no_picture_per_resolution_left():
    left = sorted(path.replace(os.sep, "/") for tier in ("HD", "FHD", "WQHD") for path in glob.glob("IPTVPlayer/icons/%s/**/*.*" % tier, recursive=True))
    assert left == sorted("IPTVPlayer/icons/%s/%s" % (tier, name) for tier in ("HD", "FHD", "WQHD") for name in ("iptvlogo.png", "pin/lock.png"))


@pytest.mark.parametrize("skin", ["modern", "modern_small"])
def test_player_symbols_only_once(skin):
    folder = "IPTVPlayer/playerskins/" + skin
    names = {os.path.basename(path)[:-4] for path in PLAYER_FILES if os.path.basename(os.path.dirname(path)) == skin}
    assert {"playback_a_play", "playback_a_pause", "playback_a_ff", "playback_loop_on", "playback_loop_off", "playback_knob", "playback_pointer",
            "playback_ffmpeg_logo", "playback_gstreamer_logo"} <= names
    # these are read with Pillow, which knows no SVG
    assert not {"playback_banner", "infobar_poster_mask"} & names
    assert not [name for name in names if glob.glob("%s/%s*.png" % (folder, name))]
