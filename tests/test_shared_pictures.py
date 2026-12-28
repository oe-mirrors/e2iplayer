# Pictures several skins have in common are stored once: playerskins/_shared (and the BASE_THEMES of the player),
# icons/list_skins for the list skins.
import ast
import collections
import glob
import hashlib
import os

import pytest

PLAYER = "IPTVPlayer/playerskins"
THEMES = sorted(os.path.basename(os.path.dirname(path)) for path in glob.glob(PLAYER + "/*/playerskin.xml"))
NAMES = ["playback_a_ff", "playback_a_pause", "playback_a_play", "playback_banner", "playback_buff_progress", "playback_cbuff_progress",
         "playback_ffmpeg_logo", "playback_gstreamer_logo", "playback_loop_off", "playback_loop_on", "playback_pointer", "playback_progress", "sub_synchro"]


def _base_themes():
    with open("IPTVPlayer/components/iptvextmovieplayer.py", encoding="utf-8") as f:
        tree = ast.parse(f.read())
    return next(ast.literal_eval(node.value) for node in ast.walk(tree) if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "BASE_THEMES")


BASE_THEMES = _base_themes()


def _find(theme, name):
    # the order of _symbolFile() in components/iptvextmovieplayer.py
    paths = ["%s/%s/%s" % (PLAYER, theme, name + ext) for ext in (".svg", ".png")]
    paths += ["%s/%s/%s.png" % (PLAYER, BASE_THEMES.get(theme, theme), name), "%s/_shared/%s.png" % (PLAYER, name)]
    return next((path for path in paths if os.path.isfile(path)), None)


def test_base_themes_exist():
    assert set(BASE_THEMES) | set(BASE_THEMES.values()) <= set(THEMES)


@pytest.mark.parametrize("theme", THEMES)
def test_every_picture_is_found(theme):
    assert not [name for name in NAMES if not _find(theme, name)]


def _doubles(pattern):
    found = collections.defaultdict(list)
    for path in glob.glob(pattern, recursive=True):
        with open(path, "rb") as f:
            found[(os.path.basename(path), hashlib.md5(f.read()).hexdigest())].append(path)
    return [paths for paths in found.values() if len(paths) > 1]


def test_no_picture_twice():
    # cobalt keeps its progress bar (the same as in "default"): its base theme has another one
    doubles = [sorted(os.path.basename(os.path.dirname(path)) for path in paths) for paths in _doubles(PLAYER + "/*/*.png")]
    assert doubles == [["cobalt", "default"]]
    assert _doubles("IPTVPlayer/skins/*/icons/*.png") == []
