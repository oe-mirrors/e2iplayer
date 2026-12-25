# Offline tests for the download manager with the real classes: which file belongs to which item (remove, download
# again, parallel downloads of one title), the final state from the downloader's verdict for every downloader, the
# actions of the list screen behind an open popup. Only the enigma2 parts and components/* are stubbed; no process
# runs, the exit codes and the progress are fed to the downloaders.
import importlib
import importlib.abc
import importlib.machinery
import os
import sys
import types
from unittest.mock import MagicMock

import pytest

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "IPTVPlayer")
PKG = "Plugins.Extensions.IPTVPlayer"
STUBBED = ("Components", "Tools", "Screens", "enigma", "twisted", "skin", PKG + ".components")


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


def _bound(fnc, *args):
    return lambda *more, **kwargs: fnc(*(args + more), **kwargs)


@pytest.fixture(scope="module")
def modules():
    # the real modules over the stubs, loaded once
    saved, savedPath = dict(sys.modules), list(sys.meta_path)
    try:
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
        directories = importlib.import_module("Tools.Directories")
        directories.fileExists = os.path.exists
        directories.resolveFilename = lambda scope, name='': '/nowhere/' + name
        importlib.import_module("Tools.BoundFunction").boundFunction = _bound
        importlib.import_module("Screens.Screen").Screen = type("Screen", (object,), {})
        importlib.import_module("enigma").eTimer = _Timer
        importlib.import_module(PKG + ".components.iptvplayerinit").TranslateTXT = lambda text: text
        importlib.import_module(PKG + ".components.skinchrome").listRowHeight = lambda: (40, 1)
        importlib.import_module(PKG + ".tools.iptvtools").getDebugMode = lambda: ''
        importlib.import_module(PKG + ".iptvdm.downloaderhelpers").terminateToolsOfFile = lambda *args: []
        yield config
    finally:
        sys.meta_path[:] = savedPath
        sys.modules.clear()
        sys.modules.update(saved)


@pytest.fixture
def env(modules, tmp_path):
    plugin = modules.plugins.iptvplayer
    plugin.IPTVDMMaxDownloadItem = _Value("2")
    plugin.download_subtitles = _Value("off")
    plugin.torrserver_stop_on_exit = _Value(True)
    plugin.DownloadsDir = _Value(str(tmp_path))
    plugin.hls_out_container = _Value("auto")

    def imp(name):
        return importlib.import_module(PKG + "." + name)
    api, asynccall = imp("iptvdm.iptvdmapi"), imp("components.asynccall")
    asynccall.gMainFunctionsQueueTab = [None, None]
    return types.SimpleNamespace(api=api, STS=api.DMHelper.STS, DMHelper=api.DMHelper, helpers=imp("iptvdm.downloaderhelpers"), tmp=str(tmp_path),
                                 config=plugin, asynccall=asynccall, strwithmeta=imp("tools.iptvtypes").strwithmeta, imp=imp)


class _Downloader(object):
    # a downloader the test drives: it writes its file at start, finish() ends it with a status
    def __init__(self, env, write=True, size=1000, total=1000, duration=None):
        self.env, self.write, self.size, self.total, self.duration = env, write, size, total, duration
        self.status = env.STS.DOWNLOADING
        self.callback = None
        self.error = (None, '')

    def getName(self):
        return 'wget'

    def subscribeFor_Finish(self, callback):
        self.callback = callback

    def unsubscribeFor_Finish(self, callback):
        self.callback = None

    def start(self, url, fileName, params={}):
        self.url, self.fileName = url, fileName
        if self.write:
            with open(fileName, 'w') as f:
                f.write(str(url))

    def finish(self, status):
        self.status = status
        if self.callback:
            self.callback(0)

    def terminate(self):
        self.finish(self.env.STS.INTERRUPTED)

    def updateStatistic(self):
        pass

    def getLocalFileSize(self, update=False):
        return self.size

    def getRemoteFileSize(self):
        return self.total

    def getDownloadSpeed(self):
        return 0

    def hasDurationInfo(self):
        return self.duration is not None

    def getTotalFileDuration(self):
        return self.duration[1]

    def getDownloadedFileDuration(self):
        return self.duration[0]

    def getStatus(self):
        return self.status

    def getLastError(self):
        return self.error

    def getFullFileName(self):
        return self.fileName


def _dm(env, *downloaders):
    # a running download manager whose items get the given downloaders one after the other
    todo = list(downloaders)
    env.api.DownloaderCreator = lambda url, forDownload=False: todo.pop(0)
    dm = env.api.IPTVDMApi(2, 1)
    dm.running = True
    return dm


def _add(env, dm, url, name='Name.mp4', meta=None):
    item = env.api.DMItem(env.strwithmeta(url, meta or {}), os.path.join(env.tmp, name))
    assert dm.addToDQueue(item)
    return item


def _name(item):
    return os.path.basename(item.fileName)


#####################################################################
# whose file is it
#####################################################################
def test_removing_a_waiting_item_keeps_the_file_of_the_same_title(env):
    first = _Downloader(env)
    dm = _dm(env, first)
    done, waiting = _add(env, dm, 'http://a/1.mp4'), _add(env, dm, 'http://b/2.mp4')
    dm.processDQ()
    first.finish(env.STS.DOWNLOADED)
    assert done.fileName == waiting.fileName and os.path.isfile(done.fileName)
    dm.deleteDownloadItem(waiting.downloadIdx)
    assert os.path.isfile(done.fileName) and dm.queueDQ == [] and dm.queueAA == [done]


def test_removing_a_failed_item_keeps_the_later_download(env):
    failed, good = _Downloader(env, write=False, size=0), _Downloader(env)
    dm = _dm(env, failed, good)
    first = _add(env, dm, 'http://a/1.mp4')
    dm.processDQ()
    failed.finish(env.STS.ERROR)
    second = _add(env, dm, 'http://b/2.mp4')
    dm.processDQ()
    good.finish(env.STS.DOWNLOADED)
    for ext in ('.txt', '.jpg', '.de.srt'):
        open(os.path.join(env.tmp, 'Name' + ext), 'w').close()
    assert first.status == env.STS.ERROR and first.fileName == second.fileName
    assert not dm.ownsFile(first) and dm.ownsFile(second)
    dm.removeDownloadItem(first.downloadIdx)
    assert sorted(os.listdir(env.tmp)) == ['Name.de.srt', 'Name.jpg', 'Name.mp4', 'Name.txt'] and dm.queueAA == [second]
    # its own file goes with what was saved for it
    dm.removeDownloadItem(second.downloadIdx)
    assert os.listdir(env.tmp) == [] and dm.queueAA == []


def test_download_again_of_a_failed_item_does_not_overwrite_the_later_download(env):
    downloaders = [_Downloader(env, write=False, size=0), _Downloader(env), _Downloader(env)]
    dm = _dm(env, *downloaders)
    first = _add(env, dm, 'http://a/1.mp4')
    dm.processDQ()
    downloaders[0].finish(env.STS.ERROR)
    second = _add(env, dm, 'http://b/2.mp4')
    dm.processDQ()
    downloaders[1].finish(env.STS.DOWNLOADED)
    dm.retryDownloadItem(first.downloadIdx)
    dm.processDQ()
    assert _name(first) == 'Name 2.mp4' and _name(second) == 'Name.mp4'
    with open(second.fileName) as f:
        assert f.read() == 'http://b/2.mp4'


def test_continue_and_download_again_keep_the_own_file(env):
    downloaders = [_Downloader(env, size=400), _Downloader(env, write=False, size=600), _Downloader(env)]
    dm = _dm(env, *downloaders)
    item = _add(env, dm, 'http://a/1.mp4')
    dm.processDQ()
    dm.stopDownloadItem(item.downloadIdx)
    assert item.status == env.STS.INTERRUPTED and item.downloadedProcent == 40 and dm.ownsFile(item)
    dm.continueDownloadItem(item.downloadIdx)
    dm.processDQ()
    assert _name(item) == 'Name.mp4' and downloaders[1].resumeExisting and os.path.isfile(item.fileName)
    downloaders[1].finish(env.STS.DOWNLOADED)
    assert item.status == env.STS.DOWNLOADED
    dm.retryDownloadItem(item.downloadIdx)
    dm.processDQ()
    assert _name(item) == 'Name.mp4' and downloaders[2].replaceExisting


def test_removing_a_waiting_continued_item_removes_its_file(env):
    dm = _dm(env, _Downloader(env, size=400))
    item = _add(env, dm, 'http://a/1.mp4')
    dm.processDQ()
    dm.stopDownloadItem(item.downloadIdx)
    dm.continueDownloadItem(item.downloadIdx)
    dm.deleteDownloadItem(item.downloadIdx)
    assert os.listdir(env.tmp) == [] and dm.getList() == []


def test_parallel_downloads_of_one_title_get_different_names(env):
    # merge and DASH write part files until the end: the name is free on the disk
    downloaders = [_Downloader(env, write=False), _Downloader(env, write=False), _Downloader(env, write=False)]
    dm = _dm(env, *downloaders)
    first, second = _add(env, dm, 'http://a/1'), _add(env, dm, 'http://b/2', 'Name.mkv')
    dm.processDQ()
    # it ends as MKV: the name without the extension counts
    dm.processDQ()
    assert (_name(first), _name(second)) == ('Name.mp4', 'Name 2.mkv')
    # the setting for the number of downloads at a time counts at once
    third = _add(env, dm, 'http://c/3')
    dm.processDQ()
    assert third in dm.queueDQ
    env.config.IPTVDMMaxDownloadItem.value = "3"
    dm.processDQ()
    assert third in dm.queueUD and _name(third) == 'Name 3.mp4'


def test_a_file_that_was_there_before_is_no_file_of_the_item(env):
    other = os.path.join(env.tmp, 'Name.mp4')
    open(other, 'w').close()
    merge = _Downloader(env, write=False)
    merge.preCheckOnly = True  # "Download already exists"
    dm = _dm(env, merge)
    item = _add(env, dm, 'merge://x')
    dm.processDQ()
    merge.fileName = other
    merge.finish(env.STS.DOWNLOADED)
    assert item.status == env.STS.DOWNLOADED and item.fileName == other and not dm.ownsFile(item)
    dm.removeDownloadItem(item.downloadIdx)
    assert os.path.isfile(other) and dm.queueAA == []


def test_removing_keeps_the_sidecars_of_another_video(env):
    for name in ('x.mp4', 'x.mkv', 'x.txt', 'y [1].ts', 'y [1].txt', 'y [1].de.srt', 'y [1].mp4.iptv.cmd', 'y 1.txt'):
        open(os.path.join(env.tmp, name), 'w').close()
    env.helpers.removeDownloadFiles(os.path.join(env.tmp, 'x.mp4'))
    env.helpers.removeDownloadFiles(os.path.join(env.tmp, 'y [1].ts'))
    assert sorted(os.listdir(env.tmp)) == ['x.mkv', 'x.txt', 'y 1.txt']


#####################################################################
# the state at the end
#####################################################################
@pytest.mark.parametrize('verdict,size,total,duration,expected', [
    ('ERROR', 1000, 1000, None, 'INTERRUPTED'),            # all loaded, the last step failed
    ('INTERRUPTED', 1000, 1000, None, 'INTERRUPTED'),
    ('DOWNLOADED', 980, -1, (97.5, 100.0), 'DOWNLOADED'),  # the playlist promised more than there is
    ('DOWNLOADED', 1000, -1, None, 'DOWNLOADED'),
    ('ERROR', 0, -1, None, 'ERROR'),
    ('INTERRUPTED', -1, -1, None, 'ERROR'),
    ('DOWNLOADED', 0, -1, None, 'ERROR'),
])
def test_the_verdict_of_the_downloader_decides(env, verdict, size, total, duration, expected):
    downloader = _Downloader(env, size=size, total=total, duration=duration)
    dm = _dm(env, downloader)
    item = _add(env, dm, 'http://a/1.mp4')
    dm.processDQ()
    downloader.finish(getattr(env.STS, verdict))
    assert item.status == getattr(env.STS, expected)
    if expected == 'DOWNLOADED':
        assert item.downloadedProcent in (-1, 100)
    else:
        assert item.downloadedProcent < 100
    assert item.downloadedSize >= 0


def test_the_reason_of_a_failure_is_kept(env):
    failed, stopped = _Downloader(env, write=False, size=0), _Downloader(env, write=False, size=0)
    failed.error, stopped.error = (8, 'Server issued an error response.'), (-1, 'Unknown error code.')
    dm = _dm(env, failed, stopped)
    item, item2 = _add(env, dm, 'http://a/1.mp4'), _add(env, dm, 'http://a/2.mp4', 'Other.mp4')
    dm.processDQ()
    failed.finish(env.STS.ERROR)
    assert item.errorReason == 'Server issued an error response.'
    dm.processDQ()
    dm.stopDownloadItem(item2.downloadIdx)
    # stopped by the user is no failure
    assert item2.status == env.STS.INTERRUPTED and item2.errorReason == ''


def test_a_downloader_that_does_not_start_leaves_the_queue_going(env):
    broken, good = MagicMock(), _Downloader(env)
    broken.getName.return_value = 'wget'
    broken.start.side_effect = ValueError('no')
    dm = _dm(env, broken, good)
    item, item2 = _add(env, dm, 'http://a/1.mp4', meta={'iptv_proto': 'http'}), _add(env, dm, 'http://a/2.mp4', 'Other.mp4')
    dm.processDQ()
    assert item.status == env.STS.ERROR and item.downloader is None and 'http' in item.errorReason
    assert dm.queueUD == [] and dm.queueAA == [item] and not dm.ownsFile(item)
    dm.processDQ()
    assert dm.queueUD == [item2]
    dm.stopAllDownloadItem()


def _run(env, dm, item):
    # the exit code of the running tool comes through the console callback, here it is called directly
    dm.processDQ()
    return dm.queueUD[0].downloader if dm.queueUD else None


def _write(path, size):
    with open(path, 'wb') as f:
        f.write(b'x' * size)


@pytest.mark.parametrize('module,cls', [('wgetdownloader', 'WgetDownloader'), ('curldownloader', 'CurlDownloader')])
@pytest.mark.parametrize('code,size,remote,expected', [
    (0, 100, 100, 'DOWNLOADED'), (0, 100, -1, 'DOWNLOADED'),
    (4, 60, 100, 'INTERRUPTED'),
    (3, 60, -1, 'INTERRUPTED'),       # no size known: only the exit code tells of the cut
    (8, 0, -1, 'ERROR'),
    ('stop', 60, 100, 'INTERRUPTED'), ('stop', 60, -1, 'INTERRUPTED'),
])
def test_wget_and_curl(env, module, cls, code, size, remote, expected):
    downloader = getattr(env.imp('iptvdm.' + module), cls)()
    dm = _dm(env, downloader)
    item = _add(env, dm, 'http://a/1.mp4')
    _run(env, dm, item)
    if size:
        _write(item.fileName, size)
    downloader.remoteFileSize = remote
    if code == 'stop':
        dm.stopDownloadItem(item.downloadIdx)
    else:
        downloader._cmdFinished(code)
    assert item.status == getattr(env.STS, expected)
    assert bool(item.errorReason) == (code not in (0, 'stop'))


@pytest.mark.parametrize('module,cls', [('wgetdownloader', 'WgetDownloader'), ('hlsdownloader', 'HLSDownloader')])
def test_stopped_during_the_remux_the_file_is_complete(env, module, cls):
    downloader = getattr(env.imp('iptvdm.' + module), cls)()
    dm = _dm(env, downloader)
    item = _add(env, dm, 'http://a/1.mp4', meta={'e2i_postprocess_ffmpeg': '1'})
    _run(env, dm, item)
    _write(item.fileName, 100)
    downloader.localFileSize, downloader.totalDuration, downloader.downloadDuration = 100, 10, 10
    downloader._cmdFinished(0)
    assert downloader.status == env.STS.POSTPROCESSING
    _write(downloader.tempRemuxPath, 10)
    dm.stopDownloadItem(item.downloadIdx)
    assert item.status == env.STS.DOWNLOADED and os.listdir(env.tmp) == ['Name.mp4']


@pytest.mark.parametrize('code,error,done,expected', [
    (0, 0, 100, 'DOWNLOADED'), (1, 0, 100, 'DOWNLOADED'),
    (0, 403, 100, 'DOWNLOADED'),      # an error hlsdl recovered from
    (0, 0, 95, 'DOWNLOADED'),
    (0, 403, 99, 'INTERRUPTED'), (1, 0, 99, 'INTERRUPTED'), (0, 0, 50, 'INTERRUPTED'),
    ('stop', 0, 99, 'INTERRUPTED'),
])
def test_hlsdl(env, code, error, done, expected):
    downloader = env.imp('iptvdm.hlsdownloader').HLSDownloader()
    dm = _dm(env, downloader)
    item = _add(env, dm, 'http://a/1.m3u8')
    _run(env, dm, item)
    _write(item.fileName, 1000)
    if error:
        downloader._dataAvail('{"error_code":%d, "error_msg":"http"}\n' % error)
    downloader._dataAvail('{"t_d":100,"d_d":%d,"d_s":1000}\n' % done)
    if code == 'stop':
        dm.stopDownloadItem(item.downloadIdx)
    else:
        downloader._cmdFinished(code)
        if downloader.status == env.STS.POSTPROCESSING:
            downloader._cmdFinished(1)  # the remux fails, the file stays as it is
            if downloader.status == env.STS.POSTPROCESSING:
                downloader._cmdFinished(1)
    assert item.status == getattr(env.STS, expected)
    if error and expected == 'INTERRUPTED':
        assert item.errorReason == 'http'


def test_live_hls_recording_stopped_is_finished(env):
    downloader = env.imp('iptvdm.hlsdownloader').HLSDownloader()
    dm = _dm(env, downloader)
    item = _add(env, dm, 'http://a/1.m3u8')
    _run(env, dm, item)
    _write(item.fileName, 1000)
    downloader._dataAvail('{"d_t":"live"}\n{"t_d":0,"d_d":50,"d_s":1000}\n')
    dm.stopDownloadItem(item.downloadIdx)
    assert item.status == env.STS.DOWNLOADED


def test_hlsdl_hands_over_to_ffmpeg_without_its_subtitle_fetch(env):
    downloader = env.imp('iptvdm.hlsdownloader').HLSDownloader()
    dm = _dm(env, downloader)
    item = _add(env, dm, 'http://a/1.m3u8')
    _run(env, dm, item)
    subtitle = os.path.join(env.tmp, 'sub.tmp')
    downloader.subJobs = [{'tmp': subtitle}]
    _write(subtitle, 5)
    downloader._dataAvail('{"error_code":-1, "error_msg":"fmp4-alt-audio"}\n')
    downloader._cmdFinished(1)
    assert downloader.fallback is not None and downloader.subJobs == [] and not os.path.exists(subtitle)
    _write(item.fileName, 1000)
    downloader.fallback.totalDuration, downloader.fallback.downloadDuration = 100, 98
    downloader.fallback._cmdFinished(0)
    assert item.status == env.STS.DOWNLOADED


@pytest.mark.parametrize('code,total,done,live,expected', [
    (0, 100, 98, False, 'DOWNLOADED'), (1, 100, 98, False, 'DOWNLOADED'),
    (0, 100, 60, False, 'INTERRUPTED'), (1, 100, 60, False, 'INTERRUPTED'),
    (0, 0, 60, False, 'DOWNLOADED'),
    (1, 0, 60, False, 'INTERRUPTED'),  # no duration known: only the exit code tells of the cut
    (1, 0, 60, True, 'DOWNLOADED'),    # the end of a live stream
    ('stop', 100, 60, False, 'INTERRUPTED'), ('stop', 0, 60, True, 'DOWNLOADED'),
])
def test_ffmpeg(env, code, total, done, live, expected):
    downloader = env.imp('iptvdm.ffmpegdownloader').FFMPEGDownloader()
    dm = _dm(env, downloader)
    item = _add(env, dm, 'http://a/1.mkv', 'Name.mkv')
    _run(env, dm, item)
    _write(item.fileName, 1000)
    downloader.totalDuration, downloader.downloadDuration, downloader.liveState = total, done, {'live': live}
    if code == 'stop':
        dm.stopDownloadItem(item.downloadIdx)
    else:
        downloader._cmdFinished(code)
    assert item.status == getattr(env.STS, expected)


@pytest.mark.parametrize('code,url,expected', [
    (0, 'rtmp://a/b', 'DOWNLOADED'), (2, 'rtmp://a/b', 'INTERRUPTED'), (2, 'rtmp://a/b live=1', 'DOWNLOADED'),
    ('stop', 'rtmp://a/b', 'INTERRUPTED'),
])
def test_rtmpdump(env, code, url, expected):
    downloader = env.imp('iptvdm.rtmpdownloader').RtmpDownloader()
    dm = _dm(env, downloader)
    item = _add(env, dm, url, 'Name.flv')
    _run(env, dm, item)
    _write(item.fileName, 1000)
    if code == 'stop':
        dm.stopDownloadItem(item.downloadIdx)
    else:
        downloader._cmdFinished(code)
    assert item.status == getattr(env.STS, expected)


@pytest.mark.parametrize('code,expected', [(0, 'DOWNLOADED'), ('stop', 'INTERRUPTED')])
def test_f4mdump(env, code, expected):
    downloader = env.imp('iptvdm.f4mdownloader').F4mDownloader()
    dm = _dm(env, downloader)
    item = _add(env, dm, 'http://a/1.f4m', 'Name.flv')
    _run(env, dm, item)
    _write(item.fileName, 1000)
    downloader._dataAvail('{"total_download_size":1000}\n')
    if code == 'stop':
        dm.stopDownloadItem(item.downloadIdx)
    else:
        downloader._cmdFinished(code)
    assert item.status == getattr(env.STS, expected)


def test_ehls_ends_its_link_process_with_the_download(env):
    downloader = env.imp('iptvdm.ehlsdownloader').EHLSDownloader()
    provider = downloader.EM3U8linkProv
    dm = _dm(env, downloader)
    item = _add(env, dm, 'http://a/1.m3u8', meta={'iptv_refresh_cmd': 'x'})
    _run(env, dm, item)
    downloader._updateEM3U8DataAvail(b'http://b/2.m3u8\n')
    _write(item.fileName, 1000)
    downloader._dataAvail('{"t_d":100,"d_d":100,"d_s":1000}\n')
    downloader._cmdFinished(0)
    provider.sendCtrlC.assert_called_once()
    assert downloader.EM3U8linkProv is None


def test_ehls_stopped_before_it_has_a_link(env):
    downloader = env.imp('iptvdm.ehlsdownloader').EHLSDownloader()
    dm = _dm(env, downloader)
    item = _add(env, dm, 'http://a/1.m3u8', meta={'iptv_refresh_cmd': 'x'})
    _run(env, dm, item)
    dm.stopDownloadItem(item.downloadIdx)
    assert item.status == env.STS.INTERRUPTED and dm.queueUD == [] and dm.queueAA == [item]


@pytest.mark.parametrize('code,size,expected', [(0, 1000, 'DOWNLOADED'), (1, 1000, 'INTERRUPTED'), (1, 0, 'ERROR'), ('stop', 1000, 'INTERRUPTED')])
def test_impersonated_hls(env, code, size, expected):
    module = env.imp('iptvdm.impersonatehlsdownloader')
    downloader = module.ImpersonateHLSDownloader()
    downloader._checkPrerequisites = lambda: ''
    module.getHelperPython = module.getHelperScript = lambda: 'x'
    module.curlimpersonate.getImpersonateBinary = lambda: 'x'
    dm = _dm(env, downloader)
    item = _add(env, dm, 'http://a/1.m3u8', 'Name.ts')
    _run(env, dm, item)
    if size:
        _write(item.fileName, size)
    if code == 'stop':
        dm.stopDownloadItem(item.downloadIdx)
    else:
        downloader._cmdFinished(code)
    assert item.status == getattr(env.STS, expected)


def _dash(env):
    module = env.imp('iptvdm.dashdownloader')
    module.DASHDownloader._load = lambda self, url, filePath, resume, work, stop: None
    downloader = module.DASHDownloader()
    downloader._execute = lambda cmd: None
    return downloader


@pytest.mark.parametrize('how,expected', [('ok', 'DOWNLOADED'), ('fail', 'INTERRUPTED'), ('stop', 'INTERRUPTED')])
def test_dash_the_last_step_decides(env, how, expected):
    downloader = _dash(env)
    dm = _dm(env, downloader)
    item = _add(env, dm, 'http://h/x.mpd', 'Dash.mkv', {'iptv_dash_sel': 'a', 'ff_out_container': 'matroska'})
    _run(env, dm, item)
    state, video, audio = env.DMHelper.dashPartFiles(item.fileName)
    _write(state, 10)
    _write(video, 1000)
    downloader.work.update({'done': 10, 'all': 10, 'bytes': 1000, 'duration': 100, 'result': 'done', 'parts': [(video, 'video', '')]})
    downloader._poll()
    if how == 'stop':
        dm.stopDownloadItem(item.downloadIdx)
    else:
        _write(item.fileName, 1000 if how == 'ok' else 10)
        downloader._cmdFinished(0 if how == 'ok' else 1)
    assert item.status == getattr(env.STS, expected)
    # after a failed or stopped last step "Continue downloading" finds the parts, and "Remove file" takes them along
    assert env.DMHelper.hasDashResumeFile(item.fileName) == (how != 'ok') and dm.ownsFile(item)
    dm.removeDownloadItem(item.downloadIdx)
    assert os.listdir(env.tmp) == []


def test_dash_stopped_by_another_run_of_the_file_reports_its_end(env):
    downloader = _dash(env)
    dm = _dm(env, downloader)
    item = _add(env, dm, 'http://h/x.mpd', 'Dash.mkv', {'iptv_dash_sel': 'a'})
    _run(env, dm, item)
    downloader.work.update({'bytes': 1000, 'result': 'stopped'})
    downloader._poll()
    assert dm.queueUD == [] and item.status == env.STS.INTERRUPTED


def test_dash_error_text_reaches_the_list(env):
    downloader = _dash(env)
    dm = _dm(env, downloader)
    item = _add(env, dm, 'http://h/x.mpd', 'Dash.mkv', {'iptv_dash_sel': 'a'})
    _run(env, dm, item)
    downloader.work.update({'error': 'segment failed (HTTP Error 403)', 'result': 'error'})
    downloader._poll()
    assert item.status == env.STS.ERROR and item.errorReason == 'segment failed (HTTP Error 403)'


#####################################################################
# merge (video + audio of a site)
#####################################################################
def _merge(env):
    return env.imp('iptvdm.mergedownloader').MergeDownloader()


def _addMerge(env, dm, name='Video.mp4', number='1', **meta):
    meta = dict({'audio_url': 'http://h/a%s?clen=400&dur=10' % number, 'video_url': 'http://h/v%s?clen=600&dur=10' % number}, **meta)
    return _add(env, dm, 'merge://audio_url|video_url', name, meta)


def _loadParts(downloader):
    for path, size in zip(downloader.multi['files'], (400, 600)):
        _write(path, size)
    downloader._cmdFinished(0)
    downloader.updateStatistic()
    downloader._cmdFinished(0)


@pytest.mark.parametrize('how,expected', [('ok', 'DOWNLOADED'), ('fail', 'INTERRUPTED'), ('stop', 'INTERRUPTED')])
def test_merge_the_last_step_decides(env, how, expected):
    downloader = _merge(env)
    dm = _dm(env, downloader)
    item = _addMerge(env, dm)
    _run(env, dm, item)
    downloader.updateStatistic()
    for path, size in zip(downloader.multi['files'], (400, 600)):
        _write(path, size)
    # the list window is open: the sizes are read while part 1 loads
    dm.updateDownloadItemsStatus()
    _loadParts(downloader)
    dm.updateDownloadItemsStatus()
    if how == 'stop':
        dm.stopDownloadItem(item.downloadIdx)
    else:
        if how == 'ok':
            _write(downloader.tempMergePath, 1000)
        downloader._cmdFinished(0 if how == 'ok' else 1)
    assert item.status == getattr(env.STS, expected)
    assert os.listdir(env.tmp) == (['Video.mp4'] if how == 'ok' else [])
    assert dm.ownsFile(item) == (how == 'ok')


@pytest.mark.parametrize('names', [('Video.mp4', 'Video.mp4'), ('Video.mp4', 'Chan - Video.mp4')])
def test_two_merges_of_one_title_keep_their_parts(env, names):
    first, second = _merge(env), _merge(env)
    dm = _dm(env, first, second)
    _addMerge(env, dm, names[0], '1', e2i_channel_name='Chan')
    _addMerge(env, dm, names[1], '2', e2i_channel_name='Chan')
    dm.processDQ()
    _write(first.multi['files'][0], 400)
    dm.processDQ()
    assert os.path.isfile(first.multi['files'][0]) and len(dm.queueUD) == 2
    assert os.path.basename(first.filePath) == 'Chan - Video.mp4' and os.path.basename(second.filePath) == 'Chan - Video 2.mp4'


@pytest.mark.parametrize('ext', ['.mp4', '.mkv'])
def test_merge_download_again(env, ext):
    first, again, failing = _merge(env), _merge(env), _merge(env)
    dm = _dm(env, first, again, failing)
    item = _addMerge(env, dm)
    dm.processDQ()
    _loadParts(first)
    _write(first.tempMergePath, 1000)
    if ext == '.mkv':
        # the chapters step names it .mkv
        os.rename(first.tempMergePath, os.path.join(env.tmp, 'Video.mkv'))
        first.postProcessMode = 'chapters'
    first._cmdFinished(0)
    assert _name(item) == 'Video' + ext and item.status == env.STS.DOWNLOADED
    dm.retryDownloadItem(item.downloadIdx)
    dm.processDQ()
    # downloaded for real, the old file stays until the new one is complete
    assert not again.preCheckOnly and dm.queueUD == [item] and os.path.isfile(os.path.join(env.tmp, 'Video' + ext))
    _loadParts(again)
    _write(again.tempMergePath, 777)
    again._cmdFinished(0)
    assert item.status == env.STS.DOWNLOADED and os.listdir(env.tmp) == ['Video.mp4'] and os.path.getsize(item.fileName) == 777
    dm.retryDownloadItem(item.downloadIdx)
    dm.processDQ()
    failing._cmdFinished(8)
    assert os.listdir(env.tmp) == ['Video.mp4'] and _name(item) == 'Video.mp4' and dm.ownsFile(item)


def test_merge_already_there(env):
    dm = _dm(env, _merge(env), _merge(env))
    _write(os.path.join(env.tmp, 'Chan - Video.mp4'), 10)
    item = _addMerge(env, dm, e2i_channel_name='Chan')
    dm.processDQ()
    assert item.status == env.STS.DOWNLOADED and _name(item) == 'Chan - Video.mp4' and not dm.ownsFile(item)
    # the user wants it all the same: a second file
    dm.retryDownloadItem(item.downloadIdx)
    dm.processDQ()
    assert dm.queueUD == [item] and os.path.basename(item.downloader.filePath) == 'Chan - Video 2.mp4'


def test_missing_tool_is_reported(env):
    downloader = env.imp('iptvdm.wgetdownloader').WgetDownloader()
    results = []
    for code, text in ((127, '/bin/sh: /usr/bin/wget: not found'), (0, 'GNU Wget'), (1, 'BusyBox usage'), (1, '')):
        downloader._checkWorkingCallBack(lambda sts, reason: results.append(sts), code, text)
    assert results == [False, True, True, False]


def test_the_cover_of_a_download_gives_up_soon(env, monkeypatch):
    downloader = env.imp('iptvdm.wgetdownloader').WgetDownloader()
    downloader.allowFinalRename, downloader.sidecarImg = True, 'http://a/x.jpg'
    commands = []
    monkeypatch.setattr(env.helpers, 'executeConsoleCmd', lambda console, cmd: commands.append(cmd))
    downloader._startImgSidecarDownload(os.path.join(env.tmp, 'x.mp4'))
    assert ' -T 20 ' in commands[0] and ' -t 2 ' in commands[0]


#####################################################################
# TorrServer
#####################################################################
@pytest.mark.parametrize('screenOpen,onTv,setting,stopped', [(False, False, True, 1), (True, False, True, 0), (False, True, True, 0), (False, False, False, 0)])
def test_the_last_download_ends_the_torrserver(env, monkeypatch, screenOpen, onTv, setting, stopped):
    calls = []
    torrserver = types.ModuleType('torrserver')
    torrserver.getBaseUrl = lambda: 'http://127.0.0.1:8090'
    torrserver.stopOwnServer = lambda: calls.append(1)
    monkeypatch.setitem(sys.modules, PKG + '.libs.torrserver', torrserver)
    monkeypatch.setattr(sys.modules[PKG + '.libs'], 'torrserver', torrserver, raising=False)
    env.config.torrserver_stop_on_exit.value = setting
    monkeypatch.setattr(env.imp('web.settings'), 'playingOnTv', onTv)
    env.asynccall.gMainFunctionsQueueTab[0] = types.SimpleNamespace(procFun=(lambda item: None) if screenOpen else None)
    downloaders = [_Downloader(env), _Downloader(env)]
    dm = _dm(env, *downloaders)
    _add(env, dm, 'http://127.0.0.1:8090/stream?x', 'A.mp4')
    _add(env, dm, 'http://a/2.mp4', 'B.mp4')
    dm.processDQ()
    downloaders[0].finish(env.STS.DOWNLOADED)
    assert calls == []
    dm.processDQ()
    downloaders[1].finish(env.STS.DOWNLOADED)
    assert len(calls) == stopped


def test_the_torrserver_ends_with_a_batch_item_whose_link_was_never_looked_up(env, monkeypatch):
    # the closed screen left it running for this item
    calls = []
    torrserver = types.ModuleType('torrserver')
    torrserver.stopOwnServer = lambda: calls.append(1)
    monkeypatch.setitem(sys.modules, PKG + '.libs.torrserver', torrserver)
    monkeypatch.setattr(sys.modules[PKG + '.libs'], 'torrserver', torrserver, raising=False)
    env.config.torrserver_stop_on_exit.value = True
    env.asynccall.gMainFunctionsQueueTab[0] = types.SimpleNamespace(procFun=None)
    dm = _dm(env)

    def batchItem():
        item = env.api.DMItem('', env.tmp + '/A')
        item.batchSource = {'host': 'x', 'title': 'A', 'file': env.tmp + '/A', 'type': 'VIDEO'}
        dm.addToDQueue(item)
        return item
    item = batchItem()
    dm.deleteDownloadItem(item.downloadIdx)
    assert len(calls) == 1
    item = batchItem()
    dm.queueDQ.remove(item)
    dm.queueRS.append(item)
    dm._endResolve(item, [], 'No valid links available.')
    assert len(calls) == 2
    # removing a finished row of the list is not the end of the queue
    dm.deleteDownloadItem(item.downloadIdx)
    assert len(calls) == 2


def test_the_debug_log_gets_no_logins(env, monkeypatch):
    dh, logged = env.imp('iptvdm.iptvdh'), []
    monkeypatch.setattr(dh, 'printDBG', logged.append)
    url = env.strwithmeta('https://cdn/x.mp4', {'Authorization': 'Bearer SECRET2', 'User-Agent': 'UA'})
    dh.DMHelper.getDownloaderParamFromUrlWithMeta(url)
    params = {'headers': [], 'Authorization': 'Bearer SECRET2', 'User-Agent': 'UA'}
    commands = [dh.DMHelper.getBaseWgetCmd(params), dh.DMHelper.getBaseCurlCmd(params)]
    # the command itself is not changed
    assert all('SECRET2' in cmd for cmd in commands)
    text = str(logged)
    assert 'cdn/x.mp4' in text and 'Authorization' in text
    assert 'SECRET2' not in text


#####################################################################
# the list screen
#####################################################################
class _Session(object):
    def __init__(self):
        self.opened = []

    def open(self, screen, *args, **kwargs):
        self.opened.append((None, args, kwargs))

    def openWithCallback(self, callback, screen, *args, **kwargs):
        self.opened.append((callback, args, kwargs))


class _List(object):
    def __init__(self):
        self.index = 0

    def getIndex(self):
        return self.index

    def setIndex(self, index):
        self.index = index

    def setList(self, rows):
        self.rows = rows


def _screen(env, dm):
    ui = env.imp('iptvdm.iptvdmui')

    class Widget(ui.IPTVDMWidget):
        def __init__(self):
            self.widgets = {'downloadlist': _List(), 'key_blue': MagicMock()}
            self.session, self.DM = _Session(), dm
            self.localMode = self.iptvclosing = self.selectMode = self.reorderingMode = self.duringMoving = False
            self.markedItems, self.localFiles, self.currList = set(), [], dm.getList()
            self.dictPIX, self.selectMarkPIX, self.movingDownloadIdx = {}, 'mark', None

        def __del__(self):
            pass

        def __getitem__(self, key):
            return self.widgets[key]

        def updateLcd(self):
            pass

    popups = []
    ui.openChoiceBox = lambda session, params, callback=None: popups.append((params, callback))
    ui.IPTVChoiceBoxItem = lambda name='', privateData=None: types.SimpleNamespace(name=name, privateData=privateData)
    widget = Widget()
    widget.popups = popups
    return widget


def _choose(widget, action):
    # the entry of the popup opened last
    params, callback = widget.popups.pop()
    callback([option for option in params['options'] if option.privateData[0] == action][0])


def _actions(widget, item):
    return [option[1] for option in widget._itemActionOptions(item)]


def _twoDone(env):
    downloaders = [_Downloader(env), _Downloader(env)]
    dm = _dm(env, *downloaders)
    items = [_add(env, dm, 'http://a/%d.mp4' % idx, 'V%d.mp4' % idx) for idx in (1, 2)]
    for downloader in downloaders:
        dm.processDQ()
        downloader.finish(env.STS.DOWNLOADED)
    return dm, items


def test_menu_action_hits_the_item_it_was_opened_for(env):
    dm, (first, second) = _twoDone(env)
    widget = _screen(env, dm)
    widget.menu_pressed()
    # the list changes behind the popup: the marked row shows another download now
    dm.queueAA.reverse()
    widget.reloadList(True)
    assert widget.getSelItem() is second
    _choose(widget, 'remove')
    # "Remove file" asks first, and the question is about the right file
    callback, args, kwargs = widget.session.opened.pop()
    assert 'V1.mp4' in args[0] and kwargs['default'] is False and len(os.listdir(env.tmp)) == 2
    callback(False)
    assert len(os.listdir(env.tmp)) == 2
    callback(True)
    assert os.listdir(env.tmp) == ['V2.mp4'] and dm.queueAA == [second]
    # the item is gone: nothing happens to its neighbour
    callback(True)
    assert os.listdir(env.tmp) == ['V2.mp4']


def test_rename_hits_the_item_and_makes_a_file_name(env):
    dm, (first, second) = _twoDone(env)
    widget = _screen(env, dm)
    widget.menu_pressed()
    _choose(widget, 'rename')
    dm.queueAA.reverse()
    widget.reloadList(True)
    callback = widget.session.opened.pop()[0]
    callback('A/B: new')
    assert sorted(os.listdir(env.tmp)) == ['A-B- new.mp4', 'V2.mp4']
    assert _name(first) == 'A-B- new.mp4' and dm.ownsFile(first)
    callback('V2')
    assert sorted(os.listdir(env.tmp)) == ['A-B- new.mp4', 'V2.mp4']


def test_marks_belong_to_items_not_to_names(env):
    failed, good = _Downloader(env, write=False, size=0), _Downloader(env)
    dm = _dm(env, failed, good)
    first = _add(env, dm, 'http://a/1.mp4')
    dm.processDQ()
    failed.finish(env.STS.ERROR)
    second = _add(env, dm, 'http://b/2.mp4')
    dm.processDQ()
    good.finish(env.STS.DOWNLOADED)
    widget = _screen(env, dm)
    assert _actions(widget, first) == ['retry', 'delet'] and 'remove' in _actions(widget, second)
    widget.selectMode = True
    widget._toggleSelectMark()
    assert widget._getMarkedRows() == [first]
    widget._removeMarkedConfirmed(True)
    assert dm.queueAA == [second] and os.path.isfile(second.fileName)


def test_actions_without_a_file(env):
    stopped = _Downloader(env, write=False, size=0)
    dm = _dm(env, stopped)
    item, waiting = _add(env, dm, 'http://a/1.mp4'), _add(env, dm, 'http://a/2.mp4')
    widget = _screen(env, dm)
    assert _actions(widget, waiting) == ['move', 'delet']
    dm.processDQ()
    dm.stopDownloadItem(item.downloadIdx)
    # nothing to play, to continue or to remove from the disk
    assert _actions(widget, item) == ['retry', 'delet']


def test_archive(env):
    dm, (first, second) = _twoDone(env)
    widget = _screen(env, dm)
    for name in ('Old.mp4', 'Run.iptv.merge.tmp.mp4', 'Run.iptv.remux.tmp.mkv', 'Old.txt'):
        open(os.path.join(env.tmp, name), 'w').close()
    assert widget._getArchiveFilePath('Old.mp4') and not widget._getArchiveFilePath('Old.txt')
    # the output of a running mux is no entry
    assert not widget._getArchiveFilePath('Run.iptv.merge.tmp.mp4') and not widget._getArchiveFilePath('Run.iptv.remux.tmp.mkv')
    widget.localMode = True
    widget.localFiles = [env.api.DMItemBase('', os.path.join(env.tmp, name)) for name in ('Old.mp4', 'V1.mp4')]
    for item in widget.localFiles:
        item.downloadIdx = -1
    # a file of the download list goes with its row there only
    assert widget._removeItem(widget.localFiles[1]) is False and os.path.isfile(first.fileName)
    widget.menu_pressed()
    widget['downloadlist'].index = 1
    _choose(widget, 'remove')
    widget.session.opened.pop()[0](True)
    assert not os.path.exists(os.path.join(env.tmp, 'Old.mp4')) and len(widget.localFiles) == 1
