# -*- coding: utf-8 -*-
# Last Modified: 05.09.2026 - cmdFinished() now runs the downloader's reported
# fileName through downloaderhelpers.ensureText() (the same helper HLSDownloader/
# WgetDownloader/MergeDownloader already use internally) and falls back to
# DMItem.originalFileName if the downloader ever hands back an empty/invalid
# path, instead of trusting getFullFileName() as-is.
# 12.07.2026 - added preCheckOnly handling to show "Download already exists" instead of FAILED
# 20.09.2026 - DMItem.itemKey + getActiveItemKeys(), cmdFinished() writes the "downloaded" marker (tools/iptvdownloaded.py)
# 10.10.2026 - batch download: items without url (DMItem.batchSource) are looked up when their turn comes
# 17.10.2026 - runCMD(): makeUnikalFileName(videoSiblings=True) - "Name 2.ts" also when "Name.mp4" became "Name.ts"
#              (queueRS, startResolve/pollResolve, iptvdm/batchdownload.py), one summary notification per batch
# 22.11.2026 - stopDownloadItem(): a live recording of hlsdl finishes like a complete download (stopLiveRecording)
#
# IPTV download manager API
#
# $Id$
#
###################################################
# LOCAL import
###################################################
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc, eConnectCallback
from Plugins.Extensions.IPTVPlayer.iptvdm.iptvdh import DMHelper, DMItemBase
from Plugins.Extensions.IPTVPlayer.iptvdm.iptvdownloadercreator import DownloaderCreator
from Plugins.Extensions.IPTVPlayer.iptvdm.downloaderhelpers import ensureText
from Plugins.Extensions.IPTVPlayer.tools import iptvdownloaded
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _
from Plugins.Extensions.IPTVPlayer.libs.pCommon import maskSecrets
###################################################

###################################################
# FOREIGN import
###################################################
from Components.config import config
from Tools.BoundFunction import boundFunction
from enigma import eTimer
import os
import time
###################################################


class DMItem(DMItemBase):
    def __init__(self, url, fileName):
        DMItemBase.__init__(self, url, fileName)

        self.processed = False
        self.downloadIdx = -1
        # keep the originally requested path so we can fall back to it
        # if a downloader ever returns a bogus/empty renamed path
        self.originalFileName = fileName
        # key of the host item the download was started from (tools/iptvdownloaded.py), '' if unknown
        self.itemKey = ''
        # batch download (iptvdm/batchdownload.py): what it takes to reopen the list row later - the url
        # is only looked up when the download manager starts the item (url '' until then); None = normal item
        self.batchSource = None
        self.batchId = 0
        # why the item could not be started or its download failed (shown in the list), '' otherwise
        self.errorReason = ''
        # True while the file at fileName is this item's own: only then "Remove" deletes it and "Download again" /
        # "Continue downloading" write to it. The name alone does not say so - a waiting item has the bare title,
        # a failed one a name that a later download may have taken
        self.ownsName = False
        # the name before a number was added to it
        self.wantedFileName = ''
        self.stoppedByUser = False


class IPTVDMApi():

    def __init__(self, refreshDelay=2, parallelDownloadNum=1, finishNotifyCallback=None):
        self.running = False
        self.downloadIdx = 0
        self.downloading = False

        self.updateProgress = False
        self.sleepDelay = refreshDelay

        # self.currDMItem = None
        # under download queue
        self.queueUD = []
        self.MAX_DOWNLOAD_ITEM = parallelDownloadNum
        # already downloaded
        self.queueAA = []
        # waiting for download queue
        self.queueDQ = []
        # batch items whose links are looked up right now - at most one at a time (see processDQ),
        # it holds a download slot like a running download
        self.queueRS = []
        self.resolveThread = None
        # host name -> time the last link lookup of a batch item of that host ended (IPTVDMBatchPause)
        self.lastBatchLookup = {}

        self.onlistChanged = []

        # main Queue
        self.mainTimer = eTimer()
        self.mainTimer_conn = eConnectCallback(self.mainTimer.timeout, self.processDQ)
        # runs only while a batch item is looked up: checks the worker thread (pollResolve)
        self.resolveTimer = eTimer()
        self.resolveTimer_conn = eConnectCallback(self.resolveTimer.timeout, self.pollResolve)

        # batch id -> {downloadIdx: [title, state]}, state None (not finished yet) / 'ok' / 'failed' / 'removed'
        self.batchIdx = 0
        self.batches = {}

        self.finishNotifyCallback = finishNotifyCallback
        return

    def maxDownloadItems(self):
        # the setting counts at once, not only for a download manager created after the change
        try:
            return max(1, int(config.plugins.iptvplayer.IPTVDMMaxDownloadItem.value))
        except Exception:
            return self.MAX_DOWNLOAD_ITEM

    ###################################################
    # which item a file belongs to
    ###################################################
    def ownsFile(self, item):
        # this item's download wrote the file of its name (or left what it takes to continue it)
        try:
            return bool(item.ownsName and (os.path.isfile(item.fileName) or DMHelper.hasResumeFiles(item.fileName)))
        except Exception:
            printExc()
            return False

    def _runningNames(self, item):
        names = set()
        for other in self.queueUD:
            if other is item:
                continue
            paths = [other.fileName, other.originalFileName]
            try:
                paths.append(ensureText(other.downloader.getFullFileName()))
            except Exception:
                printDBG("_runningNames no file name from the downloader of [%s]" % other.fileName)
            names.update(DMHelper.nameKey(path) for path in paths if path)
        return names

    def _takenNames(self, item):
        # the names of the other downloads: the running ones (many write only part files until the end) and what
        # the others may still be continued from / written anew to
        names = self._runningNames(item)
        for other in self.queueRS + self.queueDQ + self.queueAA:
            if other is not item and self.ownsFile(other):
                names.add(DMHelper.nameKey(other.fileName))
        return names

    def _takeName(self, item):
        # one file, one owner: the item that writes it now
        item.ownsName = True
        for other in self.getList():
            if other is not item and other.ownsName and other.fileName == item.fileName:
                other.ownsName = False

    def isFileOfItem(self, fileName):
        # a file of the download list (being written, or removed / renamed there only)
        fileName = ensureText(fileName)
        return any(item.fileName == fileName and (item in self.queueUD or self.ownsFile(item)) for item in self.getList())

    def _removeItemFiles(self, item):
        if not self.ownsFile(item):
            return
        from Plugins.Extensions.IPTVPlayer.iptvdm.downloaderhelpers import removeDownloadFiles
        removeDownloadFiles(item.fileName)
        # what a download leaves to be continued belongs to the file (hlsdl's resume sidecar, the DASH parts)
        DMHelper.removeResumeFiles(item.fileName)
        item.ownsName = False

    def renameDownloadItem(self, downloadIdx, newFileName):
        # after the file was renamed: every row that shows this file
        for item in self.queueAA:
            if item.downloadIdx == downloadIdx:
                oldFileName = item.fileName
                for other in self.queueAA:
                    if other.fileName == oldFileName:
                        other.fileName = newFileName
                item.wantedFileName = newFileName
                self.listChanged()
                return True
        return False

    def getItem(self, downloadIdx):
        for item in self.getList():
            if item.downloadIdx == downloadIdx:
                return item
        return None

    def __del__(self):
        printDBG("IPTVDMApi.__del__ -------------------")
        if True is self.running:
            self.running = False
            self.mainTimer.stop()
        self.abortResolve()
        self.stopAllDownloadItem()
        self.mainTimer_conn = None
        self.mainTimer = None
        self.resolveTimer_conn = None
        self.resolveTimer = None
        return

    def setUpdateProgress(self, update=True):
        self.updateProgress = update
        return

    def isRunning(self):
        return self.running

    def stopDownloadItem(self, downloadIdx):
        if -1 < self.findIdxInQueueRS(downloadIdx):
            # a batch item whose links are looked up: give up the lookup, the item ends as ERROR
            self.abortResolve(_("Cancelled."))
            return
        listUDIdx = self.findIdxInQueueUD(downloadIdx)
        if -1 < listUDIdx and None is not self.queueUD[listUDIdx].downloader:
            downloader = self.queueUD[listUDIdx].downloader
            self.queueUD[listUDIdx].stoppedByUser = True
            try:
                # a live recording of hlsdl: only hlsdl is ended, the file gets the remux of a complete download
                # and the downloader reports the finish itself afterwards (onFinish -> cmdFinished)
                if hasattr(downloader, 'stopLiveRecording') and downloader.stopLiveRecording():
                    self.listChanged()
                    return
            except Exception:
                printExc()
            # terminate() reports the finish itself (onFinish -> cmdFinished), no wait on the main thread needed
            self.queueUD[listUDIdx].downloader.terminate()
            # manually run endCmd for a downloader that was not running any more
            # (appClosed is not called when killed); no-op once the item is finished
            self.cmdFinished(downloadIdx, -1)

    def stopAllDownloadItem(self):
            while len(self.queueUD) > 0:
                downloadIdx = self.queueUD[0].downloadIdx
                self.queueUD[0].stoppedByUser = True
                self.queueUD[0].downloader.terminate()
                self.cmdFinished(downloadIdx, -1)

    def moveToTopDownloadItem(self, downloadIdx):
        printDBG("moveToTopDownloadItem for downloadIdx[%d]" % downloadIdx)
        bRet = False
        listUDIdx = self.findIdxInQueueDQ(downloadIdx)
        if -1 < listUDIdx and 1 < len(self.queueDQ):
            # get item from self.queueDQ
            item = self.queueDQ[listUDIdx]
            # remove item from self.queueDQ
            del self.queueDQ[listUDIdx]
            # add to top of list
            self.queueDQ.insert(0, item)
            bRet = True

        if bRet:
            self.listChanged()

    def moveQueueDQItem(self, downloadIdx, newQueueIdx):
        """Reorder a still-waiting item (identified by downloadIdx) to
        position newQueueIdx within queueDQ. Used by IPTVDMWidget's
        reordering mode - the UI is responsible for only offering this
        while the DM is inactive (nothing is popping items off the front
        of queueDQ concurrently) and for keeping newQueueIdx within the
        waiting segment of its own displayed list."""
        printDBG("moveQueueDQItem downloadIdx[%d] -> newQueueIdx[%d]" % (downloadIdx, newQueueIdx))
        curIdx = self.findIdxInQueueDQ(downloadIdx)
        if -1 == curIdx or newQueueIdx < 0 or newQueueIdx >= len(self.queueDQ):
            return False
        item = self.queueDQ.pop(curIdx)
        self.queueDQ.insert(newQueueIdx, item)
        self.listChanged()
        return True

    def deleteDownloadItem(self, downloadIdx):
        printDBG("deleteDownloadItem for downloadIdx[%d]" % downloadIdx)
        bRet = False

        listUDIdx = self.findIdxInQueueDQ(downloadIdx)
        if -1 < listUDIdx:
            # get processed item from self.queueDQ
            item = self.queueDQ[listUDIdx]

            # a waiting item has a file only when it is to be continued / downloaded again
            self._removeItemFiles(item)

            # remove item from self.queueDQ
            del self.queueDQ[listUDIdx]
            self._setBatchItemState(item, 'removed')
            bRet = True
            self._stopTorrServerIfIdle()
        else:
            # an item that ended without a file of its own
            listAAIdx = self.findIdxInQueueAA(downloadIdx)
            if -1 < listAAIdx and not self.ownsFile(self.queueAA[listAAIdx]):
                del self.queueAA[listAAIdx]
                bRet = True

        if bRet:
            self.listChanged()

    def removeDownloadItem(self, downloadIdx):
        printDBG("removeDownloadItem for downloadIdx[%d]" % downloadIdx)
        bRet = False
        listUDIdx = self.findIdxInQueueAA(downloadIdx)
        if -1 < listUDIdx:
            # get processed item from self.queueAA
            item = self.queueAA[listUDIdx]

            self._removeItemFiles(item)

            # remove item from self.queueAA
            del self.queueAA[listUDIdx]
            bRet = True

        if bRet:
            self.listChanged()

    def continueDownloadItem(self, downloadIdx):
        listUDIdx = self.findIdxInQueueAA(downloadIdx)
        if -1 < listUDIdx:
            # get processed item from self.queueAA
            item = self.queueAA[listUDIdx]

            item.status = DMHelper.STS.WAITING
            # item.fileSize = -1
            item.downloadedSize = 0
            item.downloadedProcent = -1
            item.totalFileDuration = -1
            item.downloadedFileDuration = -1
            item.downloadedSpeed = 0
            item.timeToFinish = -1

            item.processed = False
            item.tries = DMHelper.DOWNLOAD_TYPE.CONTINUE
            item.errorReason = ''
            self.queueDQ.append(item)
            # remove processed item from self.queueAA
            del self.queueAA[listUDIdx]
            self._setBatchItemState(item, None)

    def retryDownloadItem(self, downloadIdx):
        listUDIdx = self.findIdxInQueueAA(downloadIdx)
        if -1 < listUDIdx:
            # get processed item from self.queueAA
            item = self.queueAA[listUDIdx]

            item.status = DMHelper.STS.WAITING
            item.fileSize = -1
            item.downloadedSize = 0
            item.downloadedProcent = -1
            item.totalFileDuration = -1
            item.downloadedFileDuration = -1
            item.downloadedSpeed = 0
            item.timeToFinish = -1

            item.processed = False
            item.tries = DMHelper.DOWNLOAD_TYPE.RETRY
            item.errorReason = ''
            if item.batchSource is not None:
                # batch item: hoster links expire, its links are looked up again (startResolve)
                item.url = ''
            self.queueDQ.append(item)
            # remove processed item from self.queueAA
            del self.queueAA[listUDIdx]
            self._setBatchItemState(item, None)

    def stopWorkThread(self):
        ''' Can be called only from main thread'''
        if True is self.running:
            self.running = False
            self.mainTimer.stop()

        # a batch item being looked up goes back to the front of the queue
        self.abortResolve()
        self.stopAllDownloadItem()

    def runWorkThread(self):
        ''' Can be called only from main thread'''
        if False is self.running:
            self.running = True
            self.mainTimer.start(self.sleepDelay * 1000)

    @staticmethod
    def _dedupKey(item):
        """Identity key for addToDQueue()'s "already queued" check. Plain
        .url works for a regular item, but merge:// sources (e.g. YouTube's
        audio+video merge scheme) use a generic literal string like
        "merge://audio_url|video_url" that's identical for every video of
        that kind - the real per-video URLs only live in .meta. Resolve
        those in so two different merge:// videos are correctly told
        apart, while dedup still keys on the actual source (not the
        destination filename) - two adds of the same title from two
        different mirrors/sources are legitimately different downloads,
        not a duplicate, and get to queue and race to makeUnikalFileName
        at start like before."""
        url = item.url
        # a batch item has no url before it is looked up - the list row it comes from tells it apart
        if not url and getattr(item, 'batchSource', None) is not None:
            return 'batch:' + item.itemKey
        try:
            if isinstance(url, str) and url.startswith('merge://'):
                meta = getattr(url, 'meta', {})
                keys = url.split('merge://', 1)[1].split('|')
                return 'merge://' + '|'.join(str(meta.get(k, k)) for k in keys)
        except Exception:
            pass
        return url

    def _appendToDQueue(self, newItem):
        # check if there is no Item with this same source already in
        # queue - see _dedupKey() for why this isn't a plain .url compare.
        newKey = self._dedupKey(newItem)
        for item in self.queueDQ:
            if self._dedupKey(item) == newKey:
                return False
        self.downloadIdx += 1
        newItem.downloadIdx = self.downloadIdx
        self.queueDQ.append(newItem)
        return True

    def addToDQueue(self, newItem):
        bRet = self._appendToDQueue(newItem)
        if bRet:
            self.listChanged()
        return bRet

    def addBatchToDQueue(self, newItems):
        # the rows of one batch download (items with batchSource, see batchdownload.py) - one list update for
        # all of them; the summary notification comes when the last of them has ended. Returns how many were added.
        self.batchIdx += 1
        record = {}
        for newItem in newItems:
            if self._appendToDQueue(newItem):
                newItem.batchId = self.batchIdx
                record[newItem.downloadIdx] = [newItem.batchSource.get('title', ''), None]
        if record:
            self.batches[self.batchIdx] = record
            self.listChanged()
        return len(record)

    def getActiveItemKeys(self):
        # item keys of the downloads that are waiting in the queue, looked up or running right now
        return {item.itemKey for item in list(self.queueDQ) + list(self.queueRS) + list(self.queueUD) if getattr(item, 'itemKey', '')}

    @staticmethod
    def needsResolve(item):
        # a batch item whose links were not looked up yet
        return getattr(item, 'batchSource', None) is not None and not item.url

    @staticmethod
    def hasNoFile(item):
        # a batch item that never got to a download: its file name is still the title without an extension -
        # removing "its file" would hit any file of exactly that name
        source = getattr(item, 'batchSource', None)
        return source is not None and item.fileName == source.get('file')

    def addBufferItem(self, downloader, fullFilesPaths=[]):
        if downloader.getStatus() == DMHelper.STS.DOWNLOADING:
            if len(self.queueUD) >= self.maxDownloadItems():
                return False, _('Max number of parallel downloads has been reached.')

        bRet, msg = False, ''
        for newFilePath in fullFilesPaths:
            wantedFilePath = newFilePath
            newFilePath = DMHelper.makeUnikalFileName(newFilePath, False, False, taken=self._takenNames(None))
            bRet, msg = downloader.moveFullFileName(newFilePath)
            if bRet:
                msg = newFilePath
                break

        if bRet:
            # from now on a real download: remux, .txt / .jpg and subtitles like one started in the download manager
            downloader.allowFinalRename = True
            newItem = DMItem(downloader.getUrl(), downloader.getFullFileName())

            # at now we need to pack it to download item
            self.downloadIdx += 1
            newItem.downloadIdx = self.downloadIdx
            newItem.downloader = downloader
            newItem.downloaderName = downloader.getName()
            newItem.status = downloader.getStatus()
            newItem.wantedFileName = wantedFilePath
            self._takeName(newItem)

            self.updateItemSTS(newItem)
            if downloader.getStatus() == DMHelper.STS.DOWNLOADING:
                newItem.callback = boundFunction(self.cmdFinished, newItem.downloadIdx)
                newItem.downloader.subscribeFor_Finish(newItem.callback)
                self.queueUD.append(newItem)
                self.runWorkThread()
            else:
                self.queueAA.append(newItem)

            self.listChanged()

        return bRet, msg

    def processDQ(self):
            if False is self.running:
                return
            dListChanged = False
            if len(self.queueUD) + len(self.queueRS) < self.maxDownloadItems() and \
               0 < len(self.queueDQ):
                if self.needsResolve(self.queueDQ[0]):
                    # batch item: look up its links first - one at a time, the queue keeps its order, and not
                    # before the pause after the last lookup of the same host is over (this timer comes again)
                    if 0 == len(self.queueRS) and 0 == self._batchPauseLeft(self.queueDQ[0]):
                        self.startResolve(self.queueDQ.pop(0))
                        dListChanged = True
                else:
                    item = self.queueDQ.pop(0)
                    self.queueUD.append(item)
                    dListChanged = True

                    # start downloading
                    try:
                        self.runCMD(item)
                    except Exception:
                        printExc()
                        # a downloader that raised after it reported the end is out of the queue already
                        if item in self.queueUD:
                            self.queueUD.remove(item)
                            self._failedToStart(item, self._unsupportedReason(item.url))

            if 0 < len(self.queueUD):
                self.downloading = True
            else:
                self.downloading = False

            if dListChanged:
                self.listChanged()

            if self.downloading and self.updateProgress:
                self.updateDownloadItemsStatus()

    ###################################################
    # batch download: looking up the links of an item
    ###################################################
    def _batchPauseLeft(self, item):
        # seconds until the links of this batch item may be looked up (config IPTVDMBatchPause per host)
        from Plugins.Extensions.IPTVPlayer.iptvdm.batchdownload import batchPauseLeft
        try:
            host = item.batchSource.get('host', '')
            return batchPauseLeft(self.lastBatchLookup.get(host, 0), time.time(), config.plugins.iptvplayer.IPTVDMBatchPause.value)
        except Exception:
            printExc()
        return 0

    def startResolve(self, item):
        # the item holds a download slot while its links are looked up in a worker thread
        # (batchdownload.BatchResolveThread); pollResolve() checks it from the main thread
        printDBG("startResolve for downloadIdx[%d] [%s]" % (item.downloadIdx, item.batchSource.get('title', '')))
        from Plugins.Extensions.IPTVPlayer.iptvdm.batchdownload import BatchResolveThread
        item.status = DMHelper.STS.RESOLVING
        item.errorReason = ''
        # nothing written yet: the file gets a free name like a new download; "Download again" of an item that
        # had a file (retryDownloadItem) writes it anew - the new url never continues a file of another one
        item.tries = DMHelper.DOWNLOAD_TYPE.INITIAL if self.hasNoFile(item) else DMHelper.DOWNLOAD_TYPE.RETRY
        self.queueRS.append(item)
        try:
            self.resolveThread = BatchResolveThread(item.batchSource, item.downloadIdx)
            self.resolveThread.start()
        except Exception:
            printExc()
            self.resolveThread = None
            self._endResolve(item, [], _("No valid links available."))
            return
        self.resolveTimer.start(200)

    def pollResolve(self):
        # timer in the main thread while a batch item is looked up
        thread = self.resolveThread
        if thread is None:
            self.resolveTimer.stop()
            return
        self._pumpMainQueue()
        if thread.finished:
            self.resolveThread = None
            self.resolveTimer.stop()
            listRSIdx = self.findIdxInQueueRS(thread.downloadIdx)
            if -1 < listRSIdx:
                self._endResolve(self.queueRS[listRSIdx], thread.candidates, thread.error)
        else:
            from Plugins.Extensions.IPTVPlayer.iptvdm.batchdownload import RESOLVE_TIMEOUT
            if thread.elapsed() > RESOLVE_TIMEOUT:
                printDBG("pollResolve downloadIdx[%d] timed out" % thread.downloadIdx)
                self.abortResolve(_("Operation timed out."))

    def abortResolve(self, reason=None):
        # gives up the running lookup; reason None: the item goes back to the front of the queue (download
        # manager stopped), otherwise it ends as ERROR with that reason
        thread = self.resolveThread
        self.resolveThread = None
        try:
            self.resolveTimer.stop()
        except Exception:
            printExc()
        if thread is not None:
            thread.cancel()
        while 0 < len(self.queueRS):
            item = self.queueRS.pop(0)
            if reason is None:
                item.status = DMHelper.STS.WAITING
                self.queueDQ.insert(0, item)
                self.listChanged()
            else:
                self._endResolve(item, [], reason, isInRS=False)

    def _endResolve(self, item, candidates, reason, isInRS=True):
        # main thread: the first candidate a downloader can be created for starts the normal download,
        # without one the item ends as ERROR and the queue goes on
        from Plugins.Extensions.IPTVPlayer.iptvdm.batchdownload import pickDownloadable
        from Plugins.Extensions.IPTVPlayer.iptvdm.iptvdownloadercreator import IsUrlDownloadable
        if isInRS and item in self.queueRS:
            self.queueRS.remove(item)
        try:
            # the pause before the next lookup of this host counts from here
            self.lastBatchLookup[item.batchSource.get('host', '')] = time.time()
        except Exception:
            printExc()
        url, fileExt = None, ''
        if candidates:
            try:
                url, fileExt, why = pickDownloadable(candidates, item.batchSource.get('type', ''), IsUrlDownloadable)
                reason = reason or why
            except Exception:
                printExc()
                url = None
        if url is not None:
            printDBG("_endResolve downloadIdx[%d] url[%s]" % (item.downloadIdx, maskSecrets(str(url))))
            previousFileName = item.fileName
            item.url = url
            if self.hasNoFile(item):
                item.fileName = item.batchSource['file'] + fileExt
            item.status = DMHelper.STS.WAITING
            self.queueUD.append(item)
            try:
                self.runCMD(item)
                self.listChanged()
                return
            except Exception:
                printExc()
                if item not in self.queueUD:
                    return
                self.queueUD.remove(item)
                reason = self._unsupportedReason(url)
                item.url = ''
                item.fileName = previousFileName
        printDBG("_endResolve downloadIdx[%d] failed [%s]" % (item.downloadIdx, reason))
        self._failedToStart(item, reason or _("No valid links available."))
        self.listChanged()
        self._stopTorrServerIfIdle()

    @staticmethod
    def _unsupportedReason(url):
        # the same check that kept it from the queue: no downloader for this url
        return _("File can not be downloaded. Protocol [%s] is unsupported") % getattr(url, 'meta', {}).get('iptv_proto', '')

    def _failedToStart(self, item, reason):
        # an item that is in no queue any more: it ends as ERROR and the queue goes on
        item.downloader = None
        item.callback = None
        item.status = DMHelper.STS.ERROR
        item.errorReason = reason
        item.processed = True
        self.queueAA.append(item)
        self._setBatchItemState(item, 'failed')

    def _stopTorrServerIfIdle(self):
        # the E2iPlayer screen leaves the TorrServer running when it is closed and the queue still needs it (or may:
        # a batch item whose link is not looked up yet) - the end of the queue ends it then. Not while the screen is
        # open or the web interface plays on the TV
        if self.queueUD or self.queueRS or self.queueDQ:
            return
        try:
            from Plugins.Extensions.IPTVPlayer.components import asynccall
            queue = asynccall.gMainFunctionsQueueTab[0]
            if queue is not None and queue.procFun is not None:
                return
            from Plugins.Extensions.IPTVPlayer.web import settings as webSettings
            if webSettings.playingOnTv:
                return
            if config.plugins.iptvplayer.torrserver_stop_on_exit.value:
                from Plugins.Extensions.IPTVPlayer.libs import torrserver
                torrserver.stopOwnServer()
        except Exception:
            printExc()

    @staticmethod
    def _pumpMainQueue():
        # Hosts hand some work to the main thread (asynccall.DelegateToMainThread: JS interpreters, external
        # programs). That queue is worked off by the E2iPlayer screen - with the screen closed the download
        # manager does it while a lookup runs (the web interface does the same for its threads).
        try:
            from Plugins.Extensions.IPTVPlayer.components import asynccall
            queue = asynccall.gMainFunctionsQueueTab[0]
            if queue is not None and queue.procFun is None:
                queue.processQueue()
        except Exception:
            printExc()

    def _setBatchItemState(self, item, state):
        # state of a batch item for the summary: None (in the queue again), 'ok', 'failed', 'removed'
        record = self.batches.get(getattr(item, 'batchId', 0))
        if record is None or item.downloadIdx not in record:
            return
        record[item.downloadIdx][1] = state
        if state is None:
            return
        for title, itemState in record.values():
            if itemState is None:
                return
        # the last item of the batch has ended: one notification for all of them
        del self.batches[item.batchId]
        try:
            from Plugins.Extensions.IPTVPlayer.iptvdm.batchdownload import batchSummary
            summary = batchSummary([record[idx] for idx in sorted(record)])
            if summary is None:
                # the user took all of them out of the queue
                return
            text, status, colour = summary
            printDBG("batch download [%d] finished: %s %s" % (item.batchId, text, status))
            if self.finishNotifyCallback is not None:
                self.finishNotifyCallback().showNotify(text, status, colour)
        except Exception:
            printExc()

    def runCMD(self, item):
        printDBG("runCMD for downloadIdx[%d]" % item.downloadIdx)

        item.stoppedByUser = False
        keepsFile = DMHelper.DOWNLOAD_TYPE.INITIAL != item.tries and self.ownsFile(item)
        if not keepsFile:
            # a new download, also "Download again" of one whose file is gone or never came: a free name
            if DMHelper.DOWNLOAD_TYPE.INITIAL == item.tries or not item.wantedFileName:
                item.wantedFileName = item.fileName
            item.fileName = DMHelper.makeUnikalFileName(item.wantedFileName, False, False, videoSiblings=True, taken=self._takenNames(item))
        self._takeName(item)
        try:
            self._startDownloader(item, keepsFile)
        except Exception:
            # nothing was written under the new name
            item.ownsName = keepsFile
            raise

    def _startDownloader(self, item, keepsFile):

        printDBG("Downloading started downloadIdx[%s] File[%s] URL[%s]" % (item.downloadIdx, item.fileName, maskSecrets(str(item.url))))

        listUDIdx = self.findIdxInQueueUD(item.downloadIdx)
        self.queueUD[listUDIdx].status = DMHelper.STS.DOWNLOADING
        self.queueUD[listUDIdx].fileName = item.fileName
        # remember the path we actually asked for, so cmdFinished() has a
        # safe value to fall back to if the downloader ever reports an
        # empty/invalid renamed path
        self.queueUD[listUDIdx].originalFileName = item.fileName

        url, downloaderParams = DMHelper.getDownloaderParamFromUrl(item.url)
        self.queueUD[listUDIdx].downloader = DownloaderCreator(url, forDownload=True)
        # this is a real download (not buffered playback) -> the downloader may
        # rename the finished file to its true container extension
        try:
            self.queueUD[listUDIdx].downloader.allowFinalRename = True
            if DMHelper.DOWNLOAD_TYPE.CONTINUE == item.tries:
                self.queueUD[listUDIdx].downloader.resumeExisting = True
            elif keepsFile:
                self.queueUD[listUDIdx].downloader.replaceExisting = True
            # a downloader that changes the name itself (channel name of a merge) keeps off these
            self.queueUD[listUDIdx].downloader.runningNames = self._runningNames(item)
            self.queueUD[listUDIdx].downloaderName = self.queueUD[listUDIdx].downloader.getName()
        except Exception:
            printExc()
        self.queueUD[listUDIdx].callback = boundFunction(self.cmdFinished, item.downloadIdx)
        self.queueUD[listUDIdx].downloader.subscribeFor_Finish(self.queueUD[listUDIdx].callback)
        self.queueUD[listUDIdx].downloader.start(url, item.fileName, downloaderParams)

    def cmdFinished(self, downloadIdx, retval=None):
        printDBG("cmdFinished downloadIdx[%d]" % downloadIdx)

        listUDIdx = self.findIdxInQueueUD(downloadIdx)

        # listUDIdx must be > -1
        if -1 >= listUDIdx:
            return

        # a downloader may have renamed the finished file (e.g. FFMPEGDownloader
        # fixing .mp4 -> .mkv to match the real container); pick up the real path
        # so notify / archive / delete all use it. No-op for downloaders that
        # never change it.
        #
        # getFullFileName() can come back wrapped in a str SUBCLASS (e.g.
        # e2iPlayer's own "strwithmeta") after a rename; ensureText() - the
        # same helper HLSDownloader/WgetDownloader/MergeDownloader already use
        # for their own path handling - normalizes that before we store it,
        # and we fall back to the originally requested path if the downloader
        # ever hands back an empty/invalid one instead of trusting it blindly.
        try:
            dl = self.queueUD[listUDIdx].downloader
            if dl is not None:
                realPath = ensureText(dl.getFullFileName()).strip()

                if realPath and realPath != self.queueUD[listUDIdx].fileName:
                    printDBG("cmdFinished: downloader renamed file -> %s" % realPath)
                    self.queueUD[listUDIdx].fileName = realPath
                elif not realPath:
                    printDBG("cmdFinished: downloader returned empty/invalid path, keeping previous fileName[%s]" %
                        self.queueUD[listUDIdx].fileName)
        except Exception:
            printExc()

        self.queueUD[listUDIdx].fileName = ensureText(self.queueUD[listUDIdx].fileName)
        if not self.queueUD[listUDIdx].fileName:
            fallback = ensureText(getattr(self.queueUD[listUDIdx], 'originalFileName', u''))
            if fallback:
                printDBG("cmdFinished: invalid fileName, falling back to originalFileName[%s]" % fallback)
                self.queueUD[listUDIdx].fileName = fallback

        self.updateDownloadedItemStatus(listUDIdx)
        self._updateOwner(self.queueUD[listUDIdx])
        try:
            # remember it for the "downloaded" marker at the end of the item's list row
            if self.queueUD[listUDIdx].status == DMHelper.STS.DOWNLOADED and self.queueUD[listUDIdx].itemKey:
                iptvdownloaded.markDownloaded(self.queueUD[listUDIdx].itemKey, self.queueUD[listUDIdx].fileName)
        except Exception:
            printExc()
        self.queueUD[listUDIdx].processed = True
        self.queueUD[listUDIdx].downloader.unsubscribeFor_Finish(self.queueUD[listUDIdx].callback)
        self.queueUD[listUDIdx].downloader = None
        self.queueUD[listUDIdx].callback = None

        item = self.queueUD[listUDIdx]
        printDBG("Downloading finished idx[%s] File[%s] URL[%s]" % (downloadIdx, item.fileName, maskSecrets(str(item.url))))

        item = self.queueUD[listUDIdx]
        # add processed item to self.queueAA
        self.queueAA.append(item)
        # remove processed item from self.queueUD
        del self.queueUD[listUDIdx]
        self._setBatchItemState(item, 'ok' if item.status == DMHelper.STS.DOWNLOADED else 'failed')
        self.listChanged()
        self._stopTorrServerIfIdle()

    def _updateOwner(self, item):
        # the download has ended: does the file at its (final) name belong to it?
        if getattr(item.downloader, 'preCheckOnly', False):
            # "Download already exists": the file of another download. "Download again" gets a name next to it
            item.ownsName = False
            item.wantedFileName = item.fileName
            return
        item.ownsName = True
        if self.ownsFile(item):
            self._takeName(item)
        else:
            item.ownsName = False
            if item.downloaderName == 'dash':
                # its work thread, still in the first segment, must not leave parts behind
                DMHelper.removeResumeFiles(item.fileName)

    def findIdxInQueueDQ(self, downloadIdx):
        # function should be called from locked area
        for listIdx in range(len(self.queueDQ)):
            if self.queueDQ[listIdx].downloadIdx == downloadIdx:
                return listIdx
        return -1

    def findIdxInQueueUD(self, downloadIdx):
        # function should be called from locked area
        for listIdx in range(len(self.queueUD)):
            if self.queueUD[listIdx].downloadIdx == downloadIdx:
                return listIdx
        return -1

    def findIdxInQueueRS(self, downloadIdx):
        for listIdx in range(len(self.queueRS)):
            if self.queueRS[listIdx].downloadIdx == downloadIdx:
                return listIdx
        return -1

    def findIdxInQueueAA(self, downloadIdx):
        # function should be called from locked area
        for listIdx in range(len(self.queueAA)):
            if self.queueAA[listIdx].downloadIdx == downloadIdx:
                return listIdx
        return -1

    def updateDownloadedItemStatus(self, listUDIdx):
        printDBG("updateDownloadedItemStatus listUDIdx[%d]" % listUDIdx)
        self.updateItemSTS(self.queueUD[listUDIdx])
        # dItem - copy only for reading filed
        dItem = self.queueUD[listUDIdx]
        # preCheckOnly - download already exists, show info instead of FAILED
        if getattr(dItem.downloader, 'preCheckOnly', False):
            self.queueUD[listUDIdx].status = DMHelper.STS.DOWNLOADED
            try:
                fileName = self.queueUD[listUDIdx].fileName.split('/')[-1]
                # the notification box sizes itself to the text, so this
                # cap is just a generous guard against pathological
                # filenames
                shortName = fileName[:100]
                if len(fileName) > len(shortName):
                    shortName += '...'
                # status gets its own line below the filename, colored
                # per outcome
                if self.finishNotifyCallback is not None:
                    self.finishNotifyCallback().showNotify(shortName, _('Download already exists'), 'green')
            except Exception:
                printExc()
            return

        # the downloader knows whether its file is complete. The percentage is for the display only: all segments may
        # be loaded and the last step (putting them together) failed, or a complete file ends at 98 % of the
        # duration its playlist promised
        if dItem.downloadedSize > 0 and dItem.downloader.getStatus() == DMHelper.STS.DOWNLOADED:
            dItem.status = DMHelper.STS.DOWNLOADED
            if dItem.downloadedProcent >= 0:
                dItem.downloadedProcent = 100
            status = _('DOWNLOADED')
            statusColor = 'green'
        else:
            dItem.downloadedProcent = min(dItem.downloadedProcent, 99)
            if dItem.downloadedSize > 0 or dItem.stoppedByUser:
                dItem.status = DMHelper.STS.INTERRUPTED
                status = _('ABORTED')
                statusColor = 'orange'
            else:
                dItem.status = DMHelper.STS.ERROR
                status = _('DOWNLOAD ERROR')
                statusColor = 'red'
            dItem.errorReason = '' if dItem.stoppedByUser else self._downloaderError(dItem.downloader)

        try:
            fileName = self.queueUD[listUDIdx].fileName.split('/')[-1]
            # the notification box sizes itself to the text, so this cap
            # is just a generous guard against pathological filenames
            shortName = fileName[:100]
            if len(fileName) > len(shortName):
                shortName += '...'
            if self.finishNotifyCallback is not None:
                self.finishNotifyCallback().showNotify(shortName, status, statusColor)
        except Exception:
            printExc()

    @staticmethod
    def _downloaderError(downloader):
        # what the downloader says about its failure, '' when it knows nothing
        try:
            code, desc = downloader.getLastError()
            if code and (code != -1 or desc):
                return ensureText(desc).strip() or '%s' % code
        except Exception:
            printExc()
        return ''

    def updateItemSTS(self, downloadItem):
        printDBG("updateItemSTS downloadIdx[%d]" % downloadItem.downloadIdx)
        downloadItem.downloader.updateStatistic()
        # -1 = no file (yet)
        downloadItem.downloadedSize = max(0, downloadItem.downloader.getLocalFileSize())
        downloadItem.fileSize = downloadItem.downloader.getRemoteFileSize()
        downloadItem.downloadedSpeed = downloadItem.downloader.getDownloadSpeed()

        if downloadItem.downloader.hasDurationInfo():
            downloadItem.totalFileDuration = downloadItem.downloader.getTotalFileDuration()
            downloadItem.downloadedFileDuration = downloadItem.downloader.getDownloadedFileDuration()

        # calculate downloadedProcent
        if downloadItem.fileSize > 0 and downloadItem.downloadedSize > 0:
            downloadItem.downloadedProcent = int((100 * downloadItem.downloadedSize) / downloadItem.fileSize)
        elif downloadItem.totalFileDuration > 0 and downloadItem.downloadedFileDuration > 0:
            # round, don't truncate: ffmpeg's decoded end time often lands a hair
            # below the summed playlist duration on a complete file, and int()
            # would leave it at 99 -> the DM would flag a finished download as
            # INTERRUPTED
            downloadItem.downloadedProcent = int(round((100.0 * downloadItem.downloadedFileDuration) / downloadItem.totalFileDuration))
        return True

    def updateDownloadItemsStatus(self):
        stsChanged = False
        printDBG("updateDownloadItemsStatus")
        for listUDIdx in range(len(self.queueUD)):
            if self.updateItemSTS(self.queueUD[listUDIdx]):
                stsChanged = True
        if stsChanged:
            self.listChanged()
    # end updateDownloadItemsStatus

    def getList(self):
        list = []
        printDBG("getList")
        tmpList = []
        # under downloading
        tmpList.extend(self.queueUD)
        # batch items whose links are looked up
        tmpList.extend(self.queueRS)
        # waiting for dowlnoad
        tmpList.extend(self.queueDQ)
        # already processedupdateItemSTS
        tmpList.extend(self.queueAA)
        list = tmpList[:]
        return list

    def connectListChanged(self, fnc):
        if fnc not in self.onlistChanged:
            self.onlistChanged.append(fnc)

    def disconnectListChanged(self, fnc):
        if fnc in self.onlistChanged:
            self.onlistChanged.remove(fnc)

    def listChanged(self):
        printDBG("listChanged()")
        for x in self.onlistChanged:
            x()
