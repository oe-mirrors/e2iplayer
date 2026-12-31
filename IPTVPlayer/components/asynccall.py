# -*- coding: utf-8 -*-

###################################################
# LOCAL import
###################################################
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import SetIPTVPlayerLastHostError
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import iptv_system, printDBG, printExc
###################################################
# FOREIGN import
###################################################
import threading
import traceback
try:
    import ctypes
except Exception:
    pass
###################################################

gMainThreadId = None


def IsMainThread():
    return gMainThreadId == threading.current_thread()


def SetMainThreadId(mainThreadId=None):
    global gMainThreadId
    if mainThreadId is None:
        gMainThreadId = threading.current_thread()
    else:
        gMainThreadId = mainThreadId


def IsThreadTerminated():
    # this function shall be called only from working thread
    # NOT from main thread
    terminated = True
    try:
        thread = threading.current_thread()
        with thread._iptvplayer_ext['kill_lock']:
            terminated = thread._iptvplayer_ext['terminated']
    except Exception:
        printExc()
    return terminated


def SetThreadKillable(killable):
    # this function shall be called only from working thread
    # NOT from main thread
    terminated = False
    try:
        thread = threading.current_thread()
        with thread._iptvplayer_ext['kill_lock']:
            if not killable:
                thread._iptvplayer_ext['killable'] = killable
            terminated = thread._iptvplayer_ext['terminated']
            thread._iptvplayer_ext['killable'] = killable
    except Exception:
        # This is used to catch exceptions like:
        # thread do not have member _iptvplayer_ext
        printExc()

    if terminated:
        # there was request to terminate this
        # thread as soon as possible
        raise SystemExit(-1)


gMainFunctionsQueueTab = [None, None]


class AsyncCall(object):
    # seconds kill() waits for the thread: most callers are the GUI thread, which stands still meanwhile
    KILL_WAIT = 0.05

    def __init__(self, fnc, callback=None, callbackWithThreadID=False):
        printDBG("AsyncCall.__init__ [%s]---" % fnc.__name__)
        self.Callable = fnc
        self.Callback = callback
        self.CallbackWithThreadID = callbackWithThreadID

        self.mainLock = threading.Lock()
        self.finished = False
        self.killed = False
        self.Thread = None
        self.exceptStack = ''

    def __del__(self):
        printDBG("AsyncCall.__del__ ---")

    def __call__(self, *args, **kwargs):
        if self.CallbackWithThreadID:
            # a host request of a screen; a background job (cover, trailer ...) leaves the host's error alone
            SetIPTVPlayerLastHostError()
        self.Thread = threading.Thread(target=self.run, name=self.Callable.__name__, args=args, kwargs=kwargs)
        self.Thread._iptvplayer_ext = {'kill_lock': threading.Lock(), 'killable': True, 'terminated': False, 'iptv_execute': None}
        self.Thread.start()
        return self

    def isFinished(self):
        return self.finished

    def isAlive(self):
        return None is not self.Thread and self.Thread.is_alive()

    def join(self, timeout=None):
        thread = self.Thread
        if thread is not None:
            thread.join(timeout)

    def _kill(self):
        bRet = False
        if None is not self.Thread:
            try:
                thread_id = None
                # do we have it cached?
                if hasattr(self.Thread, "_thread_id"):
                    thread_id = self.Thread._thread_id

                if hasattr(self.Thread, "native_id"):
                    thread_id = self.Thread.native_id

                # no, look for it in the _active dict
                for tid, tobj in list(threading._active.items()):
                    if tobj is self.Thread:
                        thread_id = tid
                if None is not thread_id:
                    res = ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_long(thread_id), ctypes.py_object(SystemExit))
                    if res == 0:
                        printDBG("AsyncCall._kill *** invalid thread id")
                    elif res != 1:
                        # "if it returns a number greater than one, you're in trouble,
                        # and you should call it again with exc=NULL to revert the effect"
                        ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_long(thread_id), None)
                        printDBG("AsyncCall._kill *** PyThreadState_SetAsyncExc failed")
                    else:
                        bRet = True
                        printDBG("AsyncCall._kill *** KILL OK")
            except Exception:
                printDBG("AsyncCall._kill *** exception")
        return bRet

    def kill(self):
        bRet = False

        printDBG("THREAD KILL >>>")

        if self.killed:
            # the SystemExit sent before can hit run() right after it took mainLock, which then stays locked
            return True

        killable = True
        try:
            thread = self.Thread
            if thread:
                with thread._iptvplayer_ext['kill_lock']:
                    killable = thread._iptvplayer_ext['killable']
                    thread._iptvplayer_ext['terminated'] = True
                thread = None
                if not killable:
                    # if thread was marked as not killable then thread will
                    # finish it self, after exist from not killable block
                    return True
        except Exception:
            thread = None
            printExc()

        # we will kill this thread, so we need clear
        # resource which it allocated
        with self.mainLock:
            thread = self.Thread
            if thread:
                if thread._iptvplayer_ext['iptv_execute'] is not None:
                    try:
                        thread._iptvplayer_ext['iptv_execute'].terminate()
                        thread._iptvplayer_ext['iptv_execute'] = None
                    except Exception:
                        printExc()

                self.Callback = None
                if self.finished is False:
                    self.killed = True
                    if thread.is_alive():
                        self._kill()
                    bRet = True

        if bRet:
            # not longer: a thread inside a blocking call ends whenever that call returns
            thread.join(self.KILL_WAIT)

        return bRet

    def getExceptStack(self):
        return self.exceptStack

    def run(self, *args, **kwargs):
        try:
            result = self.Callable(*args, **kwargs)
        except Exception:
            self.exceptStack = traceback.format_exc()
            printDBG(">> %s" % self.exceptStack)
            return

        # the callback runs with the lock: after kill() no result comes any more
        with self.mainLock:
            self.finished = True
            try:
                if self.Callback:
                    if self.CallbackWithThreadID:
                        printDBG(">> self[%r] [%r]" % (self, self.CallbackWithThreadID))
                        self.Callback(self, result)
                    else:
                        self.Callback(result)
            except Exception:
                printExc()

            self.Thread = None
            self.Callable = None
            self.Callback = None
            self.CallbackWithThreadID = None


class AsyncMethod(object):
    def __init__(self, fnc, callback=None, callbackWithThreadID=False):
        printDBG("AsyncMethod.__init__ ---")
        self.Callable = fnc
        self.Callback = callback
        self.CallbackWithThreadID = callbackWithThreadID

    def __del__(self):
        printDBG("AsyncMethod.__del__ ---")

    def __call__(self, *args, **kwargs):
        fnc = self.Callable
        callback = self.Callback
        callbackWithThreadID = self.CallbackWithThreadID
        self.Callable = None
        self.Callback = None
        self.CallbackWithThreadID = None
        return AsyncCall(fnc, callback, callbackWithThreadID)(*args, **kwargs)


class Delegate(object):
    def __init__(self, proxyFunctionQueue, fnc):
        self.function = fnc
        self.proxyQueue = proxyFunctionQueue
        self.event = threading.Event()
        self.returnValues = None

    def __call__(self, *args, **kwargs):
        if self.proxyQueue:
            if self.proxyQueue.mainThreadName != threading.current_thread().name:
                self.event.clear()

                item = CPQItemDelegate(self.function, args, kwargs, self.finished)
                self.proxyQueue.addItemQueue(item)

                self.event.wait()
                returnValues = self.returnValues
                self.returnValues = None
                return returnValues
            else:
                raise RuntimeError("Delegate cannot be used in MainThread!")

    def finished(self, *args):
        self.returnValues = args
        self.event.set()

    # def __del__(self):
    #    printDBG("Delegate.__del__ ---")


class DelegateToMainThread(Delegate):
    def __init__(self, fnc, mainThreadIdx=0):
        Delegate.__init__(self, gMainFunctionsQueueTab[mainThreadIdx], fnc)

    # def __del__(self):
    #    printDBG("DelegateToMainThread.__del__ ---")


class MainSessionWrapper(object):
    '''
    MainSessionWrapper
    can be used only from other thread then MainThread.
    '''
    WAIT_RET = "WaitForFinish"

    def __init__(self, mainThreadIdx=0):
        self.retVal = None
        self.event = threading.Event()
        self.mainThreadIdx = mainThreadIdx

    @staticmethod
    def _webNotices():
        # a host running for the web interface: its web worker thread collects the messages
        # (web/webThreads.py) - a screen on the TV would wait for a remote control nobody holds
        return getattr(threading.current_thread(), 'e2iWebNotices', None)

    @staticmethod
    def _addWebNotice(notices, args, kwargs):
        screen = args[0] if args else None
        screenName = getattr(screen, '__name__', str(screen))
        text = args[1] if len(args) > 1 else kwargs.get('text', '')
        if not isinstance(text, str):
            text = ''
        notices.append({'screen': screenName, 'text': text})
        # MessageBox answers "no", anything else (captcha, choice box ...) counts as cancelled
        return (False,) if screenName == 'MessageBox' else (None,)

    def open(self, *args, **kwargs):
        notices = self._webNotices()
        if notices is not None:
            self._addWebNotice(notices, args, kwargs)
            return
        DelegateToMainThread(self._open, self.mainThreadIdx)(*args, **kwargs)

    def _open(self, session, *args, **kwargs):
        session.open(*args, **kwargs)

    def waitForFinishOpen(self, *args, **kwargs):
        notices = self._webNotices()
        if notices is not None:
            return self._addWebNotice(notices, args, kwargs)
        self.event.clear()
        tmpRet = DelegateToMainThread(self._waitForFinishOpen, self.mainThreadIdx)(*args, **kwargs)
        if tmpRet and tmpRet[0] == MainSessionWrapper.WAIT_RET:
            self.event.wait()
            return self.retVal
        else:
            raise RuntimeError("DelegateToMainThread Error")

    def _waitForFinishOpen(self, session, *args, **kwargs):
        session.openWithCallback(self._callBack, *args, **kwargs)
        return MainSessionWrapper.WAIT_RET

    def _callBack(self, *args):
        self.retVal = args
        self.event.set()


class iptv_execute(object):
    '''
    Calling os.system is not recommended, it may fail due to lack of memory,
    please use iptv_execute instead, this should be used as follow:
    ret = iptv_execute()("cmd")
    ret['sts'], ret['code'], ret['data']

    iptv_execute must be used outside from MainThread context, please see
    iptv_system class from iptvtools module which is dedicated to be
    used inside MainThread context
    '''
    WAIT_RET = "WaitForFinish"

    def __init__(self, mainThreadIdx=0):
        self.retVal = None
        self.event = threading.Event()
        self.mainThreadIdx = mainThreadIdx
        self.Thread = threading.current_thread()
        self.iptv_system = None
        self.outErrors = 'ignore'  # 'surrogateescape' keeps output that is not UTF-8 (file names) restorable

    def __call__(self, cmd):
        printDBG("iptv_execute.__call__: Here we must not be in main thread context: [%s]" % threading.current_thread())
        self.event.clear()
        tmpRet = DelegateToMainThread(self._system, self.mainThreadIdx)(cmd)
        if tmpRet and tmpRet[0] == iptv_execute.WAIT_RET:
            self.event.wait()
            ret = self.retVal
            self.retVal = None
            return ret
        else:
            return {'sts': False, 'code': -1, 'data': ''}

    def _system(self, session, cmd):
        printDBG("iptv_execute._system: Here we must be in main thread context: [%s]" % threading.current_thread())

        try:
            terminated = self.Thread._iptvplayer_ext['terminated']
        except Exception:
            printExc()
            terminated = False

        if not terminated and self.Thread.is_alive():
            try:
                self.Thread._iptvplayer_ext['iptv_execute'] = self
            except Exception:
                printExc()
            self.iptv_system = iptv_system(cmd, self._callBack, self.outErrors)

            return iptv_execute.WAIT_RET
        return

    def _callBack(self, code, outData):
        printDBG("iptv_execute._callBack: Here we must be in main thread context: [%s]" % threading.current_thread())
        self.iptv_system = None
        self.retVal = {'sts': True, 'code': code, 'data': outData}
        self.event.set()

        try:
            self.Thread._iptvplayer_ext['iptv_execute'] = None
        except Exception:
            printExc()
        self.Thread = None

    def terminate(self):
        printDBG("iptv_execute.terminate: [%s]" % threading.current_thread())
        queue = gMainFunctionsQueueTab[self.mainThreadIdx]
        if queue is not None and queue.mainThreadName != threading.current_thread().name:
            # the program is an object of the main thread, a worker (the group search) only orders its end
            queue.addItemQueue(CPQItemDelegate(lambda session: self.terminate(), (), {}, lambda ret: None))
            return
        if self.iptv_system is None:
            return  # not started or ended meanwhile
        self.iptv_system.kill()
        self._callBack(-1, "terminated")

    # def __del__(self):
    #    printDBG("iptv_execute.__del__ ---")

###############################################################################
#                          Proxy function Queue
#           can be used to run callback function from MainThread
###############################################################################


class CPQItemBase:
    def __init__(self):
        pass


class CPQItemDelegate(CPQItemBase):
    def __init__(self, callFnc, args, kwargs, retFnc):
        CPQItemBase.__init__(self)
        self.callFnc = callFnc
        self.args = args
        self.kwargs = kwargs
        self.retFnc = retFnc


class CPQItemCallBack(CPQItemBase):
    def __init__(self, clientFunName, retValue):
        CPQItemBase.__init__(self)
        self.clientFunName = clientFunName
        self.retValue = retValue


class CFunctionProxyQueue:
    def __init__(self, session):
        # read/write/change display elements should be done from main thread
        self.session = session
        self.Queue = []
        self.QueueLock = threading.Lock()
        self.mainThreadName = threading.current_thread().name
        self.procFun = None
        # wakes the main thread as soon as an item is added, see setWakeFun()
        self.wakeFun = None
        self.wakePump = None
        self.wakePump_conn = None
        self.wakeSent = False

        # this flag will be checked with mutex taken
        # to less lock check
        self.QueueEmpty = True

    ############################################################
    #       This method can be called only from mainThread
    #       so there is no need to synchronize it by mutex
    ############################################################
    def setProcFun(self, fun):
        currThreadName = threading.current_thread().name
        if self.mainThreadName != currThreadName:
            printDBG("ERROR CFunctionProxyQueue.registerFunction: thread [%s] is not main thread" % currThreadName)
            raise AssertionError("CFunctionProxyQueue.setProcFun can only be called from the main thread, not [%s]" % currThreadName)
        # field self.procFun is accessed only from main thread
        self.procFun = fun
        return True

    def setWakeFun(self, fun):
        # fun is called in the main thread soon after a worker thread added an item, so the owner of the queue does not
        # have to wait for its next poll (None: nobody waits). Without the message pump the poll alone does the work.
        # The pump stays for the life of the queue: a worker thread may be sending while a screen closes.
        if self.mainThreadName != threading.current_thread().name:
            raise AssertionError("CFunctionProxyQueue.setWakeFun can only be called from the main thread")
        self.wakeFun = fun
        if fun is None or self.wakePump is not None:
            return
        try:
            from enigma import ePythonMessagePump
            from Plugins.Extensions.IPTVPlayer.tools.iptvtools import eConnectCallback
            pump = ePythonMessagePump()
            self.wakePump_conn = eConnectCallback(pump.recv_msg, self._wakeReceived)
            self.wakePump = pump
        except Exception:
            printExc()

    def _wakeReceived(self, msg=None):
        with self.QueueLock:
            self.wakeSent = False
        if self.wakeFun is not None:
            self.wakeFun()

    def isQueueEmpty(self):
        try:
            if self.QueueEmpty:
                return True
        except Exception:
            pass
        return False

    def clearQueue(self):
        printDBG('clearQueue')
        self.QueueLock.acquire()
        dropped = self.Queue
        self.Queue = []
        self.QueueEmpty = True
        self.QueueLock.release()
        for item in dropped:
            if isinstance(item, CPQItemDelegate) and callable(item.retFnc):
                # a thread (also one of the web interface or the download manager) waits for the answer
                try:
                    item.retFnc(None)
                except Exception:
                    printExc()

    def addItemQueue(self, item):
        self.QueueLock.acquire()
        self.Queue.append(item)
        self.QueueEmpty = False
        # one message until it was received: a main thread that is busy does not find a pipe full of them
        wake = self.wakePump is not None and self.wakeFun is not None and not self.wakeSent
        if wake:
            self.wakeSent = True
        self.QueueLock.release()
        if wake:
            self.wakePump.send(0)

    def addToQueue(self, funName, retValue):
        printDBG("addToQueue")
        item = CPQItemCallBack(funName, retValue)
        self.addItemQueue(item)

    def peekClientFunName(self):
        name = None
        if not self.isQueueEmpty():
            self.QueueLock.acquire()
            try:
                item = self.Queue[-1]
                if isinstance(item, CPQItemCallBack):
                    name = str(item.clientFunName)
            except Exception:
                pass
            self.QueueLock.release()
        return name

    def processQueue(self):
       # Queue can be processed only from main thread
        currThreadName = threading.current_thread().name
        if self.mainThreadName != currThreadName:
            printDBG("ERROR CFunctionProxyQueue.processQueue: Queue can be processed only from main thread, thread [%s] is not main thread" % currThreadName)
            raise AssertionError("ERROR CFunctionProxyQueue.processQueue: Queue can be processed only from main thread, thread [%s] is not main thread" % currThreadName)

        if self.isQueueEmpty():
            return

        while True:
            # A previous callback may have closed its dialog; keep later results queued until Enigma2 resumes.
            if not getattr(self.session, "in_exec", True):
                return
            QueueIsEmpty = False

            self.QueueLock.acquire()
            if len(self.Queue) > 0:
                # get CPQItemCallBack from mainList
                item = self.Queue.pop(0)
                printDBG("CFunctionProxyQueue.processQueue")
            else:
                QueueIsEmpty = True
            if QueueIsEmpty:
                self.QueueEmpty = True
            self.QueueLock.release()

            if QueueIsEmpty:
                return

            if isinstance(item, CPQItemCallBack) and None is not self.procFun:
                self.procFun(item)
            elif isinstance(item, CPQItemDelegate) and callable(item.callFnc) and callable(item.retFnc):
                # the worker thread waits for retFnc - it must be called even when callFnc fails,
                # and a failing call must not stop the queue for everything after it
                try:
                    ret = item.callFnc(self.session, *item.args, **item.kwargs)
                except Exception:
                    printExc('processQueue delegated call failed')
                    ret = None
                item.retFnc(ret)
            else:
                printDBG("processQueue WRONG TYPE of proxy queue item")

        # and while True:
        return
