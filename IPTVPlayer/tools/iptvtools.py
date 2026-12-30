# -*- coding: utf-8 -*-
#
#  IPTV Tools
#
#  $Id$
#
#
###################################################
# LOCAL import
###################################################
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _
from Plugins.Extensions.IPTVPlayer.p2p3.UrlLib import urllib2_urlopen, urllib2_Request, urllib2_URLError, urllib2_HTTPError, urllib_quote
from Plugins.Extensions.IPTVPlayer.p2p3.manipulateStrings import strDecode, ensure_str, ensure_binary
###################################################

###################################################
# FOREIGN import
###################################################
from Components.config import config
from Tools.Directories import resolveFilename, fileExists, SCOPE_PLUGINS, SCOPE_CONFIG
from enigma import eConsoleAppContainer
from Components.Language import language
# Tools.Notifications (there is no Screens.Notifications); optional, a missing module must not stop the plugin from loading
try:
    from Tools.Notifications import AddPopup
except Exception:
    AddPopup = None
from Screens.MessageBox import MessageBox
from base64 import b64decode, b64encode, urlsafe_b64decode, urlsafe_b64encode
from time import time, monotonic
from urllib.request import urlopen
import traceback
import re
import sys
import os
import shutil
import stat
import codecs
import io
import datetime
import threading
from functools import cmp_to_key
import socket


def UsePyCurl():
    return config.plugins.iptvplayer.usepycurl.value


def GetIconsHash():
    iconsHashFile = resolveFilename(SCOPE_PLUGINS, 'Extensions/IPTVPlayer/icons/PlayerSelector/hash.txt')
    sts, data = ReadTextFile(iconsHashFile)
    if sts:
        return data.strip()
    else:
        return ''


def SetIconsHash(value):
    iconsHashFile = resolveFilename(SCOPE_PLUGINS, 'Extensions/IPTVPlayer/icons/PlayerSelector/hash.txt')
    return WriteTextFile(iconsHashFile, value)


def GetGraphicsHash():
    graphicsHashFile = resolveFilename(SCOPE_PLUGINS, 'Extensions/IPTVPlayer/icons/hash.txt')
    sts, data = ReadTextFile(graphicsHashFile)
    if sts:
        return data.strip()
    else:
        return ''


def SetGraphicsHash(value):
    graphicsHashFile = resolveFilename(SCOPE_PLUGINS, 'Extensions/IPTVPlayer/icons/hash.txt')
    return WriteTextFile(graphicsHashFile, value)

###################################################


def DaysInMonth(dt):
    return (datetime.date(dt.year + (dt.month // 12), (dt.month % 12) + 1, 1) - dt).days + dt.day - 1


def NextMonth(dt):
    return (dt.replace(day=28) + datetime.timedelta(days=4)).replace(day=1)


def PrevMonth(dt):
    return (dt.replace(day=1) - datetime.timedelta(days=1)).replace(day=1)


def NextDay(dt):
    return (dt + datetime.timedelta(days=1))


def PrevDay(dt):
    return (dt - datetime.timedelta(days=1))

###################################################


def _b64Pad(t):
    t = ensure_str(t).strip()
    return t + '=' * (-len(t) % 4)


def b64Decode(t, binary=False):
    r = b64decode(_b64Pad(t))
    return r if binary else ensure_str(r)


def b64Encode(b, strip=False):
    r = ensure_str(b64encode(ensure_binary(b)))
    if strip:
        r = r.rstrip('=')
    return r


def b64urlEncode(b, strip=False):
    r = ensure_str(urlsafe_b64encode(ensure_binary(b)))
    if strip:
        r = r.rstrip('=')
    return r


def b64urlDecode(t, binary=False):
    r = urlsafe_b64decode(_b64Pad(t))
    return r if binary else ensure_str(r)


def GetNice(pid=None):
    nice = 0
    if None is pid:
        pid = 'self'
    filePath = '/proc/%s/stat' % pid
    try:
        with open(filePath, 'r') as f:
            data = f.read()
            # field 19 is nice (field 20 is num_threads); comm (field 2) may contain
            # spaces, so count from the closing ')' where field 3 (state) starts
            data = data.rsplit(')', 1)[1].split()[16]
            nice = int(data)
    except Exception:
        printExc()
    return nice


def E2PrioFix(cmd, factor=2):
    if '/duk' not in cmd:  # and config.plugins.iptvplayer.plarform.value in ('mipsel', 'armv7', 'armv5t'):
        return 'nice -n %d %s' % (GetNice() + factor, cmd)
    else:
        return cmd


def GetDefaultLang(full=False):
    if full:
        try:
            defaultLanguage = language.getActiveLanguage()
        except Exception:
            printExc()
            defaultLanguage = 'en_EN'
    else:
        try:
            defaultLanguage = language.getActiveLanguage().split('_')[0]
        except Exception:
            printExc()
            defaultLanguage = 'en'
    return defaultLanguage


def GetPolishSubEncoding(filePath):
    encoding = 'utf-8'
    # Method provided by @areq: http://forum.dvhk.to/showpost.php?p=5367956&postcount=5331
    try:
        # the raw bytes are counted - reading as text (UTF-8 on the box) failed for CP1250/ISO files
        with open(filePath, 'rb') as f:
            sub = bytearray(f.read())
        iso = 0
        for i in (161, 166, 172, 177, 182, 188):
            iso += sub.count(i)
        win = 0
        for i in (140, 143, 156, 159, 165, 185):
            win += sub.count(i)
        utf = 0
        for i in (195, 196, 197):
            utf += sub.count(i)
        if win > utf and win > iso:
            encoding = "CP1250"
        elif utf > iso and utf > win:
            encoding = "utf-8"
        else:
            encoding = "iso-8859-2"
        printDBG("IPTVExtMoviePlayer _getEncoding iso[%d] win[%d ] utf[%d] -> [%s]" % (iso, win, utf, encoding))
    except Exception:
        printExc()
    return encoding


def MapUcharEncoding(encoding):
    ENCODING_MAP = {'X-MAC-CYRILLIC': "MAC-CYRILLIC", "ASCII": "UTF-8"}
    printDBG("MapUcharEncoding in encoding[%s]" % encoding)
    try:
        encoding = ENCODING_MAP.get(encoding.strip().upper(), encoding.strip())
    except Exception:
        printExc()
    printDBG("MapUcharEncoding out encoding[%s]" % encoding)
    return encoding


class eConnectCallbackObj:
    OBJ_ID = 0
    OBJ_NUM = 0

    def __init__(self, obj=None, connectHandler=None):
        eConnectCallbackObj.OBJ_ID += 1
        eConnectCallbackObj.OBJ_NUM += 1
        self.objID = eConnectCallbackObj.OBJ_ID
        printDBG("eConnectCallbackObj.__init__ objID[%d] OBJ_NUM[%d]" % (self.objID, eConnectCallbackObj.OBJ_NUM))
        self.connectHandler = connectHandler
        self.obj = obj

    def __del__(self):
        eConnectCallbackObj.OBJ_NUM -= 1
        printDBG("eConnectCallbackObj.__del__ objID[%d] OBJ_NUM[%d] " % (self.objID, eConnectCallbackObj.OBJ_NUM))
        try:
            if 'connect' not in dir(self.obj):
                if 'get' in dir(self.obj):
                    self.obj.get().remove(self.connectHandler)
                else:
                    self.obj.remove(self.connectHandler)
            elif callable(getattr(self.connectHandler, 'disconnect', None)):
                # OpenATV (since 10.2026, HbbTV glue) adds connect() to its list based signals: that connection only
                # leaves the callback list on disconnect(), not on deletion as the DreamOS connection objects do
                self.connectHandler.disconnect()
            else:
                del self.connectHandler
        except Exception:
            printExc()
        self.connectHandler = None
        self.obj = None


def eConnectCallback(obj, callbackFun, withExcept=False):
    try:
        if 'connect' in dir(obj):
            return eConnectCallbackObj(obj, obj.connect(callbackFun))
        else:
            if 'get' in dir(obj):
                obj.get().append(callbackFun)
            else:
                obj.append(callbackFun)
            return eConnectCallbackObj(obj, callbackFun)
    except Exception:
        printExc("eConnectCallback")
    return eConnectCallbackObj()


class iptv_system:
    '''
    Calling os.system is not recommended, it may fail due to lack of memory,
    please use iptv_system instead, this should be used as follow:
    self.handle = iptv_system("cmd", callBackFun)
    there is need to have reference to the obj created by iptv_system,
    without reference to return obj behavior is undefined

    iptv_system must be used only inside MainThread context, please see
    iptv_execute class from asynccall module which is dedicated to be
    used inside other threads
    '''

    def __init__(self, cmd, callBackFun=None, outErrors='ignore'):
        printDBG("iptv_system.__init__ cmd [%s]" % cmd)
        self.callBackFun = callBackFun
        self.cmd = cmd
        # incremental: a multi-byte character may be cut by the end of a read
        self.outDecoder = codecs.getincrementaldecoder('utf-8')(outErrors)

        self.console = eConsoleAppContainer()
        if None is not self.callBackFun:
            self.console_appClosed_conn = eConnectCallback(self.console.appClosed, self._cmdFinished)
            self.console_stdoutAvail_conn = eConnectCallback(self.console.stdoutAvail, self._dataAvail)
            self.outData = ""
        if hasattr(self.console, "setNice"):
            self.console.setNice(GetNice() + 2)
            self.console.execute(cmd)
        else:
            self.console.execute(E2PrioFix(cmd))

    def terminate(self, doCallBackFun=False):
        self.kill(doCallBackFun)

    def kill(self, doCallBackFun=False):
        if None is not self.console:
            if None is not self.callBackFun:
                self.console_appClosed_conn = None
                self.console_stdoutAvail_conn = None
            else:
                doCallBackFun = False
            self.console.sendCtrlC()
            self.console = None
            if doCallBackFun:
                self.callBackFun(-1, self.outData)
                self.callBackFun = None

    def _dataAvail(self, data):
        if None is not data:
            if isinstance(data, bytes) and bytes is not str:
                self.outData += self.outDecoder.decode(data)
            else:
                self.outData += strDecode(data)

    def _cmdFinished(self, code):
        printDBG("iptv_system._cmdFinished cmd[%s] code[%r]" % (self.cmd, code))
        self.console_appClosed_conn = None
        self.console_stdoutAvail_conn = None
        self.console = None
        if bytes is not str:
            self.outData += self.outDecoder.decode(b'', True)
        self.callBackFun(code, self.outData)
        self.callBackFun = None

    def __del__(self):
        printDBG("iptv_system.__del__ cmd[%s]" % self.cmd)


def IsHttpsCertValidationEnabled():
    return config.plugins.iptvplayer.httpssslcertvalidation.value


def GetAvailableIconSize(checkAll=True):
    iconSizes = [config.plugins.iptvplayer.IconsSize.value]
    if checkAll:
        iconSizes.extend(['135', '120', '100'])
    confirmedIconSize = 0
    for size in iconSizes:
        try:
            file = resolveFilename(SCOPE_PLUGINS, 'Extensions/IPTVPlayer/icons/PlayerSelector/marker/marker{0}.png').format(int(size) + 45)
            if fileExists(file):
                confirmedIconSize = int(size)
                break
        except Exception:
            printExc()
    return confirmedIconSize

#############################################################
# returns the directory path where specified resources are
# stored, in the future, it can be changed in the config
#############################################################


def GetLogoDir(file=''):
    return resolveFilename(SCOPE_PLUGINS, 'Extensions/IPTVPlayer/icons/logos/') + file


def GetPyScriptCmd(name):
    cmd = ''
    baseName = resolveFilename(SCOPE_PLUGINS, 'Extensions/IPTVPlayer/scripts/') + name
    if fileExists(baseName + '.py'):
        baseName += '.py'
    elif fileExists(baseName + '.pyc'):
        baseName += '.pyc'
    if baseName != '':
        # the interpreter of the running Python first - a .pyc only runs on its own major version,
        # and OE-A 8.x images have no plain "python" (see impersonatehlsdownloader.getHelperPython())
        if sys.version_info[0] >= 3:
            names = ['python3', 'python']
        else:
            names = ['python', 'python2']
        for item in names:
            pyPath = Which(item)
            if '' != pyPath:
                cmd = '%s "%s"' % (pyPath, baseName)
                break
    return cmd


def GetJSScriptFile(file):
    return resolveFilename(SCOPE_PLUGINS, 'Extensions/IPTVPlayer/jsscripts/') + file


gE2iPlayerTempCookieDir = None


def SetTmpCookieDir():
    global gE2iPlayerTempCookieDir
    gE2iPlayerTempCookieDir = '/tmp/e2iplayer_cookies/'
    mkdirs(gE2iPlayerTempCookieDir)


def ClearTmpCookieDir():
    global gE2iPlayerTempCookieDir
    if gE2iPlayerTempCookieDir is not None:
        try:
            for fileName in os.listdir(gE2iPlayerTempCookieDir):
                rm(os.path.join(gE2iPlayerTempCookieDir, fileName))
        except Exception:
            printExc()

    gE2iPlayerTempCookieDir = None


def TestTmpCookieDir():
    path = GetCookieDir(forceFromConfig=True)
    if not os.path.isdir(path):
        mkdirs(path, True)
    with open(path + ".rw_test", 'w') as f:
        f.write("test")


# paths already warned about (Get*Dir() runs on every request)
gWarnedUnwritableDirs = set()


def _warnIfDirNotCreatable(path, message):
    if not os.path.isdir(path):
        _warnOnceAboutDir(path, message % path)


def _warnOnceAboutDir(path, text):
    if path in gWarnedUnwritableDirs:
        return
    gWarnedUnwritableDirs.add(path)
    try:
        # lazy import: asynccall imports this module (circular)
        import Plugins.Extensions.IPTVPlayer.components.asynccall as asynccall

        # first argument is the session DelegateToMainThread passes in (unused)
        def showPopup(session=None):
            if AddPopup is None:
                printDBG('Storage: no popup available, warning only logged: ' + text)
                return
            AddPopup(text, type=MessageBox.TYPE_ERROR, timeout=10)

        queue = asynccall.gMainFunctionsQueueTab[0]
        # before SetMainThreadId() only the queue knows the main thread - and
        # DelegateToMainThread raises a BaseException when called on it
        if asynccall.IsMainThread() or (queue is not None and queue.mainThreadName == threading.current_thread().name):
            showPopup()
        elif queue is not None:
            # may run on a worker thread: GUI calls must go through the main thread
            asynccall.DelegateToMainThread(showPopup)()
        # no GUI session (headless web interface): nothing to do
    except Exception:
        printExc()


def _warnIfCacheDirNotCreatable(path):
    _warnIfDirNotCreatable(path, _('Cache folder "%s" could not be created. Some data (cookies, subtitles, ...) may not be saved.'))


def _warnIfConfigDirNotCreatable(path):
    _warnIfDirNotCreatable(path, _('Config folder "%s" could not be created. Some data (host order, search history, favourites, movie player preferences, ...) may not be saved.'))


def GetCookieDir(file='', forceFromConfig=False):
    if gE2iPlayerTempCookieDir is None or forceFromConfig:
        cookieDir = os.path.join(config.plugins.iptvplayer.CacheDir.value, 'cookies/')
    else:
        cookieDir = gE2iPlayerTempCookieDir
    try:
        if not os.path.isdir(cookieDir):
            mkdirs(cookieDir)
            _warnIfCacheDirNotCreatable(cookieDir)
    except Exception:
        printExc()
    return cookieDir + file


###########################
gE2iPlayerTempJSCache = None


def SetTmpJSCacheDir():
    global gE2iPlayerTempJSCache
    gE2iPlayerTempJSCache = '/tmp/e2iplayer_js_cache/'
    mkdirs(gE2iPlayerTempJSCache)


def ClearTmpJSCacheDir():
    global gE2iPlayerTempJSCache
    if gE2iPlayerTempJSCache is not None:
        try:
            for fileName in os.listdir(gE2iPlayerTempJSCache):  # file is native p2 function renamed for clarity
                rm(os.path.join(gE2iPlayerTempJSCache, fileName))
        except Exception:
            printExc()
    gE2iPlayerTempJSCache = None


def TestTmpJSCacheDir():
    path = GetJSCacheDir(forceFromConfig=True)
    if not os.path.isdir(path):
        mkdirs(path, True)
    with open(path + ".rw_test", 'w') as f:
        f.write("test")


def GetJSCacheDir(fileName='', forceFromConfig=False):
    if gE2iPlayerTempJSCache is None or forceFromConfig:
        cookieDir = os.path.join(config.plugins.iptvplayer.CacheDir.value, 'JSCache/')
    else:
        cookieDir = gE2iPlayerTempJSCache
    try:
        if not os.path.isdir(cookieDir):
            mkdirs(cookieDir)
            _warnIfCacheDirNotCreatable(cookieDir)
    except Exception:
        printExc()
    return os.path.join(cookieDir, fileName)
##############################


def GetTmpDir(fileName=''):
    path = config.plugins.iptvplayer.TmpDir.value
    path = path.replace('//', '/')
    mkdirs(path)
    return os.path.join(path, fileName)


# def GetE2iPlayerRootfsDir(fileName=''):
#    return os.path.join('/iptvplayer_rootfs', fileName)


def GetE2iPlayerVKLayoutDir(fileName=''):
    return os.path.join(resolveFilename(SCOPE_PLUGINS, 'Extensions/IPTVPlayer/vk/'), fileName)


def CreateTmpFile(filename, data=''):
    sts = False
    filePath = GetTmpDir(filename)
    try:
        with open(filePath, 'w') as f:
            f.write(data)
            sts = True
    except Exception:
        printExc()
    return sts, filePath


def GetCacheSubDir(dirName, fileName=''):
    path = os.path.join(config.plugins.iptvplayer.CacheDir.value, dirName)
    if not os.path.isdir(path):
        mkdirs(path)
        _warnIfCacheDirNotCreatable(path)
    return os.path.join(path, fileName)


# Guards the one-time migrations (CacheDir -> ConfigDir, /etc/enigma2 -> ConfigDir/hostorder); every critical section re-checks under it.
# No popup while it is held: from a worker thread the popup waits for the main thread, which may be waiting for this lock.
_storageMigrationLock = threading.Lock()

# destinations whose migration failed this session: retried on the next start, not on every call
gFailedStorageMigrations = set()


def _syncDirInto(src, dst):
    # makes dst a copy of src, copying only files that are missing or differ (size/mtime, copy2 keeps the mtime):
    # a copy cut short (box switched off) goes on from where it stopped instead of starting again. Symlinked folders
    # are not followed and only regular files are copied (a FIFO would block the copy for good). Returns the file count.
    count = 0
    srcFiles = set()
    for root, _dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        dstRoot = dst if rel == '.' else os.path.join(dst, rel)
        if not os.path.isdir(dstRoot):
            os.makedirs(dstRoot)
        for name in files:
            srcFile = os.path.join(root, name)
            if not os.path.isfile(srcFile):
                continue
            dstFile = os.path.join(dstRoot, name)
            srcFiles.add(os.path.normpath(dstFile))
            count += 1
            try:
                srcStat, dstStat = os.stat(srcFile), os.stat(dstFile)
                if srcStat.st_size == dstStat.st_size and int(srcStat.st_mtime) == int(dstStat.st_mtime):
                    continue
            except OSError:
                pass
            shutil.copy2(srcFile, dstFile)
    # files deleted from src since an earlier, cut short copy must not come back
    for root, _dirs, files in os.walk(dst):
        for name in files:
            dstFile = os.path.join(root, name)
            if os.path.normpath(dstFile) not in srcFiles:
                os.remove(dstFile)
    return count


def _dirSize(path):
    # bytes the regular files below path take, each rounded up to whole 4 KiB blocks (thousands of tiny watched markers)
    size = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                size += (os.stat(os.path.join(root, name)).st_size // 4096 + 1) * 4096
            except OSError:
                pass
    return size


def _checkFreeSpaceForCopy(src, tmpPath):
    # the copy goes to the flash (/etc/enigma2): never fill it up, enigma2 could not save its settings anymore
    st = os.statvfs(config.plugins.iptvplayer.ConfigDir.value)
    free = st.f_bavail * st.f_frsize
    needed = _dirSize(src) - (_dirSize(tmpPath) if os.path.isdir(tmpPath) else 0)
    if needed + 8 * 1024 * 1024 > free:
        raise IOError('not enough free space in [%s]: %d KiB needed, %d KiB free' % (config.plugins.iptvplayer.ConfigDir.value, needed // 1024, free // 1024))


def _copyDirInBackground(path, oldPath, label):
    # copies oldPath to <path>.migrating, the copy is switched to at the next start (_getMigratedDir). Until then this
    # session keeps using oldPath everywhere: lists, helpers and hosts keep the folder they got for the whole session,
    # switching while the plugin runs would make them write to a deleted folder. A copy cut short (box switched off)
    # is continued at the next start; a failed one is deleted again, it must not keep space on the flash.
    tmpPath = path + '.migrating'
    donePath = tmpPath + '.complete'
    failed = False
    try:
        printDBG('%s: copying [%s] -> [%s] in the background ...' % (label, oldPath, tmpPath))
        mkdirs(config.plugins.iptvplayer.ConfigDir.value)
        _checkFreeSpaceForCopy(oldPath, tmpPath)
        count = _syncDirInto(oldPath, tmpPath)
        with open(donePath, 'w') as f:
            f.write(oldPath)
        printDBG('%s: copied [%s] -> [%s] (%d files), used from the next start on' % (label, oldPath, tmpPath, count))
    except Exception:
        printExc()
        failed = True
        rmtree(tmpPath, ignore_errors=True)
        rm(donePath)
        printDBG('%s: copy FAILED [%s] -> [%s], data stays in the old folder, retried at the next start' % (label, oldPath, tmpPath))
    with _storageMigrationLock:
        del gRunningStorageMigrations[path]
        if failed:
            gFailedStorageMigrations.add(path)
        else:
            gCopiedStorageMigrations[path] = oldPath


def _switchToCopiedDir(path, oldPath, label):
    # under the lock, before anyone got a folder for path this session: takes over what changed in oldPath since the
    # background copy of an earlier session (only those files are copied, quick), renames the copy to path and moves
    # oldPath aside to be deleted in the background. Returns False when it did not work, oldPath is used then.
    tmpPath = path + '.migrating'
    try:
        count = _syncDirInto(oldPath, tmpPath)
        if os.path.isdir(path):
            # holds no file (checked before), the rename needs the name free
            rmtree(path)
        os.rename(tmpPath, path)
    except Exception:
        printExc()
        # copied again in the background at the next start, the copy must not keep space on the flash meanwhile
        rmtree(tmpPath, ignore_errors=True)
        rm(tmpPath + '.complete')
        printDBG('%s: switch FAILED [%s] -> [%s], data stays in the old folder until the next start' % (label, oldPath, path))
        return False
    rm(tmpPath + '.complete')
    printDBG('%s: migrated [%s] -> [%s] (%d files)' % (label, oldPath, path, count))
    # unique name: one left behind by a switched off box is deleted by StartStorageMigrations(), not here under the lock
    retiredPath = '%s.migrated.%d' % (oldPath, int(time() * 1000))
    try:
        os.rename(oldPath, retiredPath)
        _startThread(rmtree, retiredPath, True)
    except Exception:
        printExc()
        rmtree(oldPath, ignore_errors=True)
    return True


def _startThread(target, *args):
    thread = threading.Thread(target=target, args=args, name='E2iStorageMigration')
    thread.daemon = True
    thread.start()


# destinations checked this session (Get*Dir() runs on every request, the check below walks the folders)
gCheckedStorageMigrations = set()

# destination -> old folder: copy running in the background right now / copied this session (switched to at the next
# start); in both cases the old folder is used for the rest of the session
gRunningStorageMigrations = {}
gCopiedStorageMigrations = {}


def _dirHasFiles(path):
    for _root, _dirs, files in os.walk(path):
        if files:
            return True
    return False


def _findDirToMigrate(path, oldPaths):
    # the old folder whose data still has to move to path, None when there is nothing to move. A destination without
    # a single file counts as missing: a start without the old storage (HDD not mounted yet, CacheDir rerouted) created
    # it empty, and from then on it hid the data left behind in the old folder (e.g. all favourites gone after the update)
    if os.path.isdir(path) and _dirHasFiles(path):
        return None
    realPath = os.path.realpath(path)
    for oldPath in oldPaths:
        if os.path.isdir(oldPath) and os.path.realpath(oldPath) != realPath and _dirHasFiles(oldPath):
            return oldPath
    return None


def _readCopiedFrom(donePath):
    # the folder a finished background copy was made from, '' when there is no finished copy
    try:
        with open(donePath) as f:
            return f.read().strip()
    except Exception:
        return ''


def _getMigratedDir(path, oldPaths, label, copy):
    # path, or the old folder while its data is not moved yet. copy: the old folder is on another file system (cache
    # on the HDD -> flash), the copy runs in the background and is switched to at the next start (_copyDirInBackground);
    # copying it in the GUI thread hung the box for minutes. Otherwise a plain rename, done right away.
    if path in gCheckedStorageMigrations and os.path.isdir(path):
        return path
    useOldPath = None
    with _storageMigrationLock:
        useOldPath = gRunningStorageMigrations.get(path) or gCopiedStorageMigrations.get(path)
        if useOldPath is not None:
            return useOldPath
        tmpPath = path + '.migrating'
        donePath = tmpPath + '.complete'
        oldPath = _findDirToMigrate(path, oldPaths)
        if oldPath is None:
            if os.path.isdir(path) and _dirHasFiles(path):
                # left over (box switched off right after a switch, or another copy won), not needed: free the flash
                if os.path.exists(tmpPath):
                    rmtree(tmpPath, ignore_errors=True)
                rm(donePath)
            elif os.path.isdir(tmpPath) and _readCopiedFrom(donePath):
                srcPath = _readCopiedFrom(donePath)
                if os.path.isdir(srcPath):
                    # still there but emptied since ("Delete favourites", ...): the copy must not bring it back
                    rmtree(tmpPath, ignore_errors=True)
                    rm(donePath)
                elif os.path.isdir(os.path.dirname(srcPath)):
                    # gone with the cache ("Delete all cache files", another image sharing the HDD moved it already):
                    # the complete copy of it is used. Not while the storage it was on is missing (HDD not mounted
                    # yet), the copy would then hide what was changed there after it was made
                    try:
                        if os.path.isdir(path):
                            rmtree(path)
                        os.rename(tmpPath, path)
                        rm(donePath)
                        printDBG('%s: old folder gone, its copy [%s] is used' % (label, tmpPath))
                    except Exception:
                        printExc()
            if not os.path.isdir(path):
                mkdirs(path)
            if os.path.isdir(path):
                gCheckedStorageMigrations.add(path)
        elif path in gFailedStorageMigrations:
            useOldPath = oldPath
        elif not copy:
            try:
                mkdirs(config.plugins.iptvplayer.ConfigDir.value)
                if os.path.isdir(path):
                    # holds no file (checked above), the rename needs the name free
                    rmtree(path)
                os.rename(oldPath, path)
                printDBG('%s: migrated [%s] -> [%s]' % (label, oldPath, path))
                gCheckedStorageMigrations.add(path)
            except Exception:
                printExc()
                gFailedStorageMigrations.add(path)
                printDBG('%s: migration FAILED [%s] -> [%s], data stays in the old folder until the next start' % (label, oldPath, path))
                useOldPath = oldPath
        elif os.path.isfile(donePath) and os.path.isdir(tmpPath):
            if _switchToCopiedDir(path, oldPath, label):
                gCheckedStorageMigrations.add(path)
            else:
                gFailedStorageMigrations.add(path)
                useOldPath = oldPath
        else:
            rm(donePath)
            gRunningStorageMigrations[path] = oldPath
            _startThread(_copyDirInBackground, path, oldPath, label)
            useOldPath = oldPath
    if useOldPath is not None:
        return useOldPath
    if not os.path.isdir(path):
        _warnIfConfigDirNotCreatable(path)
    return path


def StartStorageMigrations():
    # at plugin start, in a worker thread (looking into the old folders may wait for the HDD to spin up): switches to
    # the copies made in the last session before the first list asks for a folder, starts the copies still needed,
    # deletes old folders a switched off box left behind
    def _migrate():
        configDir = config.plugins.iptvplayer.ConfigDir.value
        noStorageWarning = GetConfigDirStorageWarning(configDir)
        for getDir in (GetHostOrderDir, GetSearchHistoryDir, GetMoviePlayerPerHostDir, GetFavouritesDir, GetWatchedDir):
            try:
                getDir()
            except Exception:
                printExc()
        for cacheDir in set(os.path.dirname(oldPath) for oldPath in _configSubDirOldPaths('')):
            try:
                names = os.listdir(cacheDir) if os.path.isdir(cacheDir) else []
            except Exception:
                names = []
            for name in names:
                if name.split('.migrated.')[0] in ('hostorder', 'SearchHistory', 'MoviePlayer', 'IPTVFavourites', 'hostxxx') and \
                        '.migrated.' in name and os.path.isdir(os.path.join(cacheDir, name)):
                    rmtree(os.path.join(cacheDir, name), ignore_errors=True)
        if noStorageWarning:
            _warnOnceAboutDir(configDir, noStorageWarning)
    _startThread(_migrate)


def _configSubDirOldPaths(dirName):
    # besides the current CacheDir also the one it was rerouted from and the default one: a CacheDir rerouted
    # before CacheDirWanted existed lost its old path
    return [os.path.join(cacheDir, dirName) for cacheDir in (config.plugins.iptvplayer.CacheDir.value,
                                                             config.plugins.iptvplayer.CacheDirWanted.value,
                                                             config.plugins.iptvplayer.SciezkaCache.default) if cacheDir]


def GetConfigSubDir(dirName, fileName=''):
    # used to live under CacheDir: move once, so "Delete all cache files" cannot wipe it
    path = os.path.join(config.plugins.iptvplayer.ConfigDir.value, dirName)
    return os.path.join(_getMigratedDir(path, _configSubDirOldPaths(dirName), 'GetConfigSubDir', True), fileName)


def GetSearchHistoryDir(fileName=''):
    return GetConfigSubDir('SearchHistory', fileName)


def GetFavouritesDir(fileName=''):
    return GetConfigSubDir('IPTVFavourites', fileName)


def GetWatchedDir(fileName=''):
    # watched/started markers (<host>/.<hash>.iptvhash) live next to IPTVFavourites; carried over from
    # <CacheDir>/IPTVFavourites/IPTVWatched and <ConfigDir>/IPTVFavourites/IPTVWatched (a plain rename)
    path = os.path.join(config.plugins.iptvplayer.ConfigDir.value, 'IPTVWatched')
    if path not in gCheckedStorageMigrations or not os.path.isdir(path):
        # outside the lock: takes and releases it itself (a plain Lock is not reentrant)
        favDir = GetFavouritesDir('')
        oldPath = os.path.join(favDir, 'IPTVWatched')
        if not IsSameDir(favDir, os.path.join(config.plugins.iptvplayer.ConfigDir.value, 'IPTVFavourites')):
            # the favourites are still used from the old folder (copied in the background, or moving them failed):
            # the markers stay there with them and are carried over together (a rename to the flash would fail anyway)
            return os.path.join(oldPath, fileName)
        path = _getMigratedDir(path, [oldPath], 'GetWatchedDir', False)
    return os.path.join(path, fileName)


def GetDownloadedDir(fileName=''):
    # "downloaded" markers (<host>/.<hash>.iptvdl) of the items downloaded from a host list - user data, so in the config folder
    return os.path.join(config.plugins.iptvplayer.ConfigDir.value, 'IPTVDownloaded', fileName)


def GetSubtitlesDir(fileName=''):
    return GetCacheSubDir('Subtitles', fileName)


def GetMovieMetaDataDir(fileName=''):
    return GetCacheSubDir('MovieMetaData', fileName)


def GetMoviePlayerPerHostDir(fileName=''):
    return GetConfigSubDir('MoviePlayer', fileName)


def GetHostOrderDir(fileName=''):
    return GetConfigSubDir('hostorder', fileName)


def GetUserDataDirsInUse():
    # the folders the user's own data is read from right now - inside the cache folder while a move to the config folder
    # is still running or has failed
    dirs = [getDir() for getDir in (GetFavouritesDir, GetWatchedDir, GetSearchHistoryDir, GetMoviePlayerPerHostDir, GetHostOrderDir)]
    if any(os.path.isdir(oldPath) for oldPath in _configSubDirOldPaths('hostxxx')):
        dirs.append(GetConfigSubDir('hostxxx'))
    return dirs


def GetMigratedHostOrderFile(fileName):
    # host group/order files used to sit directly in /etc/enigma2/. Moved once via temp file + rename;
    # on failure the old file keeps being used (the new path would show an empty list).
    # GetHostOrderDir() takes the lock itself and has released it by now.
    newPath = GetHostOrderDir(fileName)
    if not os.path.exists(newPath):
        oldPath = GetConfigDir(fileName)
        if os.path.exists(oldPath) and os.path.realpath(oldPath) != os.path.realpath(newPath):
            with _storageMigrationLock:
                if not os.path.exists(newPath) and newPath not in gFailedStorageMigrations:
                    tmpPath = newPath + '.tmp'
                    try:
                        with open(oldPath, 'rb') as src:
                            data = src.read()
                        with open(tmpPath, 'wb') as dst:
                            dst.write(data)
                        os.rename(tmpPath, newPath)
                        os.remove(oldPath)
                        printDBG('GetMigratedHostOrderFile: migrated [%s] -> [%s]' % (oldPath, newPath))
                    except Exception:
                        printExc()
                        gFailedStorageMigrations.add(newPath)
                        printDBG('GetMigratedHostOrderFile: migration FAILED [%s] -> [%s], keeping the old file in use' % (oldPath, newPath))
                        try:
                            os.remove(tmpPath)
                        except Exception:
                            pass
                if not os.path.exists(newPath) and os.path.exists(oldPath):
                    return oldPath
    return newPath


def GetIPTVDMImgDir(fileName=''):
    return os.path.join(resolveFilename(SCOPE_PLUGINS, 'Extensions/IPTVPlayer/icons/'), fileName)


def GetIconDir(fileName=''):
    return os.path.join(resolveFilename(SCOPE_PLUGINS, 'Extensions/IPTVPlayer/icons/'), fileName)


def GetPluginDir(fileName=''):
    return os.path.join(resolveFilename(SCOPE_PLUGINS, 'Extensions/IPTVPlayer/'), fileName)


def GetExtensionsDir(fileName=''):
    return os.path.join(resolveFilename(SCOPE_PLUGINS, 'Extensions/'), fileName)


def GetSkinsDir(path=''):
    return os.path.join(resolveFilename(SCOPE_PLUGINS, 'Extensions/IPTVPlayer/skins/'), path)


def GetPlayerSkinDir(path=''):
    return os.path.join(resolveFilename(SCOPE_PLUGINS, 'Extensions/IPTVPlayer/playerskins/'), path)


def GetConfigDir(path=''):
    return resolveFilename(SCOPE_CONFIG, path)


def IsExecutable(fpath):
    try:
        if '' != Which(fpath):
            return True
    except Exception:
        printExc()
    return False


EXTEPLAYER3_PATH = '/usr/bin/exteplayer3'
# (stat key of the binary, its EPLAYER3_EXTENDED dict) - one tuple, replaced as a whole (host threads read it too)
_extePlayer3Info = [(None, {})]


def _probePlayerInfo(path, name, cache):
    # the <name> line ({"<name>": {"version": ..., <feature>: 1, ...}}) a player writes to stderr before it parses its
    # arguments; started without any it then prints the usage and ends. {} when there is none. Cached in cache[0]
    # until the binary changes (a feed update).
    try:
        st = os.stat(path)
    except Exception:
        return {}
    key = (path, st.st_mtime, st.st_size)
    cachedKey, cachedInfo = cache[0]
    if cachedKey == key:
        return cachedInfo
    info = {}
    try:
        import json
        import subprocess
        proc = subprocess.Popen([path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            err = proc.communicate(timeout=5)[1]
        except subprocess.TimeoutExpired:
            proc.kill()
            err = proc.communicate()[1]
        for line in ensure_str(err or b'', errors='ignore').splitlines():
            line = line.strip()
            if line.startswith('{') and ('"%s"' % name) in line:
                info = json.loads(line).get(name) or {}
                break
    except Exception:
        printExc()
    printDBG('%s %s %r' % (path, name, info))
    cache[0] = (key, info)
    return info


def GetExtePlayer3Info():
    # the EPLAYER3_EXTENDED line of the installed exteplayer3 ({"version": 188, "hlsseg": 3, "start": 1, ...})
    return _probePlayerInfo(EXTEPLAYER3_PATH, 'EPLAYER3_EXTENDED', _extePlayer3Info)


def WarmExtePlayer3Info():
    # the first probe in the background (plugin start): playVideo, the player and its settings find it cached and
    # do not wait for exteplayer3 / gstplayer2 on the GUI thread
    for target, name in ((GetExtePlayer3Info, 'E2iExtePlayer3Probe'), (GetGstPlayer2Info, 'E2iGstPlayer2Probe')):
        try:
            threading.Thread(target=target, name=name).start()
        except Exception:
            printExc()


def ExtePlayer3Version():
    try:
        return int(GetExtePlayer3Info().get('version', 0))
    except (TypeError, ValueError):
        return 0


def ExtePlayer3Cap(name):
    # a capability of EPLAYER3_EXTENDED as a number (bit masks like "hlsseg" / "xcode" / "drmkey"), 0 when missing
    try:
        return int(GetExtePlayer3Info().get(name, 0))
    except (TypeError, ValueError):
        return 0


def ExtePlayer3CoversBufferingReason(reason):
    # iptv_buffering_reason (tools/iptvtypes.py): does the installed exteplayer3 play the stream without the forced
    # buffering? "hlsseg1" segments with any name, "hlsseg2" an image in front of the TS data (bits of "hlsseg");
    # "avcc" broken avcC header, "oldtls" CDN the player of old images could not open, "chunkedpl" a chunked playlist
    # the OE-A player read cut off: no key, fixed in version 188
    if 'hlsseg1' == reason:
        return bool(ExtePlayer3Cap('hlsseg') & 1)
    if 'hlsseg2' == reason:
        return bool(ExtePlayer3Cap('hlsseg') & 2)
    if reason in ('avcc', 'oldtls', 'chunkedpl'):
        return ExtePlayer3Version() >= 188
    return False


GSTPLAYER2_PATH = '/usr/bin/gstplayer2'
# (stat key of the binary, its GSTPLAYER_EXTENDED dict), as _extePlayer3Info
_gstPlayer2Info = [(None, {})]


def GetGstPlayerPath():
    # gstplayer2 (oe-mirrors/gstplayer2, also used by ServiceApp) has a getopt
    # command line; /usr/bin/gstplayer is the 2017 build with positional arguments
    if IsExecutable(GSTPLAYER2_PATH):
        return GSTPLAYER2_PATH
    return '/usr/bin/gstplayer'


def GetGstPlayer2Info():
    # the GSTPLAYER_EXTENDED line of the installed gstplayer2: "version" (10000 + n) and one key per feature of
    # oe-mirrors/gstplayer2 ("start", "c_l", "seekms", "playbin3", "drmkey", "gsub", "xaudio", "xlists"); an older gstplayer2
    # sends only the version, the 2017 gstplayer nothing. gstplayer2 stops with its usage at an option it does not
    # know: a feature option only when the player reports the key
    return _probePlayerInfo(GSTPLAYER2_PATH, 'GSTPLAYER_EXTENDED', _gstPlayer2Info)


def GstPlayer2Cap(name):
    # a feature of GSTPLAYER_EXTENDED as a number, 0 when missing or without gstplayer2
    try:
        return int(GetGstPlayer2Info().get(name, 0))
    except (TypeError, ValueError):
        return 0


# gstplayer opens a file that is still downloading via ifd:// when it gets a
# download timeout > 0; that URI handler comes from this GStreamer plugin
GST_IFDSRC_PATHS = ['/usr/lib/gstreamer-1.0/libgstifdsrc.so', '/usr/lib64/gstreamer-1.0/libgstifdsrc.so']
# GStreamer >= 1.14 finds a plugin only by gst_plugin_<file name>_get_desc
# (gst_plugin_desc is static now); gst-ifdsrc builds declared as "plugin"
# export gst_plugin_plugin_get_desc and get blacklisted
GST_IFDSRC_SYMBOLS = (b'gst_plugin_ifdsrc_get_desc', b'gst_plugin_desc\x00')
gstIfdSrcCache = (None, None)


def GetGstIfdSrc():
    # (path, usable), path is '' when the plugin is not installed; the result
    # is kept until the library is installed, removed or replaced
    global gstIfdSrcCache
    key, state = None, ('', False)
    for path in GST_IFDSRC_PATHS:
        try:
            st = os.stat(path)
        except Exception:
            continue
        key = (path, st.st_mtime, st.st_size)
        break
    if key == gstIfdSrcCache[0] and gstIfdSrcCache[1] is not None:
        return gstIfdSrcCache[1]
    if key:
        try:
            with open(key[0], 'rb') as f:
                data = f.read()
            state = (key[0], any(symbol in data for symbol in GST_IFDSRC_SYMBOLS))
        except Exception:
            state = (key[0], False)
        printDBG("gstplayer: %s usable[%s]" % state)
    gstIfdSrcCache = (key, state)
    return state


def Which(program):
    try:
        def is_exe(fpath):
            return os.path.isfile(fpath) and os.access(fpath, os.X_OK)
        fpath, fname = os.path.split(program)
        if fpath:
            if is_exe(program):
                return program
        else:
            # pathTab = ['/iptvplayer_rootfs/bin', '/iptvplayer_rootfs/usr/bin', '/iptvplayer_rootfs/sbin', '/iptvplayer_rootfs/usr/sbin']
            pathTab = []
            pathTab.extend(os.environ["PATH"].split(os.pathsep))
            for path in pathTab:
                path = path.strip('"')
                exe_file = os.path.join(path, program)
                if is_exe(exe_file):
                    return exe_file
    except Exception:
        printExc()
    return ''
#############################################################
# class used to auto-select one link when video has several
# links with different qualities
#############################################################


class CSelOneLink():

    def __init__(self, listOfLinks, getQualiyFun, maxRes):
        self.listOfLinks = listOfLinks
        self.getQualiyFun = getQualiyFun
        self.maxRes = maxRes

    def _cmpLinks(self, item1, item2):
        val1 = self.getQualiyFun(item1)
        val2 = self.getQualiyFun(item2)

        if val1 is None or val2 is None:
            printDBG('iptvtools.CSelOneLink()_cmpLinks <host>__getLinkQuality() returned None value(s) which is an error(val1=%s, val2=%s)\n\t CORRECT <host>!!!' % (str(val1), str(val2)))
            ret = 0
        elif val1 < val2:
            ret = -1
        elif val1 > val2:
            ret = 1
        else:
            ret = 0
        return ret

    def _cmpLinksBest(self, item1, item2):
        return -1 * self._cmpLinks(item1, item2)

    def getBestSortedList(self):
        printDBG('getBestSortedList')
        sortList = self.listOfLinks[::-1]
        sortList.sort(key=cmp_to_key(self._cmpLinksBest))
        retList = []
        tmpList = []
        for item in sortList:
            linkRes = self.getQualiyFun(item)
            if linkRes <= self.maxRes:
                retList.append(item)
            else:
                tmpList.insert(0, item)
        retList.extend(tmpList)
        return retList

    def getSortedLinks(self, defaultFirst=True):
        printDBG('getSortedLinks defaultFirst[%r]' % defaultFirst)
        sortList = self.listOfLinks[::-1]
        sortList.sort(key=cmp_to_key(self._cmpLinks))
        if len(self.listOfLinks) < 2 or None is self.maxRes:
            return self.listOfLinks

        if defaultFirst:
            # split links to two groups
            # first gorup will meet maxRes
            # second group not
            group1 = []
            group2 = []
            for idx in range(len(self.listOfLinks)):
                if self.getQualiyFun(self.listOfLinks[idx]) <= self.maxRes:
                    group1.append(self.listOfLinks[idx])
                else:
                    group2.append(self.listOfLinks[idx])
            group1.sort(key=cmp_to_key(self._cmpLinks))
            group2.sort(key=cmp_to_key(self._cmpLinks))
            group1.reverse()
            group1.extend(group2)
            return group1

        defIdx = -1
        for idx in range(len(sortList)):
            linkRes = self.getQualiyFun(sortList[idx])
            printDBG("=============== getOneLink [%r] res[%r] maxRes[%r]" % (sortList[idx], linkRes, self.maxRes))
            if linkRes <= self.maxRes:
                defIdx = idx
                printDBG('getOneLink use format %d/%d' % (linkRes, self.maxRes))

        if defaultFirst and -1 < defIdx:
            item = sortList[defIdx]
            del sortList[defIdx]
            sortList.insert(0, item)
        return sortList

    def getOneLink(self):
        printDBG('getOneLink start')
        tab = self.getSortedLinks()
        if len(tab) == 0:
            return tab
        return [tab[0]]
# end CSelOneLink

#############################################################
# prints debugs on screen or to the file
#############################################################
# debugs


def getDebugMode():
    DBG = ''
    try:
        from Components.config import config
        DBG = config.plugins.iptvplayer.debugprint.value
    except Exception:
        file = open(resolveFilename(SCOPE_CONFIG, "settings"))
        for line in file:
            if line.startswith('config.plugins.iptvplayer.debugprint='):
                DBG = line.split("=")[1].strip()
                break
    return DBG


# the three file paths the debug-log config UI offers
DEBUG_LOG_PATHS = ('/hdd/iptv.dbg', '/tmp/iptv.dbg', '/home/root/logs/iptv.dbg')


def GetDebugLogPath():
    """The resolved debug file path, or '' when logging is off / to console."""
    DBG = getDebugMode()
    if not DBG or DBG == 'console':
        return ''
    return '/hdd/iptv.dbg' if DBG == 'debugfile' else DBG


def _debugCfg(name, default):
    try:
        return getattr(config.plugins.iptvplayer, name).value
    except Exception:
        return default


def KeepDebugArtifact(configName):
    """True when debug logging is enabled AND the given per-artifact
    'keep debug files' toggle (config.plugins.iptvplayer.<configName>) is on.
    Used by call sites that leave a helper file (e.g. an .iptv.cmd, a
    temporary JS script) on disk for troubleshooting instead of deleting it
    right away."""
    if getDebugMode() == '':
        return False
    return _debugCfg(configName, True)


def _rotatedGlob(path):
    base, ext = os.path.splitext(path)
    try:
        import glob
        return sorted(glob.glob(base + '-*' + ext))
    except Exception:
        return []


def ClearDebugLogsAtStart():
    """Called from plugin start. Deletes the active debug file plus every
    preset path plus their rotated <base>-<date><ext> siblings - unless the
    user turned 'clear at start' off (default on = the old behaviour).
    Returns True when it actually removed something."""
    if not _debugCfg('debug_clear_on_start', True):
        return False
    targets = set(DEBUG_LOG_PATHS)
    cur = GetDebugLogPath()
    if cur:
        targets.add(cur)
    removed = False
    for path in targets:
        for f in [path] + _rotatedGlob(path):
            try:
                if os.path.exists(f):
                    os.remove(f)
                    removed = True
            except Exception:
                pass
    if removed:
        _g_dbg_day[0] = ''  # the file starts over: the next line gets its date header again
    return removed


_g_dbg_calls = 0
_g_dbg_day = ['']  # day of the last '=== date ===' header written to the debug file


def _enforceDebugLogLimit(path):
    try:
        maxMB = int(_debugCfg('debug_max_size', '0') or '0')
    except Exception:
        maxMB = 0
    if maxMB <= 0:
        return
    try:
        if os.path.getsize(path) < maxMB * 1024 * 1024:
            return
    except Exception:
        return
    try:
        if _debugCfg('debug_on_limit', 'truncate') == 'rotate':
            base, ext = os.path.splitext(path)
            stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
            os.rename(path, '%s-%s%s' % (base, stamp, ext))
            try:
                keep = int(_debugCfg('debug_rotate_keep', '3') or '3')
            except Exception:
                keep = 3
            old = _rotatedGlob(path)
            for f in (old[:-keep] if keep > 0 else old):
                try:
                    os.remove(f)
                except Exception:
                    pass
        else:
            with open(path, 'w'):
                pass
        _g_dbg_day[0] = ''  # truncated / rotated: the next line gets its date header again
    except Exception:
        pass


# Credentials a host knows (an IPTV account's password, a portal's MAC) that also end up in lines the host does
# not write itself - stream urls like /live/<user>/<password>/1.m3u8 in the downloader / player lines. A host
# registers them once, printDBG then masks them in every line (only as a whole word, so a short password does
# not mask parts of other words). Users post their debug log.
_g_log_secrets = {}  # value: when it was registered or found in a line last (monotonic)
_g_log_secrets_forms = {}  # spelling in a line: value
_g_log_secrets_re = [None, False]  # the pattern, up to date
_g_log_secrets_lock = threading.Lock()
# Beyond this number the longest unused values (old session tokens) are forgotten. Never one used within the last
# day, a portal list can hold more accounts than this, and never one that is in the settings.
LOG_SECRETS_MAX = 200
LOG_SECRETS_KEEP_SECONDS = 24 * 3600


def _logSecretForms(value):
    return set([value, value.lower(), value.upper(), urllib_quote(value, safe='')])


def registerLogSecret(*values):
    now = monotonic()
    for value in values:
        try:
            value = ensure_str(value).strip() if value else ''
        except Exception:
            continue
        if len(value) < 3:
            continue
        with _g_log_secrets_lock:
            if value in _g_log_secrets_forms:
                _g_log_secrets[_g_log_secrets_forms[value]] = now
                continue
            _g_log_secrets[value] = now
            _g_log_secrets_forms.update((form, value) for form in _logSecretForms(value))
            _g_log_secrets_re[1] = False  # built by the next line, not for every value of a long account list
            if len(_g_log_secrets) > LOG_SECRETS_MAX:
                _forgetOldLogSecrets(now)


def _forgetOldLogSecrets(now):
    old = sorted((used, value) for value, used in list(_g_log_secrets.items()) if now - used > LOG_SECRETS_KEEP_SECONDS)
    if not old:
        return
    try:
        settings = '\n'.join(str(item.value) for item in config.plugins.iptvplayer.content.items.values() if hasattr(item, 'value'))
    except Exception:
        return
    for used, value in old[:len(_g_log_secrets) - LOG_SECRETS_MAX]:
        if any(form in settings for form in _logSecretForms(value)):
            _g_log_secrets[value] = now
        else:
            del _g_log_secrets[value]
    _g_log_secrets_forms.clear()
    for value in list(_g_log_secrets):
        _g_log_secrets_forms.update((form, value) for form in _logSecretForms(value))


def _maskLogSecret(match):
    value = _g_log_secrets_forms.get(match.group(0))
    if value in _g_log_secrets:
        _g_log_secrets[value] = monotonic()
    return '***'


def maskLogSecrets(text):
    if not _g_log_secrets:
        return text
    try:
        if not _g_log_secrets_re[1]:
            with _g_log_secrets_lock:
                # longest first, so "user%40x" is masked before "user"
                alternatives = '|'.join(re.escape(s) for s in sorted(_g_log_secrets_forms, key=len, reverse=True))
                _g_log_secrets_re[0] = re.compile(r'(?<![A-Za-z0-9])(?:%s)(?![A-Za-z0-9])' % alternatives)
                _g_log_secrets_re[1] = True
        return _g_log_secrets_re[0].sub(_maskLogSecret, text if isinstance(text, str) else str(text))
    except Exception:
        return text


def _debugTimestamp(writeMode='a'):
    """'HH:MM:SS.mmm ' prefix for every line written to the debug file. The first line of a
    day (and of a truncated file) is preceded by a '=== YYYY-MM-DD ===' line, so logs that run
    past midnight or get appended across sessions stay readable."""
    now = datetime.datetime.now()
    day = now.strftime('%Y-%m-%d')
    head = ''
    if writeMode == 'w' or _g_dbg_day[0] != day:
        _g_dbg_day[0] = day
        head = now.strftime('%H:%M:%S.') + '%03d === %s ===\n' % (now.microsecond // 1000, day)
    return head + now.strftime('%H:%M:%S.') + '%03d ' % (now.microsecond // 1000)


def printDBG(DBGtxt, writeMode='a'):
    global _g_dbg_calls
    DBG = getDebugMode()
    if DBG == '':
        return
    DBGtxt = maskLogSecrets(DBGtxt)
    if DBG == 'console':
        print(DBGtxt)
    else:
        if DBG == 'debugfile':
            DBGfile = '/hdd/iptv.dbg'  # backward compatibility
        else:
            DBGfile = DBG
        _g_dbg_calls += 1
        if _g_dbg_calls % 250 == 0:
            _enforceDebugLogLimit(DBGfile)
        DBGtxt = _debugTimestamp(writeMode) + str(DBGtxt)
        try:
            with open(DBGfile, writeMode) as f:
                f.write(DBGtxt + '\n')
        except Exception:
            print("======================EXC printDBG======================")
            print("printDBG(I): %s" % traceback.format_exc())
            print("========================================================")
            try:
                with open(DBGfile, writeMode) as f:
                    f.write(str(DBGtxt) + '\n')
            except Exception:
                print("======================EXC printDBG======================")
                print("printDBG(II): %s" % traceback.format_exc())
                print("========================================================")


#####################################################
# get host list based on files in /hosts folder
#####################################################
g_cacheHostsFromList = None
g_cacheHostsFromFolder = None
g_cachePluginFolder = None


def __isHostNameValid(hostName):
    BLOCKED_MARKER = '_blocked_'
    if len(hostName) > 4 and BLOCKED_MARKER not in hostName and hostName.startswith("host"):
        return True
    return False


def getHostsPath(fileName=''):
    return os.path.join(resolveFilename(SCOPE_PLUGINS), 'Extensions/IPTVPlayer/hosts/', fileName)


def GetHostsFromList(useCache=True):
    global g_cacheHostsFromList
    if useCache and g_cacheHostsFromList is not None and len(g_cacheHostsFromList) > 0:
        return list(g_cacheHostsFromList)

    lhosts = []

    try:
        unique_names = set()
        for f in os.listdir(getHostsPath()):
            if f.endswith((".py", ".pyc")):
                name = os.path.splitext(f)[0]
                if len(name) > 4 and "_blocked_" not in name and name.startswith("host"):
                    unique_names.add(name[4:])

        for filename in unique_names:
            printDBG('getHostsList add host from list hostName: "%s"' % filename)
            lhosts.append(filename)

    except OSError:
        printExc()

    g_cacheHostsFromList = lhosts
    printDBG(str(g_cacheHostsFromList))
    return lhosts


def GetHostsFromFolder(useCache=True):
    global g_cacheHostsFromFolder
    if useCache and g_cacheHostsFromFolder is not None and len(g_cacheHostsFromFolder) > 0:
        return g_cacheHostsFromFolder

    lhosts = []
    try:
        fileList = os.listdir(getHostsPath())
        printDBG('\t len(fileList)=%s' % len(fileList))
        for wholeFileName in fileList:
            # separate file name and file extension
            fileName, fileExt = os.path.splitext(wholeFileName)
            nameLen = len(fileName)
            if fileExt in ['.pyo', '.pyc', '.py'] and nameLen > 4 and __isHostNameValid(fileName):
                if fileName[4:] not in lhosts:
                    lhosts.append(fileName[4:])
                    printDBG('getHostsList add host with fileName: "%s"' % fileName[4:])
        printDBG('iptvtools.getHostsList end')
        lhosts.sort()
    except Exception:
        printDBG('iptvtools.GetHostsList EXCEPTION')

    g_cacheHostsFromFolder = lhosts
    return lhosts


def GetHostsList(fromList=True, fromHostFolder=True, useCache=True):
    lhosts = []
    if fromHostFolder:
        lhosts = GetHostsFromFolder(useCache)

    # when new option to remove not enabled host is enabled
    # on list should be also host which are not normally in
    # the folder, so we will read first predefined list
    if fromList:
        tmp = GetHostsFromList(useCache)
        for host in tmp:
            if host not in lhosts:
                lhosts.append(host)

    return lhosts


def GetEnabledHostsList():
    hostsList = GetHostsList(fromList=True, fromHostFolder=True)
    enabledHostsList = []
    for hostName in hostsList:
        if IsHostEnabled(hostName):
            enabledHostsList.append(hostName)
    return enabledHostsList


def SortHostsList(hostsList):
    hostsList = list(hostsList)
    hostsOrderList = GetHostsOrderList()
    sortedList = []
    for item in hostsOrderList:
        if item in hostsList:
            sortedList.append(item)
            hostsList.remove(item)
    sortedList.extend(hostsList)
    return sortedList


def SaveHostsOrderList(list, fileName="iptvplayerhostsorder"):
    printDBG('SaveHostsOrderList begin')
    fname = GetMigratedHostOrderFile(fileName)
    try:
        AtomicWriteText(fname, ''.join(item + '\n' for item in list))
    except Exception:
        printExc()


def GetHostsOrderList(fileName="iptvplayerhostsorder"):
    printDBG('GetHostsOrderList begin')
    fname = GetMigratedHostOrderFile(fileName)
    list = []
    try:
        if fileExists(fname):
            with open(fname, 'r') as f:
                content = f.readlines()
            for item in content:
                item = item.strip()
                if len(item):
                    list.append(item)
        else:
            printDBG('GetHostsOrderList file[%s] not exists' % fname)
    except Exception:
        printExc()
    return list


# HD versions of list skins whose Full HD version scales itself to every resolution now
MERGED_SKINS = {name + '_720p': name + '_1080p' for name in ('Adam', 'Joker', 'MiniTV_black', 'PiratesOfTheCaribbean', 'Rafalcoo')}


def GetMergedSkin(name):
    # the skin that took the place of a removed one, '' when name is still there or was never merged
    if name in MERGED_SKINS and not os.path.isdir(GetSkinsDir(name)):
        return MERGED_SKINS[name]
    return ''


def GetSkinTitle(name):
    # "Halidri_Left_1080p2" -> "Halidri Left 2": the skins scale themselves, the resolution they were drawn for
    # tells nothing
    return re.sub(r'_(?:720|1080)p(\d*)$', r' \1', name).replace('_', ' ').strip()


def GetSkinsList():
    printDBG('getSkinsList begin')
    skins = []
    SKINS_PATH = resolveFilename(SCOPE_PLUGINS, 'Extensions/IPTVPlayer/skins/')
    fileList = os.listdir(SKINS_PATH)
    titles = [GetSkinTitle(filename) for filename in fileList]
    for filename, title in zip(fileList, titles):
        # two folders with the same title (an older version copied by hand): their full names
        skins.append((filename, title if titles.count(title) == 1 else filename))
    skins.sort()
    skins.insert(0, ("", _("Default")))
    printDBG('getSkinsList end')
    return skins


# hosts that only play through TorrServer - the same hosts as the "torrent" group of hosts/hostgroups.txt
# (tests/test_torrent_hosts.py keeps both in sync); hidden everywhere while torrent playback is off
TORRENT_HOSTS = ('arabp2p', 'eztv', 'torrent9', 'torrentdb', 'torrentgalaxy', 'yts')


def IsTorrentPlaybackEnabled():
    try:
        return bool(config.plugins.iptvplayer.torrserver_enabled.value)
    except Exception:
        return False


def IsHostEnabled(hostName, switchOnly=False):
    # switchOnly: just the host's own on/off switch (host settings, the switch in the web interface)
    hostEnabled = False
    try:
        if getattr(config.plugins.iptvplayer, 'host' + hostName).value:
            hostEnabled = True
    except Exception:
        hostEnabled = False
    if hostEnabled and not switchOnly and hostName in TORRENT_HOSTS:
        hostEnabled = IsTorrentPlaybackEnabled()
    return hostEnabled


# host titles for the lists, read from the host file instead of importing it:
# almost every host has "def gettytul(): return '<fixed text>'" (or _('<text>')),
# so showing a group no longer loads all its hosts - only the one opened
_HOST_TITLE_DEF_RE = re.compile(r'^def\s+gettytul\s*\(\s*\)\s*:\s*(?:#.*)?$')
# (the lines are rstrip()ed before they are matched)
_HOST_TITLE_RETURN_RE = re.compile(r'''^\s+return\s+(_\(\s*)?([rRuU]?(?:'[^'\\]*(?:\\.[^'\\]*)*'|"[^"\\]*(?:\\.[^"\\]*)*"))\s*(\)\s*)?(?:#.*)?$''')
_HOST_TITLE_DOC_RE = re.compile(r'''^\s+[rRuU]?("""|\'\'\'|"|').*\1$''')
_HOST_TITLE_CACHE = {}


def _readHostTitleFromFile(path):
    # -> the fixed title of the host file's gettytul(), or None when it is not
    # a single "return <string>" (then the caller imports the host as before)
    from ast import literal_eval
    with io.open(path, 'r', encoding='utf-8', errors='replace') as f:
        for line in f:
            if _HOST_TITLE_DEF_RE.match(line.rstrip()):
                break
        else:
            return None
        title = None
        docSkipped = False
        for line in f:
            line = line.rstrip()
            if line.strip() == '' or line.lstrip().startswith('#'):
                continue
            if title is None:
                if not docSkipped and not line.lstrip().startswith('return') and _HOST_TITLE_DOC_RE.match(line):
                    # one-line docstring
                    docSkipped = True
                    continue
                match = _HOST_TITLE_RETURN_RE.match(line)
                if not match or bool(match.group(1)) != bool(match.group(3)):
                    return None
                title = literal_eval(match.group(2))
                if not isinstance(title, str):
                    title = ensure_str(title)
                if match.group(1):
                    title = _(title)
                continue
            # anything indented after the return means more body -> not a fixed title
            return title if not line[0].isspace() else None
        return title


def _getFileKey(path):
    try:
        st = os.stat(path)
        return (st.st_mtime, st.st_size)
    except Exception:
        return None


_HOST_TITLE_URL_RE = re.compile(r'^https?://(?:www\.)?([^\s?#]+?)/?$')


def ShortHostTitle(title):
    # a web address title without "https://", "www." and the closing "/" ("https://www.arte.tv/" -> "arte.tv",
    # "https://www.dr.dk/drtv/" -> "dr.dk/drtv"); names ("ARADrama") stay as they are
    match = _HOST_TITLE_URL_RE.match(title.strip())
    return match.group(1) if match else title


def GetHostListTitle(title):
    # a host's title in the host lists (list view, simple list, search results, folder tick list), shortened
    # with "Host titles in lists" = "Short name"
    try:
        if config.plugins.iptvplayer.host_list_titles.value == "short":
            return ShortHostTitle(title)
    except AttributeError:
        pass  # option not defined yet (iptvconfig not loaded) or no text title
    return title


def GetHostTitle(hostName):
    # gettytul() of a host without loading the host; None when the host is
    # broken (only noticed if its title needs the import). Installs with
    # only the compiled hosts (openATV feed: .pyc without .py) -> read from
    # the .pyc, else import as before.
    path = getHostsPath('host%s.py' % hostName)
    pycPath = None
    key = _getFileKey(path)
    if key is None:
        pycPath = getHostsPath('host%s.pyc' % hostName)
        key = _getFileKey(pycPath)
    cached = _HOST_TITLE_CACHE.get(hostName)
    if cached and cached[0] == key:
        return cached[1]
    title = None
    if key is not None and pycPath is None:
        try:
            title = _readHostTitleFromFile(path)
        except Exception:
            printExc()
    elif key is not None:
        info = _readHostPyc(pycPath)
        title = info.get('title')
        if title is not None and info.get('translate'):
            title = _(title)
    if title is None:
        try:
            module = __import__('Plugins.Extensions.IPTVPlayer.hosts.host' + hostName, globals(), locals(), ['gettytul'], 0)
            title = module.gettytul()
        except Exception:
            printExc('get host name exception for host "%s"' % hostName)
            return None
    _HOST_TITLE_CACHE[hostName] = (key, title)
    return title


# 'LAST_MODIFIED = "07.10.2026"' (line 2 of every host) - code, not a comment,
# so it is still there in a .pyc. Hosts from other sources may still have the
# old "# Last Modified: ..." comment, also as dd/mm/yyyy or yyyy-mm-dd
_HOST_DATE = r'''(\d{1,4})[./-](\d{1,2})[./-](\d{2,4})'''
_HOST_LAST_MODIFIED_RE = re.compile(r'''^LAST_MODIFIED\s*=\s*['"]''' + _HOST_DATE + r'''['"]''', re.MULTILINE)
_HOST_LAST_MODIFIED_COMMENT_RE = re.compile(r'#\s*Last\s*Modified\s*:?\s*' + _HOST_DATE, re.IGNORECASE)
# hostxxx: '\tXXXversion = "2026.10.07.1"' in its Host class
_HOST_XXX_VERSION_RE = re.compile(r'''^\s+XXXversion\s*=\s*['"]([^'"]+)['"]''')
_HOST_PYC_CACHE = {}
# opcodes that mean nothing for the patterns read from a .pyc below (and
# differ between the Python versions)
_PYC_SKIP_OPS = frozenset(('RESUME', 'CACHE', 'NOP', 'PUSH_NULL', 'PRECALL', 'KW_NAMES', 'EXTENDED_ARG', 'NOT_TAKEN', 'COPY_FREE_VARS', 'MAKE_CELL'))
_PYC_CALL_OPS = frozenset(('CALL', 'CALL_FUNCTION', 'CALL_METHOD'))


def _formatHostDate(day, month, year):
    if len(day) == 4:
        day, year = year, day
    if len(year) == 2:
        year = '20' + year
    return '%02d.%02d.%s' % (int(day), int(month), year)


def _readHostInfoFromFile(path, withVersion=False):
    # -> {'modified': 'dd.mm.yyyy', 'version': x} from the host file, keys only
    # when found. The date is in the header (only its start is read - hostxxx
    # alone is 1.5 MB), the version only in hostxxx (withVersion: whole file)
    info = {}
    with io.open(path, 'r', encoding='utf-8', errors='ignore') as f:
        head = f.read(4096)
        match = _HOST_LAST_MODIFIED_RE.search(head) or _HOST_LAST_MODIFIED_COMMENT_RE.search(head)
        if match:
            info['modified'] = _formatHostDate(*match.groups())
        if withVersion:
            f.seek(0)
            for line in f:
                match = _HOST_XXX_VERSION_RE.match(line)
                if match:
                    info['version'] = match.group(1)
                    break
    return info


def _pycOps(code):
    # (opname, argval) of the code object, generated one by one
    import dis
    return ((ins.opname, ins.argval) for ins in dis.get_instructions(code) if ins.opname not in _PYC_SKIP_OPS)


def _pycCodeOf(code, name):
    # code object of the function/class "name" defined at the top level
    for const in code.co_consts:
        if hasattr(const, 'co_code') and const.co_name == name:
            return const
    return None


def _pycStoredText(code, name):
    # "name = 'text'" at the top level of the code object -> 'text'. Walks the
    # raw bytecode and stops at the first match (LAST_MODIFIED is line 2, the
    # rest of a host is not read) - dis would analyse the whole code first
    from opcode import opmap
    loadConst, storeName, extendedArg, cache = opmap['LOAD_CONST'], opmap['STORE_NAME'], opmap['EXTENDED_ARG'], opmap.get('CACHE', -1)
    raw = code.co_code
    previous = None
    extended = 0
    for idx in range(0, len(raw) - 1, 2):
        op, arg = raw[idx], raw[idx + 1] | extended
        if op == extendedArg:
            extended = arg << 8
            continue
        extended = 0
        if op == cache:
            continue
        if op == storeName and code.co_names[arg] == name:
            value = code.co_consts[previous[1]] if previous and previous[0] == loadConst else None
            return value if isinstance(value, str) else None
        previous = (op, arg)
    return None


def _pycFixedTitle(code):
    # gettytul() as "return 'text'" -> ('text', False), "return _('text')" ->
    # ('text', True), anything else -> (None, False)
    ops = list(_pycOps(code))
    if ops and ops[-1][0] == 'RETURN_CONST':
        # Python 3.12/3.13: one opcode for "return <constant>"
        ops = ops[:-1] + [('LOAD_CONST', ops[-1][1]), ('RETURN_VALUE', None)]
    if len(ops) == 2 and ops[0][0] == 'LOAD_CONST' and isinstance(ops[0][1], str) and ops[1][0] == 'RETURN_VALUE':
        return ops[0][1], False
    if len(ops) == 4 and ops[0] in (('LOAD_GLOBAL', '_'), ('LOAD_NAME', '_')) and ops[1][0] == 'LOAD_CONST' and isinstance(ops[1][1], str) \
            and ops[2][0] in _PYC_CALL_OPS and ops[3][0] == 'RETURN_VALUE':
        return ops[1][1], True
    return None, False


def _readHostPyc(path):
    # -> {'title': x, 'translate': bool, 'modified': 'dd.mm.yyyy', 'version': x}
    # of a compiled host (keys only when found), read from the code in the
    # .pyc - nothing of the host runs, nothing is imported. Cached per file.
    key = _getFileKey(path)
    if key is None:
        return {}
    cached = _HOST_PYC_CACHE.get(path)
    if cached and cached[0] == key:
        return cached[1]
    info = {}
    try:
        import marshal
        from importlib.util import MAGIC_NUMBER
        with open(path, 'rb') as f:
            data = f.read()
        # a .pyc of another Python version can not be read (nor imported)
        if data[:4] == MAGIC_NUMBER:
            code = marshal.loads(data[16:])
            modified = _pycStoredText(code, 'LAST_MODIFIED')
            match = re.match(_HOST_DATE + '$', modified or '')
            if match:
                info['modified'] = _formatHostDate(*match.groups())
            function = _pycCodeOf(code, 'gettytul')
            if function is not None:
                title, translate = _pycFixedTitle(function)
                if title is not None:
                    info['title'] = title
                    info['translate'] = translate
            hostClass = _pycCodeOf(code, 'Host')
            version = _pycStoredText(hostClass, 'XXXversion') if hostClass is not None else None
            if version:
                info['version'] = version
    except Exception:
        printExc()
    _HOST_PYC_CACHE[path] = (key, info)
    return info


def GetHostInfo(hostName):
    # {'modified': 'dd.mm.yyyy', 'version': x} of a host without loading it
    # (keys only when known): read from its .py, else from its .pyc
    path = getHostsPath('host%s.py' % hostName)
    if os.path.isfile(path):
        return _readHostInfoFromFile(path, withVersion=(hostName == 'xxx'))
    info = _readHostPyc(getHostsPath('host%s.pyc' % hostName))
    return dict((k, info[k]) for k in ('modified', 'version') if k in info)


def GetHostLoadInfo(hostName, module):
    # one log line for a loaded host: its date (and hostxxx version), the file
    # it came from and a short md5 of that file - a host copied from a forum
    # test bundle or a mod package often has the same date as the feed one
    import hashlib
    info = GetHostInfo(hostName)
    parts = ['modified[%s]' % info.get('modified', '?')]
    if info.get('version'):
        parts.append('version[%s]' % info['version'])
    path = getattr(module, '__file__', '') or ''
    try:
        md5 = hashlib.md5()
        with open(path, 'rb') as f:
            for chunk in iter(lambda: f.read(65536), b''):
                md5.update(chunk)
        parts.append('file[%s] md5[%s]' % (os.path.basename(path), md5.hexdigest()[:8]))
    except Exception:
        parts.append('file[%s] md5[?]' % os.path.basename(path))
    return ' '.join(parts)

##############################################################
# check if we have enough free space
# if required == None return free space instead of comparing
# default unit = MB
##############################################################


def FreeSpace(katalog, requiredSpace, unitDiv=1024 * 1024):
    try:
        s = os.statvfs(katalog)
        freeSpace = s.f_bfree * s.f_frsize  # all free space
        if 512 > (freeSpace / (1024 * 1024)):
            freeSpace = s.f_bavail * s.f_frsize
        freeSpace = freeSpace / unitDiv
    except Exception:
        printExc()
        freeSpace = -1
    printDBG("FreeSpace freeSpace[%s] requiredSpace[%s] unitDiv[%s]" % (freeSpace, requiredSpace, unitDiv))
    if None is requiredSpace:
        return freeSpace
    else:
        if freeSpace >= requiredSpace:
            return True
        else:
            return False


def IsValidFileName(name, NAME_MAX=255):
    prohibited_characters = ['/', "\000", '\\', ':', '*', '<', '>', '|', '"']
    if isinstance(name, str) and (1 <= len(name) <= NAME_MAX):
        for it in name:
            if it in prohibited_characters:
                return False
        return True
    return False


def RemoveDisallowedFilenameChars(name, replacment='.'):
    prohibited_characters = ['/', "\000", '\\', ':', '*', '<', '>', '|', '"']
    for item in prohibited_characters:
        name = name.replace(item, replacment).replace(replacment + replacment, replacment)
    return name


def touch(fname, times=None):
    try:
        with open(fname, 'a'):
            os.utime(fname, times)
        return True
    except Exception:
        printExc()
        return False


def mkdir(newdir):
    """ Wrapper for the os.mkdir function
        returns status instead of raising exception
    """
    try:
        os.mkdir(newdir)
        sts = True
        msg = _('Folder "%s" has been created.') % newdir
    except Exception:
        sts = False
        msg = _('Folder "%s" can not be created.') % newdir
        printExc()
    return sts, msg


def mkdirs(newdir, raiseException=False):
    """ Create a directory and all parent folders.
        Features:
        - parent directories will be created
        - if directory already exists, then do nothing
        - if there is another filsystem object with the same name, raise an exception
    """
    printDBG('mkdirs: "%s"' % newdir)
    try:
        if os.path.isdir(newdir):
            pass
        elif os.path.isfile(newdir):
            raise OSError("cannot create directory, file already exists: '%s'" % newdir)
        else:
            head, tail = os.path.split(newdir)
            if head and not os.path.isdir(head) and not os.path.ismount(head) and not os.path.islink(head):
                mkdirs(head)
            if tail:
                os.mkdir(newdir)
        return True
    except Exception as e:
        printDBG('Exception mkdirs["%s"]' % e)
        if raiseException:
            raise e
    return False


def IsSameDir(pathA, pathB):
    # "/x/cache" vs "/x/cache/" or a symlinked spelling must compare equal
    try:
        return os.path.realpath(pathA) == os.path.realpath(pathB)
    except Exception:
        return pathA == pathB


def IsSameOrSubDir(path, parent):
    # path is parent itself or lies somewhere below it (resolved, so symlinked spellings count too)
    try:
        path = os.path.join(os.path.realpath(path), '')
        parent = os.path.join(os.path.realpath(parent), '')
    except Exception:
        return False
    return path.startswith(parent)


_DRIVE_DIRS = ('/media/', '/mnt/', '/autofs/', '/hdd/', '/usb/', '/tmp/')


def GetConfigDirStorageWarning(path):
    # the config folder is normally on the flash, so only a folder on a drive that is not there is worth a warning
    if not any(IsSameOrSubDir(path, driveDir) for driveDir in _DRIVE_DIRS) or IsRealStoragePresent(path):
        return ''
    printDBG('Storage: config folder [%s] has no real storage' % path)
    return _('There is no storage device under "%s". The favourites, watched status, search history and host order saved there are missing until the drive is mounted, and what is saved now is hidden or lost then.') % path


_RAM_FS_TYPES = ('tmpfs', 'ramfs', 'devtmpfs')


def _GetFsTypeFromMounts(resolvedPath, mountsText):
    # fs type of the longest matching mount point; for equal mount points the later entry wins
    bestMountPoint = ''
    fsType = ''
    for line in mountsText.splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        mountPoint = parts[1].replace('\\040', ' ')  # /proc/mounts escapes blanks
        if resolvedPath == mountPoint or resolvedPath.startswith(mountPoint.rstrip('/') + '/'):
            if len(mountPoint) >= len(bestMountPoint):
                bestMountPoint = mountPoint
                fsType = parts[2]
    return fsType


def _IsDiskBlockDevice(dev):
    # the block device behind a device number is a disk (sda1, nvme0n1p1: HDD, SSD, USB stick), not the box's
    # flash (mmcblk*, mtd*; ubifs has no block device at all)
    try:
        name = os.path.basename(os.path.realpath('/sys/dev/block/%d:%d' % (os.major(dev), os.minor(dev))))
    except Exception:
        return False
    return name.startswith(('sd', 'nvme', 'hd'))


def IsRealStoragePresent(path):
    # nearest existing ancestor on another device than "/" (an empty mount-point folder on flash is not storage)
    check = path.rstrip('/') or '/'
    while not os.path.isdir(check):
        parent = os.path.dirname(check)
        if parent == check:
            break
        check = parent
    try:
        rootDev = os.stat('/').st_dev
        # the device of "/" is the box's flash - unless the image itself runs from a disk (NeoBoot, USB boot)
        if os.stat(check).st_dev == rootDev and not _IsDiskBlockDevice(rootDev):
            return False
    except Exception:
        return False
    # another device is not enough: some images mount a tiny tmpfs on /media (RAM, gone after reboot)
    try:
        with open('/proc/mounts') as f:
            fsType = _GetFsTypeFromMounts(os.path.realpath(check), f.read())
    except Exception:
        fsType = ''  # cannot tell -> keep the device-number verdict
    return fsType not in _RAM_FS_TYPES


def IsPathWritable(path):
    # used once the user has chosen a path: no "separate storage" requirement
    try:
        return os.path.isdir(path) and os.access(path, os.W_OK)
    except Exception:
        return False


def rm(fullname):
    try:
        if os.path.exists(fullname):
            os.remove(fullname)
        return True
    except Exception:
        printExc()
    return False


def rmtree(path, ignore_errors=False, onerror=None):
    """Recursively delete a directory tree.
    If ignore_errors is set, errors are ignored; otherwise, if onerror
    is set, it is called to handle the error with arguments (func,
    path, exc_info) where func is os.listdir, os.remove, or os.rmdir;
    path is the argument to that function that caused it to fail; and
    exc_info is a tuple returned by sys.exc_info(). If ignore_errors
    is false and onerror is None, an exception is raised.
    """
    if ignore_errors:
        def onerror(*args):
            pass
    elif onerror is None:
        def onerror(*args):
            raise
    try:
        if os.path.islink(path):
            # symlinks to directories are forbidden, see bug #1669
            raise OSError("Cannot call rmtree on a symbolic link")
    except OSError:
        onerror(os.path.islink, path)
        # can't continue even if onerror hook returns
        return
    names = []
    try:
        names = os.listdir(path)
    except os.error:
        onerror(os.listdir, path)
    for name in names:
        fullname = os.path.join(path, name)
        try:
            mode = os.lstat(fullname).st_mode
        except os.error:
            mode = 0
        if stat.S_ISDIR(mode):
            rmtree(fullname, ignore_errors, onerror)
        else:
            try:
                os.remove(fullname)
            except os.error:
                onerror(os.remove, fullname)
    try:
        os.rmdir(path)
    except os.error:
        onerror(os.rmdir, path)


def CleanOldFilesInDir(path, days):
    # days <= 0 = never; empty subdirectories are left
    try:
        days = int(days)
    except Exception:
        days = 0
    if days <= 0:
        return
    cutoff = time() - days * 86400
    try:
        for root, dirs, files in os.walk(path):
            for fileName in files:
                filePath = os.path.join(root, fileName)
                try:
                    if os.path.getmtime(filePath) < cutoff:
                        os.remove(filePath)
                except Exception:
                    printExc()
    except Exception:
        printExc()


def IsPathSafeToWipe(path):
    # backstop for the "delete everything" actions: refuse "/", mount points, system and home dirs.
    # Checked as typed AND resolved: on OE images /tmp is a symlink to /var/volatile/tmp.
    try:
        spellings = (os.path.normpath(path).rstrip('/'), os.path.realpath(path).rstrip('/'))
    except Exception:
        return False
    for spelling in spellings:
        if not spelling:                       # "/"
            return False
        if spelling.count('/') < 2:            # any top-level folder (/tmp, /media, /usr, ...)
            return False
        if spelling in ('/etc/enigma2', '/usr/lib', '/usr/bin', '/usr/share', '/var/tmp', '/var/volatile', '/var/volatile/tmp', '/home/root'):
            return False
        try:
            if os.path.ismount(spelling):
                return False
        except Exception:
            return False
    return True


def RemoveDirContents(path, keepDirs=()):
    # keepDirs: folders (anywhere below path) that stay with everything in them
    try:
        for name in os.listdir(path):
            fullname = os.path.join(path, name)
            if os.path.isdir(fullname) and any(IsSameOrSubDir(keepDir, fullname) for keepDir in keepDirs):
                if os.path.islink(fullname) or any(IsSameDir(keepDir, fullname) for keepDir in keepDirs):
                    printDBG('RemoveDirContents: [%s] is still used, kept' % fullname)
                else:
                    RemoveDirContents(fullname, keepDirs)
            elif os.path.isdir(fullname) and not os.path.islink(fullname):
                rmtree(fullname, ignore_errors=True)
            else:
                rm(fullname)
    except Exception:
        printExc()


def GetFileSize(filepath):
    try:
        return os.stat(filepath).st_size
    except Exception:
        return -1


def DownloadFile(url, filePath):
    printDBG('DownloadFile [%s] from [%s]' % (filePath, url))
    try:
        downloadFile = urlopen(url, timeout=30)
        output = open(filePath, 'wb')
        output.write(downloadFile.read())
        output.close()
        # not iptv_system(): this runs in a worker thread
        os.sync()
        return True
    except Exception:
        printExc()
        try:
            if os.path.exists(filePath):
                os.remove(filePath)
            return False
        except Exception:
            printExc()
            return False

########################################################
#                     For icon manager
########################################################


def GetLastDirNameFromPath(path):
    path = os.path.normcase(path)
    if path[-1] == '/':
        path = path[:-1]
    dirName = path.split('/')[-1]
    return dirName


def GetIconDirBaseName():
    # no leading dot: dot folders are hidden in file managers and Samba shares
    return 'iptvplayer_icons_'


def GetLegacyIconDirBaseName():
    return '.iptvplayer_icons_'


def GetIconsDirPrefix(dirName):
    # folders with the old ".iptvplayer_icons_" prefix are handled like new ones
    for prefix in (GetIconDirBaseName(), GetLegacyIconDirBaseName()):
        if dirName.startswith(prefix):
            return prefix
    return None


def CheckIconName(name):
    # check if name is correct
    if 36 == len(name) and '.jpg' == name[-4:]:
        try:
            int(name[:-4], 16)
            return True
        except Exception:
            pass
    return False


def GetNewIconsDirName():
    return "%s%f" % (GetIconDirBaseName(), float(time()))


def CheckIconsDirName(path):
    dirName = GetLastDirNameFromPath(path)
    baseName = GetIconsDirPrefix(dirName)
    if baseName is not None:
        try:
            float(dirName[len(baseName):])
            return True
        except Exception:
            pass
    return False


def GetIconsDirs(basePath):
    iconsDirs = []
    try:
        list = os.listdir(basePath)
        for item in list:
            currPath = os.path.join(basePath, item)
            if os.path.isdir(currPath) and not os.path.islink(currPath) and CheckIconsDirName(item):
                iconsDirs.append(item)
    except Exception:
        printExc()
    return iconsDirs


def GetIconsFilesFromDir(basePath):
    iconsFiles = []
    if CheckIconsDirName(basePath):
        try:
            list = os.listdir(basePath)
            for item in list:
                currPath = os.path.join(basePath, item)
                if os.path.isfile(currPath) and not os.path.islink(currPath) and CheckIconName(item):
                    iconsFiles.append(item)
        except Exception:
            printExc()

    return iconsFiles


def GetCreationIconsDirTime(fullPath):
    try:
        dirName = GetLastDirNameFromPath(fullPath)
        baseName = GetIconsDirPrefix(dirName)
        return float(dirName[len(baseName):])
    except Exception:
        return None


def GetCreateIconsDirDeltaDateInDays(fullPath):
    ret = -1
    createTime = GetCreationIconsDirTime(fullPath)
    if None is not createTime:
        try:
            currTime = datetime.datetime.now()
            modTime = datetime.datetime.fromtimestamp(createTime)
            deltaTime = currTime - modTime
            ret = deltaTime.days
        except Exception:
            printExc()
    return ret


def RemoveIconsDirByPath(path):
    printDBG("RemoveIconsDirByPath[%s]" % path)
    RemoveAllFilesIconsFromPath(path)
    try:
        os.rmdir(path)
    except Exception:
        printExc('RemoveIconsDirByPath dir[%s] is not empty' % path)


def RemoveOldDirsIcons(path, deltaInDays='7'):
    deltaInDays = int(deltaInDays)
    try:
        iconsDirs = GetIconsDirs(path)
        for item in iconsDirs:
            currDir = os.path.join(path, item)
            delta = GetCreateIconsDirDeltaDateInDays(currDir)  # we will check only directory date
            if delta >= 0 and deltaInDays >= 0 and delta >= deltaInDays:
                RemoveIconsDirByPath(currDir)
    except Exception:
        printExc()


def RemoveAllFilesIconsFromPath(path):
    printDBG("RemoveAllFilesIconsFromPath")
    try:
        list = os.listdir(path)
        for item in list:
            filePath = os.path.join(path, item)
            # (.part: a cover of the INFO view that was not loaded completely)
            if CheckIconName(item[:-5] if item.endswith('.part') else item) and os.path.isfile(filePath):
                printDBG('RemoveAllFilesIconsFromPath img: ' + filePath)
                try:
                    os.remove(filePath)
                except Exception:
                    printDBG("ERROR while removing file %s" % filePath)
    except Exception:
        printExc('ERROR: in RemoveAllFilesIconsFromPath')


def RemoveAllDirsIconsFromPath(path, old=False):
    if old:
        RemoveAllFilesIconsFromPath(path)
    else:
        try:
            iconsDirs = GetIconsDirs(path)
            for item in iconsDirs:
                currDir = os.path.join(path, item)
                RemoveIconsDirByPath(currDir)
        except Exception:
            printExc()


def formatBytes(bytes, precision=2):
    import math
    units = ['B', 'KB', 'MB', 'GB', 'TB']
    bytes = max(bytes, 0)
    if bytes:
        pow = math.log(bytes)
    else:
        pow = 0
    pow = math.floor(pow / math.log(1024))
    pow = min(pow, len(units) - 1)
    bytes /= math.pow(1024, pow)
    return ("%s%s" % (str(round(bytes, precision)), units[int(pow)]))


def remove_html_markup(s, replacement=''):
    tag = False
    quote = False
    out = ""
    for c in s:
        if c == '<' and not quote:
            tag = True
        elif c == '>' and not quote:
            tag = False
            out += replacement
        elif (c == '"' or c == "'") and tag:
            quote = not quote
        elif not tag:
            out = out + c
    return re.sub(r'&\w+;', ' ', out)


# per-host toggle for whether reusing a history entry bumps it back to the
# top. Stored as a tiny ".mru" sidecar next to the history file itself, not
# through the Components.config tree, so it stays host-scoped without a
# static per-host config entry. Shared by CSearchHistoryHelper (which knows
# its own PATH_FILE) and SearchHistoryEditor (which only ever gets a plain
# historyFile path) so both sides read/write the exact same file/format.
def getReorderOnReuseEnabled(path):
    try:
        flagFile = path + '.mru'
        if os.path.isfile(flagFile):
            with io.open(flagFile, 'r', encoding='utf-8', errors='ignore', newline='') as f:
                return f.read().strip() != '0'
    except Exception:
        printExc('getReorderOnReuseEnabled EXCEPTION')
    return True


def setReorderOnReuseEnabled(path, enabled):
    try:
        AtomicWriteText(path + '.mru', u'1' if enabled else u'0')
        return True
    except Exception:
        printExc('setReorderOnReuseEnabled EXCEPTION')
        return False


# T9 numeric-keypad "jump to entry starting with this letter" search, used
# by both the search-history list (iptvplayerwidget.py) and the search
# history editor (searchhistoryeditor.py) to jump within their own list of
# entries. Wraps around the list starting just after currentIdx. getTitle(idx)
# returns the raw title for entry idx; returns -1 if nothing matches.
def findT9JumpIndex(total, currentIdx, letter, getTitle):
    if total <= 0:
        return -1
    if currentIdx is None or currentIdx < 0:
        currentIdx = -1
    letter = letter.lower()
    for offset in range(1, total + 1):
        title = getTitle((currentIdx + offset) % total)
        try:
            title = title.lower()
        except Exception:
            title = str(title).lower()
        if title.startswith(letter):
            return (currentIdx + offset) % total
    return -1


class CSearchHistoryHelper():
    TYPE_SEP = '|--TYPE--|'
    lastPattern = None  # what the pattern file holds, None: not known

    def __init__(self, name, storeTypes=False):
        self.length = None
        printDBG('CSearchHistoryHelper.__init__')
        self.storeTypes = storeTypes
        try:
            printDBG('CSearchHistoryHelper.__init__ name = "%s"' % name)
            self.PATH_FILE = GetSearchHistoryDir(name + ".txt")
        except Exception:
            printExc('CSearchHistoryHelper.__init__ EXCEPTION')

    def doRemove(self):
        printDBG('CSearchHistoryHelper.doRemove file = "%s"' % self.PATH_FILE)
        self.length = 0
        msg = 1, _('Unable to comply. Search History is empty.')
        try:
            if os.path.isfile(self.PATH_FILE):
                os.remove(self.PATH_FILE)
                msg = 0, _('Search History successfully deleted.')
        except Exception:
            pass
        return msg

    def getLength(self):
        if self.length is None:
            self.length = 0
            if os.path.isfile(self.PATH_FILE):
                try:
                    with io.open(self.PATH_FILE, 'r', encoding='utf-8', errors='ignore', newline='') as file:
                        self.length = sum(1 for _line in file)
                except Exception:
                    pass

        if self.length:
            return _("Number of items in search history: %d") % self.length
        else:
            return _("Search History is empty.")

    def getHistoryList(self):
        printDBG('CSearchHistoryHelper.getHistoryList from file = "%s"' % self.PATH_FILE)
        historyList = []

        if os.path.isfile(self.PATH_FILE):
            try:
                file = io.open(self.PATH_FILE, 'r', encoding='utf-8', errors='ignore', newline='')
                for line in file:
                    value = line.replace('\n', '').strip()
                    if len(value) > 0:
                        try:
                            historyList.insert(0, ensure_str(value))
                        except Exception:
                            printExc()
                file.close()
            except Exception:
                printExc()
                return []
        else:
            return []

        orgLen = len(historyList)
        # remove duplicates
        # last 50 searches patterns are stored - de-duplicate first, so repeats don't eat up the size limit
        uniqHistoryList = []
        for i in historyList:
            if i not in uniqHistoryList:
                uniqHistoryList.append(i)
        historyList = uniqHistoryList[:config.plugins.iptvplayer.search_history_size.value]

        # strip file if it has to big overhead
        if orgLen - len(historyList) > 50:
            self._saveHistoryList(historyList)

        # now type also can be stored
        #################################
        newList = []
        for histItem in historyList:
            fields = histItem.split(self.TYPE_SEP)
            if 2 == len(fields):
                newList.append({'pattern': fields[0], 'type': fields[1]})
            elif self.storeTypes:
                newList.append({'pattern': fields[0]})

        if len(newList) > 0:
            return newList
        #################################

        return historyList

    def addHistoryItem(self, itemValue, itemType=None):
        printDBG('CSearchHistoryHelper.addHistoryItem to file = "%s"' % self.PATH_FILE)
        try:
            if config.plugins.iptvplayer.search_history_size.value > 0:
                value = itemValue
                if None is not itemType:
                    value = value + self.TYPE_SEP + itemType
                # re-adding an already-present entry should just bump it back
                # to the most recent position instead of piling up duplicate
                # lines (file is oldest-first, one entry per line, same as
                # getHistoryList() reads it)
                lines = []
                if os.path.isfile(self.PATH_FILE):
                    file = io.open(self.PATH_FILE, 'r', encoding='utf-8', errors='ignore', newline='')
                    for line in file:
                        existing = line.replace('\n', '').strip()
                        if len(existing) > 0 and existing != value:
                            lines.append(existing)
                    file.close()
                lines.append(value)
                AtomicWriteText(self.PATH_FILE, ''.join(line + '\n' for line in lines))
                printDBG('Added pattern: "%s"' % itemValue)
                self.length = len(lines)
        except Exception:
            printExc('CSearchHistoryHelper.addHistoryItem EXCEPTION')

    # per-host toggle: reusing an entry from the history list normally bumps
    # it back to the top (see addHistoryItem above). Some hosts benefit more
    # from a stable, alphabetically-jumpable list (T9 jump in the search
    # history), so this can be switched off per host from SearchHistoryEditor.
    # Stored as a tiny sidecar next to the history file itself, not through
    # the Components.config tree, so it stays host-scoped without needing a
    # static per-host config entry declared anywhere.
    def isReorderOnReuseEnabled(self):
        return getReorderOnReuseEnabled(self.PATH_FILE)

    def _saveHistoryList(self, list):
        printDBG('CSearchHistoryHelper._saveHistoryList to file = "%s"' % self.PATH_FILE)
        try:
            l = len(list)
            AtomicWriteText(self.PATH_FILE, ''.join(list[l - 1 - i] + '\n' for i in range(l)), 'utf-8', 'strict')
            self.length = l
        except Exception:
            printExc('CSearchHistoryHelper._saveHistoryList EXCEPTION')

    @staticmethod
    def saveLastPattern(pattern):
        filePath = GetSearchHistoryDir("pattern")
        pattern = pattern.replace('\n', '').replace('\r', '')
        sts = WriteTextFile(filePath, pattern)
        CSearchHistoryHelper.lastPattern = pattern if sts else None
        return sts

    @staticmethod
    def loadLastPattern():
        filePath = GetSearchHistoryDir("pattern")
        if os.path.isdir(filePath):
            try:
                os.rmdir(filePath)
            except Exception:
                printExc('CSearchHistoryHelper.loadLastPattern EXCEPTION')
        sts, pattern = ReadTextFile(filePath)
        CSearchHistoryHelper.lastPattern = pattern if sts else None
        return sts, pattern
# end CSearchHistoryHelper


def ReadTextFile(filePath, encode='utf-8', errors='ignore'):
    sts, ret = False, ''
    if os.path.isfile(filePath):
        try:
            file = io.open(filePath, 'r', encoding=encode, errors=errors, newline='')
            ret = file.read().encode(encode, errors)
            file.close()
            if ret.startswith(codecs.BOM_UTF8):
                ret = ret[3:]
            sts = True
            ret = strDecode(ret, errors)
        except Exception:
            if 'SearchHistory/' in filePath:
                printExc('WARNING')
            else:
                printExc()

    return sts, ret


def AtomicWriteBytes(filePath, data):
    # writes the whole file or nothing: into "<file>.<pid>.<thread>.tmp" next to it, synced to the disk, then
    # renamed over the file. A box that hangs or loses power while saving keeps the old file instead of an empty
    # or half one (favourites, groups, search history, lists, a download's .txt/.srt...). A link is followed, its
    # target is replaced. A share that cannot rename onto an existing file (some CIFS mounts) gets the old file
    # removed first. Raises on an error, the old file stays
    if os.path.islink(filePath):
        filePath = os.path.realpath(filePath)
    tmpPath = '%s.%d.%d.tmp' % (filePath, os.getpid(), threading.current_thread().ident or 0)
    try:
        with open(tmpPath, 'wb') as fp:
            fp.write(data)
            fp.flush()
            os.fsync(fp.fileno())
        try:
            os.replace(tmpPath, filePath)
        except OSError:
            if not os.path.isfile(filePath):
                raise
            os.remove(filePath)
            os.rename(tmpPath, filePath)
    except Exception:
        try:
            os.remove(tmpPath)
        except OSError:
            pass
        raise


def AtomicWriteText(filePath, text, encoding='utf-8', errors='replace'):
    # AtomicWriteBytes for a text, written as it is (no newline translation)
    AtomicWriteBytes(filePath, text.encode(encoding, errors))


def WriteTextFile(filePath, text, encode='utf-8', errors='ignore'):
    sts = False
    try:
        AtomicWriteText(filePath, text, encode, errors)
        sts = True
    except Exception:
        printExc()
    return sts


class CFakeMoviePlayerOption():
    def __init__(self, value, text):
        self.value = value
        self.text = text

    def getText(self):
        return self.text


class CMoviePlayerPerHost():
    def __init__(self, hostName):
        self.filePath = GetMoviePlayerPerHostDir(hostName + '.json')
        self.activePlayer = {}  # {buffering:True/False, 'player':''}
        self.load()

    def __del__(self):
        self.save()

    def load(self):
        from Plugins.Extensions.IPTVPlayer.libs.e2ijson import loads as json_loads
        sts, ret = False, ''
        try:
            if not os.path.isfile(self.filePath):
                sts = True
            else:
                file = io.open(self.filePath, 'r', encoding='utf-8', errors='ignore', newline='')
                ret = ensure_str(file.read(), encoding='utf-8', errors='ignore')
                file.close()
                activePlayer = {}
                ret = json_loads(ret)
                activePlayer['buffering'] = ret['buffering']
                activePlayer['player'] = CFakeMoviePlayerOption(ret['player']['value'], ret['player']['text'])
                self.activePlayer = activePlayer
                sts = True
        except Exception:
            printExc()
        return sts, ret

    def save(self):
        from Plugins.Extensions.IPTVPlayer.libs.e2ijson import dumps as json_dumps
        sts = False
        try:
            if {} == self.activePlayer and os.path.isfile(self.filePath):
                os.remove(self.filePath)
            elif self.activePlayer.get('buffering', None) is None:
                printDBG('WARNING: buffering NOT set')
            else:
                data = {}
                data['buffering'] = self.activePlayer['buffering']
                data['player'] = {'value': self.activePlayer['player'].value, 'text': self.activePlayer['player'].getText()}
                data = json_dumps(ensure_str(data))
                AtomicWriteText(self.filePath, data)
                sts = True
        except Exception:
            printExc()
        return sts

    def get(self, key, defval):
        return self.activePlayer.get(key, defval)

    def set(self, activePlayer):
        self.activePlayer = activePlayer
        self.save()


def byteify(input, noneReplacement=None, baseTypesAsString=False):
    """
    if isinstance(input, dict):
        return dict([(byteify(key, noneReplacement, baseTypesAsString), byteify(value, noneReplacement, baseTypesAsString)) for key, value in input.items()])
    elif isinstance(input, list):
        return [byteify(element, noneReplacement, baseTypesAsString) for element in input]
    elif isinstance(input, str):
        return input.encode('utf-8')
    elif input == None and noneReplacement != None:
        return noneReplacement
    elif baseTypesAsString:
        return str(input)
    else:
    """
    return input


LASTExcMSG = ''
# threads that work in the background (icon downloads): their exceptions go to the log only - as the "Last
# Exception error" they turned up in the message of an unrelated host request running at the same time (29.11.:
# an i.ibb.co logo's SSL error under "No valid links available")
_BACKGROUND_EXC = threading.local()


def SetBackgroundThreadExc(background=True):
    _BACKGROUND_EXC.on = background


def clearExcMSG():
    global LASTExcMSG
    LASTExcMSG = ''


def getExcMSG(clearExcMSG=True):
    global LASTExcMSG
    retMSG = LASTExcMSG
    if clearExcMSG:
        LASTExcMSG = ''
    return retMSG


def printExc(msg='', WarnOnly=False):
    global LASTExcMSG
    isWarning = False
    printDBG("===============================================")
    if WarnOnly:
        printDBG("                    WARNING")
        isWarning = True
    elif msg.startswith('WARNING'):
        printDBG("                    WARNING")
        msg = msg[7:]
        isWarning = True
    elif msg.startswith('EXCEPTION'):
        printDBG("                    EXCEPTION")
        msg = msg[9:]
    else:
        printDBG("                   EXCEPTION")
    printDBG("===============================================")
    # called without an active exception, format_exc() gives "NoneType: None"
    exc_formatted = traceback.format_exc() if sys.exc_info()[0] is not None else ''
    if msg == '' or msg == 'WARNING':
        msg = '\n%s' % exc_formatted
    else:
        msg = msg + ': \n%s' % exc_formatted
    printDBG(msg)
    printDBG("===============================================")
    try:
        retMSG = exc_formatted.splitlines()[-1]
    except Exception:
        retMSG = ''
    if retMSG and not isWarning and not getattr(_BACKGROUND_EXC, 'on', False):
        LASTExcMSG = retMSG
    return retMSG  # returns the error description to possibly use in main code. E.g. inform about failed login


def GetIPTVPlayerVersion():
    try:
        from Plugins.Extensions.IPTVPlayer.version import IPTV_VERSION
    except Exception:
        IPTV_VERSION = "XX.YY.ZZ"
    return IPTV_VERSION


def GetIPTVPlayerComitStamp():
    try:
        from Plugins.Extensions.IPTVPlayer.version import COMMIT_STAMP
    except Exception:
        COMMIT_STAMP = ""
    return COMMIT_STAMP


def GetShortPythonVersion():
    return "%d.%d" % (sys.version_info[0], sys.version_info[1])


def GetImageName():
    """The image's PRETTY_NAME from /etc/os-release, or '' if unavailable."""
    try:
        with open('/etc/os-release') as f:
            for line in f:
                if line.startswith('PRETTY_NAME='):
                    return line.split('=', 1)[1].strip().strip('"')
    except Exception:
        pass
    return ''


def GetShortSystemInfo():
    """A one-line image/box/python string for the top of the debug log."""
    box = ''
    try:
        import boxbranding
        box = boxbranding.getBoxType()
    except Exception:
        pass
    return "image[%s] box[%s] python[%s]" % (GetImageName() or '?', box or '?', GetShortPythonVersion())


def GetVersionNum(ver):
    if ver == '':
        return 0
    try:
        if None is re.match(r"[0-9]+\.[0-9][0-9]\.[0-9][0-9]\.[0-9][0-9]", ver):
            raise Exception("Wrong version!")
        return int(ver.replace('.', ''))
    except Exception:
        printExc('Version[%r]' % ver)
        return 0


# the optional native _subparser.so is checked once per session (it is called for every subtitle
# load), the config switch still on every call
_subParserExtensionState = []


def IsSubtitlesParserExtensionCanBeUsed():
    try:
        if not config.plugins.iptvplayer.useSubtitlesParserExtension.value:
            return False
    except Exception:
        return False
    if not _subParserExtensionState:
        available = False
        try:
            from Plugins.Extensions.IPTVPlayer.libs.iptvsubparser import _subparser as subparser
            available = '' != subparser.version()
            printDBG('Subtitles Parser Extension available' if available else 'Subtitles Parser Extension has no version - using the Python parser')
        except ImportError:
            printDBG('Subtitles Parser Extension not installed - using the Python parser')
        except Exception:
            printExc('WARNING - Subtitles Parser Extension NOT available')
        _subParserExtensionState.append(available)
    return _subParserExtensionState[0]


def IsBrokenDriver(filePath):
    # workaround for broken DVB driver mbtwinplus:
    # root@mbtwinplus:~# cat /proc/stb/video/policy2
    # Segmentation fault
    try:
        if 'video/policy' in filePath and not fileExists('/proc/stb/video/aspect_choices'):
            with open('/etc/hostname', 'r') as f:
                data = f.read().strip()
            if 'mbtwinplus' in data:
                return True
    except Exception:
        printExc()
    return False


def GetE2OptionsFromFile(filePath):
    options = []
    if IsBrokenDriver(filePath):
        return []
    try:
        if fileExists(filePath):
            with open(filePath, 'r') as f:
                data = f.read().strip()
                data = data.split(' ')
                for item in data:
                    opt = item.strip()
                    if '' != opt:
                        options.append(opt)
        else:
            printDBG('GetE2OptionsFromFile file[%s] not exists' % filePath)
    except Exception:
        printExc()
    return options


def SetE2OptionByFile(filePath, value):
    if IsBrokenDriver(filePath):
        return False
    sts = False
    try:
        with open(filePath, 'w') as f:
            f.write(value)
            sts = True
    except Exception:
        printExc()
    return sts


def GetE2VideoAspectChoices():
    tab = GetE2OptionsFromFile('/proc/stb/video/aspect_choices')
    # workaround for some STB
    # reported here: https://gitlab.com/iptvplayer-for-e2/iptvplayer-for-e2/issues/30
    staticTab = ["4:3", "16:9", "any"]
    if len(tab) < 2 and GetE2VideoAspect() in staticTab:
        tab = staticTab
    return tab


def GetE2VideoAspect():
    options = GetE2OptionsFromFile('/proc/stb/video/aspect')
    if 1 == len(options):
        return options[0]
    return None


def SetE2VideoAspect(value):
    return SetE2OptionByFile('/proc/stb/video/aspect', value)


def GetE2VideoPolicyChoices(num=''):
    return GetE2OptionsFromFile('/proc/stb/video/policy%s_choices' % num)


def GetE2VideoPolicy(num=''):
    options = GetE2OptionsFromFile('/proc/stb/video/policy' + num)
    if 1 == len(options):
        return options[0]
    return None


def SetE2VideoPolicy(value, num=''):
    return SetE2OptionByFile('/proc/stb/video/policy' + num, value)


def GetE2AudioCodecMixChoices(codec):
    return GetE2OptionsFromFile('/proc/stb/audio/%s_choices' % codec)


def GetE2AudioCodecMixOption(codec):
    options = GetE2OptionsFromFile('/proc/stb/audio/%s' % codec)
    if 1 == len(options):
        return options[0]
    return None


def SetE2AudioCodecMixOption(codec, value):
    return SetE2OptionByFile('/proc/stb/audio/%s' % codec, value)

# videomode


def GetE2VideoModeChoices():
    # return 'pal ntsc 480i 576i 480p 576p 720p50 720p 1080i50 1080i 1080p24 1080p25 1080p30 720p24 720p25 720p30 1080p50 1080p'.split(' ')
    return GetE2OptionsFromFile('/proc/stb/video/videomode_choices')


def GetE2VideoMode():
    # return '1080p50'
    options = GetE2OptionsFromFile('/proc/stb/video/videomode')
    if 1 == len(options):
        return options[0]
    return None


def SetE2VideoMode(value):
    return SetE2OptionByFile('/proc/stb/video/videomode', value)


def ReadUint16(tmp, le=True):
    if le:
        return tmp[1] << 8 | tmp[0]
    else:
        return tmp[0] << 8 | tmp[1]


def ReadUint32(tmp, le=True):
    if le:
        return tmp[3] << 24 | tmp[2] << 16 | tmp[1] << 8 | tmp[0]
    else:
        return tmp[0] << 24 | tmp[1] << 16 | tmp[2] << 8 | tmp[3]


def ReadGnuMIPSABIFP(elfFileName):
    SHT_GNU_ATTRIBUTES = 0x6ffffff5
    SHT_MIPS_ABIFLAGS = 0x7000002a
    Tag_GNU_MIPS_ABI_FP = 4
    # returned value: 0 any, 1 double, 2 single, 3 soft, 4 old 64, 5 xx, 6 64, 7 64A, 8 nan2008

    def _readLeb128(data, start, end):
        result = 0
        numRead = 0
        shift = 0
        byte = 0

        while start < end:
            byte = data[start]
            numRead += 1

            result |= (byte & 0x7f) << shift

            shift += 7
            if byte < 0x80:
                break
        return numRead, result

    def _getStr(stsTable, idx):
        val = ''
        while stsTable[idx] != '\0':
            val += stsTable[idx]
            idx += 1
        return val

    Val_HAS_MIPS_ABI_FLAGS = False
    Val_GNU_MIPS_ABI_FP = -1
    try:
        with open(elfFileName, "rb") as file:
            # e_shoff - Start of section headers
            file.seek(32)
            shoff = ReadUint32(file.read(4))

            # e_shentsize - Size of section headers
            file.seek(46)
            shentsize = ReadUint16(file.read(2))

            # e_shnum -  Number of section headers
            shnum = ReadUint16(file.read(2))

            for idx in range(shnum):
                offset = shoff + idx * shentsize
                file.seek(offset + 4)  # behind sh_name
                sh_type = ReadUint32(file.read(4))
                if sh_type == SHT_GNU_ATTRIBUTES:
                    file.seek(offset + 16)
                    sh_offset = ReadUint32(file.read(4))
                    sh_size = ReadUint32(file.read(4))
                    file.seek(sh_offset)
                    contents = file.read(sh_size)
                    p = 0
                    if contents.startswith('A'):
                        p += 1
                        sectionLen = sh_size - 1
                        while sectionLen > 0:
                            attrLen = ReadUint32(contents[p:])
                            p += 4

                            if attrLen > sectionLen:
                                attrLen = sectionLen
                            elif attrLen < 5:
                                break
                            sectionLen -= attrLen
                            attrLen -= 4
                            attrName = _getStr(contents, p)

                            p += len(attrName) + 1
                            attrLen -= len(attrName) + 1

                            while attrLen > 0 and p < len(contents):
                                if attrLen < 6:
                                    sectionLen = 0
                                    break
                                tag = contents[p]
                                p += 1
                                size = ReadUint32(contents[p:])
                                if size > attrLen:
                                    size = attrLen
                                if size < 6:
                                    sectionLen = 0
                                    break

                                attrLen -= size
                                end = p + size - 1
                                p += 4

                                if tag == 1 and attrName == "gnu":  # File Attributes
                                    while p < end:
                                        # display_gnu_attribute
                                        numRead, tag = _readLeb128(contents, p, end)
                                        p += numRead
                                        if tag == Tag_GNU_MIPS_ABI_FP:
                                            numRead, val = _readLeb128(contents, p, end)
                                            p += numRead
                                            Val_GNU_MIPS_ABI_FP = val
                                            break
                                elif p < end:
                                    p = end
                                else:
                                    attrLen = 0
                elif sh_type == SHT_MIPS_ABIFLAGS:
                    Val_HAS_MIPS_ABI_FLAGS = True
    except Exception:
        printExc()
    return Val_HAS_MIPS_ABI_FLAGS, Val_GNU_MIPS_ABI_FP


def MergeDicts(*dict_args):
    result = {}
    for dictionary in dict_args:
        result.update(dictionary)
    return result


# VPN / tunnel interfaces: a phone in the home network cannot reach their address
_TUNNEL_IF_PREFIXES = ('tun', 'tap', 'wg', 'ppp', 'ipsec', 'vti', 'gre', 'sit', 'zt', 'tailscale', 'nordlynx', 'proton', 'vpn', 'utun')


def _interface_ipv4(ifname):
    # SIOCGIFADDR: the interface's IPv4 address, None if it has none
    import fcntl
    import struct
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        packed = fcntl.ioctl(s.fileno(), 0x8915, struct.pack('256s', ifname[:15].encode('utf-8')))
        return socket.inet_ntoa(packed[20:24])
    except Exception:
        return None
    finally:
        s.close()


def _lan_ipv4_addresses():
    # [(ifname, ip)] of all non-loopback, non-tunnel interfaces that are up, wired first
    try:
        names = sorted(os.listdir('/sys/class/net'))
    except Exception:
        return []
    result = []
    for name in names:
        if name == 'lo' or name.lower().startswith(_TUNNEL_IF_PREFIXES):
            continue
        try:
            with open('/sys/class/net/%s/operstate' % name) as f:
                if f.read().strip() == 'down':
                    continue
        except Exception:
            pass
        ip = _interface_ipv4(name)
        if ip and not ip.startswith(('127.', '169.254.')):
            result.append((name, ip))
    result.sort(key=lambda item: 0 if item[0].startswith('eth') else (1 if item[0].startswith('br') else 2))
    return result


def get_ip():
    # Address of the receiver in the home network (MyE2i captcha page, QR code).
    # The route to the internet gives the right interface normally; with a VPN on
    # the receiver it is the tunnel, whose address the phone cannot reach - then
    # the LAN interface's address is used instead.
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(0)
    try:
        s.connect(('8.8.8.8', 80))
        IP = s.getsockname()[0]
    except Exception:
        IP = '127.0.0.1'
    finally:
        s.close()
    lan = _lan_ipv4_addresses()
    if lan and IP not in [ip for _name, ip in lan]:
        printDBG('get_ip: %s is not a LAN interface address (VPN?), using %s (%s)' % (IP, lan[0][1], lan[0][0]))
        IP = lan[0][1]
    return IP


def is_port_in_use(pIP, pPORT):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    res = sock.connect_ex((pIP, pPORT))
    sock.close()
    return res == 0


def hasCDM():
    try:
        from pywidevinecdm.checkCDMvalidity import testDevice
        return testDevice()
    except Exception:
        return False


def readCFG(cfgName, defVal=''):
    for myPath in ['/etc/enigma2/IPTVplayer_defaults/', '/hdd/IPTVplayer_defaults/']:
        if os.path.exists(myPath):
            cfgPath = os.path.join(myPath, cfgName)
            if os.path.exists(cfgPath):
                with open(cfgPath, 'r') as f:
                    retVal = f.readline().strip()
                if retVal == 'True':
                    retVal = True
                elif retVal == 'False':
                    retVal = False
                return retVal
            else:
                with open('/etc/enigma2/settings', 'r') as f:
                    for line in f:
                        line = line.strip()
                        if line.startswith('config.plugins.iptvplayer.%s=' % cfgName):
                            defVal = line.split('=', 1)[1]
                            with open(cfgPath, 'w') as fOut:
                                fOut.write(defVal)
    return defVal


def checkWebSiteStatus(URL, HEADERS=None, TIMEOUT=1):
    global LASTExcMSG
    if HEADERS is None:
        HEADERS = {
            'User-Agent': 'Mozilla/5.0 (X11; Ubuntu; Linux i686; rv:88.0) Gecko/20100101 Firefox/88.0',
            'Accept-Charset': 'utf-8',
            'Content-Type': 'text/html; charset=utf-8'
    }
    req = urllib2_Request(URL, headers=HEADERS)
    try:
        urllib2_urlopen(req, timeout=TIMEOUT)
    except urllib2_HTTPError as e:
        LASTExcMSG = str(e)
        return (False, "Website returned error", str(e.code))
    except urllib2_URLError as e:
        LASTExcMSG = str(e)
        return (False, 'Website NOT available', str(e.reason))
    except socket.timeout as e:
        LASTExcMSG = str(e)
        return (False, 'Website overloaded and dont respond timely', str('Timeout %ss' % TIMEOUT))
    except Exception as e:
        LASTExcMSG = str(e)
        return (False, 'EXCEPTION', str(e))
    else:
        return (True, '', None)


def E2ColoR(color):
    COLORS_DEFINITIONS = {
        "black": "\\c00000000",
        "silver": "\\c00C0C0C0",
        "gray": "\\c00808080",
        "white": "\\c00FFFFFF",
        "maroon": "\\c00800000",
        "red": "\\c00FA8072",  # Soft red
        "purple": "\\c00800080",
        "fuchsia": "\\c00FF00FF",
        "aqua": "\\c0000FFFF",
        "teal": "\\c00008080",
        "blue": "\\c000000FF",
        "green": "\\c00008000",
        "lime": "\\c0030FF30",  # Vivid lime green
        "olive": "\\c00808000",
        "yellow": "\\c00FFFF30",  # Vivid yellow
        "navy": "\\c00000080",  # Dark blue
        "violet": "\\c00EE82EE",
        "dodgerblue": "\\c001E90FF",
        "lightcoral": "\\c00F08080",
        "lightred": "\\c00FF7950",
        "gold": "\\c00FFD700",
        "orange": "\\c00FFA500",
        "skyblue": "\\c0087CEEB",
        "coral": "\\c00FF7F50",
        "khaki": "\\c00F0E68C",
        "crimson": "\\c00DC143C",
        "cyan": "\\c0000FFFF"
    }
    try:
        return COLORS_DEFINITIONS.get(color, '') if config.plugins.iptvplayer.use_colors.value else ''
    except AttributeError:
        return ''


COLOR_CODE_RE = re.compile(r'\\c[0-9a-fA-F]{8}')


def StripColorCodes(text):
    # the \cAARRGGBB codes of E2ColoR, for places that need the plain text (searches, file names)
    return COLOR_CODE_RE.sub('', text or '')
