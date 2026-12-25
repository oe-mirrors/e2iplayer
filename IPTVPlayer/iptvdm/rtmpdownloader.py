# -*- coding: utf-8 -*-
#
#  IPTV download manager API
#
#  $Id$
#
#
###################################################
# LOCAL import
###################################################
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, iptv_system, eConnectCallback, GetNice, E2PrioFix
from Plugins.Extensions.IPTVPlayer.tools.iptvtypes import enum
from Plugins.Extensions.IPTVPlayer.iptvdm.basedownloader import BaseDownloader
from Plugins.Extensions.IPTVPlayer.iptvdm.iptvdh import DMHelper
from Plugins.Extensions.IPTVPlayer.iptvdm.downloaderhelpers import shellQuote, shellSingleQuote, terminateToolsOfFile
from Plugins.Extensions.IPTVPlayer.libs.pCommon import maskSecrets
###################################################

###################################################
# FOREIGN import
###################################################
from Tools.BoundFunction import boundFunction
from enigma import eConsoleAppContainer
import re
###################################################

###################################################
# One instance of this class can be used only for
# one download
###################################################


class RtmpDownloader(BaseDownloader):
    URI_TAB = ['rtmp://', 'rtmpt://', 'rtmpe://', 'rtmpte://', 'rtmps://']
    # rtmp status
    RTMP_STS = enum(NONE='RTMP_NONE',
                     CONNECTING='RTMP_CONNECTING',
                     DOWNLOADING='RTMP_DOWNLOADING',
                     ENDED='RTMP_ENDED')
    # rtmp status
    INFO = enum(FROM_FILE='INFO_FROM_FILE',
                 FROM_DOTS='INFO_FROM_DOTS')

    def __init__(self):
        printDBG('RtmpDownloader.__init__ ----------------------------------')
        BaseDownloader.__init__(self)

        self.rtmpStatus = self.RTMP_STS.NONE
        # instance of E2 console
        self.console = None
        self.iptv_sys = None

    def __del__(self):
        printDBG("RtmpDownloader.__del__ ----------------------------------")

    def getName(self):
        return "rtmpdump"

    def isWorkingCorrectly(self, callBackFun):
        self.iptv_sys = iptv_system(DMHelper.GET_RTMPDUMP_PATH() + " -h 2>&1 ", boundFunction(self._checkToolCallBack, callBackFun))

    def _getCMD(self, url):
        paramsL = ['help', 'url', 'rtmp', 'host', 'port', 'socks', 'protocol', 'playpath', 'playlist', 'swfUrl', 'tcUrl', 'pageUrl', 'app', 'swfhash', 'swfsize', 'swfVfy', 'swfAge', 'auth', 'conn', 'flashVer', 'live', 'subscribe', 'realtime', 'flv', 'resume', 'timeout', 'start', 'stop', 'token', 'jtv', 'weeb', 'hashes', 'buffer', 'skip', 'quiet', 'verbose', 'debug']
        paramsRequireValue = ['pageUrl']

        url = 'rtmp ' + url
        tmpTab = url.split(' ')
        parameter = None
        value = ''
        cmd = ''

        def _processItem(item, parameter, value, cmd):
            printDBG(item)
            if (item in paramsL and (parameter not in paramsRequireValue or '' != value)) or '##fake##' == item:
                if None is not parameter:
                    cmd += ' --' + parameter.strip()
                    if '' != value:
                        # values come from the stream url - one quoted shell word each
                        cmd += "=%s" % shellSingleQuote(value.strip())
                        value = ''
                elif '' != value:
                    # not reachable in practice: the command always starts with the "rtmp" parameter
                    printDBG('_getCMD.RtmpDownloader no parameters for value[%s]' % value.strip())
                    value = ''
                parameter = item
            else:
                if '' != value:
                    value += ' '
                value += item

            return item, parameter, value, cmd

        # pre-processing
        params = []
        for item in tmpTab:
            tmp = item.find('=')
            if -1 < tmp and item[:tmp] in paramsL:
                params.append(item[:tmp])
                if 'live' != item[:tmp]:
                    params.append(item[tmp + 1:])
            else:
                params.append(item)

        for item in params:
            item, parameter, value, cmd = _processItem(item, parameter, value, cmd)
        item, parameter, value, cmd = _processItem('##fake##', parameter, value, cmd)
        return cmd

    def start(self, url, filePath, params={}, info_from=None, retries=0):
        '''
            Owervrite start from BaseDownloader
        '''
        self.url = url
        self.filePath = filePath
        self.downloaderParams = params
        self.fileExtension = ''  # should be implemented in future

        rtmpdump_url = self._getCMD(url)
        cmd = DMHelper.GET_RTMPDUMP_PATH() + " " + rtmpdump_url + ' --realtime -o "' + shellQuote(self.filePath) + '" > /dev/null 2>&1'
        printDBG("rtmpdump cmd[%s]" % maskSecrets(cmd))

        self.console = eConsoleAppContainer()
        self.console_appClosed_conn = eConnectCallback(self.console.appClosed, self._cmdFinished)
        # self.console.stderrAvail.append( self._dataAvail )
        if hasattr(self.console, "setNice"):
            self.console.setNice(GetNice() + 2)
            self.console.execute(cmd)
        else:
            self.console.execute(E2PrioFix(cmd))

        self.rtmpStatus = self.RTMP_STS.CONNECTING
        self.status = DMHelper.STS.DOWNLOADING

        self.onStart()
        return BaseDownloader.CODE_OK

    def _terminate(self):
        printDBG("WgetDownloader._terminate")
        if None is not self.iptv_sys:
            self.iptv_sys.kill()
            self.iptv_sys = None
        if DMHelper.STS.DOWNLOADING == self.status:
            if self.console:
                self.console.kill()  # kill # produce zombies
                # self.console.sendCtrlC()  # kill # produce zombies
                # the kill above only reaches the shell around rtmpdump
                terminateToolsOfFile(self.filePath, ('rtmpdump',))
                self._cmdFinished(-1, True)
                return BaseDownloader.CODE_OK

        return BaseDownloader.CODE_NOT_DOWNLOADING

    def _cmdFinished(self, code, terminated=False):
        printDBG("RtmpDownloader._cmdFinished code[%r] terminated[%r]" % (code, terminated))

        # break circular references
        self.console_appClosed_conn = None
        self.console = None

        self.rtmpStatus = self.RTMP_STS.ENDED

        # When finished updateStatistic based on file sie on disk
        BaseDownloader.updateStatistic(self)

        if terminated:
            self.status = DMHelper.STS.INTERRUPTED
        elif 0 >= self.localFileSize:
            self.status = DMHelper.STS.ERROR
        elif self.remoteFileSize > 0 and self.remoteFileSize > self.localFileSize:
            self.status = DMHelper.STS.INTERRUPTED
        elif code != 0 and not re.search(r'\slive(?:=1|\s|$)', self.url):
            # rtmpdump: 1 = failed, 2 = incomplete; a live stream has no end of its own
            self.status = DMHelper.STS.INTERRUPTED
        else:
            self.status = DMHelper.STS.DOWNLOADED
        if not terminated:
            self.onFinish()

    def updateStatistic(self):
        BaseDownloader.updateStatistic(self)
        return
