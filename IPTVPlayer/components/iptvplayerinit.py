# -*- coding: utf-8 -*-

###################################################
# LOCAL import
###################################################
from Plugins.Extensions.IPTVPlayer import _
###################################################
# FOREIGN import
###################################################
import threading
import time
###################################################

###################################################
# Globals
###################################################
gInitIPTVPlayer = True  # is initialization of IPTVPlayer is needed
PluginLanguageDomain = "IPTVPlayer"
PluginLanguagePath = "Extensions/IPTVPlayer/locale"
gSetIPTVPlayerLastHostError = ""
gIPTVPlayerNotificationList = None

###################################################


def TranslateTXT(txt):
    return _(txt)


def IPTVPlayerNeedInit(value=None):
    global gInitIPTVPlayer
    if value in [True, False]:
        gInitIPTVPlayer = value
    return gInitIPTVPlayer


def _hasOwnHostError():
    # threads that run a host beside the list on the TV (web interface, batch download, the helpers of the group
    # search - they collect the messages, asynccall.MainSessionWrapper) keep their error to themselves
    return getattr(threading.current_thread(), 'e2iWebNotices', None) is not None


def SetIPTVPlayerLastHostError(value=""):
    global gSetIPTVPlayerLastHostError
    if _hasOwnHostError():
        threading.current_thread().e2iLastHostError = value
    else:
        gSetIPTVPlayerLastHostError = value


def GetIPTVPlayerLastHostError(clear=True):
    global gSetIPTVPlayerLastHostError
    if _hasOwnHostError():
        thread = threading.current_thread()
        tmp = getattr(thread, 'e2iLastHostError', "")
        if clear:
            thread.e2iLastHostError = ""
        return tmp
    tmp = gSetIPTVPlayerLastHostError
    if clear:
        gSetIPTVPlayerLastHostError = ""
    return tmp


def lastHostErrorText(error):
    # the line of a message box about GetIPTVPlayerLastHostError(); two lines that name their source themselves
    # (libs/hostererrors.py) stay as they are
    return error if getattr(error, 'twoLines', False) else _('Last error: "%s"') % error


def isExceptionForUser(exception, error):
    # is the last exception worth a line of its own next to the last error? A failed connection (pycurl.error) is not:
    # the error above it says the same in plain words, or a mirror was asked afterwards. The log has it anyway
    return exception != '' and not (error and exception.startswith('pycurl.error'))


# the host whose request is running (the captcha windows name it): a function of the open player screen, which knows
# the host of the rows (in a group search the guest host, not "groupsearch")
gIPTVPlayerActiveHostGetter = None


def SetIPTVPlayerActiveHostGetter(getter=None):
    global gIPTVPlayerActiveHostGetter
    gIPTVPlayerActiveHostGetter = getter


def GetIPTVPlayerActiveHostName():
    # one read of the global: the screen may close (getter -> None) between a check and the call
    getter = gIPTVPlayerActiveHostGetter
    if getter is None:
        return ''
    try:
        return getter() or ''
    except Exception:
        return ''


class IPTVPlayerNotification():
    def __init__(self, title, message, type, timeout, messageHash=None, timestamp=0):
        self.title = str(title)
        self.message = str(message)
        self.type = str(type)  # "info", "error", "warning"
        self.timeout = int(timeout)
        self.messageHash = messageHash
        self.timestamp = timestamp

    def __eq__(self, a):
        return not self.__ne__(a)

    def __ne__(self, a):
        if a is None:
            return True

        if None is not self.messageHash and None is not a.messageHash:
            return self.messageHash != a.messageHash

        if self.title != a.title or \
           self.type != a.type or \
           self.message != a.message or \
           self.timeout != a.timeout:
            return True
        return False


class IPTVPlayerNotificationList(object):

    def __init__(self):
        self.notificationsList = []
        self.repeatMessages = {}
        self.mainLock = threading.Lock()
        # this flag will be checked without mutex
        # to less lock check
        self.empty = True
        # progress of a long host call, shown in the loading line while the call runs (a notification
        # only appears when a result arrives)
        self.statusText = None

    def clearQueue(self):
        with self.mainLock:
            self.notificationsList = []
            self.empty = True

    def setStatus(self, text):
        self.statusText = text

    def popStatus(self):
        text, self.statusText = self.statusText, None
        return text

    def isEmpty(self):
        try:
            if self.empty:
                return True
        except Exception:
            pass
        return False

    def push(self, message, type="message", timeout=5, messageHash=None, repeatMessageTimeoutSec=0):
        ret = False
        if messageHash is None and repeatMessageTimeoutSec > 0:
            raise Exception("IPTVPlayerNotificationList.push call with repeatMessageTimeout but without messageHash")

        if repeatMessageTimeoutSec > 0:
            timestamp = time.time() + repeatMessageTimeoutSec
        else:
            timestamp = None

        with self.mainLock:
            try:
                notification = IPTVPlayerNotification('IPTVPlayer', message, type, timeout, messageHash, timestamp)
                if messageHash is not None:
                    try:
                        self.notificationsList.remove(notification)
                    except Exception:
                        pass
                self.notificationsList.append(notification)
                self.empty = False
                ret = True
            except Exception as e:
                print(str(e))
        return ret

    def pop(self, popAllSameNotificationsAtOnce=True):
        notification = None
        with self.mainLock:
            try:
                notification = self.notificationsList.pop()
                if popAllSameNotificationsAtOnce:
                    newList = []
                    for item in self.notificationsList:
                        if item != notification:
                            newList.append(item)
                    self.notificationsList = newList

                if notification.timestamp is not None:
                    timestamp = time.time()
                    self.repeatMessages = dict((k, v) for k, v in list(self.repeatMessages.items()) if v.timestamp > timestamp)
                    if notification.messageHash in self.repeatMessages:
                        notification = None
                    else:
                        self.repeatMessages[notification.messageHash] = notification
            except Exception as e:
                print(str(e))

            if 0 == len(self.notificationsList):
                self.empty = True
        return notification


gIPTVPlayerNotificationList = IPTVPlayerNotificationList()


def GetIPTVNotify():
    return gIPTVPlayerNotificationList


class IPTVPlayerSleep(object):

    def __init__(self):
        self.mainLock = threading.Lock()
        self.timeout = 0
        self.startTimestamp = 0

    def Sleep(self, timeout, blocking=True):
        # tmp = float(timeout)  # not used
        with self.mainLock:
            self.timeout = timeout
            self.startTimestamp = time.time()
        if blocking:
            time.sleep(self.timeout)

    def Reset(self):
        with self.mainLock:
            self.startTimestamp = 0

    def getTimeout(self):
        ret = 0
        with self.mainLock:
            if self.timeout != 0:
                ret = int(self.timeout - (time.time() - self.startTimestamp))
                if ret <= 0:
                    self.timeout = 0
                    ret = 0
        return ret


gIPTVPlayerSleep = IPTVPlayerSleep()


def GetIPTVSleep():
    return gIPTVPlayerSleep
