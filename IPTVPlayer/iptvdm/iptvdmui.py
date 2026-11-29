# -*- coding: utf-8 -*-
# Last Modified: 13.11.2026 - Play with exteplayer3/gstplayer passes the film's sidecar .jpg as cover to the player.
# 31.10.2026 - colour LCD: the running download, otherwise the marked row of the list.
# 12.10.2026 - the subtitles saved with a download (name.de.srt) are removed / renamed with it.
# 11.10.2026 - OK plays at once with the default player, MENU holds every action of the row plus "Select" /
#   "Select all"; marked items are removed in one go.
# 10.10.2026 - batch download items: "Loading" while their links are looked up, the reason of an ERROR in the info line.
# 03.10.2026 - Archive no longer lists .jpg/.txt sidecars as extra copies of their video; LRM prefix for RTL file names in the list.
# 2026-07-26 - Updated to resolve renamed video files (.mp4 -> .mkv and similar) for play/remove actions, extend archive video detection, ignore non-subtitle sidecar text files,  and delete related sidecar files with immediate list refresh on remove. - Kamikaze24
#
#  IPTV download manager UI
#
#  $Id$
#
#
###################################################
# LOCAL import
###################################################
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc, eConnectCallback, GetIconDir, GetNice, formatBytes, E2PrioFix, findT9JumpIndex
from Plugins.Extensions.IPTVPlayer.components.iptvplayer import IPTVStandardMoviePlayer, IPTVMiniMoviePlayer
from Plugins.Extensions.IPTVPlayer.components.iptvextmovieplayer import IPTVExtMoviePlayer
from Plugins.Extensions.IPTVPlayer.components.iptvlcd import addLcdSources, colorSummaryIfWanted, lcdSetTitle
from Plugins.Extensions.IPTVPlayer.components.iconmenager import FindCachedIcon
from Plugins.Extensions.IPTVPlayer.components.iptvconfigmenu import GetMoviePlayer
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _

from Plugins.Extensions.IPTVPlayer.components.e2ivkselector import GetVirtualKeyboard

from Plugins.Extensions.IPTVPlayer.iptvdm.iptvdh import DMHelper, DMItemBase
from Plugins.Extensions.IPTVPlayer.components import skinchrome
from Plugins.Extensions.IPTVPlayer.components.iptvchoicebox import IPTVChoiceBoxWidget, IPTVChoiceBoxItem, openChoiceBox
from Plugins.Extensions.IPTVPlayer.components.iptvlist import IPTVDMActionChoiceBoxList, IPTVPlayerSelectOptionChoiceBoxList
###################################################
from Plugins.Extensions.IPTVPlayer.p2p3.manipulateStrings import ensure_str
from Plugins.Extensions.IPTVPlayer.iptvdm.downloaderhelpers import shellQuote, subtitleSidecarFiles
###################################################
# FOREIGN import
###################################################
from Screens.Screen import Screen
from enigma import eTimer, eConsoleAppContainer
from Tools.NumericalTextInput import NumericalTextInput
from Components.config import config
from Components.ActionMap import ActionMap
from Components.Label import Label
from Components.Pixmap import Pixmap
from Components.Sources.List import List
from Components.Sources.StaticText import StaticText
from Tools.LoadPixmap import LoadPixmap

from datetime import timedelta
from Screens.MessageBox import MessageBox
from os import path as os_path, remove as os_remove, rename as os_rename
from glob import glob
try:
    from glob import escape as glob_escape
except ImportError:  # Python 2.7 has no glob.escape
    import re as _re

    def glob_escape(pathname):
        drive, path = os_path.splitdrive(pathname)
        return drive + _re.sub(r'([*?[])', r'[\1]', path)
###################################################

#########################################################
#                    GLOBALS
#########################################################
gIPTVDM_listChanged = False

# U+200E LEFT-TO-RIGHT MARK (utf-8 bytes on py2, where list texts are utf-8 str)
LRM = u"\u200e" if isinstance("", type(u"")) else "\xe2\x80\x8e"


def ltrDisplayText(text):
    # Display only (never the real file name): a name starting with an RTL
    # character (e.g. "<arabic title>.mp4") makes enigma2's bidi pick an RTL
    # paragraph direction and shows it as "mp4.<arabic title>". A leading LRM
    # forces LTR paragraph direction; the Arabic run itself still renders RTL.
    text = ensure_str(text)
    return (LRM + text) if text else text


class IPTVDMWidget(Screen):

    # also the audio downloads: .mp3 (the download manager's default for audio items), .aac (radio HLS)
    VIDEO_FILE_EXTENSIONS = ('.flv', '.mp4', '.mkv', '.avi', '.mov', '.ts', '.m2ts', '.wmv', '.mpeg', '.mpg', '.m4v', '.webm', '.mp3', '.aac')
    ICONS_FILESNAMES = {DMHelper.STS.WAITING: 'iconwait1.png',
                        DMHelper.STS.DOWNLOADING: 'iconwait2.png',
                        DMHelper.STS.DOWNLOADED: 'icondone.png',
                        DMHelper.STS.INTERRUPTED: 'iconerror.png',
                        DMHelper.STS.ERROR: 'iconwarning.png',
                        DMHelper.STS.RESOLVING: 'iconwait2.png',
                        }

    # Header/footer use skinchrome.build_header_auto()/build_footer_auto() -
    # this screen already declares `resolution="1280,720"` and uses plain
    # HD-reference pixel values throughout, exactly the shape those are
    # for (no fixed-pixel grid content fighting the auto-scale, unlike
    # PlayerSelectorWidget). The status cluster in the header's top-right
    # corner - DownloadManagerItem.png + "titel" ("Manager status:") +
    # "titelStateIcon" (running/stopped) + "titelState" (STARTED/STOPPED) -
    # sits at zPosition="2"/"3" so it paints above the header's own
    # much-wider Title label background. Icons are 26px and the text is
    # Regular;20 to line up with the header's own Title font, same
    # convention as iptvplayerwidget.py/iptvfavouriteswidgets.py/
    # playerselector.py's own headers.
    def __prepareSkin(self):
        iconBase = skinchrome.getIconBase()
        genIconDir = GetIconDir()
        # MiniTV: the whole screen, the TV picture with the clock top right, the list narrower and
        # taller (its title/status columns follow the list width), the manager status stays top right
        miniTv = skinchrome.miniTvAutoLayout(iconBase)
        if miniTv:
            position, width, height = miniTv['position'], miniTv['width'], miniTv['height']
            listW, miniTvXML = miniTv['contentRight'] - 10, miniTv['xml']
        else:
            position, width, height, listW, miniTvXML = "center,center", 1180, 696, 1160, ""
        dx = width - 1180
        # whole rows only (itemHeight 56): 560 at the normal height, no half row at the bottom with MiniTV
        listH = (height - 136) // 56 * 56
        return """
        <screen name="IPTVDMWidget" position="%s" title="%s" size="%d,%d" resolution="1280,720" flags="wfNoBorder">
            %s
            %s
            <ePixmap pixmap="%sDownloadManagerItem.png" position="%d,17" size="26,26" scale="1" alphatest="blend" transparent="1" zPosition="3" />
            <widget name="titel" position="%d,10" size="175,40" foregroundColor="white" backgroundColor="black" borderWidth="1" borderColor="black" transparent="1" zPosition="2" font="Regular;20" halign="left" valign="center" />
            <widget name="titelStateIcon" position="%d,17" size="26,26" scale="1" alphatest="blend" transparent="1" zPosition="3" />
            <widget name="titelState" position="%d,10" size="90,40" foregroundColor="white" backgroundColor="black" borderWidth="1" borderColor="black" transparent="1" zPosition="2" font="Regular;20" halign="left" valign="center" />
            <widget source="downloadlist" render="Listbox" position="10,66" zPosition="2" size="%d,%d" scrollbarMode="showOnDemand" scrollbarSliderBorderWidth="1" scrollbarForegroundColor="#1b5a91" scrollbarBorderColor="#00b6b6b6" transparent="1" foregroundColor="white" backgroundColor="black" foregroundColorSelected="white" backgroundColorSelected="#1b5a91" enableWrapAround="1">
                <convert type="TemplatedMultiContent">
                {"template": [
                    MultiContentEntryPixmapAlphaBlend(pos = (10, 10), size = (42, 42), flags = BT_SCALE, png = 0),  # Flag.
                    MultiContentEntryPixmapAlphaBlend(pos = (10, 10), size = (42, 42), flags = BT_SCALE, png = 5),  # selection mark
                    MultiContentEntryText(pos = (80, 0), size = (%d, 32), font = 0, flags = RT_HALIGN_LEFT | RT_VALIGN_CENTER, text = 1),  # title
                    MultiContentEntryText(pos = (80, 32), size = (500, 26), font = 1, color=0xa4c400,color_sel=0xffaf17, flags = RT_HALIGN_LEFT | RT_VALIGN_CENTER, text = 3),  # size
                    MultiContentEntryText(pos = (%d, 32), size = (300, 26), font = 1, color=0x7e93ae,color_sel=0x19f4eb, flags = RT_HALIGN_RIGHT | RT_VALIGN_CENTER, text = 4),  # status
                    ],
                    "fonts": [gFont("Regular",22), gFont("Regular",18)],
                    "itemHeight": 56
                }
                </convert>
             </widget>
            %s
        </screen>""" % (
            position, _("%s download manager") % "E2iPlayer", width, height,
            skinchrome.build_header_auto(iconBase=iconBase),
            miniTvXML,
            genIconDir, 817 + dx, 851 + dx, 1036 + dx, 1070 + dx,
            listW, listH,
            listW - 20, listW - 340,
            # GREEN (Stop/Start) and YELLOW (Archive/Downloads) are each
            # one alternating toggle - see green_pressed()/yellow_pressed()
            # below. RED toggles reordering mode for the waiting queue
            # (see red_pressed()), BLUE opens the free-text "Find item"
            # jump for the Archive list (see blue_pressed()) - both
            # blanked out via their own key_red/key_blue
            # ConditionalShowHide whenever they don't apply.
            # MENU: every action of the row and the selection functions (see menu_pressed())
            skinchrome.build_footer_auto(height, iconBase=iconBase, keys=('red', 'green', 'yellow', 'blue'), showMenu=True, showNav=False),
        )

    def __init__(self, session, downloadmanager):
        self.session = session
        self.skin = self.__prepareSkin()
        Screen.__init__(self, session, mandatoryWidgets=["downloadlist"])
        self.skinName = skinchrome.forceInternalSkinName(["IPTVDMScreen", "IPTVDMWidget"])

        self.currentService = self.session.nav.getCurrentlyPlayingServiceReference()
        self.session.nav.event.append(self.__event)

        # key_green's real initial text comes from setManagerStatus() below
        # (reads self.DM.isRunning()); key_yellow starts as "Archive" -
        # self.localMode always starts False, matching _updateYellowLabel()'s
        # own condition, see green_pressed()/yellow_pressed() for the toggle.
        self["key_green"] = StaticText(_("Start"))
        self["key_yellow"] = StaticText(_("Archive"))
        # key_red text is set by _updateRedLabel() - blank until the skin
        # decides (ConditionalShowHide) whether to show the slot at all.
        # localMode/reorderingMode/duringMoving have to exist before the
        # first setManagerStatus() call a few lines down (it calls
        # _updateRedLabel(), which reads them) - moved up from their old
        # spot further below in __init__ for that reason.
        self["key_red"] = StaticText("")
        # key_blue text is set by _updateBlueLabel() - "Find item" jump
        # over whichever list is on screen (downloads or Archive), same
        # ConditionalShowHide-blanks-itself convention as key_red.
        self["key_blue"] = StaticText("")
        # the footer's MENU icon is shown while key_menu is not empty (skinchrome.build_footer, conditional="key_menu");
        # the text itself is not displayed
        self["key_menu"] = StaticText("MENU")
        self.localMode = False
        self.IDS_ENABLE_REORDERING = _("Enable reordering")
        self.IDS_DISABLE_REORDERING = _("Disable reordering")
        self.reorderingMode = False
        self.duringMoving = False
        self.movingDownloadIdx = None
        # selection mode (MENU): OK marks / unmarks a row, MENU removes the marked ones. Marks are kept by file
        # name - the download list is rebuilt from the manager every time it changes
        self.selectMode = False
        self.markedFiles = set()

        self["downloadlist"] = List()
        # self["list"] = IPTVDownloadManagerList()
        # self["list"].connectSelChanged(self.onSelectionChanged)
        # T9 letter-jump over whichever list is on screen - same
        # config.plugins.iptvplayer.enableT9MainList global switch and
        # findT9JumpIndex() helper the host content lists/favourites/
        # search history already use, see keyNumberJump().
        self.t9Input = NumericalTextInput()
        actionsDict = {
            "ok": self.ok_pressed,
            "back": self.back_pressed,
            "green": self.green_pressed,
            "yellow": self.yellow_pressed,
            "red": self.red_pressed,
            "blue": self.blue_pressed,
            "up": self.up_pressed,
            "down": self.down_pressed,
        }
        for digit in '123456789':
            actionsDict[digit] = self.makeNumberJump(digit)
        self["actions"] = ActionMap(["WizardActions", "DirectionActions", "ColorActions", "NumberActions"],
        actionsDict, -1)
        # MENU lives in IPTVPlayerListActions (this plugin's keymap.xml), like in the favourites
        self["menuActions"] = ActionMap(["IPTVPlayerListActions"], {"menu": self.menu_pressed}, -1)

        self["titel"] = Label()
        self["titelState"] = Label()
        self["titelStateIcon"] = Pixmap()
        # the colour LCD, same screen as the player: position in the list | percent | speed, size or state, see updateLcd()
        addLcdSources(self, _("E2iPlayer downloader"))
        self.lcdLastState = None
        self.lcdCoverKey = None
        # the running/stopped icon next to the status word - kept as pixmaps
        # so setManagerStatus() can swap it without a skin reload
        self._statePIX = {}
        for state, pixFile in (('active', 'DownloadsActiveItem.png'), ('inactive', 'DownloadsInactiveItem.png')):
            try:
                self._statePIX[state] = LoadPixmap(cached=True, path=GetIconDir(pixFile))
            except Exception:
                printExc()
        # instance only exists after the skin is applied
        self.onLayoutFinish.append(self.setManagerStatus)

        self.dictPIX = {}
        for key in self.ICONS_FILESNAMES.keys():
            try:
                pixFile = self.ICONS_FILESNAMES.get(key, None)
                if pixFile:
                    self.dictPIX[key] = LoadPixmap(cached=True, path=GetIconDir(pixFile))
            except Exception:
                printExc()
        # the tick drawn over the status icon of a marked row (the main list's selection mark)
        try:
            self.selectMarkPIX = LoadPixmap(cached=True, path=GetIconDir('CheckBadge.png'))
        except Exception:
            printExc()
            self.selectMarkPIX = None

        self.DM = downloadmanager
        self.DM.connectListChanged(self.onListChanged)
        self.DM.setUpdateProgress(True)
        self.setManagerStatus()

        self.started = 0
        global gIPTVDM_listChanged
        gIPTVDM_listChanged = True

        self.onClose.append(self.__onClose)
        self.onShow.append(self.onStart)

        # main Timer to refresh liar
        self.mainTimer = eTimer()
        self.mainTimer_conn = eConnectCallback(self.mainTimer.timeout, self.reloadList)
        # every 500ms Proxy Queue will be checked
        self.mainTimer.start(500)

        self.localFiles = []
        self.tmpList = []
        self.tmpSeen = set()
        self.tmpDMPaths = {}
        self.tmpData = ''
        self.console = eConsoleAppContainer()
        self.console_appClosed_conn = eConnectCallback(self.console.appClosed, self.refreshFinished)
        self.console_stderrAvail_conn = eConnectCallback(self.console.stderrAvail, self.refreshNewData)
        self.underRefreshing = False

        self.iptvclosing = False
        self.currList = []

    # end def __init__(self, session):

    def refreshFinished(self, code):
        printDBG("IPTVDMWidget.refreshFinished")
        if self.iptvclosing:
            return
        self.localFiles = []
        self.tmpList.sort(key=lambda x: x.fileName.lower())
        self.localFiles = self.tmpList
        self.tmpList = []
        self.tmpSeen = set()
        self.tmpDMPaths = {}
        self.tmpData = ''
        self.underRefreshing = False
        self.reloadList(True)

    def refreshNewData(self, data):
        printDBG("IPTVDMWidget.refreshNewData")
        if self.iptvclosing:
            return
        self.tmpData += ensure_str(data)
        newFiles = self.tmpData.split('\n')
        if not self.tmpData.endswith('\n'):
            self.tmpData = newFiles[-1]
            del newFiles[-1]
        else:
            self.tmpData = ''

        # existing paths of the DM items, resolved once per scan (the
        # _getExistingFilePath() stat/glob used to run per file x DM item);
        # the set is rebuilt per chunk since currList may change mid-scan
        dmPaths = set()
        for item2 in self.currList:
            try:
                dmPaths.add(self.tmpDMPaths[item2.fileName])
            except KeyError:
                item2FileName = self._getExistingFilePath(item2.fileName)
                self.tmpDMPaths[item2.fileName] = item2FileName
                dmPaths.add(item2FileName)

        for item in newFiles:
            params = item.split('//')
            if 4 > len(params):
                continue
            if item.startswith('.'):
                continue  # do not list hidden items

            fileName = self._getArchiveFilePath(params[0])
            if not fileName:
                continue

            if fileName in dmPaths:
                continue
            # never list the same file twice in one scan
            if fileName in self.tmpSeen:
                continue
            self.tmpSeen.add(fileName)

            listItem = DMItemBase(url=fileName, fileName=fileName)
            try:
                listItem.downloadedSize = os_path.getsize(fileName)
            except Exception:
                listItem.downloadedSize = 0
            listItem.status = DMHelper.STS.DOWNLOADED
            listItem.downloadIdx = -1
            self.tmpList.append(listItem)

    def _getArchiveFilePath(self, fileName):
        # Only real video files become Archive entries. This used to map any
        # non-video name onto a video with the same base name (baseName +
        # VIDEO_FILE_EXTENSIONS), so the poster/description sidecars
        # "x.jpg"/"x.txt" written next to every download were each turned
        # into a second/third "x.mp4" row - the video itself is listed by
        # lsdir anyway, so that substitution could only ever add duplicates.
        fileName = ensure_str(fileName).strip()
        if fileName.startswith('.'):
            return None

        fullPath = os_path.join(config.plugins.iptvplayer.DownloadsDir.value, fileName)
        if self._isVideoFile(fullPath):
            return fullPath
        return None

    def _isVideoFile(self, fileName):
        return os_path.isfile(fileName) and os_path.splitext(fileName)[1].lower() in self.VIDEO_FILE_EXTENSIONS

    def _getPossibleVideoFiles(self, baseName):
        candidates = []
        for ext in self.VIDEO_FILE_EXTENSIONS:
            candidates.append(baseName + ext)
        return candidates

    def _removeRelatedFiles(self, fileName):
        removed = False
        fileName = ensure_str(fileName)
        baseName = os_path.splitext(fileName)[0]
        # only this item's own file and its sidecars - never another video
        # with the same base name (deleting "x.mp4" must keep an unrelated "x.mkv")
        candidates = [fileName]
        for ext in ['.txt', '.jpg', '.jpeg']:
            candidate = baseName + ext
            if candidate not in candidates:
                candidates.append(candidate)

        # FFMPEGDownloader's kept-for-debug ".iptv.cmd" file (see
        # KeepDebugArtifact()) is named "<the path ffmpeg was originally
        # asked to write>.iptv.cmd" - not baseName + a fixed extension like
        # the sidecars above, and the download may since have been renamed
        # to its real container extension (_fixFileExtension()), so the
        # exact original name isn't recoverable from fileName alone. Glob
        # for it instead - baseName is stable across that rename. Escaped
        # since movie titles routinely contain [, ], ? etc., which glob
        # would otherwise interpret as pattern metacharacters.
        # and the temp file of a subtitle mux cut off by a crash or a reboot
        for candidate in glob(glob_escape(baseName) + '.*.iptv.cmd') + glob(glob_escape(baseName) + '.iptv.remux.tmp.*'):
            if candidate not in candidates:
                candidates.append(candidate)
        # the subtitles saved with the download (name.srt, name.de.srt ...)
        for candidate in subtitleSidecarFiles(baseName):
            if candidate not in candidates:
                candidates.append(candidate)

        for candidate in candidates:
            try:
                if os_path.exists(candidate):
                    os_remove(candidate)
                    removed = True
                    printDBG('IPTVDMWidget._removeRelatedFiles removed [%s]' % candidate)
            except Exception:
                printExc()
        return removed

    def _renameRelatedSidecarFiles(self, oldFileName, newFileName):
        oldBase = os_path.splitext(oldFileName)[0]
        newBase = os_path.splitext(newFileName)[0]
        if oldBase == newBase:
            return
        # the subtitles keep their language part: name.de.srt -> new name.de.srt
        renames = [(oldBase + ext, newBase + ext) for ext in ['.txt', '.jpg', '.jpeg']]
        oldName = os_path.basename(oldBase)
        renames.extend((path, newBase + os_path.basename(path)[len(oldName):]) for path in subtitleSidecarFiles(oldBase))
        for oldSidecar, newSidecar in renames:
            try:
                if not os_path.isfile(oldSidecar):
                    continue
                if os_path.isfile(newSidecar) or os_path.islink(newSidecar):
                    printDBG('IPTVDMWidget._renameRelatedSidecarFiles skip, target exists [%s]' % newSidecar)
                    continue
                os_rename(oldSidecar, newSidecar)
                printDBG('IPTVDMWidget._renameRelatedSidecarFiles renamed [%s] -> [%s]' % (oldSidecar, newSidecar))
            except Exception:
                printExc()

    def _getExistingFilePath(self, fileName):
        fileName = ensure_str(fileName).replace('//', '/')
        if self._isVideoFile(fileName):
            return fileName

        baseName, ext = os_path.splitext(fileName)
        if ext.lower() in self.VIDEO_FILE_EXTENSIONS:
            for candidate in self._getPossibleVideoFiles(baseName):
                if os_path.exists(candidate):
                    printDBG("IPTVDMWidget._getExistingFilePath substitute [%s] -> [%s]" % (fileName, candidate))
                    return candidate

        try:
            matches = glob(glob_escape(baseName) + '.*')
            for candidate in matches:
                if self._isVideoFile(candidate):
                    printDBG("IPTVDMWidget._getExistingFilePath glob substitute [%s] -> [%s]" % (fileName, candidate))
                    return candidate
        except Exception:
            printExc()
        return fileName

    def leaveMoviePlayer(self, answer=None, position=None, *args, **kwargs):
        self.DM.setUpdateProgress(True)
        self.session.nav.playService(self.currentService)
        return

    def setManagerStatus(self):
        self["titel"].setText(_("Manager status:"))
        # key_green's label mirrors the same isRunning() check this
        # already makes for the title - describes the action pressing it
        # performs, same "what will happen" convention as e.g.
        # ConfigHostsMenu's reordering toggle.
        running = self.DM.isRunning()
        self["titelState"].setText(_("STARTED") if running else _("STOPPED"))
        self["key_green"].setText(_("Stop") if running else _("Start"))
        try:
            pix = self._statePIX.get('active' if running else 'inactive')
            if pix is not None and self["titelStateIcon"].instance is not None:
                self["titelStateIcon"].instance.setPixmap(pix)
        except Exception:
            printExc()
        self._updateRedLabel()

    def _updateRedLabel(self):
        # reordering the waiting queue only makes sense while the DM is
        # inactive (running -> processDQ() is constantly popping items off
        # the front of the same queue, out from under any reorder in
        # progress) and while looking at the real download list (not the
        # Archive - status there is never WAITING, nothing to reorder).
        if self.localMode or self.DM.isRunning():
            self["key_red"].setText("")
        else:
            self["key_red"].setText(self.IDS_DISABLE_REORDERING if self.reorderingMode else self.IDS_ENABLE_REORDERING)

    def _activeList(self):
        # same list getSelItem()/_moveOrNavigate() pick between: the
        # Archive's self.localFiles, or the live self.currList otherwise.
        return self.localFiles if self.localMode else self.currList

    @staticmethod
    def _displayName(item):
        # the same "just the file's own name" text buildEntry() shows as
        # the row title - what Find item/T9 jump match/sort against.
        try:
            return item.fileName.split('/')[-1]
        except Exception:
            return ''

    def _updateBlueLabel(self):
        # free-text jump, same idea as E2iPlayerWidget's own "Find item"
        # (host content lists) - works over whichever list is on screen,
        # live downloads or the Archive.
        if len(self._activeList()) > 1:
            self["key_blue"].setText(_("Find item"))
        else:
            self["key_blue"].setText("")

    def blue_pressed(self):
        if self.iptvclosing or len(self._activeList()) <= 1:
            return
        caps = {}
        virtualKeyboard = GetVirtualKeyboard(caps)
        if caps.get('has_additional_params'):
            self.session.openWithCallback(self._findEntryCallback, virtualKeyboard, title=_("Find item"), text='', additionalParams={'is_search': True})
        else:
            self.session.openWithCallback(self._findEntryCallback, virtualKeyboard, title=_("Find item"), text='')

    def _findEntryCallback(self, text=None):
        if not text:
            return
        query = text.strip().lower()
        if not query:
            return
        matches = []
        for idx, item in enumerate(self._activeList()):
            name = self._displayName(item)
            if query in name.lower():
                matches.append((name, idx))
        if not matches:
            self.session.open(MessageBox, _("No matching entries found."), type=MessageBox.TYPE_INFO, timeout=5)
            return
        if len(matches) == 1:
            self["downloadlist"].setCurrentIndex(matches[0][1])
            return
        choiceItems = [IPTVChoiceBoxItem(name=ltrDisplayText(name), privateData=idx) for name, idx in matches]
        height = self._getActionListHeight(len(choiceItems))
        openChoiceBox(self.session, {'width': 600, 'height': height, 'current_idx': 0, 'title': _("Matching entries"), 'options': choiceItems, 'list_class': IPTVPlayerSelectOptionChoiceBoxList, 'chrome': True}, self._findEntryResultCallback)

    def _findEntryResultCallback(self, ret):
        if ret is None:
            return
        try:
            idx = ret.privateData
            if isinstance(idx, int) and 0 <= idx < len(self._activeList()):
                self["downloadlist"].setCurrentIndex(idx)
        except Exception:
            printExc()

    def makeNumberJump(self, digit):
        return lambda: self.keyNumberJump(digit)

    def keyNumberJump(self, digit):
        # same config.plugins.iptvplayer.enableT9MainList global switch +
        # findT9JumpIndex() helper as every other list in this app (host
        # content lists, favourites, search history) - see
        # searchhistoryeditor.py's own keyNumberJump() for the closest
        # precedent (a plain list with no other use for digit keys,
        # same as here). Skipped while carrying a reorder pickup, same
        # reasoning as that screen's manualReorderMode guard - jumping
        # the selection out from under a picked-up item would be
        # confusing at best.
        if self.iptvclosing or self.duringMoving or not config.plugins.iptvplayer.enableT9MainList.value:
            return
        activeList = self._activeList()
        if not activeList:
            return
        letter = self.t9Input.getKey(int(digit))
        if not letter:
            return
        try:
            currentIdx = self.getSelIndex()
            idx = findT9JumpIndex(len(activeList), currentIdx, letter, lambda i: self._displayName(activeList[i]))
            if idx >= 0:
                self["downloadlist"].setCurrentIndex(idx)
        except Exception:
            printExc()

    def _exitReorderingMode(self):
        self.duringMoving = False
        self.movingDownloadIdx = None
        self.reorderingMode = False
        self._updateRedLabel()

    def red_pressed(self):
        if self.iptvclosing or self.localMode or self.DM.isRunning():
            return
        if self.reorderingMode:
            self._exitReorderingMode()
        else:
            self._endSelectMode()  # OK picks a row up for moving now, it does not mark it
            self.reorderingMode = True
            self._updateRedLabel()

    def _reorderingStillValid(self):
        # red_pressed()/yellow_pressed()/green_pressed() only catch the DM
        # starting or the view switching to Archive when *this screen*
        # triggers it. IPTVDMApi.addBufferItem() (a buffered playback
        # being kept) calls runWorkThread() on its own, completely
        # independent of this screen and its green button - so a reorder
        # left mid-carry has to be re-validated right before it actually
        # touches queueDQ, not just when it started.
        if self.localMode or self.DM.isRunning():
            self._exitReorderingMode()
            return False
        return True

    def _toggleReorderPickup(self, item):
        if not self._reorderingStillValid():
            return
        if self.duringMoving:
            self.duringMoving = False
            self.movingDownloadIdx = None
            self.reloadList(True)
        elif item.status == DMHelper.STS.WAITING:
            self.duringMoving = True
            self.movingDownloadIdx = item.downloadIdx
            self.reloadList(True)

    def up_pressed(self):
        self._moveOrNavigate(True)

    def down_pressed(self):
        self._moveOrNavigate(False)

    def _moveOrNavigate(self, moveUp):
        # Components.Sources.List (self["downloadlist"]'s actual class -
        # not a custom widget like the favourites/PlayerSelector lists,
        # which is what made an eListbox instance.moveSelection() call
        # look safe here, but it isn't: this source has no .instance at
        # all) only exposes index-based navigation, so both plain
        # browsing and carrying are done as index arithmetic instead of
        # touching eListbox directly. Uses the same list getSelItem()
        # does (self.localFiles in the Archive view, self.currList
        # otherwise) - duringMoving can only ever be True outside the
        # Archive (see red_pressed()/yellow_pressed()/
        # _reorderingStillValid()), so the carry branch below only ever
        # runs against self.currList regardless of which one this holds.
        activeList = self.localFiles if self.localMode else self.currList
        count = len(activeList)
        if count <= 0:
            return
        curIndex = self.getSelIndex()
        if curIndex < 0:
            curIndex = 0
        if not self.duringMoving:
            # plain browsing - same wraparound the skin's own
            # enableWrapAround would give a native listbox
            newIndex = (curIndex - 1) % count if moveUp else (curIndex + 1) % count
            self["downloadlist"].setCurrentIndex(newIndex)
            return
        if not self._reorderingStillValid():
            return
        newIndex = curIndex - 1 if moveUp else curIndex + 1
        # no wraparound while carrying, and the target must still be a
        # WAITING item - the waiting (queueDQ) items are always the front
        # of the list while the DM is inactive, so stepping past either
        # end of that segment (or the whole list) means there's nowhere
        # valid to carry the item to.
        if newIndex < 0 or newIndex >= count or activeList[newIndex].status != DMHelper.STS.WAITING:
            return
        downloadIdx = activeList[curIndex].downloadIdx
        if self.DM.moveQueueDQItem(downloadIdx, newIndex):
            self.reloadList(True)
            self["downloadlist"].setCurrentIndex(newIndex)

    def onListChanged(self):
        global gIPTVDM_listChanged
        gIPTVDM_listChanged = True
        return

    def __del__(self):
        printDBG("IPTVDMWidget.__del__ ---------------------------------------")

    def __onClose(self):
        # unsubscribe callback functions and break cycles references
        self.iptvclosing = True
        if None is not self.console:
            self.console_appClosed_conn = None
            self.console_stderrAvail_conn = None
            self.console_stdoutAvail_conn = None
            self.console.sendCtrlC()
            self.console = None
        self.DM.disconnectListChanged(self.onListChanged)
        self.DM.setUpdateProgress(False)
        self.DM = None
        try:
            self.mainTimer_conn = None
            self.mainTimer.stop()
            self.mainTimer = None
        except Exception:
            printExc()
        try:
            self.currentService = None
            self.session.nav.event.remove(self.__event)
            # self["list"].disconnectSelChanged(self.onSelectionChanged)

            self.onClose.remove(self.__onClose)
            self.onShow.remove(self.onStart)
        except Exception:
            printExc()

    def green_pressed(self):
        if self.DM.isRunning():
            self.DM.stopWorkThread()
        else:
            # about to start downloading - reordering the waiting queue
            # while it's actively being drained no longer makes sense
            self._exitReorderingMode()
            self.DM.runWorkThread()
        self.setManagerStatus()
        return

    def _updateYellowLabel(self):
        self["key_yellow"].setText(_("Downloads") if self.localMode else _("Archive"))

    def yellow_pressed(self):
        # YELLOW (Archive, switch into local/archive browsing) + BLUE
        # (Downloads, switch back) merged into one alternating toggle on
        # YELLOW. Label shows exactly the target view's name, picked at
        # runtime instead of being two separate fixed labels. RED
        # (reordering) only applies outside the Archive, BLUE (Find item)
        # only inside it - see _updateRedLabel()/_updateBlueLabel().
        if self.iptvclosing:
            return
        # the marks belong to the list that is left
        self._endSelectMode()
        if not self.localMode:
            if not self.underRefreshing:
                self.underRefreshing = True
                self.tmpList = []
                self.tmpSeen = set()
                self.tmpDMPaths = {}
                self.tmpData = ''
                cmd = '%s "%s" rl r' % ("/usr/bin/lsdir", shellQuote(config.plugins.iptvplayer.DownloadsDir.value))
                printDBG("cmd[%s]" % cmd)
                if hasattr(self.console, "setNice"):
                    self.console.setNice(GetNice() + 2)
                    self.console.execute(cmd)
                else:
                    self.console.execute(E2PrioFix(cmd))
            self.localMode = True
            # Archive has nothing WAITING to reorder
            self._exitReorderingMode()
        else:
            self.localMode = False
            self._updateRedLabel()
        self._updateYellowLabel()
        self.reloadList(True)
        return

    def onSelectionChanged(self):
        return

    def back_pressed(self):
        if self.selectMode:
            # EXIT leaves the selection mode first (the marks are dropped), like in the main list
            self._endSelectMode()
            return
        if self.console:
            self.console.sendCtrlC()
        self.close()
        return

    def ok_pressed(self):
        if self.iptvclosing:
            return

        if self.reorderingMode:
            item = self.getSelItem()
            if item is not None:
                self._toggleReorderPickup(item)
            return

        if self.selectMode:
            self._toggleSelectMark()
            return

        # OK plays at once with the default player; a row without a playable file (waiting, links being looked
        # up, failed before a download) opens the MENU actions instead
        item = self.getSelItem()
        if item is not None and any(opt[1] == 'play' for opt in self._itemActionOptions(item)):
            self.makeActionOnDownloadItem(IPTVChoiceBoxItem(name='', privateData=('play', GetMoviePlayer(True, False).value)))
        else:
            self.menu_pressed()

    def _itemActionOptions(self, item):
        # [(label, action[, player])] of a row - the actions of the MENU popup above the selection functions
        play = []
        play.append((_('Play with [%s] player') % GetMoviePlayer(True, False).getText(), 'play', GetMoviePlayer(True, False).value))
        play.append((_('Play with [%s] player') % GetMoviePlayer(True, True).getText(), 'play', GetMoviePlayer(True, True).value))
        if item is not None and item.downloaderName == 'dash' and not os_path.isfile(item.fileName):
            # the DASH downloader writes part files, the file to play exists only after they are put together
            play = []

        cont = ((_('Continue downloading'), 'continue'),)
        retry = ((_('Download again'), 'retry'),)
        stop = ((_('Stop downloading'), 'stop'),)
        remove = ((_('Remove file'), 'remove'),)
        delet = ((_('Remove item'), 'delet'),)
        move = ((_('Promote item'), 'move'),)
        rename = ((_('Rename file'), 'rename'),)  # add lululla 20250911

        options = []
        if item is not None:
            if self.localMode:
                options.extend(play)
                options.extend(remove)
                options.extend(rename)  # add lululla 20250911
            elif DMHelper.STS.DOWNLOADED == item.status:
                options.extend(play)
                options.extend(remove)
                options.extend(rename)  # add lululla 20250911
                options.extend(retry)
            elif DMHelper.STS.INTERRUPTED == item.status:
                options.extend(play)
                # wget/curl can resume a partial file; hlsdl only when the interrupted run left its
                # resume sidecar and the installed hlsdl knows -R, the DASH downloader when it left its
                # resume state. The other downloaders start over.
                if item.downloaderName in ('wget', 'curl') or self._canContinueHlsdl(item) or (item.downloaderName == 'dash' and DMHelper.hasDashResumeFile(item.fileName)):
                    options.extend(cont)
                options.extend(retry)
                options.extend(remove)
            elif DMHelper.STS.DOWNLOADING == item.status:
                options.extend(play)
                options.extend(stop)
            elif DMHelper.STS.WAITING == item.status:
                options.extend(move)
                options.extend(delet)
            elif DMHelper.STS.RESOLVING == item.status:
                # batch item whose links are looked up: give up the lookup
                options.extend(stop)
            elif DMHelper.STS.ERROR == item.status:
                options.extend(retry)
                if self.DM.hasNoFile(item):
                    # batch item that never got to a download: no file, only its title as a name -
                    # "Remove file" would look for any video of that name
                    options.extend(delet)
                else:
                    options.extend(remove)
        return options

    def _canContinueHlsdl(self, item):
        # an interrupted hlsdl download can be continued when its run left the resume sidecar and
        # the installed hlsdl still supports -R (otherwise "Download again" is the only way)
        try:
            return item.downloaderName == 'hlsdl m3u8' and DMHelper.hlsdlSupportsResume() and DMHelper.hasHlsdlResumeFile(item.fileName)
        except Exception:
            printExc()
            return False

    def _getActionListHeight(self, numItems):
        # same tier-aware height+cap formula as every other IPTVChoiceBoxWidget
        # caller in this codebase (e.g. configbase.py's _getSelectionListHeight()) -
        # floored at 2 since numItems=1 renders an unusably small list at
        # FHD/WQHD, smaller than a single real row.
        numItems = max(numItems, 2)
        itemH, scale = skinchrome.tierRowHeight(35, 40, 55)
        height = int(numItems * itemH / scale) + 176
        return min(height, 660)

    def makeActionOnDownloadItem(self, ret):
        # ret is an IPTVChoiceBoxItem - adapted back into the plain
        # (label, action, player) tuple shape the rest of this method
        # expects, instead of touching every ret[1]/ret[2] reference below
        # (this method doesn't read ret[0]/the label at all, so a
        # placeholder there is fine).
        if ret is not None:
            ret = (None, ret.privateData[0], ret.privateData[1])
        item = self.getSelItem()
        if None is not ret and None is not item:
            playFileName = self._getExistingFilePath(item.fileName)
            printDBG("makeActionOnDownloadItem " + ret[1] + (" for downloadIdx[%d]" % item.downloadIdx))
            if playFileName != item.fileName:
                printDBG("makeActionOnDownloadItem substitute fileName [%s] -> [%s]" % (item.fileName, playFileName))
            if ret[1] == "play":
                title = playFileName
                try:
                    title = os_path.basename(title)
                    title = os_path.splitext(title)[0]
                except Exception:
                    printExc()
                # when we watch we no need update sts
                self.DM.setUpdateProgress(False)
                player = ret[2]
                if "mini" == player:
                    self.session.openWithCallback(self.leaveMoviePlayer, IPTVMiniMoviePlayer, playFileName, title)
                elif player in ["exteplayer", "extgstplayer"]:
                    additionalParams = {}
                    # the film's sidecar .jpg for the LCD, the info panel and the audio screensaver of the player
                    cover = self._lcdCoverPath(item, playFileName)
                    if cover:
                        additionalParams['cover_path'] = cover
                    if playFileName.split('.')[-1] in ['mp3', 'm4a', 'ogg', 'wma', 'fla', 'wav', 'flac']:
                        additionalParams['show_iframe'] = config.plugins.iptvplayer.show_iframe.value
                        additionalParams['iframe_file_start'] = config.plugins.iptvplayer.iframe_file.value
                        additionalParams['iframe_file_end'] = config.plugins.iptvplayer.clear_iframe_file.value
                        additionalParams['iframe_continue'] = False

                    if "exteplayer" == player:
                        self.session.openWithCallback(self.leaveMoviePlayer, IPTVExtMoviePlayer, playFileName, title, None, 'eplayer', additionalParams)
                    else:
                        self.session.openWithCallback(self.leaveMoviePlayer, IPTVExtMoviePlayer, playFileName, title, None, 'gstplayer', additionalParams)
                else:
                    self.session.openWithCallback(self.leaveMoviePlayer, IPTVStandardMoviePlayer, playFileName, title)
            elif ret[1] == "rename":  # add lululla 20250911
                try:
                    path, fileName = os_path.split(item.fileName)
                    name, ext = os_path.splitext(fileName)
                    caps = {}
                    virtualKeyboard = GetVirtualKeyboard(caps)
                    self.session.openWithCallback(self.renameFileCallback, virtualKeyboard, title=_('Set file name'), text=name)

                except Exception as e:
                    printExc()
                    self.session.open(MessageBox, _("Error getting file name: %s") % str(e), type=MessageBox.TYPE_ERROR)
            elif self.localMode:
                if ret[1] == "remove":
                    self._removeArchiveItem(item)
                    self.reloadList(True)
            elif ret[1] == "continue":
                self.DM.continueDownloadItem(item.downloadIdx)
            elif ret[1] == "retry":
                self.DM.retryDownloadItem(item.downloadIdx)
            elif ret[1] == "stop":
                self.DM.stopDownloadItem(item.downloadIdx)
            elif ret[1] == "remove":
                self._removeFinishedItem(item)
            elif ret[1] == "delet":
                self.DM.deleteDownloadItem(item.downloadIdx)
            elif ret[1] == "move":
                self.DM.moveToTopDownloadItem(item.downloadIdx)

    def _removeArchiveItem(self, item):
        # "Remove file" in the Archive: exactly this video with its sidecars, and its row
        # (no _getExistingFilePath() here - its Title.<ext> substitute may be another video)
        try:
            self._removeRelatedFiles(item.fileName)
            for idx in range(len(self.localFiles)):
                if item.fileName == self.localFiles[idx].fileName:
                    del self.localFiles[idx]
                    break
        except Exception:
            printExc()

    def _removeFinishedItem(self, item):
        # "Remove file" of a downloaded / aborted / failed item: its files and its entry in the download list
        # (item.fileName is the real path - the DM re-reads it after a rename - so no substitute lookup)
        try:
            self._removeRelatedFiles(item.fileName)
        except Exception:
            printExc()
        self.DM.removeDownloadItem(item.downloadIdx)

    # selection mode (MENU): mark rows with OK, remove the marked ones in one go
    def _isMarkable(self, item):
        # a running download or a lookup can not be removed (stop it first)
        return self.localMode or item.status not in (DMHelper.STS.DOWNLOADING, DMHelper.STS.RESOLVING)

    def _getMarkedRows(self):
        # the marked rows still in the list, in its order
        return [item for item in self._activeList() if item.fileName in self.markedFiles]

    def _redrawMarks(self):
        idx = self.getSelIndex()
        self.reloadList(True)
        try:
            self["downloadlist"].setIndex(idx)
        except Exception:
            printExc()

    def _endSelectMode(self):
        if self.selectMode or self.markedFiles:
            self.selectMode = False
            self.markedFiles = set()
            self._redrawMarks()

    def _toggleSelectMark(self):
        idx = self.getSelIndex()
        item = self.getSelItem()
        if item is None or not self._isMarkable(item):
            return
        if item.fileName in self.markedFiles:
            self.markedFiles.discard(item.fileName)
        else:
            self.markedFiles.add(item.fileName)
        self._redrawMarks()
        # next row, so a run of items is marked with OK, OK, OK
        if -1 < idx < len(self._activeList()) - 1:
            self["downloadlist"].setIndex(idx + 1)

    SELECT_ACTIONS = ('SELECT_START', 'SELECT_ALL', 'SELECT_CLEAR', 'DELETE_MARKED')

    def menu_pressed(self):
        # every action in one popup: the selected row's actions (play with player A / B, continue, retry, stop,
        # remove, rename, promote) and below them the selection functions; privateData is (action, player) -
        # player only for the two "play" rows
        if self.iptvclosing or not self._activeList():
            return
        options = []
        if self.selectMode:
            numMarked = len(self._getMarkedRows())
            if numMarked:
                options.append((_("Remove marked items (%d)") % numMarked, "DELETE_MARKED"))
            options.append((_("Select all"), "SELECT_ALL"))
            options.append((_("Unselect all"), "SELECT_CLEAR"))
        else:
            options.extend(self._itemActionOptions(self.getSelItem()))
            options.append((_("Select"), "SELECT_START"))
            options.append((_("Select all"), "SELECT_ALL"))
        choiceItems = [IPTVChoiceBoxItem(name=opt[0], privateData=(opt[1], opt[2] if len(opt) > 2 else None)) for opt in options]
        # list_class=IPTVDMActionChoiceBoxList: an icon per row (components/iptvlist.py)
        openChoiceBox(self.session, {'width': 600, 'height': self._getActionListHeight(len(choiceItems)), 'current_idx': 0, 'title': _("Select action"), 'options': choiceItems, 'list_class': IPTVDMActionChoiceBoxList, 'chrome': True}, self._menuCallback)

    def _menuCallback(self, ret):
        privateData = getattr(ret, 'privateData', None)
        action = privateData[0] if isinstance(privateData, tuple) and privateData else None
        if action not in self.SELECT_ACTIONS:
            self.makeActionOnDownloadItem(ret)
        elif action == 'SELECT_START':
            if self.reorderingMode:
                self._exitReorderingMode()
            self.selectMode = True
            self.session.open(MessageBox, _("OK marks an item, MENU shows what can be done with the marked items."), type=MessageBox.TYPE_INFO, timeout=5)
        elif action == 'SELECT_ALL':
            if self.reorderingMode:
                self._exitReorderingMode()
            self.selectMode = True
            self.markedFiles = set(item.fileName for item in self._activeList() if self._isMarkable(item))
            self._redrawMarks()
        elif action == 'SELECT_CLEAR':
            self._endSelectMode()
        elif action == 'DELETE_MARKED':
            rows = self._getMarkedRows()
            if rows:
                self.session.openWithCallback(self._removeMarkedConfirmed, MessageBox, _("Remove %d marked items?\nTheir files are deleted too.") % len(rows), type=MessageBox.TYPE_YESNO, default=False)

    def _removeMarkedConfirmed(self, answer):
        if not answer:
            return
        skipped = 0
        for item in self._getMarkedRows():
            if self.localMode:
                self._removeArchiveItem(item)
            elif not self._isMarkable(item):
                # started downloading after it was marked
                skipped += 1
            elif DMHelper.STS.WAITING == item.status or (DMHelper.STS.ERROR == item.status and self.DM.hasNoFile(item)):
                self.DM.deleteDownloadItem(item.downloadIdx)
            else:
                self._removeFinishedItem(item)
        printDBG("IPTVDMWidget: marked items removed, %d running ones skipped" % skipped)
        self.selectMode = False
        self.markedFiles = set()
        self.reloadList(True)
        if skipped:
            self.session.open(MessageBox, _("Not removed, still downloading: %d") % skipped, type=MessageBox.TYPE_INFO, timeout=5)

    def renameFileCallback(self, callback=None):  # add lululla 20250911
        if callback is None or not callback:
            return

        item = self.getSelItem()
        if item is None:
            return

        try:
            path, fileName = os_path.split(item.fileName)
            name, ext = os_path.splitext(fileName)
            newName = callback.strip()

            if not newName:
                self.session.open(MessageBox, _("File name cannot be empty!"), type=MessageBox.TYPE_ERROR)
                return

            newPath = os_path.join(path, newName + ext)
            printDBG('rename_file new path[%s]' % newPath)

            if os_path.isfile(newPath) or os_path.islink(newPath):
                self.session.open(MessageBox, _('File "%s" already exists!') % newPath, type=MessageBox.TYPE_ERROR)
                return

            os_rename(item.fileName, newPath)
            self._renameRelatedSidecarFiles(item.fileName, newPath)

            if self.localMode:
                for idx, local_item in enumerate(self.localFiles):
                    if local_item.fileName == item.fileName:
                        self.localFiles[idx].fileName = newPath
                        break
            else:
                if hasattr(self.DM, 'renameDownloadItem'):
                    self.DM.renameDownloadItem(item.downloadIdx, newPath)
                else:
                    for idx, dm_item in enumerate(self.DM.getList()):
                        if dm_item.fileName == item.fileName:
                            self.DM.getList()[idx].fileName = newPath
                            break

            self.reloadList(True)

            self.session.open(MessageBox, _("File renamed successfully!"), type=MessageBox.TYPE_INFO)

        except Exception as e:
            printExc()
            self.session.open(MessageBox, _("Error renaming file: %s") % str(e), type=MessageBox.TYPE_ERROR)

    def getSelIndex(self):
        currSelIndex = self["downloadlist"].getIndex()
        return currSelIndex

    def getSelItem(self):
        currSelIndex = self["downloadlist"].getIndex()
        if not self.localMode:
            list = self.currList
        else:
            list = self.localFiles
        if len(list) <= currSelIndex:
            printDBG("ERROR: getSelItem there is no item with index: %d, listOfItems.len: %d" % (currSelIndex, len(list)))
            return None
        return list[currSelIndex]

#    def getSelectedItem(self):
#        sel = None
#        try:
#            sel = self["list"].l.getCurrentSelection()[0]
#        except Exception:
#            return None
#        return sel

    def onStart(self):
        if self.started == 0:
            # pobierz liste
            self.started = 1
        return

    def buildEntry(self, item):
        # width = self.l.getItemSize().width()
        # height = self.l.getItemSize().height()
        # res = [None]

        # Downloaded Size
        info1 = formatBytes(item.downloadedSize)

        # File Size
        if item.fileSize > 0:
            info1 += "/" + formatBytes(item.fileSize)

        elif item.totalFileDuration > 0 and item.downloadedFileDuration > 0:
            totalDuration = item.totalFileDuration
            downloadDuration = item.downloadedFileDuration
            totalDuration = str(timedelta(seconds=totalDuration))
            downloadDuration = str(timedelta(seconds=downloadDuration))
            if totalDuration.startswith('0:'):
                totalDuration = totalDuration[2:]
            if downloadDuration.startswith('0:'):
                downloadDuration = downloadDuration[2:]
            info1 = "{0}/{1} ({2})".format(downloadDuration, totalDuration, info1)

        # Downloaded Procent
        if item.downloadedProcent >= 0:
            info1 += ", " + str(item.downloadedProcent) + "%"

        # Download Speed
        info2 = info1 + ", " + formatBytes(item.downloadedSpeed) + "/s"

        try:
            fileName = item.fileName.split('/')[-1]
        except Exception:
            fileName = ''
        # res.append((eListboxPythonMultiContent.TYPE_TEXT, 70, 0, width - 70, self.fonts[0][2], 0, RT_HALIGN_LEFT | RT_VALIGN_CENTER, fileName))
        # res.append((eListboxPythonMultiContent.TYPE_TEXT, 70, self.fonts[0][2], width - 70, self.fonts[1][2], 1, RT_HALIGN_LEFT | RT_VALIGN_CENTER, item.url))

        status = ""
        info = ""
        if DMHelper.STS.WAITING == item.status:
            status += _("PENDING")
        elif DMHelper.STS.DOWNLOADING == item.status:
            status += _("DOWNLOADING")
            info = info2
        elif DMHelper.STS.DOWNLOADED == item.status:
            status += _("DOWNLOADED")
            info = info1
        elif DMHelper.STS.INTERRUPTED == item.status:
            status += _("ABORTED")
            info = info1
        elif DMHelper.STS.ERROR == item.status:
            status += _("DOWNLOAD ERROR")
            # batch download: why the item could not be started
            info = getattr(item, 'errorReason', '')
        elif DMHelper.STS.RESOLVING == item.status:
            status += _("Loading")

        if item.downloaderName:
            info = ("%s [%s]" % (info, item.downloaderName)) if info else "[%s]" % item.downloaderName

        # reordering-mode "picked up" marker. self["downloadlist"] is a
        # plain Components.Sources.List (no .instance, unlike the custom
        # list widgets favourites/PlayerSelector use for their own
        # reordering), so there's no per-row selected-color override
        # available here - mark the row's own text content instead.
        if self.duringMoving and item.downloadIdx == self.movingDownloadIdx:
            fileName = ">> %s <<" % fileName
            status = _("MOVING")

#        res.append((eListboxPythonMultiContent.TYPE_TEXT, width - 240, self.fonts[0][2] + self.fonts[1][2], 240, self.fonts[2][2], 2, RT_HALIGN_RIGHT | RT_VALIGN_CENTER, status))
#        res.append((eListboxPythonMultiContent.TYPE_TEXT, 45, self.fonts[0][2] + self.fonts[1][2], width - 45 - 240, self.fonts[2][2], 2, RT_HALIGN_LEFT | RT_VALIGN_CENTER, info))
#        res.append((eListboxPythonMultiContent.TYPE_PIXMAP_ALPHABLEND, 3, 1, 64, 64, self.dictPIX.get(item.status, None)))

        # a batch item has no url before its links are looked up - its host instead
        url = item.url
        batchSource = getattr(item, 'batchSource', None)
        if not url and batchSource is not None:
            url = batchSource.get('host', '')
        mark = self.selectMarkPIX if item.fileName in self.markedFiles else None
        return (self.dictPIX.get(item.status, None), ltrDisplayText(fileName), url, info, status, mark)

    def buildEnties(self, items):
        listItems = []
        for x in items:
            listItems.append(self.buildEntry(x))
        return listItems

    def createSummary(self):
        return colorSummaryIfWanted()

    def updateLcd(self):
        # outside the Archive a running download: the marked one, else the first; without one the marked row;
        # the manager's state on an empty list. Runs on every timer tick: the display is only written on a change
        try:
            items = self._activeList()
            idx = self["downloadlist"].getIndex() or 0
            marked = items[idx] if idx < len(items) else None
            running = [] if self.localMode else [item for item in items if item.status == DMHelper.STS.DOWNLOADING]
            item = marked if not running or marked in running else running[0]
            if item is None:
                state = (_("E2iPlayer downloader"), -1, "", _("STARTED") if self.DM.isRunning() else _("STOPPED"))
            else:
                if item.status == DMHelper.STS.DOWNLOADING and not self.localMode:
                    right = formatBytes(item.downloadedSpeed, 1) + "/s"
                else:
                    size = item.fileSize if item.fileSize > 0 else item.downloadedSize
                    states = {DMHelper.STS.WAITING: _("PENDING"), DMHelper.STS.INTERRUPTED: _("ABORTED"),
                              DMHelper.STS.ERROR: _("DOWNLOAD ERROR"), DMHelper.STS.RESOLVING: _("Loading")}
                    right = formatBytes(float(size), 1) if size > 0 else states.get(item.status, "")
                state = (self._displayName(item), int(item.downloadedProcent), "%d/%d" % (items.index(item) + 1, len(items)), right)
            if state != self.lcdLastState:
                self.lcdLastState = state
                title, percent, position, right = state
                lcdSetTitle(self, title)
                self["lcdProgress"].value = max(0, min(100, percent))
                self["lcdPercent"].setText("%d%%" % percent if percent >= 0 else "")
                self["lcdCurrTime"].setText(position)
                self["lcdRemained"].setText(right)
            self.updateLcdCover(item)
        except Exception:
            printExc()

    def updateLcdCover(self, item):
        # the LCD cover of the shown row, looked up when the row or its status changes (the sidecar .jpg comes
        # after the video); the summary on the display is told on a change
        key = None if item is None else (self.localMode, getattr(item, 'fileName', ''), getattr(item, 'status', None))
        if key == self.lcdCoverKey:
            return
        self.lcdCoverKey = key
        cover = self._lcdCoverPath(item)
        if cover != self.lcdCoverFile:
            self.lcdCoverFile = cover
            for summary in getattr(self, 'summaries', []):
                if hasattr(summary, 'setLcdCover'):
                    summary.setLcdCover(cover)

    @staticmethod
    def _lcdCoverPath(item, playFileName=None):
        # the sidecar .jpg next to the file (finished downloads, the Archive; playFileName = the file actually
        # played, e.g. .mp4 renamed to .mkv), while it downloads the link's sidecar picture from the icon cache
        # (the list showed it before the download started); '' without one
        if item is None:
            return ''
        try:
            for name in (playFileName, getattr(item, 'fileName', '')):
                if not name:
                    continue
                jpg = os_path.splitext(name)[0] + '.jpg'
                if os_path.isfile(jpg) and os_path.getsize(jpg) > 0:
                    return jpg
            meta = getattr(getattr(item, 'url', None), 'meta', None)
            if isinstance(meta, dict) and meta.get('e2i_sidecar_img'):
                return FindCachedIcon(meta['e2i_sidecar_img'])
        except Exception:
            printExc()
        return ''

    def reloadList(self, force=False):
        if not self.localMode:
            global gIPTVDM_listChanged
            if True is gIPTVDM_listChanged or force:
                printDBG("IPTV_DM_UI reload downloads list")
                # self["list"].hide()
                gIPTVDM_listChanged = False
                # get current List from api
                self.currList = self.DM.getList()
                self["downloadlist"].setList(self.buildEnties(self.currList))
                self._updateBlueLabel()
                # self["list"].setList([(x,) for x in self.currList])
                # self["list"].show()
        elif force:
            printDBG("IPTV_DM_UI reload archive list")
            self["downloadlist"].setList(self.buildEnties(self.localFiles))
            self._updateBlueLabel()
            # self["list"].hide()
            # self["list"].setList([(x,) for x in self.localFiles])
            # self["list"].show()
        self.updateLcd()
    # end reloadList

    def hideWindow(self):
        self.visible = False
        self.hide()

    def showWindow(self):
        self.visible = True
        self.show()

    def Error(self, error=None):
        pass

    def __event(self, ev):
        pass


class IPTVDMNotificationWidget(Screen):
    # flags="wfNoBorder", same as every other chrome screen in this
    # branch, plus a chrome header via skinchrome.build_header_auto().
    #
    # Width is computed fresh per call (__prepareSkin(text), driven by
    # IPTVDMNotification.showNotify() below rebuilding this dialog from
    # scratch every time instead of reusing one persistent instance) so
    # the window tracks how long the download text actually is, instead
    # of a fixed width. True per-pixel font measurement
    # (Tools.TextBoundary.getTextBoundarySize) needs an already-existing
    # widget instance to measure against, which doesn't exist yet at the
    # point a brand new dialog's skin has to be built - so this uses a
    # simple chars-times-average-glyph-width estimate instead (generous
    # padding, capped at 1200), same class of heuristic
    # IPTVMultipleInputBox's own maxWidth already uses elsewhere in this
    # file's neighborhood, not exact font metrics.
    #
    # status ("FERTIG"/"ABGEBROCHEN"/...) gets its own line below the
    # filename text rather than being appended to it on one line - both
    # lines colored per outcome (statusColor, chosen by the caller -
    # iptvdmapi.py's updateDownloadedItemStatus()), filename line
    # centered and Regular weight, status line Bold, so the whole
    # notification reads as one colored unit per outcome.
    # neither label below sets noWrap, so Enigma2's default Label behavior
    # wraps text that doesn't fit its box onto a second line - fine
    # normally, but these boxes are a fixed single-line height, so a
    # wrapped line would just overflow into (or past) the line below it.
    # Truncating to whatever the capped MAX_WIDTH can show on one line
    # guarantees it never has to wrap, independent of whatever the caller
    # already truncated to (iptvdmapi.py caps at 100 chars, close to but
    # not guaranteed under this limit once combined with a long status
    # word). Used by both __prepareSkin() (sizing) and __init__() (the
    # actual Label text) so the two can never disagree on what fits.
    MAX_WIDTH = 1200
    MAX_CHARS = (MAX_WIDTH - 40) // 11

    @staticmethod
    def __fitOneLine(s):
        if len(s) > IPTVDMNotificationWidget.MAX_CHARS:
            return s[:IPTVDMNotificationWidget.MAX_CHARS - 3] + '...'
        return s

    def __prepareSkin(self, text, status, statusColor):
        iconBase = skinchrome.getIconBase()
        headerMinWidth = 420  # same minimum build_header() needs for logo+title, see its own comment
        longer = max(len(text), len(status))
        textWidth = int(longer * 11) + 40  # ~11px/glyph at Regular;20, plus 20px padding each side
        width = max(headerMinWidth, min(textWidth, self.MAX_WIDTH))
        return """<screen name="IPTVDMNotificationWidget" position="e-%d,60" resolution="1280,720" zPosition="10" size="%d,140" title="%s" backgroundColor="#34111112" flags="wfNoBorder">
            %s
            <widget name="message_label" font="Regular;20" position="20,68" zPosition="2" valign="center" halign="center" size="%d,32" foregroundColor="%s" backgroundColor="#34111112" borderWidth="1" borderColor="black" shadowColor="black" shadowOffset="-2,-2" transparent="1" />
            <widget name="status_label" font="Bold;18" position="20,102" zPosition="2" valign="center" halign="center" size="%d,28" foregroundColor="%s" backgroundColor="#34111112" borderWidth="1" borderColor="black" shadowColor="black" shadowOffset="-2,-2" transparent="1" />
        </screen>""" % (
            width + 20, width, _("E2iPlayer downloader"),
            skinchrome.build_header_auto(iconBase=iconBase),
            width - 40, statusColor,
            width - 40, statusColor,
        )

    def __init__(self, session, text="", status="", statusColor="white"):
        text = self.__fitOneLine(text)
        status = self.__fitOneLine(status)
        self.skin = self.__prepareSkin(text, status, statusColor)
        Screen.__init__(self, session)
        self.setTitle(_("E2iPlayer downloader"))
        self.skinName = skinchrome.forceInternalSkinName(["IPTVDMNotificationScreen", "IPTVDMNotificationWidget"])
        self['message_label'] = Label(text)
        self['status_label'] = Label(status)

    def setText(self, text, status=""):
        self['message_label'].setText(self.__fitOneLine(text))
        self['status_label'].setText(self.__fitOneLine(status))


class IPTVDMNotification():
    # Does NOT keep one persistent dialog instance reused across every
    # showNotify() call - the window needs a different width per call
    # (see IPTVDMNotificationWidget's own comment above), and Enigma2
    # skins are only ever parsed once at construction (the header's own
    # "e"-relative sizes wouldn't follow a live resize of an already-built
    # dialog). Each notification instead closes whatever notification is
    # still open (deleteDialog(), same counterpart instantiateDialog()
    # itself expects) and builds a brand new one sized for the new text.
    #
    # Notifications are queued rather than immediately replacing whatever
    # is currently showing - several downloads finishing close together
    # would otherwise stomp each other's notification before anyone saw
    # it. A new showNotify() while one is already showing just appends;
    # the timer's own completion advances to the next queued text instead
    # of closing for good, so every completion gets its own full time on
    # screen.
    def __init__(self):
        self.session = None
        self.dialog = None
        self.queue = []
        self.mainTimer = eTimer()
        self.mainTimer_conn = eConnectCallback(self.mainTimer.timeout, self._advance)

    def dialogInit(self, session):
        printDBG("> IPTVDMNotification.dialogInit")
        self.session = session

    def notifyHide(self):
        self.queue = []
        self._advance()

    def _advance(self):
        if self.dialog:
            self.session.deleteDialog(self.dialog)
            self.dialog = None
        if not self.queue:
            return
        text, status, statusColor = self.queue.pop(0)
        printDBG("> IPTVDMNotification._advance[%s][%s]" % (text, status))
        self.dialog = self.session.instantiateDialog(IPTVDMNotificationWidget, text, status, statusColor)
        self.dialog.show()
        duration = int(config.plugins.iptvplayer.IPTVDMNotificationDuration.value) * 1000
        self.mainTimer.start(duration, 1)

    def showNotify(self, text, status="", statusColor="white"):
        if self.session is None or not config.plugins.iptvplayer.IPTVDMShowNotification.value:
            return
        printDBG("> IPTVDMNotification.showNotify[%s][%s]" % (text, status))
        self.queue.append((text, status, statusColor))
        if self.dialog is None:
            self._advance()


gIPTVDMNotification = IPTVDMNotification()


def GetIPTVDMNotification():
    return gIPTVDMNotification
