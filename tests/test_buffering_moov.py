# Buffering an MP4 file with its index (moov) at the end: the buffering screen (iptvdm/iptvbuffui.py) downloads the
# index separately. The module needs Enigma2, so the methods are taken from the source and run on a stand-in screen.
import ast
import os
import struct
from types import SimpleNamespace

import pytest

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "IPTVPlayer", "iptvdm", "iptvbuffui.py")
MB = 1024 * 1024
GB = 1024 * MB


def _readUint32(data, le=True):
    return struct.unpack("<I" if le else ">I", data)[0]


class Widget(object):
    text = value = None

    def setText(self, text):
        self.text = text

    def nextFrame(self):
        pass


class Widgets(dict):
    def __missing__(self, name):
        self[name] = Widget()
        return self[name]


class Downloader(object):
    # the film (wget), or the separate download of the index
    started = []

    def __init__(self, localSize=0, remoteSize=0):
        self.localSize, self.remoteSize = localSize, remoteSize
        self.getLocalFileSize = lambda *a: self.localSize
        self.getPlayableFileSize = lambda: self.localSize
        self.getRemoteFileSize = lambda: self.remoteSize

    def start(self, url, path, params):
        self.started.append(params['start_pos'])

    def getStatus(self):
        return 'DOWNLOADING'

    def getName(self):
        return 'wget'

    def getMimeType(self):
        return 'video/mp4'

    def getDownloadSpeed(self):
        return 1000

    def hasDurationInfo(self):
        return False

    def updateStatistic(self):
        pass


@pytest.fixture
def buffering(tmp_path):
    with open(SRC, encoding="utf-8") as f:
        cls = next(n for n in ast.parse(f.read()).body if isinstance(n, ast.ClassDef) and n.name == "E2iPlayerBufferingWidget")
    init = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "__init__")
    # the MP4 values and states as __init__ sets them
    init.body = [n for n in init.body if isinstance(n, ast.Assign) and any(word in ast.unparse(n.targets[0]) for word in ("MOOV", "moov", "clouldBeMP4"))]
    init.args = ast.parse("def f(self, pathForBuffering): pass").body[0].args
    cls.body = [init] + [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in ("updateDisplay", "_locateMOOVAtom", "_startDownloader")]
    cls.bases = [ast.Name(id="Widgets", ctx=ast.Load())]
    sts = SimpleNamespace(DOWNLOADING='DOWNLOADING', DOWNLOADED='DOWNLOADED', INTERRUPTED='INTERRUPTED', POSTPROCESSING='PP', WAITING='W')
    ns = {"Widgets": Widgets, "ReadUint32": _readUint32, "printDBG": lambda *a: None, "_": lambda t: t, "formatBytes": lambda *a: '1 MB',
          "enum": lambda **kw: SimpleNamespace(**kw), "DownloaderCreator": lambda url: Downloader(),
          "DMHelper": SimpleNamespace(STS=sts, getDownloaderParamFromUrl=lambda url: (url, {}))}

    def raiseIt(*args):
        raise
    ns["printExc"] = raiseIt
    exec(compile(ast.fix_missing_locations(ast.Module(body=[cls], type_ignores=[])), SRC, "exec"), ns)

    def make(header, remoteSize, player='exteplayer'):
        path = tmp_path / "buffer.flv"
        path.write_bytes(header + b"\0" * (20000 - len(header)))
        Downloader.started = []
        screen = ns["E2iPlayerBufferingWidget"](str(tmp_path))
        screen.filePath, screen.url, screen.displayTitle, screen.activMoviePlayer = str(path), "https://x.y/film.mp4", "Film", player
        screen.inMoviePlayer, screen.mainTimerEnabled, screen.canRunMoviePlayer = False, True, True
        screen.requestedBuffSize, screen.lastSize = 5000, 0
        screen.updateRecButton = screen.updateOKButton = lambda: None
        screen.downloader = Downloader(20000, remoteSize)
        screen.played = []
        screen.runMovePlayer = lambda: screen.played.append(True)
        screen.updateDisplay()
        return screen
    return make


def _atom(name, size, large=False):
    return struct.pack(">I4sQ", 1, name, size) if large else struct.pack(">I4s", size, name)


FTYP = _atom(b"ftyp", 24) + b"isom" + b"\0" * 12
WHOLE_FILE = "Whole file must be downloaded to start playback!"


def test_index_at_the_end(buffering):
    screen = buffering(FTYP + _atom(b"free", 8) + _atom(b"mdat", 700 * MB), 704 * MB)
    assert Downloader.started == [24 + 8 + 700 * MB]
    assert screen.moovAtomSize == 4 * MB - 32 and not screen.played


def test_index_at_the_end_of_a_file_over_4_gb(buffering):
    screen = buffering(FTYP + _atom(b"mdat", 5 * GB, large=True), 5 * GB + 6 * MB)
    assert Downloader.started == [24 + 5 * GB]
    assert screen.moovAtomSize == 6 * MB - 24 and screen["addinfo"].text.startswith("Please wait")


@pytest.mark.parametrize("header,remote", [
    (FTYP + _atom(b"mdat", 0), 700 * MB),        # up to the end of the file
    (FTYP + _atom(b"mdat", 1 * MB), 700 * MB),   # more media data behind it
])
def test_no_index_to_load_separately(buffering, header, remote):
    screen = buffering(header, remote)
    assert Downloader.started == [] and screen["addinfo"].text == WHOLE_FILE and not screen.played
    screen.updateDisplay()
    assert Downloader.started == [] and not screen.played


def test_index_at_the_beginning(buffering):
    screen = buffering(FTYP + _atom(b"moov", 4000), 700 * MB)
    assert screen.isMOOVAtomAtTheBeginning and Downloader.started == [] and screen.played


def test_other_player(buffering):
    screen = buffering(FTYP + _atom(b"mdat", 700 * MB), 704 * MB, 'extgstplayer')
    assert Downloader.started == [] and screen["addinfo"].text == WHOLE_FILE + "\nYou can use external eplayer to start playback faster."


def test_closed_while_the_tool_is_checked(buffering):
    screen = buffering(FTYP + _atom(b"moov", 4000), 700 * MB)
    screen.downloader = None
    screen._startDownloader(True, '')
    screen._startDownloader(False, 'reason')
