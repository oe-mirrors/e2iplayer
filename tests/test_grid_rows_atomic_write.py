# Offline test of two helpers taken from the sources (they need Enigma2 to import):
# - playerselector: "Number of rows/columns" in the native icon grid - the widget cut to that many cells, cells
#   cut to what fits at the cell size of "Service icon size" (never scaled), the MiniTV area narrower
# - iptvtools.AtomicWriteText: the whole text or nothing, no temporary file left
import ast
import io
import os
import threading
import xml.dom.minidom

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "IPTVPlayer")


def _functions(relPath, names, ns):
    src = open(os.path.join(ROOT, relPath), encoding="utf-8").read()
    body = [n for n in ast.parse(src).body if (isinstance(n, ast.FunctionDef) and n.name in names)
            or (isinstance(n, ast.Assign) and any(getattr(t, "id", "") in ("_GRID_SPACING", "_PLAYER_SELECTOR_GRID_GEOM", "_PLAYER_SELECTOR_MINITV", "_GRID_TEMPLATES") for t in n.targets))]
    exec(compile(ast.fix_missing_locations(ast.Module(body=body, type_ignores=[])), relPath, "exec"), ns)
    return ns


class _Value(object):
    def __init__(self, value):
        self.value = value


class _Cfg(object):
    pass


class _SkinChrome(object):
    @staticmethod
    def miniTvSize(scale):
        return (int(400 * scale), int(225 * scale))


def _grid(rows, cols):
    cfg = _Cfg()
    cfg.plugins = _Cfg()
    cfg.plugins.iptvplayer = _Cfg()
    cfg.plugins.iptvplayer.numOfRow = _Value(str(rows))
    cfg.plugins.iptvplayer.numOfCol = _Value(str(cols))
    return _functions("components/playerselector.py",
                      ("_gridRowsCols", "_gridNaturalCell", "_gridLayout", "_gridGeom", "_miniTvGridWidth", "_gridModeWidget"),
                      {"config": cfg, "skinchrome": _SkinChrome})


def _cells(position, size, cell):
    w, h = [int(v) for v in size.split(",")]
    return w // (cell + 20), h // (cell + 20)


def test_auto_keeps_the_skin_geometry():
    ns = _grid(0, 0)
    assert ns["_gridLayout"]("FHD", False, 135) == ("30,150", "1470,660")


def test_count_that_fits_is_shown_centred():
    ns = _grid(2, 4)
    position, size = ns["_gridLayout"]("FHD", False, 135)
    assert _cells(position, size, 180) == (4, 2)  # the "135" mode, 180 px cells
    assert position == "%d,150" % (30 + (1470 - 820) // 2)


def test_more_than_fits_is_cut_never_scaled():
    ns = _grid(5, 10)
    for iconSize, cell, fits in ((135, 180, (7, 3)), (120, 165, (7, 3)), (100, 145, (8, 4))):
        position, size = ns["_gridLayout"]("FHD", False, iconSize)
        assert _cells(position, size, cell) == fits
    widget = ns["_gridModeWidget"]("FHD", False, 135)
    xml.dom.minidom.parseString(widget)
    assert 'name="custom"' not in widget  # the IconsSize modes only


def test_minitv_narrows_the_area():
    ns = _grid(0, 8)
    position, size = ns["_gridLayout"]("FHD", True, 135)
    assert int(size.split(",")[0]) <= ns["_miniTvGridWidth"]("FHD")
    assert _cells(position, size, 180)[0] == (ns["_miniTvGridWidth"]("FHD") - 20) // 200


def _atomic(osModule=os, name="AtomicWriteText"):
    src = open(os.path.join(ROOT, "tools", "iptvtools.py"), encoding="utf-8").read()
    body = [n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name in ("AtomicWriteBytes", "AtomicWriteText")]
    ns = {"os": osModule, "io": io, "threading": threading}
    exec(compile(ast.fix_missing_locations(ast.Module(body=body, type_ignores=[])), "iptvtools.py", "exec"), ns)
    return ns[name]


class _NoReplaceOs(object):
    # a share that cannot rename onto an existing file (some CIFS mounts)
    def __getattr__(self, name):
        return getattr(os, name)

    @staticmethod
    def replace(src, dst):
        if os.path.exists(dst):
            raise OSError(17, "File exists")
        os.rename(src, dst)


def test_atomic_write_bytes_on_a_share_without_replace(tmp_path):
    write = _atomic(_NoReplaceOs(), "AtomicWriteBytes")
    path = tmp_path / "Film.de.srt"
    path.write_bytes(b"alt")
    write(str(path), b"1\n00:00:01,000 --> 00:00:02,000\nHallo\n")
    assert path.read_bytes().endswith(b"Hallo\n")
    assert os.listdir(str(tmp_path)) == ["Film.de.srt"]


def test_atomic_write_replaces_the_whole_file(tmp_path):
    write = _atomic()
    path = tmp_path / "iptv_groups.json"
    path.write_text("old", encoding="utf-8")
    write(str(path), "neu ä\n")
    assert path.read_bytes() == "neu ä\n".encode("utf-8")
    assert os.listdir(str(tmp_path)) == ["iptv_groups.json"]


def test_atomic_write_error_keeps_the_old_file(tmp_path):
    write = _atomic()
    path = tmp_path / "search_history"
    path.write_text("alt", encoding="utf-8")
    try:
        write(str(path), "\udcff", "utf-8", "strict")  # cannot be encoded
        raise AssertionError("no error")
    except UnicodeEncodeError:
        pass
    assert path.read_text(encoding="utf-8") == "alt"
    assert os.listdir(str(tmp_path)) == ["search_history"]
