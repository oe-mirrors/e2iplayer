# Offline test of the worker threads (components/asynccall.py), the error of the last host request
# (components/iptvplayerinit.py) and of the methods of the main screen that end a running host request. The two modules
# are the real ones with real threads, the methods are taken out of iptvplayerwidget.py (the rest needs Enigma2).
import ast
import importlib.util
import os
import sys
import threading
import time
import types

import pytest

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "IPTVPlayer")
# kill() ends a thread with SystemExit
pytestmark = pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
BASE = "Plugins.Extensions.IPTVPlayer"


class _System(object):
    # iptv_system: the program of iptv_execute, runs in the main thread
    running = []

    def __init__(self, cmd, callBackFun, outErrors='ignore'):
        self.cmd = cmd
        self.callBackFun = callBackFun
        self.killedBy = None
        _System.running.append(self)

    def kill(self):
        self.killedBy = threading.current_thread()


@pytest.fixture
def mods():
    saved = dict(sys.modules)
    _System.running = []
    for name in ("Plugins", "Plugins.Extensions", BASE, BASE + ".components", BASE + ".tools"):
        sys.modules[name] = types.ModuleType(name)
    sys.modules[BASE]._ = lambda txt: txt
    sys.modules[BASE + ".__init__"] = sys.modules[BASE]
    tools = types.ModuleType(BASE + ".tools.iptvtools")
    tools.printDBG = tools.printExc = lambda *a, **k: None
    tools.iptv_system = _System
    sys.modules[tools.__name__] = tools
    loaded = types.SimpleNamespace()
    for name in ("iptvplayerinit", "asynccall"):
        fullName = "%s.components.%s" % (BASE, name)
        spec = importlib.util.spec_from_file_location(fullName, os.path.join(ROOT, "components", name + ".py"))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[fullName] = mod
        spec.loader.exec_module(mod)
        setattr(loaded, name, mod)
    loaded.queue = loaded.asynccall.gMainFunctionsQueueTab[0] = loaded.asynccall.CFunctionProxyQueue(types.SimpleNamespace(in_exec=True))
    yield loaded
    sys.modules.clear()
    sys.modules.update(saved)


def _within(seconds, fnc):
    # fnc in a thread of its own: a deadlock fails the test instead of hanging it
    done = []
    thread = threading.Thread(target=lambda: done.append(fnc()), daemon=True)
    thread.start()
    thread.join(seconds)
    assert done, "blocked"
    return done[0]


def _waitFor(condition, seconds=5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.005)
    return False


def test_failing_callback_does_not_lock_the_call(mods):
    def callback(ret):
        raise ValueError(ret)
    call = mods.asynccall.AsyncCall(lambda: 1, callback)
    call()
    assert _waitFor(lambda: not call.isAlive())
    assert call.isFinished()
    assert _within(3, call.getExceptStack) == ''
    assert _within(3, call.kill) is False


def test_failing_call_keeps_its_traceback(mods):
    results = []

    def work():
        raise ValueError('no page')
    call = mods.asynccall.AsyncCall(work, results.append)
    call()
    assert _waitFor(lambda: not call.isAlive())
    assert not call.isFinished() and 'no page' in call.getExceptStack() and results == []


def test_kill_does_not_wait_for_a_blocked_thread(mods):
    release = threading.Event()
    results = []

    def work():
        release.wait(10)   # like a socket: SystemExit only comes when the call returns
        return 1
    call = mods.asynccall.AsyncCall(work, results.append)
    call()
    start = time.monotonic()
    assert call.kill() is True
    assert call.kill() is True
    assert time.monotonic() - start < 0.6
    assert call.isAlive()
    release.set()
    call.join(5)
    assert not call.isAlive() and results == []


def test_no_result_after_kill(mods):
    # kill() while results arrive: either the result was there before kill() or it never comes
    for _round in range(100):
        results = []
        call = mods.asynccall.AsyncCall(lambda: time.sleep(0.0005), results.append)
        call()
        if _round % 2:
            time.sleep(0.0005)
        _within(3, call.kill)
        count = len(results)
        call.join(3)
        assert len(results) == count


def test_kill_leaves_a_protected_block_to_its_end(mods):
    entered, release, results = threading.Event(), threading.Event(), []

    def work():
        mods.asynccall.SetThreadKillable(False)
        entered.set()
        release.wait(5)
        results.append('written')
        mods.asynccall.SetThreadKillable(True)
        results.append('after')
    call = mods.asynccall.AsyncCall(work)
    call()
    assert entered.wait(5)
    assert call.kill() is True
    release.set()
    call.join(5)
    assert results == ['written']


def _executeInWorker(mods):
    rets = []
    call = mods.asynccall.AsyncCall(lambda: rets.append(mods.asynccall.iptv_execute()('ffmpeg')))
    call()
    assert _waitFor(lambda: not mods.queue.isQueueEmpty())
    return call, rets


def test_program_is_ended_in_the_main_thread(mods):
    # the group search ends its helpers from a worker thread
    call, rets = _executeInWorker(mods)
    mods.queue.processQueue()
    program = _System.running[0]
    assert _within(3, call.kill) is True
    assert program.killedBy is None
    mods.queue.processQueue()
    assert program.killedBy is threading.current_thread()
    call.join(5)
    assert not call.isAlive()
    # a program that has ended by itself meanwhile
    call, rets = _executeInWorker(mods)
    mods.queue.processQueue()
    execute = call.Thread._iptvplayer_ext['iptv_execute']
    _within(3, execute.terminate)
    _System.running[1].callBackFun(0, 'out')
    mods.queue.processQueue()
    call.join(5)
    assert rets == [{'sts': True, 'code': 0, 'data': 'out'}] and _System.running[1].killedBy is None


def test_program_is_ended_at_once_from_the_main_thread(mods):
    call, rets = _executeInWorker(mods)
    mods.queue.processQueue()
    assert call.kill() is True
    assert _System.running[0].killedBy is threading.current_thread()
    call.join(5)
    assert not call.isAlive()


def test_cleared_queue_answers_the_waiting_threads(mods):
    # E2iPlayer is closed: a thread of the web interface waits for the main thread
    call, rets = _executeInWorker(mods)
    errors = []

    def ask():
        try:
            mods.asynccall.MainSessionWrapper().waitForFinishOpen('MessageBox', 'text')
        except RuntimeError as e:
            errors.append(e)
    question = mods.asynccall.AsyncCall(ask)
    question()
    assert _waitFor(lambda: len(mods.queue.Queue) == 2)
    mods.queue.clearQueue()
    call.join(5)
    question.join(5)
    assert not call.isAlive() and not question.isAlive()
    assert rets == [{'sts': False, 'code': -1, 'data': ''}] and len(errors) == 1


def test_last_host_error_belongs_to_the_request(mods):
    init = mods.iptvplayerinit
    init.SetIPTVPlayerLastHostError('login needed')
    # a background job (cover, trailer, suggestions) keeps the message of the host
    mods.asynccall.AsyncMethod(lambda: None)().join(5)
    assert init.GetIPTVPlayerLastHostError(False) == 'login needed'
    # a thread that runs a host for the web interface has its own
    seen = []

    def webRequest():
        seen.append(init.GetIPTVPlayerLastHostError())
        init.SetIPTVPlayerLastHostError('web error')
        seen.append(init.GetIPTVPlayerLastHostError())
        seen.append(init.GetIPTVPlayerLastHostError())
    thread = threading.Thread(target=webRequest)
    thread.e2iWebNotices = []
    thread.start()
    thread.join(5)
    assert seen == ['', 'web error', '']
    assert init.GetIPTVPlayerLastHostError(False) == 'login needed'
    # the next request of the screen starts without one
    mods.asynccall.AsyncMethod(lambda: None, lambda thread, ret: None, True)()
    assert init.GetIPTVPlayerLastHostError() == ''


###################################################
# the main screen
###################################################
METHODS = ("_abortHostCall", "_resetHostSelection", "_requestAbortedList", "_abortedListCallback", "back_pressed", "isInWorkThread",
           "callbackGetList", "doProcessProxyQueueItem", "stopTorrServer", "_updateRowMarkers", "_readDownloadMarkers", "applyDownloadMarkers")


class _Row(object):
    def __init__(self, name, state=''):
        self.name, self.downloadState = name, state
        self.type, self.itemIdx, self.isGoodForFavourites, self.isFavourite = 'video', -1, False, False


class _Paging(object):
    def __init__(self):
        self.page = 5

    def presetJumpPage(self, page):
        self.page = page


def _screen(mods, **scope):
    with open(os.path.join(ROOT, "components", "iptvplayerwidget.py"), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    nodes = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name in METHODS]
    assert len(nodes) == len(METHODS)
    setting = types.SimpleNamespace(value=True)
    plugin = types.SimpleNamespace(torrserver_stop_on_exit=setting, hostfavourites=setting, mark_favourite_items=types.SimpleNamespace(value=False), mark_downloaded_items=setting)
    names = {"asynccall": mods.asynccall, "iptvpaging": _Paging(), "_": lambda t: t, "printDBG": lambda *a: None, "printExc": lambda *a: None,
             "CDisplayListItem": lambda: None, "RetHost": types.SimpleNamespace(OK='OK'), "SetBackgroundThreadExc": lambda: None, "gDownloadManager": None,
             "config": types.SimpleNamespace(plugins=types.SimpleNamespace(iptvplayer=plugin))}
    names["boundFunction"] = None
    names.update(scope)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "iptvplayerwidget.py", "exec"), names)
    cls = type("Screen", (dict,), {name: names[name] for name in METHODS})
    screen = cls()
    screen.names = names
    screen.shown = []
    screen.status = []
    screen.reloadList = screen.shown.append
    screen.setStatusTex = screen.status.append
    screen.stopAutoPlaySequencer = lambda: False
    screen.handleHostError = lambda: screen.shown.append('crash')
    screen.selectMode, screen.visible, screen.hostName, screen.workThread = False, True, 'xxx', None
    mods.queue.setProcFun(screen.doProcessProxyQueueItem)
    return screen


def _request(mods, screen, fnc):
    screen.workThread = mods.asynccall.AsyncMethod(fnc, lambda thread, ret: screen.callbackGetList({}, thread, ret), True)()
    return screen.workThread


def test_another_host_drops_the_running_request(mods):
    screen = _screen(mods)
    release = threading.Event()
    call = _request(mods, screen, lambda: release.wait(5))
    screen._resetHostSelection()
    assert screen.workThread is None and screen.names["iptvpaging"].page is None
    release.set()
    call.join(5)
    mods.queue.processQueue()
    assert screen.shown == []
    # the result is in the queue already
    screen.names["iptvpaging"].page = 5
    call = _request(mods, screen, lambda: 'old list')
    assert _waitFor(lambda: not mods.queue.isQueueEmpty())
    screen._resetHostSelection()
    mods.queue.processQueue()
    assert screen.shown == []
    # the request of the new host
    call = _request(mods, screen, lambda: 'new list')
    assert _waitFor(lambda: not mods.queue.isQueueEmpty())
    mods.queue.processQueue()
    assert screen.shown == [{'add_param': {}, 'ret': 'new list'}]


def test_exit_asks_for_the_aborted_list_after_the_call_has_ended(mods):
    screen = _screen(mods)
    log = []
    release = threading.Event()

    def search():
        try:
            release.wait(5)
        finally:
            log.append('search ended')

    def getAbortedList():
        log.append('list asked')
        return types.SimpleNamespace(status='OK', value=[1])
    screen.host = types.SimpleNamespace(getAbortedList=getAbortedList)
    _request(mods, screen, search)
    start = time.monotonic()
    screen.back_pressed()
    assert time.monotonic() - start < 0.5   # the screen does not wait for the thread
    assert screen.status == ['Operation aborted!'] and screen.workThread is not None
    release.set()
    assert _waitFor(lambda: not mods.queue.isQueueEmpty())
    mods.queue.processQueue()
    assert log == ['search ended', 'list asked'] and len(screen.shown) == 1


@pytest.mark.parametrize("queues, stopped", [
    (([], [], []), True),
    ((['http://127.0.0.1:8090/a'], [], []), False),
    (([], ['http://127.0.0.1:8090/a'], []), False),
    (([], [], ['http://127.0.0.1:8090/a']), False),
    (([], [''], []), False),   # a row of a batch: its link is not known yet
    ((['http://x/a.mp4'], ['http://x/b.mp4'], []), True),
])
def test_torrserver_runs_while_a_download_needs_it(mods, monkeypatch, queues, stopped):
    calls = []
    torrserver = types.SimpleNamespace(getBaseUrl=lambda: 'http://127.0.0.1:8090', stopOwnServer=lambda: calls.append(1))
    libs = types.ModuleType(BASE + ".libs")
    libs.torrserver = torrserver
    monkeypatch.setitem(sys.modules, libs.__name__, libs)
    lists = [[types.SimpleNamespace(url=url) for url in urls] for urls in queues]
    manager = types.SimpleNamespace(queueUD=lists[0], queueDQ=lists[1], queueRS=lists[2])
    _screen(mods, gDownloadManager=manager).stopTorrServer()
    assert bool(calls) is stopped


def test_download_markers_come_from_a_thread(mods):
    readBy = []

    def getState(key, activeKeys=()):
        readBy.append(threading.current_thread())
        return 'done' if key == 'a' else ''
    downloaded = types.SimpleNamespace(STATE_NONE='', STATE_ACTIVE='active', STATE_DONE='done', getState=getState,
                                       getItemKey=lambda host, url, name: name)
    manager = types.SimpleNamespace(getActiveItemKeys=lambda: {'c'})
    screen = _screen(mods, CDisplayListItem=_Row, iptvdownloaded=downloaded, gDownloadManager=manager)
    drawn = []
    screen["list"] = types.SimpleNamespace(l=types.SimpleNamespace(invalidate=lambda: drawn.append(1)))
    screen.host, screen.hostFavTypes = None, []
    screen.isDownloadableType = lambda type: True
    screen._getRowSource = lambda idx, item: ('xxx', 'url')
    # b: downloaded before and removed; d: its download was cancelled
    rows = screen.currList = [_Row('a'), _Row('b', 'done'), _Row('c'), _Row('d', 'active')]
    screen._updateRowMarkers()
    assert [row.downloadState for row in rows] == ['', 'done', 'active', '']
    assert _waitFor(lambda: not mods.queue.isQueueEmpty())
    mods.queue.processQueue()
    assert [row.downloadState for row in rows] == ['done', '', 'active', ''] and drawn == [1]
    assert threading.current_thread() not in readBy
    # the list was replaced before the answer came
    rows[0].downloadState = ''
    screen._updateRowMarkers()
    assert _waitFor(lambda: not mods.queue.isQueueEmpty())
    screen.currList = []
    screen._updateRowMarkers()
    mods.queue.processQueue()
    assert rows[0].downloadState == '' and drawn == [1]


class _Pump(object):
    # enigma.ePythonMessagePump: send() from any thread, the main loop calls recv_msg later
    def __init__(self):
        self.recv_msg = self
        self.sent = []

    def send(self, msg):
        self.sent.append(msg)


@pytest.fixture
def pump(mods):
    enigma = types.ModuleType("enigma")
    enigma.ePythonMessagePump = _Pump
    sys.modules["enigma"] = enigma
    sys.modules[BASE + ".tools.iptvtools"].eConnectCallback = lambda signal, fnc: fnc
    return mods


def test_queue_wakes_the_main_thread_once_per_round(pump):
    woken = []
    pump.queue.addToQueue('early', [None, 0])   # nobody waits yet
    pump.queue.setWakeFun(lambda: woken.append(1))
    threads = [threading.Thread(target=pump.queue.addToQueue, args=('x', [None, num])) for num in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert pump.queue.wakePump.sent == [0] and not woken
    pump.queue.wakePump_conn(0)
    assert woken == [1]
    pump.queue.addToQueue('x', [None, 1])
    assert pump.queue.wakePump.sent == [0, 0]


def test_closed_screen_is_not_woken(pump):
    woken = []
    pump.queue.setWakeFun(lambda: woken.append(1))
    first = pump.queue.wakePump
    pump.queue.addToQueue('x', [None, 1])
    pump.queue.setWakeFun(None)
    pump.queue.wakePump_conn(0)   # sent before the screen closed
    pump.queue.addToQueue('x', [None, 2])
    assert not woken and first.sent == [0]
    # opened again: the same pump
    pump.queue.setWakeFun(lambda: woken.append(1))
    pump.queue.addToQueue('x', [None, 3])
    assert pump.queue.wakePump is first and first.sent == [0, 0]


def test_queue_works_without_message_pump(mods):
    sys.modules["enigma"] = types.ModuleType("enigma")
    mods.queue.setWakeFun(lambda: None)
    mods.queue.addToQueue('x', [None, 1])
    assert mods.queue.wakePump is None and mods.queue.peekClientFunName() == 'x'
