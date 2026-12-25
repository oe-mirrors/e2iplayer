# The video options of the player: /proc/stb/video/policy (4:3 pictures) and policy2 (16:9) are two files, each with its
# own value, and the setup / player menu name them as Enigma2 does. The modules need Enigma2, so the parts are taken
# from the source.
import ast
import os
import re

COMPONENTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "IPTVPlayer", "components")


def _source(name):
    with open(os.path.join(COMPONENTS, name), encoding="utf-8") as f:
        return f.read()


def _player(written):
    src = _source("iptvextmovieplayer.py")
    cls = next(n for n in ast.parse(src).body if isinstance(n, ast.ClassDef) and n.name == "IPTVExtMoviePlayer")
    init = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "__init__")
    setters = next(n for n in init.body if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == "self.videoOptSetters")
    apply = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "applyVideoOptions")
    init.body, init.args = [setters], ast.parse("def f(self): pass").body[0].args
    cls.body, cls.bases = [init, apply], []
    ns = {"printDBG": lambda *a: None, "SetE2VideoAspect": lambda val: written.append(("aspect", val)),
          "SetE2VideoPolicy": lambda val, num='': written.append(("policy" + num, val))}
    exec(compile(ast.Module(body=[cls], type_ignores=[]), "iptvextmovieplayer.py", "exec"), ns)
    return ns["IPTVExtMoviePlayer"]()


def test_each_policy_goes_into_its_own_file():
    written = []
    _player(written).applyVideoOptions({"aspect": "16:9", "policy": "panscan", "policy2": "letterbox"})
    assert written == [("aspect", "16:9"), ("policy", "panscan"), ("policy2", "letterbox")]


def test_box_without_policy2():
    written = []
    _player(written).applyVideoOptions({"aspect": None, "policy": "panscan", "policy2": None})
    assert written == [("policy", "panscan")]


def test_labels_name_the_right_policy():
    menu = _source("iptvextmovieplayer.py")
    assert "{'title': _('Video policy for 4:3'), 'name': 'policy'}" in menu
    assert "{'title': _('Video policy'), 'name': 'policy2'}" in menu
    setup = _source("configextmovieplayer.py")
    labels = dict((option, label) for label, option in re.findall(r'_\("Default video policy for ([0-9:]+)"\), config\.plugins\.iptvplayer\.(\w+)\)', setup))
    assert labels == {"extplayer_policy": "4:3", "extplayer_policy2": "16:9"}
