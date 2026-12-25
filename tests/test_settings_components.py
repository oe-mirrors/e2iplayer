# Offline tests for the settings, subtitle, article, folder browser, search history and favourites screens. The
# E2iPlayer modules are the real ones, everything of Enigma2 is a stub that accepts any call: the screens are created
# without their constructor and get only the widgets the tested method uses.
import functools
import importlib.abc
import importlib.machinery
import importlib.util
import os
import re
import sys
import types
import urllib.parse
from unittest.mock import MagicMock

import pytest

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "IPTVPlayer")
PKG = "Plugins.Extensions.IPTVPlayer"
COMP = PKG + ".components."
TOOLS = PKG + ".tools."


class _StubMeta(type):
    def __getattr__(cls, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return MagicMock()


class _Stub(metaclass=_StubMeta):
    def __init__(self, *args, **kwargs):
        pass


class _StubModule(types.ModuleType):
    __path__ = []

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        if name == "_":
            return lambda text: text
        value = type(name, (_Stub,), {})
        setattr(self, name, value)
        return value


class _Finder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """The modules named in real come from the plugin folder, all others of Enigma2 and the plugin are stubs."""
    STUBBED = ("Plugins", "enigma", "Screens", "Components", "Tools", "skin", "keymapparser", "twisted", "NavigationInstance")

    def __init__(self, real):
        self.real = real

    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] not in self.STUBBED:
            return None
        if name in self.real:
            fileName = os.path.join(ROOT, *name[len(PKG) + 1:].split(".")) + ".py"
            return importlib.util.spec_from_file_location(name, fileName)
        return importlib.machinery.ModuleSpec(name, self, is_package=True)

    def create_module(self, spec):
        mod = _StubModule(spec.name)
        if spec.name == COMP + "iptvplayerinit":
            mod.TranslateTXT = lambda text: text
            mod.GetIPTVPlayerLastHostError = lambda: ''
        elif spec.name == TOOLS + "iptvtools":
            mod.printDBG = mod.printExc = lambda *args, **kwargs: None
        elif spec.name == PKG + ".p2p3.manipulateStrings":
            mod.ensure_str = mod.strDecode = lambda text, *a: text.decode('utf-8', 'ignore') if isinstance(text, bytes) else text
            mod.ensure_binary = lambda text, *a: text.encode('utf-8') if isinstance(text, str) else text
        return mod

    def exec_module(self, module):
        pass


@pytest.fixture
def load():
    saved, finders = dict(sys.modules), []

    def _load(name, *real):
        finder = _Finder((name,) + real)
        finders.append(finder)
        sys.meta_path.insert(0, finder)
        return importlib.import_module(name)
    yield _load
    for finder in finders:
        sys.meta_path.remove(finder)
    sys.modules.clear()
    sys.modules.update(saved)


class _Widgets(object):
    """self["name"] of a screen"""

    def __getitem__(self, name):
        return self.widgets.setdefault(name, MagicMock())

    def __contains__(self, name):
        return name in self.widgets


def _screen(cls, **attrs):
    # an instance without constructor, its base classes are stubs
    screen = object.__new__(type(cls.__name__, (_Widgets, cls), {}))
    screen.widgets, screen.session = {}, MagicMock()
    screen.__dict__.update(attrs)
    return screen


# ---------------------------------------------------------------- user data in the cache folder, config folder

@pytest.fixture
def tools(load, tmp_path):
    mod = load(TOOLS + "iptvtools")
    mod.printDBG = mod.printExc = lambda *args, **kwargs: None
    mod.AddPopup = MagicMock()
    return mod


def _touch(path):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with open(str(path), 'w') as f:
        f.write('x')


def test_emptying_the_cache_keeps_user_data_in_use(tools, tmp_path):
    for name in ('IPTVFavourites/a.fav', 'IPTVFavourites/IPTVWatched/ted/.1.iptvhash', 'sub/used/x', 'sub/other/y', 'icons/1.jpg', 'top.txt'):
        _touch(tmp_path / name)
    tools.RemoveDirContents(str(tmp_path), (str(tmp_path / 'IPTVFavourites'), str(tmp_path / 'sub' / 'used')))
    left = sorted(os.path.relpath(os.path.join(root, f), str(tmp_path)).replace(os.sep, '/') for root, _dirs, files in os.walk(str(tmp_path)) for f in files)
    assert left == ['IPTVFavourites/IPTVWatched/ted/.1.iptvhash', 'IPTVFavourites/a.fav', 'sub/used/x']
    assert not (tmp_path / 'sub' / 'other').exists() and not (tmp_path / 'icons').exists()


def test_emptying_a_folder_without_user_data_removes_all(tools, tmp_path):
    _touch(tmp_path / 'icons' / '1.jpg')
    tools.RemoveDirContents(str(tmp_path))
    assert os.listdir(str(tmp_path)) == []


def test_config_folder_warning_only_for_a_missing_drive(tools):
    present = {'/media/usb/e2i': True}
    tools.IsRealStoragePresent = lambda path: present.get(path, False)
    tools.IsSameOrSubDir = lambda path, parent: (path + '/').startswith(parent)
    assert tools.GetConfigDirStorageWarning('/etc/enigma2/iptvplayer') == ''
    assert tools.GetConfigDirStorageWarning('/media/usb/e2i') == ''
    assert '/media/hdd/e2i' in tools.GetConfigDirStorageWarning('/media/hdd/e2i')


def test_last_pattern_remembers_the_file(tools, tmp_path):
    tools.GetSearchHistoryDir = lambda name='': str(tmp_path / name)
    helper = tools.CSearchHistoryHelper
    assert helper.lastPattern is None
    assert helper.saveLastPattern('abc')
    assert helper.lastPattern == 'abc'
    (tmp_path / 'pattern').write_text('def')
    assert helper.loadLastPattern() == (True, 'def') and helper.lastPattern == 'def'
    (tmp_path / 'pattern').unlink()
    assert helper.loadLastPattern()[0] is False and helper.lastPattern is None


# ---------------------------------------------------------------- logins masked in the debug log

@pytest.fixture
def secrets(tools):
    clock = {'now': 1000.0}
    tools.monotonic = lambda: clock['now']
    tools.urllib_quote = urllib.parse.quote
    settings = {'xtream_password': types.SimpleNamespace(value='in/Settings')}
    tools.config = types.SimpleNamespace(plugins=types.SimpleNamespace(iptvplayer=types.SimpleNamespace(content=types.SimpleNamespace(items=settings))))
    return tools, clock


def test_registered_values_are_masked_as_whole_words(secrets):
    tools, _clock = secrets
    assert tools.maskLogSecrets('nothing abc') == 'nothing abc'
    tools.registerLogSecret('us@er', None, '', 'ab', b'Pass')
    assert tools.maskLogSecrets('/live/us%40er/pass/1 us@er PASS passport ab') == '/live/***/***/1 *** *** passport ab'
    tools.registerLogSecret('later')
    assert tools.maskLogSecrets('later Pass') == '*** ***'


def test_pattern_is_built_only_for_new_values(secrets):
    tools, _clock = secrets
    compiled = []
    tools.re = types.SimpleNamespace(escape=re.escape, compile=lambda pattern: compiled.append(pattern) or re.compile(pattern))
    for idx in range(50):
        tools.registerLogSecret('login%d' % idx)
    assert compiled == []
    assert tools.maskLogSecrets('login7') == '***'
    for idx in range(50):
        tools.registerLogSecret('login%d' % idx, 'LOGIN%d' % idx)
        assert tools.maskLogSecrets('login%d' % idx) == '***'
    assert len(compiled) == 1


def test_old_tokens_are_forgotten_but_no_login_in_use(secrets):
    tools, clock = secrets
    day = tools.LOG_SECRETS_KEEP_SECONDS
    tools.registerLogSecret('in/Settings', 'registeredAgain', 'foundInLines', 'oldToken')
    for step in range(3):
        clock['now'] += day * 0.6
        tools.registerLogSecret('registeredAgain')
        assert tools.maskLogSecrets('x foundInLines') == 'x ***'
    for idx in range(tools.LOG_SECRETS_MAX):
        tools.registerLogSecret('token%d' % idx)
    line = ' '.join(['in%2FSettings', 'in/Settings', 'registeredAgain', 'foundInLines'] + ['token%d' % idx for idx in range(tools.LOG_SECRETS_MAX)])
    assert set(tools.maskLogSecrets(line).split()) == {'***'}
    assert tools.maskLogSecrets('oldToken') == 'oldToken'
    # the number stays limited when the tokens of the days before are no longer used
    for _round in range(5):
        clock['now'] += day * 2
        for idx in range(tools.LOG_SECRETS_MAX):
            tools.registerLogSecret('round%d-%d' % (_round, idx))
        assert len(tools._g_log_secrets) <= tools.LOG_SECRETS_MAX + 1


def test_long_account_list_stays_masked(secrets):
    tools, _clock = secrets
    names = ['account%d' % idx for idx in range(tools.LOG_SECRETS_MAX * 3)]
    for name in names:
        tools.registerLogSecret(name)
    assert set(tools.maskLogSecrets(' '.join(names)).split()) == {'***'}


# ---------------------------------------------------------------- host groups

def test_several_hosts_can_be_added_to_a_group(load):
    groups = object.__new__(load(TOOLS + "iptvhostgroups").IPTVHostsGroups)
    groups.ADDED_HOSTS, groups.lastError = {}, ''
    groups.getHostsList = lambda name: ['ted']
    assert groups.addHostToGroup('sport', 'youtube') is True
    assert groups.ADDED_HOSTS == {'sport': ['youtube']}
    assert groups.addHostToGroup('sport', 'youtube') is False and groups.lastError
    assert groups.addHostToGroup("sport", "arte") is True
    assert groups.ADDED_HOSTS == {"sport": ["youtube", "arte"]}


# ---------------------------------------------------------------- settings screens

class _Item(object):
    def __init__(self, value):
        self.value = self.saved = value

    def isChanged(self):
        return self.value != self.saved

    def save(self):
        self.saved = self.value

    def cancel(self):
        self.value = self.saved


@pytest.fixture
def base(load):
    return load(COMP + "configbase")


def _configScreen(base, rows):
    screen = _screen(base.ConfigBaseWidget, list=rows, _hiddenChanges={})
    screen.widgets['config'] = types.SimpleNamespace(list=[], setList=lambda rows: None)
    screen.runSetup()
    return screen


@pytest.mark.parametrize('operation, value', (('save', 'new'), ('cancel', 'old')))
def test_changes_of_rows_that_left_the_list_are_saved_or_cancelled(base, operation, value):
    parent, sub = _Item(True), _Item('old')
    screen = _configScreen(base, [('parent', parent), ('sub', sub), ('----',)])
    sub.value = 'new'
    parent.value = False
    screen.list = [('parent', parent)]
    screen.runSetup()
    screen.saveOrCancel(operation)
    assert (sub.value, sub.isChanged()) == (value, False)
    assert screen.isChanged() is False


def test_change_only_in_a_row_that_left_the_list_counts(base):
    parent, sub = _Item(True), _Item('old')
    screen = _configScreen(base, [('parent', parent), ('sub', sub)])
    sub.value = 'new'
    screen.list = [('parent', parent)]
    screen.runSetup()
    assert screen.isChanged() is True
    sub.value = 'old'
    assert screen.isChanged() is False


def test_defaults_key_only_with_an_own_method(base):
    class WithDefaults(base.ConfigBaseWidget):
        def keyDefaults(self):
            pass
    assert _screen(base.ConfigBaseWidget)._hasDefaults() is False
    assert _screen(type('Other', (base.ConfigBaseWidget,), {}))._hasDefaults() is False
    assert _screen(WithDefaults)._hasDefaults() is True


def test_ok_hint_only_for_a_switched_on_host(load):
    mod = load(COMP + "confighost", COMP + "configbase")
    enabled = {'ted': True, 'vod': False}
    mod.IsHostEnabled = lambda name, switchOnly=False: enabled[name]
    screen = _screen(mod.ConfigHostsMenu, hostsConfigsAvailableList=[True, True], listOfHostsNames=['ted', 'vod'])
    screen['config'].getCurrentIndex.return_value = 0
    assert screen.isOkActive()
    screen['config'].getCurrentIndex.return_value = 1
    assert not screen.isOkActive()


@pytest.fixture
def menu(load):
    mod = load(COMP + "iptvconfigmenu", COMP + "configbase")
    cp = types.SimpleNamespace(**{name: _Item(False) for name in (
        'IPTVWebIterface', 'showinPluginBrowser', 'showinextensions', 'showinMainMenu', 'showinSystemMenu', 'plugin_autostart',
        'plugin_autostart_method', 'force_legacy_grid', 'disable_live', 'pluginProtectedByPin', 'skin', 'skinforceinternal',
        'skinforceallinternal', 'allow_external_resolve', 'configMenuView', 'torrserver_enabled', 'other')})
    cp.hostsListType = _Item('G')
    mod.config = types.SimpleNamespace(plugins=types.SimpleNamespace(iptvplayer=cp))
    return mod, cp


@pytest.mark.parametrize('option, text', (('IPTVWebIterface', 'GUI restart'), ('force_legacy_grid', 'GUI restart'), ('skin', 'closed and opened'),
                                          ('pluginProtectedByPin', 'closed and opened'), ('disable_live', 'closed and opened'), ('other', '')))
def test_message_after_save(menu, option, text):
    mod, cp = menu
    screen = _screen(mod.ConfigMenu)
    screen.restartOptionsValues = screen._getOptionsValues(mod.RESTART_OPTIONS)
    screen.reopenOptionsValues = screen._getOptionsValues(mod.REOPEN_OPTIONS)
    getattr(cp, option).value = True
    message = screen.getMessageAfterSave()
    assert text in message and bool(text) == bool(message)


def test_external_resolver_is_confirmed_with_any_key(menu):
    mod, cp = menu
    screen = _screen(mod.ConfigMenu)
    row = ('Allow external link-decryption service', cp.allow_external_resolve)
    screen['config'].getCurrent.return_value = row
    screen._categoryView, screen._section = False, None
    screen.getSubOptionsList = lambda: []
    screen.changeSubOptions()
    assert not screen.session.openWithCallback.called
    cp.allow_external_resolve.value = True  # PLAY/PAUSE, LEFT/RIGHT and the choice list all end in changedEntry()
    screen.changeSubOptions()
    assert screen.session.openWithCallback.called


# ---------------------------------------------------------------- subtitles

@pytest.mark.parametrize('url, text, ext', (
    ('https://x.com/subs/12345', 'WEBVTT\n\n00:01.000 --> 00:02.000\nHi', 'vtt'),
    ('https://x.com/subs/12345', '1\n00:00:01,000 --> 00:00:02,000\nHi', 'srt'),
    ('https://x.com/get.php?f=a.srt', 'WEBVTT\n\n00:01.000 --> 00:02.000\nHi', 'vtt'),
    ('https://x.com/a/Film.SRT?token=1.2', 'x', 'srt'),
    ('https://x.com/a/film.ass', 'x', 'ass'),
))
def test_subtitle_extension_without_format(load, url, text, ext):
    mod = load(COMP + "iptvsubsimpledownloader", COMP + "isubprovider", TOOLS + "iptvsubtitles")
    sys.modules[TOOLS + "iptvtools"].IsSubtitlesParserExtensionCanBeUsed = lambda: False
    importlib.import_module(TOOLS + "iptvsubtitles").IsSubtitlesParserExtensionCanBeUsed = lambda: False
    assert mod.subtitleExtension(url, text) == ext


@pytest.mark.parametrize('names, ok', ((['Tick...Boom.srt'], True), (['a/b.srt'], True), (['../../etc/passwd'], False), (['a/../b.srt'], False)))
def test_zip_with_dots_in_a_name(load, names, ok):
    provider = object.__new__(load(COMP + "isubprovider").CBaseSubProviderClass)
    commands = []

    def execute(cmd):
        commands.append(cmd)
        listing = 'Archive:  /tmp/.iptv_subtitles.file.zip\n  Length      Date    Time    Name\n' + ''.join('      12  2026-01-01 10:00   %s\n' % name for name in names)
        return {'sts': True, 'code': 0, 'data': listing}
    provider.iptv_execute = execute
    provider.unpackZipArchive('/tmp/a.zip', '/tmp/d')
    assert any(cmd.startswith('unzip -o') for cmd in commands) is ok


@pytest.fixture
def subs(load):
    mod = load(COMP + "iptvsubdownloader", COMP + "isubprovider")
    provider = types.SimpleNamespace(currList=['level 2'], currItem='item 1')
    provider.getCurrList, provider.getCurrItem = lambda: provider.currList, lambda: provider.currItem
    provider.setCurrList = lambda value: setattr(provider, 'currList', value)
    provider.setCurrItem = lambda value: setattr(provider, 'currItem', value)
    host = sys.modules[COMP + "isubprovider"].CSubProviderBase(provider)
    host.currIndex, host.listOfprevList, host.listOfprevItems = 1, [['level 1']], ['root']
    row = types.SimpleNamespace(name='row', description='', itemIdx=-1)
    screen = _screen(mod.IPTVSubDownloaderWidget, workThread=None, host=host, hostName='x', visible=True, prevSelList=[0, 1], categoryList=['', 'cat'],
                     currList=[row], currItem=row, currSelIndex=0, nextSelIndex=0, movieTitle='', spinnerTimer=None)
    screen['list'].getCurrentIndex.return_value = 0
    screen.stateBefore = None
    return mod, screen, provider, host


def _startRequest(mod, screen):
    thread = MagicMock()
    thread.isFinished.return_value, thread.isAlive.return_value, thread.kill.return_value = False, True, True
    mod.asynccall.AsyncMethod = lambda *args: lambda *a: thread
    return thread


def test_aborted_request_shows_the_list_again(subs):
    mod, screen, provider, host = subs
    thread = _startRequest(mod, screen)
    screen.requestListFromHost("ForItem", 0, "")
    # what the thread has done until it was stopped
    host.listOfprevList.append(provider.currList)
    host.listOfprevItems.append(provider.currItem)
    provider.currList, provider.currItem, host.currIndex = [], 'item 2', 0
    screen['list'].reset_mock()
    screen.back_pressed()
    assert thread.kill.called and screen.workThread is None
    assert screen['list'].show.called
    assert (screen.prevSelList, screen.categoryList) == ([0, 1], ['', 'cat'])
    assert (provider.currList, provider.currItem) == (['level 2'], 'item 1')
    assert (host.currIndex, host.listOfprevList, host.listOfprevItems) == (1, [['level 1']], ['root'])


def test_aborted_back_keeps_the_level(subs):
    mod, screen, provider, host = subs
    _startRequest(mod, screen)
    screen.back_pressed()
    assert screen.prevSelList == [0]
    host.listOfprevList.pop()
    screen.back_pressed()
    assert screen.prevSelList == [0, 1] and host.listOfprevList == [['level 1']] and screen['list'].show.called


def test_aborted_first_request_shows_the_providers(subs):
    mod, screen, _provider, _host = subs
    _startRequest(mod, screen)
    screen.listSubtitlesProviders = MagicMock()
    mod.CDisplayListItem = lambda: types.SimpleNamespace(name='')
    screen.getInitialList()
    screen.back_pressed()
    assert screen.listSubtitlesProviders.called and screen.prevSelList == [] and screen.categoryList == []


def test_close_stops_the_running_request(subs):
    mod, screen, _provider, _host = subs
    thread = screen.workThread = _startRequest(mod, screen)
    screen._IPTVSubDownloaderWidget__onClose()
    assert thread.kill.called


def test_failing_list_callback_is_logged(subs):
    mod, screen, _provider, _host = subs
    mod.printExc = MagicMock()
    screen.reloadList = MagicMock(side_effect=ValueError())
    screen.doProcessProxyQueueItem(types.SimpleNamespace(retValue=[None, {}], clientFunName='reloadList'))
    assert mod.printExc.called


# ---------------------------------------------------------------- INFO: cover

@pytest.fixture
def article(load, tmp_path):
    mod = load(COMP + "iptvarticleview")
    screen = _screen(mod.IPTVArticleView, coverPath=str(tmp_path / 'cover.jpg'), coverError=False, decodePictureEnd=None)
    screen.cover = {'src': 'https://x.com/a.jpg', 'downloader': MagicMock(), 'files_to_remove': [], 'image_path': str(tmp_path / 'buffer.jpg')}
    screen.showSpinner = screen.hideSpinner = lambda: None
    mod.DMHelper = types.SimpleNamespace(getDownloaderParamFromUrl=lambda url: (url, {}), STS=types.SimpleNamespace(DOWNLOADED='ok'))
    mod.fileExists = os.path.exists
    return mod, screen


def test_closing_while_the_cover_loads_leaves_no_part_of_it(article, tmp_path):
    _mod, screen = article
    screen.startDownloader(True, '')
    target = screen.cover['downloader'].start.call_args[0][1]
    assert target != screen.coverPath
    _touch(target)
    downloader = screen.cover['downloader']
    screen.onEnd()
    assert downloader.terminate.called and screen.cover['downloader'] is None
    assert os.listdir(str(tmp_path)) == []


def test_complete_cover_gets_its_name(article, tmp_path):
    _mod, screen = article
    screen.startDownloader(True, '')
    _touch(screen.cover['downloader'].start.call_args[0][1])
    screen.downloaderEnd('ok')
    assert screen['cover'].decodePreparedCover.call_args[0][0] == screen.coverPath
    screen.onEnd()
    assert os.listdir(str(tmp_path)) == ['cover.jpg']


def test_late_downloader_check_after_close_does_nothing(article):
    _mod, screen = article
    screen.onEnd()
    screen.startDownloader(True, '')
    screen.startDownloader(False, 'x')
    assert not screen.session.open.called


# ---------------------------------------------------------------- folder browser

@pytest.fixture
def browser(load):
    mod = load(COMP + "iptvdirbrowser")
    mod.os_path = types.SimpleNamespace(isdir=lambda path: True, join=lambda a, b: a.rstrip('/') + '/' + b)
    mod.GetNice, mod.boundFunction = (lambda: 0), functools.partial
    screen = _screen(mod.IPTVDirectorySelectorWidget, console=MagicMock(), underRefreshing=False, underClosing=False, deferredAction=None,
                     currDir='/media/', currList=[], tmpData='', tmpList=[], decoder=None)
    screen['list'].getCurrentIndex.return_value = 0
    return mod, screen


def test_ok_while_loading_does_not_use_the_previous_folder(browser):
    mod, screen = browser
    screen.currList = [mod.CListItem(name='..'), mod.CListItem(name='hdd')]
    screen.currDir = '/media/hdd'
    screen.currDirChanged()
    screen.requestOk()
    screen.refreshFinished(-1)  # the listing stopped for the action
    assert screen.currDir == '/media/hdd/'
    assert screen.underRefreshing  # and was started again
    screen.refreshNewData(b'movie//d//0///media/hdd/movie\n')
    screen.refreshFinished(0)
    assert [item.name for item in screen.currList] == ['..', 'movie']


def test_no_new_listing_after_close(browser):
    _mod, screen = browser
    screen.currDirChanged()
    screen.close = MagicMock()
    screen.requestCancel()
    screen.refreshFinished(-1)
    assert screen.close.called and not screen.underRefreshing


def test_folder_name_cut_between_two_reads(browser):
    _mod, screen = browser
    screen.requestRefresh()
    line = 'Müsik//d//0///media/Müsik\n'.encode('utf-8')
    screen.refreshNewData(line[:2])
    screen.refreshNewData(line[2:])
    assert [(item.name, item.fullDir) for item in screen.tmpList] == [('Müsik', '/media/Müsik')]


# ---------------------------------------------------------------- search history editor

@pytest.fixture
def history(load, tmp_path):
    mod = load(COMP + "searchhistoryeditor")
    path = str(tmp_path / 'ted.txt')
    flags = {'stored': True}
    mod.getReorderOnReuseEnabled = lambda name: flags['stored']
    mod.setReorderOnReuseEnabled = lambda name, value: flags.update(stored=value)
    mod.writeHistoryFile = MagicMock(return_value=True)
    screen = _screen(mod.SearchHistoryEditor, historyFile=path, reverseForDisplay=True, reverseForWrite=True, sortMode=0, dirty=False, reorderOnReuse=True,
                     manualReorderMode=False, manualReorderItemPicked=False, IDS_ENABLE_REORDERING='', IDS_DISABLE_REORDERING='', IDS_MENU_OPTIONS='')
    screen.entries = [mod.HistoryEntry('b'), mod.HistoryEntry('a')]
    screen['list'].getCurrentIndex.return_value = 0
    screen.buildDisplayList = lambda: []
    screen.openInfoMessage = MagicMock()
    return mod, screen, flags


def test_editor_stays_open_when_saving_failed(history):
    mod, screen, _flags = history
    mod.writeHistoryFile.return_value = False
    screen.dirty = True
    screen.exitCallback(True)
    assert screen.openInfoMessage.call_args[1].get('callback') is None and screen.dirty
    mod.writeHistoryFile.return_value = True
    screen.exitCallback(True)
    assert screen.openInfoMessage.call_args[1].get('callback') == screen.closeAfterSave


def test_sorting_fixes_the_jump_target_only_when_saved(history):
    _mod, screen, flags = history
    screen.applySortMode(1)
    assert [entry.title for entry in screen.entries] == ['a', 'b']
    assert screen.reorderOnReuse is False and flags['stored'] is True
    screen.keySave()
    assert flags['stored'] is False


def test_pick_up_and_drop_without_moving_is_no_change(history):
    _mod, screen, _flags = history
    screen.manualReorderMode = True
    screen.keyRename()
    screen.keyRename()
    assert screen.dirty is False


def test_save_key_works_while_reordering(history):
    mod, screen, _flags = history
    screen.manualReorderMode = True
    screen.keySave()
    assert mod.writeHistoryFile.called and screen.manualReorderMode is False


# ---------------------------------------------------------------- favourites: reordering

def test_exit_from_a_group_ends_the_reordering(load):
    mod = load(COMP + "iptvfavouriteswidgets")
    screen = _screen(mod.IPTVFavouritesMainWidget, menu='items', reorderingMode=True, duringMoving=True, prevIdx=0, modified=False,
                     IDS_ENABLE_REORDERING='Enable reordering')
    screen.displayList = MagicMock()
    screen.keyExit()
    assert (screen.menu, screen.reorderingMode, screen.duringMoving) == (mod.GROUPS_VIEW, False, False)
    screen['key_yellow'].setText.assert_called_with('Enable reordering')


# ---------------------------------------------------------------- INFO: tools and log

@pytest.fixture
def info(load):
    mod = load(COMP + "iptvplayerinfoview")
    mod._PROBE_CACHE = 'old'
    mod.open = MagicMock()
    mod.iptv_system = MagicMock()
    return mod


def test_info_screen_probes_the_tools_again(info):
    screen = _screen(info.IPTVPlayerInfoView)
    screen._showPage = lambda: None
    screen._onStart()
    assert info.iptv_system.called


def test_no_probe_at_plugin_start_without_debug_log(info):
    info._PROBE_CACHE = None
    info.getDebugMode = lambda: ''
    info.LogSystemInfoAtStartup()
    assert not info.iptv_system.called
    info.getDebugMode = lambda: '/tmp/iptv.dbg'
    info.LogSystemInfoAtStartup()
    assert info.iptv_system.called


def test_unchanged_log_is_not_read_again(info, tmp_path):
    log = tmp_path / 'iptv.dbg'
    log.write_text('one\n')
    info._debug_log_path = lambda: str(log)
    screen = _screen(info.IPTVPlayerInfoView, _logShown=None)
    screen._tail = MagicMock(return_value='x')
    screen._refreshLog()
    screen._refreshLog()
    assert screen._tail.call_count == 1
    log.write_text('one\ntwo\n')
    screen._refreshLog()
    assert screen._tail.call_count == 2


def test_clear_question_names_the_rotated_logs(info, tmp_path):
    log = tmp_path / 'iptv.dbg'
    log.write_text('one\n')
    info._debug_log_path = lambda: str(log)
    screen = _screen(info.IPTVPlayerInfoView, _page=info.PAGE_LOG)
    screen._clearLog()
    assert 'rotated' not in screen.session.openWithCallback.call_args[0][2]
    (tmp_path / 'iptv-1.dbg').write_text('old')
    screen._clearLog()
    assert 'rotated' in screen.session.openWithCallback.call_args[0][2]


# ---------------------------------------------------------------- lists: "more" row, last search

def test_rows_loaded_behind_more_are_added_once(load):
    host = object.__new__(load(COMP + "ihost").CBaseHostClass)
    row = lambda title, **more: dict({'type': 'video', 'title': title, 'url': title}, **more)  # noqa: E731
    first, last = row('1'), row('9')
    more = {'type': 'more', 'title': 'more'}
    host.currItem, host.currList = 'folder', [first, more, last]
    host.handleService(1, 2)
    host.currList = [row('1'), row('2'), row('2'), row('2', desc='other'), row('9'), dict(more)]
    host.endHandleService(1, 2)
    assert host.currList == [first, row('2'), row('2', desc='other'), more, last]
    assert host.currItem == 'folder'


def test_last_pattern_is_read_only_when_it_changed(load):
    mod = load(COMP + "ihost")
    helper = mod.CSearchHistoryHelper = MagicMock(lastPattern=None)
    helper.loadLastPattern.return_value = (True, 'abc')
    host = object.__new__(mod.CHostBase)
    host.host, host.listOfprevList, host.listOfprevItems = MagicMock(), [], []
    host.host.getCurrList.return_value = [types.SimpleNamespace(type='')]
    host.withSearchHistrory, host.searchPattern, host.searchType = True, 'abc', ''
    host.setSearchPattern = lambda: None
    host.convertList = lambda rows: rows
    host.getListForItem(0)
    assert helper.loadLastPattern.call_count == 1 and not helper.saveLastPattern.called
    helper.lastPattern = 'abc'
    host.getListForItem(0)
    assert helper.loadLastPattern.call_count == 1
