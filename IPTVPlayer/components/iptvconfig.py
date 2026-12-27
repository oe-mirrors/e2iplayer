# -*- coding: utf-8 -*-
#
#  Konfigurator dla iptv 2013
#  autorzy: j00zek, samsamsam
#
# The config.plugins.iptvplayer options and the helpers which only read them.
# plugin.py loads this module at enigma2 start, so it must stay free of the
# screens and of the host framework (ihost, pCommon, urlparser...) - those are
# imported by iptvconfigmenu.py / iptvplayerwidget.py when the user opens them.

###################################################
# LOCAL import
###################################################
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printExc, GetSkinsList, GetMergedSkin, GetHostsList
from Plugins.Extensions.IPTVPlayer import _
###################################################

###################################################
# FOREIGN import
###################################################
from Components.config import config, ConfigSubsection, ConfigSelection, ConfigDirectory, ConfigYesNo, ConfigOnOff, ConfigInteger, \
                              ConfigText, ConfigSelectionNumber
from Plugins.Extensions.IPTVPlayer.components.configsecret import ConfigLogin, ConfigSecret
###################################################


COLORS_DEFINITONS = [("#000000", _("black")), ("#C0C0C0", _("silver")), ("#808080", _("gray")), ("#FFFFFF", _("white")), ("#800000", _("maroon")), ("#FF0000", _("red")), ("#800080", _("purple")), ("#FF00FF", _("fuchsia")),
                     ("#008000", _("green")), ("#00FF00", _("lime")), ("#808000", _("olive")), ("#FFFF00", _("yellow")), ("#000080", _("navy")), ("#0000FF", _("blue")), ("#008080", _("teal")), ("#00FFFF", _("aqua"))]


class ConfigIPTVFileSelection(ConfigDirectory):
    def __init__(self, ignoreCase=True, fileMatch=None, default="", visible_width=60):
        self.fileMatch = fileMatch
        self.ignoreCase = ignoreCase
        ConfigDirectory.__init__(self, default, visible_width)


###################################################
# Config options for HOST
###################################################
config.plugins.iptvplayer = ConfigSubsection()

config.plugins.iptvplayer.curr_title_file = ConfigText(default="", fixed_size=False)

config.plugins.iptvplayer.showcover = ConfigYesNo(default=True)
# lists whose items bring their own pictures as a grid of posters (components/iptvpostergrid.py)
config.plugins.iptvplayer.poster_grid = ConfigYesNo(default=False)
# rows of posters on one screen ("0" = from the screen height); fewer rows = bigger posters and fewer columns
config.plugins.iptvplayer.poster_grid_rows = ConfigSelection(default="0", choices=[("0", _("Auto"))] + [(str(n), str(n)) for n in range(1, 5)])
# negative = never (RemoveOldDirsIcons only deletes for values >= 0)
config.plugins.iptvplayer.deleteIcons = ConfigSelection(default="3", choices=[("0", _("after closing")), ("1", _("after day")), ("3", _("after three days")), ("7", _("after a week")), ("-1", _("never"))])
# config.plugins.iptvplayer.allowedcoverformats = ConfigSelection(default="jpeg,png", choices=[("jpeg,png,gif", _("jpeg,png,gif")), ("jpeg,png", _("jpeg,png")), ("jpeg", _("jpeg")), ("all", _("all"))])
config.plugins.iptvplayer.showinextensions = ConfigYesNo(default=True)
# the entry in Enigma2's plugin browser (default on = as it always was)
config.plugins.iptvplayer.showinPluginBrowser = ConfigYesNo(default=True)
# "T" (tree list) is intentionally not offered here - never implemented,
# would silently behave like "G" if selected
config.plugins.iptvplayer.hostsListType = ConfigSelection(default="G", choices=[("G", _("Graphic services selector")), ("S", _("List view")), ("P", _("Simple list"))])
config.plugins.iptvplayer.showinMainMenu = ConfigYesNo(default=False)
# the "Configure E2iPlayer" entry in Enigma2's system menu (default on = as it always was)
config.plugins.iptvplayer.showinSystemMenu = ConfigYesNo(default=True)
# config.plugins.iptvplayer.ListaGraficzna = ConfigYesNo(default=True)
config.plugins.iptvplayer.group_hosts = ConfigYesNo(default=True)
# host titles in the host lists (list view, simple list, search results, folder tick list): most hosts
# have their web address as title - "short" shows it without "https://", "www." and the closing "/"
config.plugins.iptvplayer.host_list_titles = ConfigSelection(default="url", choices=[("url", _("Website address")), ("short", _("Short name"))])
# layout of the settings screen itself: a list of categories that each open their own rows (default,
# see ConfigMenu) or the one long list it always was before
config.plugins.iptvplayer.configMenuView = ConfigSelection(default="categories", choices=[("list", _("Long list")), ("categories", _("Categories"))])
# legacy attributes are kept only to seed the renamed options (the settings-file key is the attribute name)
config.plugins.iptvplayer.NaszaSciezka = ConfigDirectory(default="/hdd/movie/")  # , fixed_size = False)
config.plugins.iptvplayer.DownloadsDir = ConfigDirectory(default=config.plugins.iptvplayer.NaszaSciezka.value)  # , fixed_size = False)
config.plugins.iptvplayer.bufferingPath = ConfigDirectory(default=config.plugins.iptvplayer.DownloadsDir.value)  # , fixed_size = False)
# not shown: the folder CacheDir / bufferingPath had before a start without its storage rerouted it (see IPTVPlayerWidget)
config.plugins.iptvplayer.CacheDirWanted = ConfigText(default="")
config.plugins.iptvplayer.bufferingPathWanted = ConfigText(default="")
config.plugins.iptvplayer.buforowanie = ConfigYesNo(default=False)
config.plugins.iptvplayer.buforowanie_m3u8 = ConfigYesNo(default=True)
config.plugins.iptvplayer.buforowanie_rtmp = ConfigYesNo(default=False)
# how far behind the live edge a buffered HLS live stream starts (hlsdl -s); "default" keeps hlsdl's own 2 minutes
config.plugins.iptvplayer.hlsdlLiveStartOffset = ConfigSelection(default="default", choices=[("default", _("Default (2 minutes)")), ("60", _("1 minute")), ("30", _("30 seconds")), ("15", _("15 seconds")), ("5", _("5 seconds")), ("0", _("At the live edge"))])
config.plugins.iptvplayer.requestedBuffSize = ConfigInteger(2, (1, 120))
config.plugins.iptvplayer.requestedAudioBuffSize = ConfigInteger(256, (1, 10240))

config.plugins.iptvplayer.IPTVDMRunAtStart = ConfigYesNo(default=False)
config.plugins.iptvplayer.IPTVDMShowAfterAdd = ConfigYesNo(default=True)
config.plugins.iptvplayer.IPTVDMMaxDownloadItem = ConfigSelection(default="1", choices=[("1", "1"), ("2", "2"), ("3", "3"), ("4", "4"), ("5", "5"), ("10", "10"), ("20", "20"), ("30", "30"), ("40", "40"), ("50", "50")])
# batch download: seconds between two link lookups of the same host - sites like s.to protect their links for
# visitors without a login after many lookups in a short time
config.plugins.iptvplayer.IPTVDMBatchPause = ConfigSelection(default="20", choices=[("0", "0"), ("10", "10"), ("20", "20"), ("30", "30"), ("60", "60"), ("120", "120")])
config.plugins.iptvplayer.IPTVDMShowNotification = ConfigYesNo(default=True)
# program for plain file downloads in the download manager; curl falls back
# to wget when the box has no curl binary
config.plugins.iptvplayer.http_downloader = ConfigSelection(default="wget", choices=[("wget", "wget"), ("curl", "curl")])
# container of DASH (MPD) downloads, which ffmpeg muxes; a host may still set its own (ff_out_container)
config.plugins.iptvplayer.dash_out_container = ConfigSelection(default="matroska", choices=[("matroska", "MKV"), ("mp4", "MP4"), ("mpegts", "TS")])
# container of HLS (M3U8) downloads, hlsdl or ffmpeg, and of single files ffmpeg downloads (iptv_use_ffmpeg);
# auto = the one the site delivers
config.plugins.iptvplayer.hls_out_container = ConfigSelection(default="auto", choices=[("auto", _("Automatic")), ("matroska", "MKV"), ("mp4", "MP4"), ("mpegts", "TS")])
config.plugins.iptvplayer.file_out_container = ConfigSelection(default="auto", choices=[("auto", _("Automatic")), ("matroska", "MKV"), ("mp4", "MP4"), ("mpegts", "TS")])
# subtitles a link brings along (external_sub_tracks) saved with a download: next to the file (name.de.srt), or put
# into the file when it is an MKV (else next to it as well); languages: the box language and English, or all of them
config.plugins.iptvplayer.download_subtitles = ConfigSelection(default="off", choices=[("off", _("No")), ("srt", ".srt"), ("mkv", "MKV / .srt")])
config.plugins.iptvplayer.download_subtitles_lang = ConfigSelection(default="auto", choices=[("auto", _("System language") + " + " + _("English")), ("all", _("All"))])
# an HLS link with "[Language]" in its name: its master's other audio renditions as further tracks of the downloaded
# file (FFMPEGDownloader, iptv_extra_audios), or only the link's own audio
config.plugins.iptvplayer.download_all_audio = ConfigYesNo(default=True)
# same seconds-choices pattern as extplayer_infobar_timeout above - 5s
# matches the fixed duration IPTVDMNotification.showNotify() used before
# this was configurable
config.plugins.iptvplayer.IPTVDMNotificationDuration = ConfigSelection(default="5", choices=[
    ("1", "1 " + _("second")), ("2", "2 " + _("seconds")), ("3", "3 " + _("seconds")),
    ("4", "4 " + _("seconds")), ("5", "5 " + _("seconds")), ("6", "6 " + _("seconds")), ("7", "7 " + _("seconds")),
    ("8", "8 " + _("seconds")), ("9", "9 " + _("seconds")), ("10", "10 " + _("seconds"))
])

config.plugins.iptvplayer.IPTVWebIterface = ConfigYesNo(default=False)
config.plugins.iptvplayer.plugin_autostart = ConfigYesNo(default=False)
config.plugins.iptvplayer.plugin_autostart_method = ConfigSelection(default="wizard", choices=[("wizard", "wizard"), ("infobar", "infobar")])
# what E2iPlayer opens at its start: the host selection, the favourites or the host used last (EXIT -> host selection)
config.plugins.iptvplayer.start_host = ConfigSelection(default="", choices=[("", _("Host selection")), ("favourites", _("Favorites")), ("last", _("Last used host"))])
config.plugins.iptvplayer.last_host = ConfigText(default="", fixed_size=False)

config.plugins.iptvplayer.osk_type = ConfigSelection(default="", choices=[("", _("Auto")), ("system", _("System")), ("own", _("Own model"))])
config.plugins.iptvplayer.osk_layout = ConfigText(default="", fixed_size=False)
config.plugins.iptvplayer.osk_allow_suggestions = ConfigYesNo(default=True)
config.plugins.iptvplayer.osk_allow_search_history = ConfigYesNo(default=True)
config.plugins.iptvplayer.osk_remember_last_search = ConfigYesNo(default=True)
config.plugins.iptvplayer.osk_default_suggestions = ConfigSelection(default="", choices=[("", _("Auto")), ("none", _("None")), ("google", "google.com"), ("bing", "bing.com"), ("duckduckgo", "duckduckgo.com"), ("filmweb", "filmweb.pl"), ("imdb", "imdb.com")])
config.plugins.iptvplayer.osk_allow_host_suggestions = ConfigYesNo(default=True)
config.plugins.iptvplayer.osk_background_color = ConfigSelection(default="", choices=[('', _('Default')), ('transparent', _('Transparent')), ('#000000', _('Black')), ('#80000000', _('Darkgray')), ('#cc000000', _('Lightgray'))])
# the tightest element (the HD/SD input line: 26pt base in a fixed 36px-tall
# row) is already close to its limit, so the positive end is kept modest to
# avoid clipping instead of matching NewVirtualKeyBoard's wider 0-30 range
config.plugins.iptvplayer.osk_font_size_offset = ConfigSelectionNumber(min=-6, max=6, stepwidth=1, default=0, wraparound=False)
config.plugins.iptvplayer.osk_searchfield_align = ConfigSelection(default="left", choices=[("left", _("Left")), ("right", _("Right"))])
config.plugins.iptvplayer.osk_show_flags = ConfigYesNo(default=True)
# digits-only keypad for page numbers and number settings - off = full keyboard / row input as before
config.plugins.iptvplayer.osk_numpad = ConfigYesNo(default=True)


def GetMoviePlayerName(player):
    map = {"auto": _("auto"), "mini": _("internal"), "standard": _("standard"), 'exteplayer': _("external eplayer3"), 'extgstplayer': _("external gstplayer")}
    return map.get(player, _('unknown'))


def ConfigPlayer(player):
    return (player, GetMoviePlayerName(player))


config.plugins.iptvplayer.defaultMoviePlayer0 = ConfigSelection(default="auto", choices=[ConfigPlayer("auto"), ConfigPlayer("mini"), ConfigPlayer("standard"), ConfigPlayer('extgstplayer'), ConfigPlayer('exteplayer')])
config.plugins.iptvplayer.alternativeMoviePlayer0 = ConfigSelection(default="auto", choices=[ConfigPlayer("auto"), ConfigPlayer("mini"), ConfigPlayer("standard"), ConfigPlayer('extgstplayer'), ConfigPlayer('exteplayer')])
config.plugins.iptvplayer.defaultMoviePlayer = ConfigSelection(default="auto", choices=[ConfigPlayer("auto"), ConfigPlayer("mini"), ConfigPlayer("standard"), ConfigPlayer('extgstplayer'), ConfigPlayer('exteplayer')])
config.plugins.iptvplayer.alternativeMoviePlayer = ConfigSelection(default="auto", choices=[ConfigPlayer("auto"), ConfigPlayer("mini"), ConfigPlayer("standard"), ConfigPlayer('extgstplayer'), ConfigPlayer('exteplayer')])
# "standard" keeps the blue-key "Select movie player" picker showing just
# the 4 configured default/alternative slots (+ Auto), like before
# GetAvailableMoviePlayers() started listing every player directly -
# "extended" opts into that full list instead
config.plugins.iptvplayer.moviePlayerPickerMode = ConfigSelection(default="standard", choices=[("standard", _("Standard")), ("extended", _("Extended"))])

config.plugins.iptvplayer.SciezkaCache = ConfigDirectory(default="/hdd/IPTVCache/")  # , fixed_size = False)
config.plugins.iptvplayer.CacheDir = ConfigDirectory(default=config.plugins.iptvplayer.SciezkaCache.value)  # , fixed_size = False)
config.plugins.iptvplayer.NaszaTMP = ConfigDirectory(default="/tmp/")  # , fixed_size = False)
config.plugins.iptvplayer.TmpDir = ConfigDirectory(default=config.plugins.iptvplayer.NaszaTMP.value)  # , fixed_size = False)
# real user data (favourites, history, host order, ...), kept apart from the disposable CacheDir
config.plugins.iptvplayer.ConfigDir = ConfigDirectory(default="/etc/enigma2/IPTVPlayer/")  # , fixed_size = False)
config.plugins.iptvplayer.storageExpertMode = ConfigYesNo(default=False)

# 0 = never; the fake*Delete entries are action triggers handled in keyOK()
config.plugins.iptvplayer.cookiesCacheDeleteAfterDays = ConfigSelectionNumber(min=0, max=365, stepwidth=1, default=0, wraparound=False)
config.plugins.iptvplayer.fakeCookiesCacheDelete = ConfigSelection(default="fake", choices=[("fake", _("Delete now"))])
config.plugins.iptvplayer.jsCacheDeleteAfterDays = ConfigSelectionNumber(min=0, max=365, stepwidth=1, default=0, wraparound=False)
config.plugins.iptvplayer.fakeJSCacheDelete = ConfigSelection(default="fake", choices=[("fake", _("Delete now"))])
config.plugins.iptvplayer.subtitlesCacheDeleteAfterDays = ConfigSelectionNumber(min=0, max=365, stepwidth=1, default=0, wraparound=False)
config.plugins.iptvplayer.fakeSubtitlesCacheDelete = ConfigSelection(default="fake", choices=[("fake", _("Delete now"))])
config.plugins.iptvplayer.movieMetaDataCacheDeleteAfterDays = ConfigSelectionNumber(min=0, max=365, stepwidth=1, default=0, wraparound=False)
config.plugins.iptvplayer.fakeMovieMetaDataCacheDelete = ConfigSelection(default="fake", choices=[("fake", _("Delete now"))])
config.plugins.iptvplayer.fakeMoviePlayerDelete = ConfigSelection(default="fake", choices=[("fake", _("Delete now"))])
config.plugins.iptvplayer.fakeHostOrderDelete = ConfigSelection(default="fake", choices=[("fake", _("Delete now"))])
config.plugins.iptvplayer.fakeIconsCacheDelete = ConfigSelection(default="fake", choices=[("fake", _("Delete now"))])
config.plugins.iptvplayer.fakeSearchHistoryDelete = ConfigSelection(default="fake", choices=[("fake", _("Delete now"))])
config.plugins.iptvplayer.fakeFavouritesDelete = ConfigSelection(default="fake", choices=[("fake", _("Delete now"))])
config.plugins.iptvplayer.fakeAllCacheDelete = ConfigSelection(default="fake", choices=[("fake", _("Delete now"))])
config.plugins.iptvplayer.fakeAllConfigDelete = ConfigSelection(default="fake", choices=[("fake", _("Delete now"))])

config.plugins.iptvplayer.ZablokujWMV = ConfigYesNo(default=True)

config.plugins.iptvplayer.vkcom_login = ConfigLogin(default="", fixed_size=False)
config.plugins.iptvplayer.vkcom_password = ConfigSecret(default="", fixed_size=False)

config.plugins.iptvplayer.fichiercom_login = ConfigLogin(default="", fixed_size=False)
config.plugins.iptvplayer.fichiercom_password = ConfigSecret(default="", fixed_size=False)

config.plugins.iptvplayer.useSubtitlesParserExtension = ConfigYesNo(default=True)
config.plugins.iptvplayer.subsourceapi = ConfigSecret(default="", fixed_size=False)
config.plugins.iptvplayer.subdlapi = ConfigSecret(default="", fixed_size=False)
config.plugins.iptvplayer.wyzieapi = ConfigSecret(default="", fixed_size=False)
config.plugins.iptvplayer.opensuborg_login = ConfigLogin(default="", fixed_size=False)
config.plugins.iptvplayer.opensuborg_password = ConfigSecret(default="", fixed_size=False)
config.plugins.iptvplayer.opensubcom_apikey = ConfigSecret(default="", fixed_size=False)
config.plugins.iptvplayer.opensubcom_login = ConfigLogin(default="", fixed_size=False)
config.plugins.iptvplayer.opensubcom_password = ConfigSecret(default="", fixed_size=False)
config.plugins.iptvplayer.napisy24pl_login = ConfigLogin(default="", fixed_size=False)
config.plugins.iptvplayer.napisy24pl_password = ConfigSecret(default="", fixed_size=False)
config.plugins.iptvplayer.titulky_login = ConfigLogin(default="", fixed_size=False)
config.plugins.iptvplayer.titulky_password = ConfigSecret(default="", fixed_size=False)
config.plugins.iptvplayer.titlovi_login = ConfigLogin(default="", fixed_size=False)
config.plugins.iptvplayer.titlovi_password = ConfigSecret(default="", fixed_size=False)
config.plugins.iptvplayer.prijevodi_login = ConfigLogin(default="", fixed_size=False)
config.plugins.iptvplayer.prijevodi_password = ConfigSecret(default="", fixed_size=False)

config.plugins.iptvplayer.debugprint = ConfigSelection(default="", choices=[("", _("No")), ("console", _("Yes, to console")),
                                                                            ("debugfile", _("Yes, to file /hdd/iptv.dbg")),
                                                                            ("/tmp/iptv.dbg", _("Yes, to file /tmp/iptv.dbg")),
                                                                            ("/home/root/logs/iptv.dbg", _("Yes, to file /home/root/logs/iptv.dbg")),
                                                                            ])
config.plugins.iptvplayer.debug_clear_on_start = ConfigYesNo(default=True)
config.plugins.iptvplayer.debug_max_size = ConfigSelection(default="0", choices=[
    ("0", _("unlimited")), ("2", "2 MB"), ("5", "5 MB"), ("10", "10 MB"),
    ("20", "20 MB"), ("50", "50 MB"), ("100", "100 MB")])
config.plugins.iptvplayer.debug_on_limit = ConfigSelection(default="truncate", choices=[
    ("truncate", _("truncate the file")),
    ("rotate", _("rotate (keep the old one as iptv-<date>.dbg)"))])
config.plugins.iptvplayer.debug_rotate_keep = ConfigSelection(default="3", choices=[
    ("1", "1"), ("2", "2"), ("3", "3"), ("5", "5"), ("10", "10")])
config.plugins.iptvplayer.debug_keep_ffmpeg_cmd = ConfigYesNo(default=True)
config.plugins.iptvplayer.debug_keep_js_scripts = ConfigYesNo(default=True)

# icons


def _defaultIconsSize():
    # the grid tiles have a fixed pixel size at every resolution, so on a FHD/WQHD skin 100x100 looks small -
    # there the largest size is the default (only for users who never changed the option)
    try:
        from enigma import getDesktop
        if getDesktop(0).size().width() >= 1920:
            return "135"
    except Exception:
        printExc()
    return "100"


def _iconsSizeChoices():
    # the icon files are 180x180 and scaled down; 160 and 180 leave only one row on an HD screen
    sizes = ["100", "120", "135"]
    try:
        from enigma import getDesktop
        if getDesktop(0).size().width() >= 1920:
            sizes += ["160", "180"]
    except Exception:
        printExc()
    return [(size, "%sx%s" % (size, size)) for size in sizes]


config.plugins.iptvplayer.IconsSize = ConfigSelection(default=_defaultIconsSize(), choices=_iconsSizeChoices())
# icon grid (native and older): a count that does not fit shrinks the cells (native) or is cut to the screen (older)
config.plugins.iptvplayer.numOfRow = ConfigSelection(default="0", choices=[(str(n), str(n)) for n in range(1, 7)] + [("0", "auto")])
config.plugins.iptvplayer.numOfCol = ConfigSelection(default="0", choices=[(str(n), str(n)) for n in range(1, 13)] + [("0", "auto")])
# images with the native grid list (GRIDSUPPORT): the older hand-made icon grid instead. __init__.py reads
# it straight from the settings file when the plugin is loaded - takes effect after a GUI restart
config.plugins.iptvplayer.force_legacy_grid = ConfigYesNo(default=False)

config.plugins.iptvplayer.skinforceinternal = ConfigYesNo(default=False)
# "all screens" variant of skinforceinternal: also drives openChoiceBox()
# (on = our IPTVChoiceBoxWidget, off = native Enigma2 ChoiceBox)
config.plugins.iptvplayer.skinforceallinternal = ConfigYesNo(default=False)
config.plugins.iptvplayer.skin = ConfigSelection(default="", choices=GetSkinsList())
# the setting still names the HD version of a skin that is one with its Full HD version now
if GetMergedSkin(config.plugins.iptvplayer.skin.saved_value):
    config.plugins.iptvplayer.skin.value = GetMergedSkin(config.plugins.iptvplayer.skin.saved_value)
    config.plugins.iptvplayer.skin.save()
config.plugins.iptvplayer.use_colors = ConfigYesNo(default=True)
# clock/date in the app's own chrome header (E2iPlayerWidget,
# PlayerSelectorWidget, IPTVFavouritesMainWidget) - not to be confused
# with extplayer_infobanner_clockformat below, which is the clock inside
# the video PLAYER's on-screen info banner during playback
config.plugins.iptvplayer.show_header_clock = ConfigYesNo(default=True)
# font and row height of the item lists and their choice boxes (skinchrome.listFont)
config.plugins.iptvplayer.list_font_size = ConfigSelection(default="normal", choices=[('small', _('Small')), ('normal', _('Normal')), ('large', _('Large')), ('xlarge', _('Very large'))])
# MiniTV: the settings, the host selection and the INFO screen fill the screen and show the
# running TV picture in a TV frame (skinchrome.build_minitv), like the MiniTV skins' main list
config.plugins.iptvplayer.minitv_menus = ConfigYesNo(default=False)

# Pin code
config.plugins.iptvplayer.fakePin = ConfigSelection(default="fake", choices=[("fake", "****")])
config.plugins.iptvplayer.pin = ConfigText(default="0000", fixed_size=False)
config.plugins.iptvplayer.disable_live = ConfigYesNo(default=False)
config.plugins.iptvplayer.configProtectedByPin = ConfigYesNo(default=False)
config.plugins.iptvplayer.pluginProtectedByPin = ConfigYesNo(default=False)
# Own, separate pin for the configuration screens instead of sharing the
# plugin-start pin above - same "own pin instead of the shared one" pattern
# as the PIN of every host (components/iptvhostpin.py).
config.plugins.iptvplayer.configOwnPin = ConfigYesNo(default=False)
config.plugins.iptvplayer.fakeConfigPin = ConfigSelection(default="fake", choices=[("fake", "****")])
config.plugins.iptvplayer.configPincode = ConfigText(default="0000", fixed_size=False)
# a PIN protected host (iptvhostpin.py): its right PIN counts until E2iPlayer is closed, or it is asked every time
config.plugins.iptvplayer.host_pin_remember = ConfigYesNo(default=True)

config.plugins.iptvplayer.httpssslcertvalidation = ConfigYesNo(default=False)

# PROXY - the default is a placeholder example the user overwrites; a proxy
# URL is legitimately http as often as https, so S5332 does not apply here
config.plugins.iptvplayer.alternative_proxy1 = ConfigText(default="http://user:pass@ip:port", fixed_size=False)  # NOSONAR
config.plugins.iptvplayer.alternative_proxy2 = ConfigText(default="http://user:pass@ip:port", fixed_size=False)  # NOSONAR
config.plugins.iptvplayer.alternative_proxy3 = ConfigText(default="http://user:pass@ip:port", fixed_size=False)  # NOSONAR
config.plugins.iptvplayer.alternative_proxy4 = ConfigText(default="http://user:pass@ip:port", fixed_size=False)  # NOSONAR
config.plugins.iptvplayer.alternative_proxy5 = ConfigText(default="http://user:pass@ip:port", fixed_size=False)  # NOSONAR


def GetAlternativeProxyList():
    # (slot id, label, config) of every alternative proxy - the slot id is what a host's
    # "Use proxy server:" option stores; kept as literals so the labels stay translatable
    cp = config.plugins.iptvplayer
    return [("proxy_1", _("Alternative proxy server (1)"), cp.alternative_proxy1),
            ("proxy_2", _("Alternative proxy server (2)"), cp.alternative_proxy2),
            ("proxy_3", _("Alternative proxy server (3)"), cp.alternative_proxy3),
            ("proxy_4", _("Alternative proxy server (4)"), cp.alternative_proxy4),
            ("proxy_5", _("Alternative proxy server (5)"), cp.alternative_proxy5)]


def GetAlternativeProxyChoices():
    # choices for a host's "Use proxy server:" ConfigSelection
    return [("None", _("None"))] + [(slot, label) for slot, label, cfg in GetAlternativeProxyList()]


def GetAlternativeProxyUrl(slot):
    # the address of the chosen slot, '' for "None" or an unknown slot
    for currSlot, label, cfg in GetAlternativeProxyList():
        if currSlot == slot:
            return cfg.value
    return ''


# config.plugins.iptvplayer.captcha_bypass_order = ConfigSelection(default="", choices=[("", _("Internal, then external")), ("free", _("Only free")), ("free_pay", _("External free, then paid")), ("pay", _("External paid"))])
# config.plugins.iptvplayer.captcha_bypass_free = ConfigSelection(default="", choices=[("", _("None")), ("myjd", "MyJDownloader")])
# config.plugins.iptvplayer.captcha_bypass_pay = ConfigSelection(default="", choices=[("", _("None")), ("2captcha.com", "2captcha.com"), ("9kw.eu", "9kw.eu")])
config.plugins.iptvplayer.captcha_bypass = ConfigSelection(default="", choices=[("", _("Auto")), ("mye2i", "MyE2i"), ("2captcha.com", "2captcha.com"), ("9kw.eu", "9kw.eu"), ("deathbycaptcha.com", "DeathByCaptcha")])

# MyE2i: on = the address typed by hand needs a six-digit code (shown in the window title)
# and the QR code carries a one-time key, so nobody else in the network can hand results
# to the receiver; off = the plain address opens the page directly (the original behaviour)
config.plugins.iptvplayer.mye2i_security = ConfigYesNo(default=False)
# MyE2i: the browser the start page offers to open itself in on an Android phone (an
# intent:// link, see libs/mye2i_launcher.py) - the camera app opens the QR code in the
# default browser, mostly Chrome without extensions; "custom" = own launcher URI with {url} / {address}
config.plugins.iptvplayer.mye2i_browser = ConfigSelection(default="", choices=[("", _("Default browser")), ("kiwi", "Kiwi Browser"), ("yandex", "Yandex Browser"), ("edge", "Microsoft Edge"), ("edge_canary", "Microsoft Edge Canary"), ("edge_beta", "Microsoft Edge Beta"), ("edge_dev", "Microsoft Edge Dev"), ("custom", _("Own launcher URI"))])
config.plugins.iptvplayer.mye2i_launcher_uri = ConfigText(default="", fixed_size=False)
# MyE2i: close the start page (the box's page with the button) once the result reached the box;
# the tab with the captcha always closes itself
config.plugins.iptvplayer.mye2i_close_start_page = ConfigYesNo(default=False)

config.plugins.iptvplayer.api_key_9kweu = ConfigSecret(default="", fixed_size=False)
config.plugins.iptvplayer.api_key_2captcha = ConfigSecret(default="", fixed_size=False)
config.plugins.iptvplayer.deathbycaptcha_login = ConfigLogin(default="", fixed_size=False)
config.plugins.iptvplayer.deathbycaptcha_password = ConfigSecret(default="", fixed_size=False)

config.plugins.iptvplayer.myjd_login = ConfigLogin(default="", fixed_size=False)
config.plugins.iptvplayer.myjd_password = ConfigSecret(default="", fixed_size=False)
config.plugins.iptvplayer.myjd_jdname = ConfigText(default="", fixed_size=False)

config.plugins.iptvplayer.api_key_youtube = ConfigSecret(default="", fixed_size=False)

# Hosts lists
config.plugins.iptvplayer.fakeHostsList = ConfigSelection(default="fake", choices=[("fake", "  ")])


# External movie player settings
config.plugins.iptvplayer.fakExtMoviePlayerList = ConfigSelection(default="fake", choices=[("fake", "  ")])

# torrent playback through a local TorrServer (libs/torrserver.py) - the user installs the binary;
# off by default because a torrent client also sends data to other peers unless upload is disabled
config.plugins.iptvplayer.torrserver_enabled = ConfigYesNo(default=False)
# empty = search $PATH and the usual folders; a folder or the full path of the binary (OK in the
# configuration opens a file browser, the web interface takes it as text)
config.plugins.iptvplayer.torrserver_path = ConfigText(default="", fixed_size=False)
config.plugins.iptvplayer.torrserver_port = ConfigInteger(8090, (1024, 65535))
config.plugins.iptvplayer.torrserver_cache = ConfigSelection(default="64", choices=[("32", "32 MB"), ("64", "64 MB"), ("128", "128 MB"), ("256", "256 MB"), ("512", "512 MB")])
config.plugins.iptvplayer.torrserver_preload = ConfigSelection(default="50", choices=[("0", _("Off")), ("25", "25%"), ("50", "50%"), ("75", "75%"), ("100", "100%")])
config.plugins.iptvplayer.torrserver_upload = ConfigYesNo(default=False)
config.plugins.iptvplayer.torrserver_stop_on_exit = ConfigYesNo(default=True)
# TorrServer's own web interface (http://<receiver>:<port>) from other devices of the home network; off =
# bound to 127.0.0.1, only E2iPlayer reaches it (TorrServer's web interface has no password by default)
config.plugins.iptvplayer.torrserver_lan = ConfigYesNo(default=False)
# cache in RAM (default) or in a folder on HDD/USB - TorrServer then keeps the pieces in <folder>/TorrServer
config.plugins.iptvplayer.torrserver_cache_location = ConfigSelection(default="ram", choices=[("ram", _("RAM")), ("disk", _("Folder on HDD / USB"))])
config.plugins.iptvplayer.torrserver_cache_dir = ConfigDirectory(default="/media/hdd/")
config.plugins.iptvplayer.torrserver_disk_cache = ConfigSelection(default="2048", choices=[("1024", "1 GB"), ("2048", "2 GB"), ("4096", "4 GB"), ("8192", "8 GB"), ("16384", "16 GB"), ("32768", "32 GB")])
config.plugins.iptvplayer.torrserver_remove_cache = ConfigYesNo(default=True)
# TorrServer's own settings (BTSets) - values as TorrServer takes them: rates in KB/s, timeout in seconds
config.plugins.iptvplayer.torrserver_connections = ConfigSelection(default="25", choices=[("10", "10"), ("25", "25"), ("50", "50"), ("100", "100"), ("200", "200")])
config.plugins.iptvplayer.torrserver_dl_limit = ConfigSelection(default="0", choices=[("0", _("unlimited")), ("512", "512 KB/s"), ("1024", "1 MB/s"), ("2048", "2 MB/s"), ("5120", "5 MB/s"), ("10240", "10 MB/s")])
config.plugins.iptvplayer.torrserver_ul_limit = ConfigSelection(default="512", choices=[("0", _("unlimited")), ("128", "128 KB/s"), ("256", "256 KB/s"), ("512", "512 KB/s"), ("1024", "1 MB/s"), ("2048", "2 MB/s")])
config.plugins.iptvplayer.torrserver_readahead = ConfigSelection(default="95", choices=[("50", "50%"), ("75", "75%"), ("95", "95%"), ("100", "100%")])
config.plugins.iptvplayer.torrserver_timeout = ConfigSelection(default="30", choices=[("30", "30 s"), ("60", "60 s"), ("120", "2 min"), ("300", "5 min")])
config.plugins.iptvplayer.torrserver_encrypt = ConfigYesNo(default=False)
config.plugins.iptvplayer.torrserver_dlna = ConfigYesNo(default=False)

# hidden options
# config.plugins.iptvplayer.hiddenAllVersionInUpdate = ConfigYesNo(default=False)

config.plugins.iptvplayer.search_history_size = ConfigInteger(50, (0, 1000000))
config.plugins.iptvplayer.enableT9MainList = ConfigYesNo(default=True)
config.plugins.iptvplayer.rememberHistorySelection = ConfigYesNo(default=True)
config.plugins.iptvplayer.autoplay_start_delay = ConfigInteger(3, (0, 9))
# seconds a picture (TYPE_PICTURE) stays on screen before the sequencer goes on with the next row
config.plugins.iptvplayer.autoplay_picture_duration = ConfigInteger(10, (1, 99))
# "Select link" list: the quality of a link list closest to this wish starts without asking ('' = ask);
# auto_select_link tries the mirrors one after the other until one resolves and plays (tools/linkpicker.py)
config.plugins.iptvplayer.preferred_quality = ConfigSelection(default="", choices=[("", _("Ask")), ("max", _("Best")), ("2160", "2160p"), ("1080", "1080p"), ("720", "720p"), ("480", "480p"), ("360", "360p")])
config.plugins.iptvplayer.auto_select_link = ConfigYesNo(default=False)

config.plugins.iptvplayer.favourites_use_watched_flag = ConfigYesNo(default=True)
config.plugins.iptvplayer.watched_item_color = ConfigSelection(default="#808080", choices=COLORS_DEFINITONS)
config.plugins.iptvplayer.started_item_color = ConfigSelection(default="#FFFF00", choices=COLORS_DEFINITONS)
# downloaded / favourite items of a host list: colour of the title and the small marker at the end of the
# row; switched off = neither colour nor marker (same idea as the watched flag)
config.plugins.iptvplayer.mark_downloaded_items = ConfigYesNo(default=True)
config.plugins.iptvplayer.downloaded_item_color = ConfigSelection(default="#00FF00", choices=COLORS_DEFINITONS)
config.plugins.iptvplayer.mark_favourite_items = ConfigYesNo(default=True)
config.plugins.iptvplayer.favourite_item_color = ConfigSelection(default="#00FFFF", choices=COLORS_DEFINITONS)
# movie/series details on the info screen of hosts which support it (libs/moviemeta.py), asked in
# the order TMDb, IMDb, TVmaze (series), Cinemeta, OMDb; TMDb and OMDb need the user's own free API
# key, the others none; TMDb and IMDb texts come in meta_language where they have them
config.plugins.iptvplayer.meta_tmdb = ConfigYesNo(default=True)
config.plugins.iptvplayer.meta_imdb = ConfigYesNo(default=True)
config.plugins.iptvplayer.meta_tvmaze = ConfigYesNo(default=True)
config.plugins.iptvplayer.meta_cinemeta = ConfigYesNo(default=True)
config.plugins.iptvplayer.meta_omdb = ConfigYesNo(default=False)
config.plugins.iptvplayer.meta_language = ConfigSelection(default="auto", choices=[("auto", _("Auto")), ("ar", _("Arabic")), ("cs", _("Czech")), ("de", _("German")), ("el", _("Greek")), ("en", _("English")), ("es", _("Spanish")), ("fr", _("French")), ("hu", _("Hungarian")), ("it", _("Italian")), ("nl", _("Dutch")), ("pl", _("Polish")), ("pt", _("Portuguese")), ("ru", _("Russian")), ("tr", _("Turkish")), ("uk", _("Ukrainian"))])
config.plugins.iptvplayer.meta_tmdb_apikey = ConfigSecret(default="", fixed_size=False)
config.plugins.iptvplayer.meta_omdb_apikey = ConfigSecret(default="", fixed_size=False)
# 16:9 pictures (an episode's still, a title's backdrop) from the same services instead of the portrait poster: list icons of
# the hosts which set them, the info picture and the download sidecar .jpg
config.plugins.iptvplayer.meta_images_169 = ConfigYesNo(default=False)
# MENU -> "Trailer" of a list row / blue key of the INFO page (components/iptvtrailer.py): the trailer in the language
# of the details (auto = E2iPlayer's), a fixed language or the original one; the words added to the YouTube search
# (empty = the usual ones of the language, e.g. "Trailer Deutsch"); play the first hit at once instead of the list
config.plugins.iptvplayer.trailer_language = ConfigSelection(default="auto", choices=[("auto", _("Language of the details")), ("original", _("Original")), ("ar", _("Arabic")), ("cs", _("Czech")), ("de", _("German")), ("el", _("Greek")), ("en", _("English")), ("es", _("Spanish")), ("fr", _("French")), ("hu", _("Hungarian")), ("it", _("Italian")), ("nl", _("Dutch")), ("pl", _("Polish")), ("pt", _("Portuguese")), ("ru", _("Russian")), ("tr", _("Turkish")), ("uk", _("Ukrainian"))])
config.plugins.iptvplayer.trailer_search_suffix = ConfigText(default="", fixed_size=False)
config.plugins.iptvplayer.trailer_autoplay = ConfigYesNo(default=False)
config.plugins.iptvplayer.sidecar_enabled = ConfigYesNo(default=True)
config.plugins.iptvplayer.normalize_media_names = ConfigYesNo(default=True)
# rows per page of the lists a host pages itself (a long season or list the site sends in one piece):
# "" = the host's own size, "0" = no paging (the whole list on one page)
config.plugins.iptvplayer.local_page_size = ConfigSelection(default="", choices=[("", _("Default")), ("0", _("Off")), ("50", "50"), ("100", "100"), ("200", "200"), ("500", "500")])
# OFF by default. The resolvers VidCore / VidUp / VidFast cannot decrypt
# their links on the box - they send the site's encrypted stream token
# (which carries the TMDb id of what is being played) to the third-party
# web service enc-dec.app (VidEasy, VidLink and Peachify decrypt on the
# box since 09.10.2026). The settings screen makes the user confirm twice before
# this can be turned on (see ConfigMenu._confirmExternalResolve).
config.plugins.iptvplayer.allow_external_resolve = ConfigYesNo(default=False)


def IsPluginBrowserEntryShown():
    # The plugin browser, the extension list (blue button) and the main menu are the three places the
    # player itself can be started from. The browser entry stays on whenever it would otherwise be the
    # last way in (also if the settings file was edited by hand), so switching everything off can never
    # lock the player out.
    cp = config.plugins.iptvplayer
    return cp.showinPluginBrowser.value or not (cp.showinextensions.value or cp.showinMainMenu.value)


def IsExternalResolveAllowed():
    # asked by parserVIDCORE (vidcore / vidup / vidfast) before it contacts
    # enc-dec.app
    return config.plugins.iptvplayer.allow_external_resolve.value


def IsVidcoreResolvable():
    # asked by the hosts that offer vidcore / vidup / vidfast links: parserVIDCORE runs
    # their player in QuickJS (package quickjs), enc-dec.app is only the fallback
    from Plugins.Extensions.IPTVPlayer.tools.e2ijs import quickjs_available
    return quickjs_available() or config.plugins.iptvplayer.allow_external_resolve.value


def IsSidecarEnabled():
    # single central place hosts ask whether to create sidecar .txt/.jpg files,
    # instead of each host keeping its own copy of this config option
    return config.plugins.iptvplayer.sidecar_enabled.value


def GetLocalPageSize(hostDefault):
    # rows per page for the hosts that page a long list themselves (LOCAL_PAGE_SIZE); "Off" gives a size no list
    # reaches, so the host's own paging maths shows everything on one page without a "Next page" row
    value = config.plugins.iptvplayer.local_page_size.value
    if value == "0":
        return 1000000
    if value.isdigit():
        return int(value)
    return hostDefault


def GetConfigExpectedPin():
    # '' means "no own pin configured" - checkPin() in iptvplayerwidget.py
    # (and pinCallback() in plugin.py) already fall back to the shared
    # config.plugins.iptvplayer.pin in that case, same convention as the
    # host PINs (iptvhostpin.GetHostPinCode()).
    if config.plugins.iptvplayer.configOwnPin.value and 4 == len(config.plugins.iptvplayer.configPincode.value):
        return config.plugins.iptvplayer.configPincode.value
    return ''


def IsMediaNamingNormalized():
    # shared toggle for every host that produces media-server friendly item
    # titles ("Show - SxxExx - Title" / "Title (Year)" / "Show - Title
    # (YYYY-MM-DD)") instead of the site's raw label - currently the mediathek
    # hosts (ARD/ZDF/ARTE/ORF/SRG), serienstream.to and hdfilme. The download
    # filename is derived from the item title, so this normalises that too.
    return config.plugins.iptvplayer.normalize_media_names.value


config.plugins.iptvplayer.usepycurl = ConfigYesNo(default=False)

###################################################

config.plugins.iptvplayer.extplayer_summary = ConfigSelection(default="yes", choices=[('auto', _('Auto')), ('yes', _('Yes')), ('no', _('No'))])
config.plugins.iptvplayer.lcd_cover = ConfigYesNo(default=True)
config.plugins.iptvplayer.lcd_cover_size = ConfigSelection(default="small", choices=[('small', _('Small (16:9)')), ('column', _('Medium (beside the title)')), ('poster', _('Large (title below)')), ('side', _('Large (info on the right)'))])
config.plugins.iptvplayer.lcd_cover_fit = ConfigSelection(default="auto", choices=[('auto', _('Automatic (crop or blurred background)')), ('crop', _('Fill the field (crop)')), ('fit', _('Whole picture (black bars)'))])
config.plugins.iptvplayer.lcd_font_size = ConfigSelection(default="large", choices=[('normal', _('Normal')), ('large', _('Large')), ('xlarge', _('Very large')), ('xxlarge', _('Extra large'))])
config.plugins.iptvplayer.lcd_time_format = ConfigSelection(default="minutes", choices=[('minutes', _('Minutes')), ('seconds', _('With seconds'))])
config.plugins.iptvplayer.lcd_long_titles = ConfigSelection(default="scroll", choices=[('scroll', _('Scroll')), ('pages', _('Page by page')), ('shrink', _('Smaller text'))])
config.plugins.iptvplayer.lcd_title_runs = ConfigSelection(default="2", choices=[('0', _('Endless')), ('1', '1'), ('2', '2'), ('3', '3'), ('5', '5')])
config.plugins.iptvplayer.lcd_poster_time = ConfigSelection(default="70", choices=[(str(p), '%d %%' % p) for p in (50, 60, 70, 80, 90, 100)])
config.plugins.iptvplayer.lcd_poster_title = ConfigSelection(default="100", choices=[(str(p), '%d %%' % p) for p in (70, 80, 90, 100, 110, 120, 130)])
LCD_SIDE_ROW_CHOICES = [('none', _('None')), ('clock', _('Time')), ('date', _('Date')), ('end', _('End time')), ('remaining', _('Remaining')), ('elapsed', _('Played')), ('length', _('Length')), ('percent', _('Percent'))]
config.plugins.iptvplayer.lcd_side_row1 = ConfigSelection(default="clock", choices=LCD_SIDE_ROW_CHOICES)
config.plugins.iptvplayer.lcd_side_row2 = ConfigSelection(default="end", choices=LCD_SIDE_ROW_CHOICES)
config.plugins.iptvplayer.lcd_side_row3 = ConfigSelection(default="remaining", choices=LCD_SIDE_ROW_CHOICES)
config.plugins.iptvplayer.lcd_side_row4 = ConfigSelection(default="none", choices=LCD_SIDE_ROW_CHOICES)
LCD_SIDE_SIZE_CHOICES = [(str(p), '%d %%' % p) for p in (50, 60, 70, 80, 90, 100, 110, 120, 130, 140, 150)]
config.plugins.iptvplayer.lcd_side_size1 = ConfigSelection(default="100", choices=LCD_SIDE_SIZE_CHOICES)
config.plugins.iptvplayer.lcd_side_size2 = ConfigSelection(default="100", choices=LCD_SIDE_SIZE_CHOICES)
config.plugins.iptvplayer.lcd_side_size3 = ConfigSelection(default="100", choices=LCD_SIDE_SIZE_CHOICES)
config.plugins.iptvplayer.lcd_side_size4 = ConfigSelection(default="100", choices=LCD_SIDE_SIZE_CHOICES)
config.plugins.iptvplayer.lcd_side_title = ConfigSelection(default="full", choices=[('full', _('Whole width')), ('picture', _('Below the picture'))])
config.plugins.iptvplayer.lcd_side_labels = ConfigYesNo(default=False)
config.plugins.iptvplayer.lcd_side_align = ConfigSelection(default="right", choices=[('right', _('Right')), ('center', _('Centered'))])
config.plugins.iptvplayer.lcd_side_lines = ConfigYesNo(default=True)
config.plugins.iptvplayer.lcd_bar_color = ConfigSelection(default="red", choices=[('red', _('Red')), ('green', _('Green')), ('blue', _('Blue')), ('yellow', _('Yellow')), ('orange', _('Orange')), ('cyan', _('Cyan')), ('magenta', _('Magenta')), ('white', _('White')), ('gradient', _('Gradient: green, yellow, red'))])
config.plugins.iptvplayer.lcd_bar_frame = ConfigSelection(default="white", choices=[('white', _('White')), ('grey', _('Grey')), ('same', _('Same as the bar')), ('none', _('No frame'))])
config.plugins.iptvplayer.use_clear_iframe = ConfigYesNo(default=False)
config.plugins.iptvplayer.show_iframe = ConfigYesNo(default=True)
config.plugins.iptvplayer.iframe_file = ConfigIPTVFileSelection(fileMatch=r"^.*\.mvi$", default="/usr/share/enigma2/radio.mvi")
config.plugins.iptvplayer.clear_iframe_file = ConfigIPTVFileSelection(fileMatch=r"^.*\.mvi$", default="/usr/share/enigma2/black.mvi")
# audio playback in the external player: the title's picture (else the host logo) stays on the screen, over the iframe
config.plugins.iptvplayer.audio_cover = ConfigSelection(default="small", choices=[("off", _("Off")), ("small", _("Small, in the middle")), ("full", _("Full screen"))])
# the title's poster in the middle of the screen while the external player opens the stream (startCover)
config.plugins.iptvplayer.start_cover = ConfigYesNo(default=True)
# the plugin version that last showed the "missing parts of e2iplayer-deps" note (once per version)
config.plugins.iptvplayer.deps_hint_version = ConfigText(default="", fixed_size=False)
# screensaver (iptvscreensaver.py: moving logo/cover, title and clock on black) after this many seconds without a key:
# audio = audio-only playback in the external player; menu = every E2iPlayer screen except the players, where
# "hide" only hides the E2iPlayer windows while live TV runs behind them (the black screensaver without live TV)
# audio: 5 s = right after the start (no black screen), and again 5 s after a key ended it
config.plugins.iptvplayer.screensaver_audio = ConfigSelection(default="5", choices=[("0", _("Off")), ("5", _("5 seconds")), ("15", _("15 seconds")), ("30", _("30 seconds")), ("60", _("1 minute")), ("120", "2 " + _("minutes")), ("300", "5 " + _("minutes"))])
config.plugins.iptvplayer.screensaver_menu = ConfigSelection(default="300", choices=[("0", _("Off")), ("60", _("1 minute")), ("120", "2 " + _("minutes")), ("300", "5 " + _("minutes")), ("600", "10 " + _("minutes")), ("900", "15 " + _("minutes"))])
config.plugins.iptvplayer.screensaver_menu_mode = ConfigSelection(default="hide", choices=[("hide", _("Hide the menu (live TV visible)")), ("black", _("Black screensaver"))])

config.plugins.iptvplayer.remember_last_position = ConfigYesNo(default=False)
config.plugins.iptvplayer.remember_last_position_time = ConfigInteger(0, (0, 99))
config.plugins.iptvplayer.fakeExtePlayer3 = ConfigSelection(default="fake", choices=[("fake", " ")])
config.plugins.iptvplayer.rambuffer_sizemb_network_proto = ConfigInteger(0, (0, 999))
config.plugins.iptvplayer.rambuffer_sizemb_files = ConfigInteger(0, (0, 999))
config.plugins.iptvplayer.aac_software_decode = ConfigYesNo(default=False)
config.plugins.iptvplayer.ac3_software_decode = ConfigYesNo(default=False)
config.plugins.iptvplayer.eac3_software_decode = ConfigYesNo(default=False)
config.plugins.iptvplayer.dts_software_decode = ConfigYesNo(default=False)
config.plugins.iptvplayer.wma_software_decode = ConfigYesNo(default=True)
config.plugins.iptvplayer.mp3_software_decode = ConfigYesNo(default=False)
config.plugins.iptvplayer.stereo_software_decode = ConfigYesNo(default=False)
config.plugins.iptvplayer.software_decode_as = ConfigSelection(default="pcm", choices=[("pcm", "PCM"), ("lpcm", "LPCM")])
# exteplayer3 188 (shown only when the installed player reports it in EPLAYER3_EXTENDED): audio the box or the
# receiver cannot play, converted by the player ("xcode"); only forced subtitle cues ("forcedonly"); HLS / DASH
# variant picked by the player, only the default audio renditions, a resolution limit for H.264
config.plugins.iptvplayer.exteplayer_dts_transcode = ConfigSelection(default="off", choices=[("off", _("Off")), ("ac3", "AC3 5.1"), ("eac3", "E-AC-3 5.1")])
config.plugins.iptvplayer.exteplayer_truehd_transcode = ConfigSelection(default="off", choices=[("off", _("Off")), ("ac3", "AC3 5.1"), ("eac3", "E-AC-3 5.1")])
config.plugins.iptvplayer.exteplayer_heaac_transcode = ConfigYesNo(default=False)
config.plugins.iptvplayer.exteplayer_forced_subtitles = ConfigYesNo(default=False)
config.plugins.iptvplayer.exteplayer_hls_quality = ConfigSelection(default="0", choices=[("0", _("Auto")), ("1", _("Lowest"))])
config.plugins.iptvplayer.exteplayer_default_audio_only = ConfigYesNo(default=False)
config.plugins.iptvplayer.exteplayer_h264_limit = ConfigSelection(default="0x0", choices=[("0x0", _("Off")), ("1920x1080", "1920x1080"), ("1280x720", "1280x720"), ("1024x576", "1024x576"), ("720x576", "720x576")])
config.plugins.iptvplayer.aac_mix = ConfigSelection(default=None, choices=[(None, _("from E2 settings"))])
config.plugins.iptvplayer.ac3_mix = ConfigSelection(default=None, choices=[(None, _("from E2 settings"))])

config.plugins.iptvplayer.extplayer_infobar_timeout = ConfigSelection(default="5", choices=[
    ("1", "1 " + _("second")), ("2", "2 " + _("seconds")), ("3", "3 " + _("seconds")),
    ("4", "4 " + _("seconds")), ("5", "5 " + _("seconds")), ("6", "6 " + _("seconds")), ("7", "7 " + _("seconds")),
    ("8", "8 " + _("seconds")), ("9", "9 " + _("seconds")), ("10", "10 " + _("seconds"))
])
config.plugins.iptvplayer.extplayer_aspect = ConfigSelection(default=None, choices=[(None, _("from E2 settings"))])
config.plugins.iptvplayer.extplayer_policy = ConfigSelection(default=None, choices=[(None, _("from E2 settings"))])
config.plugins.iptvplayer.extplayer_policy2 = ConfigSelection(default=None, choices=[(None, _("from E2 settings"))])

config.plugins.iptvplayer.extplayer_subtitle_auto_enable = ConfigYesNo(default=True)
config.plugins.iptvplayer.extplayer_subtitle_font = ConfigSelection(default="Regular", choices=[("Regular", "Regular")])
config.plugins.iptvplayer.extplayer_subtitle_font_size = ConfigInteger(40, (20, 90))
config.plugins.iptvplayer.extplayer_subtitle_font_color = ConfigSelection(default="#FFFFFF", choices=COLORS_DEFINITONS)
config.plugins.iptvplayer.extplayer_subtitle_wrapping_enabled = ConfigYesNo(default=False)
config.plugins.iptvplayer.extplayer_subtitle_line_height = ConfigInteger(40, (20, 999))
config.plugins.iptvplayer.extplayer_subtitle_line_spacing = ConfigInteger(4, (0, 99))
config.plugins.iptvplayer.extplayer_subtitle_background = ConfigSelection(default="#000000", choices=[('transparent', _('Transparent')), ('#000000', _('Black')), ('#80000000', _('Darkgray')), ('#cc000000', _('Lightgray'))])

config.plugins.iptvplayer.extplayer_subtitle_border_color = ConfigSelection(default="#000000", choices=COLORS_DEFINITONS)
config.plugins.iptvplayer.extplayer_subtitle_shadow_color = ConfigSelection(default="#000000", choices=COLORS_DEFINITONS)

config.plugins.iptvplayer.extplayer_subtitle_border_enabled = ConfigYesNo(default=True)
config.plugins.iptvplayer.extplayer_subtitle_shadow_enabled = ConfigYesNo(default=False)

config.plugins.iptvplayer.extplayer_subtitle_border_width = ConfigInteger(3, (1, 6))
config.plugins.iptvplayer.extplayer_subtitle_shadow_xoffset = ConfigInteger(3, (-6, 6))
config.plugins.iptvplayer.extplayer_subtitle_shadow_yoffset = ConfigInteger(3, (-6, 6))
config.plugins.iptvplayer.extplayer_subtitle_pos = ConfigInteger(50, (0, 400))
config.plugins.iptvplayer.extplayer_subtitle_box_valign = ConfigSelection(default="bottom", choices=[("bottom", _("bottom")), ("center", _("center")), ("top", _("top"))])
config.plugins.iptvplayer.extplayer_subtitle_box_height = ConfigInteger(240, (50, 400))

config.plugins.iptvplayer.extplayer_infobanner_clockformat = ConfigSelection(default="", choices=[("", _("None")), ("24", _("24 hour format")), ("12", _("12 hour format"))])

# "modern_small" is the standard player skin, the compact variant of "modern" (a lower infobar). The former standard
# skin keeps its folder "default" (other skins and the scaled images fall back to it) and is called "classic"
config.plugins.iptvplayer.extplayer_skin = ConfigSelection(default="modern_small", choices=[("modern", _("modern")), ("modern_small", _("modern small")), ("default", _("classic")), ("black", _("black")), ("red", _("red")), ("blue", _("blue")), ("green", _("green")), ("black-white", _("black&white")), ("cobalt", _("cobalt")), ("jersey", _("jersey")), ("navy", _("navy")), ("line", _("line"))])
# backdrop (fanart) of a title behind the INFO page, the "Select link" list and the player's panels
# (components/iptvbackdrop.py): the host's own picture, "online" also the one of the metadata services,
# "only_online" never the host's
config.plugins.iptvplayer.backdrop = ConfigSelection(default="online", choices=[("off", _("Off")), ("host", _("Only from the host")), ("online", _("From the host, else online")), ("only_online", _("Only online"))])
# the backdrop over the paused picture of a film
config.plugins.iptvplayer.backdrop_pause = ConfigYesNo(default=False)
# the INFO key in the player: the infobar and the INFO window at once, or the infobar alone first
config.plugins.iptvplayer.extplayer_info_key = ConfigSelection(default="both", choices=[("both", _("Info bar and INFO window")), ("infobar", _("Info bar first, INFO window on the second press"))])
# the player's INFO panels: rounded, dark or the title's backdrop / poster under them, blurred and darkened
config.plugins.iptvplayer.infopanel_background = ConfigSelection(default="picture", choices=[("dark", _("Dark")), ("picture", _("Picture of the title, blurred"))])


########################################################
# Generate list of hosts options for Enabling/Disabling
########################################################

class ConfigIPTVHostOnOff(ConfigOnOff):
    def __init__(self, default=False):
        ConfigOnOff.__init__(self, default=default)


gListOfHostsNames = GetHostsList()
for hostName in gListOfHostsNames:
    try:
        # as default all hosts are enabled
        setattr(config.plugins.iptvplayer, 'host' + hostName, ConfigIPTVHostOnOff(default=True))
    except Exception:
        printExc(hostName)


def GetListOfHostsNames():
    return gListOfHostsNames
