# -*- coding: utf-8 -*-
#
#  Konfigurator dla iptv 2013
#  autorzy: j00zek, samsamsam
#

###################################################
# LOCAL import
###################################################

from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc, \
                                                          IsExecutable, CFakeMoviePlayerOption, GetCookieDir, GetJSCacheDir, EXTEPLAYER3_PATH, \
                                                          GetSubtitlesDir, GetMovieMetaDataDir, RemoveDirContents, RemoveAllDirsIconsFromPath, \
                                                          GetSearchHistoryDir, GetFavouritesDir, GetWatchedDir, GetMoviePlayerPerHostDir, GetHostOrderDir, IsPathSafeToWipe, \
                                                          IsSameDir, IsSameOrSubDir, IsRealStoragePresent, FreeSpace, formatBytes, GetPluginDir, \
                                                          GetConfigDirStorageWarning, GetUserDataDirsInUse
from Plugins.Extensions.IPTVPlayer.components.configbase import ConfigBaseWidget
from Plugins.Extensions.IPTVPlayer.components.confighost import ConfigHostsMenu
from Plugins.Extensions.IPTVPlayer.components.iptvdirbrowser import IPTVDirectorySelectorWidget, IPTVFileSelectorWidget
from Plugins.Extensions.IPTVPlayer.components.configextmovieplayer import ConfigExtMoviePlayer
from Plugins.Extensions.IPTVPlayer import _, GRIDSUPPORT_NATIVE
from .iptvpin import IPTVPinWidget
from .asynccall import AsyncMethod
###################################################

###################################################
# FOREIGN import
###################################################
from os import path as os_path
import re

from Screens.ChoiceBox import ChoiceBox
from Screens.MessageBox import MessageBox

from Components.ActionMap import ActionMap
from Components.config import config, ConfigSelection, ConfigDirectory, getConfigListEntry, configfile
from Tools.BoundFunction import boundFunction
###################################################


###################################################
# Config options for HOST
###################################################
# The options themselves live in iptvconfig.py (loaded at enigma2 start by
# plugin.py); the names are passed on here for everything that imports them
# from this module.
from Plugins.Extensions.IPTVPlayer.components.iptvconfig import GetMoviePlayerName, ConfigPlayer, \
                                                                GetAlternativeProxyList, GetAlternativeProxyChoices, GetAlternativeProxyUrl, \
                                                                IsPluginBrowserEntryShown, IsExternalResolveAllowed, IsVidcoreResolvable, IsSidecarEnabled, \
                                                                GetConfigExpectedPin, IsMediaNamingNormalized, GetLocalPageSize, \
                                                                ConfigIPTVHostOnOff, GetListOfHostsNames  # noqa: F401


###################################################


def GetTorrentWarning():
    # shown when torrent playback is switched on - on the receiver as a yes/no question, in the web interface as a notice
    return _("Torrents are peer-to-peer: while a torrent plays, the receiver connects to other users and your IP address is visible to them. "
             "Depending on your country, downloading or sharing copyrighted content through torrents may be illegal - you alone are "
             "responsible for what you play. Upload to other peers stays off unless you switch it on.\n\n"
             "TorrServer itself is not part of E2iPlayer, it has to be installed separately.")


def GetExternalResolveWarning():
    # shown when "Allow external link-decryption service" is switched on, GetExternalResolveQuestion() has to be confirmed then
    return _("The resolvers 'VidCore', 'VidUp' and 'VidFast' decrypt their links "
             "on the receiver when the package 'quickjs' is installed. This option "
             "is only a fallback for receivers without it, or when that fails.\n\n"
             "With this option ON, every time such a fallback is needed E2iPlayer "
             "sends the site's encrypted stream token - which contains the "
             "TMDb id of the movie or episode you are opening - to the "
             "third-party web service enc-dec.app (operated by a private "
             "individual). That server then sees the id and your IP address "
             "on each play. Nothing else is transmitted, and it is only used "
             "for these three resolvers.\n\n"
             "Leave this OFF if you do not want that. The other resolvers "
             "(VidEasy, VidLink, Peachify, vidrock, VidNest, ...) decrypt "
             "their links on the receiver and are not affected.")


def GetExternalResolveQuestion():
    return _("Send data to enc-dec.app on every link resolve?")


# what the settings screens and the web interface tell the user after a change of one of these options
RESTART_OPTIONS = ('IPTVWebIterface', 'showinPluginBrowser', 'showinextensions', 'showinMainMenu', 'showinSystemMenu', 'plugin_autostart',
                   'plugin_autostart_method', 'force_legacy_grid')
# read when E2iPlayer is opened, no GUI restart needed
REOPEN_OPTIONS = ('disable_live', 'pluginProtectedByPin', 'skin', 'skinforceinternal', 'skinforceallinternal')


def GetNoStorageWarning(cfgItem, path):
    # same check as the start of E2iPlayer (IPTVPlayerWidget), which would silently switch such a folder back -
    # e.g. /media/hdd without a mounted HDD is only an empty folder in a tiny tmpfs; '' when the folder is fine
    cp = config.plugins.iptvplayer
    if cfgItem is cp.torrserver_cache_dir:
        # libs/torrserver.py keeps the cache in RAM while the folder has no storage behind it
        if IsRealStoragePresent(path):
            return ''
        return _('There is no storage device under "%s". TorrServer keeps its cache in RAM until a HDD or USB stick is mounted there.') % path
    if cfgItem is cp.ConfigDir:
        # nothing is copied to a newly chosen folder
        hint = ''
        if not os_path.isdir(os_path.join(path, 'IPTVFavourites')):
            hint = _('The favourites, watched status, search history, movie player preferences and host order are not moved to the new folder. To keep them, copy the content of the old folder there yourself.')
        return '\n\n'.join(text for text in (GetConfigDirStorageWarning(path), hint) if text)
    if cfgItem is cp.bufferingPath:
        fallbackDir = cp.TmpDir.value
    elif cfgItem is cp.CacheDir:
        fallbackDir = GetPluginDir('cache/')
    else:
        return ''
    if IsSameDir(path, fallbackDir) or IsRealStoragePresent(path):
        return ''
    printDBG('Storage: chosen folder [%s] has no real storage, it will be switched back to [%s] at the next start' % (path, fallbackDir))
    # a path typed in the web interface may not exist yet - FreeSpace() would log a traceback for it
    freeSpace = FreeSpace(path, requiredSpace=None, unitDiv=1) if os_path.isdir(path) else 0
    return _('There is no storage device under "%s" (%s free). E2iPlayer will switch this folder back to "%s" at the next start.\nPlease choose a folder on a mounted HDD or USB stick.') % (path, formatBytes(freeSpace), fallbackDir)


def GetOskOwnModelConfigList(indent=True):
    # the "Own model" keyboard's own options - shared by ConfigMenu's
    # "Grundkonfiguration" section (indented, nested under "Virtual Keyboard
    # type") and E2iVKQuickSettings (the keyboard's own MENU -> Settings
    # screen, shown standalone since that screen only exists while the "own"
    # model is already active) so both stay in sync
    #
    # The indent is purely presentational, so it's applied to the already-
    # translated result instead of being baked into the msgid - that used to
    # be the case (msgid "    Show suggestions") and every .po's msgstr had
    # the same 4 spaces baked in too, so this only works untranslated for
    # E2iVKQuickSettings (indent=False) before now. Migrated all 12 locales'
    # existing translations onto the unindented msgid instead of leaving
    # them stuck on a dead, presentation-specific key.
    prefix = '    ' if indent else ''
    list = []
    list.append(getConfigListEntry(prefix + _("Background color"), config.plugins.iptvplayer.osk_background_color))
    list.append(getConfigListEntry(prefix + _("Show suggestions"), config.plugins.iptvplayer.osk_allow_suggestions))
    list.append(getConfigListEntry(prefix + _("Default suggestions provider"), config.plugins.iptvplayer.osk_default_suggestions))
    list.append(getConfigListEntry(prefix + _("Allow host to override suggestions provider"), config.plugins.iptvplayer.osk_allow_host_suggestions))
    list.append(getConfigListEntry(prefix + _("Show search history"), config.plugins.iptvplayer.osk_allow_search_history))
    list.append(getConfigListEntry(prefix + _("Show flags"), config.plugins.iptvplayer.osk_show_flags))
    list.append(getConfigListEntry(prefix + _("Font size offset"), config.plugins.iptvplayer.osk_font_size_offset))
    list.append(getConfigListEntry(prefix + _("Text field alignment"), config.plugins.iptvplayer.osk_searchfield_align))
    return list


def GetOskConfigList():
    list = []
    list.append(getConfigListEntry(_("Virtual Keyboard type"), config.plugins.iptvplayer.osk_type))
    if config.plugins.iptvplayer.osk_type.value in ('', 'own'):
        list.append(getConfigListEntry('    ' + _("Numeric keypad for numbers"), config.plugins.iptvplayer.osk_numpad))
    if config.plugins.iptvplayer.osk_type.value == 'own':
        list.extend(GetOskOwnModelConfigList(indent=True))
    return list


class E2iVKQuickSettings(ConfigBaseWidget):
    def __init__(self, session):
        self.list = []
        ConfigBaseWidget.__init__(self, session)

    def layoutFinished(self):
        ConfigBaseWidget.layoutFinished(self)
        self.setTitle(_("E2iPlayer - keyboard settings"))

    def runSetup(self):
        self.list = GetOskOwnModelConfigList(indent=False)
        ConfigBaseWidget.runSetup(self)

    def getSubOptionsList(self):
        return []

    def keyDefaults(self):
        # ConfigBaseWidget's own keyDefaults() is a no-op stub; ConfigMenu
        # overrides it for the full settings list, this does the same but
        # scoped to just the keyboard options shown here.
        def keyDefaultsConfirm(result):
            if result:
                self.resetToDefaults(lambda: GetOskOwnModelConfigList(indent=False))
        message = _("Are you sure you want to reset all settings to their default values?")
        self.session.openWithCallback(keyDefaultsConfirm, MessageBox, text=message, type=MessageBox.TYPE_YESNO, default=False)


class ConfigMenu(ConfigBaseWidget):

    HAS_BLUE_KEY = True
    HAS_INFO_KEY = True

    def __init__(self, session):
        printDBG("ConfigMenu.__init__ -------------------------------")
        self.list = []
        # category view: the screen starts on the list of categories (_section None) and OK opens one
        # of them (_section = its index in getSections()), EXIT goes back. The view is remembered per
        # build so runSetup() can keep the cursor where it is when it only rebuilds the same view.
        self._categoryView = config.plugins.iptvplayer.configMenuView.value == "categories"
        self._section = None
        self._builtView = None
        ConfigBaseWidget.__init__(self, session)
        # "<" / ">" (KEY_PREVIOUS / KEY_NEXT) page through the categories, LEFT/RIGHT stay reserved
        # for changing the value of the selected row
        self["sectionActions"] = ActionMap(["IPTVPlayerConfigActions"],
            {
                "prevSection": self.keyPrevSection,
                "nextSection": self.keyNextSection,
            }, -2)
        # BLUE searches the settings, INFO opens the info screen (BLUE did that before)
        self["infoActions"] = ActionMap(["IPTVPlayerListActions"], {"info": self.keyInfo}, -2)
        try:
            self["key_blue"].setText(_("Search"))
        except Exception:
            printExc()
        self.restartOptionsValues = self._getOptionsValues(RESTART_OPTIONS)
        self.reopenOptionsValues = self._getOptionsValues(REOPEN_OPTIONS)

    def __del__(self):
        printDBG("ConfigMenu.__del__ -------------------------------")

    def layoutFinished(self):
        ConfigBaseWidget.layoutFinished(self)
        self._updateTitle()

    def _updateTitle(self):
        if self._section is None:
            self.setTitle(_("E2iPlayer - settings"))
        else:
            sections = ConfigMenu.getSections()
            self.setTitle("E2iPlayer - < %s > (%d/%d)" % (ConfigMenu.getSectionLabel(sections[self._section][1]), self._section + 1, len(sections)))

    @staticmethod
    def getSectionLabel(header):
        # "----- BASIC CONFIGURATION -----" -> "Basic Configuration"
        return header.strip("- ").title()

    def _inOverview(self):
        return self._categoryView and self._section is None

    def keyInfo(self):
        try:
            from Plugins.Extensions.IPTVPlayer.components.iptvplayerinfoview import OpenInfoView
            OpenInfoView(self.session)
        except Exception:
            printExc()

    def keyBlue(self):
        self.openSearch()

    @staticmethod
    def getAllSearchRows():
        # every section's rows, not only the ones on screen (category view). Rows of a switched-off
        # parent option are not built by the fillers, so they are not found either - the same rows
        # the screen itself would show
        rows = []
        for sectionIndex, (sectionId, header, fill) in enumerate(ConfigMenu.getSections()):
            sectionRows = []
            fill(sectionRows)
            where = ConfigMenu.getSectionLabel(header)
            rows.extend((row[0].strip(), where, sectionIndex, row[1]) for row in sectionRows if len(row) > 1)
        return rows

    def getSearchRows(self):
        return ConfigMenu.getAllSearchRows()

    def showSearchRow(self, sectionIndex, label, item):
        if self._categoryView and self._section != sectionIndex:
            self._section = sectionIndex
            self.runSetup()
        ConfigBaseWidget.showSearchRow(self, sectionIndex, label, item)

    @staticmethod
    def _fillBasic(list):
        list.append(getConfigListEntry(_("Settings screen layout"), config.plugins.iptvplayer.configMenuView))
        list.append(getConfigListEntry(_("Initialize web interface"), config.plugins.iptvplayer.IPTVWebIterface))
        list.append(getConfigListEntry(_("Show IPTVPlayer in plugin browser"), config.plugins.iptvplayer.showinPluginBrowser))
        list.append(getConfigListEntry(_("Show IPTVPlayer in extension list (blue button)"), config.plugins.iptvplayer.showinextensions))
        list.append(getConfigListEntry(_("Show IPTVPlayer in main menu"), config.plugins.iptvplayer.showinMainMenu))
        list.append(getConfigListEntry(_("Show E2iPlayer settings in system menu"), config.plugins.iptvplayer.showinSystemMenu))
        list.append(getConfigListEntry(_("E2iPlayer auto start at Enigma2 start"), config.plugins.iptvplayer.plugin_autostart))
        if config.plugins.iptvplayer.plugin_autostart.value:
            list.append(getConfigListEntry(_("Auto start method"), config.plugins.iptvplayer.plugin_autostart_method))
        list.append(getConfigListEntry(_("Open at plugin start"), config.plugins.iptvplayer.start_host))
        list.append(getConfigListEntry(_("Disable live at plugin start"), config.plugins.iptvplayer.disable_live))
        list.append(getConfigListEntry(_("Use the PyCurl for HTTP(S) requests"), config.plugins.iptvplayer.usepycurl))

    @staticmethod
    def _fillKeyboard(list):
        list.extend(GetOskConfigList())
        list.append(getConfigListEntry(_("T9 letter jump in lists"), config.plugins.iptvplayer.enableT9MainList))
        list.append(getConfigListEntry("    ===== " + _("Search").upper() + " =====",))
        list.append(getConfigListEntry("    " + _("Remember last search entry"), config.plugins.iptvplayer.osk_remember_last_search))
        list.append(getConfigListEntry("    " + _("Remember last search history selection"), config.plugins.iptvplayer.rememberHistorySelection))
        list.append(getConfigListEntry("    " + _("The number of items in the search history"), config.plugins.iptvplayer.search_history_size))

    @staticmethod
    def _fillService(list):
        list.append(getConfigListEntry(_("Services configuration"), config.plugins.iptvplayer.fakeHostsList))
        list.append(getConfigListEntry(_("Allow watched flag to be set"), config.plugins.iptvplayer.favourites_use_watched_flag))
        if config.plugins.iptvplayer.favourites_use_watched_flag.value:
            list.append(getConfigListEntry("    " + _("The color of the viewed item"), config.plugins.iptvplayer.watched_item_color))
            list.append(getConfigListEntry("    " + _("The color of the started item"), config.plugins.iptvplayer.started_item_color))
        list.append(getConfigListEntry(_("Mark downloaded items"), config.plugins.iptvplayer.mark_downloaded_items))
        if config.plugins.iptvplayer.mark_downloaded_items.value:
            list.append(getConfigListEntry("    " + _("The color of the downloaded item"), config.plugins.iptvplayer.downloaded_item_color))
        list.append(getConfigListEntry(_("Mark favourite items"), config.plugins.iptvplayer.mark_favourite_items))
        if config.plugins.iptvplayer.mark_favourite_items.value:
            list.append(getConfigListEntry("    " + _("The color of the favourite item"), config.plugins.iptvplayer.favourite_item_color))
        list.append(getConfigListEntry(_("Colored text in titles and descriptions"), config.plugins.iptvplayer.use_colors))
        list.append(getConfigListEntry("https://vk.com/ " + _("login"), config.plugins.iptvplayer.vkcom_login))
        list.append(getConfigListEntry("https://vk.com/ " + _("password"), config.plugins.iptvplayer.vkcom_password))
        list.append(getConfigListEntry("https://1fichier.com/ " + _("e-mail"), config.plugins.iptvplayer.fichiercom_login))
        list.append(getConfigListEntry("https://1fichier.com/ " + _("password"), config.plugins.iptvplayer.fichiercom_password))

    @staticmethod
    def _fillMetadata(list):
        # libs/moviemeta.py: details on the info screen of hosts which support it, the
        # services are asked in this order until one knows the title
        cp = config.plugins.iptvplayer
        list.append(getConfigListEntry(_("Language of the details (TMDb, IMDb)"), cp.meta_language))
        list.append(getConfigListEntry(_("Use TMDb"), cp.meta_tmdb))
        if cp.meta_tmdb.value:
            list.append(getConfigListEntry("    " + _("TMDb API key (free at themoviedb.org)"), cp.meta_tmdb_apikey))
        list.append(getConfigListEntry(_("Use IMDb (no key)"), cp.meta_imdb))
        list.append(getConfigListEntry(_("Use TVmaze for series (no key, English)"), cp.meta_tvmaze))
        list.append(getConfigListEntry(_("Use Cinemeta (no key, English)"), cp.meta_cinemeta))
        list.append(getConfigListEntry(_("Use OMDb"), cp.meta_omdb))
        if cp.meta_omdb.value:
            list.append(getConfigListEntry("    " + _("OMDb API key (free at omdbapi.com)"), cp.meta_omdb_apikey))
        list.append(getConfigListEntry(_("Use 16:9 pictures (per episode) instead of the portrait poster"), cp.meta_images_169))
        # MENU -> "Trailer" (components/iptvtrailer.py): TMDb with the key above, else a YouTube search
        list.append(getConfigListEntry(_("Trailer language"), cp.trailer_language))
        list.append(getConfigListEntry(_("Words added to the trailer search (empty = automatic)"), cp.trailer_search_suffix))
        list.append(getConfigListEntry(_("Play the first trailer at once"), cp.trailer_autoplay))

    @staticmethod
    def _fillSecurity(list):
        list.append(getConfigListEntry(_("Pin protection for plugin"), config.plugins.iptvplayer.pluginProtectedByPin))
        list.append(getConfigListEntry(_("Pin protection for configuration"), config.plugins.iptvplayer.configProtectedByPin))
        if config.plugins.iptvplayer.configProtectedByPin.value:
            list.append(getConfigListEntry("    " + _("Use own pin for configuration"), config.plugins.iptvplayer.configOwnPin))
        # the player pin: also the pin of every protected host without an own one
        list.append(getConfigListEntry(_("Set pin code"), config.plugins.iptvplayer.fakePin))
        if config.plugins.iptvplayer.configProtectedByPin.value and config.plugins.iptvplayer.configOwnPin.value:
            list.append(getConfigListEntry("    " + _("Set own configuration pin code"), config.plugins.iptvplayer.fakeConfigPin))
        # the PIN protection of a host itself is set in that host's settings
        list.append(getConfigListEntry(_("Remember a host's pin until E2iPlayer is closed"), config.plugins.iptvplayer.host_pin_remember))
        list.append(getConfigListEntry(_("https - validate SSL certificates"), config.plugins.iptvplayer.httpssslcertvalidation))
        list.append(getConfigListEntry(_("Allow external link-decryption service (enc-dec.app)"), config.plugins.iptvplayer.allow_external_resolve))

    @staticmethod
    def _fillSkin(list):
        # grouped below sub-headings (same "    ===== X =====" rows as the storage / download / captcha sections)
        list.append(getConfigListEntry("    ===== " + _("General").upper() + " =====",))
        list.append(getConfigListEntry(_("Skin"), config.plugins.iptvplayer.skin))
        list.append(getConfigListEntry(_("Force internal skin: all E2iPlayer screens"), config.plugins.iptvplayer.skinforceallinternal))
        if not config.plugins.iptvplayer.skinforceallinternal.value:
            list.append(getConfigListEntry(_("Force internal skin: main screen only"), config.plugins.iptvplayer.skinforceinternal))
        list.append(getConfigListEntry(_("Show clock in header"), config.plugins.iptvplayer.show_header_clock))
        list.append(getConfigListEntry(_("TV picture in the menus (MiniTV)"), config.plugins.iptvplayer.minitv_menus))
        if config.plugins.iptvplayer.disable_live.value:
            # no service runs then, skinchrome.miniTvEnabled() keeps MiniTV off
            list.append(getConfigListEntry("    " + _('No effect while "%s" is on') % _("Disable live at plugin start"),))
        list.append(getConfigListEntry("    ===== " + _("Lists").upper() + " =====",))
        list.append(getConfigListEntry(_("List font size"), config.plugins.iptvplayer.list_font_size))
        list.append(getConfigListEntry(_("Display thumbnails"), config.plugins.iptvplayer.showcover))
        if config.plugins.iptvplayer.showcover.value:
            list.append(getConfigListEntry("    " + _("Poster grid for lists with pictures"), config.plugins.iptvplayer.poster_grid))
            if config.plugins.iptvplayer.poster_grid.value:
                list.append(getConfigListEntry("        " + _("Number of rows"), config.plugins.iptvplayer.poster_grid_rows))
        list.append(getConfigListEntry(_("Rows per page of long seasons and lists"), config.plugins.iptvplayer.local_page_size))
        # the player's INFO pages and the INFO page of a list share the background / backdrop settings
        list.append(getConfigListEntry("    ===== " + _("Player & INFO pages").upper() + " =====",))
        list.append(getConfigListEntry(_("Player Skin"), config.plugins.iptvplayer.extplayer_skin))
        list.append(getConfigListEntry("    " + _("INFO key in the player"), config.plugins.iptvplayer.extplayer_info_key))
        list.append(getConfigListEntry("    " + _("Background of the INFO panels"), config.plugins.iptvplayer.infopanel_background))
        list.append(getConfigListEntry(_("Video player OSD clock format"), config.plugins.iptvplayer.extplayer_infobanner_clockformat))
        list.append(getConfigListEntry(_("Backdrop (fanart)"), config.plugins.iptvplayer.backdrop))
        if config.plugins.iptvplayer.backdrop.value != "off":
            list.append(getConfigListEntry("    " + _("Backdrop when the film is paused"), config.plugins.iptvplayer.backdrop_pause))
        # list.append(getConfigListEntry(_("Graphic services selector"), config.plugins.iptvplayer.ListaGraficzna))
        # if config.plugins.iptvplayer.ListaGraficzna.value is True:
        list.append(getConfigListEntry("    ===== " + _("Hosts list").upper() + " =====",))
        list.append(getConfigListEntry(_("Hosts list type"), config.plugins.iptvplayer.hostsListType))
        list.append(getConfigListEntry("    " + _("Enable hosts groups"), config.plugins.iptvplayer.group_hosts))
        # also in the grid view: search results and "Select hosts for this folder..." are lists
        list.append(getConfigListEntry("    " + _("Host titles in lists"), config.plugins.iptvplayer.host_list_titles))
        if config.plugins.iptvplayer.hostsListType.value == "G":
            list.append(getConfigListEntry("    " + _("Service icon size"), config.plugins.iptvplayer.IconsSize))
            if GRIDSUPPORT_NATIVE:
                # the older icon grid (rows/columns below) on an image with the native grid list - after a GUI restart
                list.append(getConfigListEntry("    " + _("Force legacy grid"), config.plugins.iptvplayer.force_legacy_grid))
        # rows/columns: both icon grids (the native one shrinks its cells when the count does not fit)
        if config.plugins.iptvplayer.hostsListType.value == "G":
            list.append(getConfigListEntry("    " + _("Number of rows"), config.plugins.iptvplayer.numOfRow))
            list.append(getConfigListEntry("    " + _("Number of columns"), config.plugins.iptvplayer.numOfCol))
        # sub-heading like the storage / download / captcha sections; "LCD / VFD" reads the same in every language
        list.append(getConfigListEntry("    ===== LCD / VFD =====",))
        list.append(getConfigListEntry(_("Show E2iPlayer on the display"), config.plugins.iptvplayer.extplayer_summary))
        if config.plugins.iptvplayer.extplayer_summary.value != "no":
            list.append(getConfigListEntry("    " + _("Cover on the LCD"), config.plugins.iptvplayer.lcd_cover))
            if config.plugins.iptvplayer.lcd_cover.value:
                list.append(getConfigListEntry("        " + _("Cover size"), config.plugins.iptvplayer.lcd_cover_size))
                list.append(getConfigListEntry("        " + _("Cover picture on the LCD"), config.plugins.iptvplayer.lcd_cover_fit))
            list.append(getConfigListEntry("    " + _("LCD font size"), config.plugins.iptvplayer.lcd_font_size))
            list.append(getConfigListEntry("    " + _("Time on the LCD (player)"), config.plugins.iptvplayer.lcd_time_format))
            list.append(getConfigListEntry("    " + _("Long titles on the LCD"), config.plugins.iptvplayer.lcd_long_titles))
            if config.plugins.iptvplayer.lcd_long_titles.value == 'scroll':
                list.append(getConfigListEntry("        " + _("Scrolling title runs (then it stands still)"), config.plugins.iptvplayer.lcd_title_runs))
            # only the settings of the chosen layout
            coverSize = config.plugins.iptvplayer.lcd_cover_size.value if config.plugins.iptvplayer.lcd_cover.value else ''
            if coverSize in ('poster', 'side'):
                list.append(getConfigListEntry("        " + _("Large cover: size of the title line"), config.plugins.iptvplayer.lcd_poster_title))
            if coverSize == 'poster':
                list.append(getConfigListEntry("        " + _("Large cover: size of the times below the bar"), config.plugins.iptvplayer.lcd_poster_time))
            if coverSize == 'side':
                list.append(getConfigListEntry("        " + _("Large cover, info on the right: title"), config.plugins.iptvplayer.lcd_side_title))
                rowLabels = (_("Large cover, info on the right: row 1"), _("Large cover, info on the right: row 2"),
                             _("Large cover, info on the right: row 3"), _("Large cover, info on the right: row 4"))
                for idx, label in enumerate(rowLabels, 1):
                    row = getattr(config.plugins.iptvplayer, 'lcd_side_row%d' % idx)
                    list.append(getConfigListEntry("        " + label, row))
                    if row.value != 'none':
                        list.append(getConfigListEntry("            " + _("Size"), getattr(config.plugins.iptvplayer, 'lcd_side_size%d' % idx)))
                list.append(getConfigListEntry("        " + _("Large cover, info on the right: labels"), config.plugins.iptvplayer.lcd_side_labels))
                list.append(getConfigListEntry("        " + _("Large cover, info on the right: alignment"), config.plugins.iptvplayer.lcd_side_align))
                list.append(getConfigListEntry("        " + _("Large cover, info on the right: lines"), config.plugins.iptvplayer.lcd_side_lines))
            list.append(getConfigListEntry("    " + _("Progress bar color on the LCD"), config.plugins.iptvplayer.lcd_bar_color))
            list.append(getConfigListEntry("    " + _("Progress bar frame on the LCD"), config.plugins.iptvplayer.lcd_bar_frame))

    @staticmethod
    def _fillProxies(list):
        for slot, label, cfg in GetAlternativeProxyList():
            list.append(getConfigListEntry(label, cfg))

    @staticmethod
    def _fillStorage(list):
        list.append(getConfigListEntry(_("Folder for cache data"), config.plugins.iptvplayer.CacheDir))
        list.append(getConfigListEntry(_("Folder for temporary data"), config.plugins.iptvplayer.TmpDir))
        list.append(getConfigListEntry(_("Folder for config data"), config.plugins.iptvplayer.ConfigDir))
        list.append(getConfigListEntry(_("Detail/expert mode"), config.plugins.iptvplayer.storageExpertMode))
        if config.plugins.iptvplayer.storageExpertMode.value:
            # a one-element row cannot be coloured: indent + "=====" framing + upper case mark a sub-heading
            list.append(getConfigListEntry("    ===== " + _("Cache").upper() + " =====",))
            list.append(getConfigListEntry("    " + _("Delete cookies cache after (days, 0 = never)"), config.plugins.iptvplayer.cookiesCacheDeleteAfterDays))
            list.append(getConfigListEntry("    " + _("Delete cookies cache now"), config.plugins.iptvplayer.fakeCookiesCacheDelete))
            list.append(getConfigListEntry("    " + _("Delete JS cache after (days, 0 = never)"), config.plugins.iptvplayer.jsCacheDeleteAfterDays))
            list.append(getConfigListEntry("    " + _("Delete JS cache now"), config.plugins.iptvplayer.fakeJSCacheDelete))
            list.append(getConfigListEntry("    " + _("Delete subtitles cache after (days, 0 = never)"), config.plugins.iptvplayer.subtitlesCacheDeleteAfterDays))
            list.append(getConfigListEntry("    " + _("Delete subtitles cache now"), config.plugins.iptvplayer.fakeSubtitlesCacheDelete))
            list.append(getConfigListEntry("    " + _("Delete movie metadata cache after (days, 0 = never)"), config.plugins.iptvplayer.movieMetaDataCacheDeleteAfterDays))
            list.append(getConfigListEntry("    " + _("Delete movie metadata cache now"), config.plugins.iptvplayer.fakeMovieMetaDataCacheDelete))
            list.append(getConfigListEntry("    " + _("Remove thumbnails"), config.plugins.iptvplayer.deleteIcons))
            list.append(getConfigListEntry("    " + _("Delete thumbnails cache now"), config.plugins.iptvplayer.fakeIconsCacheDelete))
            list.append(getConfigListEntry("    " + _("Delete all cache files now"), config.plugins.iptvplayer.fakeAllCacheDelete))
            list.append(getConfigListEntry("    ===== " + _("Config").upper() + " =====",))
            list.append(getConfigListEntry("    " + _("Delete movie player preferences now"), config.plugins.iptvplayer.fakeMoviePlayerDelete))
            list.append(getConfigListEntry("    " + _("Delete host order and groups now"), config.plugins.iptvplayer.fakeHostOrderDelete))
            list.append(getConfigListEntry("    " + _("Delete search history now"), config.plugins.iptvplayer.fakeSearchHistoryDelete))
            list.append(getConfigListEntry("    " + _("Delete favourites and watched status now"), config.plugins.iptvplayer.fakeFavouritesDelete))
            list.append(getConfigListEntry("    " + _("Delete all config files now"), config.plugins.iptvplayer.fakeAllConfigDelete))

    @staticmethod
    def _fillBuffering(list):
        list.append(getConfigListEntry(_("[HTTP] buffering"), config.plugins.iptvplayer.buforowanie))
        list.append(getConfigListEntry(_("[HLS/M3U8] buffering"), config.plugins.iptvplayer.buforowanie_m3u8))
        if config.plugins.iptvplayer.buforowanie_m3u8.value:
            list.append(getConfigListEntry("    " + _("[HLS/M3U8] live stream starts behind live"), config.plugins.iptvplayer.hlsdlLiveStartOffset))
        list.append(getConfigListEntry(_("[RTMP] buffering (rtmpdump required)"), config.plugins.iptvplayer.buforowanie_rtmp))
        if config.plugins.iptvplayer.buforowanie.value or config.plugins.iptvplayer.buforowanie_m3u8.value or config.plugins.iptvplayer.buforowanie_rtmp.value:
            list.append(getConfigListEntry("    " + _("Video buffer size [MB]"), config.plugins.iptvplayer.requestedBuffSize))
            list.append(getConfigListEntry("    " + _("Audio buffer size [KB]"), config.plugins.iptvplayer.requestedAudioBuffSize))
            list.append(getConfigListEntry(_("Buffering location"), config.plugins.iptvplayer.bufferingPath))

    @staticmethod
    def _fillDownloading(list):
        list.append(getConfigListEntry("    ===== " + _("Download manager").upper() + " =====",))
        list.append(getConfigListEntry("    " + _("Downloads location"), config.plugins.iptvplayer.DownloadsDir))
        list.append(getConfigListEntry("    " + _("Start download manager per default"), config.plugins.iptvplayer.IPTVDMRunAtStart))
        list.append(getConfigListEntry("    " + _("Show download manager after adding new item"), config.plugins.iptvplayer.IPTVDMShowAfterAdd))
        list.append(getConfigListEntry("    " + _("Number of downloaded files simultaneously"), config.plugins.iptvplayer.IPTVDMMaxDownloadItem))
        list.append(getConfigListEntry("    " + _("Pause between the batch lookups of one host [s]"), config.plugins.iptvplayer.IPTVDMBatchPause))
        list.append(getConfigListEntry("    " + _("Program for file downloads (HTTP/FTP)"), config.plugins.iptvplayer.http_downloader))
        list.append(getConfigListEntry("    " + _("File format of DASH (MPD) downloads"), config.plugins.iptvplayer.dash_out_container))
        list.append(getConfigListEntry("    " + _("File format of HLS (M3U8) downloads"), config.plugins.iptvplayer.hls_out_container))
        list.append(getConfigListEntry("    " + _("File format of single video files (FFmpeg)"), config.plugins.iptvplayer.file_out_container))
        list.append(getConfigListEntry("    " + _("All audio tracks of an HLS stream into the file"), config.plugins.iptvplayer.download_all_audio))
        list.append(getConfigListEntry("    " + _("Subtitles"), config.plugins.iptvplayer.download_subtitles))
        if config.plugins.iptvplayer.download_subtitles.value != "off":
            list.append(getConfigListEntry("        " + _("Subtitle languages"), config.plugins.iptvplayer.download_subtitles_lang))
        list.append(getConfigListEntry("    " + _("Show download notification"), config.plugins.iptvplayer.IPTVDMShowNotification))
        if config.plugins.iptvplayer.IPTVDMShowNotification.value:
            list.append(getConfigListEntry("        " + _("Download notification duration"), config.plugins.iptvplayer.IPTVDMNotificationDuration))
        list.append(getConfigListEntry("    ===== " + _("Files").upper() + " =====",))
        list.append(getConfigListEntry("    " + _("Create sidecar files (.txt/.jpg)"), config.plugins.iptvplayer.sidecar_enabled))
        list.append(getConfigListEntry("    " + _("Normalize item / file names (Show - SxxExx - Title)"), config.plugins.iptvplayer.normalize_media_names))

    @staticmethod
    def _fillCaptcha(list):
        list.append(getConfigListEntry("    ===== " + _("Solver").upper() + " =====",))
        list.append(getConfigListEntry("    " + _("Default captcha bypass"), config.plugins.iptvplayer.captcha_bypass))
        list.append(getConfigListEntry("    " + _("MyE2i extension: increase security"), config.plugins.iptvplayer.mye2i_security))
        list.append(getConfigListEntry("    " + _("MyE2i: offer to open the page in (Android)"), config.plugins.iptvplayer.mye2i_browser))
        if config.plugins.iptvplayer.mye2i_browser.value == "custom":
            list.append(getConfigListEntry("        " + _("Launcher URI ({url} or {address} = address of the box)"), config.plugins.iptvplayer.mye2i_launcher_uri))
        list.append(getConfigListEntry("    " + _("MyE2i: close the start page when done"), config.plugins.iptvplayer.mye2i_close_start_page))
        list.append(getConfigListEntry("    ===== " + _("Accounts & API keys").upper() + " =====",))
        # list.append(getConfigListEntry(_("Captcha solver order"), config.plugins.iptvplayer.captcha_bypass_order))
        # list.append(getConfigListEntry(_("Captcha bypass free service"), config.plugins.iptvplayer.captcha_bypass_free))
        # list.append(getConfigListEntry(_("Captcha bypass paid service"), config.plugins.iptvplayer.captcha_bypass_pay))
        # if config.plugins.iptvplayer.captcha_bypass_pay.value == "9kw.eu":
        list.append(getConfigListEntry("    https://9kw.eu/ " + _("API Key"), config.plugins.iptvplayer.api_key_9kweu))
        # if config.plugins.iptvplayer.captcha_bypass_pay.value == "2captcha.com":
        list.append(getConfigListEntry("    https://2captcha.com/ " + _("API Key"), config.plugins.iptvplayer.api_key_2captcha))
        list.append(getConfigListEntry("    https://deathbycaptcha.com/ " + _("login"), config.plugins.iptvplayer.deathbycaptcha_login))
        list.append(getConfigListEntry("    https://deathbycaptcha.com/ " + _("password"), config.plugins.iptvplayer.deathbycaptcha_password))
        list.append(getConfigListEntry("    " + _("%s e-mail") % ('My JDownloader'), config.plugins.iptvplayer.myjd_login))
        list.append(getConfigListEntry("    " + _("%s password") % ('My JDownloader'), config.plugins.iptvplayer.myjd_password))
        list.append(getConfigListEntry("    " + _("%s device name") % ('My JDownloader'), config.plugins.iptvplayer.myjd_jdname))

    @staticmethod
    def _fillSubtitles(list):
        list.append(getConfigListEntry(_("Use subtitles parser extension if available"), config.plugins.iptvplayer.useSubtitlesParserExtension))
        list.append(getConfigListEntry("https://subsource.net/ " + _("API Key"), config.plugins.iptvplayer.subsourceapi))
        list.append(getConfigListEntry("https://subdl.com/ " + _("API Key"), config.plugins.iptvplayer.subdlapi))
        list.append(getConfigListEntry("https://sub.wyzie.io/ " + _("API Key"), config.plugins.iptvplayer.wyzieapi))
        list.append(getConfigListEntry("https://opensubtitles.org/ " + _("login"), config.plugins.iptvplayer.opensuborg_login))
        list.append(getConfigListEntry("https://opensubtitles.org/ " + _("password"), config.plugins.iptvplayer.opensuborg_password))
        list.append(getConfigListEntry("https://www.opensubtitles.com/ " + _("API Key"), config.plugins.iptvplayer.opensubcom_apikey))
        list.append(getConfigListEntry("https://www.opensubtitles.com/ " + _("login"), config.plugins.iptvplayer.opensubcom_login))
        list.append(getConfigListEntry("https://www.opensubtitles.com/ " + _("password"), config.plugins.iptvplayer.opensubcom_password))
        list.append(getConfigListEntry("https://napisy24.pl/ " + _("login"), config.plugins.iptvplayer.napisy24pl_login))
        list.append(getConfigListEntry("https://napisy24.pl/ " + _("password"), config.plugins.iptvplayer.napisy24pl_password))
        list.append(getConfigListEntry("https://www.titulky.com/ " + _("login"), config.plugins.iptvplayer.titulky_login))
        list.append(getConfigListEntry("https://www.titulky.com/ " + _("password"), config.plugins.iptvplayer.titulky_password))
        list.append(getConfigListEntry("https://titlovi.com/ " + _("login"), config.plugins.iptvplayer.titlovi_login))
        list.append(getConfigListEntry("https://titlovi.com/ " + _("password"), config.plugins.iptvplayer.titlovi_password))
        list.append(getConfigListEntry("https://www.prijevodi-online.org/ " + _("login"), config.plugins.iptvplayer.prijevodi_login))
        list.append(getConfigListEntry("https://www.prijevodi-online.org/ " + _("password"), config.plugins.iptvplayer.prijevodi_password))

    @staticmethod
    def _fillPlayers(list):
        list.append(getConfigListEntry(_("Autoplay start delay"), config.plugins.iptvplayer.autoplay_start_delay))
        list.append(getConfigListEntry(_("Autoplay picture duration (seconds)"), config.plugins.iptvplayer.autoplay_picture_duration))
        list.append(getConfigListEntry(_("Default video quality"), config.plugins.iptvplayer.preferred_quality))
        list.append(getConfigListEntry(_("Select link automatically"), config.plugins.iptvplayer.auto_select_link))
        list.append(getConfigListEntry(_("Block wmv files"), config.plugins.iptvplayer.ZablokujWMV))
        players = []
        list.append(getConfigListEntry(_("Movie player selection list"), config.plugins.iptvplayer.moviePlayerPickerMode))
        list.append(getConfigListEntry(_("First movie player without buffering mode"), config.plugins.iptvplayer.defaultMoviePlayer0))
        players.append(config.plugins.iptvplayer.defaultMoviePlayer0)
        list.append(getConfigListEntry(_("Second movie player without buffering mode"), config.plugins.iptvplayer.alternativeMoviePlayer0))
        players.append(config.plugins.iptvplayer.alternativeMoviePlayer0)
        list.append(getConfigListEntry(_("First movie player in buffering mode"), config.plugins.iptvplayer.defaultMoviePlayer))
        players.append(config.plugins.iptvplayer.defaultMoviePlayer)
        list.append(getConfigListEntry(_("Second movie player in buffering mode"), config.plugins.iptvplayer.alternativeMoviePlayer))
        players.append(config.plugins.iptvplayer.alternativeMoviePlayer)
        playersValues = [player.value for player in players]
        if 'exteplayer' in playersValues or 'extgstplayer' in playersValues or 'auto' in playersValues:
            list.append(getConfigListEntry(_("External movie player config"), config.plugins.iptvplayer.fakExtMoviePlayerList))
        list.append(getConfigListEntry(_("Write current title to file:"), config.plugins.iptvplayer.curr_title_file))

    @staticmethod
    def _fillTorrent(list):
        cp = config.plugins.iptvplayer
        list.append(getConfigListEntry(_("Play torrents with TorrServer"), cp.torrserver_enabled))
        if cp.torrserver_enabled.value:
            list.append(getConfigListEntry("    " + _("TorrServer binary (OK = choose, empty = search automatically)"), cp.torrserver_path))
            list.append(getConfigListEntry("    " + _("TorrServer port"), cp.torrserver_port))
            list.append(getConfigListEntry("    " + _("TorrServer web interface in the home network"), cp.torrserver_lan))
            list.append(getConfigListEntry("    " + _("Cache location"), cp.torrserver_cache_location))
            if cp.torrserver_cache_location.value == "disk":
                list.append(getConfigListEntry("        " + _("Cache folder"), cp.torrserver_cache_dir))
                list.append(getConfigListEntry("        " + _("Cache size on disk"), cp.torrserver_disk_cache))
                list.append(getConfigListEntry("        " + _("Delete the cache when the torrent is closed"), cp.torrserver_remove_cache))
            else:
                list.append(getConfigListEntry("        " + _("Cache size in RAM"), cp.torrserver_cache))
            list.append(getConfigListEntry("    " + _("Fill cache before playback"), cp.torrserver_preload))
            list.append(getConfigListEntry("    " + _("Read ahead (share of the cache)"), cp.torrserver_readahead))
            list.append(getConfigListEntry("    " + _("Connections per torrent"), cp.torrserver_connections))
            list.append(getConfigListEntry("    " + _("Download speed limit"), cp.torrserver_dl_limit))
            list.append(getConfigListEntry("    " + _("Allow upload to other peers (seeding)"), cp.torrserver_upload))
            if cp.torrserver_upload.value:
                list.append(getConfigListEntry("        " + _("Upload speed limit"), cp.torrserver_ul_limit))
            list.append(getConfigListEntry("    " + _("Encrypted connections only"), cp.torrserver_encrypt))
            list.append(getConfigListEntry("    " + _("Close an unused torrent after"), cp.torrserver_timeout))
            list.append(getConfigListEntry("    " + _("DLNA server of TorrServer"), cp.torrserver_dlna))
            list.append(getConfigListEntry("    " + _("Stop TorrServer when E2iPlayer is closed"), cp.torrserver_stop_on_exit))

    @staticmethod
    def _fillScreensaver(list):
        # E2iPlayerWidget (menus, every E2iPlayer screen except the players) and IPTVExtMoviePlayer (audio only)
        list.append(getConfigListEntry(_("Screensaver in E2iPlayer menus"), config.plugins.iptvplayer.screensaver_menu))
        if config.plugins.iptvplayer.screensaver_menu.value != "0":
            list.append(getConfigListEntry("    " + _("While live TV is running"), config.plugins.iptvplayer.screensaver_menu_mode))
        list.append(getConfigListEntry(_("Screensaver during audio playback"), config.plugins.iptvplayer.screensaver_audio))

    @staticmethod
    def _fillDebug(list):
        list.append(getConfigListEntry(_("Debug logs"), config.plugins.iptvplayer.debugprint))
        if config.plugins.iptvplayer.debugprint.value != "":
            list.append(getConfigListEntry("    " + _("Keep FFmpeg command files (.iptv.cmd)"), config.plugins.iptvplayer.debug_keep_ffmpeg_cmd))
            list.append(getConfigListEntry("        " + _("saved next to the downloaded video file"), ))
            list.append(getConfigListEntry("    " + _("Keep temporary JS scripts"), config.plugins.iptvplayer.debug_keep_js_scripts))
            list.append(getConfigListEntry("        " + _("saved in the temporary data folder"), ))
        if config.plugins.iptvplayer.debugprint.value not in ("", "console"):
            list.append(getConfigListEntry("    " + _("Clear the log file at plugin start"), config.plugins.iptvplayer.debug_clear_on_start))
            list.append(getConfigListEntry("    " + _("Maximum log file size"), config.plugins.iptvplayer.debug_max_size))
            if config.plugins.iptvplayer.debug_max_size.value != "0":
                list.append(getConfigListEntry("    " + _("When the maximum is reached"), config.plugins.iptvplayer.debug_on_limit))
                if config.plugins.iptvplayer.debug_on_limit.value == "rotate":
                    list.append(getConfigListEntry("        " + _("Number of rotated files to keep"), config.plugins.iptvplayer.debug_rotate_keep))

    # (id, header, filler) in display order. The header is what the long list shows and, without
    # the dashes, what the category view names the category - so the existing translations of the
    # headers are reused as they are
    @staticmethod
    def getSections():
        return (
            ("basic", _("----- BASIC CONFIGURATION -----"), ConfigMenu._fillBasic),
            ("keyboard", _("----- VIRTUAL KEYBOARD & SEARCH CONFIGURATION -----"), ConfigMenu._fillKeyboard),
            ("service", _("----- SERVICE CONFIGURATION -----"), ConfigMenu._fillService),
            ("metadata", _("----- METADATA PROVIDERS CONFIGURATION -----"), ConfigMenu._fillMetadata),
            ("security", _("----- SECURITY CONFIGURATION -----"), ConfigMenu._fillSecurity),
            ("skin", _("----- SKIN CONFIGURATION -----"), ConfigMenu._fillSkin),
            ("proxies", _("----- PROXIES CONFIGURATION -----"), ConfigMenu._fillProxies),
            ("storage", _("----- STORAGE CONFIGURATION -----"), ConfigMenu._fillStorage),
            ("buffering", _("----- BUFFERING CONFIGURATION -----"), ConfigMenu._fillBuffering),
            ("downloading", _("----- DOWNLOADING CONFIGURATION -----"), ConfigMenu._fillDownloading),
            ("captcha", _("----- CAPTCHA CONFIGURATION -----"), ConfigMenu._fillCaptcha),
            ("subtitles", _("----- SUBTITLES CONFIGURATION -----"), ConfigMenu._fillSubtitles),
            ("players", _("----- PLAYERS & PLAYBACK CONFIGURATION -----"), ConfigMenu._fillPlayers),
            ("torrent", _("----- TORRENT CONFIGURATION -----"), ConfigMenu._fillTorrent),
            ("screensaver", _("----- SCREENSAVER CONFIGURATION -----"), ConfigMenu._fillScreensaver),
            ("debug", _("----- DEBUG CONFIGURATION -----"), ConfigMenu._fillDebug),
        )

    @staticmethod
    def fillConfigList(list, sectionId=None):
        # sectionId None = every section, each below its header (the long list, also used by the web
        # interface); otherwise just the rows of that one section (the category view)
        for currId, header, fill in ConfigMenu.getSections():
            if sectionId is None:
                list.append(getConfigListEntry(header,))
            if sectionId is None or sectionId == currId:
                fill(list)

    def runSetup(self):
        view = (self._categoryView, self._section)
        try:
            keepIndex = self["config"].getCurrentIndex() if view == self._builtView else None
        except Exception:
            printExc()
            keepIndex = None
        self.list = []
        if self._inOverview():
            self._fillOverview(self.list)
        elif self._categoryView:
            ConfigMenu.fillConfigList(self.list, ConfigMenu.getSections()[self._section][0])
        else:
            ConfigMenu.fillConfigList(self.list)
        ConfigBaseWidget.runSetup(self)
        self._builtView = view
        # rebuilding the list (a parent option was toggled, changes were cancelled, ...) puts the cursor
        # back on top - leave it where it was when it is still the same view
        if keepIndex:
            self._moveCursorTo(keepIndex)
        self._updateTitle()

    def _moveCursorTo(self, index):
        try:
            if 0 <= index < len(self.list):
                self["config"].setCurrentIndex(index)
        except Exception:
            printExc()

    def _fillOverview(self, list):
        # one OK-only row per category (same kind of placeholder row as "Services configuration")
        for sectionId, header, fill in ConfigMenu.getSections():
            list.append(getConfigListEntry(ConfigMenu.getSectionLabel(header), ConfigSelection(default="open", choices=[("open", ">")])))

    def _getAllConfigItems(self):
        # the category view only shows one category's rows (or just the category list), but saving,
        # cancelling and the "changes made?" question have to cover all of them
        if self._categoryView:
            allItems = []
            ConfigMenu.fillConfigList(allItems)
            return allItems
        return ConfigBaseWidget._getAllConfigItems(self)

    def _openSection(self, index):
        sections = ConfigMenu.getSections()
        self._section = index % len(sections)
        self.runSetup()

    def _backToOverview(self):
        index = self._section
        self._section = None
        self.runSetup()
        self._moveCursorTo(index)

    def keyPrevSection(self):
        if self._categoryView and self._section is not None:
            self._openSection(self._section - 1)

    def keyNextSection(self):
        if self._categoryView and self._section is not None:
            self._openSection(self._section + 1)

    def keyExit(self):
        if self._categoryView and self._section is not None:
            self._backToOverview()
        else:
            ConfigBaseWidget.keyExit(self)

    def save(self):
        ConfigBaseWidget.save(self)
        # our TorrServer follows the saved torrent configuration at once (not only with the next torrent link)
        try:
            from Plugins.Extensions.IPTVPlayer.libs import torrserver
            torrserver.applyConfigInBackground()
        except Exception:
            printExc()

    def changeSubOptions(self):
        current = self["config"].getCurrent()
        if current and len(current) > 1 and current[1] is config.plugins.iptvplayer.configMenuView:
            self._applyViewMode()
        else:
            self._keepOneStartEntry(current)
            ConfigBaseWidget.changeSubOptions(self)
            self._confirmTorrentPlayback(current)
            self._confirmExternalResolve(current)

    def _confirmTorrentPlayback(self, current):
        # switching torrent playback on needs a "yes" to the warning, otherwise it goes back off
        cfg = config.plugins.iptvplayer.torrserver_enabled
        if not current or len(current) < 2 or current[1] is not cfg or not cfg.value:
            return

        def answer(ret):
            if not ret:
                cfg.value = False
                self.runSetup()
                return
            # TorrServer is in no image feed: without the binary the user is told what to install
            try:
                from Plugins.Extensions.IPTVPlayer.libs import torrserver
                if not torrserver.findBinary():
                    self.session.open(MessageBox, torrserver.installHint(), type=MessageBox.TYPE_INFO)
            except Exception:
                printExc()

        self.session.openWithCallback(answer, MessageBox, GetTorrentWarning() + "\n\n" + _("Switch on torrent playback?"), type=MessageBox.TYPE_YESNO, default=False)

    def _keepOneStartEntry(self, current):
        # the player must stay startable: when the last of plugin browser / extension list / main menu
        # is switched off, that switch goes back on and the user is told why
        cp = config.plugins.iptvplayer
        entries = (cp.showinPluginBrowser, cp.showinextensions, cp.showinMainMenu)
        if not current or len(current) < 2 or not any(current[1] is entry for entry in entries):
            return
        if any(entry.value for entry in entries):
            return
        current[1].value = True
        self["config"].invalidateCurrent()
        self.session.open(MessageBox, _("At least one of plugin browser, extension list and main menu has to stay on, otherwise E2iPlayer could no longer be started."), type=MessageBox.TYPE_INFO, timeout=8)

    def _applyViewMode(self):
        # the layout option was just switched: take effect right away, staying on that option's row
        categoryView = config.plugins.iptvplayer.configMenuView.value == "categories"
        if categoryView == self._categoryView:
            return
        self._categoryView = categoryView
        # the option lives in the first category
        self._section = 0 if categoryView else None
        self.runSetup()
        for index, item in enumerate(self.list):
            if len(item) > 1 and item[1] is config.plugins.iptvplayer.configMenuView:
                self._moveCursorTo(index)
                break

    def onSelectionChanged(self):
        currItem = self["config"].getCurrent()[1]
        okOnlyItems = [config.plugins.iptvplayer.fakePin, config.plugins.iptvplayer.fakeConfigPin, config.plugins.iptvplayer.fakeHostsList,
                       config.plugins.iptvplayer.fakExtMoviePlayerList]
        okOnlyItems += [fakeItem for fakeItem, action in self._getDeleteNowActions()]
        if currItem in okOnlyItems or self._inOverview():
            self.isOkEnabled = True
            self.isSelectable = False
            self.setOKLabel()
            # without this, moving off/onto one of these OK-only fake rows
            # never reflows/hides the MENU icon and "<>" prevnext hint,
            # since ConfigBaseWidget.onSelectionChanged() (which normally
            # does this) is skipped entirely on this branch.
            #
            # hasMenu is hardcoded False here, NOT bool(self["key_menu"].text) -
            # fakePin/fakeHostsList/fakExtMoviePlayerList are real ConfigSelection
            # objects (they need .description/.choices to exist at all),
            # so Enigma2's own core ConfigListScreen logic that writes
            # self["key_menu"].text has no idea they're meant to be
            # excluded and marks them MENU-able anyway. keyMenu() itself
            # already refuses to do anything for these rows via the
            # `self.isSelectable` guard (see its own comment in
            # configbase.py) - the icon must follow that same "no real
            # MENU action here" fact instead of the core's naive one.
            self._repositionFooterKeys(False, self.isSelectable)
        else:
            ConfigBaseWidget.onSelectionChanged(self)

    @staticmethod
    def _getOptionsValues(names):
        cp = config.plugins.iptvplayer
        values = {name: getattr(cp, name).value for name in names}
        if 'force_legacy_grid' in values:
            # the legacy grid is only forced with the icon grid (__init__.py) - restart note when that changes
            values['force_legacy_grid'] = values['force_legacy_grid'] and cp.hostsListType.value == "G"
        return values

    def getMessageAfterSave(self):
        if self.restartOptionsValues != self._getOptionsValues(RESTART_OPTIONS):
            return _('Some settings will be applied only after GUI restart.')
        if self.reopenOptionsValues != self._getOptionsValues(REOPEN_OPTIONS):
            return _('Some settings will be applied only after E2iPlayer has been closed and opened again.')
        return ''

    def keyOK(self):
        curIndex = self["config"].getCurrentIndex()
        if self._inOverview():
            self._openSection(curIndex)
            return
        currItem = self["config"].list[curIndex][1]
        if currItem is config.plugins.iptvplayer.torrserver_path:
            self._chooseTorrServerBinary(curIndex, currItem)
        elif isinstance(currItem, ConfigDirectory):
            def SetDirPathCallBack(curIndex, newPath):
                if None is not newPath:
                    cfgItem = self["config"].list[curIndex][1]
                    unchanged = IsSameDir(cfgItem.value, newPath)
                    cfgItem.value = newPath
                    warning = '' if unchanged and cfgItem is config.plugins.iptvplayer.ConfigDir else GetNoStorageWarning(cfgItem, newPath)
                    if warning:
                        self.session.open(MessageBox, warning, type=MessageBox.TYPE_WARNING)
            self.session.openWithCallback(boundFunction(SetDirPathCallBack, curIndex), IPTVDirectorySelectorWidget, currDir=currItem.value, title=_("Select directory"))
        elif config.plugins.iptvplayer.fakePin == currItem:
            self.changePin(start=True)
        elif config.plugins.iptvplayer.fakeConfigPin == currItem:
            self.changeConfigPin(start=True)
        elif config.plugins.iptvplayer.fakeHostsList == currItem:
            self.hostsList()
        elif config.plugins.iptvplayer.fakExtMoviePlayerList == currItem:
            self.extMoviePlayerList()
        else:
            for fakeItem, action in self._getDeleteNowActions():
                if fakeItem == currItem:
                    action()
                    break
            else:
                ConfigBaseWidget.keyOK(self)

    def _chooseTorrServerBinary(self, curIndex, currItem):
        # the binary is picked in a file browser (only TorrServer* files are listed) instead of being typed;
        # with a path already set, "search automatically" empties it again
        def setPath(newPath):
            if newPath is not None:
                self["config"].list[curIndex][1].value = newPath

        def browse():
            currDir = os_path.dirname(currItem.value.strip())
            if not os_path.isdir(currDir):
                currDir = "/usr/bin/"
            self.session.openWithCallback(setPath, IPTVFileSelectorWidget, currDir, _("Select the TorrServer binary"), re.compile(r"^torrserver", re.IGNORECASE))

        def choice(ret):
            if ret is not None:
                if ret[1] == "browse":
                    browse()
                else:
                    setPath("")

        if not currItem.value.strip():
            browse()
            return
        options = [(_("Choose the TorrServer binary"), "browse"), (_("Search automatically"), "auto")]
        self.session.openWithCallback(choice, ChoiceBox, title=currItem.value, list=options)

    def _getDeleteNowActions(self):
        # every "Delete ... now" row and what OK does on it; built per call so the texts follow the UI language
        cp = config.plugins.iptvplayer
        return (
            (cp.fakeCookiesCacheDelete, lambda: self.confirmDeleteCacheNow(_("cookies cache"), GetCookieDir())),
            (cp.fakeJSCacheDelete, lambda: self.confirmDeleteCacheNow(_("JS cache"), GetJSCacheDir())),
            (cp.fakeSubtitlesCacheDelete, lambda: self.confirmDeleteCacheNow(_("subtitles cache"), GetSubtitlesDir())),
            (cp.fakeMovieMetaDataCacheDelete, lambda: self.confirmDeleteCacheNow(_("movie metadata cache"), GetMovieMetaDataDir())),
            (cp.fakeMoviePlayerDelete, lambda: self.confirmDeleteCacheNow(_("movie player preferences"), GetMoviePlayerPerHostDir())),
            (cp.fakeHostOrderDelete, lambda: self.confirmDeleteCacheNow(_("host order and groups"), GetHostOrderDir())),
            (cp.fakeSearchHistoryDelete, lambda: self.confirmDeleteCacheNow(_("search history"), GetSearchHistoryDir())),
            (cp.fakeIconsCacheDelete, lambda: self._askYesNo(self.deleteIconsCacheNowCallback, _("Do you really want to delete the thumbnails cache now?"))),
            (cp.fakeFavouritesDelete, lambda: self._askYesNo(self.deleteFavouritesNowCallback, _("Do you really want to delete ALL favourites and watched status now? This is real user data, not just cache, and cannot be undone."))),
            (cp.fakeAllCacheDelete, lambda: self._askYesNo(boundFunction(self.deleteCacheNowCallback, cp.CacheDir.value), _("Do you really want to delete ALL cache data now? This includes cookies, subtitles, movie metadata and thumbnails, and cannot be undone."))),
            (cp.fakeAllConfigDelete, lambda: self._askYesNo(boundFunction(self.deleteCacheNowCallback, cp.ConfigDir.value), _("Do you really want to delete ALL config data now? This is real user data, not just cache - it includes favourites, watched status, search history, movie player preferences and host order/groups, and cannot be undone."))),
        )

    def _askYesNo(self, callback, text):
        self.session.openWithCallback(callback, MessageBox, text, type=MessageBox.TYPE_YESNO, default=False)

    def confirmDeleteCacheNow(self, label, path):
        self._askYesNo(boundFunction(self.deleteCacheNowCallback, path), _("Do you really want to delete the %s now?") % label)

    def deleteCacheNowCallback(self, path, ret=False):
        if ret:
            if not IsPathSafeToWipe(path):
                printDBG('Storage: REFUSED to empty [%s] (not a dedicated cache/config folder)' % path)
                self.session.open(MessageBox, _('Refusing to empty "%s" - this does not look like a dedicated cache/config folder. Check the folder paths in the storage configuration.') % path, type=MessageBox.TYPE_ERROR, timeout=8)
                return
            conflict = self._getWipeConflict(path)
            if conflict:
                printDBG('Storage: REFUSED to empty [%s] (holds [%s])' % (path, conflict))
                self.session.open(MessageBox, _('Refusing to empty "%s" - it also holds "%s" (downloads, buffering, cache or config folder). Check the folder paths in the storage configuration.') % (path, conflict), type=MessageBox.TYPE_ERROR, timeout=8)
                return
            printDBG('Storage: emptying [%s]' % path)
            # in the background - a big cache folder would freeze the GUI
            AsyncMethod(self._emptyDir)(path, IsSameDir(path, config.plugins.iptvplayer.CacheDir.value))

    @staticmethod
    def _emptyDir(path, isCacheDir):
        # user data that could not be moved out of the cache folder yet is no cache
        RemoveDirContents(path, GetUserDataDirsInUse() if isCacheDir else ())

    @staticmethod
    def _getWipeConflict(path):
        # another E2iPlayer folder that emptying path would take with it ('' = none): the downloads and
        # buffering folders always, the config folder when the cache is emptied and the other way round
        cp = config.plugins.iptvplayer
        isCache = IsSameDir(path, cp.CacheDir.value)
        isConfig = IsSameDir(path, cp.ConfigDir.value)
        if isCache and isConfig:
            return cp.ConfigDir.value
        others = [cp.DownloadsDir.value, cp.bufferingPath.value]
        if not isConfig:
            others.append(cp.ConfigDir.value)
        if not isCache:
            others.append(cp.CacheDir.value)
        for other in others:
            if other and IsSameOrSubDir(other, path):
                return other
        return ''

    def deleteFavouritesNowCallback(self, ret=False):
        if ret:
            for path in (GetFavouritesDir(), GetWatchedDir()):
                self.deleteCacheNowCallback(path, True)

    def deleteIconsCacheNowCallback(self, ret=False):
        # icon batch dirs sit directly under CacheDir, RemoveDirContents() would also wipe cookies etc.
        if ret:
            AsyncMethod(RemoveAllDirsIconsFromPath)(config.plugins.iptvplayer.CacheDir.value)

    def _currentSectionIndex(self):
        # the section YELLOW resets: the open category, in the long list the one the cursor is in (the
        # nearest header row above it); None in the category overview = every section
        if self._categoryView:
            return self._section
        try:
            index = self["config"].getCurrentIndex()
        except Exception:
            printExc()
            return None
        headers = [header for sectionId, header, fill in ConfigMenu.getSections()]
        for row in reversed(self.list[:index + 1]):
            if len(row) == 1 and row[0] in headers:
                return headers.index(row[0])
        return None

    def keyDefaults(self):
        sectionIndex = self._currentSectionIndex()
        if sectionIndex is None:
            message = _("Are you sure you want to reset all settings to their default values?")
            getRows = self._getAllConfigItems
        else:
            sectionId, header, fill = ConfigMenu.getSections()[sectionIndex]
            message = _('Reset the settings of "%s" to their default values?') % ConfigMenu.getSectionLabel(header)

            def getRows():
                rows = []
                ConfigMenu.fillConfigList(rows, sectionId)
                return rows

        def keyDefaultsConfirm(result):
            if result:
                self.resetToDefaults(getRows)
                # the layout option is one of the reset rows: the screen follows it at once
                self._applyViewMode()
        self.session.openWithCallback(keyDefaultsConfirm, MessageBox, text=message, type=MessageBox.TYPE_YESNO, default=False)

    def _confirmExternalResolve(self, cur):
        # fires only when the "Allow external link-decryption service" row was
        # just switched ON (with any key) - shows an info screen, then a separate yes/no
        # confirmation, and flips the option back off unless the user confirms.
        try:
            if not cur or len(cur) < 2 or cur[1] is not config.plugins.iptvplayer.allow_external_resolve:
                return
            if not config.plugins.iptvplayer.allow_external_resolve.value:
                return

            def revert(confirmed):
                if not confirmed:
                    config.plugins.iptvplayer.allow_external_resolve.value = False
                    self.runSetup()

            def askConfirm(unused=None):
                self.session.openWithCallback(
                    revert, MessageBox,
                    text=GetExternalResolveQuestion(),
                    type=MessageBox.TYPE_YESNO, default=False)

            self.session.openWithCallback(askConfirm, MessageBox, text=GetExternalResolveWarning(), type=MessageBox.TYPE_INFO)
        except Exception:
            printExc()

    def getSubOptionsList(self):
        tab = [
            config.plugins.iptvplayer.buforowanie,
            config.plugins.iptvplayer.buforowanie_m3u8,
            config.plugins.iptvplayer.buforowanie_rtmp,
            config.plugins.iptvplayer.showcover,
            config.plugins.iptvplayer.poster_grid,
            config.plugins.iptvplayer.backdrop,
            # config.plugins.iptvplayer.ListaGraficzna,
            config.plugins.iptvplayer.pluginProtectedByPin,
            config.plugins.iptvplayer.configProtectedByPin,
            config.plugins.iptvplayer.configOwnPin,
            config.plugins.iptvplayer.osk_type,
            config.plugins.iptvplayer.plugin_autostart,
            config.plugins.iptvplayer.favourites_use_watched_flag,
            config.plugins.iptvplayer.mark_downloaded_items,
            config.plugins.iptvplayer.mark_favourite_items,
            config.plugins.iptvplayer.meta_tmdb,
            config.plugins.iptvplayer.meta_omdb,
            config.plugins.iptvplayer.extplayer_summary,
            config.plugins.iptvplayer.lcd_cover,
            config.plugins.iptvplayer.lcd_cover_size,
            config.plugins.iptvplayer.lcd_side_row1,
            config.plugins.iptvplayer.lcd_side_row2,
            config.plugins.iptvplayer.lcd_side_row3,
            config.plugins.iptvplayer.lcd_side_row4,
            config.plugins.iptvplayer.lcd_long_titles,
            config.plugins.iptvplayer.mye2i_browser,
            config.plugins.iptvplayer.storageExpertMode,
            config.plugins.iptvplayer.hostsListType,
            config.plugins.iptvplayer.force_legacy_grid,
            config.plugins.iptvplayer.skinforceallinternal,
            config.plugins.iptvplayer.IPTVDMShowNotification,
            config.plugins.iptvplayer.download_subtitles,
            config.plugins.iptvplayer.torrserver_enabled,
            config.plugins.iptvplayer.torrserver_cache_location,
            config.plugins.iptvplayer.torrserver_upload,
            config.plugins.iptvplayer.debugprint,
            config.plugins.iptvplayer.debug_max_size,
            config.plugins.iptvplayer.debug_on_limit,
            config.plugins.iptvplayer.screensaver_menu
            # config.plugins.iptvplayer.captcha_bypass_free,
            # config.plugins.iptvplayer.captcha_bypass_pay
        ]
        players = []
        players.append(config.plugins.iptvplayer.defaultMoviePlayer0)
        players.append(config.plugins.iptvplayer.alternativeMoviePlayer0)
        players.append(config.plugins.iptvplayer.defaultMoviePlayer)
        players.append(config.plugins.iptvplayer.alternativeMoviePlayer)
        tab.extend(players)
        return tab

    def changePin(self, pin=None, start=False):
        # 'PUT_OLD_PIN', 'PUT_NEW_PIN', 'CONFIRM_NEW_PIN'
        if True is start:
            self.changingPinState = 'PUT_OLD_PIN'
            self.session.openWithCallback(self.changePin, IPTVPinWidget, title=_("Enter old pin"))
        else:
            if pin is None:
                return
            if 'PUT_OLD_PIN' == self.changingPinState:
                if pin == config.plugins.iptvplayer.pin.value:
                    self.changingPinState = 'PUT_NEW_PIN'
                    self.session.openWithCallback(self.changePin, IPTVPinWidget, title=_("Enter new pin"))
                else:
                    self.session.open(MessageBox, _("Pin incorrect!"), type=MessageBox.TYPE_INFO, timeout=5)
            elif 'PUT_NEW_PIN' == self.changingPinState:
                self.newPin = pin
                self.changingPinState = 'CONFIRM_NEW_PIN'
                self.session.openWithCallback(self.changePin, IPTVPinWidget, title=_("Confirm new pin"))
            elif 'CONFIRM_NEW_PIN' == self.changingPinState:
                if self.newPin == pin:
                    config.plugins.iptvplayer.pin.value = pin
                    config.plugins.iptvplayer.pin.save()
                    configfile.save()
                    self.session.open(MessageBox, _("Pin has been changed."), type=MessageBox.TYPE_INFO, timeout=5)
                else:
                    self.session.open(MessageBox, _("Confirmation error."), type=MessageBox.TYPE_INFO, timeout=5)

    def changeConfigPin(self, pin=None, start=False):
        # Mirrors changePin() above but manages the separate
        # config.plugins.iptvplayer.configPincode instead of the shared
        # plugin pin - see GetConfigExpectedPin() for how the two coexist
        # at check time. Unlike changePin(), the very first own-pin set
        # skips the old-pin step (there is nothing to confirm against yet),
        # same convention as the host PINs (iptvhostpin.HandleHostPinAction()).
        alreadySet = 4 == len(config.plugins.iptvplayer.configPincode.value) and config.plugins.iptvplayer.configOwnPin.value
        if True is start:
            if alreadySet:
                self.changingConfigPinState = 'PUT_OLD_PIN'
                self.session.openWithCallback(self.changeConfigPin, IPTVPinWidget, title=_("Enter old pin") + " - " + _("Configuration"))
            else:
                self.changingConfigPinState = 'PUT_NEW_PIN'
                self.session.openWithCallback(self.changeConfigPin, IPTVPinWidget, title=_("Enter new pin") + " - " + _("Configuration"))
        else:
            if pin is None:
                return
            if 'PUT_OLD_PIN' == self.changingConfigPinState:
                if pin == config.plugins.iptvplayer.configPincode.value:
                    self.changingConfigPinState = 'PUT_NEW_PIN'
                    self.session.openWithCallback(self.changeConfigPin, IPTVPinWidget, title=_("Enter new pin") + " - " + _("Configuration"))
                else:
                    self.session.open(MessageBox, _("Pin incorrect!"), type=MessageBox.TYPE_INFO, timeout=5)
            elif 'PUT_NEW_PIN' == self.changingConfigPinState:
                self.newConfigPin = pin
                self.changingConfigPinState = 'CONFIRM_NEW_PIN'
                self.session.openWithCallback(self.changeConfigPin, IPTVPinWidget, title=_("Confirm new pin") + " - " + _("Configuration"))
            elif 'CONFIRM_NEW_PIN' == self.changingConfigPinState:
                if self.newConfigPin == pin:
                    # configOwnPin is already True here - this row (like
                    # the "Use own pin" toggle it depends on) is only
                    # reachable once it's switched on, same gating as
                    # the host PINs' "Set own pin" row.
                    config.plugins.iptvplayer.configPincode.value = pin
                    config.plugins.iptvplayer.configPincode.save()
                    configfile.save()
                    self.session.open(MessageBox, _("Pin has been changed."), type=MessageBox.TYPE_INFO, timeout=5)
                else:
                    self.session.open(MessageBox, _("Confirmation error."), type=MessageBox.TYPE_INFO, timeout=5)

    def hostsList(self):
        self.session.open(ConfigHostsMenu, GetListOfHostsNames())

    def extMoviePlayerList(self):
        self.session.open(ConfigExtMoviePlayer)


def GetAvailableMoviePlayers():
    # 'mini'/'standard' are always available (built in); the external ones
    # only when their binary is actually present. Shared by GetMoviePlayer()
    # (default/alternative slot resolution) and the "Select movie player"
    # blue-key menu (lists every one of these directly, not just the two
    # configured slots)
    availablePlayers = []
    if IsExecutable(EXTEPLAYER3_PATH):
        availablePlayers.append('exteplayer')
    if IsExecutable('/usr/bin/gstplayer') or IsExecutable('/usr/bin/gstplayer2'):
        availablePlayers.append('extgstplayer')
    availablePlayers.append('mini')
    availablePlayers.append('standard')
    return availablePlayers


def GetMoviePlayer(buffering=False, useAlternativePlayer=False):
    printDBG("GetMoviePlayer buffering[%r], useAlternativePlayer[%r]" % (buffering, useAlternativePlayer))
    # select movie player
    availablePlayers = GetAvailableMoviePlayers()

    player = None
    alternativePlayer = None

    if buffering:
        player = config.plugins.iptvplayer.defaultMoviePlayer
        alternativePlayer = config.plugins.iptvplayer.alternativeMoviePlayer
    else:
        player = config.plugins.iptvplayer.defaultMoviePlayer0
        alternativePlayer = config.plugins.iptvplayer.alternativeMoviePlayer0

    # fix 281226: a configured player whose binary is not on the receiver (any more) was returned as it is - the
    # playback then started a missing program (exit code 127). It is replaced like 'auto' by the first one that is
    # there; the alternative never is the same player as the default one
    if player.value not in availablePlayers:
        if player.value != 'auto':
            printDBG("GetMoviePlayer player [%s] is not installed, [%s] is used" % (player.value, availablePlayers[0]))
        player = CFakeMoviePlayerOption(availablePlayers[0], GetMoviePlayerName(availablePlayers[0]))
    availablePlayers.remove(player.value)

    if alternativePlayer.value not in availablePlayers:
        if alternativePlayer.value not in ('auto', player.value):
            printDBG("GetMoviePlayer alternative player [%s] is not installed, [%s] is used" % (alternativePlayer.value, availablePlayers[0]))
        alternativePlayer = CFakeMoviePlayerOption(availablePlayers[0], GetMoviePlayerName(availablePlayers[0]))

    if useAlternativePlayer:
        return alternativePlayer

    return player
