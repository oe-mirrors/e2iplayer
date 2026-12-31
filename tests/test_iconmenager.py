# Offline test of the pictures of the main list: the download queue and the icon folder (components/iconmenager.py, the
# real module with a real thread), the cover widget (components/cover.py) and the methods of the main screen between
# them (taken out of iptvplayerwidget.py). Enigma2 and the network are stubbed.
import ast
import importlib.util
import os
import shutil
import sys
import threading
import time
import types

import pytest

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "IPTVPlayer")
BASE = "Plugins.Extensions.IPTVPlayer"


class _Setting(object):
    def __init__(self, value):
        self.value = value


def _waitFor(condition, seconds=5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.005)
    return False


class _AsyncMethod(object):
    # a plain thread, like AsyncMethod for a function without callback
    def __init__(self, fnc):
        self.fnc = fnc

    def __call__(self, *args):
        self.Thread = threading.Thread(target=self.fnc, args=args, daemon=True)
        self.Thread.start()
        return self


def _load(name, **stubs):
    for modName, attrs in stubs.items():
        fullName = modName.replace('__', '.').replace('IPTVPlayer', BASE)
        mod = types.ModuleType(fullName)
        mod.__path__ = []
        mod.__dict__.update(attrs)
        sys.modules[fullName] = mod
    fullName = "%s.components.%s" % (BASE, name)
    spec = importlib.util.spec_from_file_location(fullName, os.path.join(ROOT, "components", name + ".py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules[fullName] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def _modules():
    saved = dict(sys.modules)
    for name in ("Plugins", "Plugins.Extensions", BASE, BASE + ".components", BASE + ".libs", BASE + ".tools", BASE + ".p2p3", "Components"):
        sys.modules[name] = types.ModuleType(name)
        sys.modules[name].__path__ = []
    yield
    sys.modules.clear()
    sys.modules.update(saved)


@pytest.fixture
def icons(tmp_path):
    settings = types.SimpleNamespace(CacheDir=_Setting(str(tmp_path)), showcover=_Setting(True), deleteIcons=_Setting('3'))
    nothing = lambda *a, **k: None  # noqa: E731
    module = _load(
        "iconmenager",
        IPTVPlayer__components__asynccall={'AsyncMethod': _AsyncMethod},
        IPTVPlayer__libs__pCommon={'common': type('common', (), {'HOST': 'x'}), 'ConvertibleImageFirstBytes': list, 'ImageFileNeedsPreparing': lambda path: False,
                                   'PrepareImageFile': nothing, 'DescribeImageFile': lambda path: '', 'MatchFirstBytes': nothing},
        IPTVPlayer__libs__urlparser={'urlparser': object},
        IPTVPlayer__libs__botprotection={'remembered_user_agent': nothing},
        IPTVPlayer__tools__iptvtools={'mkdirs': lambda path: os.makedirs(path, exist_ok=True), 'FreeSpace': lambda path, size: os.path.isdir(path),
                                      'printDBG': nothing, 'printExc': nothing, 'RemoveOldDirsIcons': nothing, 'RemoveAllFilesIconsFromPath': nothing,
                                      'RemoveAllDirsIconsFromPath': nothing, 'GetIconsFilesFromDir': os.listdir, 'GetNewIconsDirName': lambda: '.new',
                                      'GetIconsDirs': lambda path: [name for name in os.listdir(path) if name.startswith('.')], 'RemoveIconsDirByPath': nothing,
                                      'MergeDicts': dict, 'GetCookieDir': nothing, 'SetBackgroundThreadExc': nothing},
        IPTVPlayer__tools__iptvtypes={'strwithmeta': str},
        IPTVPlayer__p2p3__manipulateStrings={'ensure_binary': lambda text: text.encode('utf-8')},
        Components__config={'config': types.SimpleNamespace(plugins=types.SimpleNamespace(iptvplayer=settings))})
    module.test_settings = settings
    return module


@pytest.fixture
def manager(icons):
    manager = icons.IconMenager()
    manager.WORKERS = 1   # the order of the queue; the tests of several threads set it themselves
    manager.loaded = []
    manager.answers = []
    manager.gate = threading.Event()
    manager.gate.set()

    def download_img(url, filename):
        manager.loaded.append(url)
        manager.gate.wait(5)
        if 'broken' in url:
            manager.lastError = 'HTTP 404'
            return False
        with open(os.path.join(manager.currDownloadDir, filename), 'wb') as f:
            f.write(b'picture')
        return True
    manager.download_img = download_img
    manager.setUpdateCallBack(manager.answers.append)
    yield manager
    manager.gate.set()


def _ask(manager, urls):
    # one paint of the list
    for url in urls:
        manager.addToDQueue([url])
    manager.lastAddDQ -= 1


def test_pictures_on_screen_are_loaded_first(manager):
    manager.gate.clear()
    _ask(manager, ['a0'])
    assert _waitFor(lambda: manager.loaded == ['a0'])
    _ask(manager, ['a1', 'a2', 'a3'])
    _ask(manager, ['b1', 'b2', 'a3', 'b1'])   # the user scrolled, a3 is still on screen
    manager.gate.set()
    assert _waitFor(lambda: len(manager.answers) == 6)
    assert manager.loaded == ['a0', 'b1', 'b2', 'a3', 'a1', 'a2']


def test_new_list_drops_the_waiting_pictures(manager):
    manager.gate.clear()
    _ask(manager, ['a0', 'a1', 'a2'])
    assert _waitFor(lambda: manager.loaded == ['a0'])
    manager.clearDQueue()
    _ask(manager, ['b1', 'b2'])
    manager.gate.set()
    assert _waitFor(lambda: len(manager.answers) == 3)
    assert manager.loaded == ['a0', 'b1', 'b2']


def test_picture_on_disk_is_reported_too(manager, icons):
    # asked for while the icons of the last runs were still being read
    name = icons.md5(b'http://x/1.jpg').hexdigest() + '.jpg'
    manager.addItemToAAueue(manager.currDownloadDir, name)
    _ask(manager, ['http://x/1.jpg'])
    assert _waitFor(lambda: manager.answers == ['http://x/1.jpg'])
    assert manager.loaded == []


def test_removed_icon_folder_is_made_again(manager):
    _ask(manager, ['http://x/1.jpg'])
    assert _waitFor(lambda: manager.answers == ['http://x/1.jpg'])
    path = manager.getIconPathFromAAueue('http://x/1.jpg')
    assert os.path.isfile(path)
    manager.downloadNew = False
    shutil.rmtree(manager.currDownloadDir)
    assert manager.getIconPathFromAAueue('http://x/1.jpg') == ''
    assert manager.downloadNew and os.path.isdir(manager.currDownloadDir)
    shutil.rmtree(manager.currDownloadDir)
    _ask(manager, ['http://x/1.jpg'])
    assert _waitFor(lambda: len(manager.answers) == 2)
    assert os.path.isfile(manager.getIconPathFromAAueue('http://x/1.jpg'))


def test_removed_icon_of_an_older_run_is_loaded_again(manager, icons, tmp_path):
    old = tmp_path / '.old'
    old.mkdir()
    name = icons.md5(b'http://x/1.jpg').hexdigest() + '.jpg'
    manager.addItemToAAueue(str(old), name)
    assert manager.getIconPathFromAAueue('http://x/1.jpg') == ''
    _ask(manager, ['http://x/1.jpg'])
    assert _waitFor(lambda: manager.loaded == ['http://x/1.jpg'])


###################################################
# the main screen
###################################################
METHODS = ("displayIcon", "getCoverPath", "getCoverPathOfUrl", "_setupIconMenager", "_dropIconMenager", "_clearIconQueue", "_preloadCovers")


class _List(object):
    gridMode = False

    def __init__(self):
        self.source = []
        self.forgotten = 0

    def setPosterSource(self, *args):
        self.source = args

    def forgetPending(self):
        self.forgotten += 1


class _CoverBox(object):
    def __init__(self):
        self.visible = False
        self.decoded = ''

    def show(self):
        self.visible = True

    def hide(self):
        self.visible = False

    def checkDecodeNeeded(self, path):
        return path != self.decoded


def _screen(icons, manager=None):
    with open(os.path.join(ROOT, "components", "iptvplayerwidget.py"), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    nodes = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name in METHODS]
    assert len(nodes) == len(METHODS)
    names = {"config": icons.config, "IconMenager": icons.IconMenager, "IconLogName": icons.IconLogName, "os_path": os.path, "printDBG": lambda *a: None,
             "Cover": types.SimpleNamespace(getErrorCoverPath=lambda: '/icons/X.png'), "iptvtools_mkdirs": os.makedirs, "iptvtools_FreeSpace": lambda path, size: True}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "iptvplayerwidget.py", "exec"), names)
    screen = type("Screen", (dict,), {name: names[name] for name in METHODS})()
    screen["list"], screen["cover"] = _List(), _CoverBox()
    screen._usingBuiltinSkin = True
    screen.iconMenager = manager
    screen.checkIconCallBack = screen.posterNotShown = lambda *a: None
    screen.decodeCoverTimer = types.SimpleNamespace(start=lambda *a: None)
    screen.decodeCoverTimer_interval = 100
    screen.getSelItem = lambda: types.SimpleNamespace(iconimage=screen.url)
    return screen


def test_answers_for_the_selected_row_end(icons, manager):
    # every answer of the IconMenager is shown - it must not ask for the same picture again
    screen = _screen(icons, manager)
    for screen.url in ('http://x/1.jpg', 'http://x/broken.jpg'):
        del manager.answers[:]
        screen.displayIcon()
        assert _waitFor(lambda: manager.answers)
        for _round in range(5):
            for url in list(manager.answers):
                screen.displayIcon(url)
            time.sleep(0.02)
        assert manager.answers == [screen.url]


def test_failed_picture_is_tried_again(icons, manager):
    screen = _screen(icons, manager)
    assert screen.getCoverPathOfUrl('http://x/broken.jpg') == ''
    assert _waitFor(lambda: len(manager.answers) == 1)
    assert screen.getCoverPathOfUrl('http://x/broken.jpg') == '/icons/X.png'
    assert _waitFor(lambda: not manager.queueDQ)
    time.sleep(0.05)
    assert len(manager.loaded) == 1   # not before FAILED_RETRY
    manager.FAILED_RETRY = 0
    assert screen.getCoverPathOfUrl('http://x/broken.jpg') == '/icons/X.png'
    assert _waitFor(lambda: len(manager.loaded) == 2)


def test_queue_and_grid_are_emptied_together(icons, manager):
    screen = _screen(icons, manager)
    manager.gate.clear()
    _ask(manager, ['a', 'b'])
    assert _waitFor(lambda: manager.loaded == ['a'])
    screen._clearIconQueue()
    assert manager.queueDQ == [] and screen["list"].forgotten == 1
    screen.iconMenager = None   # no thumbnails
    screen._clearIconQueue()


def test_thumbnail_settings_count_at_once(icons, tmp_path):
    screen = _screen(icons)
    icons.test_settings.showcover.value = False
    screen._setupIconMenager()
    assert screen.iconMenager is None
    icons.test_settings.showcover.value = True
    screen._setupIconMenager()
    first = screen.iconMenager
    assert first is not None and len(screen["list"].source) == 3
    screen._setupIconMenager()
    assert screen.iconMenager is first
    icons.test_settings.CacheDir.value = str(tmp_path / 'other')
    screen._setupIconMenager()
    assert screen.iconMenager is not first and first.updateFun is None
    assert screen.iconMenager.currDownloadDir.startswith(str(tmp_path / 'other'))
    icons.test_settings.showcover.value = False
    screen["cover"].show()
    screen._setupIconMenager()
    assert screen.iconMenager is None and screen["list"].source == (None,) and not screen["cover"].visible


###################################################
# the cover widget
###################################################
class _PicLoad(object):
    def __init__(self):
        self.PictureData = object()
        self.started = []

    def setPara(self, para):
        pass

    def startDecode(self, path):
        if 'bad' in path:
            return -1
        self.started.append(path)
        return 0

    def getData(self):
        return 'pixmap of ' + os.path.basename(self.started[-1])


@pytest.fixture
def cover(tmp_path):
    size = types.SimpleNamespace(width=lambda: 100, height=lambda: 150)

    class Pixmap(object):
        def __init__(self):
            self.instance = types.SimpleNamespace(size=lambda: size, setPixmap=lambda pixmap: None)
    nothing = lambda *a, **k: None  # noqa: E731
    module = _load(
        "cover",
        IPTVPlayer__components__asynccall={'AsyncMethod': _AsyncMethod},
        IPTVPlayer__tools__iptvtools={'printDBG': nothing, 'printExc': nothing, 'eConnectCallback': lambda *a: a, 'GetIconDir': lambda name: name},
        Components__Pixmap={'Pixmap': Pixmap}, Components__AVSwitch={'AVSwitch': object},
        enigma={'ePicLoad': _PicLoad, 'ePoint': tuple, 'eTimer': object, 'getDesktop': nothing},
        Tools={}, Tools__LoadPixmap={'LoadPixmap': nothing})
    cover = module.Cover()
    for name in ('a.jpg', 'bad.jpg', 'c.jpg'):
        (tmp_path / name).write_bytes(b'x')
    cover.path = lambda name: str(tmp_path / name)
    return cover


def test_pixmap_without_a_decode(cover):
    # the callback of a file that could not be decoded at all
    cover.updatePixmap(None, 'x.jpg')


def test_waiting_picture_that_can_not_be_decoded(cover):
    results = []
    assert cover.decodeCover(cover.path('a.jpg'), results.append, 'cover') is True
    assert cover.decodeCover(cover.path('bad.jpg'), results.append, 'cover') is True
    cover.decodeCallBack()
    assert [(ret['FileName'], ret['Pixmap']) for ret in results] == [(cover.path('bad.jpg'), None)]
    # a.jpg was decoded but never shown: it is not "there already"
    assert cover.decodeCover(cover.path('a.jpg'), results.append, 'cover') is True
    cover.decodeCallBack()
    assert results[-1]['Pixmap'] == 'pixmap of a.jpg'


def test_slow_picture_does_not_hold_up_the_others(manager):
    manager.WORKERS = 3
    slow = threading.Event()
    load = manager.download_img

    def download_img(url, filename):
        if url == 'slow':
            slow.wait(5)
        return load(url, filename)
    manager.download_img = download_img
    _ask(manager, ['slow', 'a1', 'a2', 'a3', 'broken'])
    assert _waitFor(lambda: sorted(manager.answers) == ['a1', 'a2', 'a3', 'broken'])
    # asked for again while it is loaded: no second download, one answer
    _ask(manager, ['slow'])
    slow.set()
    assert _waitFor(lambda: 'slow' in manager.answers and manager.numWorkers == 0)
    assert manager.loaded.count('slow') == 1 and manager.answers.count('slow') == 1
    assert manager.isIconFailed('broken') and not manager.isIconFailed('a1')
    assert not manager.loadingDQ and not manager.queueDQ


def test_threads_never_exceed_the_limit_and_keep_their_connections(manager):
    manager.WORKERS = 3
    lock, now, most, commons = threading.Lock(), [0], [0], set()

    def download_img(url, filename):
        with lock:
            now[0] += 1
            most[0] = max(most[0], now[0])
            commons.add(manager.cm)
        time.sleep(0.01)
        with lock:
            now[0] -= 1
        return True
    manager.download_img = download_img
    for part in range(3):
        _ask(manager, ['%d-%d' % (part, num) for num in range(12)])
        assert _waitFor(lambda: len(manager.answers) == 12 * (part + 1) and manager.numWorkers == 0)
    assert most[0] == 3 and len(commons) == 3 and len(manager.freeCMs) == 3


def test_pictures_with_a_shared_cookie_file_one_after_the_other(manager):
    manager.WORKERS = 3
    lock, now, most = threading.Lock(), [0], [0]

    def download_img(url, filename):
        with lock:
            now[0] += 1
            most[0] = max(most[0], now[0])
        time.sleep(0.01)
        with lock:
            now[0] -= 1
        return True
    manager.download_img = download_img
    _ask(manager, ['http://x/%d.jpg|cf' % num for num in range(6)])
    assert _waitFor(lambda: len(manager.answers) == 6)
    assert most[0] == 1


def test_preload_keeps_a_thread_free_for_the_selected_row(manager):
    manager.WORKERS = 3
    manager.gate.clear()
    manager.preload(['http://x/%d' % num for num in range(1, 5)])
    assert _waitFor(lambda: len(manager.loaded) == 2)
    # the user moves on: the picture being preloaded is not loaded twice, the others make room
    _ask(manager, ['http://x/1'])
    _ask(manager, ['http://x/4'])
    assert _waitFor(lambda: len(manager.loaded) == 3) and manager.loaded[2] == 'http://x/4'
    manager.preload(['http://x/5', 'http://x/4', 'http://x/1'])
    assert manager.queuePre == ['http://x/5']
    manager.gate.set()
    assert _waitFor(lambda: len(manager.answers) == 4 and manager.numWorkers == 0)
    assert sorted(manager.loaded) == ['http://x/1', 'http://x/2', 'http://x/4', 'http://x/5']
    assert not manager.loadingPre and not manager.loadingDQ
    # there already, failed, loaded one after the other or local: nothing to do
    manager.markIconFailed('http://x/6', 'HTTP 404')
    manager.preload(['http://x/1', 'http://x/6', 'http://x/7|cf', 'file:///x.jpg'])
    assert manager.queuePre == []


def test_new_list_drops_the_preload(manager):
    manager.WORKERS = 3
    manager.gate.clear()
    manager.preload(['http://x/%d' % num for num in range(5)])
    assert _waitFor(lambda: len(manager.loaded) == 2)
    manager.clearDQueue()
    manager.gate.set()
    assert _waitFor(lambda: manager.numWorkers == 0)
    assert len(manager.loaded) == 2


def test_preload_follows_the_direction(icons, manager):
    screen = _screen(icons, manager)
    screen.preloadStep, screen.preloadIndex, screen.PRELOAD_COVERS = 1, -1, 3
    screen.currList = [types.SimpleNamespace(iconimage='' if num == 2 else 'http://x/%d' % num) for num in range(12)]
    asked = []
    manager.preload = lambda urls: asked.append([url.rsplit('/', 1)[1] for url in urls])
    for screen.index in (0, 6, 6, 5, 11):
        screen.getSelIndex = lambda: screen.index
        screen._preloadCovers()
    assert asked == [['1', '3'], ['7', '8', '9'], ['7', '8', '9'], ['4', '3'], []]
    # another list: forwards again
    screen._clearIconQueue()
    screen.index = 4
    screen._preloadCovers()
    assert asked[-1] == ['5', '6', '7']
    screen["list"].gridMode = True
    screen._preloadCovers()
    assert len(asked) == 6
