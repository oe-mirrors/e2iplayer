# -*- coding: utf-8 -*-
# IPTV download manager API
# Last Modified: 15.11.2026 - ffmpeg's remux output goes to <name>.iptv.remux.log, printed to the debug log when the remux fails and always removed. Earlier: 07.08.2026 - Extracted shared helpers (ensureText/fsPath/shellQuote/writeUtf8TextFile) and sidecar logic into downloaderhelpers.SidecarMixin, shared with hlsdownloader.py and mergedownloader.py, instead of duplicating them here - Kamikaze24
###################################################
# LOCAL import
###################################################
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc, iptv_system, eConnectCallback, rm
from Plugins.Extensions.IPTVPlayer.tools.iptvtypes import enum, strwithmeta
from Plugins.Extensions.IPTVPlayer.iptvdm.basedownloader import BaseDownloader
from Plugins.Extensions.IPTVPlayer.iptvdm.iptvdh import DMHelper
from Plugins.Extensions.IPTVPlayer.iptvdm.downloaderhelpers import ensureText, fsPath, shellQuote, executeConsoleCmd, terminateToolsOfFile, SidecarMixin
from Plugins.Extensions.IPTVPlayer.libs.pCommon import maskSecrets
###################################################

###################################################
# FOREIGN import
###################################################
from Tools.Directories import fileExists
from Tools.BoundFunction import boundFunction
from enigma import eConsoleAppContainer
import re
import os
###################################################


def normalizeExtension(ext):
    ext = ensureText(ext).strip().lower()
    if ext.startswith('.'):
        ext = ext[1:]
    return ext


def replaceFileExtension(path, newExt):
    path = ensureText(path)
    newExt = normalizeExtension(newExt)
    if path == '':
        return path
    if newExt == '':
        return path
    if '.' in path:
        return path.rsplit('.', 1)[0] + '.' + newExt
    return path + '.' + newExt


###################################################
# One instance of this class can be used only for
# one download
###################################################


class WgetDownloader(BaseDownloader, SidecarMixin):
    # wget status
    WGET_STS = enum(NONE='WGET_NONE',
                     CONNECTING='WGET_CONNECTING',
                     DOWNLOADING='WGET_DOWNLOADING',
                     ENDED='WGET_ENDED')
    # wget status
    INFO = enum(FROM_FILE='INFO_FROM_FILE',
                FROM_DOTS='INFO_FROM_DOTS')

    def __init__(self):
        printDBG('WgetDownloader.__init__ ')
        BaseDownloader.__init__(self)

        self.wgetStatus = self.WGET_STS.NONE
        # instance of E2 console
        self.console = None
        self.console_appClosed_conn = None
        self.console_stderrAvail_conn = None
        self.iptv_sys = None
        self.curContinueRetry = 0
        self.maxContinueRetry = 0
        self.downloadCmd = ''
        self.remoteContentType = None
        self.lastErrorCode = None
        self.lastErrorDesc = ''
        # set by the Download Manager for "Continue downloading": keep the partial file
        self.resumeExisting = False

        # sidecar support (console instance + state), shared via SidecarMixin
        self._initSidecarState()

        # ffmpeg postprocess support
        self.ffmpegPostEnabled = False
        self.ffmpegContainer = 'mkv'
        self.postProcessMode = ''
        self.tempRemuxPath = ''
        self.finalizedPath = ''

    def __del__(self):
        printDBG("WgetDownloader.__del__ ")

    def getName(self):
        return "wget"

    def getLastError(self):
        return self.lastErrorCode, self.lastErrorDesc

    def _setLastError(self, code):
        # map Exit Status to message - https://www.gnu.org/software/wget/manual/html_node/Exit-Status.html
        self.lastErrorCode = code
        if code == 0:
            self.lastErrorDesc = _("No problems occurred.")
        elif code == 1:
            self.lastErrorDesc = _("Generic error code.")
        elif code == 2:
            self.lastErrorDesc = _("Parse error.")
        elif code == 3:
            self.lastErrorDesc = _("File I/O error.")
        elif code == 4:
            self.lastErrorDesc = _("Network failure.")
        elif code == 5:
            self.lastErrorDesc = _("SSL verification failure.")
        elif code == 6:
            self.lastErrorDesc = _("Username/password authentication failure.")
        elif code == 7:
            self.lastErrorDesc = _("Protocol errors.")
        elif code == 8:
            self.lastErrorDesc = _("Server issued an error response.")
        else:
            self.lastErrorDesc = _("Unknown error code.")

    def isWorkingCorrectly(self, callBackFun):
        self.iptv_sys = iptv_system(DMHelper.GET_WGET_PATH() + " --help 2>&1 ", boundFunction(self._checkWorkingCallBack, callBackFun))

    def getMimeType(self):
        return self.remoteContentType

    def _checkWorkingCallBack(self, callBackFun, code, data):
        reason = ''
        sts = True
        data = ensureText(data)
        # 126 / 127: the shell could not run the tool ("not found"), its text is no output of the tool
        if code in (126, 127) or (code != 0 and not data.strip()):
            sts = False
            reason = data
        self.iptv_sys = None
        callBackFun(sts, reason)

    def _clearPostData(self):
        self.ffmpegPostEnabled = False
        self.ffmpegContainer = 'mkv'
        self.postProcessMode = ''
        self.tempRemuxPath = ''
        self.finalizedPath = ''

    def _preparePostData(self, meta):
        self._clearPostData()
        try:
            if meta.get('e2i_postprocess_ffmpeg', False) or str(meta.get('e2i_postprocess_ffmpeg', '')) == '1':
                self.ffmpegPostEnabled = True
                self.ffmpegContainer = ensureText(meta.get('e2i_postprocess_container', 'mkv')).strip().lower()
                if not self.ffmpegContainer:
                    self.ffmpegContainer = 'mkv'
                printDBG("WgetDownloader ffmpeg postprocess enabled container[%s]" % self.ffmpegContainer)
        except Exception:
            printExc()

    def _getBasePath(self, filePath):
        return ensureText(filePath).rsplit('.', 1)[0]

    def _getMkvPath(self):
        return self._getBasePath(self.filePath) + '.mkv'

    def _moveFile(self, src, dst):
        try:
            srcPath = fsPath(src)
            dstPath = fsPath(dst)
            if srcPath == dstPath:
                return True
            if os.path.isfile(dstPath):
                rm(dstPath)
            os.rename(srcPath, dstPath)
            return os.path.isfile(dstPath)
        except Exception:
            printExc()
            return False

    def _removeSourceFile(self):
        try:
            if self.filePath and os.path.isfile(fsPath(self.filePath)):
                rm(fsPath(self.filePath))
                printDBG("WgetDownloader source file removed [%s]" % self.filePath)
            return True
        except Exception:
            printExc()
            return False

    def _cleanUp(self):
        try:
            if self.tempRemuxPath:
                for path in (self.tempRemuxPath, self._getRemuxLogPath()):
                    if os.path.isfile(fsPath(path)):
                        rm(fsPath(path))
        except Exception:
            printExc()

    def _getRemuxLogPath(self):
        return self._getBasePath(self.tempRemuxPath).rsplit('.iptv.remux.tmp', 1)[0] + '.iptv.remux.log'

    def _remuxLogText(self):
        # the end of ffmpeg's output of the remux; the file is removed, it would stay next to the video otherwise
        text = ''
        path = fsPath(self._getRemuxLogPath())
        try:
            if os.path.isfile(path):
                with open(path, 'rb') as f:
                    text = ensureText(f.read())[-1500:].strip()
                rm(path)
        except Exception:
            printExc()
        return text

    def doStartPostProcess(self):
        self.postProcessMode = 'remux'
        self.tempRemuxPath = self._getBasePath(self.filePath) + '.iptv.remux.tmp.mkv'

        # -y: a leftover temp file from an aborted run must not make ffmpeg wait for an overwrite answer
        cmd = DMHelper.GET_FFMPEG_PATH() + ' -y -nostdin -hide_banner -loglevel warning '
        cmd += ' -i "%s" ' % shellQuote(self.filePath)
        # ffmpeg's warnings / errors go to the debug log when the remux fails (_remuxLogText)
        cmd += ' -map 0:v -map 0:a? -vcodec copy -acodec copy "%s" >"%s" 2>&1 ' % (shellQuote(self.tempRemuxPath), shellQuote(self._getRemuxLogPath()))

        printDBG("WgetDownloader doStartPostProcess cmd[%s]" % maskSecrets(cmd))

        self.console = eConsoleAppContainer()
        self.console_appClosed_conn = eConnectCallback(self.console.appClosed, self._cmdFinished)
        executeConsoleCmd(self.console, cmd)

    def _finalizeSuccess(self, finalPath):
        self.filePath = ensureText(finalPath)
        self.finalizedPath = ensureText(finalPath)
        self.localFileSize = DMHelper.getFileSize(fsPath(finalPath))
        if self.localFileSize > 0:
            self.remoteFileSize = self.localFileSize
            self.status = DMHelper.STS.DOWNLOADED

            self._writeTxtSidecar(finalPath)

            if self.sidecarEnabled and self.sidecarImg:
                self._startImgSidecarDownload(finalPath)
                return
        else:
            # remuxed/finalized file is empty -> treat as interrupted, and
            # don't write a TXT/image sidecar for a video that isn't there
            self.status = DMHelper.STS.INTERRUPTED

        self._finishDownloadFlow()

    def _finalizeOriginalFallback(self):
        self.localFileSize = DMHelper.getFileSize(fsPath(self.filePath))
        if self.localFileSize > 0:
            self.remoteFileSize = self.localFileSize
        self.status = DMHelper.STS.DOWNLOADED

        self._writeTxtSidecar(self.filePath)

        if self.sidecarEnabled and self.sidecarImg:
            self._startImgSidecarDownload(self.filePath)
            return True

        self._finishDownloadFlow()
        return True

    def start(self, url, filePath, params={}, info_from=None, retries=0):
        """
        Owervrite start from BaseDownloader
        """
        self.url = url
        self.filePath = filePath
        self.downloaderParams = params
        self.fileExtension = ''  # should be implemented in future

        self.outData = ''
        self.contentType = 'unknown'
        self.postProcessMode = ''
        self.tempRemuxPath = ''
        self.finalizedPath = ''
        if None is info_from:
            info_from = WgetDownloader.INFO.FROM_FILE
        self.infoFrom = info_from

        meta = strwithmeta(url).meta
        self._prepareSidecarData(meta)
        self._preparePostData(meta)

        forcedExt = normalizeExtension(meta.get('file_ext', ''))
        if forcedExt != '':
            oldFilePath = self.filePath
            self.filePath = replaceFileExtension(self.filePath, forcedExt)
            printDBG("WgetDownloader forced file extension old[%s] new[%s] ext[%s]" % (oldFilePath, self.filePath, forcedExt))

            if forcedExt in ['srt', 'vtt', 'sub', 'txt']:
                self.ffmpegPostEnabled = False
                self.sidecarEnabled = False
                self.sidecarTxt = ''
                self.sidecarImg = ''
                self._clearSubtitleData()

        if self.infoFrom == WgetDownloader.INFO.FROM_DOTS:
            info = "--progress=dot:default"
        else:
            info = ""

        filePathFs = fsPath(self.filePath)
        if self.resumeExisting and fileExists(filePathFs):
            # -c / -C - picks up where the interrupted run stopped
            self.downloaderParams = dict(self.downloaderParams, iptv_wget_continue=True)
            printDBG("WgetDownloader resume existing file[%s]" % self.filePath)
        else:
            self.resumeExisting = False
            if fileExists(filePathFs):
                rm(filePathFs)

        self.downloadCmd = self._buildDownloadCmd(info, retries)
        printDBG("Download cmd[%s]" % maskSecrets(self.downloadCmd))

        if self.downloaderParams.get('iptv_wget_continue', False):
            self.maxContinueRetry = 3

        self.console = eConsoleAppContainer()
        self.console_appClosed_conn = eConnectCallback(self.console.appClosed, self._cmdFinished)
        self.console_stderrAvail_conn = eConnectCallback(self.console.stderrAvail, self._dataAvail)
        executeConsoleCmd(self.console, self.downloadCmd)

        self.wgetStatus = self.WGET_STS.CONNECTING
        self.status = DMHelper.STS.DOWNLOADING

        self.onStart()
        return BaseDownloader.CODE_OK

    def _buildDownloadCmd(self, info, retries):
        # overridden by CurlDownloader
        return DMHelper.getBaseWgetCmd(self.downloaderParams) + (' %s -t %d ' % (info, retries)) + '"' + shellQuote(self.url) + '" -O "' + shellQuote(self.filePath) + '" > /dev/null'

    def _dataAvail(self, data):
        if data is None:
            return

        text = ensureText(data)
        if not text:
            return

        self.outData += text
        if self.infoFrom == WgetDownloader.INFO.FROM_FILE:
            if 'Saving to:' in self.outData:
                self.console_stderrAvail_conn = None
                lines = self.outData.replace('\r', '\n').split('\n')
                for idx in range(len(lines)):
                    if 'Length:' in lines[idx]:
                        match = re.search(r" ([0-9]+?) ", lines[idx])
                        if match:
                            self.remoteFileSize = int(match.group(1))
                        match = re.search(r"(\[[^]]+?\])", lines[idx])
                        if match:
                            self.remoteContentType = match.group(1)
                self.outData = ''
        elif self.WGET_STS.CONNECTING == self.wgetStatus:
            lines = self.outData.replace('\r', '\n').split('\n')
            for idx in range(len(lines)):
                if lines[idx].startswith('Length:'):
                    match = re.search(r"Length: ([0-9]+?) \([^)]+?\) (\[[^]]+?\])", lines[idx])
                    if match:
                        self.remoteFileSize = int(match.group(1))
                        self.remoteContentType = match.group(2)
                elif lines[idx].startswith('Saving to:'):
                    if len(lines) > idx:
                        self.outData = '\n'.join(lines[idx + 1:])
                    else:
                        self.outData = ''
                    self.wgetStatus = self.WGET_STS.DOWNLOADING
                    if self.infoFrom != WgetDownloader.INFO.FROM_DOTS:
                        self.console_stderrAvail_conn = None
                    break

    def _terminate(self):
        printDBG("WgetDownloader._terminate")
        if None is not self.iptv_sys:
            self.iptv_sys.kill()
            self.iptv_sys = None

        self._terminateSidecar()

        if DMHelper.STS.DOWNLOADING == self.status or DMHelper.STS.POSTPROCESSING == self.status:
            if self.console:
                if hasattr(self.console, "sendCtrlC"):
                    self.console.sendCtrlC()  # kill produce zombies
                elif hasattr(self.console, "kill"):
                    self.console.kill()  # kill produce zombies
            # the signal above only reaches the shell around wget / curl / ffmpeg
            terminateToolsOfFile(self.filePath)
            self._cmdFinished(-1, True)
            return BaseDownloader.CODE_OK

        return BaseDownloader.CODE_NOT_DOWNLOADING

    def _cmdFinished(self, code, terminated=False):
        printDBG("WgetDownloader._cmdFinished code[%r] terminated[%r]" % (code, terminated))

        # When finished updateStatistic based on file size on disk
        BaseDownloader.updateStatistic(self)

        printDBG("WgetDownloader._cmdFinished remoteFileSize[%r] localFileSize[%r]" % (self.remoteFileSize, self.localFileSize))

        if not terminated and self.status != DMHelper.STS.POSTPROCESSING \
                and self.remoteFileSize > 0 \
                and self.remoteFileSize > self.localFileSize \
                and self.curContinueRetry < self.maxContinueRetry:
            self.curContinueRetry += 1
            executeConsoleCmd(self.console, self.downloadCmd)
            return

        self._setLastError(code)

        # break circular references
        self.console_appClosed_conn = None
        self.console_stderrAvail_conn = None
        self.console = None

        self.wgetStatus = self.WGET_STS.ENDED

        if terminated:
            # stopped during the remux: the downloaded file itself is complete
            complete = self.status == DMHelper.STS.POSTPROCESSING and self.localFileSize > 0
            self.status = DMHelper.STS.DOWNLOADED if complete else DMHelper.STS.INTERRUPTED
            # an aborted remux leaves its half written temp file and its log behind otherwise
            self._cleanUp()
            if complete:
                self._writeTxtSidecar(self.filePath)
        elif self.status == DMHelper.STS.POSTPROCESSING:
            mkvPath = self._getMkvPath()
            mkvSize = DMHelper.getFileSize(fsPath(self.tempRemuxPath))
            printDBG("POSTPROCESSING remux finished mkvPath[%s] localFileSize[%r] code[%r]" % (self.tempRemuxPath, mkvSize, code))
            remuxLog = self._remuxLogText()

            if mkvSize > 0 and code == 0:
                if self._moveFile(self.tempRemuxPath, mkvPath):
                    self._removeSourceFile()
                    self._finalizeSuccess(mkvPath)
                    return

            printDBG("WgetDownloader remux failed -> fallback to original target, ffmpeg:\n%s" % remuxLog)
            if self._finalizeOriginalFallback():
                return
            self.status = DMHelper.STS.INTERRUPTED
        elif 0 >= self.localFileSize:
            self.status = DMHelper.STS.ERROR
        elif self.remoteFileSize > 0 and self.remoteFileSize > self.localFileSize:
            self.status = DMHelper.STS.INTERRUPTED
        elif code != 0 and (self.resumeExisting or self.remoteFileSize <= 0):
            # the partial file is already on disk - a failed resume (expired link,
            # no range support) must not count as a finished download. Without a known
            # size only the exit code tells of a cut transfer or a full disk
            self.status = DMHelper.STS.INTERRUPTED
        else:
            # buffered playback (allowFinalRename off): no remux of the buffer file
            if self.ffmpegPostEnabled and self.allowFinalRename:
                self.status = DMHelper.STS.POSTPROCESSING
                self.doStartPostProcess()
                return

            self.status = DMHelper.STS.DOWNLOADED
            self._writeTxtSidecar(self.filePath)

            if self.sidecarEnabled and self.sidecarImg:
                self._startImgSidecarDownload(self.filePath)
                return

        printDBG("WgetDownloader._cmdFinished status [%s]" % (self.status))
        if not terminated:
            self._finishDownloadFlow()

    def updateStatistic(self):
        if self.infoFrom == WgetDownloader.INFO.FROM_FILE:
            BaseDownloader.updateStatistic(self)
            self.localFileSize = DMHelper.getFileSize(fsPath(self.filePath))
            return

        if self.WGET_STS.DOWNLOADING == self.wgetStatus:
            printDBG(self.outData)
            dataLen = len(self.outData)

            for idx in range(dataLen):
                if idx + 1 < dataLen:
                    # default style - one dot = 1K
                    if '.' == self.outData[idx] and self.outData[idx + 1] in ['.', ' ']:
                        self.localFileSize += 1024
                    else:
                        self.outData = self.outData[idx:]
                        break

            BaseDownloader._updateStatistic(self)
