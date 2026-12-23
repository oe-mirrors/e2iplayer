# -*- coding: utf-8 -*-
LAST_MODIFIED = "23.12.2026"
# 23.12.2026 - short info from the list page itself, one request per video only for Shorts (bot wall)
# 16.12.2026 - download cover in 16:9 (maxresdefault / hq720, else mqdefault) instead of hqdefault with black bars
# 08.12.2026 - option "Audio Opus (WebM)": stereo as Opus 251 instead of AAC 140 for DASH (default off)
# 07.12.2026 - option "Audio track" (original / box language), audio language switchable in the player, live 720p60 / 1080p60
# 29.11.2026 - option "Audio 5.1 (AC-3 / E-AC-3)": the 5.1 track for DASH when the video has one (default off)
# 29.11.2026 - INFO: channel and date of the short info only once
# 24.11.2026 - every video / Short row (channel tabs, playlists, search, signed-in feeds): the "Newest videos" short info
# 23.11.2026 - Shorts in the signed-in feeds (My subscriptions ...): channel, date, length and views
# 19.11.2026 - original video titles instead of YouTube's machine translation (RSS feed, all with an own Data API key)
# 04.11.2026 - user links: channel rows and groups show the channel picture, video rows their thumbnail
# 02.11.2026 - channel: all tabs of the channel incl. Playlists and Home; a link to a tab opens that tab; playlists with next pages
# 11.10.2026 - channel: "Shorts" folder (Shorts tab); Shorts and channels get their own list icons (ShortItem.png, ChannelItem.png);
#   search type "Shorts" and Trending > Shorts use the search filter "Type: Shorts"
# 06.08.2026 - Centralized watched helper integration incl. favourite hash sync, Custom menu action handling (mark/unmark watched) added - Kamikaze24
###################################################
# LOCAL import
###################################################
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _
from Plugins.Extensions.IPTVPlayer.components.ihost import CHostBase, CBaseHostClass, CDisplayListItem, ArticleContent, RetHost
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, IsExecutable, printExc, byteify, E2ColoR, GetCacheSubDir
from Plugins.Extensions.IPTVPlayer.tools.iptvtypes import strwithmeta
from Plugins.Extensions.IPTVPlayer.tools.iptvfilehost import IPTVFileHost
from Plugins.Extensions.IPTVPlayer.libs.youtubeparser import YouTubeParser
from Plugins.Extensions.IPTVPlayer.libs.youtube_oauth import YouTubeOAuth
from Plugins.Extensions.IPTVPlayer.libs import ytchannelfeed
from Plugins.Extensions.IPTVPlayer.p2p3.UrlLib import urllib_quote_plus
from Plugins.Extensions.IPTVPlayer.p2p3.manipulateStrings import ensure_str
from Plugins.Extensions.IPTVPlayer.libs.urlmetahelper import buildSidecar, buildYoutubeOptions, decorateYoutubeUrl, decorateYoutubeLinkItems
from Plugins.Extensions.IPTVPlayer.libs.linklisteditor import YouTubeUserLinksManager
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedhelper import IPTVWatchedHelper
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedhostmixin import WatchedFlagHostMixin
from Plugins.Extensions.IPTVPlayer.components.iptvconfigmenu import IsSidecarEnabled
from Plugins.Extensions.IPTVPlayer.components.asynccall import MainSessionWrapper, AsyncMethod, DelegateToMainThread

###################################################

###################################################
# FOREIGN import
###################################################
try:
    import json
except Exception:
    import simplejson as json
import re
import os
import threading
import time
from Components.config import config, ConfigDirectory, ConfigYesNo, ConfigSelection, getConfigListEntry

###################################################

###################################################
# E2 GUI COMMPONENTS
###################################################
from Screens.Screen import Screen
from Screens.MessageBox import MessageBox
from Components.ActionMap import ActionMap
from Components.Label import Label
from Components.ScrollLabel import ScrollLabel

###################################################

###################################################
# Config options for HOST
###################################################
config.plugins.iptvplayer.Sciezkaurllist = ConfigDirectory(default="/hdd/")
config.plugins.iptvplayer.youtube_userlinks_order = ConfigSelection(default="alpha", choices=[("alpha", _("alphabetical")), ("file", _("as in ytlist.txt"))])
config.plugins.iptvplayer.youtube_mkv_chapters = ConfigYesNo(default=True)
config.plugins.iptvplayer.youtube_enigma2_cuts = ConfigYesNo(default=True)
config.plugins.iptvplayer.youtube_download_channel_name = ConfigYesNo(default=True)
# OK-only "action row" for the config screen (see HandleConfigAction); the
# single choice is never really selected, the value carries no meaning.
config.plugins.iptvplayer.youtube_account_action = ConfigSelection(default="fake", choices=[("fake", "  ")])
config.plugins.iptvplayer.youtube_ui_language = ConfigSelection(
    default="system",
    choices=[
        ("system", _("System language")),
        ("ar", "العربية (Arabic)"),
        ("bg", "Български (Bulgarian)"),
        ("cs", "Čeština (Czech)"),
        ("da", "Dansk (Danish)"),
        ("de", _("German")),
        ("el", "Ελληνικά (Greek)"),
        ("en", _("English")),
        ("es", "Español (Spanish)"),
        ("fi", "Suomi (Finnish)"),
        ("fr", "Français (French)"),
        ("he", "עברית (Hebrew)"),
        ("hr", "Hrvatski (Croatian)"),
        ("hu", "Magyar (Hungarian)"),
        ("it", "Italiano (Italian)"),
        ("ja", "日本語 (Japanese)"),
        ("ko", "한국어 (Korean)"),
        ("nl", "Nederlands (Dutch)"),
        ("no", "Norsk (Norwegian)"),
        ("pl", "Polski (Polish)"),
        ("pt", "Português (Portuguese)"),
        ("ro", "Română (Romanian)"),
        ("ru", "Русский (Russian)"),
        ("sk", "Slovenčina (Slovak)"),
        ("sr", "Српски (Serbian)"),
        ("sv", "Svenska (Swedish)"),
        ("tr", "Türkçe (Turkish)"),
        ("uk", "Українська (Ukrainian)"),
        ("zh", "中文 (Chinese)"),
    ],
)


try:
    text_type = unicode
    binary_type = str
    string_types = (basestring,)
    PY2 = True
except NameError:
    text_type = str
    binary_type = bytes
    string_types = (str, bytes)
    PY2 = False


def HandleConfigAction(session, action, callback=None):
    # Called by components/confighost.py when the OK-only account row in
    # GetConfigList() is selected. The device-code sign-in shows a dialog and
    # then polls Google, which blocks - so it runs on a worker thread and
    # drives the UI through MainSessionWrapper, exactly like the host thread
    # does for the same flow from the browse menu.
    def _finish(*args):
        # DelegateToMainThread always calls the wrapped function with the
        # session as its first positional arg (see asynccall.py's
        # CPQItemDelegate/processQueue); the synchronous logout path below
        # calls this with no args at all - accept and ignore either.
        if callable(callback):
            try:
                callback()
            except Exception:
                printExc()

    if action == "youtube_account_logout":
        # Runs synchronously on the main thread (called straight from
        # keyOK()), unlike login below - MainSessionWrapper is only for
        # delegating from a worker thread and raises BaseException if used
        # here, so the session passed in is opened directly instead.
        try:
            YouTubeOAuth.logout()
            session.open(MessageBox, _("Signed out of YouTube."), type=MessageBox.TYPE_INFO, timeout=5)
        except Exception:
            printExc()
        _finish()
        return

    if action == "youtube_account_login":
        def _worker():
            try:
                sessionEx = MainSessionWrapper()
                oauth = YouTubeOAuth()
                dc = oauth.requestDeviceCode()
                if not dc.get("user_code"):
                    sessionEx.open(MessageBox, _("Could not start the YouTube sign-in."), type=MessageBox.TYPE_ERROR, timeout=8)
                    return
                msg = _("To sign in to YouTube:\n\n1. On a phone or computer open:\n     %s\n\n2. Enter this code:\n\n     %s\n\n3. Approve the access, then select OK here.") % (dc["verification_url"], dc["user_code"])
                ret = sessionEx.waitForFinishOpen(MessageBox, msg, type=MessageBox.TYPE_YESNO, default=True)
                if not (ret and ret[0]):
                    return
                ok = oauth.pollForToken(dc["device_code"], dc["interval"], dc["expires_in"])
                sessionEx.open(MessageBox, _("Signed in to YouTube.") if ok else _("Sign-in was not completed."),
                               type=MessageBox.TYPE_INFO if ok else MessageBox.TYPE_ERROR, timeout=6)
            except Exception:
                printExc()
            finally:
                # _finish() ends up calling confighost.py's _afterConfigAction,
                # which redraws the config-list widget - like every other GUI
                # touch in this worker, that must run on the main thread, not
                # here (same reasoning as MainSessionWrapper above).
                DelegateToMainThread(_finish)()

        # Must run via AsyncMethod, not a bare threading.Thread: pCommon's
        # curl path calls asynccall.SetThreadKillable()/IsThreadTerminated(),
        # which need thread._iptvplayer_ext - only AsyncCall.__call__ sets
        # that on the thread it spawns. Without it every getPage() call on
        # this thread silently fails (sts=False), which is what made the
        # device-code request look like it "could not start".
        AsyncMethod(_worker)()
        return


def GetConfigList():
    optionList = []
    if YouTubeOAuth.isLoggedIn():
        entry = getConfigListEntry(_("Google account") + ":  " + _("signed in") + "  (" + _("select to sign out") + ")", config.plugins.iptvplayer.youtube_account_action)
        entry[1].iptv_host_action = "youtube_account_logout"
    else:
        entry = getConfigListEntry(_("Google account") + ":  " + _("sign in (subscriptions, playlists, age-restricted videos)"), config.plugins.iptvplayer.youtube_account_action)
        entry[1].iptv_host_action = "youtube_account_login"
    optionList.append(entry)
    optionList.append(getConfigListEntry(_("Sort by:"), config.plugins.iptvplayer.ytSortBy))
    optionList.append(getConfigListEntry(_("Search results region:"), config.plugins.iptvplayer.youtube_search_region))
    optionList.append(getConfigListEntry(_("Safe search (restricted mode):"), config.plugins.iptvplayer.youtube_safe_search))
    optionList.append(getConfigListEntry(_("Path to ytlist.txt, urllist.txt"), config.plugins.iptvplayer.Sciezkaurllist))
    optionList.append(getConfigListEntry(_("Order of user links:"), config.plugins.iptvplayer.youtube_userlinks_order))
    optionList.append(getConfigListEntry(_("Default video quality:"), config.plugins.iptvplayer.ytDefaultformat))
    optionList.append(getConfigListEntry(_("Use default video quality:"), config.plugins.iptvplayer.ytUseDF))
    optionList.append(getConfigListEntry(_("Display language:"), config.plugins.iptvplayer.youtube_ui_language))
    optionList.append(getConfigListEntry(_("Original title") + ":", config.plugins.iptvplayer.youtube_original_titles))
    optionList.append(getConfigListEntry(_("Audio track") + ":", config.plugins.iptvplayer.ytAudioLang))
    # the same key as in the MusicBox settings (iptvconfig); empty = the RSS feed only (15 newest per channel)
    optionList.append(getConfigListEntry("https://youtube.com/ " + _("API Key"), config.plugins.iptvplayer.api_key_youtube))
    optionList.append(getConfigListEntry(_("Add channel name to downloaded file") + ":", config.plugins.iptvplayer.youtube_download_channel_name))
    optionList.append(getConfigListEntry(_("Create MKV with chapter marks from description") + ":", config.plugins.iptvplayer.youtube_mkv_chapters))
    optionList.append(getConfigListEntry(_("Create Enigma2 .cuts chapter marks") + ":", config.plugins.iptvplayer.youtube_enigma2_cuts))
    # "Allow watched flag to be set" / "The color of the viewed item" / "Create sidecar
    # files" now live in the global E2iPlayer settings (components/iptvconfigmenu.py),
    # not per-host
    # temporary, the ffmpeg must be in right version to be able to merge file without transcoding
    # checking should be moved to setup
    if IsExecutable("ffmpeg"):
        optionList.append(getConfigListEntry(_("Allow dash format:"), config.plugins.iptvplayer.ytShowDash))
    if config.plugins.iptvplayer.ytShowDash.value != "false":
        optionList.append(getConfigListEntry(_("Allow VP9 codec:"), config.plugins.iptvplayer.ytVP9))
        optionList.append(getConfigListEntry(_("Audio") + " 5.1 (AC-3 / E-AC-3):", config.plugins.iptvplayer.ytAudio51))
        optionList.append(getConfigListEntry(_("Audio") + " Opus (WebM):", config.plugins.iptvplayer.ytAudioOpus))
    return optionList


###################################################


def gettytul():
    return "https://youtube.com/"


class YouTubeInfo(Screen):

    skin = """
        <screen name="YouTubeInfo" position="center,center" size="1100,650" title="YouTube info">
            <widget name="title" position="20,20" size="1060,80" font="Regular;32" halign="left" valign="center" />
            <widget name="meta" position="20,105" size="1060,60" font="Regular;24" halign="left" valign="center" />
            <widget name="status" position="20,165" size="1060,35" font="Regular;22" halign="left" valign="center" />
            <widget name="text" position="20,205" size="1060,420" font="Regular;26" />
        </screen>
    """

    def __init__(self, session, host, cItem):
        Screen.__init__(self, session)
        self.host = host
        self.cItem = cItem
        self.videoId = ""
        self.fullDescriptionLoaded = False
        self.watchDataLoaded = False

        self["title"] = Label("")
        self["meta"] = Label("")
        self["status"] = Label("")
        self["text"] = ScrollLabel("")

        self["actions"] = ActionMap(
            ["WizardActions", "DirectionActions", "ColorActions"],
            {
                "back": self.keyBack,
                "red": self.keyBack,
                "ok": self.keyOK,
                "up": self.keyUp,
                "down": self.keyDown,
            },
            -1,
        )

        self.onLayoutFinish.append(self.onStart)

    def onStart(self):
        self._fillBasicData()
        self.loadWatchData()

    def _cleanText(self, text):
        text = str(text or "")
        return text.replace("[/br]", "\n")

    def _setMeta(self, published=""):
        meta = []
        if published:
            meta.append(published)
        elif self.cItem.get("time", ""):
            meta.append(self.cItem.get("time", ""))

        if self.videoId:
            meta.append("videoId: %s" % self.videoId)

        self["meta"].setText(" | ".join(meta))

    def _fillBasicData(self):
        self.videoId = self.host._getVideoIdFromItem(self.cItem)
        title = self.cItem.get("title", "")
        desc = self.cItem.get("desc", "")

        self["title"].setText(title)
        self._setMeta()
        self["text"].setText(self._cleanText(desc))
        self["status"].setText(_("Loading watch data...") if self.videoId else _("No video ID available"))

    def loadWatchData(self):
        if not self.videoId:
            return

        try:
            watchData = self.host.ytp._getWatchPageData(self.videoId)
            self.watchDataLoaded = True

            absolutePublished = watchData.get("absolutePublished", "")
            fullDesc = watchData.get("fullDescription", "")
            shortDesc = self.cItem.get("desc", "")

            if absolutePublished:
                self.cItem["time"] = absolutePublished
                self._setMeta(absolutePublished)
                printDBG("YouTubeInfo.loadWatchData absolutePublished[%s]" % absolutePublished)
            else:
                self._setMeta()

            if fullDesc:
                self["text"].setText(self._cleanText(fullDesc))
                self["status"].setText(_("Full description loaded"))
                self.fullDescriptionLoaded = True
                printDBG("YouTubeInfo.loadWatchData fullDescriptionLen[%d]" % len(fullDesc))
            else:
                self["text"].setText(self._cleanText(shortDesc))
                self["status"].setText(_("Full description not available"))
                printDBG("YouTubeInfo.loadWatchData fullDescription EMPTY")

        except Exception:
            printExc()
            self["status"].setText(_("Error while loading watch data"))

    def keyOK(self):
        if not self.watchDataLoaded:
            self.loadWatchData()

    def keyBack(self):
        self.close()

    def keyUp(self):
        self["text"].pageUp()

    def keyDown(self):
        self["text"].pageDown()


class Youtube(CBaseHostClass):

    def __init__(self):
        printDBG("Youtube.__init__")
        CBaseHostClass.__init__(self, {"history": "ytlist", "cookie": "youtube.cookie"})
        self.UTLIST_FILE = "ytlist.txt"
        # local: upload.wikimedia.org answers boxes with HTTP 429
        self.MAIN_GROUPED_TAB = [{"category": "from_file", "title": _("User links"), "desc": _("User links stored in the ytlist.txt file.")}, {"category": "feeds", "title": _("Trending"), "desc": _("Browse youtube trending feeds")}]

        self.SEARCH_TYPES = [(_("Video"), "video"), (_("Channel"), "channel"), (_("Playlist"), "playlist"), (_("Movie"), "movie"), (_("Live"), "live"), (_("Shorts"), "shorts")]  # (_("Program"), "show"),... # (_("traylist"), "traylist"),
        self.ytp = YouTubeParser()
        self.currFileHost = None
        self.userLinks = YouTubeUserLinksManager(self._getUserLinksPath, self._getCategory, self._extractChannelNameFromItem)
        self.watchedHelper = IPTVWatchedHelper('youtube')
        # channel pictures of the user links: {channel url: {"icon", "time"}}, filled in the background
        self.avatarLock = threading.Lock()
        self.avatarFetchRunning = False

    def addDir(self, params):
        # a channel row (search, user links, lists) gets its own list icon (ChannelItem.png, components/iptvlist.py)
        if params.get("category", "") == "channel" and "image_type" not in params:
            params["image_type"] = "CHANNEL"
        CBaseHostClass.addDir(self, params)

    def _getCategory(self, url):
        # printDBG("Youtube._getCategory")
        path = url.split("?")[0].rstrip("/")
        if "/playlist?list=" in url:
            category = "playlist"
        elif path.endswith("/playlists"):
            category = "playlists"
        elif "/watch?" in url and None is not re.search(r"[?&]list=", url):
            category = "traylist"
        elif None is not re.search(r"/(videos|shorts|streams|podcasts|courses|releases)$", path):
            category = "channel_tab"
        elif "user/" in url or (("channel/" in url or "/c/" in url or "/@" in url) and not url.endswith("/live")):
            category = "channel"
        elif self._isLegacyChannelPath(path):
            category = "channel"
        else:
            category = "video"
        return category

    def _isLegacyChannelPath(self, path):
        # the old short form youtube.com/ChannelName
        match = re.match(r"^https?://(?:www\.|m\.)?youtube\.com/([^/]+)$", path)
        return match is not None and match.group(1) not in ("watch", "playlist", "results", "feed", "shorts", "live", "embed", "v")

    def _extractVideoId(self, url):
        printDBG("Youtube._extractVideoId")
        videoId = ""
        try:
            url = str(url)

            match = re.search(r"[?&]v=([A-Za-z0-9_-]{11})", url)
            if match is not None:
                videoId = match.group(1)

            if not videoId:
                match = re.search(r"(?:youtu\.be/|/shorts/|/live/|/embed/)([A-Za-z0-9_-]{11})", url)
                if match is not None:
                    videoId = match.group(1)
        except Exception:
            printExc()
        return videoId

    def _getVideoIdFromItem(self, cItem):
        # printDBG("Youtube._getVideoIdFromItem")
        videoId = ""
        try:
            videoId = cItem.get("video_id", "")
        except Exception:
            printExc()

        if not videoId:
            try:
                videoId = self._extractVideoId(cItem.get("url", ""))
            except Exception:
                printExc()
        return videoId

    def _getYouTubeInfoText(self, cItem):
        printDBG("Youtube._getYouTubeInfoText")
        text = cItem.get("desc", "")
        if not text:
            text = cItem.get("title", "")
        return text

    def _extractChannelNameFromItem(self, item, defaultChannel=""):
        invalidTitles = [_("Next page"), "Next page", "Nächste Seite"]

        try:
            if item.get("is_pagination", False):
                return ""
        except Exception:
            printExc()

        try:
            if item.get("type", "") == "more" or item.get("image_type", "") == "NEXT":
                return ""
        except Exception:
            printExc()

        try:
            title = item.get("title", "") or ""
            title = ensure_str(title)
            title = title.strip()
            if title in invalidTitles:
                return ""
        except Exception:
            printExc()

        try:
            channel = self._cleanChannelCandidate(item.get("channel", ""), invalidTitles)
            if channel:
                return channel
        except Exception:
            printExc()

        try:
            channel = self._cleanChannelCandidate(defaultChannel or "", invalidTitles)
            if channel:
                return channel
        except Exception:
            printExc()

        try:
            desc = item.get("desc", "") or ""
            desc = ensure_str(desc)
            desc = re.sub(r"[\x00-\x1f]+", " ", desc)
            m = re.search(r"Channel\s*:\s*([^\n\r]+)", desc, re.IGNORECASE)
            if m:
                ch = m.group(1).strip()
                if ch not in invalidTitles:
                    return ch
        except Exception:
            printExc()

        return ""

    def _cleanChannelCandidate(self, value, invalidTitles):
        # native str on both: PY2 json text (unicode) becomes utf-8 str, so it
        # compares with the native-str invalid titles - same as title/desc around this.
        if not value:
            return ""
        value = ensure_str(value)
        value = value.strip()
        return value if (value and value not in invalidTitles) else ""

    def _injectChannelNameToItem(self, item, defaultChannel=""):
        try:
            if item.get("is_pagination", False):
                return

            if item.get("type", "") == "more":
                return

            if item.get("image_type", "") == "NEXT":
                return

            title = item.get("title", "") or ""
            title = ensure_str(title)
            title = title.strip()

            if title in [_("Next page"), "Next page", "Nächste Seite"]:
                return

            channel = self._extractChannelNameFromItem(item, defaultChannel)
            if not channel:
                return

            if not item.get("channel", ""):
                item["channel"] = channel
        except Exception:
            printExc()

    def _injectChannelNameToItems(self, itemList, defaultChannel=""):
        printDBG("Youtube._injectChannelNameToItems count[%d]" % len(itemList))
        try:
            for item in itemList:
                self._injectChannelNameToItem(item, defaultChannel)
        except Exception:
            printExc()

    def _getUserLinksPath(self):
        return os.path.join(config.plugins.iptvplayer.Sciezkaurllist.value, self.UTLIST_FILE)

    def _getWatchedKeyForItem(self, cItem):
        # printDBG("Youtube._getWatchedKeyForItem")
        try:
            if not isinstance(cItem, dict):
                return ""
            if cItem.get("is_pagination", False):
                return ""
            if cItem.get("type", "") == "more" or cItem.get("image_type", "") == "NEXT":
                return ""
            category = cItem.get("category", "")
            if category not in ["video", "movie", "traylist"] and cItem.get("type", "") not in ["video", "audio"]:
                if "watch?v=" not in cItem.get("url", "") and not cItem.get("video_id", ""):
                    return ""
            videoId = self._getVideoIdFromItem(cItem)
            if videoId:
                return "videoid:%s" % videoId
            url = str(cItem.get("url", "") or "").strip().replace("&amp;", "&")
            if url:
                return "url:%s" % url
        except Exception:
            printExc()
        return ""

    def readUserLinks(self):
        return self.userLinks.read()

    def deleteUserLink(self, itemToDelete):
        return self.userLinks.delete(itemToDelete)

    def selectUserLinkTargetGroup(self, session, item, callback):
        return self.userLinks.selectTargetGroup(session, item, callback)

    def editUserLinkRaw(self, session, item, callback):
        return self.userLinks.editRaw(session, item, callback)

    def openAddCurrentItemToUserLinks(self, session, cItem=None, callback=None):
        if cItem is None:
            cItem = self.currItem
        return self.userLinks.openAddCurrentItem(session, cItem, callback)

    def openUserLinksEditor(self, session):
        return self.userLinks.openEditor(session)

    def _getSidecarData(self, cItem):
        printDBG("Youtube._getSidecarData")
        sidecarTxt = ""
        sidecarImg = ""

        try:
            article = self.getArticleContent(cItem, forSidecar=True)
            if article and isinstance(article, list):
                articleItem = article[0]
                try:
                    sidecarTxt = articleItem.get("text", "")
                except Exception:
                    try:
                        sidecarTxt = articleItem.text
                    except Exception:
                        sidecarTxt = ""

                try:
                    images = articleItem.get("images", [])
                except Exception:
                    try:
                        images = articleItem.images
                    except Exception:
                        images = []

                if images and images[0].get("url"):
                    sidecarImg = images[0].get("url")
        except Exception:
            printExc("Youtube.getArticleContent for sidecar failed")

        if not sidecarTxt:
            sidecarTxt = cItem.get("desc", "")
        if not sidecarImg:
            sidecarImg = cItem.get("icon", "")

        return sidecarTxt, self._wideThumbnail(sidecarImg)

    def _wideThumbnail(self, url):
        # the download's cover in 16:9: hqdefault / sddefault are 4:3 with black bars above and below the picture.
        # maxresdefault / hq720 (1280x720) exist for HD videos only and a few hours after the upload; mqdefault
        # (320x180) is always there
        match = re.match(r"https?://i\d?\.ytimg\.com/vi(?:_webp)?/([A-Za-z0-9_-]{11})/(?:hq|sd)?default\.(?:jpg|webp)", url or "")
        if not match:
            return url
        base = "https://i.ytimg.com/vi/%s/" % match.group(1)
        for name in ("maxresdefault.jpg", "hq720.jpg"):
            try:
                sts = self.cm.getPage(base + name, {"header": {"User-Agent": self.cm.getDefaultHeader()["User-Agent"]}, "max_data_size": 0})[0]
                if sts and self.cm.meta.get("status_code", 0) == 200:
                    return base + name
            except Exception:
                printExc()
        return base + "mqdefault.jpg"

    def _applySidecarMetaToUrl(self, url, sidecarTxt, sidecarImg, sidecarEnabled, mkvChaptersEnabled=False, cutsChaptersEnabled=False, channelName=""):
        try:
            sidecar = buildSidecar(sidecarEnabled, sidecarTxt, sidecarImg)
            youtubeOptions = buildYoutubeOptions(mkvChaptersEnabled, cutsChaptersEnabled, channelName)
            return decorateYoutubeUrl(url, sidecar=sidecar, youtubeOptions=youtubeOptions)
        except Exception:
            printExc()
            return url

    def _addSidecarMetaToUrlTab(self, urlTab, sidecarTxt, sidecarImg, sidecarEnabled, mkvChaptersEnabled=False, cutsChaptersEnabled=False, channelName=""):
        printDBG("Youtube._addSidecarMetaToUrlTab count[%d]" % len(urlTab))
        try:
            sidecar = buildSidecar(sidecarEnabled, sidecarTxt, sidecarImg)
            youtubeOptions = buildYoutubeOptions(mkvChaptersEnabled, cutsChaptersEnabled, channelName)
            return decorateYoutubeLinkItems(urlTab, sidecar=sidecar, youtubeOptions=youtubeOptions)
        except Exception:
            printExc()
            return urlTab

    def listMainMenu(self):
        printDBG("Youtube.listsMainMenu")
        tab = list(self.MAIN_GROUPED_TAB)
        # Signing in / out lives in the host configuration screen now
        # (GetConfigList / HandleConfigAction), not in this browse list.
        if YouTubeOAuth.isLoggedIn():
            tab += [
                {"category": "auth_feed", "feed": "subscriptions", "title": _("My subscriptions"), "desc": _("Latest videos from the channels you are subscribed to.")},
                {"category": "auth_feed", "feed": "watch_later", "title": _("Watch later"), "desc": _("Your 'Watch later' playlist.")},
                {"category": "auth_feed", "feed": "liked", "title": _("Liked videos"), "desc": _("Videos you have liked.")},
                {"category": "auth_feed", "feed": "history", "title": _("Watch history"), "desc": _("Videos you have recently watched.")},
            ]
        tab += self.searchItems()
        for item in tab:
            params = {"name": "category"}
            params.update(item)
            self.addDir(params)

    def listAuthFeed(self, cItem):
        printDBG("Youtube.listAuthFeed [%s]" % cItem)
        feed = cItem.get("feed", "")
        page = cItem.get("page", "1")
        # The signed-in feeds only answer to the TVHTML5 InnerTube client, which
        # returns the living-room "tile" layout - getTvFeed() walks that.
        browseId = {"subscriptions": "FEsubscriptions",
                    "watch_later": "VLWL",
                    "liked": "VLLL",
                    "history": "FEhistory"}.get(feed, "")
        if not browseId:
            return
        tmp = self.ytp.getTvFeed(browseId, page, cItem)
        if not tmp:
            self.addDir({"name": "category", "category": "no_feed", "title": _("(nothing here yet)"),
                         "desc": _("This feed is empty, or the YouTube sign-in has expired - sign out and in again.")})
            return
        self._injectChannelNameToItems(tmp, cItem.get("channel_title", ""))
        self._describeVideos(tmp)
        self.watchedHelper.updateHostListFlags(self, tmp, self._getWatchedKeyForItem)
        for item in tmp:
            item.update({"name": "category"})
            if item.get("type", "") == "more":
                item.update({"category": "auth_feed", "feed": feed, "title": _("Next page")})
                self.addMore(item)
            elif item.get("type", "") == "video":
                self.addVideo(item)
            else:
                self.addDir(item)

    def _channelUrl(self, url):
        # the channel of a user link, the same for all its tab links
        path = re.sub(r"^https?://(?:www\.|m\.)?youtube\.com", "https://www.youtube.com", url.split("?")[0].rstrip("/"))
        return re.sub(r"/(videos|streams|shorts|featured|podcasts|courses|releases|playlists)$", "", path)

    def _channelKey(self, url):
        # handles are case-insensitive; the url itself keeps its case (a /channel/ id is case-sensitive)
        return self._channelUrl(url).lower()

    def _getAvatarFile(self):
        return GetCacheSubDir("youtube", "avatars.json")

    def _readAvatars(self):
        try:
            with open(self._getAvatarFile(), "r") as f:
                return json.loads(f.read())
        except Exception:
            return {}

    def _storeAvatar(self, url, icon):
        with self.avatarLock:
            avatars = self._readAvatars()
            avatars[self._channelKey(url)] = {"icon": icon, "time": int(time.time())}
            try:
                with open(self._getAvatarFile(), "w") as f:
                    f.write(json.dumps(avatars))
            except Exception:
                printExc()

    def _isAvatarStale(self, entry):
        # a found picture is fetched again after 30 days, a missing one (dead channel) after a day
        if not entry:
            return True
        return time.time() - entry.get("time", 0) > (30 * 86400 if entry.get("icon") else 86400)

    def _getUserLinkIcon(self, item, category, avatars):
        if item.get("icon", ""):
            return item["icon"]
        if "video" == category:
            videoId = self._extractVideoId(item["url"])
            return "https://i.ytimg.com/vi/%s/hqdefault.jpg" % videoId if videoId else ""
        if category in ["channel", "channel_tab", "playlists"]:
            return avatars.get(self._channelKey(item["url"]), {}).get("icon", "")
        return ""

    def _fetchMissingAvatars(self, items, avatars):
        # one channel page per channel without a (current) picture, in the background: the pictures show on the
        # next visit of the list
        urls = {}
        for item in items:
            key = self._channelKey(item["url"])
            if key not in urls and self._getCategory(item["url"]) in ["channel", "channel_tab", "playlists"] and self._isAvatarStale(avatars.get(key)):
                urls[key] = self._channelUrl(item["url"])
        if not urls or self.avatarFetchRunning:
            return
        self.avatarFetchRunning = True

        def _worker():
            try:
                # an own parser: the host thread keeps using self.ytp meanwhile
                ytp = YouTubeParser()
                for url in urls.values():
                    icon = ytp.getChannelAvatar(url)
                    if icon is not None:
                        self._storeAvatar(url, icon)
            except Exception:
                printExc()
            finally:
                self.avatarFetchRunning = False

        AsyncMethod(_worker)()

    def listCategory(self, cItem, searchMode=False):
        printDBG("Youtube.listCategory cItem[%s]" % cItem)

        sortList = "file" != config.plugins.iptvplayer.youtube_userlinks_order.value
        avatars = self._readAvatars()
        if "sub_file_category" not in cItem:
            self.currFileHost = IPTVFileHost()
            self.currFileHost.addFile(self._getUserLinksPath(), encoding="utf-8")
            tmpList = self.currFileHost.getGroups(sortList)
            if 0 < len(tmpList):
                params = dict(cItem)
                params.update({"sub_file_category": "all", "group": "all", "title": _("--All--")})
                self.addDir(params)
                for item in tmpList:
                    if "" == item:
                        title = _("--Other--")
                        icon = ""
                    else:
                        title = item
                        # a group shows the picture of its first channel
                        icons = [self._getUserLinkIcon(link, self._getCategory(link["url"]), avatars) for link in self.currFileHost.getItemsInGroup(item)]
                        icon = ([x for x in icons if x] + [""])[0]
                    params = dict(cItem)
                    params.update({"sub_file_category": "group", "title": title, "group": item})
                    if icon:
                        params["icon"] = icon
                    self.addDir(params)
                self._fetchMissingAvatars(self.currFileHost.getAllItems(), avatars)
        else:
            if "all" == cItem["sub_file_category"]:
                tmpList = self.currFileHost.getAllItems(sortList)
                for item in tmpList:
                    params = dict(cItem)
                    category = self._getCategory(item["url"])
                    params.update({"good_for_fav": True, "title": item["full_title"], "url": item["url"], "desc": item["url"], "category": category, "icon": self._getUserLinkIcon(item, category, avatars)})
                    self.watchedHelper.updateHostItemFlag(self, params, self._getWatchedKeyForItem)
                    if "video" == category:
                        self.addVideo(params)
                    elif "more" == category:
                        params.update({"image_type": "NEXT"})
                        self.addMore(params)
                    else:
                        self.addDir(params)
            elif "group" == cItem["sub_file_category"]:
                tmpList = self.currFileHost.getItemsInGroup(cItem["group"], sortList)
                for item in tmpList:
                    if "" == item["title_in_group"]:
                        title = item["full_title"]
                    else:
                        title = item["title_in_group"]
                    params = dict(cItem)
                    category = self._getCategory(item["url"])
                    params.update({"good_for_fav": True, "title": title, "url": item["url"], "desc": item["url"], "category": category, "icon": self._getUserLinkIcon(item, category, avatars)})
                    self.watchedHelper.updateHostItemFlag(self, params, self._getWatchedKeyForItem)
                    if "video" == category:
                        self.addVideo(params)
                    elif "more" == category:
                        params.update({"image_type": "NEXT"})
                        self.addMore(params)
                    else:
                        self.addDir(params)

    def listFeeds(self, cItem):
        printDBG("Youtube.listFeeds cItem[%s]" % cItem)

        if cItem.get("category", "") == "feeds_video":
            if cItem.get("pattern", "") != "":
                self._listSearchBasedFeed(cItem)
            else:
                self._listLegacyFeedUrl(cItem)
            return

        self._listFeedCategories()

    def _listSearchBasedFeed(self, cItem):
        # A New Approach: Search-Based Feeds with Pagination
        pattern = cItem.get("pattern", "")
        page = cItem.get("page", "1")
        url = cItem.get("url", "")
        search_type = cItem.get("search_type", "")
        tmpList = self.ytp.getSearchResult(urllib_quote_plus(pattern), search_type if search_type else "video", page, "search_next_page", config.plugins.iptvplayer.ytSortBy.value, url)
        self._describeVideos(tmpList)

        currentChannel = cItem.get("channel", "")
        currentContextTitle = cItem.get("context_title", "")

        for item in tmpList:
            item.update({"name": "category"})

            if item.get("type", "") == "video":
                if currentChannel and not item.get("channel", ""):
                    item["channel"] = currentChannel
                elif currentContextTitle and not item.get("context_title", ""):
                    item["context_title"] = currentContextTitle
                self._injectChannelNameToItem(item)
                self.addVideo(item)
            elif item.get("type", "") == "more":
                item.update(
                    {
                        "title": _("Next page"),
                        "image_type": "NEXT",
                        "category": "feeds_video",
                        "pattern": pattern,
                        "search_type": search_type if search_type else "video",
                    }
                )
                if currentChannel:
                    item["channel"] = currentChannel
                if currentContextTitle:
                    item["context_title"] = currentContextTitle
                self.addMore(item)
            else:
                if currentChannel and not item.get("channel", ""):
                    item["channel"] = currentChannel
                elif currentContextTitle and not item.get("context_title", ""):
                    item["context_title"] = currentContextTitle
                if item.get("category", "") in ["channel", "playlist", "movie", "traylist"]:
                    item["good_for_fav"] = True
                self.addDir(item)

    def _listLegacyFeedUrl(self, cItem):
        # Legacy approach: retain existing behavior for fixed URLs
        sts, data = self.cm.getPage(cItem["url"])
        data2 = self.cm.ph.getAllItemsBeetwenMarkers(data, "videoRenderer", "watchEndpoint")
        for item in data2:
            url = "https://www.youtube.com/watch?v=" + self.cm.ph.getDataBeetwenMarkers(item, 'videoId":"', '","thumbnail":', False)[1]
            icon = self.cm.ph.getDataBeetwenMarkers(item, '},{"url":"', "==", False)[1]
            title = self.cm.ph.getDataBeetwenMarkers(item, '"title":{"runs":[{"text":"', '"}]', False)[1]
            desc = E2ColoR("yellow") + _("Channel") + E2ColoR("white") + ":" + self.cm.ph.getDataBeetwenMarkers(item, 'longBylineText":{"runs":[{"text":"', '","navigationEndpoint"', False)[1] + "\n"
            desc += E2ColoR("yellow") + _("Release") + E2ColoR("white") + ":" + self.cm.ph.getDataBeetwenMarkers(item, '"publishedTimeText":{"simpleText":"', '"},"lengthText":', False)[1] + "\n"
            desc += E2ColoR("yellow") + _("Duration") + E2ColoR("white") + ":" + self.cm.ph.getDataBeetwenMarkers(item, '"lengthText":{"accessibility":{"accessibilityData":{"label":"', '"}},"simpleText":', False)[1] + "\n"
            desc += E2ColoR("yellow") + _("Views") + E2ColoR("white") + ":" + self.cm.ph.getDataBeetwenMarkers(item, '"viewCountText":{"simpleText":"', '"},"navigationEndpoint":', False)[1]
            params = {"title": title, "url": url, "icon": icon, "desc": desc, "video_id": self._extractVideoId(url)}
            self._injectChannelNameToItem(params)
            self.watchedHelper.updateHostItemFlag(self, params, self._getWatchedKeyForItem)
            self.addVideo(params)

    def _listFeedCategories(self):
        feeds = [
            (_("Movies"), "movies", "video"),
            (_("Music"), "music", "video"),
            (_("Games"), "games", "video"),
            (_("Live"), "live", "live"),
            (_("News"), "news", "video"),
            (_("Shorts"), "shorts", "shorts"),  # search filter "Type: Shorts" (Short icon)
            (_("Podcasts"), "podcasts", "video"),
            (_("Sport"), "sport", "video"),
            (_("Knowledge"), "knowledge", "video"),
        ]

        for title, pattern, search_type in feeds:
            params = {"name": "category", "category": "feeds_video", "title": title, "pattern": pattern, "search_type": search_type, "page": "1", "url": ""}
            self.addDir(params)

    def _describeVideos(self, items):
        # the short info of the favourites "Newest videos" list for the rows whose page says too little: Shorts and
        # rows without any text. It costs one player request per video, and many of them bring YouTube's bot wall;
        # a normal video has length, views and age from the list page
        try:
            ytchannelfeed.describeVideos([item for item in items if item.get("type", "") == "video" and (item.get("image_type", "") == "SHORT" or not item.get("desc", ""))])
        except Exception:
            printExc()

    def _prepareListItems(self, items, defaultChannel, describe=True):
        if describe:
            self._describeVideos(items)
        self._injectChannelNameToItems(items, defaultChannel)
        self.watchedHelper.updateHostListFlags(self, items, self._getWatchedKeyForItem)
        for item in items:
            if item.get("category", "") in ["channel", "playlist", "movie", "traylist"]:
                item["good_for_fav"] = True
                if item["category"] == "channel":
                    item.setdefault("image_type", "CHANNEL")
                    # a channel on another channel's Home shelf keeps its own name
                    item.pop("channel", None)
        return items

    def listChannelTabs(self, cItem, url):
        # one folder per tab the channel really has, opened on demand; the tab urls come from the page, so a channel
        # named e.g. "@bestvideos" stays intact
        channelUrl = re.sub(r"/(videos|streams|shorts|featured|podcasts|courses|releases|playlists)$", "", url.split("?")[0].rstrip("/"))
        channel = self.ytp.getChannelTabs(channelUrl)
        channelName = channel["title"] or cItem.get("channel_title", cItem.get("channel", cItem.get("title", "")))
        icon = channel["icon"] or cItem.get("icon", "")
        desc = channel["desc"] or cItem.get("desc", "")
        if channel["icon"]:
            self._storeAvatar(url, channel["icon"])
        # Videos first as before, Home last: its shelves only repeat what the other tabs list
        tabs = [tab for tab in channel["tabs"] if tab["tab"] != "featured"] + [tab for tab in channel["tabs"] if tab["tab"] == "featured"]
        for tab in tabs:
            category = "channel_home" if tab["tab"] == "featured" else "channel_tab"
            self.addDir({"name": "category", "good_for_fav": False, "category": category, "title": tab["title"], "url": tab["url"], "icon": icon, "desc": desc, "channel_title": channelName})
        if not tabs:
            # a channel link that does not exist (any more); a row, the host error would be cleared by the next
            # background call (icon thread) before the empty list shows it
            self.addMarker({"title": _("Content not available"), "desc": url})

    def listChannelHome(self, cItem, url):
        channelName = cItem.get("channel_title", "")
        shelves = self.ytp.getChannelHomeShelves(url)
        self._describeVideos([item for shelf in shelves for item in shelf["items"]])  # all shelves in one parallel run
        for shelf in shelves:
            self.addDir({"name": "category", "good_for_fav": False, "category": "sub_items", "title": shelf["title"] or cItem.get("title", ""), "icon": cItem.get("icon", ""), "sub_items": self._prepareListItems(shelf["items"], channelName, False)})

    def getVideos(self, cItem):
        printDBG("Youtube.getVideos cItem[%s]" % (cItem))

        category = cItem.get("category", "")
        url = strwithmeta(cItem.get("url", ""))
        page = cItem.get("page", "1")
        defaultChannel = cItem.get("channel_title", cItem.get("channel", ""))

        if "channel" == category and not self.ytp.isContinuationUrl(url) and "ctoken" not in url:
            self.listChannelTabs(cItem, url)
        elif "channel_home" == category:
            self.listChannelHome(cItem, url)
        elif category in ["channel", "channel_tab", "playlists"]:
            self.currList = self._prepareListItems(self.ytp.getVideosFromChannelList(url, category, page, cItem), defaultChannel)
            # a link to a tab the channel does not have: YouTube answers with Home, show the tabs it has
            if not self.currList and not self.ytp.isContinuationUrl(url):
                self.listChannelTabs(cItem, url)
        elif "playlist" == category:
            self.currList = self._prepareListItems(self.ytp.getVideosApiPlayList(url, category, page, cItem), defaultChannel)
        elif "traylist" == category:
            self.currList = self._prepareListItems(self.ytp.getVideosFromTraylist(url, category, page, cItem), defaultChannel)
        else:
            printDBG("YTlist.getVideos Error unknown category[%s]" % category)

    def listSearchResult(self, cItem, pattern, searchType):
        page = cItem.get("page", "1")
        url = cItem.get("url", "")

        if url:
            printDBG("URL search -----------> %s" % url)
            tmpList = self.ytp.getSearchResult(urllib_quote_plus(pattern), searchType, page, "search", config.plugins.iptvplayer.ytSortBy.value, url)
        else:
            tmpList = self.ytp.getSearchResult(urllib_quote_plus(pattern), searchType, page, "search", config.plugins.iptvplayer.ytSortBy.value)
        self._describeVideos(tmpList)

        for item in tmpList:
            item.update({"name": "category"})
            if "video" == item["type"]:
                self.watchedHelper.updateHostItemFlag(self, item, self._getWatchedKeyForItem)
                self.addVideo(item)
            elif "more" == item["type"]:
                item.update({"image_type": "NEXT"})
                self.addMore(item)
            else:
                if item["category"] in ["channel", "playlist", "movie", "traylist"]:
                    item["good_for_fav"] = True
                self.addDir(item)

    def getLinksForVideo(self, cItem):
        printDBG("Youtube.getLinksForVideo cItem[%s]" % cItem)

        sidecarEnabled = IsSidecarEnabled()
        mkvChaptersEnabled = config.plugins.iptvplayer.youtube_mkv_chapters.value
        cutsChaptersEnabled = config.plugins.iptvplayer.youtube_enigma2_cuts.value
        downloadChannelNameEnabled = config.plugins.iptvplayer.youtube_download_channel_name.value
        sidecarTxt = ""
        sidecarImg = ""
        channelName = ""

        workItem = dict(cItem)
        if re.search(r"/(?:shorts|live)/[A-Za-z0-9_-]{11}", workItem.get("url", "")):
            workItem["url"] = "https://www.youtube.com/watch?v=%s" % self._extractVideoId(workItem["url"])

        # NOTE: marking the item "started" happens later, in iptvplayerwidget.py's
        # playVideo() - not here. This method resolves links for both actually
        # streaming AND downloading, and can also fail/return nothing, so marking
        # here would (and used to) tag failed attempts and downloads as "started" too.

        try:
            if workItem.get("is_pagination", False) or workItem.get("type", "") == "more" or workItem.get("image_type", "") == "NEXT":
                printDBG("Youtube.getLinksForVideo skip pagination item")
                return []
        except Exception:
            printExc()

        if sidecarEnabled or mkvChaptersEnabled or cutsChaptersEnabled:
            sidecarTxt, sidecarImg = self._getSidecarData(workItem)

        if downloadChannelNameEnabled:
            printDBG("Youtube.getLinksForVideo channel field before extract[%s]" % workItem.get("channel", ""))
            channelName = self._extractChannelNameFromItem(workItem)
            printDBG("Youtube.getLinksForVideo channelName extracted[%s]" % channelName)

            if not channelName:
                channelName = workItem.get("channel", "") or ""
                channelName = ensure_str(channelName)

            if channelName in [_("Next page"), "Next page", "Nächste Seite"]:
                channelName = ""

        try:
            workItem["url"] = self._applySidecarMetaToUrl(workItem.get("url", ""), sidecarTxt, sidecarImg, sidecarEnabled, mkvChaptersEnabled, cutsChaptersEnabled, channelName)
        except Exception:
            printExc("Youtube.getLinksForVideo apply sidecar/meta to source url failed")

        urlTab = self.up.getVideoLinkExt(workItem["url"])
        urlTab = self._addSidecarMetaToUrlTab(urlTab, sidecarTxt, sidecarImg, sidecarEnabled, mkvChaptersEnabled, cutsChaptersEnabled, channelName)

        if config.plugins.iptvplayer.ytUseDF.value and 0 < len(urlTab):
            return [urlTab[0]]
        return urlTab

    def _replacePublishedLineInDesc(self, text, absolutePublished):
        printDBG("Youtube._replacePublishedLineInDesc")
        try:
            text = str(text or "")
            absolutePublished = str(absolutePublished or "").strip()

            if not text or not absolutePublished:
                return text
            # the short info of the list row has the date already (with time and age): no second one
            if any(line.strip().startswith(absolutePublished) for line in text.split("\n")):
                return text

            releaseLine = _("Release") + ": " + absolutePublished
            out = self._replaceOrInsertReleaseLine(text.split("\n"), releaseLine)
            return "\n".join(out)

        except Exception:
            printExc()

        return text

    def _replaceOrInsertReleaseLine(self, lines, releaseLine):
        # Swaps the first line that looks like a "published"/"streamed"
        # line for releaseLine; if none of the lines qualify, releaseLine
        # is inserted at the top instead.
        releaseLabels = [
            _("Release"),
            _("Published"),
            _("Streamed"),
            "Release",
            "Published",
            "Streamed",
            "Veröffentlicht",
            "Premiere",
            "Live",
        ]
        relPattern = re.compile(r"(" r"\b\d+\s+(second|seconds|minute|minutes|hour|hours|day|days|week|weeks|month|months|year|years)\s+ago\b|" r"\bvor\s+\d+\s+(sekunde|sekunden|minute|minuten|stunde|stunden|tag|tage|woche|wochen|monat|monate|jahr|jahre)\b|" r"\b\d+\s+(sekunde|sekunden|minute|minuten|stunde|stunden|tag|tage|woche|wochen|monat|monate|jahr|jahre)\s+zuvor\b" r")", re.IGNORECASE)
        streamedPattern = re.compile(r"\b(gestreamt|streamed|live übertragen|streamed live)\b", re.IGNORECASE)

        out = []
        replaced = False
        for line in lines:
            stripped = line.strip()
            if not stripped or replaced:
                out.append(line)
                continue

            if self._looksLikePublishedLine(line, releaseLabels, relPattern, streamedPattern):
                out.append(releaseLine)
                replaced = True
            else:
                out.append(line)

        if not replaced:
            out.insert(0, releaseLine)
            printDBG("Youtube._replacePublishedLineInDesc release line inserted")

        return out

    def _looksLikePublishedLine(self, line, releaseLabels, relPattern, streamedPattern):
        for label in releaseLabels:
            if not label:
                continue
            pattern = r"^.*?\b%s\b\s*:\s*[^\n\r]*$" % re.escape(label)
            if re.search(pattern, line, re.IGNORECASE):
                printDBG("Youtube._replacePublishedLineInDesc exact label replaced")
                return True

        if relPattern.search(line) or streamedPattern.search(line):
            printDBG("Youtube._replacePublishedLineInDesc relative-time line replaced")
            return True

        return False

    def _normalizePublishedDate(self, value):
        try:
            value = str(value or "").strip()
            if len(value) >= 10:
                return value[:10]
        except Exception:
            printExc()
        return str(value or "")

    def getArticleContent(self, cItem, forSidecar=False):
        # forSidecar: the text for the sidecar .txt / the player's chapters keeps every "|" of the description; on the
        # INFO page "|" breaks the line, there the channel name and the description get "/" instead
        printDBG("Youtube.getArticleContent START")
        retTab = []
        try:
            title = str(cItem.get("title", "") or "")
            shortText = str(self._getYouTubeInfoText(cItem) or "")
            icon = str(cItem.get("icon", "") or "")
            videoId = self._getVideoIdFromItem(cItem)
            channelName = self._getInitialChannelName(cItem)

            channelName, absolutePublished, text = self._enrichArticleFromWatchPage(videoId, channelName, shortText, not forSidecar)

            channelName = str(channelName or "")
            text = str(text or "")
            channelLine = channelName if forSidecar else channelName.replace("|", "/")
            # the short info of the list row starts with the channel already: not twice
            firstLines = [line.strip() for line in text.split("\n")[:3]]
            if channelName and channelLine.strip() not in firstLines and channelName.strip() not in firstLines:
                text = channelLine + "\n" + text

            richDescParams = self._buildArticleRichDescParams(absolutePublished, cItem, videoId, channelName)

            images = []
            if icon:
                images.append({"title": "", "url": strwithmeta(icon)})

            retTab.append(ArticleContent(title=title, text=text, images=images, richDescParams=richDescParams))
            printDBG("Youtube.getArticleContent END OK")
        except Exception:
            printDBG("Youtube.getArticleContent END EXCEPTION")
            printExc()

        return retTab

    def _getInitialChannelName(self, cItem):
        if cItem.get("channel", ""):
            return cItem.get("channel", "")
        if cItem.get("channel_title", ""):
            return cItem.get("channel_title", "")
        if cItem.get("context_title", ""):
            return cItem.get("context_title", "")
        return ""

    def _enrichArticleFromWatchPage(self, videoId, channelName, shortText, escapePipes=False):
        # Returns (channelName, absolutePublished, text): text starts as
        # shortText and gets the release line patched in / the full
        # description appended once the watch page data comes back.
        # escapePipes: "|" of the description as "/" (INFO page, see getArticleContent)
        text = shortText
        absolutePublished = ""
        if not videoId:
            return channelName, absolutePublished, text

        try:
            watchData = self.ytp._getWatchPageData(videoId)
            fullText = str(watchData.get("fullDescription", "") or "")
            if escapePipes:
                fullText = fullText.replace("|", "/")
            absolutePublished = self._normalizePublishedDate(watchData.get("absolutePublished", ""))
            parserChannelName = str(watchData.get("channelName", "") or "")

            if not channelName and parserChannelName:
                channelName = parserChannelName

            if absolutePublished:
                printDBG("Youtube.getArticleContent absolutePublished[%s]" % absolutePublished)
                shortText = self._replacePublishedLineInDesc(shortText, absolutePublished)
                text = shortText

            if fullText:
                printDBG("Youtube.getArticleContent fullText FOUND len[%s]" % len(fullText))
                if shortText:
                    text = shortText + "\n\n" + fullText
                else:
                    text = fullText
            else:
                printDBG("Youtube.getArticleContent fullText EMPTY")
        except Exception:
            printDBG("Youtube.getArticleContent _getWatchPageData EXCEPTION")
            printExc()

        return channelName, absolutePublished, text

    def _buildArticleRichDescParams(self, absolutePublished, cItem, videoId, channelName):
        richDescParams = {}
        if absolutePublished:
            richDescParams["published"] = absolutePublished
        elif cItem.get("time", ""):
            richDescParams["published"] = self._normalizePublishedDate(cItem.get("time", ""))

        if videoId:
            richDescParams["videoid"] = str(videoId or "")
        if channelName:
            richDescParams["channel_name"] = channelName
        return richDescParams

    def getFavouriteData(self, cItem):
        printDBG("Youtube.getFavouriteData")
        return json.dumps(cItem)

    def getLinksForFavourite(self, fav_data):
        printDBG("Youtube.getLinksForFavourite")
        links = []
        try:
            cItem = byteify(json.loads(fav_data))
            links = self.getLinksForVideo(cItem)
        except Exception:
            printExc()
            return self.getLinksForVideo({"url": fav_data})
        return links

    def setInitListFromFavouriteItem(self, fav_data):
        printDBG("Youtube.setInitListFromFavouriteItem")
        try:
            params = byteify(json.loads(fav_data))
        except Exception:
            params = {}
            printExc()
        self.addDir(params)
        return True

    def handleService(self, index, refresh=0, searchPattern="", searchType=""):
        printDBG("Youtube.handleService start")

        CBaseHostClass.handleService(self, index, refresh, searchPattern, searchType)

        name = self.currItem.get("name", "")
        category = self.currItem.get("category", "")
        printDBG("Youtube.handleService: ---------> name[%s], category[%s] " % (name, category))
        self.currList = []

        if None is name:
            self.listMainMenu()
        elif "auth_feed" == category:
            self.listAuthFeed(self.currItem)
        elif "no_feed" == category:
            self.listMainMenu()
        elif "from_file" == category:
            self.listCategory(self.currItem)
        elif category in ["channel", "channel_tab", "channel_home", "playlists", "playlist", "movie", "traylist"]:
            self.getVideos(self.currItem)
        elif category.startswith("feeds"):
            self.listFeeds(self.currItem)
        elif category == "sub_items":
            self.listSubItems(self.currItem)
        elif category in ["search", "search_next_page"]:
            cItem = dict(self.currItem)
            cItem.update({"search_item": False, "name": "category"})
            self.listSearchResult(cItem, searchPattern, searchType)
        elif category == "search_history":
            self.listsHistory({"name": "history", "category": "search"}, "desc")
        else:
            printExc()

        CBaseHostClass.endHandleService(self, index, refresh)

    def getSuggestionsProvider(self, index):
        printDBG("Youtube.getSuggestionsProvider")
        from Plugins.Extensions.IPTVPlayer.suggestions.google import SuggestionsProvider

        return SuggestionsProvider(True)


class IPTVHost(WatchedFlagHostMixin, CHostBase):

    def __init__(self):
        CHostBase.__init__(self, Youtube(), True, [CDisplayListItem.TYPE_VIDEO, CDisplayListItem.TYPE_AUDIO])
        self.cachedRet = None
        self.refreshAfterWatchedFlagChange = False
        self.watchedHelper = IPTVWatchedHelper('youtube')

    def getSearchTypes(self):
        return self.host.SEARCH_TYPES

    def canAddToUserLinks(self, Index=0):
        try:
            cItem = self.host.currList[Index]
            return self.host.userLinks.isChannelItem(cItem)
        except Exception:
            printExc()
        return False

    def addToUserLinks(self, session, Index=0):
        try:
            cItem = self.host.currList[Index]
            self.host.openAddCurrentItemToUserLinks(session, cItem)
            return True
        except Exception:
            printExc()
        return False

    def editUserLinks(self, session):
        try:
            self.host.openUserLinksEditor(session)
            return True
        except Exception:
            printExc()
        return False

    def withArticleContent(self, cItem):
        try:
            category = cItem.get("category", "")
            if category in ["video", "movie", "traylist"] or "video_id" in cItem or "watch?v=" in cItem.get("url", ""):
                return True
        except Exception:
            printExc()
        return False

    def getArticleContent(self, Index=0):
        printDBG("IPTVHost.getArticleContent")
        retCode = RetHost.OK
        retlist = []
        try:
            cItem = self.host.currList[Index]
            retlist = self.host.getArticleContent(cItem)
        except Exception:
            printExc()
            retCode = RetHost.ERROR
        return RetHost(retCode, value=retlist)

    def performCustomAction(self, privateData):
        ret = self.watchedHelper.performCustomAction(privateData)
        if ret.status == RetHost.OK:
            self.refreshAfterWatchedFlagChange = True
        return ret
