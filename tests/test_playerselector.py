# Offline test of the group / host selection (components/playerselector.py), both variants (the native icon grid of
# openATV and the older one with paged icons) in grid and list mode: sorting, reordering and removing entries.
# Enigma2 is stubbed, the screen is made without its constructor.
import builtins
import importlib.abc
import importlib.machinery
import importlib.util
import os
import sys
import types

import pytest

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "IPTVPlayer")
BASE = "Plugins.Extensions.IPTVPlayer"
VARIANTS = [(True, False), (True, True), (False, False), (False, True)]


class _Any(object):
    # any Enigma2 object: every call and attribute works and does nothing
    def __init__(self, *args, **kwargs):
        pass

    def __getattr__(self, name):
        if name.startswith('__'):
            raise AttributeError(name)
        return _Any()

    def __call__(self, *args, **kwargs):
        return _Any()

    def __int__(self):
        return 0


class _StubModule(types.ModuleType):
    def __getattr__(self, name):
        if name.startswith('__'):
            raise AttributeError(name)
        cls = type(name, (_Any,), {})
        setattr(self, name, cls)
        return cls


class _Finder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, name, path, target=None):
        if name.split('.')[0] in ('enigma', 'Components', 'Screens', 'Tools', 'skin'):
            return importlib.machinery.ModuleSpec(name, self, is_package=True)
        return None

    def create_module(self, spec):
        module = _StubModule(spec.name)
        module.__path__ = []
        return module

    def exec_module(self, module):
        pass


class _Grid(_Any):
    # the list widget: keeps its index like eListbox, a new content reports the selection
    def __init__(self, screen, reports):
        self.screen, self.reports = screen, reports
        self.idx, self.items = 0, []

    def getSelectedIndex(self):
        return self.idx

    def updateList(self, items):
        self.items = list(items)
        self.idx = min(self.idx, max(0, len(self.items) - 1))
        if self.reports:
            self.screen.selectionChanged()

    def setCurrentIndex(self, idx):
        self.idx = idx
        self.screen.selectionChanged()


@pytest.fixture
def load(monkeypatch):
    saved = dict(sys.modules)
    finder = _Finder()
    sys.meta_path.insert(0, finder)
    loadedIcons = []

    def _load(native):
        def fake(name, **attrs):
            module = _StubModule(BASE + name)
            module.__path__ = []
            module.__dict__.update(attrs)
            sys.modules[module.__name__] = module
        for name in ('Plugins', 'Plugins.Extensions'):
            sys.modules[name] = types.ModuleType(name)
        fake('', GRIDSUPPORT=native, _=lambda text: text)
        sys.modules[BASE + '.__init__'] = sys.modules[BASE]
        for name in ('components', 'tools', 'components.iptvlcd', 'components.iptvchoicebox', 'components.skinchrome', 'components.cover', 'components.iptvlist'):
            fake('.' + name)
        fake('.tools.iptvhostgroups', IsFolderKey=lambda key: key.startswith('folder:'))
        fake('.tools.iptvtools', printDBG=lambda *a: None, printExc=lambda *a: None, GetIconDir=lambda name='': name, getHostsPath=lambda name: name, GetHostInfo=lambda key: {})
        spec = importlib.util.spec_from_file_location('playerselector_under_test', os.path.join(ROOT, 'components', 'playerselector.py'))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.LoadPixmap = lambda path, **kwargs: loadedIcons.append(path) or path
        module.loadedIcons = loadedIcons
        module._getPlayerSelectorIcon = lambda key: '%s180.png' % key
        module._setSelectionPixmap = module._getSkinSelectedColor = lambda *a: None
        return module
    monkeypatch.setattr(builtins, '_', lambda text: text, raising=False)
    yield _load
    sys.meta_path.remove(finder)
    sys.modules.clear()
    sys.modules.update(saved)


def _screen(module, keys, listMode, locked=0, groupName='selectgroup'):
    cls = type('Selector', (module.PlayerSelectorWidget,), {
        '__getitem__': lambda self, name: self.widgets.setdefault(name, _Any()), 'updateLcd': lambda self: None})
    screen = cls.__new__(cls)
    entries = [(key.title(), key) for key in keys]
    size = 135
    screen.__dict__.update(
        widgets={}, session=_Any(), listMode=listMode, simpleListMode=False, inList=entries, currList=entries, outList=[], numOfItems=len(entries), numOfLockedItems=locked,
        reorderingMode=False, reorderingItemSelected=False, moveIndex=-1, lastSelection=0, lockedEntries=[],
        pixmapList=[None if listMode else module._getPlayerSelectorIcon(key) for key in keys],
        groupName=groupName, groupObj=None, folderKey=None, lastSelectionKey=groupName, iconSize=size, IconsSize=size, numOfCol=4, numOfRow=2, currLine=0, currPage=0,
        dispX=0, dispY=0, offsetCoverX=0, offsetCoverY=0, coverWidth=size, coverHeight=size, disWidth=1, disHeight=1, markerWidth=1, markerHeight=1, pageItemStartX=0,
        pageItemStartY=0, pageItemSize=1, markerPixmap=None, markerPixmapSel=None)
    screen._listModeItems = lambda: list(screen.currList)
    screen.widgets['grid'] = _Grid(screen, listMode)
    screen.onClose = types.SimpleNamespace(remove=lambda fnc: None)
    if module.GRIDSUPPORT or listMode:
        screen.select = screen.widgets['grid'].setCurrentIndex
    else:
        screen.calcDisplayVariables()
        screen.select = screen.setIdx
    del module.loadedIcons[:]
    return screen


def _choose(screen, option):
    screen.selectMenuCallback(types.SimpleNamespace(privateData=option))


def _keys(screen):
    return [item[1] for item in screen.currList]


def _inStep(module, screen):
    return screen.listMode or screen.pixmapList == [module._getPlayerSelectorIcon(key) for key in _keys(screen)]


@pytest.mark.parametrize("native, listMode", VARIANTS)
def test_remove_while_reordering(load, native, listMode):
    module = load(native)
    screen = _screen(module, ['aa', 'bb', 'cc', 'dd'], listMode)
    screen.select(3)
    screen.changeReorderingMode()
    if native or listMode:
        assert screen.moveIndex == 3
    else:
        screen.ok_pressed()
    _choose(screen, 'DEL_ITEM')
    assert _keys(screen) == ['aa', 'bb', 'cc'] and _inStep(module, screen)
    assert not screen.reorderingMode and screen.moveIndex == -1 and not screen.reorderingItemSelected
    screen.select(1)
    assert _keys(screen) == ['aa', 'bb', 'cc']


@pytest.mark.parametrize("native, listMode", VARIANTS)
def test_sort_while_an_entry_is_moved(load, native, listMode):
    module = load(native)
    screen = _screen(module, ['dd', 'bb', 'aa', 'cc'], listMode)
    screen.select(2)
    screen.changeReorderingMode()
    if not (native or listMode):
        screen.ok_pressed()
    _choose(screen, 'SORT_NAME')
    assert _keys(screen) == ['aa', 'bb', 'cc', 'dd'] and _inStep(module, screen)
    assert not screen.reorderingMode and screen.moveIndex == -1 and not screen.reorderingItemSelected
    assert module.loadedIcons == []   # the icons are sorted with the entries
    screen.select(3)
    screen.select(0)
    assert _keys(screen) == ['aa', 'bb', 'cc', 'dd']


@pytest.mark.parametrize("listMode", [False, True])
def test_title_follows_the_entry_under_the_cursor(load, listMode):
    # the cursor stays on the first place, the entry below it changes
    module = load(True)
    screen = _screen(module, ['dd', 'bb', 'aa'], listMode)
    screen.widgets['grid'].reports = False
    title = screen.widgets['statustext'] = types.SimpleNamespace(text='Dd')
    title.setText = lambda text: setattr(title, 'text', text)
    _choose(screen, 'DEL_ITEM')
    assert title.text == 'Bb'
    _choose(screen, 'SORT_NAME')
    assert title.text == 'Aa'
    _choose(screen, 'DEL_ITEM')
    _choose(screen, 'DEL_ITEM')
    assert title.text == '' and screen.currList == []


@pytest.mark.parametrize("listMode", [False, True])
def test_all_and_configuration_stay_at_the_end(load, listMode):
    module = load(False)
    screen = _screen(module, ['world', 'german', 'arabic', 'polish', 'all', 'config'], listMode, locked=2)
    _choose(screen, 'SORT_NAME')
    assert _keys(screen) == ['arabic', 'german', 'polish', 'world', 'all', 'config']
    screen.changeReorderingMode()
    assert _keys(screen)[:4] == ['arabic', 'german', 'polish', 'world']
    screen.changeReorderingMode()
    assert _keys(screen) == ['arabic', 'german', 'polish', 'world', 'all', 'config'] and _inStep(module, screen)


def test_locked_entries_are_found_by_their_key(load):
    # an order saved by an older version can have them in the middle
    module = load(False)
    screen = _screen(module, ['all', 'arabic', 'config', 'german', 'world'], False, locked=2)
    screen.changeReorderingMode()
    assert _keys(screen) == ['arabic', 'german', 'world'] and _inStep(module, screen)
    screen.changeReorderingMode()
    assert _keys(screen) == ['arabic', 'german', 'world', 'all', 'config'] and _inStep(module, screen)


@pytest.mark.parametrize("listMode", [False, True])
def test_close_while_reordering(load, listMode):
    module = load(False)
    screen = _screen(module, ['world', 'german', 'all', 'config'], listMode, locked=2)
    screen.changeReorderingMode()
    screen._PlayerSelectorWidget__onClose()
    assert [item[1] for item in screen.outList] == ['world', 'german', 'all', 'config']


@pytest.mark.parametrize("native, listMode", VARIANTS)
def test_last_host_of_a_group_removed(load, native, listMode):
    module = load(native)
    screen = _screen(module, ['onlyhost'], listMode, groupName='userdefined')
    _choose(screen, 'DEL_ITEM')
    assert screen.currList == []
    closed = []
    screen.close = closed.append
    if not (native or listMode):
        for key in (screen.keyUp, screen.keyDown, screen.keyLeft, screen.keyRight):
            key()
        screen.ok_pressed()
        assert closed == [None]


def test_icons_of_the_shown_page_only(load):
    module = load(False)
    keys = ['host%02d' % idx for idx in range(20)]
    screen = _screen(module, keys, False, groupName='all')
    screen.pixmapList = [None] * 20
    screen.initDisplayList()
    assert len(module.loadedIcons) == 8
    screen.setIdx(8)
    screen.setIdx(0)
    assert len(module.loadedIcons) == 16 and len(set(module.loadedIcons)) == 16


@pytest.mark.parametrize('native, listMode', [(True, False), (True, True), (False, True), (False, False)])
@pytest.mark.parametrize('engineMoves', [True, False])
def test_channel_keys_turn_the_page(load, native, listMode, engineMoves):
    module = load(native)
    screen = _screen(module, ['host%02d' % idx for idx in range(20)], listMode, groupName='all')
    grid = screen.widgets['grid']
    size = types.SimpleNamespace(width=lambda: 800, height=lambda: 400)
    grid.l = types.SimpleNamespace(getItemSize=lambda: types.SimpleNamespace(height=lambda: 50))
    grid.instance = types.SimpleNamespace(
        pageUp=-8, pageDown=8, size=lambda: size, invalidate=lambda: None,
        moveSelection=lambda how: engineMoves and grid.setCurrentIndex(max(0, min(19, grid.idx + how))))
    module._gridRenderer = lambda source: grid
    seen = []
    for key in (screen.pageNext, screen.pageNext, screen.pageNext, screen.pagePrevious, screen.pagePrevious, screen.pagePrevious):
        key()
        seen.append(screen._t9GetIndex())
    assert seen == [8, 16, 19, 11, 3, 0]


def test_host_info_follows_the_file_and_the_language(load, tmp_path):
    module = load(True)
    path = tmp_path / 'hostabc.py'
    path.write_text('1')
    module.getHostsPath = lambda name: str(tmp_path / name)
    reads = []
    module.GetHostInfo = lambda key: reads.append(key) or {'modified': path.read_text()}
    assert module._getHostInfoText('abc') == 'Host: abc, Last Modified: 1'
    assert module._getHostInfoText('abc') == 'Host: abc, Last Modified: 1' and len(reads) == 1
    module._ = lambda text: text.replace('Last Modified', 'Zuletzt')
    assert module._getHostInfoText('abc') == 'Host: abc, Zuletzt: 1' and len(reads) == 1
    path.write_text('22')
    assert module._getHostInfoText('abc') == 'Host: abc, Zuletzt: 22'
    assert module._getHostInfoText('folder:1') == ''
