# -*- coding: utf-8 -*-
#
#  IPTV Article UI
#
#  $Id$
#
#
from hashlib import md5
import os

from enigma import eTimer
from Components.ActionMap import ActionMap
from Components.ScrollLabel import ScrollLabel
from Components.Sources.StaticText import StaticText
from Screens.MessageBox import MessageBox
from Screens.Screen import Screen
from Tools.Directories import fileExists
from Tools.LoadPixmap import LoadPixmap


from Plugins.Extensions.IPTVPlayer.components.ihost import ArticleContent
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc, eConnectCallback
from Plugins.Extensions.IPTVPlayer.iptvdm.iptvdh import DMHelper
from Plugins.Extensions.IPTVPlayer.iptvdm.iptvdownloadercreator import DownloaderCreator
from Plugins.Extensions.IPTVPlayer.components.cover import Cover3, Cover2, Cover
from Plugins.Extensions.IPTVPlayer.components import skinchrome
from Plugins.Extensions.IPTVPlayer.p2p3.manipulateStrings import ensure_binary
from Plugins.Extensions.IPTVPlayer.libs.pCommon import DescribeImageFile
from Plugins.Extensions.IPTVPlayer.components.iconmenager import SaveInlinePicture, IconLogName
from Plugins.Extensions.IPTVPlayer.components.iptvlcd import addInfoLcd, infoSummaryIfWanted, lcdSetInfo


class IPTVArticleView(Screen):
    # chrome=True-style header/footer. resolution="1280,720" auto-scales
    # the whole layout for FHD/WQHD, same mechanism the chrome ChoiceBox
    # screens use - no fixed-pixel grid content here to fight that
    # scaling, unlike PlayerSelectorWidget.
    #
    # The screen's own chrome header shows the article's title (via
    # setTitle() in __init__, matching every other migrated screen)
    # instead of a separate content-area "title" widget. "playerlogo"
    # (the host site's own logo, e.g. "serienstream.to" - unrelated to
    # the app's own logo the chrome header normally shows) sits IN the
    # header's own logo slot (build_header_auto(logoWidgetName=
    # "playerlogo")), replacing the app logo there instead of getting its
    # own separate row - onStart() below falls back to the app's own
    # iptvlogo.png in that same slot for hosts that don't provide one, so
    # the header logo is never just empty. "spinner" (loading indicator
    # while the cover image downloads) kept its original "sits just
    # above the cover" design intent, moved down by the header's own
    # offset. showOk=False - key_ok() turned out to just start the
    # spinner animation with nothing to ever stop it again, no real
    # effect, and was removed entirely; showNav stays default True since
    # up/down (key_up()/key_down()) do something real - they page the
    # description text.
    def __prepareSkin(self):
        # iconBase is computed fresh per instance here, not cached at
        # class/module level, so it always reflects the real resolution
        # at the time the screen is opened. Every other chrome screen in
        # this plugin (IPTVChoiceBoxWidget etc.) already computes iconBase
        # fresh per instance inside its own
        # __prepareSkin() - this now matches that same, already-proven
        # pattern instead of being the one exception.
        iconBase = skinchrome.getIconBase()
        if skinchrome.miniTvEnabled():
            # MiniTV: the whole screen, the text on the left, the TV picture top right and the
            # cover under it (no clock: the cover needs the room)
            width, height, position = 1280, 720, "0,0"
            frameW, frameH = skinchrome.miniTvSize(1.0, withClock=False)
            frameX, frameY = width - frameW - 14, 70
            coverY = frameY + frameH + 10
            coverH = height - skinchrome.footer_height(1.0) - 10 - coverY
            coverW = int(coverH * 296 / 470)
            coverX = frameX + (frameW - coverW) // 2
            textX, textY, textW, textH = 20, 80, frameX - 40, height - skinchrome.footer_height(1.0) - 10 - 80
            spinnerX, spinnerY = coverX + (coverW - 64) // 2, coverY + (coverH - 16) // 2
            miniTv = skinchrome.build_minitv(frameX, frameY, 1.0, iconBase, withClock=False)
        else:
            width, height, position = 1200, 620, "center,center"
            coverX, coverY, coverW, coverH = 20, 80, 296, 470
            textX, textY, textW, textH = 340, 80, 840, 470
            spinnerX, spinnerY = 128, 64
            miniTv = ""
        return """
        <screen name="IPTVArticleView" position="%s" size="%d,%d" resolution="1280,720" title="Info..." backgroundColor="#34111112" flags="wfNoBorder">
            %s
            %s
            <widget name="spinner" zPosition="2" position="%d,%d" size="16,16" transparent="1" alphatest="blend" />
            <widget name="spinner_1" zPosition="1" position="%d,%d" size="16,16" transparent="1" alphatest="blend" />
            <widget name="spinner_2" zPosition="1" position="%d,%d" size="16,16" transparent="1" alphatest="blend" />
            <widget name="spinner_3" zPosition="1" position="%d,%d" size="16,16" transparent="1" alphatest="blend" />
            <widget name="spinner_4" zPosition="1" position="%d,%d" size="16,16" transparent="1" alphatest="blend" />
            <widget name="cover" position="%d,%d" size="%d,%d" zPosition="3" alphatest="blend" />
            <widget name="text" position="%d,%d" size="%d,%d" font="Regular;20" splitPosition="330" transparent="1" backgroundColor="black" foregroundColor="white"/>
            %s
        </screen>
        """ % (position, width, height,
               skinchrome.build_header_auto(iconBase=iconBase, logoWidgetName="playerlogo"),
               miniTv,
               spinnerX, spinnerY, spinnerX, spinnerY, spinnerX + 16, spinnerY, spinnerX + 32, spinnerY, spinnerX + 48, spinnerY,
               coverX, coverY, coverW, coverH,
               textX, textY, textW, textH,
               skinchrome.build_footer_auto(height, iconBase=iconBase, keys=('blue',) if self.withTrailer else (), showOk=False))

    def __init__(self, session, artItem, addParams):
        self.session = session
        self.artItem = artItem
        # blue = "Trailer" (a film / series row of the list): closes with 'trailer', the list looks for it
        self.withTrailer = bool(addParams.get('trailer'))
        #############################################

        self.skin = self.__prepareSkin()
        Screen.__init__(self, session)
        self.skinName = skinchrome.forceInternalSkinName(["IPTVArticleView"])
        # chrome header's own source="Title" widget now shows this,
        # replacing the old separate content-area "title" widget
        self.setTitle(self.artItem.title)
        addInfoLcd(self)  # LCD: the title, the cover once it is shown

        self["text"] = ScrollLabel(" ")
        #############################################
        # COVER
        #############################################
        self["cover"] = Cover()
        self["playerlogo"] = Cover2()
        self["playerlogo"].hide()

        self.cover = {'src': '', 'downloader': None, 'files_to_remove': [], 'image_path': ''}
        try:
            self.cover['image_path'] = os.path.join(addParams['buffering_path'], '.iptv_buffering.jpg')
        except Exception:
            printExc()
        #############################################

        #############################################
        # SPINER
        #############################################
        try:
            for idx in range(5):
                spinnerName = "spinner"
                if idx:
                    spinnerName += '_%d' % idx
                self[spinnerName] = Cover3()
        except Exception:
            printExc()
        self.spinner = {}
        # per-tier assets (icons/HD|FHD|WQHD), not the flat icons/ root -
        # this spinner widget's declared "16,16" box gets auto-scaled to
        # 16/24/32 by this screen's own resolution="1280,720", but plain
        # Pixmap widgets never scale their pixmap CONTENT to that box, so
        # the source file itself has to already be the right size (same
        # bug/fix as the legacy grid's page markers, see playerselector.py)
        _spinnerIconBase = skinchrome.getIconBase()
        self.spinner["pixmap"] = [LoadPixmap(_spinnerIconBase + '/radio_button_on.png'), LoadPixmap(_spinnerIconBase + '/radio_button_off.png')]
        # spinner timer
        self.spinner["timer"] = eTimer()
        self.spinner["timer_conn"] = eConnectCallback(self.spinner["timer"].timeout, self.updateSpinner)
        self.spinner["timer_interval"] = 200
        self.spinner["enabled"] = False
        #############################################

        self.hostLogoPath = addParams.get('logo_path')
        self.downloadDir = addParams.get('download_dir')
        self.coverPath = None
        # the red-X placeholder is on (or on its way) - a failing placeholder must not loop
        self.coverError = False

        self["actions"] = ActionMap(['OkCancelActions', 'DirectionActions'],
        {
            "cancel": self.key_back,
            "up": self.key_up,
            "down": self.key_down,
        }, -1)
        if self.withTrailer:
            self["key_blue"] = StaticText(_("Trailer"))
            self["trailerActions"] = ActionMap(['ColorActions'], {"blue": self.key_trailer}, -1)

        self.onClose.append(self.__onClose)
        self.onLayoutFinish.append(self.onStart)

    # end def __init__(self, session):

    def __del__(self):
        printDBG('IPTVArticleView.__del__ --------------------------------------')

    def createSummary(self):
        return infoSummaryIfWanted()

    def __onClose(self):
        printDBG('IPTVArticleView.__onClose ------------------------------------')
        self.onClose.remove(self.__onClose)
        self.onEnd()
        self.hideSpinner()
        self.spinner["timer"] = None
        self.spinner["timer_conn"] = None

    def onStart(self):
        self.onLayoutFinish.remove(self.onStart)
        self.loadSpinner()
        self.setText()
        # splitPosition (x where the "label | value" pairs' value column
        # starts) is NOT scaled by resolution="1280,720", so at FHD/WQHD the
        # doubled font ran the longest label into its value - set it here
        # scaled by the tier factor (the skin's own 330 is the fallback).
        # Only for our own embedded skin: an external skin (e.g. MetrixHD,
        # already scaled globally by openATV) declares its own splitPosition
        # and must not have this HD-reference number forced onto it too.
        if not skinchrome.isExternalSkin(self.skinName):
            textInstance = self["text"].instance
            if hasattr(textInstance, "setSplitPosition"):
                try:
                    textInstance.setSplitPosition(skinchrome.scalePixels(330, skinchrome.getScale()))
                except Exception:
                    printExc()
        self.hideSpinner()
        self.loadCover()
        # header logo: the host's own logo if it has one, otherwise fall
        # back to the app's own logo so the header slot is never just
        # empty
        if self.hostLogoPath and os.path.exists(self.hostLogoPath):
            self["playerlogo"].updateIcon(self.hostLogoPath)
        else:
            self["playerlogo"].updateIcon(skinchrome.getIconBase() + "/iptvlogo.png")
        self["playerlogo"].show()

    #############################################
    # COVER
    #############################################

    def loadCover(self):
        self["cover"].hide()
        if 0 == len(self.artItem.images):
            return
        self.cover['src'] = self.artItem.images[0].get('url', '')
        if self.cover['src'].startswith('file:///'):
            # LocalMedia's poster next to a download ("file:///hdd/movie/Film.jpg"): a picture on the box
            self.cover['src'] = self.cover['src'][7:]
        if self.cover['src'].startswith('data:image/'):
            self.loadInlineCover()
            return
        if self.cover['src'].startswith('/'):
            # a picture already on the box (the player's "Description": the cover of the list row)
            if os.path.isfile(self.cover['src']) and -1 == self["cover"].decodePreparedCover(self.cover['src'], self.decodePictureEnd, ' '):
                printDBG("IPTVArticleView local cover can not be decoded [%s]" % self.cover['src'])
            return
        if not self.cover['src'].startswith('http'):
            return

        if self.downloadDir:
            filename = md5(ensure_binary(self.cover['src'])).hexdigest() + '.jpg'
            self.coverPath = os.path.join(self.downloadDir, filename)
            if os.path.exists(self.coverPath):
                # -1 = the loader could not start on the cached file (-1 is true in Python, so the old
                # `if decodeCover(...)` never fell through to a new download)
                if -1 != self["cover"].decodePreparedCover(self.coverPath, self.decodePictureEnd, ' '):
                    return
            self.coverPath = None

        self.cover['downloader'] = DownloaderCreator(self.cover['src'])
        if self.cover['downloader']:
            self.cover['downloader'].isWorkingCorrectly(self.startDownloader)
        else:
            self.session.open(MessageBox, _("Downloading cannot be started.\n Invalid URI[%s].") % self.cover['src'], type=MessageBox.TYPE_ERROR, timeout=10)

    def loadInlineCover(self):
        # an inline picture (data:image/...;base64,..., hostxxx SHOWCAMRIPS): written to a file, nothing to download;
        # WebP/AVIF is converted by decodePreparedCover in its worker thread, not here in the GUI thread
        if self.downloadDir:
            self.coverPath = os.path.join(self.downloadDir, md5(ensure_binary(self.cover['src'])).hexdigest() + '.jpg')
        elif not self.cover['image_path']:
            return
        filePath = self._getDownloadFilePath()
        reason = SaveInlinePicture(self.cover['src'], filePath, prepare=False)
        if reason:
            self.showCoverError(reason)
        elif -1 == self["cover"].decodePreparedCover(filePath, self.decodePictureEnd, ' '):
            self.showCoverError("decoding can not be started, %s" % DescribeImageFile(filePath))

    def startDownloader(self, sts, reason):
        if None is self.cover['downloader']:
            return  # closed before the check of the downloader was done
        if sts:
            url, downloaderParams = DMHelper.getDownloaderParamFromUrl(self.cover['src'])
            self.cover['downloader'].subscribeFor_Finish(self.downloaderEnd)
            filePath = self._getDownloadFilePath()
            if self.coverPath:
                # the list covers use the same file: it gets its name only when it is complete
                filePath += '.part'
                self.cover['files_to_remove'].append(filePath)
            self.cover['downloader'].start(url, filePath, downloaderParams)
            self.showSpinner()
        else:
            self.session.open(MessageBox, _("Downloading cannot be started.\n Downloader [%s] not working properly.\n Status[%s]") % (self.cover['downloader'].getName(), reason.strip()), type=MessageBox.TYPE_ERROR, timeout=10)

    def _getDownloadFilePath(self):
        if self.coverPath:
            return self.coverPath
        self.cover['files_to_remove'].append(self.cover['image_path'])
        return self.cover['image_path']

    def downloaderEnd(self, status):
        if None is not self.cover['downloader']:
            if DMHelper.STS.DOWNLOADED == status:
                filePath = self._getDownloadFilePath()
                if self.coverPath:
                    try:
                        os.replace(filePath + '.part', filePath)
                    except Exception:
                        printExc()
                # gzip / WebP / AVIF by content, not only a ".webp" url - see Cover.decodePreparedCover
                if -1 != self["cover"].decodePreparedCover(filePath, self.decodePictureEnd, ' '):
                    return
                self.showCoverError("decoding can not be started, %s" % DescribeImageFile(filePath))
            else:
                self.showCoverError("download problem sts[%r]%s" % (status, self._downloaderError()))
        self.hideSpinner()

    def decodePictureEnd(self, ret={}):
        if None is ret.get('Pixmap', None):
            fileName = ret.get('FileName', self._getDownloadFilePath())
            if self.coverError:
                self.showCoverError("placeholder can not be shown: %s" % fileName)
                self.hideSpinner()
                return
            # before the removal below: the log says what the file really is (html page, AVIF, empty ...)
            info = DescribeImageFile(fileName)
            if self.coverPath and fileName == self.coverPath:
                # a broken file in the cover cache would stay broken - the next INFO fetches it again
                try:
                    os.remove(fileName)
                except Exception:
                    printExc()
            self.showCoverError("can not be shown, %s" % info)
        else:
            self["cover"].updatePixmap(ret.get('Pixmap', None), ret.get('FileName', self._getDownloadFilePath()))
            self["cover"].show()
            if not self.coverError:
                # not the red X of a broken cover
                lcdSetInfo(self, picture=ret.get('FileName', self._getDownloadFilePath()))
        self.hideSpinner()

    def _downloaderError(self):
        # the tool's own error (e.g. wget "code[4] Network failure.") for the log line of the red X
        try:
            code, desc = self.cover['downloader'].getLastError()
            if code is not None:
                return " %s code[%r] %s" % (self.cover['downloader'].getName(), code, desc)
        except Exception:
            printExc()
        return ''

    def showCoverError(self, reason):
        # the item has a cover but it failed (dead link, broken file, a format this box can't show):
        # a red X in the cover area instead of an error box. No cover at all stays empty (loadCover).
        printDBG("IPTVArticleView cover %s - url[%s]" % (reason, IconLogName(self.cover['src'])))
        if self.coverError:
            return
        self.coverError = True
        self["cover"].decodeErrorCover(self.decodePictureEnd, ' ')

    def onEnd(self):
        if self.cover['downloader']:
            self.cover['downloader'].unsubscribeFor_Finish(self.downloaderEnd)
            downloader = self.cover['downloader']
            self.cover['downloader'] = None
            downloader.terminate()

        for filePath in self.cover['files_to_remove']:
            if fileExists(filePath):
                try:
                    os.remove(filePath)
                except Exception:
                    printDBG('Problem with removing old buffering file')
    #################################################

    #######################################################################
    # SPINER
    #######################################################################
    def loadSpinner(self):
        try:
            if "spinner" in self:
                self["spinner"].setPixmap(self.spinner["pixmap"][0])
                for idx in range(4):
                    spinnerName = 'spinner_%d' % (idx + 1)
                    self[spinnerName].setPixmap(self.spinner["pixmap"][1])
        except Exception:
            printExc()

    def showSpinner(self):
        if None is not self.spinner["timer"]:
            self._setSpinnerVisibility(True)
            self.spinner["timer"].start(self.spinner["timer_interval"], True)

    def hideSpinner(self):
        self._setSpinnerVisibility(False)

    def _setSpinnerVisibility(self, visible=True):
        self.spinner["enabled"] = visible
        try:
            if "spinner" in self:
                for idx in range(5):
                    spinnerName = "spinner"
                    if idx:
                        spinnerName += '_%d' % idx
                    self[spinnerName].visible = visible
        except Exception:
            printExc()

    def updateSpinner(self):
        try:
            if self.spinner["enabled"]:
                if "spinner" in self:
                    x, y = self["spinner"].getPosition()
                    x += self["spinner"].getWidth()
                    if x > self["spinner_4"].getPosition()[0]:
                        x = self["spinner_1"].getPosition()[0]
                    self["spinner"].setPosition(x, y)
                if None is not self.spinner["timer"]:
                    self.spinner["timer"].start(self.spinner["timer_interval"], True)
                    return
            self.hideSpinner()
        except Exception:
            printExc()
    #######################################################################

    #######################################################################
    # RICH DESC HANDLING
    #######################################################################
    def setText(self):

        LC = 0x0066ccff
        TC = 0x00ffffff

        info = []
        if 'custom_items_list' in self.artItem.richDescParams:
            for item in self.artItem.richDescParams['custom_items_list']:
                if item and isinstance(item, tuple) and len(item) == 2:
                    itemText = str(item[1]).replace("|", " ")
                    info.append(r"\c%08x%s|\c%08x%s" % (LC, item[0], TC, itemText))
        else:
            for item in ArticleContent.RICH_DESC_PARAMS:
                if item in self.artItem.richDescParams:
                    label = _(ArticleContent.RICH_DESC_LABELS[item])
                    itemText = str(self.artItem.richDescParams[item]).replace("|", " ")
                    info.append(r"\c%08x%s|\c%08x%s" % (LC, label, TC, itemText))

        text = "\n".join(info) + "\n\n" + r"\c%08x%s" % (TC, self.artItem.text.replace("[/br]", "\n").replace("|", "\n"))
        self["text"].setText(text)

    #######################################################################

    def key_back(self):
        self.close()

    def key_trailer(self):
        self.close('trailer')

    def key_up(self):
        self["text"].pageUp()

    def key_down(self):
        self["text"].pageDown()
