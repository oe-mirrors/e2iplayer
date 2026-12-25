# Offline tests for the web interface with the real web/* and iptvdm/* modules: what is loaded at the start of
# enigma2, downloads (main thread, "downloaded" marker, delete), play on TV, settings rows, log download, texts.
# The enigma2 parts, twisted and components/* are stubbed.
import ast
import importlib
import importlib.abc
import importlib.machinery
import json
import os
import re
import sys
import threading
import types
from unittest.mock import MagicMock

import pytest

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "IPTVPlayer")
PKG = "Plugins.Extensions.IPTVPlayer"
STUBBED = ("Components", "Tools", "Screens", "enigma", "twisted", "skin", "Plugins.Extensions.WebInterface", PKG + ".components")
NOT_DONE_YET = 1


class _Timer(object):
    def __init__(self):
        self.timeout = []

    def start(self, *args):
        pass

    def stop(self):
        pass


class _Value(object):
    def __init__(self, value):
        self.value = value


class _Stubs(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, name, path, target=None):
        if name in STUBBED or name.startswith(tuple(stub + "." for stub in STUBBED)):
            return importlib.machinery.ModuleSpec(name, self, is_package=True)
        return None

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        def missing(name):
            if name.startswith('__'):
                raise AttributeError(name)
            return MagicMock()
        module.__getattr__ = missing


class _Resource(object):
    def __init__(self):
        self.children = {}

    def putChild(self, path, child):
        self.children[path] = child

    def render(self, req):
        return getattr(self, 'render_' + req.method.decode())(req)


class _RangeProducer(object):
    # twisted.web.static.SingleRangeStaticProducer: sends exactly size bytes in pieces
    def __init__(self, req, fileObject, offset, size):
        self.req, self.file, self.offset, self.size = req, fileObject, offset, size

    def start(self):
        self.file.seek(self.offset)
        left = self.size
        while left:
            data = self.file.read(min(65536, left))
            left -= len(data)
            self.req.write(data)
        self.file.close()
        self.req.finish()


class _Request(object):
    method = b'GET'

    def __init__(self, args=None, postpath=()):
        self.args, self.postpath, self.headers, self.sent, self.finished = args or {}, list(postpath), {}, [], False
        self.gone = MagicMock()

    def getHeader(self, name):
        return None

    def setHeader(self, name, value):
        self.headers[name] = value

    def setResponseCode(self, code):
        self.code = code

    def notifyFinish(self):
        return self.gone

    def write(self, data):
        self.sent.append(data)

    def finish(self):
        self.finished = True


class _Reactor(object):
    def __init__(self):
        self.calls = []

    def callLater(self, delay, fnc, *args):
        self.calls.append((fnc, args))

    def run(self, rounds=100):
        while self.calls and rounds:
            rounds -= 1
            fnc, args = self.calls.pop(0)
            fnc(*args)


@pytest.fixture
def env(tmp_path):
    saved, savedPath = dict(sys.modules), list(sys.meta_path)

    def imp(name):
        return importlib.import_module(PKG + "." + name)
    try:
        for name in [name for name in sys.modules if name.split('.')[0] in ("Plugins", "Components", "Tools", "Screens", "enigma", "twisted", "skin")]:
            del sys.modules[name]
        for name in ("Plugins", "Plugins.Extensions"):
            sys.modules[name] = types.ModuleType(name)
            sys.modules[name].__path__ = []
        sys.modules[PKG] = types.ModuleType(PKG)
        sys.modules[PKG].__path__ = [ROOT]
        for sub in ("iptvdm", "tools", "libs", "p2p3", "web"):
            sys.modules[PKG + "." + sub] = types.ModuleType(PKG + "." + sub)
            sys.modules[PKG + "." + sub].__path__ = [os.path.join(ROOT, sub)]
        sys.meta_path.insert(0, _Stubs())

        config = MagicMock()
        importlib.import_module("Components.config").config = config
        plugin = config.plugins.iptvplayer
        plugin.IPTVDMMaxDownloadItem = _Value("2")
        plugin.IPTVDMRunAtStart = _Value(False)
        plugin.torrserver_stop_on_exit = _Value(True)
        plugin.DownloadsDir = _Value(str(tmp_path))
        plugin.configProtectedByPin = _Value(False)
        plugin.pluginProtectedByPin = _Value(False)
        plugin.dict.return_value = {}
        directories = importlib.import_module("Tools.Directories")
        directories.fileExists = os.path.exists
        directories.resolveFilename = lambda scope, name='': str(tmp_path / 'nowhere' / name)
        importlib.import_module("enigma").eTimer = _Timer
        importlib.import_module("Components.Language").language = types.SimpleNamespace(getLanguage=lambda: 'en_EN')
        importlib.import_module("twisted.web.resource").Resource = _Resource
        static = importlib.import_module("twisted.web.static")
        static.SingleRangeStaticProducer = _RangeProducer
        importlib.import_module("twisted.web.server").NOT_DONE_YET = NOT_DONE_YET
        reactor = importlib.import_module("twisted.internet").reactor = _Reactor()

        imp("components.iptvplayerinit").TranslateTXT = lambda text: text
        ihost = imp("components.ihost")

        class RetHost(object):
            OK, ERROR, NOT_IMPLEMENTED = 'OK', 'ERROR', 'NOT_IMPLEMENTED'

            def __init__(self, status, value=[], message=''):
                self.status, self.value = status, value

        class CUrlItem(object):
            def __init__(self, name='', url='', urlNeedsResolve=0):
                self.name, self.url, self.urlNeedsResolve = name, url, urlNeedsResolve

        class CDisplayListItem(object):
            TYPE_CATEGORY, TYPE_VIDEO, TYPE_AUDIO, TYPE_SEARCH = 'CATEGORY', 'VIDEO', 'AUDIO', 'SEARCH'
            TYPE_ARTICLE, TYPE_PICTURE, TYPE_DATA, TYPE_MORE, TYPE_MARKER = 'ARTICLE', 'PICTURE', 'DATA', 'MORE', 'MARKER'
        ihost.RetHost, ihost.CUrlItem, ihost.CDisplayListItem = RetHost, CUrlItem, CDisplayListItem
        asynccall = imp("components.asynccall")
        asynccall.gMainFunctionsQueueTab = [None, None]
        menu = imp("components.iptvconfigmenu")
        # the names of the settings screen the web interface uses
        menu.RESTART_OPTIONS = ('showinMainMenu', 'force_legacy_grid')
        menu.REOPEN_OPTIONS = ('disable_live',)
        menu.GetExternalResolveWarning = lambda: 'data goes to a third party'
        menu.GetExternalResolveQuestion = lambda: 'send it?'
        tools = imp("tools.iptvtools")
        tools.getDebugMode = lambda: ''
        tools.GetPluginDir = lambda name='': os.path.join(ROOT, name)
        yield types.SimpleNamespace(imp=imp, tmp=tmp_path, config=plugin, asynccall=asynccall, reactor=reactor, ihost=ihost, menu=menu, tools=tools)
    finally:
        sys.meta_path[:] = savedPath
        sys.modules.clear()
        sys.modules.update(saved)


@pytest.fixture
def web(env):
    env.imp("components.iptvplayerwidget").gDownloadManager = None
    env.imp("iptvdm.downloaderhelpers").terminateToolsOfFile = lambda *args: []
    env.settings = env.imp("web.settings")
    env.webHost = env.imp("web.webHost")
    env.webApi = env.imp("web.webApi")
    env.widget = env.imp("components.iptvplayerwidget")
    env.STS = env.webApi.DMHelper.STS
    env.strwithmeta = env.imp("tools.iptvtypes").strwithmeta
    parser = types.ModuleType(PKG + ".libs.urlparser")
    parser.urlparser = types.SimpleNamespace(decorateUrl=lambda url: env.strwithmeta(url, {'iptv_proto': 'https'}))
    sys.modules[PKG + ".libs.urlparser"] = parser
    env.torrserver = types.ModuleType(PKG + ".libs.torrserver")
    env.torrserver.stopOwnServer = MagicMock()
    env.torrserver.getBaseUrl = lambda: 'http://127.0.0.1:8090'
    sys.modules[PKG + ".libs.torrserver"] = env.torrserver
    sys.modules[PKG + ".libs"].torrserver = env.torrserver
    env.webHost.IsUrlDownloadable = lambda url: True
    return env


def _file(env, name, text='x'):
    path = env.tmp / name
    path.write_text(text)
    return str(path)


# ---------------------------------------------------------------- start

def test_the_start_of_enigma2_loads_only_the_frame(env):
    initiator = env.imp("web.initiator")
    heavy = [name for name in sys.modules if name in (PKG + ".web.webApi", PKG + ".web.webHost", PKG + ".components.iptvplayerwidget",
                                                      PKG + ".iptvdm.iptvdmapi", PKG + ".components.iptvplayerinfoview")]
    assert heavy == []
    assert set(initiator.IPTVwebRoot.children) == {b'icons', b'assets', b'api', b'', b'hosts', b'usehost', b'downloader', b'settings', b'logs', b'search'}
    assert initiator.IPTVwebRoot.children[b'api'].isLeaf
    # the first request loads the JSON interface and is answered by it
    env.imp("components.iptvplayerwidget").gDownloadManager = None
    answer = json.loads(initiator.IPTVwebRoot.children[b'api'].render(_Request(postpath=[b'dm'])))
    assert answer == {'initialized': False}
    assert PKG + ".web.webApi" in sys.modules


# ---------------------------------------------------------------- downloads

class _Host(object):
    def __init__(self, env, rows):
        self.env, self.rows = env, rows

    def getLinksForVideo(self, index, item):
        return self.env.ihost.RetHost('OK', [self.env.ihost.CUrlItem('hd', 'https://cdn/x.mp4', 0)])

    def getRowUrl(self, index):
        return self.rows[index].get('url', '')

    def _getRawRow(self, index):
        return self.rows[index]


def _openLinks(env, obj, name='test', index=0):
    env.settings.activeHost = {'Name': name, 'Title': 'Test', 'Obj': obj}
    env.settings.hostView = {}
    env.webHost._loadLinks(obj, index, types.SimpleNamespace(name='Movie', type='VIDEO'))


def test_a_download_is_queued_in_the_main_thread_with_its_marker(web):
    _openLinks(web, _Host(web, [{'url': 'https://site/movie'}]))
    threads = []
    create = web.webHost.getDownloadManager
    web.webHost.getDownloadManager = lambda *args: threads.append(threading.current_thread()) or create(*args)
    assert web.webHost.doAction({'action': 'download', 'index': 0}) == ''
    assert threads == [threading.main_thread()]
    item, = web.widget.gDownloadManager.getList()
    assert item.itemKey == 'test|https://site/movie'
    assert os.path.basename(item.fileName) == 'Movie.mp4'
    assert any('Movie' in notice for notice in web.settings.hostView['notices'])


def test_a_refused_download_gives_its_reason(web):
    _openLinks(web, _Host(web, [{'url': 'https://site/movie'}]))
    web.webHost.IsUrlDownloadable = lambda url: False
    assert 'unsupported' in web.webHost.doAction({'action': 'download', 'index': 0})
    assert 'list has changed' in web.webHost.doAction({'action': 'download', 'index': 5})


def test_a_live_row_gets_no_marker(web):
    _openLinks(web, _Host(web, [{'url': 'https://site/live', 'live': True}]))
    web.webHost.doAction({'action': 'download', 'index': 0})
    assert web.widget.gDownloadManager.getList()[0].itemKey == ''


def test_a_favourite_gets_the_marker_of_its_host(web):
    favHost = types.SimpleNamespace(isQuestMode=lambda: False, currList=[{'host': 'other', 'fav_url': 'https://other/1'}])
    obj = _Host(web, [{}])
    obj.host = favHost
    _openLinks(web, obj, name='favourites')
    web.webHost.doAction({'action': 'download', 'index': 0})
    assert web.widget.gDownloadManager.getList()[0].itemKey == 'other|https://other/1'


def _finished(env, name, own, status=None, reason=''):
    dm = env.webHost.getDownloadManager(True)
    item = sys.modules[PKG + ".iptvdm.iptvdmapi"].DMItem('https://cdn/%s' % name, str(env.tmp) + '/' + name)
    dm.downloadIdx += 1
    item.downloadIdx = dm.downloadIdx
    item.status = status or env.STS.DOWNLOADED
    item.ownsName, item.errorReason = own, reason
    dm.queueAA.append(item)
    return dm, item


def test_the_rows_tell_the_reason_and_whether_there_is_a_file(web):
    _file(web, 'a.mp4')
    _finished(web, 'a.mp4', True)
    _finished(web, 'a.mp4', False, web.STS.ERROR, 'HTTP 403')
    rows = web.webApi.apiDM(None, {})['items']
    assert sorted((row['ownFile'], row['error']) for row in rows) == [(False, 'HTTP 403'), (True, '')]


def test_removing_a_row_without_a_file_keeps_the_file_of_the_other(web):
    path = _file(web, 'a.mp4')
    _finished(web, 'a.mp4', True)
    dm, failed = _finished(web, 'a.mp4', False, web.STS.ERROR)
    assert web.webApi.apiDMCommand(None, {'cmd': 'removeQueued', 'idx': failed.downloadIdx})['ok']
    assert os.path.isfile(path) and len(dm.queueAA) == 1


def test_the_archive_hides_temp_files_and_shows_the_file_behind_a_foreign_row(web):
    for name in ('Movie.mp4', 'Movie.mp4.iptv.merge.tmp.mp4', 'Movie.iptv.remux.tmp.mkv', 'mine.mp4'):
        _file(web, name)
    _finished(web, 'mine.mp4', True)
    # a failed download of the same title: the file is not its own
    _finished(web, 'Movie.mp4', False, web.STS.ERROR)
    assert [row['file'] for row in web.webApi.apiDMArchive(None, {})['files']] == ['Movie.mp4']


def test_deleting_an_archive_file_takes_its_sidecars_along(web):
    path = _file(web, 'Movie.mp4')
    for name in ('Movie.txt', 'Movie.jpg', 'Movie 2.txt'):
        _file(web, name)
    assert web.webApi.apiDMCommand(None, {'cmd': 'deleteFile', 'path': path}) == {'ok': True}
    assert sorted(os.listdir(str(web.tmp))) == ['Movie 2.txt']


def test_a_file_of_the_download_list_is_not_deleted_behind_its_back(web):
    path = _file(web, 'Movie.mp4')
    _finished(web, 'Movie.mp4', True)
    answer = web.webApi.apiDMCommand(None, {'cmd': 'deleteFile', 'path': path})
    assert answer['ok'] is False and 'Movie.mp4' in answer['error']
    assert os.path.isfile(path)


# ---------------------------------------------------------------- play on TV

class _Session(object):
    def __init__(self, dialog=None, stack=(), service='live'):
        self.current_dialog, self.dialog_stack, self.service = dialog, [(entry, True) for entry in stack], service
        self.nav = types.SimpleNamespace(getCurrentlyPlayingServiceReference=lambda: self.service, stopService=self._stop, playService=self._play)
        self.opened = None

    def _stop(self):
        self.service = None

    def _play(self, service):
        self.service = service

    def openWithCallback(self, callback, *args):
        self.opened, self.close = args, callback


def _player(web, session):
    web.settings.session = session
    web.menu.GetMoviePlayer = lambda *args: _Value('exteplayer')
    web.tools.GetE2VideoMode = lambda: None
    _openLinks(web, _Host(web, [{'url': 'https://site/movie'}]))


@pytest.mark.parametrize('guiOpen', [False, True])
def test_the_live_tv_comes_back_after_play_on_tv(web, guiOpen):
    session = _Session()
    _player(web, session)
    if guiOpen:
        web.asynccall.gMainFunctionsQueueTab[0] = types.SimpleNamespace(procFun=lambda *args: None)
    assert web.webHost.doAction({'action': 'play', 'index': 0}) == ''
    assert session.opened and session.service is None
    assert web.settings.playingOnTv is True
    session.close()
    assert session.service == 'live'
    assert web.settings.playingOnTv is False


@pytest.mark.parametrize('meta, covered, plays', [
    ({'iptv_buffering': 'required'}, True, False), ({'iptv_buffering': 'remux'}, True, False), ({'iptv_proto': 'f4m'}, True, False),
    ({'iptv_buffering': 'required', 'iptv_buffering_reason': 'hlsseg2'}, True, True),
    ({'iptv_buffering': 'required', 'iptv_buffering_reason': 'hlsseg2'}, False, False),
    ({'iptv_buffering': 'forbidden'}, True, True)])
def test_a_stream_that_needs_buffering_is_refused(web, meta, covered, plays):
    session = _Session()
    _player(web, session)
    web.tools.ExtePlayer3CoversBufferingReason = lambda reason: covered
    sys.modules[PKG + ".libs.urlparser"].urlparser.decorateUrl = lambda url: web.strwithmeta(url, dict({'iptv_proto': 'm3u8'}, **meta))
    assert (web.webHost.doAction({'action': 'play', 'index': 0}) == '') == plays
    assert bool(session.opened) == plays and (session.service is None) == plays


@pytest.mark.parametrize('name', ['IPTVExtMoviePlayer', 'IPTVMiniMoviePlayer', 'E2iPlayerBufferingWidget'])
@pytest.mark.parametrize('onTop', [True, False])
def test_no_second_player_over_a_running_one(web, name, onTop):
    player, other = type(name, (object,), {})(), object()
    session = _Session(player, [other]) if onTop else _Session(other, [player])
    _player(web, session)
    assert web.webHost.doAction({'action': 'play', 'index': 0}) != ''
    assert session.opened is None and session.service == 'live'


def test_a_player_that_cannot_be_opened_leaves_the_live_tv_on(web):
    session = _Session()
    _player(web, session)

    def broken(*args):
        raise ValueError('no skin')
    session.openWithCallback = broken
    assert web.webHost.doAction({'action': 'play', 'index': 0}) == 'no skin'
    assert session.service == 'live' and web.settings.playingOnTv is False


def test_the_torrserver_ends_after_the_film_when_the_last_download_ended_during_it(web):
    session = _Session()
    _player(web, session)
    dm = web.webHost.getDownloadManager(True)
    web.webHost.doAction({'action': 'play', 'index': 0})
    dm._stopTorrServerIfIdle()
    assert not web.torrserver.stopOwnServer.called
    session.close()
    assert web.torrserver.stopOwnServer.called


# ---------------------------------------------------------------- settings

class ConfigBoolean(object):
    def __init__(self, value):
        self.value = value

    def save(self):
        pass


def _options(web, **options):
    for name, element in options.items():
        setattr(web.config, name, element)
    web.config.dict.return_value = options
    web.webApi.isEditableConfigName = lambda name: name in options


def test_the_link_service_asks_before_it_is_switched_on(web):
    element = ConfigBoolean(False)
    _options(web, allow_external_resolve=element)
    row, = web.webApi._rows([('Allow it', element)], {'allow_external_resolve'}, False)
    assert row['confirm'] == 'data goes to a third party\n\nsend it?'


def test_restart_and_reopen_hints_come_from_the_settings_screen(web):
    options = {name: ConfigBoolean(False) for name in ('force_legacy_grid', 'disable_live', 'other')}
    _options(web, **options)
    rows = web.webApi._rows([(name, element) for name, element in options.items()], set(options), False)
    assert [row['restart'] for row in rows] == [True, False, False]
    answers = {name: web.webApi.apiSettingsSet(None, {'name': name, 'value': True}) for name in ('other', 'disable_live')}
    assert (answers['other']['restart'], answers['other']['reopen']) == (False, '')
    assert answers['disable_live']['restart'] is False and 'opened again' in answers['disable_live']['reopen']
    assert web.settings.restartPending is False
    assert web.webApi.apiSettingsSet(None, {'name': 'force_legacy_grid', 'value': True})['restart'] is True
    assert web.settings.restartPending is True


# ---------------------------------------------------------------- logs

def test_the_log_is_sent_in_pieces(web):
    webSite = web.imp("web.webSite")
    path = web.tmp / 'iptv.dbg'
    path.write_bytes(b'0123456789' * 30000)
    webSite.GetDebugLogPath = lambda: str(path)
    req = _Request({b'cmd': [b'downloadLog']})
    assert webSite.LogsPage().render_GET(req) == NOT_DONE_YET
    assert req.finished and b''.join(req.sent) == path.read_bytes()
    assert max(len(data) for data in req.sent) <= 65536
    assert req.headers[b'Content-Length'] == b'300000'
    assert b'iptv_dbg.txt' in req.headers[b'Content-Disposition']


def test_the_support_package_waits_for_the_list_of_the_tools(web):
    webSite = web.imp("web.webSite")
    webSite.GetDebugLogPath = lambda: ''
    info = web.imp("components.iptvplayerinfoview")
    info._PROBE_CACHE = ''
    started = []

    class _SystemInfo(object):
        _probe = None
        _systemBinaries = ''

        def runProbe(self, onDone):
            started.append(self)
            self._probe = object()

        def buildSystemText(self, withBinaries=True):
            return 'system' + self._systemBinaries

        @staticmethod
        def toPlain(text):
            return text
    info._SystemInfo = _SystemInfo
    req = _Request({b'cmd': [b'support']})
    assert webSite.LogsPage().render_GET(req) == NOT_DONE_YET
    web.reactor.run(3)
    assert len(started) == 1 and not req.sent and not req.finished
    info._PROBE_CACHE = ' ffmpeg 9'
    web.reactor.run()
    assert req.finished and b'system ffmpeg 9' in b''.join(req.sent)
    # a probe that never answers does not block the package, a page that was left gets nothing
    info._PROBE_CACHE = ''
    late, left = _Request({b'cmd': [b'support']}), _Request({b'cmd': [b'support']})
    webSite.LogsPage().render_GET(late)
    webSite.LogsPage().render_GET(left)
    left.gone.addErrback.call_args[0][0]('closed')
    web.reactor.run(500)
    assert late.finished and not left.sent


# ---------------------------------------------------------------- texts

def _source(*path):
    with open(os.path.join(ROOT, *path), encoding='utf-8') as f:
        return f.read()


def test_every_text_of_the_script_is_translated_and_marked_for_the_translation():
    marked = set()
    for node in ast.walk(ast.parse(_source('web', 'webParts.py'))):
        if isinstance(node, ast.Call) and getattr(node.func, 'id', '') == '_' and isinstance(node.args[0], ast.Constant):
            marked.add(node.args[0].value)
    script = _source('web', 'assets', 'e2i.js')
    used = set(re.findall(r"\b(?:t|add)\('((?:[^'\\]|\\.)*)'", script)) - {'saved', 'hidden'}
    used |= set(re.findall(r"\w+: \['([A-Z ]+)', '\w*'\]", script))
    assert len(used) > 80
    assert sorted(used - marked) == []


def test_the_page_gets_the_translations(web):
    webParts = web.imp("web.webParts")
    webParts._ = lambda text: 'xx ' + text
    texts = webParts.jsTexts()
    assert texts['Stop downloading'] == 'xx Stop downloading' and texts['Delete the file %s?'] == 'xx Delete the file %s?'
