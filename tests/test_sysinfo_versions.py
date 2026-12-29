# Offline test of gstreamerVersion (components/iptvplayerinfoview.py): the GStreamer release of the System page, told by
# the file name of the library. The module needs Enigma2, so the function is taken from the source.
import ast
import os
import re

SOURCE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "IPTVPlayer", "components", "iptvplayerinfoview.py")


def _function():
    with open(SOURCE, encoding="utf-8") as f:
        nodes = [node for node in ast.parse(f.read()).body if getattr(node, "name", "") == "gstreamerVersion"]
    ns = {"re": re}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "iptvplayerinfoview.py", "exec"), ns)
    return ns["gstreamerVersion"]


def test_gstreamer_version_by_library_name():
    version = _function()
    assert version(["libgstreamer-1.0.so.0", "libgstreamer-1.0.so.0.603.0"]) == "1.6.3"
    assert version(["libgstreamer-1.0.so.0.1402.0"]) == "1.14.2"
    assert version(["libgstreamer-1.0.so.0.2808.0"]) == "1.28.8"
    assert version(["libgstreamer-0.10.so.0.30.0"]) == "0.10"
    assert version([]) == ""
