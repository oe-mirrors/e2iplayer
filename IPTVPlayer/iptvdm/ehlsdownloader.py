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
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, eConnectCallback
from Plugins.Extensions.IPTVPlayer.tools.iptvtypes import strwithmeta
from Plugins.Extensions.IPTVPlayer.iptvdm.basedownloader import BaseDownloader
from Plugins.Extensions.IPTVPlayer.iptvdm.iptvdh import DMHelper
from Plugins.Extensions.IPTVPlayer.iptvdm.downloaderhelpers import ensureText
from Plugins.Extensions.IPTVPlayer.iptvdm.hlsdownloader import HLSDownloader
from Plugins.Extensions.IPTVPlayer.libs.pCommon import maskSecrets
###################################################

###################################################
# FOREIGN import
###################################################
from enigma import eConsoleAppContainer
###################################################

###################################################
# One instance of this class can be used only for
# one download
###################################################


class EHLSDownloader(HLSDownloader):

    def __init__(self):
        printDBG('EHLSDownloader.__init__ ----------------------------------')
        HLSDownloader.__init__(self)

        # M3U8list link provider
        self.EM3U8linkProv = eConsoleAppContainer()
        self.EM3U8linkProv_appClosed_conn = eConnectCallback(self.EM3U8linkProv.appClosed, self._updateEM3U8Finished)
        # self.EM3U8linkProv_stdoutAvail_conn = eConnectCallback(self.EM3U8linkProv.stdoutAvail, self._updateEM3U8DataAvail)
        self.EM3U8linkProv_stderrAvail_conn = eConnectCallback(self.EM3U8linkProv.stderrAvail, self._updateEM3U8DataAvail)

        self.EM3U8ListData = ''
        self.em3u8Started = False

        self.em3u8_url = ''
        self.em3u8_filePath = ''
        self.em3i8_params = {}

    def __del__(self):
        printDBG("EHLSDownloader.__del__ ----------------------------------")

    def start(self, url, filePath, params={}):
        self.em3u8_url = strwithmeta(url)
        self.em3u8_filePath = filePath
        self.em3i8_params = params

        printDBG("===================EHLSDownloader===================")
        printDBG(maskSecrets(self.em3u8_url.meta))
        printDBG(maskSecrets(self.em3u8_url.meta.get('iptv_refresh_cmd', '')))
        printDBG("=====================================================")
        self.EM3U8linkProv.execute(self.em3u8_url.meta.get('iptv_refresh_cmd', ''))

        return BaseDownloader.CODE_OK

    def _updateEM3U8Finished(self, code=0):
        printDBG('EHLSDownloader._updateEM3U8Finished update code[%d]--- ' % (code))
        if not self.em3u8Started:
            self.status = DMHelper.STS.ERROR
            HLSDownloader._terminate(self)
            self.onFinish()

    def _updateEM3U8DataAvail(self, data):
        if None is not data and 0 < len(data):
            # the console delivers bytes on Python 3
            self.EM3U8ListData += ensureText(data)
            if self.EM3U8ListData.endswith('\n'):
                printDBG(self.EM3U8ListData)
                data = self.EM3U8ListData.split('\n')
                url = ''
                for item in data:
                    if item.startswith('http'):
                        url = item.strip()
                if url.startswith('http'):
                    if not self.em3u8Started:
                        url = strwithmeta(url, self.em3u8_url.meta)
                        HLSDownloader.start(self, url, self.em3u8_filePath, self.em3i8_params)
                        self.em3u8Started = True
                    else:
                        self.m3u8Url = url
                self.EM3U8ListData = ''

    def _cmdFinished(self, code, terminated=False):
        # hlsdl has ended: nobody needs fresh links any more
        self._stopLinkProvider()
        HLSDownloader._cmdFinished(self, code, terminated)

    def _stopLinkProvider(self):
        if self.EM3U8linkProv:
            self.EM3U8linkProv_appClosed_conn = None
            # self.EM3U8linkProv_stdoutAvail_conn = None
            self.EM3U8linkProv_stderrAvail_conn = None
            self.EM3U8linkProv.sendCtrlC()
            self.EM3U8linkProv = None

    def _terminate(self):
        printDBG("EHLSDownloader._terminate")
        self._stopLinkProvider()
        return HLSDownloader._terminate(self)
