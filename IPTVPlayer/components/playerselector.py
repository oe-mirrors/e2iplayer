# -*- coding: utf-8 -*-
#
#  Player Selector
#
#  $Id$
#  Page Punkte weiter ausseinander - 132
#  Version dazu gebaut , skin 14 , 227-229
from os import stat as os_stat
from os.path import isfile
from sys import modules

from enigma import BT_SCALE, RT_HALIGN_LEFT, RT_VALIGN_CENTER, eListboxPythonMultiContent, ePoint, getDesktop

from skin import parseColor
from Components.ActionMap import ActionMap, HelpableActionMap
from Components.config import config
from Components.Label import Label
from Components.MultiContent import MultiContentEntryPixmapAlphaBlend
from Components.Sources.List import List
from Components.Sources.StaticText import StaticText
from Screens.MessageBox import MessageBox
from Screens.Screen import Screen
from Tools.BoundFunction import boundFunction
from Tools.Directories import SCOPE_PLUGINS, resolveFilename
from Tools.LoadPixmap import LoadPixmap
from Tools.NumericalTextInput import NumericalTextInput

from Plugins.Extensions.IPTVPlayer import GRIDSUPPORT, _
from Plugins.Extensions.IPTVPlayer.components import skinchrome
from Plugins.Extensions.IPTVPlayer.components.cover import Cover3
from Plugins.Extensions.IPTVPlayer.components.iptvchoicebox import IPTVChoiceBoxItem, IPTVChoiceBoxWidget, openChoiceBox
from Plugins.Extensions.IPTVPlayer.components.iptvlcd import infoSummaryIfWanted, lcdSetInfo, listSummaryIfWanted
from Plugins.Extensions.IPTVPlayer.components.iptvlist import IPTVPlayerSelectorContextMenuChoiceBoxList, IPTVRadioButtonList, fitPixmapInBox
from Plugins.Extensions.IPTVPlayer.tools.iptvhostgroups import IsFolderKey
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import GetAvailableIconSize, GetHostInfo, GetHostListTitle, GetHostOrderDir, GetHostTitle, GetIPTVPlayerVersion, GetIconDir, GetLogoDir, findT9JumpIndex, getHostsPath, printDBG, printExc

# icons a folder inside a group can get (group icons of PlayerSelector/groups/), "folder" is the plain one
_FOLDER_ICONS = ('folder', 'moviesandseries', 'cartoonsandanime', 'documentary', 'sport', 'music', 'live', 'news', 'iptv', 'science', 'worldwide', 'others')


def _getSearchResultItemHeight(screenwidth):
    # taller than IPTVMainNavigatorList's own default item height
    # (35/40/55), which IPTVHostSearchResultList would otherwise inherit -
    # gives the logo more room to grow. Shared with _getSearchResultsHeight
    # below so the popup is always sized to fit these taller rows. Matches
    # PlayerSelectorHostList's row height (list mode) so both places that
    # show a host/group logo in front of a name look the same
    if screenwidth >= 2560:
        return 90
    elif screenwidth == 1920:
        return 64
    return 56


def _getContextMenuHeight(numItems):
    # same tier-aware height+cap formula as e.g. iptvplayerwidget.py's
    # own _getMoviePlayerPickerHeight()/iptvdmui.py's
    # _getActionListHeight() - a plain, un-iconed options list, so the
    # standard 35/40/55 item height (not _getSearchResultsHeight()'s
    # taller logo-row height right below, which would oversize this
    # popup). Shared by both PlayerSelectorWidget variants' own
    # openContextMenu().
    itemH, scale = skinchrome.listRowHeight()
    height = int(numItems * itemH / scale) + 146
    return min(height, 660)


def _getSearchResultsHeight(numItems):
    # same reference-space-vs-real-pixels reasoning, and the same
    # footerMargin derivation, as E2iPlayerWidget's own
    # _getMoviePlayerPickerHeight (iptvplayerwidget.py) - can't reuse
    # that method directly since it's a different class, but this one
    # module-level function is shared by both PlayerSelectorWidget
    # variants below (GRIDSUPPORT and Legacy). itemH comes from
    # _getSearchResultItemHeight() so this stays in sync with
    # IPTVHostSearchResultList's actual (enlarged) row height. Capped at
    # 660 (out of the chrome skin's 720-tall reference canvas, the same
    # reference height every tier's own PlayerSelectorWidget popup is
    # scaled up from) so a large result set scrolls
    # (scrollbarMode="showAlways" is already declared on the list widget)
    # instead of growing the popup past the screen edge.
    screenwidth = getDesktop(0).size().width()
    itemH = _getSearchResultItemHeight(screenwidth)
    scale = 2.0 if screenwidth >= 2560 else (1.5 if screenwidth >= 1920 else 1.0)
    height = int(numItems * itemH / scale) + 146
    return min(height, 660)


# icon-grid cell templates (one mode per IconsSize setting, the icon files are
# 180x180 and scaled to it) - identical at every resolution tier since the marker-frame
# PNG (marker/marker145/165/180/205/225.png, loaded via setSelectionPixmap())
# isn't auto-scaled by resolution=, so the cell size has to stay a true
# fixed pixel size regardless of tier (see the HD/FHD/WQHD skin strings
# below). Shared by both grid screens that use this exact cell shape
# (PlayerSelectorWidget's own grid mode and SearchResultGridWidget).
# Row tuple: (pixmap, name, idx, key, label) - the label (index 4) is the name
# of an own folder written over the lower part of its icon, "" for every
# other entry, drawn twice: black 2 px down/right as a shadow, then white.
# The texts end where the icon ends (the widest element of a mode must stay
# the pixmap, XmlMultiContent turns a widest text into a "rest of the row"
# width). No textBorderColor: XmlMultiContent passes it on as a string,
# which eListboxPythonMultiContent reads as a row-data colour index
# (IndexError on every repaint).
_GRID_TEMPLATES = """<templates>
                        <template name="Default" fonts="Regular;19,Regular;22,Regular;25,Regular;30,Regular;34">
                            <mode name="default" itemHeight="145" itemWidth="145">
                                <pixmap index="0" position="22,22" size="100,100" alpha="blend" scale="centerScaled" />
                                <text index="4" position="24,72" size="98,50" font="0" horizontalAlignment="center" verticalAlignment="bottom" wrap="wrap" foregroundColor="#000000" foregroundColorSelected="#000000" />
                                <text index="4" position="22,70" size="100,50" font="0" horizontalAlignment="center" verticalAlignment="bottom" wrap="wrap" foregroundColor="#ffffff" foregroundColorSelected="#ffffff" />
                            </mode>
                            <mode name="120" itemHeight="165" itemWidth="165">
                                <pixmap index="0" position="22,22" size="120,120" alpha="blend" scale="centerScaled" />
                                <text index="4" position="24,84" size="118,58" font="1" horizontalAlignment="center" verticalAlignment="bottom" wrap="wrap" foregroundColor="#000000" foregroundColorSelected="#000000" />
                                <text index="4" position="22,82" size="120,58" font="1" horizontalAlignment="center" verticalAlignment="bottom" wrap="wrap" foregroundColor="#ffffff" foregroundColorSelected="#ffffff" />
                            </mode>
                            <mode name="135" itemHeight="180" itemWidth="180">
                                <pixmap index="0" position="22,22" size="135,135" alpha="blend" scale="centerScaled" />
                                <text index="4" position="24,93" size="133,64" font="2" horizontalAlignment="center" verticalAlignment="bottom" wrap="wrap" foregroundColor="#000000" foregroundColorSelected="#000000" />
                                <text index="4" position="22,91" size="135,64" font="2" horizontalAlignment="center" verticalAlignment="bottom" wrap="wrap" foregroundColor="#ffffff" foregroundColorSelected="#ffffff" />
                            </mode>
                            <mode name="160" itemHeight="205" itemWidth="205">
                                <pixmap index="0" position="22,22" size="160,160" alpha="blend" scale="centerScaled" />
                                <text index="4" position="24,109" size="158,75" font="3" horizontalAlignment="center" verticalAlignment="bottom" wrap="wrap" foregroundColor="#000000" foregroundColorSelected="#000000" />
                                <text index="4" position="22,107" size="160,75" font="3" horizontalAlignment="center" verticalAlignment="bottom" wrap="wrap" foregroundColor="#ffffff" foregroundColorSelected="#ffffff" />
                            </mode>
                            <mode name="180" itemHeight="225" itemWidth="225">
                                <pixmap index="0" position="22,22" size="180,180" alpha="blend" scale="centerScaled" />
                                <text index="4" position="24,119" size="178,85" font="4" horizontalAlignment="center" verticalAlignment="bottom" wrap="wrap" foregroundColor="#000000" foregroundColorSelected="#000000" />
                                <text index="4" position="22,117" size="180,85" font="4" horizontalAlignment="center" verticalAlignment="bottom" wrap="wrap" foregroundColor="#ffffff" foregroundColorSelected="#ffffff" />
                            </mode>
                        </template>
                    </templates>"""


# (position, size) of the central "grid" widget, per tier - identical
# between PlayerSelectorWidget's icon-grid and "List view" modes; only
# the widget declared there differs (_gridModeWidget()/_listModeWidget()
# below), everything else about the screen is shared too (see
# _buildPlayerSelectorSkin() below). List mode never needs GRIDSUPPORT's
# newer skin engine at all - only the icon-grid mode does.
#
# The heights leave room for the "hostinfo" line between grid and
# statustext without losing an icon row: eListbox's grid mode fits
# (height + spacing) / (cell + spacing) rows, which gives the same row
# count for all three cell sizes (145/165/180, spacing 20) as the old
# 460/705/940 did - 2/2/2 at HD, 4/3/3 at FHD, 5/5/4 at WQHD. "List
# view" (rows 56/64/90) shows one row less at HD and FHD (7, 10), the
# same 10 at WQHD.
_PLAYER_SELECTOR_GRID_GEOM = {
    'HD': ("20,104", "980,430"),
    'FHD': ("30,150", "1470,660"),
    'WQHD': ("40,200", "1960,905"),
}


# MiniTV (skinchrome.miniTvEnabled()): the screen fills the display (width, height, scale, margin),
# the grid and its text lines keep their place on the left, narrowed by the TV frame on the right
_PLAYER_SELECTOR_MINITV = {
    'HD': (1280, 720, 1.0, 20),
    'FHD': (1920, 1080, 1.5, 30),
    'WQHD': (2560, 1440, 2.0, 40),
}


def _miniTvGridWidth(tier):
    # grid from margin (its left edge) to half a margin before the frame, the frame half a margin
    # from the right edge: at HD with 135 icons that is 4 columns instead of 3
    screenW, _screenH, scale, margin = _PLAYER_SELECTOR_MINITV[tier]
    return screenW - skinchrome.miniTvSize(scale)[0] - 2 * margin


def _miniTvFrameX(tier):
    screenW, _screenH, scale, margin = _PLAYER_SELECTOR_MINITV[tier]
    return screenW - skinchrome.miniTvSize(scale)[0] - margin // 2


def _gridGeom(tier, miniTv):
    position, size = _PLAYER_SELECTOR_GRID_GEOM[tier]
    if miniTv:
        size = "%d,%s" % (_miniTvGridWidth(tier), size.split(',')[1])
    return position, size


_GRID_SPACING = 20


def _gridRowsCols():
    # "Number of rows" / "Number of columns" (0 = auto)
    try:
        return int(config.plugins.iptvplayer.numOfRow.value), int(config.plugins.iptvplayer.numOfCol.value)
    except Exception:
        return 0, 0


def _gridNaturalCell(iconSize):
    # the cell of an IconsSize mode of _GRID_TEMPLATES: 145/165/180/205/225
    return (iconSize if iconSize in (100, 120, 135, 160, 180) else 100) + 45


def _gridLayout(tier, miniTv, iconSize):
    # (position, size) of the native grid widget. The cell keeps the size of "Service icon size" (145/165/180);
    # with rows/columns set the widget is cut to that many cells, centred in its area (which already leaves the
    # MiniTV frame free). More than fit at that size are cut to what fits, like the older grid does
    position, size = _gridGeom(tier, miniTv)
    rows, cols = _gridRowsCols()
    if not rows and not cols:
        return position, size
    x, y = [int(v) for v in position.split(',')]
    w, h = [int(v) for v in size.split(',')]
    # the grid fits width // (cell + spacing) columns (box test: one spacing less showed a column less), plus
    # room for the scrollbar; rows the same without it
    sp = _GRID_SPACING
    cell = _gridNaturalCell(iconSize)
    newW, newH = w, h
    if cols:
        cols = max(1, min(cols, (w - sp) // (cell + sp)))
        newW = min(w, cols * (cell + sp) + sp)
    if rows:
        rows = max(1, min(rows, h // (cell + sp)))
        newH = min(h, rows * (cell + sp))
    return "%d,%d" % (x + (w - newW) // 2, y), "%d,%d" % (newW, newH)


def _gridModeWidget(tier, miniTv=False, iconSize=None):
    # native grid-capable Listbox (listOrientation="grid") + the shared
    # per-cell <templates> - needs GRIDSUPPORT's newer skin engine
    # support, which is exactly why the Legacy (non-GRIDSUPPORT) class
    # falls back to a hand-rolled per-cell Cover3 grid instead of this
    position, size = _gridLayout(tier, miniTv, iconSize)
    return """<widget source="grid" render="Listbox" position="%s" size="%s" conditional="grid" listOrientation="grid" scrollbarMode="showOnDemand" scrollbarSliderBorderWidth="1" scrollbarForegroundColor="#1b5a91" scrollbarBorderColor="#00b6b6b6" itemSpacing="20,20" itemAlignment="center" backgroundColorSelected="#24111112" transparent="1">
                    %s
                </widget>""" % (position, size, _GRID_TEMPLATES)


def _listModeWidget(tier, miniTv=False):
    # plain single-column scrollable list - no GRIDSUPPORT/Listbox-grid
    # dependency at all, which is why "List view" mode looks identical
    # whether GRIDSUPPORT is true or false (see _buildListModeSkin()
    # below, shared by both classes for exactly that reason). Row
    # height/selection marker are set entirely in Python
    # (PlayerSelectorHostList's self.l.setItemHeight(), from
    # _getSearchResultItemHeight(screenwidth); setReorderingHighlight()'s
    # markerList56/64/90.png), so neither depends on this skin's own
    # declared numbers.
    position, size = _gridGeom(tier, miniTv)
    return """<widget name="grid" position="%s" size="%s" conditional="grid" scrollbarMode="showAlways" scrollbarSliderBorderWidth="1" scrollbarForegroundColor="#1b5a91" scrollbarBorderColor="#00b6b6b6" enableWrapAround="1" transparent="1" foregroundColor="white" backgroundColor="black" backgroundColorSelected="#1b5a91" foregroundColorSelected="white" />""" % (position, size)


def _buildPlayerSelectorSkin(gridWidgetXML, miniTv=False):
    # shared screen skeleton for PlayerSelectorWidget's two modes (icon
    # grid and "List view") - chrome (header/footer), screen size, and
    # statustext/categorytext position+size are identical between them
    # at every tier. `gridWidgetXML`: dict {'HD': ..., 'FHD': ...,
    # 'WQHD': ...}, the one part that actually differs - from
    # _gridModeWidget()/_listModeWidget() above. Returns (skinHD,
    # skinFHD, skinWQHD). Kept as explicit per-tier values rather than
    # "e"-relative auto-scale, same reason as _GRID_TEMPLATES above: the
    # original FHD/WQHD heights (705/940) are NOT exactly 1.5x/2x of
    # HD's 460 (690/920) - a small deliberate hand-tune this reproduces
    # exactly instead of approximating.
    #
    # optional header clock/date
    # (config.plugins.iptvplayer.show_header_clock) - HD-reference
    # numbers below, hand-scaled x1.5/x2.0 per tier same as every other
    # number in this function (this screen uses build_header()'s
    # explicit `scale=` variant, not resolution=-based auto-scale, so
    # nothing here scales on its own). zPosition="2" (above the
    # header's own Title label, zPosition="1") since Title's declared
    # box is much wider than its actual rendered "E2iPlayer <version>"
    # text and would otherwise paint over the clock.
    # MiniTV shows the clock under the TV picture instead.
    if config.plugins.iptvplayer.show_header_clock.value and not miniTv:
        clockHD = """<widget source="global.CurrentTime" render="Label" position="860,10" size="150,40" foregroundColor="white" backgroundColor="black" borderWidth="1" borderColor="black" transparent="1" zPosition="2" font="Regular;24" valign="center" halign="right">
                    <convert type="ClockToText">Format:%H:%M</convert>
                </widget>
                <widget source="global.CurrentTime" render="Label" position="620,20" size="300,24" foregroundColor="white" backgroundColor="black" borderWidth="1" borderColor="black" transparent="1" zPosition="2" font="Regular;16" valign="center" halign="right">
                    <convert type="ClockToText">Date</convert>
                </widget>"""
        clockFHD = """<widget source="global.CurrentTime" render="Label" position="1290,15" size="225,60" foregroundColor="white" backgroundColor="black" borderWidth="1" borderColor="black" transparent="1" zPosition="2" font="Regular;36" valign="center" halign="right">
                    <convert type="ClockToText">Format:%H:%M</convert>
                </widget>
                <widget source="global.CurrentTime" render="Label" position="930,30" size="450,36" foregroundColor="white" backgroundColor="black" borderWidth="1" borderColor="black" transparent="1" zPosition="2" font="Regular;24" valign="center" halign="right">
                    <convert type="ClockToText">Date</convert>
                </widget>"""
        clockWQHD = """<widget source="global.CurrentTime" render="Label" position="1720,20" size="300,80" foregroundColor="white" backgroundColor="black" borderWidth="1" borderColor="black" transparent="1" zPosition="2" font="Regular;48" valign="center" halign="right">
                    <convert type="ClockToText">Format:%H:%M</convert>
                </widget>
                <widget source="global.CurrentTime" render="Label" position="1240,40" size="600,48" foregroundColor="white" backgroundColor="black" borderWidth="1" borderColor="black" transparent="1" zPosition="2" font="Regular;32" valign="center" halign="right">
                    <convert type="ClockToText">Date</convert>
                </widget>"""
    else:
        clockHD = clockFHD = clockWQHD = ""

    def screenGeom(tier, width, height, textWidth):
        # (position, width, height, text/grid width, MiniTV XML) of the screen for this tier
        if not miniTv:
            return "center,center", width, height, textWidth, ""
        screenW, screenH, scale, _margin = _PLAYER_SELECTOR_MINITV[tier]
        miniTvXML = skinchrome.build_minitv(_miniTvFrameX(tier), skinchrome.scalePixels(70, scale), scale, skinchrome.ICON_BASE)
        return "0,0", screenW, screenH, _miniTvGridWidth(tier), miniTvXML

    posHD, widthHD, heightHD, textHD, miniTvHD = screenGeom('HD', 1020, 676, 980)
    posFHD, widthFHD, heightFHD, textFHD, miniTvFHD = screenGeom('FHD', 1530, 1014, 1470)
    posWQHD, widthWQHD, heightWQHD, textWQHD, miniTvWQHD = screenGeom('WQHD', 2040, 1352, 1960)

    skinHD = """
            <screen name="PlayerSelectorWidget" position="%s" size="%d,%d" title="E2iPlayer" backgroundColor="#34111112" flags="wfNoBorder">
                %s
                %s
                %s
                <widget name="hostinfo" position="20,537" size="%d,30" font="Regular;17" valign="center" halign="center" backgroundColor="black" foregroundColor="#b6b6b6" noWrap="1" transparent="1" />
                <widget name="statustext" position="20,570" size="%d,30" font="Regular;20" valign="center" halign="center" backgroundColor="black" foregroundColor="white" transparent="1" />
                <widget name="categorytext" position="20,70" size="%d,30" font="Regular;20" valign="center" halign="center" backgroundColor="black" foregroundColor="white" transparent="1" />
                %s
                %s
            </screen>
            """ % (posHD, widthHD, heightHD, skinchrome.build_header(scale=1.0, iconBase=skinchrome.ICON_BASE), clockHD, miniTvHD, textHD, textHD, textHD,
                   gridWidgetXML['HD'], skinchrome.build_footer(heightHD, scale=1.0, iconBase=skinchrome.ICON_BASE, showInfo=True))

    skinFHD = """
            <screen name="PlayerSelectorWidget" position="%s" size="%d,%d" title="E2iPlayer" backgroundColor="#34111112" flags="wfNoBorder">
                %s
                %s
                %s
                <widget name="hostinfo" position="30,813" size="%d,45" font="Regular;26" valign="center" halign="center" backgroundColor="black" foregroundColor="#b6b6b6" noWrap="1" transparent="1" />
                <widget name="statustext" position="30,860" size="%d,45" font="Regular;30" valign="center" halign="center" backgroundColor="black" foregroundColor="white" transparent="1" />
                <widget name="categorytext" position="30,100" size="%d,45" font="Regular;30" valign="center" halign="center" backgroundColor="black" foregroundColor="white" transparent="1" />
                %s
                %s
            </screen>
            """ % (posFHD, widthFHD, heightFHD, skinchrome.build_header(scale=1.5, iconBase=skinchrome.ICON_BASE), clockFHD, miniTvFHD, textFHD, textFHD, textFHD,
                   gridWidgetXML['FHD'], skinchrome.build_footer(heightFHD, scale=1.5, iconBase=skinchrome.ICON_BASE, showInfo=True))

    skinWQHD = """
            <screen name="PlayerSelectorWidget" position="%s" size="%d,%d" title="E2iPlayer" backgroundColor="#34111112" flags="wfNoBorder">
                %s
                %s
                %s
                <widget name="hostinfo" position="40,1107" size="%d,46" font="Regular;34" valign="center" halign="center" backgroundColor="black" foregroundColor="#b6b6b6" noWrap="1" transparent="1" />
                <widget name="statustext" position="40,1155" size="%d,60" font="Regular;40" valign="center" halign="center" backgroundColor="black" foregroundColor="white" transparent="1" />
                <widget name="categorytext" position="40,133" size="%d,60" font="Regular;40" valign="center" halign="center" backgroundColor="black" foregroundColor="white" transparent="1" />
                %s
                %s
            </screen>
            """ % (posWQHD, widthWQHD, heightWQHD, skinchrome.build_header(scale=2.0, iconBase=skinchrome.ICON_BASE), clockWQHD, miniTvWQHD, textWQHD, textWQHD, textWQHD,
                   gridWidgetXML['WQHD'], skinchrome.build_footer(heightWQHD, scale=2.0, iconBase=skinchrome.ICON_BASE, showInfo=True))

    return skinHD, skinFHD, skinWQHD


def _buildGridModeSkin(iconSize=None):
    miniTv = skinchrome.miniTvEnabled()
    return _buildPlayerSelectorSkin({tier: _gridModeWidget(tier, miniTv, iconSize) for tier in _PLAYER_SELECTOR_GRID_GEOM}, miniTv)


def _buildListModeSkin():
    # "List view" mode (hostsListType == "S") - shared by the GRIDSUPPORT
    # and Legacy variants of PlayerSelectorWidget below. Returns
    # (skinListHD, skinListFHD, skinListWQHD).
    miniTv = skinchrome.miniTvEnabled()
    return _buildPlayerSelectorSkin({tier: _listModeWidget(tier, miniTv) for tier in _PLAYER_SELECTOR_GRID_GEOM}, miniTv)


def _getPlayerSelectorIcon(key):
    # one file per icon, 180x180: the grids scale it to "Service icon size"
    # group icons (flags/categories - PREDEFINED_GROUPS in
    # iptvhostgroups.py, plus "all"/"config") live in their own
    # PlayerSelector/groups/ subfolder, separate from the much larger set
    # of per-host site icons in PlayerSelector/ itself. Tried first rather
    # than hardcoding the group key list here (which would need a new
    # import/dependency on iptvhostgroups.py) - a given key only ever
    # exists in one of the two locations, never both
    icon = GetIconDir('PlayerSelector/groups/%s180.png' % key)
    if not isfile(icon):
        icon = GetIconDir('PlayerSelector/%s180.png' % key)
    if not isfile(icon):
        icon = GetIconDir('PlayerSelector/groups/comming-soon.180.png')
    return icon


def _getPlayerSelectorLogoPath(key):
    # same idea as _getPlayerSelectorIcon() above, for the logos/<key>logo.png
    # files list mode and search results show in front of a name - group
    # logos live in their own logos/groups/ subfolder. Returns a path that
    # may not exist (same as the plain GetLogoDir() calls this replaces) -
    # callers already check isfile() themselves before using it
    logoPath = GetLogoDir('groups/' + key + 'logo.png')
    if not isfile(logoPath):
        logoPath = GetLogoDir(key + 'logo.png')
    return logoPath


_HOST_INFO_CACHE = {}  # host -> (stamp of its file, GetHostInfo())


def _hostFileStamp(key):
    for ext in ('.py', '.pyc'):
        try:
            st = os_stat(getHostsPath('host' + key + ext))
            return (ext, st.st_mtime, st.st_size)
        except OSError:
            continue
    return None


def _getHostInfoText(key):
    # "Host: <key>, Last Modified: dd.mm.yyyy[, Version: x]" for the line
    # above the host URL. Date and version come from GetHostInfo() (the host
    # file, or its .pyc on .pyc-only installs); hostxxx's
    # Host.XXXversion of the loaded module wins when it is loaded. The file is
    # read again when it was replaced; empty for groups and "config".
    if IsFolderKey(key):
        return ""
    text = ""
    try:
        parts = []
        stamp = _hostFileStamp(key)
        if key not in _HOST_INFO_CACHE or _HOST_INFO_CACHE[key][0] != stamp:
            _HOST_INFO_CACHE[key] = (stamp, GetHostInfo(key))
        info = _HOST_INFO_CACHE[key][1]
        if info.get('modified'):
            parts.append(_("Last Modified: %s") % info['modified'])
        version = getattr(getattr(modules.get('Plugins.Extensions.IPTVPlayer.hosts.host' + key), 'Host', None), 'XXXversion', None) or info.get('version')
        if version:
            parts.append(_("Version: %s") % version)
        if parts:
            text = ", ".join([_("Host: %s") % key] + parts)
    except Exception:
        printExc()
    return text


def _moveListElement(lst, from_index, to_index):
    # pure list.pop()/list.insert() pair, extracted so it isn't
    # redefined as a fresh closure on every selectionChanged() call
    # (i.e. every up/down keypress while an item is picked up for
    # reordering). Used for both self.currList and self.pixmapList.
    element = lst.pop(from_index)
    lst.insert(to_index, element)
    return lst


def _gridRenderer(source):
    # the Listbox that draws a "grid" List source (source -> TemplatedMultiContent -> Listbox), or None:
    # when the skin's grid widget fails to build, openATV logs "[Skin] Error" for it and leaves it out -
    # the screen still opens, so the marker/repaint calls must not crash on the missing widget
    renderer = getattr(getattr(source, "master", None), "master", None)
    if renderer is None or getattr(renderer, "instance", None) is None:
        printDBG("PlayerSelector: the grid widget was not built - see the '[Skin] Error' line in the enigma2 log")
        return None
    return renderer


def _invalidateGridRenderer(source):
    renderer = _gridRenderer(source)
    if renderer is not None:
        renderer.instance.invalidate()


def _setSelectionPixmap(instance, path, renderer=None):
	# External skins can supply their own gradient or selection image.
	skinAttributes = dict(getattr(renderer, "skinAttributes", None) or ())
	if skinAttributes.get("itemGradientSelected") or skinAttributes.get("selectionPixmap"):
		return
	# Some forks lack this API; a missing marker must not be passed to SWIG.
	if hasattr(instance, "setSelectionPixmap"):
		pixmap = LoadPixmap(path)
		if pixmap is not None:
			instance.setSelectionPixmap(pixmap)


def _getSkinSelectedColor(renderer):
    # the grid's normal (not picked-up) highlight color is the skin's own
    # backgroundColorSelected - a hard-coded "#24111112" (the embedded
    # skin's half-transparent value) let the video show through the
    # selected tile on opaque external skins like MetrixHD
    for attrib, value in getattr(renderer, "skinAttributes", None) or []:
        if attrib == "backgroundColorSelected":
            try:
                return parseColor(value)
            except Exception:
                printExc()
            break
    return parseColor("#24111112")


class IPTVHostSearchResultList(IPTVRadioButtonList):
    # host logos (icons/logos/<hostkey>logo.png) shown before the name in
    # search results. Raw eListboxPythonMultiContent tuples don't auto-scale
    # like the chrome skin's XML does, so the box itself has to be sized per
    # real resolution tier here. Logo size matches PlayerSelectorHostList's
    # (list mode) - both keep the real 120x40 (3:1) source logos undistorted
    def __init__(self):
        IPTVRadioButtonList.__init__(self)
        screenwidth = getDesktop(0).size().width()
        itemHeight = _getSearchResultItemHeight(screenwidth)
        self.l.setItemHeight(itemHeight)
        self._logoPathCache = {}
        if screenwidth >= 2560:
            self.logoW, self.logoH = 180, 60
        elif screenwidth == 1920:
            self.logoW, self.logoH = 126, 42
        else:
            self.logoW, self.logoH = 108, 36

    def buildEntry(self, item):
        width = self.l.getItemSize().width()
        height = self.l.getItemSize().height()
        res = [None]
        logoX = 5
        textX = logoX + self.logoW + 10
        try:
            pix = None
            if item.description:
                # resolved path (or None) cached per key for this list's
                # lifetime - buildEntry() runs on every repaint and the
                # lookup below costs up to 4 stat() calls per row
                try:
                    logoPath = self._logoPathCache[item.description]
                except KeyError:
                    logoPath = _getPlayerSelectorLogoPath(item.description)
                    if not isfile(logoPath):
                        # fall back to a generic "coming soon" placeholder when
                        # there's no real logo file yet for this host/group -
                        # shared by every screen that shows a host or group
                        # name with a logo (PlayerSelectorWidget's own list
                        # view, search results, add-to-group)
                        logoPath = GetLogoDir('groups/comming-soonlogo.png')
                    if not isfile(logoPath):
                        logoPath = None
                    self._logoPathCache[item.description] = logoPath
                if logoPath is not None:
                    pix = LoadPixmap(cached=True, path=logoPath)
            if pix is not None:
                # fitPixmapInBox() (iptvlist.py): logoW/logoH above
                # already match the real 120x40 (3:1) source logos, so
                # this is normally a no-op (scale factor 1.0, same pixels
                # a plain BT_SCALE stretch would produce) - real
                # protection only kicks in for a host logo file that
                # doesn't actually match that 3:1 ratio, instead of
                # silently squishing it
                x, y, w, h = fitPixmapInBox(pix, logoX, 0, self.logoW, height)
                res.append(MultiContentEntryPixmapAlphaBlend(pos=(x, y), size=(w, h), png=pix, flags=BT_SCALE))
            else:
                textX = logoX
            res.append((eListboxPythonMultiContent.TYPE_TEXT, textX, 0, width - textX - 5, height, 1, RT_HALIGN_LEFT | RT_VALIGN_CENTER, item.name))
        except Exception:
            printExc()
        return res

    def onCreate(self):
        IPTVRadioButtonList.onCreate(self)
        # active-row marker frame, same idea as PlayerSelectorWidget's grid
        # marker - plain backgroundColorSelected alone is barely visible.
        # No "picked up for reordering" state here (search results don't
        # support reordering), so always the plain (non-Sel) variant
        screenwidth = getDesktop(0).size().width()
        if screenwidth >= 2560:
            suffix = "90"
        elif screenwidth == 1920:
            suffix = "64"
        else:
            suffix = "56"
        file = resolveFilename(SCOPE_PLUGINS, 'Extensions/IPTVPlayer/icons/PlayerSelector/marker/markerSearchList%s.png' % suffix)
        _setSelectionPixmap(self.instance, file, self)


class PlayerSelectorHostList(IPTVHostSearchResultList):
    # PlayerSelectorWidget's "List view" mode - reuses
    # IPTVHostSearchResultList's sizing and icons/logos/<key>logo.png
    # lookup as-is (same visual language as the search results list),
    # rather than the PlayerSelector/<key>180.png grid icons
    # PlayerSelectorWidget's grid mode uses. buildEntry()/onCreate() are
    # deliberately NOT overridden here - inheriting them unchanged from
    # IPTVHostSearchResultList (the exact class the search results/select
    # group ChoiceBox popups use) is what makes native eListbox scrolling
    # work correctly in this widget. Also exposes a couple of method
    # aliases so PlayerSelectorWidget's existing selection/update code
    # (written against Components.Sources.List's API) works unmodified
    # regardless of which list widget is actually in use. showHostKey is
    # set to False by PlayerSelectorWidget right after construction when
    # this is a group list (groupName == 'selectgroup') - group keys
    # ("german", "userdefined", ...) aren't meaningful to show, unlike
    # host keys. One cosmetic side effect of inheriting onCreate()
    # unchanged: the row highlight while just browsing (not reordering)
    # uses the search-results marker frame (markerSearchList*.png)
    # instead of this list's own (markerList*.png) -
    # setReorderingHighlight() below still overrides that highlight
    # correctly once reordering actually starts.
    showHostKey = True

    def getSelectedIndex(self):
        return self.getCurrentIndex()

    def setCurrentIndex(self, index):
        self.moveToIndex(index)

    def updateList(self, items):
        self.setList(items)

    def setReorderingHighlight(self, reorderingActive, pickedUp):
        # grid mode shows the currently picked-up item via a custom marker
        # pixmap (PlayerSelectorWidget.setSelectionImage()) - same idea here,
        # just sized for a list row instead of a square grid cell, plus a
        # background color change list mode has room for and grid mode
        # doesn't. Two independent states: the marker frame is yellow for
        # the whole reordering session (reorderingActive, from entering it
        # to leaving it), while the row's background only turns yellow
        # while an item is actually picked up and being dragged along
        # (pickedUp) - both green/normal otherwise
        screenwidth = getDesktop(0).size().width()
        if screenwidth >= 2560:
            suffix = "90"
        elif screenwidth == 1920:
            suffix = "64"
        else:
            suffix = "56"
        name = ("markerListSel%s.png" if reorderingActive else "markerList%s.png") % suffix
        file = resolveFilename(SCOPE_PLUGINS, 'Extensions/IPTVPlayer/icons/PlayerSelector/marker/' + name)
        _setSelectionPixmap(self.instance, file, self)
        self.instance.setBackgroundColorSelected(parseColor("#ffcc00" if pickedUp else "#1b5a91"))
        # without this, the already-selected row only repaints with the new
        # marker/color once the selection actually moves to a different row -
        # same reason grid mode's setSelectionImage() calls .invalidate()
        # itself right after setSelectionPixmap()
        self.instance.invalidate()


class PlayerSelectorSimpleList(PlayerSelectorHostList):
    # PlayerSelectorWidget's "Simple list" mode - deliberately the bare
    # minimum: plain text rows (no host logo), no selection marker/frame
    # overlay (just the skin's own default backgroundColorSelected), and no
    # reordering or search (both disabled at the PlayerSelectorWidget level -
    # this class only needs to stop drawing the parts List view normally
    # adds on top of that). Reuses everything else from PlayerSelectorHostList
    # (getSelectedIndex/setCurrentIndex/updateList/showHostKey) unchanged.
    # buildEntry() takes the same single-item form
    # IPTVHostSearchResultList.buildEntry() uses (rather than an older
    # 4-param shape) but still renders plain text only, no logo - "name
    # (key)" formatting happens in _listModeItems() instead. Unlike
    # PlayerSelectorHostList, this class keeps its own onCreate() override
    # (no marker overlay, by design).
    def buildEntry(self, item):
        width = self.l.getItemSize().width()
        height = self.l.getItemSize().height()
        res = [None]
        # same 5px margin IPTVRadioButtonList's own icon-less rows use
        res.append((eListboxPythonMultiContent.TYPE_TEXT, 5, 0, width - 5, height, 1, RT_HALIGN_LEFT | RT_VALIGN_CENTER, item.name))
        return res

    def onCreate(self):
        # skip both IPTVHostSearchResultList.onCreate() (search marker) and
        # PlayerSelectorHostList.onCreate()'s own setReorderingHighlight()
        # call - no marker overlay at all in this mode, just the skin's
        # own default backgroundColorSelected
        IPTVRadioButtonList.onCreate(self)


class _PlayerSelectorListMode:
    # Shared by both PlayerSelectorWidget variants below (GRIDSUPPORT and
    # Legacy) for their "List view"/"Simple list" mode. PlayerSelectorHostList/
    # -SimpleList above are defined once, module-level, with zero
    # GRIDSUPPORT dependency, and expose the same getSelectedIndex()/
    # setCurrentIndex()/updateList() names Components.Sources.List has
    # (see PlayerSelectorHostList's own class comment) specifically so
    # code written against that API - i.e. every method below - works
    # unmodified regardless of which widget self["grid"] actually is.
    #
    # Written using GRIDSUPPORT's own versions, which already handled
    # both of ITS modes via that same polymorphism - a `self.listMode`/
    # `not self.listMode` branch inside some of these is GRIDSUPPORT's
    # own icon-grid-only code, which never runs for the Legacy class (it
    # has its own, differently-named ok_pressed()/keyUp()/keyDown()/
    # keyLeft()/keyRight(), and its own separate
    # changeReorderingMode()/getSelectedItem() bodies that branch
    # internally instead - those two, plus __onClose(),
    # selectMenuCallback(), deleteItemAt() and reInitDisplayList(), stay
    # separate: they have real behavioral differences between the two
    # classes beyond the expected grid-vs-list split, e.g. pixmapList's
    # lifecycle in list mode).
    def layoutFinished(self):
        self.updateIcons()
        # PlayerSelectorHostList (list mode) always renders itself in
        # Python via buildEntry() - it has no skin-defined <templates>
        # modes to switch between, unlike the grid's zoom-level styles
        if not self.listMode:
            self["grid"].setStyle(str(self.iconSize) if self.iconSize in (120, 135, 160, 180) else "default")
        self.setSelectionImage("")
        if self.currList and self.lastSelection and self.lastSelection < self.numOfItems:
            self["grid"].setCurrentIndex(self.lastSelection)
        else:
            self.selectionChanged()

    def selectionChanged(self):
        if not self.currList:
            return
        idx = self["grid"].getSelectedIndex()
        if idx >= len(self.currList):
            return
        # kept in sync for the Legacy class's other list-mode methods
        # that still read self.lastSelection directly (harmless extra
        # assignment for the GRIDSUPPORT class, which only reads it
        # back once, at __init__, to restore the persisted position)
        self.lastSelection = idx
        if self.reorderingMode and self.moveIndex != -1:
            self["statustext"].setText(_("MOVE: %s") % self.currList[self.moveIndex][0])
            if self.moveIndex != idx:
                _moveListElement(self.currList, self.moveIndex, idx)
                self._markLayoutDirty()
                # only meaningful for GRIDSUPPORT's own icon-grid mode
                # (pixmapList drives each cell's icon there); in list
                # mode PlayerSelectorHostList.buildEntry() never reads
                # the pixmap argument at all (see its own class
                # comment), so this is harmless-but-unused busywork
                # there, not a behavior change
                _moveListElement(self.pixmapList, self.moveIndex, idx)
                self.moveIndex = idx
                self.reInitDisplayList()
            return
        self["statustext"].setText(self.currList[idx][0])
        self["hostinfo"].setText(_getHostInfoText(self.currList[idx][1]))
        self.updateLcd()

    def createSummary(self):
        # the screen of the main list
        return listSummaryIfWanted()

    def updateLcd(self):
        # name and logo of the selected group/host; session.summary belongs to the top screen: during
        # the layout that is still the opening screen, above this one it is the summary of a dialog
        summary = self.session.summary
        if not self.currList or self.session.current_dialog is not self or not hasattr(summary, 'LCD_showPic'):
            return
        try:
            item = self.currList[self._t9GetIndex()]
            summary.setText(item[0])
            logoPath = _getPlayerSelectorLogoPath(item[1])
            if isfile(logoPath):
                summary.LCD_showPic('LCDlogo', logoPath)
            else:
                summary.LCD_hide('LCDlogo')
        except Exception:
            printExc()

    def setSelectionImage(self, move):
        if self.simpleListMode:
            # no marker/frame overlay in simple mode - just the plain
            # default listbox highlight from the skin's own
            # backgroundColorSelected, and reordering never triggers
            # this with move == "Sel" anyway since it can't be entered
            return
        if self.listMode:
            # frame: yellow for the whole reordering session (from
            # entering it until leaving it), not just while an item is
            # actively picked up - background: yellow only while an
            # item is actually picked up for moving (move == "Sel")
            self["grid"].setReorderingHighlight(self.reorderingMode, move == "Sel")
            return
        # GRIDSUPPORT's own icon-grid mode only - same two independent
        # states as list mode's setReorderingHighlight() above
        file = resolveFilename(SCOPE_PLUGINS, f'Extensions/IPTVPlayer/icons/PlayerSelector/marker/marker{"Sel" if self.reorderingMode else ""}{self.iconSize + 45}.png')
        renderer = _gridRenderer(self["grid"])
        if renderer is None:
            return
        _setSelectionPixmap(renderer.instance, file, renderer)
        renderer.instance.setBackgroundColorSelected(parseColor("#ffcc00") if move == "Sel" else _getSkinSelectedColor(renderer))

    def keySelect(self):
        if self.reorderingMode:
            if self.moveIndex == -1:
                self.setSelectionImage("Sel")
                if not self.listMode:
                    _invalidateGridRenderer(self["grid"])
                self.moveIndex = self["grid"].getSelectedIndex()
            else:
                self.moveIndex = -1
                self.setSelectionImage("")
                self.reInitDisplayList()
            self.selectionChanged()
            return

        idx = self["grid"].getSelectedIndex()
        PlayerSelectorWidget.LAST_SELECTION[self.lastSelectionKey] = idx

        if idx < self.numOfItems:
            self.close(self.currList[idx])
        else:
            self.close(None)

    def keyGreen(self):
        if self.simpleListMode:
            return
        self.close((_("Disable/Enable groups"), "config_groups"))

    def keyCancel(self):
        printDBG(">> PlayerSelectorWidget.keyCancel")
        self.close(None)

    def keySetup(self):
        self.close((_("Configuration"), "config"))

    def keyYellow(self):
        self.close((_("Download manager"), "IPTVDM"))

    def openSearch(self):
        from Plugins.Extensions.IPTVPlayer.components.e2ivkselector import GetVirtualKeyboard
        caps = {}
        virtualKeyboard = GetVirtualKeyboard(caps)
        if caps.get('has_additional_params'):
            self.session.openWithCallback(self.searchCallback, virtualKeyboard, title=_("Search"), text='', additionalParams={'is_search': True})
        else:
            self.session.openWithCallback(self.searchCallback, virtualKeyboard, title=_("Search"), text='')

    def searchResultCallback(self, ret=None):
        self._searchResultsDlg = None
        if not isinstance(ret, IPTVChoiceBoxItem):
            return
        idx = ret.privateData
        if isinstance(idx, tuple):
            # a host inside one of the group's folders (_folderHostMatches)
            self.close(idx)
            return
        PlayerSelectorWidget.LAST_SELECTION[self.lastSelectionKey] = idx
        self.close(self.currList[idx])

    def _getSearchResultsHeight(self, numItems):
        # module-level helper, shared by both PlayerSelectorWidget variants
        return _getSearchResultsHeight(numItems)

    def searchCallback(self, searchText=None):
        # BLUE "Search" of both PlayerSelectorWidget variants: the entries whose name or key has the text,
        # a folder only by its name (not by its key "folder:<id>"), in a group view also the hosts inside
        # its folders (_folderHostMatches())
        query = (searchText or '').strip().lower()
        if not query:
            return
        matches = [(item[0], item[1], idx) for idx, item in enumerate(self.currList) if query in item[0].lower() or (query in item[1].lower() and not IsFolderKey(item[1]))]
        matches.extend(self._folderHostMatches(query))
        if not matches:
            self.session.open(MessageBox, _("No matching entries found."), type=MessageBox.TYPE_INFO, timeout=5)
            return
        # picks straight from self.currList by index, so this only ever
        # shows/hides matches for this one search - it never touches
        # currList/pixmapList/outList itself, so reordering and the
        # group's persisted host list are completely unaffected
        options = [IPTVChoiceBoxItem(name if IsFolderKey(hostKey) else "%s (%s)" % (GetHostListTitle(name), hostKey), self._itemIconKey(hostKey), idx) for name, hostKey, idx in matches]
        self._showSearchResults(options, [self._itemLabel(hostKey) for _name, hostKey, _idx in matches])

    def _showSearchResults(self, options, labels):
        # the results as a list popup (GRIDSUPPORT's icon grid shows them as a grid, see its own copy)
        height = self._getSearchResultsHeight(len(options))
        self._searchResultsDlg = self.session.openWithCallback(self.searchResultCallback, IPTVChoiceBoxWidget, {'width': 550, 'height': height, 'current_idx': 0, 'title': _("Search results"), 'options': options, 'list_class': IPTVHostSearchResultList, 'chrome': True, 'footerMargin': 136, 'blue_callback': self.searchResultBlueMenu})

    def _initGroupContext(self, groupName, groupObj, folderKey):
        # shared by the three constructors (list mode, GRIDSUPPORT grid, legacy grid)
        self.groupName = groupName
        self.groupObj = groupObj
        # own folder of the group this list shows, None: the group itself - the position is remembered per folder
        self.folderKey = folderKey
        self.lastSelectionKey = groupName + '/' + folderKey if folderKey else groupName

    def _listModeItems(self):
        # "List view" (PlayerSelectorHostList, buildEntry() inherited from
        # IPTVHostSearchResultList) and "Simple list"
        # (PlayerSelectorSimpleList) both take single-item
        # IPTVChoiceBoxItem tuples; "name (key)" (showHostKey) is applied
        # here since neither buildEntry() does it itself
        return [(IPTVChoiceBoxItem(name=self._itemDisplayName(item[0], item[1]), description=self._itemIconKey(item[1]), privateData=idx),) for idx, item in enumerate(self.currList[:self.numOfItems])]

    def showInfo(self):
        try:
            from Plugins.Extensions.IPTVPlayer.components.iptvplayerinfoview import OpenInfoView
            if OpenInfoView(self.session):
                return
        except Exception:
            printExc()

        # fallback - the plain "About" MessageBox
        TextMSG = _('version') + " :\n" + GetIPTVPlayerVersion() + '\n\n'
        TextMSG += _("www:") + " " + "\nhttps://github.com/oe-mirrors/e2iplayer" + '\n\n'
        TextMSG += _("Developers:") + " " + "\n"
        developers = [
            'samsamsam',
            'zdzislaw22',
            'mamrot',
            'MarcinO',
            'skalita',
            'atilaks',
            'huball',
            'matzg',
            'tomashj291',
            'a4tech',
            'Blindspot76',
            'Max (maxbambi)',
            '-=Mario=- (zadmario)',
            'MohamedOS',
            'Lululla (Belfagor2005)',
            'jbleyel',
            'Mr.X',
            'and others'
        ]
        TextMSG += ", ".join(developers)
        TextMSG += '\n\n' + _("Skinners:") + " " + "\n"
        TextMSG += ", ".join(('stein17', 'and others'))
        self.session.open(MessageBox, TextMSG, type=MessageBox.TYPE_INFO)

    def _load_icon(self, key):
        # Enigma2 keeps 256 pictures: a longer list would push out all others (this screen holds its icons itself)
        return LoadPixmap(self._item_icon(key), cached=self.numOfItems <= 200)

    def _isLockedItem(self, item):
        # the entries after the groups of the group list, they stay there (numOfLockedItems)
        return self.numOfLockedItems > 0 and item[1] in ('config', 'all')

    def _endReordering(self):
        # before something else changes the list: a picked up entry is dropped where it is
        if self.reorderingMode:
            self.changeReorderingMode()

    def _sortByName(self):
        self._endReordering()

        def sortKey(idx):
            item = self.currList[idx]
            return (1, idx) if self._isLockedItem(item) else (0, self._sortKey(item))
        order = sorted(range(len(self.currList)), key=sortKey)
        if order != list(range(len(self.currList))):
            self._markLayoutDirty()
            self.currList = [self.currList[idx] for idx in order]
            self.pixmapList = [self.pixmapList[idx] for idx in order]
        self._entriesChanged()

    def _entriesChanged(self):
        self.reInitDisplayList()
        if GRIDSUPPORT or self.listMode:
            # the cursor keeps its place, so there is no selection event: show the texts of the entry that is there now
            if self.currList:
                self.selectionChanged()
            else:
                self["statustext"].setText("")
                self["hostinfo"].setText("")

    def _markLayoutDirty(self):
        # in-session flag so "Reset to defaults" (openContextMenu) shows up
        # the moment the user sorts / reorders / hides something, not only
        # after that change has been written to its file on close and the
        # screen reopened (the file is what _hasCustomizedLayout() otherwise
        # keys off, and it isn't written until __onClose()).
        self._layoutDirty = True

    def _hasCustomizedLayout(self):
        # True when this view has a persisted layout the user could want back
        # at defaults: for the group list that's the whole groups file (order
        # + hidden groups); for the top host list / the "all" group it's the
        # hosts-order file that "Sort by name" and manual reordering write;
        # for a real group it's that group's own file. "reset_group" then
        # clears the matching one (iptvplayerwidget.selectItemCallback).
        if getattr(self, '_layoutDirty', False):
            return True
        try:
            gn = self.groupName or ''
            # non-migrating on purpose: the screen that opens this menu has already migrated
            if gn == 'selectgroup':
                return isfile(GetHostOrderDir('iptvplayerhostsgroups.json'))
            if gn in ('selecthost', 'all'):
                return isfile(GetHostOrderDir('iptvplayerhostsorder'))
            if gn:
                return isfile(GetHostOrderDir('iptvplayer%sgroup.json' % gn))
        except Exception:
            printExc()
        return False

    def openContextMenu(self):
        # BLUE key - was named keyBlue() (GRIDSUPPORT) / keyMenu()
        # (Legacy), same content, renamed on the move here to avoid
        # colliding with Legacy's OWN, unrelated keyBlue() (a Download-
        # manager shortcut reused by selectMenuCallback(), left in place)
        printDBG(">> PlayerSelectorWidget.openContextMenu")
        if self.currList:
            options = []
            selItem = self.getSelectedItem()
            selFolder = selItem is not None and IsFolderKey(selItem[1])
            if not self.simpleListMode and not selFolder and self.groupObj is not None and selItem is not None and len(self.groupObj.getGroupsWithoutHost(selItem[1])):
                options.append((_("Add host %s to group") % selItem[0], "ADD_HOST_TO_GROUP"))
            options.extend(self._folderOptions(selItem))

            if not self.simpleListMode:
                # ids split into :ON/:OFF for
                # IPTVPlayerSelectorContextMenuChoiceBoxList's icon
                # lookup below (ReorderModeOnItem.png/ReorderModeOffItem.png
                # need to tell the two labels apart, which a plain
                # "CHANGE_REORDERING_MODE" id alone couldn't) -
                # selectMenuCallback() below checks membership in both
                # instead of equality to one fixed id
                if not self.reorderingMode and self.numOfItems - self.numOfLockedItems > 0:
                    options.append((_("Enable reordering mode"), "CHANGE_REORDERING_MODE:ON"))
                elif self.reorderingMode:
                    options.append((_("Disable reordering mode"), "CHANGE_REORDERING_MODE:OFF"))
                options.append((_("Sort by name"), "SORT_NAME"))
                options.append((_("Search"), "SEARCH"))
            options.append((_("Download manager"), "IPTVDM"))
            if not self.simpleListMode:
                if self.groupName in ['selecthost', 'all']:
                    options.append((_("Disable/Enable services"), "config_hosts"))
                elif self.groupName in ['selectgroup']:
                    options.append((_("Disable/Enable groups"), "config_groups"))
                # only offered once this view actually has a persisted
                # order / hidden-group state to undo (see _hasCustomizedLayout);
                # not inside a folder - it resets the whole group
                if self._hasCustomizedLayout() and not self.folderKey:
                    options.append((_("Reset to defaults"), "reset_group"))

            if not self.simpleListMode and selItem is not None:
                if self.groupName == 'selecthost':
                    pass
                elif self.groupName == 'selectgroup':
                    if selItem[1] not in ['update', 'config', 'all']:
                        options.append((_('Hide "%s" group') % selItem[0], "DEL_ITEM"))
                elif self.groupName not in ['all'] and not selFolder:
                    options.append((_('Remove "%s" item') % selItem[0], "DEL_ITEM"))

            options.append((_("Settings"), "SETTINGS"))
            options.append((_("Info"), "INFO"))

            if len(options):
                # list_class=IPTVPlayerSelectorContextMenuChoiceBoxList -
                # most rows get an icon instead of plain text, reusing
                # icon lookups already established by other ChoiceBox
                # lists in this plugin.
                choiceItems = [IPTVChoiceBoxItem(name=opt[0], privateData=opt[1]) for opt in options]
                height = _getContextMenuHeight(len(choiceItems))
                openChoiceBox(self.session, {'width': 600, 'height': height, 'current_idx': 0, 'title': _("Select option"), 'options': choiceItems, 'list_class': IPTVPlayerSelectorContextMenuChoiceBoxList, 'chrome': True, 'footerMargin': 136}, self.selectMenuCallback)

    def searchResultBlueMenu(self, item):
        # subset of openContextMenu()'s options - just the two
        # group-management actions, since the rest (reordering/sort/
        # download manager/settings/info) don't apply to a single search
        # result. Operates on the item the user is looking at in the
        # search popup, not whatever happens to be selected in the main
        # list/grid behind it.
        if not isinstance(item, IPTVChoiceBoxItem):
            return
        idx = item.privateData
        if not isinstance(idx, int) or idx >= self.numOfItems:
            return
        selItem = self.currList[idx]
        if IsFolderKey(selItem[1]):
            return
        options = []
        if self.groupObj is not None and len(self.groupObj.getGroupsWithoutHost(selItem[1])):
            options.append((_("Add host %s to group") % selItem[0], "ADD_HOST_TO_GROUP"))
        if self.groupName == 'selecthost':
            pass
        elif self.groupName == 'selectgroup':
            if selItem[1] not in ['update', 'config', 'all']:
                options.append((_('Hide "%s" group') % selItem[0], "DEL_ITEM"))
        elif self.groupName not in ['all']:
            options.append((_('Remove "%s" item') % selItem[0], "DEL_ITEM"))

        if options:
            choiceItems = [IPTVChoiceBoxItem(name=opt[0], privateData=opt[1]) for opt in options]
            height = _getContextMenuHeight(len(choiceItems))
            openChoiceBox(self.session, {'width': 600, 'height': height, 'current_idx': 0, 'title': _("Select option"), 'options': choiceItems, 'list_class': IPTVPlayerSelectorContextMenuChoiceBoxList, 'chrome': True, 'footerMargin': 136}, boundFunction(self.searchResultBlueMenuCallback, idx, selItem))

    def searchResultBlueMenuCallback(self, idx, selItem, ret):
        if ret:
            ret = ret.privateData
            if ret == "ADD_HOST_TO_GROUP":
                self.addHostToGroup(selItem)
            elif ret == "DEL_ITEM":
                self.deleteItemAt(idx)
                # the other results hold currList indexes that just shifted - close the search popup
                dlg = getattr(self, '_searchResultsDlg', None)
                self._searchResultsDlg = None
                if dlg is not None:
                    dlg.close(None)

    def addHostToGroup(self, selItem=None):
        printDBG(">> PlayerSelectorWidget.addHostToGroup")
        if selItem is None:
            selItem = self.getSelectedItem()
        groupsList = self.groupObj.getGroupsWithoutHost(selItem[1])
        options = []
        for item in groupsList:
            options.append((item.title, item.name))

        if len(options):
            # description=opt[1] (group key) so IPTVHostSearchResultList's
            # existing buildEntry() shows the group's logos/groups/<key>logo.png
            # in front of the name, same as it already does for host logos in
            # the search results popup - reused as-is, no new list_class
            # needed. Taller _getSearchResultsHeight() (not the plain-text
            # _getContextMenuHeight()) since these rows now carry a logo too.
            choiceItems = [IPTVChoiceBoxItem(name=opt[0], description=opt[1], privateData=opt[1]) for opt in options]
            height = _getSearchResultsHeight(len(choiceItems))
            openChoiceBox(self.session, {'width': 550, 'height': height, 'current_idx': 0, 'title': _("Select group"), 'options': choiceItems, 'list_class': IPTVHostSearchResultList, 'chrome': True, 'footerMargin': 136}, boundFunction(self.addHostToGroupCallback, selItem))

    def addHostToGroupCallback(self, selItem, ret):
        if ret:
            ret = ret.privateData
            self.groupObj.addHostToGroup(ret, selItem[1])

    # own folders inside a group: the entries "folder:<id>" of the group view (iptvhostgroups.py). Every
    # change closes this screen with ('', 'FOLDER_ACTION', {...}) - E2iPlayerWidget saves the order shown
    # here first, then does the change and opens the group / folder again

    def _foldersEnabled(self):
        # inside a real group - not the group list, the single host list or "All"
        return self.groupObj is not None and self.groupName not in ('', 'selectgroup', 'selecthost', 'all')

    def _itemIconKey(self, key):
        # the icon/logo key of a list entry: a folder shows its own icon or the plain folder icon
        if IsFolderKey(key):
            try:
                folder = self.groupObj.getFolder(self.groupName, key) if self.groupObj is not None else None
                if folder is not None and folder.get('icon') in _FOLDER_ICONS:
                    return folder['icon']
            except Exception:
                printExc()
            return 'folder'
        return key

    def _item_icon(self, key):
        return _getPlayerSelectorIcon(self._itemIconKey(key))

    def _itemLabel(self, key):
        # the text over a grid icon: an own folder's name while it shows the plain folder icon (the group
        # icons carry their own label), nothing for every other entry
        if IsFolderKey(key) and self.groupObj is not None and self._itemIconKey(key) == 'folder':
            try:
                folder = self.groupObj.getFolder(self.groupName, key)
                if folder is not None:
                    return folder['title']
            except Exception:
                printExc()
        return ''

    def _itemDisplayName(self, name, key):
        # list views: "name (key)" for a host (web address or short name, GetHostListTitle()), a folder
        # with its name only
        if key and self["grid"].showHostKey and not IsFolderKey(key):
            return "%s (%s)" % (GetHostListTitle(name), key)
        return name

    def _sortKey(self, item):
        # "Sort by name": folders first (by their name), then the hosts (by key)
        if IsFolderKey(item[1]):
            return (0, item[0].lower())
        return (1, item[1])

    def _folderHostMatches(self, query):
        # BLUE "Search" in the group view also finds the hosts inside its folders: (title, key, (title, key))
        matches = []
        if not self._foldersEnabled() or self.folderKey:
            return matches
        try:
            for folder in self.groupObj.getFolders(self.groupName):
                for hostName in self.groupObj.getFolderHosts(self.groupName, folder['key']):
                    title = GetHostTitle(hostName) or hostName
                    if query in title.lower() or query in hostName.lower():
                        matches.append(('%s [%s]' % (GetHostListTitle(title), folder['title']), hostName, (title, hostName)))
        except Exception:
            printExc()
        return matches

    def _resetMessage(self):
        if self._foldersEnabled() and self.groupObj.getFolders(self.groupName):
            return _("Reset this list to its default layout? Its folders are deleted too.")
        return _("Reset this list to its default layout?")

    def _folderOptions(self, selItem):
        if not self._foldersEnabled():
            return []
        options = []
        if selItem is not None and IsFolderKey(selItem[1]):
            options.append((_("Select hosts for this folder..."), "FOLDER_SELECT"))
            options.append((_("Rename"), "FOLDER_RENAME"))
            options.append((_("Change folder icon"), "FOLDER_ICON"))
            options.append((_("Delete folder"), "FOLDER_DELETE"))
        elif selItem is not None:
            options.append((_("Move to folder..."), "FOLDER_MOVE"))
            if self.folderKey:
                options.append((_("Remove from folder"), "FOLDER_OUT"))
        if self.folderKey:
            options.append((_("Select hosts for this folder..."), "FOLDER_SELECT"))
        else:
            options.append((_("New folder..."), "FOLDER_NEW"))
        return options

    def _folderOption(self, option):
        selItem = self.getSelectedItem()
        selFolder = None
        if selItem is not None and IsFolderKey(selItem[1]):
            selFolder = self.groupObj.getFolder(self.groupName, selItem[1])
        if option == "FOLDER_NEW":
            self._askFolderName(_("New folder..."), '', boundFunction(self._newFolderCallback, []))
        elif option == "FOLDER_MOVE" and selItem is not None and selFolder is None:
            self._moveToFolderMenu([selItem[1]])
        elif option == "FOLDER_OUT" and selItem is not None and selFolder is None:
            self._closeWithFolderAction({'op': 'move', 'hosts': [selItem[1]], 'key': None})
        elif option == "FOLDER_SELECT":
            key = selFolder['key'] if selFolder is not None else self.folderKey
            if key:
                self._closeWithFolderAction({'op': 'select', 'key': key})
        elif selFolder is None:
            return
        elif option == "FOLDER_RENAME":
            self._askFolderName(_("Rename"), selFolder['title'], boundFunction(self._renameFolderCallback, selFolder['key']))
        elif option == "FOLDER_ICON":
            # the group icons with the names of their groups, the plain folder icon as "Default"
            titles = self.groupObj.PREDEFINED_GROUPS_TITLES
            items = [IPTVChoiceBoxItem(name=_("Default") if icon == 'folder' else titles.get(icon, icon), description=icon, privateData=icon) for icon in _FOLDER_ICONS]
            current = self._itemIconKey(selFolder['key'])
            self._openFolderChoiceBox(_("Change folder icon"), items, _FOLDER_ICONS.index(current) if current in _FOLDER_ICONS else 0, boundFunction(self._folderIconCallback, selFolder['key']))
        elif option == "FOLDER_DELETE":
            message = _('Delete the folder "%s"? Its hosts go back to the group.') % selFolder['title']
            self.session.openWithCallback(boundFunction(self._deleteFolderCallback, selFolder['key']), MessageBox, text=message, type=MessageBox.TYPE_YESNO)

    def _closeWithFolderAction(self, action):
        self.close(('', 'FOLDER_ACTION', action))

    def _askFolderName(self, title, text, callback):
        from Plugins.Extensions.IPTVPlayer.components.e2ivkselector import GetVirtualKeyboard
        self.session.openWithCallback(callback, GetVirtualKeyboard(), title=title, text=text)

    def _checkFolderName(self, name, ownKey=None):
        # -> the name to use, or None (empty / another folder of this group has it already)
        if not isinstance(name, str):
            return None
        name = name.strip()
        if not name:
            self.session.open(MessageBox, _("Name cannot be empty."), type=MessageBox.TYPE_INFO, timeout=5)
            return None
        for folder in self.groupObj.getFolders(self.groupName):
            if folder['key'] != ownKey and folder['title'].lower() == name.lower():
                self.session.open(MessageBox, _('A folder "%s" exists already.') % name, type=MessageBox.TYPE_INFO, timeout=5)
                return None
        return name

    def _newFolderCallback(self, hosts, name=None):
        name = self._checkFolderName(name)
        if name is not None:
            self._closeWithFolderAction({'op': 'new', 'title': name, 'hosts': hosts})

    def _renameFolderCallback(self, key, name=None):
        name = self._checkFolderName(name, key)
        if name is not None:
            self._closeWithFolderAction({'op': 'rename', 'key': key, 'title': name})

    def _folderIconCallback(self, key, ret=None):
        if ret:
            self._closeWithFolderAction({'op': 'icon', 'key': key, 'icon': ret.privateData})

    def _deleteFolderCallback(self, key, ret=None):
        if ret:
            self._closeWithFolderAction({'op': 'delete', 'key': key})

    def _moveToFolderMenu(self, hosts):
        # "Move to folder...": a new folder, the folders of the group (logo = their icon), out of the folder
        # logos/groups/foldernewlogo.png, folderoutlogo.png
        items = [IPTVChoiceBoxItem(name=_("New folder..."), description='foldernew', privateData='__new__')]
        for folder in self.groupObj.getFolders(self.groupName):
            if folder['key'] != self.folderKey:
                items.append(IPTVChoiceBoxItem(name=folder['title'], description=self._itemIconKey(folder['key']), privateData=folder['key']))
        if self.folderKey:
            items.append(IPTVChoiceBoxItem(name=_("Remove from folder"), description='folderout', privateData='__out__'))
        currentIdx = 1 if len(items) > 1 and IsFolderKey(items[1].privateData) else 0
        self._openFolderChoiceBox(_("Move to folder..."), items, currentIdx, boundFunction(self._moveToFolderCallback, hosts))

    def _openFolderChoiceBox(self, title, items, currentIdx, callback):
        # rows with a logo in front of the name (logos/groups/<description>logo.png), as "Select group"
        openChoiceBox(self.session, {'width': 550, 'height': _getSearchResultsHeight(len(items)), 'current_idx': currentIdx, 'title': title, 'options': items, 'list_class': IPTVHostSearchResultList, 'chrome': True, 'footerMargin': 136}, callback)

    def _moveToFolderCallback(self, hosts, ret=None):
        if not ret:
            return
        target = ret.privateData
        if target == '__new__':
            self._askFolderName(_("New folder..."), '', boundFunction(self._newFolderCallback, hosts))
        elif target == '__out__':
            self._closeWithFolderAction({'op': 'move', 'hosts': hosts, 'key': None})
        else:
            self._closeWithFolderAction({'op': 'move', 'hosts': hosts, 'key': target})

    def _initT9Jump(self):
        # digits 1-9 jump to the next entry whose name starts with one of the key's letters (2 = a/b/c,
        # pressed again quickly = next letter) - same config.plugins.iptvplayer.enableT9MainList switch
        # and findT9JumpIndex() as the host content lists, favourites and download manager. With the 1 s
        # timeout (like those lists): after a pause the key starts at "a" again, so 2, pause, 2 steps
        # through the hosts with A - without it the key only cycles a b c 2 A B C and never gets past
        # the first match of a letter
        self.t9Input = NumericalTextInput()
        self["t9Actions"] = ActionMap(["NumberActions"], dict((digit, boundFunction(self.keyT9Jump, digit)) for digit in '123456789'), 0)

    def pageNext(self):
        # CH+ / CH-: a page on / back, like in the lists of the hosts
        self._movePage(1)

    def pagePrevious(self):
        self._movePage(-1)

    def _movePage(self, step):
        if not self.currList:
            return
        instance = self["grid"].instance if self.listMode else getattr(_gridRenderer(self["grid"]), "instance", None)
        if instance is None:
            return
        before = self._t9GetIndex()
        instance.moveSelection(instance.pageDown if step > 0 else instance.pageUp)
        if self._t9GetIndex() == before:
            # moveSelection() does nothing on some OpenViX boxes (see keyUp())
            self._stepPage(before, step, self._itemsPerPage(instance))

    def _stepPage(self, idx, step, count):
        target = max(0, min(self.numOfItems - 1, idx + step * max(1, count)))
        if target != idx:
            self._t9SetIndex(target)

    def _itemsPerPage(self, instance):
        size = instance.size()
        if self.listMode:
            return size.height() // max(1, self["grid"].l.getItemSize().height())
        cell = _gridNaturalCell(self.iconSize) + _GRID_SPACING
        return max(1, size.width() // cell) * max(1, size.height() // cell)

    def keyT9Jump(self, digit):
        # not while reordering: the jump would carry a picked-up entry along
        if self.reorderingMode or not self.currList or not config.plugins.iptvplayer.enableT9MainList.value:
            return
        letter = self.t9Input.getKey(int(digit))
        if not letter:
            return
        try:
            idx = findT9JumpIndex(self.numOfItems, self._t9GetIndex(), letter, lambda i: GetHostListTitle(self.currList[i][0]))
            if idx >= 0:
                self._t9SetIndex(idx)
        except Exception:
            printExc()

    def _t9GetIndex(self):
        return self["grid"].getSelectedIndex()

    def _t9SetIndex(self, idx):
        self["grid"].setCurrentIndex(idx)
        self["grid"].instance.invalidate()

    def _initListMode(self, session, inList, outList, numOfLockedItems, groupName, groupObj, groupDisplayName, folderKey=None):
        # Shared List-view/Simple-list constructor for BOTH
        # PlayerSelectorWidget variants. List/Simple-list mode never uses
        # any real GRIDSUPPORT-exclusive skin feature (plain
        # <widget name="grid">, no listOrientation="grid") - the class
        # fork below only exists because this constructor used to live
        # inside the same class as the actual GRIDSUPPORT-dependent
        # icon-grid mode. Each class's own icon-grid mode (the genuine
        # reason for the GRIDSUPPORT/Legacy fork - two different
        # selection/paging models, native eListbox vs. hand-rolled
        # Cover3) is completely untouched by this.
        self.session = session
        self.listMode = config.plugins.iptvplayer.hostsListType.value in ("S", "P")
        self.simpleListMode = config.plugins.iptvplayer.hostsListType.value == "P"
        screenwidth = getDesktop(0).size().width()
        FHD = screenwidth and screenwidth == 1920
        WQHD = screenwidth and screenwidth >= 2560
        self.currList = list(inList)
        self.numOfItems = len(self.currList)
        self.outList = outList
        self._initGroupContext(groupName, groupObj, folderKey)
        self.numOfLockedItems = numOfLockedItems
        self.reorderingMode = False
        self.reorderingItemSelected = False
        self.moveIndex = -1
        self.lastSelection = PlayerSelectorWidget.LAST_SELECTION.get(self.lastSelectionKey, 0)
        # placeholder, not real icons - list mode's own (inherited)
        # buildEntry() never reads the pixmap field of its content tuples
        # at all, but GRIDSUPPORT's OWN updateIcons()/deleteItemAt()/
        # selectMenuCallback() (deliberately not unified with Legacy's)
        # still unconditionally index into self.pixmapList regardless of
        # mode; those only get filled with real icons by the
        # icon-grid-only "load icons" loop each class's own __init__
        # keeps below, which list mode no longer reaches.
        self.pixmapList = [None] * self.numOfItems

        skinListHD, skinListFHD, skinListWQHD = _buildListModeSkin()
        self.skin = skinListWQHD if WQHD else (skinListFHD if FHD else skinListHD)
        Screen.__init__(self, session, mandatoryWidgets=["grid"])
        # own skinName per mode - list/grid/legacy-grid have different central widgets
        self.skinName = skinchrome.forceInternalSkinName(["PlayerSelectorListScreen", "PlayerSelectorScreen", "PlayerSelectorWidget"])
        self.setTitle("E2iPlayer %s" % GetIPTVPlayerVersion())

        self["key_menu"] = StaticText(_("MENU"))
        # "Enable reordering"/"Disable reordering" once active, toggled
        # in changeReorderingMode() - each class still has its own copy
        # of that one (its icon-grid branch genuinely differs), but both
        # show/toggle the same label since both start from this same
        # text.
        self["key_red"] = StaticText("" if self.simpleListMode else _("Enable reordering"))
        self["key_green"] = StaticText("" if self.simpleListMode else _("Hide/Active Group"))
        self["key_yellow"] = StaticText(_("Download manager"))
        self["key_blue"] = StaticText(_("More"))
        if self.simpleListMode:
            self["grid"] = PlayerSelectorSimpleList()
        else:
            self["grid"] = PlayerSelectorHostList()
        # group entries' own keys ("german", "userdefined", ...) aren't
        # meaningful to show next to their name, unlike host keys - only
        # the top-level "select a group" screen has groupName ==
        # 'selectgroup', every other value here means this list is showing
        # hosts (a specific group's hosts, 'selecthost', or 'all')
        self["grid"].showHostKey = (self.groupName != 'selectgroup')
        self["grid"].onSelectionChanged.append(self.selectionChanged)

        self["statustext"] = Label(self.currList[0][0] if self.currList else "")
        self["hostinfo"] = Label("")
        self["categorytext"] = Label(groupDisplayName if groupDisplayName else "")

        self["actions"] = HelpableActionMap(self, ["OkCancelActions", "MenuActions", "ColorActions", "DirectionActions", "NavigationActions"], {
            "ok": (self.keySelect, ""),
            "cancel": (self.keyCancel, ""),
            "menu": (self.keySetup, ""),
            "red": (self.changeReorderingMode, ""),
            "green": (self.keyGreen, ""),
            "yellow": (self.keyYellow, ""),
            "blue": (self.openContextMenu, ""),
            "up": (self.listKeyUp, ""),
            "down": (self.listKeyDown, ""),
        }, prio=0, description="")
        # INFO / EPG / HELP open the info screen straight away (also in the BLUE menu)
        self["infoActions"] = ActionMap(["IPTVPlayerListActions"], {"info": self.showInfo, "pageUp": self.pageNext, "pageDown": self.pagePrevious}, 0)
        self._initT9Jump()

        # NOT self.onClose.append(self.__onClose) here - name-mangling
        # would bind it as self._PlayerSelectorListMode__onClose, which
        # doesn't exist (each PlayerSelectorWidget class still has its own
        # separate __onClose(), genuinely different between the two -
        # GRIDSUPPORT's reads self["grid"].getSelectedIndex(), Legacy's
        # reads self.lastSelection). Each caller registers its own right
        # after calling this method instead.
        self.onLayoutFinish.append(self.layoutFinished)
        self.onShown.append(self.updateLcd)

    def listKeyUp(self):
        # one shared name for both PlayerSelectorWidget variants' list-mode
        # up/down handler. Named listKeyUp/listKeyDown (not keyUp/keyDown)
        # because Legacy's class ALSO has its own, differently-implemented
        # icon-grid keyUp()/keyDown() (hand-rolled Cover3 paging) - a plain
        # "keyUp"/"keyDown" name here would be silently shadowed by that
        # one, since Python class bodies share one method-name namespace
        # regardless of which mode ends up running at instance time.
        # GRIDSUPPORT's class doesn't have that collision (its own
        # keyUp()/keyDown() already serve both of ITS modes), so it just
        # aliases listKeyUp/listKeyDown to those directly - see its own
        # comment.
        idx = self["grid"].getSelectedIndex()
        if idx > 0:
            self["grid"].setCurrentIndex(idx - 1)
            self["grid"].instance.invalidate()

    def listKeyDown(self):
        idx = self["grid"].getSelectedIndex()
        if idx < self.numOfItems - 1:
            self["grid"].setCurrentIndex(idx + 1)
            self["grid"].instance.invalidate()


if GRIDSUPPORT:

    class PlayerSelectorWidget(_PlayerSelectorListMode, Screen):
        LAST_SELECTION = {}

        def __init__(self, session, inList, outList, numOfLockedItems=0, groupName='', groupObj=None, groupDisplayName=None, folderKey=None):
            printDBG("PlayerSelectorWidget.__init__ --------------------------------")
            self.iconSize = GetAvailableIconSize()
            # "S" (List view) and "P" (Simple list) both use the list skin
            # and PlayerSelectorHostList-family widget; simpleListMode picks
            # the further-stripped-down variant (no logos, no marker
            # overlay, no reordering, no search) within that
            self.listMode = config.plugins.iptvplayer.hostsListType.value in ("S", "P")
            self.simpleListMode = config.plugins.iptvplayer.hostsListType.value == "P"
            if self.listMode:
                # unified with the Legacy class below - see
                # _PlayerSelectorListMode._initListMode()'s own comment.
                # Icon-grid mode (the rest of this method) is the only
                # mode that actually needs this class to differ from
                # Legacy's.
                self._initListMode(session, inList, outList, numOfLockedItems, groupName, groupObj, groupDisplayName, folderKey)
                self.onClose.append(self.__onClose)
                return
            screenwidth = getDesktop(0).size().width()
            FHD = screenwidth and screenwidth == 1920
            WQHD = screenwidth and screenwidth >= 2560
            self.currList = list(inList)
            self.numOfItems = len(self.currList)
            self.outList = outList

            self._initGroupContext(groupName, groupObj, folderKey)
            self.numOfLockedItems = numOfLockedItems
            self.reorderingMode = False
            self.reorderingItemSelected = False

            self.lastSelection = PlayerSelectorWidget.LAST_SELECTION.get(self.lastSelectionKey, 0)

            # load icons
            self.pixmapList = [self._load_icon(item[1]) for item in self.currList]

            # grid content geometry (statustext/categorytext/grid position,
            # <templates> pixel sizes) is deliberately NOT auto-scaled and
            # NOT part of skinchrome: the marker-frame PNGs
            # (marker/marker145/165/180/205/225.png) are loaded via
            # setSelectionPixmap(), which Enigma2 does not auto-scale like
            # declared skin widgets, so the grid's cell size must stay a
            # true fixed pixel size (145 to 225, tied to the IconsSize
            # setting) at every tier - a higher resolution fits more
            # same-sized cells rather than fewer, bigger ones. Only the
            # chrome (header/footer) actually scales linearly per tier.
            # Both this mode and "List view" below share the same screen
            # skeleton via _buildPlayerSelectorSkin(), see its own comment.
            skinHD, skinFHD, skinWQHD = _buildGridModeSkin(self.iconSize)
            self.skin = skinWQHD if WQHD else (skinFHD if FHD else skinHD)
            Screen.__init__(self, session, mandatoryWidgets=["grid"])
            self.skinName = skinchrome.forceInternalSkinName(["PlayerSelectorGridScreen", "PlayerSelectorScreen", "PlayerSelectorWidget"])

            self.setTitle("E2iPlayer %s" % GetIPTVPlayerVersion())
            self["key_menu"] = StaticText(_("MENU"))
            self["key_red"] = StaticText("" if self.simpleListMode else _("Enable reordering"))
            self["key_green"] = StaticText("" if self.simpleListMode else _("Hide/Active Group"))
            self["key_yellow"] = StaticText(_("Download manager"))
            self["key_blue"] = StaticText(_("More"))
            self["grid"] = List([])
            self["grid"].onSelectionChanged.append(self.selectionChanged)

            self["statustext"] = Label(self.currList[0][0] if self.currList else "")
            self["hostinfo"] = Label("")
            self["categorytext"] = Label(groupDisplayName if groupDisplayName else "")

            self["actions"] = HelpableActionMap(self, ["OkCancelActions", "MenuActions", "ColorActions", "DirectionActions", "NavigationActions"], {
                "ok": (self.keySelect, ""),
                "cancel": (self.keyCancel, ""),
                "menu": (self.keySetup, ""),
                "red": (self.changeReorderingMode, ""),
                "green": (self.keyGreen, ""),
                "yellow": (self.keyYellow, ""),
                "blue": (self.openContextMenu, ""),
                "up": (self.keyUp, ""),
                "down": (self.keyDown, ""),
            }, prio=0, description="")
            # INFO / EPG / HELP open the info screen straight away (also in the BLUE menu)
            self["infoActions"] = ActionMap(["IPTVPlayerListActions"], {"info": self.showInfo, "pageUp": self.pageNext, "pageDown": self.pagePrevious}, 0)
            self._initT9Jump()

            self.onClose.append(self.__onClose)
            self.onLayoutFinish.append(self.layoutFinished)
            self.onShown.append(self.updateLcd)

        # layoutFinished()/selectionChanged()/setSelectionImage()/
        # keySelect()/keyGreen()/openContextMenu() (BLUE) live on
        # _PlayerSelectorListMode above, shared with the Legacy class
        # below.

        def updateIcons(self):
            if self.listMode:
                # "List view" ("S") and "Simple list" ("P") - see _listModeItems()
                self["grid"].updateList(self._listModeItems())
                return
            # Icon-grid mode (Components.Sources.List, its own <templates>
            # block) needs the 5-tuple shape (pixmap/name/idx/key/label)
            items = []
            for idx in range(0, self.numOfItems):
                items.append((self.pixmapList[idx], self.currList[idx][0], idx, self.currList[idx][1], self._itemLabel(self.currList[idx][1])))

            self["grid"].updateList(items)

        def __onClose(self):
            self.onClose.remove(self.__onClose)
            try:
                if self.outList != self.currList:
                    for item in self.currList:
                        self.outList.append(item)
            except Exception:
                printExc()
            idx = self["grid"].getSelectedIndex()
            PlayerSelectorWidget.LAST_SELECTION[self.lastSelectionKey] = idx

        def keyUp(self):
            # explicit up/down bindings instead of relying on eListbox's
            # own focus-based key handling - confirmed necessary on at
            # least one Enigma2 fork (OpenViX), where up/down did nothing
            # without this (same portability gap as setSelectionPixmap
            # being missing there). Uses getSelectedIndex()/setCurrentIndex()
            # rather than instance.moveSelection(instance.moveUp), which
            # turned out not to move the selection on that same OpenViX box.
            # Icon-grid mode only - list mode early-returns via the shared
            # _PlayerSelectorListMode._initListMode(), which binds its own
            # listKeyUp()/listKeyDown() instead, aliased to these two
            # right below.
            idx = self["grid"].getSelectedIndex()
            if idx > 0:
                self["grid"].setCurrentIndex(idx - 1)
                self._invalidateGrid()

        def keyDown(self):
            idx = self["grid"].getSelectedIndex()
            if idx < self.numOfItems - 1:
                self["grid"].setCurrentIndex(idx + 1)
                self._invalidateGrid()

        # aliases so the shared _PlayerSelectorListMode._initListMode()'s
        # ActionMap can bind "up"/"down" to one name valid on BOTH
        # PlayerSelectorWidget variants - Legacy's own listKeyUp()/
        # listKeyDown() names were chosen specifically to avoid colliding
        # with its OWN, differently-implemented icon-grid keyUp()/keyDown()
        # (hand-rolled Cover3 paging); this class doesn't have that
        # collision (keyUp()/keyDown() above already serve both of ITS
        # modes, see _invalidateGrid()'s own self.listMode branch), so a
        # plain alias is enough here - zero behavior change.
        listKeyUp = keyUp
        listKeyDown = keyDown

        def _t9SetIndex(self, idx):
            self["grid"].setCurrentIndex(idx)
            self._invalidateGrid()

        def _invalidateGrid(self):
            # setCurrentIndex() moves the eListbox's internal selection
            # index, but on that same OpenViX box the row doesn't actually
            # repaint on its own afterwards - same underlying repaint gap
            # setReorderingHighlight()/setSelectionImage() already work
            # around elsewhere in this file by calling .invalidate() right
            # after changing selection-related state
            if self.listMode:
                self["grid"].instance.invalidate()
            else:
                _invalidateGridRenderer(self["grid"])

        def selectMenuCallback(self, ret):
            # ret is an IPTVChoiceBoxItem (not a plain (label, id) tuple) -
            # adapted back into the same plain id right here instead of
            # touching every `ret ==` comparison below.
            printDBG(">> PlayerSelectorWidget.selectMenuCallback")
            if ret:
                ret = ret.privateData
                if ret == "SORT_NAME":
                    self._sortByName()
                elif ret in ("CHANGE_REORDERING_MODE:ON", "CHANGE_REORDERING_MODE:OFF"):
                    self.changeReorderingMode()
                elif ret == "IPTVDM":
                    self.close((_("Download manager"), "IPTVDM"))
                elif ret == "reset_group":
                    def keyDefaultsConfirm(result):
                        if result:
                            self.close((_("Disable not used services"), "reset_group", self.groupName))
                    message = self._resetMessage()
                    self.session.openWithCallback(keyDefaultsConfirm, MessageBox, text=message, type=MessageBox.TYPE_YESNO)
                elif ret in ["config_hosts", "config_groups"]:
                    self.close((_("Disable not used services"), ret))
                elif ret == "ADD_HOST_TO_GROUP":
                    self.addHostToGroup()
                elif ret == 'DEL_ITEM':
                    self.deleteItemAt(self["grid"].getSelectedIndex())
                elif ret == 'INFO':
                    self.showInfo()
                elif ret == 'SETTINGS':
                    self.keySetup()
                elif ret == 'SEARCH':
                    self.openSearch()
                elif ret.startswith('FOLDER_'):
                    self._folderOption(ret)

        def _showSearchResults(self, options, labels):
            # self.listMode, not a direct "S" check - "P" (Simple list) is
            # also list-style and should get the same popup if this is ever
            # reached for it (currently unreachable in practice:
            # openContextMenu() never offers "Search" when self.simpleListMode)
            if self.listMode:
                _PlayerSelectorListMode._showSearchResults(self, options, labels)
            else:
                self._searchResultsDlg = self.session.openWithCallback(self.searchResultCallback, SearchResultGridWidget, {'options': options, 'labels': labels, 'iconSize': self.iconSize, 'title': _("Search results"), 'blue_callback': self.searchResultBlueMenu})

        def changeReorderingMode(self):
            printDBG(">> PlayerSelectorWidget.changeReorderingMode")
            if self.simpleListMode:
                return
            if self.currList:
                if not self.reorderingMode:
                    # entering reordering only makes sense if there's
                    # something left to reorder (numOfItems - locked items
                    # > 0) - the exit branch below must only ever run
                    # when reordering was actually active, not just
                    # whenever entering wasn't possible, or it can undo
                    # state that was never set up (see the icon-grid
                    # changeReorderingMode() below for the concrete case
                    # where getting this wrong actually corrupts data).
                    if (self.numOfItems - self.numOfLockedItems) > 0:
                        self.reorderingMode = True
                        self.setSelectionImage("Sel")
                        if not self.listMode:
                            _invalidateGridRenderer(self["grid"])
                        self.moveIndex = self["grid"].getSelectedIndex()
                    else:
                        return
                else:
                    self.moveIndex = -1
                    self.reorderingMode = False
                    # reset the marker/highlight back to normal - without
                    # this, leaving reordering mode without ever dropping
                    # the picked-up item first left it stuck on the "Sel"
                    # (yellow/moving) look
                    self.setSelectionImage("")
                    if not self.listMode:
                        _invalidateGridRenderer(self["grid"])
                self["key_red"].setText(_("Disable reordering") if self.reorderingMode else _("Enable reordering"))
                self.selectionChanged()

        def deleteItemAt(self, idx):
            self._endReordering()
            if idx < self.numOfItems:
                del self.currList[idx]
                del self.pixmapList[idx]
                self._markLayoutDirty()
                self._entriesChanged()

        def getSelectedItem(self):
            printDBG(">> PlayerSelectorWidget.getSelectedItem")
            idx = self["grid"].getSelectedIndex()
            if idx < self.numOfItems:
                return self.currList[idx]
            return None

        def reInitDisplayList(self):
            self.numOfItems = len(self.currList)
            self.initDisplayList()

        def initDisplayList(self):
            self.updateIcons()

    class SearchResultGridWidget(Screen):
        # grid-mode counterpart to _showSearchResults()'s IPTVChoiceBoxWidget
        # popup (list mode) - used instead when hostsListType is "Graphic
        # services selector". Reuses PlayerSelectorWidget's own grid Listbox
        # widget/template block verbatim (same skin, position and sizing),
        # just with a trimmed-down footer (blue + ok/exit only - no sort/
        # reordering/download-manager/settings here). Closes with the
        # selected IPTVChoiceBoxItem, same as the list variant, so
        # PlayerSelectorWidget.searchResultCallback()/searchResultBlueMenu()
        # handle both without any changes
        def __init__(self, session, params):
            self.params = params
            self.options = params.get('options', [])
            self.labels = params.get('labels', [])
            self.numOfItems = len(self.options)
            self.iconSize = params.get('iconSize') or GetAvailableIconSize()
            screenwidth = getDesktop(0).size().width()
            FHD = screenwidth and screenwidth == 1920

            self.pixmapList = []
            self.iconPaths = []  # the LCD shows the logo of the marked result
            for item in self.options:
                icon = _getPlayerSelectorIcon(item.description)
                self.pixmapList.append(LoadPixmap(icon))
                self.iconPaths.append(icon)

            # chrome (logo/title header, OK/EXIT+blue-key footer) built via
            # skinchrome, same as PlayerSelectorWidget's own grid mode -
            # keys=('blue',)/showMenu=False since this popup only ever
            # binds "blue" (no menu/red/green/yellow action here). Content
            # area (statustext/grid position+size, <templates> pixel sizes)
            # stays screen-specific for the same reason as
            # PlayerSelectorWidget's: the marker-frame PNG loaded via
            # setSelectionPixmap() isn't auto-scaled by resolution=, so grid
            # cell size must stay a true fixed pixel size per tier.
            skinHD = """
            <screen name="SearchResultGridWidget" position="center,center" size="1020,676" title="E2iPlayer" backgroundColor="#34111112" flags="wfNoBorder">
                %s
                <widget name="statustext" position="20,570" size="980,30" font="Regular;20" valign="center" halign="center" backgroundColor="black" foregroundColor="white" transparent="1" />
                <widget source="grid" render="Listbox" position="20,72" size="980,492" conditional="grid" listOrientation="grid" scrollbarMode="showOnDemand" scrollbarSliderBorderWidth="1" scrollbarForegroundColor="#1b5a91" scrollbarBorderColor="#00b6b6b6" itemSpacing="20,20" itemAlignment="center" backgroundColorSelected="#24111112" transparent="1">
                    %s
                </widget>
                %s
            </screen>
            """ % (skinchrome.build_header(scale=1.0, iconBase=skinchrome.ICON_BASE), _GRID_TEMPLATES, skinchrome.build_footer(676, scale=1.0, iconBase=skinchrome.ICON_BASE, keys=('blue',), showMenu=False))

            skinFHD = """
            <screen name="SearchResultGridWidget" position="center,center" size="1530,1014" title="E2iPlayer" backgroundColor="#34111112" flags="wfNoBorder">
                %s
                <widget name="statustext" position="30,860" size="1470,45" font="Regular;30" valign="center" halign="center" backgroundColor="black" foregroundColor="white" transparent="1" />
                <widget source="grid" render="Listbox" position="30,108" size="1470,738" conditional="grid" listOrientation="grid" scrollbarMode="showOnDemand" scrollbarSliderBorderWidth="1" scrollbarForegroundColor="#1b5a91" scrollbarBorderColor="#00b6b6b6" itemSpacing="20,20" itemAlignment="center" backgroundColorSelected="#24111112" transparent="1">
                    %s
                </widget>
                %s
            </screen>
            """ % (skinchrome.build_header(scale=1.5, iconBase=skinchrome.ICON_BASE), _GRID_TEMPLATES, skinchrome.build_footer(1014, scale=1.5, iconBase=skinchrome.ICON_BASE, keys=('blue',), showMenu=False))

            skinWQHD = """
            <screen name="SearchResultGridWidget" position="center,center" size="2040,1352" title="E2iPlayer" backgroundColor="#34111112" flags="wfNoBorder">
                %s
                <widget name="statustext" position="40,1147" size="1960,60" font="Regular;40" valign="center" halign="center" backgroundColor="black" foregroundColor="white" transparent="1" />
                <widget source="grid" render="Listbox" position="40,144" size="1960,984" conditional="grid" listOrientation="grid" scrollbarMode="showOnDemand" scrollbarSliderBorderWidth="1" scrollbarForegroundColor="#1b5a91" scrollbarBorderColor="#00b6b6b6" itemSpacing="20,20" itemAlignment="center" backgroundColorSelected="#24111112" transparent="1">
                    %s
                </widget>
                %s
            </screen>
            """ % (skinchrome.build_header(scale=2.0, iconBase=skinchrome.ICON_BASE), _GRID_TEMPLATES, skinchrome.build_footer(1352, scale=2.0, iconBase=skinchrome.ICON_BASE, keys=('blue',), showMenu=False))

            WQHD = screenwidth and screenwidth >= 2560
            self.skin = skinWQHD if WQHD else (skinFHD if FHD else skinHD)
            Screen.__init__(self, session, mandatoryWidgets=["grid"])
            self.skinName = skinchrome.forceInternalSkinName(["SearchResultGridScreen", "SearchResultGridWidget"])

            self.setTitle(params.get('title', _("Search results")))
            self["key_blue"] = StaticText(_("More") if params.get('blue_callback') else "")
            self["grid"] = List([])
            self["grid"].onSelectionChanged.append(self.selectionChanged)
            self["statustext"] = Label(self.options[0].name if self.options else "")

            self["actions"] = ActionMap(["OkCancelActions", "ColorActions"], {
                "ok": self.keySelect,
                "cancel": self.keyCancel,
                "blue": self.keyBlue,
            }, -1)

            self.onLayoutFinish.append(self.layoutFinished)

        def layoutFinished(self):
            self.updateIcons()
            self["grid"].setStyle(str(self.iconSize) if self.iconSize in (120, 135, 160, 180) else "default")
            # same active-cell marker frame PlayerSelectorWidget's own grid
            # mode uses (plain backgroundColorSelected on its own is barely
            # visible) - no reordering here, so only ever the "not picked
            # up" variant, never markerSel...
            file = resolveFilename(SCOPE_PLUGINS, 'Extensions/IPTVPlayer/icons/PlayerSelector/marker/marker%i.png' % (self.iconSize + 45))
            renderer = _gridRenderer(self["grid"])
            if renderer is not None:
                _setSelectionPixmap(renderer.instance, file, renderer)
            if self.options:
                self["grid"].setCurrentIndex(0)
            else:
                self.selectionChanged()

        def updateIcons(self):
            items = []
            for idx in range(self.numOfItems):
                # same 5-tuple shape as PlayerSelectorWidget's grid (_GRID_TEMPLATES): a folder's name over its icon
                items.append((self.pixmapList[idx], self.options[idx].name, idx, '', self.labels[idx] if idx < len(self.labels) else ''))
            self["grid"].updateList(items)

        def selectionChanged(self):
            if self.options:
                idx = self["grid"].getSelectedIndex()
                if idx < self.numOfItems:
                    self["statustext"].setText(self.options[idx].name)
                    lcdSetInfo(self, text=self.options[idx].name, picture=self.iconPaths[idx] or '')

        def createSummary(self):
            # LCD: the title, the marked result and its logo
            return infoSummaryIfWanted()

        def keySelect(self):
            idx = self["grid"].getSelectedIndex()
            if idx < self.numOfItems:
                self.close(self.options[idx])
            else:
                self.close(None)

        def keyCancel(self):
            self.close(None)

        def keyBlue(self):
            callback = self.params.get('blue_callback')
            if callable(callback) and self.options:
                idx = self["grid"].getSelectedIndex()
                if idx < self.numOfItems:
                    callback(self.options[idx])


else:

    class PlayerSelectorWidget(_PlayerSelectorListMode, Screen):
        LAST_SELECTION = {}

        def __init__(self, session, inList, outList, numOfLockedItems=0, groupName='', groupObj=None, groupDisplayName=None, folderKey=None):
            printDBG("PlayerSelectorWidget.__init__ --------------------------------")
            screenwidth = getDesktop(0).size().width()
            screenheight = getDesktop(0).size().height()
            iconSize = GetAvailableIconSize()
            # "S" (List view) and "P" (Simple list) reuse the exact same
            # eListboxPythonMultiContent-based list widget/chrome skin the
            # GRIDSUPPORT class's own list mode uses below. That widget has
            # no GRIDSUPPORT/OpenATV dependency at all, unlike the per-cell
            # Cover3 grid this class otherwise uses (which does need
            # eListbox.orGrid-adjacent skin support).
            self.listMode = config.plugins.iptvplayer.hostsListType.value in ("S", "P")
            self.simpleListMode = config.plugins.iptvplayer.hostsListType.value == "P"

            self.currList = list(inList)
            self.outList = outList
            self.numOfItems = len(self.currList)

            self._initGroupContext(groupName, groupObj, folderKey)
            self.numOfLockedItems = numOfLockedItems

            self.IconsSize = iconSize  # do ladowania ikon
            self.MarkerSize = self.IconsSize + 45

            self.lastSelection = PlayerSelectorWidget.LAST_SELECTION.get(self.lastSelectionKey, 0)

            self.session = session
            self.reorderingMode = False
            self.reorderingItemSelected = False
            self.moveIndex = -1

            if self.listMode:
                # unified with the GRIDSUPPORT class above - see
                # _PlayerSelectorListMode._initListMode()'s own comment.
                self._initListMode(session, inList, outList, numOfLockedItems, groupName, groupObj, groupDisplayName, folderKey)
                self.onClose.append(self.__onClose)
                return

            if len(inList) >= 30 and iconSize == 100 and screenwidth and screenwidth > 1100:
                numOfRow = 4
                numOfCol = 8
            elif len(inList) > 16 and iconSize == 100:
                numOfRow = 4
                numOfCol = 5
            elif len(inList) > 12 and iconSize == 100:
                numOfRow = 4
                numOfCol = 4
            elif len(inList) > 9:
                if screenwidth and screenwidth == 1920:
                    numOfRow = 4
                    numOfCol = 8
                else:
                    numOfRow = 3
                    numOfCol = 4
            elif len(inList) > 6:
                numOfRow = 3
                numOfCol = 3
            elif len(inList) > 3:
                numOfRow = 2
                numOfCol = 3
            else:
                numOfRow = 1
                numOfCol = 3

            try:
                confNumOfRow = int(config.plugins.iptvplayer.numOfRow.value)
                confNumOfCol = int(config.plugins.iptvplayer.numOfCol.value)
                # 0 - means AUTO
                if confNumOfRow > 0:
                    numOfRow = confNumOfRow
                if confNumOfCol > 0:
                    numOfCol = confNumOfCol
            except Exception:
                pass

            # chrome (logo/title header, OK/EXIT+color-key footer) - only
            # "blue" is ever bound in this grid mode (openContextMenu()
            # options popup - Download manager is one of its entries; MENU
            # opens config directly via keySetup(), same split GRIDSUPPORT
            # and this class's own list mode both use), so the footer only
            # needs that one slot. scale/iconBase give this mode the same
            # real per-tier distinction (HD/FHD/WQHD) the rest of the
            # chrome already has.
            scale = skinchrome.getScale(screenwidth)
            chromeIconBase = skinchrome.getIconBase()
            headerHeight = skinchrome.header_height(scale)
            footerHeight = skinchrome.footer_height(scale)

            # position of first img
            offsetCoverX = 25
            # stack the page-dot pagination markers and the focused item's
            # name (statustext) below the header without overlapping:
            # divider line -> dots -> hostinfo -> statustext -> grid.
            # the dots are drawn in the screen's own scale (16/24/32), so the box scales too
            pageItemSize = int(round(16 * scale))
            statusTextH = int(round(30 * scale))
            # the selection marker frame is padded 45px bigger than the icon
            # itself (see markerWidth/markerHeight below), so it overhangs
            # the grid's nominal top edge by half that on a row-1 item -
            # accounted for here so the marker frame doesn't overlap
            # statustext.
            markerPadding = 45
            # host info line (Last Modified/Version) between the dots and
            # statustext - same order as the GRIDSUPPORT skins: info above
            # the URL
            hostInfoH = int(round(24 * scale))
            pageItemStartY = headerHeight + int(round(6 * scale))
            hostInfoY = pageItemStartY + pageItemSize + int(round(4 * scale))
            statusTextY = hostInfoY + hostInfoH
            offsetCoverY = statusTextY + statusTextH + markerPadding // 2 + int(round(6 * scale))

            # image size
            coverWidth = iconSize
            coverHeight = iconSize

            # space/distance between images
            disWidth = int(coverWidth / 3)
            disHeight = int(coverHeight / 4)

            # marker size should be larger than img
            markerWidth = markerPadding + coverWidth
            markerHeight = markerPadding + coverHeight

            # how to calculate position of image with indexes indxX, indxY:
            # posX = offsetCoverX + (coverWidth + disWidth) * indxX
            # posY = offsetCoverY + (coverHeight + disHeight) * indxY

            # how to calculate position of marker for image with posX, posY
            # markerPosX = posX - (markerWidth - coverWidth)/2
            # markerPosY = posY - (markerHeight - coverHeight)/2

            tmpX = coverWidth + disWidth
            tmpY = coverHeight + disHeight

            # clamp the column count so the window never runs off the
            # right edge of the screen - derived by solving naturalWidth's
            # own formula below for the numOfCol that makes it equal
            # screenwidth. calcDisplayVariables() already pages by
            # numOfLines/numOfRow generically (it doesn't care whether the
            # extra items came from too many rows or too many columns), so
            # shrinking numOfCol here is exactly as safe as the existing
            # numOfRow clamp below.
            # tmpX == 0 (iconSize == 0 - GetAvailableIconSize() can
            # legitimately return that on an incomplete install missing
            # marker100/120/135.png) would otherwise raise
            # ZeroDivisionError here and crash __init__ outright - skip
            # the clamp entirely in that already-broken case rather than
            # risk a fresh crash on top of it.
            # MiniTV: the window fills the screen, the grid and its text lines use the area left
            # of the TV frame
            miniTv = skinchrome.miniTvEnabled()
            miniTvMargin = skinchrome.scalePixels(20, scale)
            gridAreaW = screenwidth - skinchrome.miniTvSize(scale)[0] - miniTvMargin if miniTv else screenwidth
            if tmpX > 0:
                maxCols = int((gridAreaW - offsetCoverX - offsetCoverX + disWidth) / tmpX)
                if maxCols < 1:
                    maxCols = 1
                if numOfCol > maxCols:
                    numOfCol = maxCols

            # minimum width so the chrome always fits, even for a narrow
            # 3-4 column grid. The header's title text ("E2iPlayer
            # <version>") is the real binding constraint here, not the
            # footer (blue+menu alone needs only ~400px at HD). 280 (widest
            # measured across several comparable sans-serif fonts at the
            # header's actual 20pt + ~12% safety margin) is about as far
            # as this should go without an actual on-device font to verify
            # against. Against build_header()'s titleX+titleRightMargin
            # sum (140), that's 420.
            naturalWidth = offsetCoverX + tmpX * numOfCol + offsetCoverX - disWidth
            windowWidth = screenwidth if miniTv else max(naturalWidth, int(round(420 * scale)))
            areaW = max(gridAreaW, naturalWidth) if miniTv else windowWidth
            # when the minimum width above is the wider of the two, the
            # grid itself is narrower than the window - center it instead
            # of leaving it flush left with empty space on the right.
            # onStart()'s own offsetCoverX re-derivation (from the actual
            # rendered marker widget position) already picks this shift up
            # automatically, so only the skin-declared positions built
            # below need it.
            gridOffsetX = offsetCoverX + (areaW - naturalWidth) // 2

            # position of first marker
            offsetMarkerX = int(gridOffsetX - (markerWidth - coverWidth) / 2)
            offsetMarkerY = int(offsetCoverY - (markerHeight - coverHeight) / 2)

            # clamp the row count so the footer never gets pushed off the
            # bottom of the screen - a bigger iconSize (120/135) can make
            # the grid tall enough to push the footer past the screen's
            # actual height even when the same numOfRow fits fine at
            # iconSize 100. The "auto" row/col heuristics above never hit
            # this because they never combine a high row count with a
            # large iconSize at HD, but a user's manual numOfRow/numOfCol
            # config bypasses that guard entirely - so clamp here
            # regardless of where numOfRow came from, and let the existing
            # pagination put any rows this removes on additional pages
            # instead of off-screen.
            # same tmpY == 0 (iconSize == 0) guard as maxCols above.
            if tmpY > 0:
                maxRows = int((screenheight - offsetCoverY - offsetCoverX + disHeight - footerHeight) / tmpY)
                if maxRows < 1:
                    maxRows = 1
                if numOfRow > maxRows:
                    numOfRow = maxRows

            self.numOfRow = numOfRow
            self.numOfCol = numOfCol
            # position of first cover
            self.offsetCoverX = offsetCoverX
            self.offsetCoverY = offsetCoverY
            # space/distance between images
            self.disWidth = disWidth
            self.disHeight = disHeight
            # image size
            self.coverWidth = coverWidth
            self.coverHeight = coverHeight
            # marker size should be larger than img
            self.markerWidth = markerWidth
            self.markerHeight = markerHeight

            self.calcDisplayVariables()

            # pagination - centered above the grid the same way the grid
            # itself is (see gridOffsetX above); Y position stacked with
            # statustext above, see offsetCoverY derivation above
            self.pageItemSize = pageItemSize
            self.pageItemStartX = (areaW - naturalWidth) // 2 + int((naturalWidth - self.numOfPages * self.pageItemSize) / 2)
            self.pageItemStartY = pageItemStartY

            windowHeight = offsetCoverY + tmpY * numOfRow + offsetCoverX - disHeight + footerHeight
            if miniTv:
                windowHeight = screenheight
                miniTvXML = skinchrome.build_minitv(screenwidth - skinchrome.miniTvSize(scale)[0] - miniTvMargin // 2, headerHeight + miniTvMargin, scale, chromeIconBase)
            else:
                miniTvXML = ""
            statusFont = int(round(20 * scale))
            hostInfoFont = int(round(17 * scale))

            skin = """
            <screen name="PlayerSelectorWidget" position="%s" size="%d,%d" backgroundColor="#34111112" flags="wfNoBorder">
                %s
                %s
                <widget name="hostinfo" position="10,%d" zPosition="1" size="%d,%d" font="Regular;%d" foregroundColor="#b6b6b6" halign="center" valign="center" noWrap="1" transparent="1" />
                <widget name="statustext" position="10,%d" zPosition="1" size="%d,%d" font="Regular;%d" halign="center" valign="center" transparent="1"/>
                <widget name="marker" zPosition="2" position="%d,%d" size="%d,%d" transparent="1" alphatest="blend" />
                <widget name="page_marker" zPosition="3" position="%d,%d" size="%d,%d" transparent="1" alphatest="blend" />
                """ % (
            "0,0" if miniTv else "center,center", windowWidth, windowHeight,
            skinchrome.build_header(scale=scale, iconBase=chromeIconBase),
            miniTvXML,
            hostInfoY, areaW - 20, hostInfoH, hostInfoFont,
            statusTextY, areaW - 20, statusTextH, statusFont,
            offsetMarkerX, offsetMarkerY,  # first marker position
            markerWidth, markerHeight,    # marker size
            self.pageItemStartX, self.pageItemStartY,  # pagination marker
            self.pageItemSize, self.pageItemSize,
            )

            # name of an own folder over the lower part of its icon (_itemLabel()), empty otherwise
            labelHeight = int(coverHeight / 2)
            labelFont = max(16, int(coverHeight * 0.19))
            for y in range(1, numOfRow + 1):
                for x in range(1, numOfCol + 1):
                    skinCoverLine = """<widget name="cover_%s%s" zPosition="4" position="%d,%d" size="%d,%d" scale="1" transparent="1" alphatest="blend" />""" % (x, y,
                        (gridOffsetX + tmpX * (x - 1)),  # pos X image
                        (offsetCoverY + tmpY * (y - 1)),  # pos Y image
                        coverWidth,
                        coverHeight
                    )
                    skin += '\n' + skinCoverLine
                    skin += '\n' + """<widget name="label_%s%s" zPosition="5" position="%d,%d" size="%d,%d" font="Regular;%d" halign="center" valign="bottom" foregroundColor="#ffffff" borderWidth="2" borderColor="#000000" transparent="1" />""" % (x, y,
                        (gridOffsetX + tmpX * (x - 1)),
                        (offsetCoverY + tmpY * (y - 1)) + coverHeight - labelHeight,
                        coverWidth,
                        labelHeight,
                        labelFont
                    )

            # add pagination items
            for pageItemOffset in range(self.numOfPages):
                pageItemX = self.pageItemStartX + pageItemOffset * self.pageItemSize
                skinCoverLine = """<ePixmap zPosition="2" position="%d,%d" size="%d,%d" pixmap="%s" transparent="1" alphatest="blend" />""" % (pageItemX, self.pageItemStartY, self.pageItemSize, self.pageItemSize, chromeIconBase + '/radio_button_off.svg')
                skin += '\n' + skinCoverLine
            skin += '\n' + skinchrome.build_footer(windowHeight, scale=scale, iconBase=chromeIconBase, keys=('blue',), showInfo=True)
            skin += '</screen>'
            self.skin = skin

            Screen.__init__(self, session)
            self.skinName = skinchrome.forceInternalSkinName(["PlayerSelectorLegacyGridScreen", "PlayerSelectorScreen", "PlayerSelectorWidget"])
            self.setTitle("E2iPlayer %s" % GetIPTVPlayerVersion())

            self.onClose.append(self.__onClose)

            # loaded when their page is shown (_getPixmap)
            self.pixmapList = [None] * self.numOfItems
            # the entries of numOfLockedItems (with their icons) while the others are reordered
            self.lockedEntries = []

            self.markerPixmap = LoadPixmap(GetIconDir('PlayerSelector/marker/marker%i.png' % self.MarkerSize))
            self.markerPixmapSel = LoadPixmap(GetIconDir('PlayerSelector/marker/markerSel%i.png' % self.MarkerSize))
            self.pageMarkerPixmap = LoadPixmap(chromeIconBase + '/radio_button_on.svg')

            self["actions"] = ActionMap(["DirectionActions", "ColorActions", "IPTVPlayerListActions"],
            {
                "ok": self.ok_pressed,
                "back": self.back_pressed,
                "left": self.keyLeft,
                "right": self.keyRight,
                "up": self.keyUp,
                "down": self.keyDown,
                "blue": self.openContextMenu,
                "menu": self.keySetup,
                "info": self.showInfo,
                "pageUp": self.pageNext,
                "pageDown": self.pagePrevious,
            }, -1)
            self._initT9Jump()

            self["key_menu"] = StaticText(_("MENU"))
            # MENU -> keySetup() (config), BLUE -> openContextMenu() (options
            # popup) - matches GRIDSUPPORT's own grid mode and this same
            # class's own list mode
            self["key_blue"] = StaticText(_("More"))
            self["marker"] = Cover3()
            self["page_marker"] = Cover3()

            for y in range(1, self.numOfRow + 1):
                for x in range(1, self.numOfCol + 1):
                    strIndex = "cover_%s%s" % (x, y)
                    self[strIndex] = Cover3()
                    self["label_%s%s" % (x, y)] = Label("")

            self["statustext"] = Label(self.currList[0][0] if self.currList else "")
            self["hostinfo"] = Label("")

            self.onLayoutFinish.append(self.onStart)
            self.onShown.append(self.updateLcd)
            self.visible = True

        # List view/Simple list mode's own constructor/listKeyUp()/
        # listKeyDown()/ActionMap live in
        # _PlayerSelectorListMode._initListMode()/listKeyUp()/listKeyDown()
        # instead, unified with the GRIDSUPPORT class's own list mode.
        # layoutFinished()/selectionChanged()/setSelectionImage()/
        # keySelect()/keyGreen()/openContextMenu() (BLUE) live there too.

        def __del__(self):
            printDBG("PlayerSelectorWidget.__del__ --------------------------")

        def __onClose(self):
            self.onClose.remove(self.__onClose)
            try:
                if self.reorderingMode and not self.listMode:
                    self.currList.extend([item for item, _pixmap in self.lockedEntries])

                if self.outList != self.currList:
                    for item in self.currList:
                        self.outList.append(item)
            except Exception:
                printExc()
            idx = self.lastSelection if self.listMode else (self.currLine * self.numOfCol + self.dispX)
            PlayerSelectorWidget.LAST_SELECTION[self.lastSelectionKey] = idx

        # Calculate marker position Y
        def calcMarkerPosY(self):

            if self.currLine > (self.numOfLines - 1):
                self.currLine = 0
            elif self.currLine < 0:
                self.currLine = (self.numOfLines - 1)

            # calculate new page number
            newPage = int(self.currLine / self.numOfRow)
            if newPage != self.currPage:
                self.currPage = newPage
                self.updateIcons()

            # calculate dispY pos
            self.dispY = self.currLine - self.currPage * self.numOfRow

            # if we are in last line dispX pos
            # must be also corrected
            if self.currLine == (self.numOfLines - 1):
                self.numItemsInLine = self.numOfItems - ((self.numOfLines - 1) * self.numOfCol)
                if self.dispX > (self.numItemsInLine - 1):
                    self.dispX = self.numItemsInLine - 1

            return

        # Calculate marker position X
        def calcMarkerPosX(self):
            if self.currLine == self.numOfLines - 1:
                # calculate num of item in last line
                self.numItemsInLine = self.numOfItems - ((self.numOfLines - 1) * self.numOfCol)
            else:
                self.numItemsInLine = self.numOfCol

            if self.dispX > (self.numItemsInLine - 1):
                self.dispX = 0
            elif self.dispX < 0:
                self.dispX = self.numItemsInLine - 1

            return

        def onStart(self):
            self.onLayoutFinish.remove(self.onStart)
            self["marker"].setPixmap(self.markerPixmap)
            self["page_marker"].setPixmap(self.pageMarkerPixmap)
            self.offsetCoverX = self['marker'].position[0] + (self.markerWidth - self.coverWidth) / 2
            self.offsetCoverY = self['marker'].position[1] + (self.markerHeight - self.coverHeight) / 2
            self.pageItemStartX = self['page_marker'].position[0]
            self.pageItemStartY = self['page_marker'].position[1]
            self.initDisplayList()
            return

        def reInitDisplayList(self):
            if self.listMode:
                # matches GRIDSUPPORT's own reInitDisplayList() - a plain
                # updateList() call preserves the widget's current native
                # selection index by itself, no explicit re-positioning
                # needed
                self.numOfItems = len(self.currList)
                self.updateIcons()
                return
            self.lastSelection = self.currLine * self.numOfCol + self.dispX
            self.calcDisplayVariables()
            self.initDisplayList()

        def initDisplayList(self):
            self.updateIcons()
            self.setIdx(self.lastSelection)

        def calcDisplayVariables(self):
            # numbers of items in self.currList
            self.numOfItems = len(self.currList)

            if self.lastSelection >= self.numOfItems:
                self.lastSelection = self.numOfItems - 1

            # numbers of lines
            self.numOfLines = int(self.numOfItems / self.numOfCol)
            if self.numOfItems % self.numOfCol > 0:
                self.numOfLines += 1

            # numbers of pages
            self.numOfPages = int(self.numOfLines / self.numOfRow)
            if self.numOfLines % self.numOfRow > 0:
                self.numOfPages += 1

            self.currPage = 0
            self.currLine = 0

            self.dispX = 0
            self.dispY = 0

        def _getPixmap(self, idx):
            if self.pixmapList[idx] is None:
                self.pixmapList[idx] = self._load_icon(self.currList[idx][1])
            return self.pixmapList[idx]

        def updateIconsList(self, rangeList):
            idx = int(self.currPage * (self.numOfCol * self.numOfRow))
            for y in range(1, self.numOfRow + 1):
                for x in range(1, self.numOfCol + 1):
                    if idx >= rangeList[0] and idx <= rangeList[1]:
                        strIndex = "cover_%s%s" % (x, y)
                        printDBG("updateIconsList [%s]" % strIndex)
                        self[strIndex].setPixmap(self._getPixmap(idx))
                        self["label_%s%s" % (x, y)].setText(self._itemLabel(self.currList[idx][1]))
                    idx += 1

        def updateIcons(self):
            if self.listMode:
                # "List view" ("S") and "Simple list" ("P") - see _listModeItems()
                self["grid"].updateList(self._listModeItems())
                return
            idx = int(self.currPage * (self.numOfCol * self.numOfRow))
            for y in range(1, self.numOfRow + 1):
                for x in range(1, self.numOfCol + 1):
                    strIndex = "cover_%s%s" % (x, y)
                    printDBG("updateIcon for self[%s]" % strIndex)
                    if idx < self.numOfItems:
                        self[strIndex].setPixmap(self._getPixmap(idx))
                        self[strIndex].show()
                        self["label_%s%s" % (x, y)].setText(self._itemLabel(self.currList[idx][1]))
                        idx += 1
                    else:
                        self[strIndex].hide()
                        self["label_%s%s" % (x, y)].setText("")
            x = self.pageItemStartX + self.currPage * self.pageItemSize
            y = self.pageItemStartY
            self["page_marker"].instance.move(ePoint(int(x), y))

        def setIdx(self, selIdx):
            selIdx = max(0, min(selIdx, self.numOfItems - 1))

            self.dispX = selIdx % self.numOfCol
            self.currLine = int(selIdx / self.numOfCol)

            self.calcMarkerPosX()
            self.calcMarkerPosY()
            self.moveMarker()
            return

        def _movePage(self, step):
            if self.listMode:
                _PlayerSelectorListMode._movePage(self, step)
            elif self.currList and not self.reorderingItemSelected:
                self._stepPage(self._t9GetIndex(), step, self.numOfRow * self.numOfCol)

        def keyRight(self):
            prev_idx = self.currLine * self.numOfCol + self.dispX
            self.dispX += 1
            self.calcMarkerPosX()
            self.moveMarker(prev_idx)
            return

        def keyLeft(self):
            prev_idx = self.currLine * self.numOfCol + self.dispX
            self.dispX -= 1
            self.calcMarkerPosX()
            self.moveMarker(prev_idx)
            return

        def keyDown(self):
            prev_idx = self.currLine * self.numOfCol + self.dispX
            self.currLine += 1
            self.calcMarkerPosY()
            self.moveMarker(prev_idx)
            return

        def keyUp(self):
            prev_idx = self.currLine * self.numOfCol + self.dispX
            self.currLine -= 1
            self.calcMarkerPosY()
            self.moveMarker(prev_idx)
            return

        def moveMarker(self, prev_idx=0):
            if not self.currList:
                # the last host was removed from the group
                self.currLine = self.dispX = 0
                self["marker"].hide()
                self["statustext"].setText("")
                self["hostinfo"].setText("")
                return
            new_idx = int(self.currLine * self.numOfCol + self.dispX)

            if self.reorderingItemSelected:
                if prev_idx != new_idx:
                    self._markLayoutDirty()
                    prevHost = self.currList[prev_idx]
                    prevPixmap = self.pixmapList[prev_idx]
                    del self.currList[prev_idx]
                    del self.pixmapList[prev_idx]

                    self.currList.insert(new_idx, prevHost)
                    self.pixmapList.insert(new_idx, prevPixmap)
                    self.updateIconsList(sorted([prev_idx, new_idx]))

            # calculate position of image
            imgPosX = self.offsetCoverX + (self.coverWidth + self.disWidth) * self.dispX
            imgPosY = self.offsetCoverY + (self.coverHeight + self.disHeight) * self.dispY

            # calculate postion of marker for current image
            x = int(imgPosX - (self.markerWidth - self.coverWidth) / 2)
            y = int(imgPosY - (self.markerHeight - self.coverHeight) / 2)

            self["marker"].instance.move(ePoint(x, y))
            self["statustext"].setText(self.currList[new_idx][0])
            self["hostinfo"].setText(_getHostInfoText(self.currList[new_idx][1]))
            self.updateLcd()
            return

        def _t9GetIndex(self):
            if self.listMode:
                return self["grid"].getSelectedIndex()
            return self.currLine * self.numOfCol + self.dispX

        def _t9SetIndex(self, idx):
            if self.listMode:
                _PlayerSelectorListMode._t9SetIndex(self, idx)
            else:
                # Cover3 grid: setIdx() also turns the page and moves the marker
                self.setIdx(idx)

        def getSelectedItem(self):
            printDBG(">> PlayerSelectorWidget.getSelectedItem")
            idx = self.lastSelection if self.listMode else (self.currLine * self.numOfCol + self.dispX)
            if idx < self.numOfItems:
                return self.currList[idx]
            return None

        def back_pressed(self):
            self.close(None)
            return

        def ok_pressed(self):
            if self.reorderingMode:
                if self.reorderingItemSelected:
                    self["marker"].setPixmap(self.markerPixmap)
                    self.reorderingItemSelected = False
                else:
                    self["marker"].setPixmap(self.markerPixmapSel)
                    self.reorderingItemSelected = True
                return

            idx = int(self.currLine * self.numOfCol + self.dispX)
            PlayerSelectorWidget.LAST_SELECTION[self.lastSelectionKey] = idx

            if idx < self.numOfItems:
                self.close(self.currList[idx])
            else:
                self.close(None)
            return

        def keyBlue(self):
            # unrelated to openContextMenu() on _PlayerSelectorListMode
            # (also bound to the "blue" key, but only for the OTHER two
            # PlayerSelectorWidget/SearchResultGridWidget screens) - this
            # is a same-named leftover from before this class's own BLUE
            # binding was the options menu; only still reachable via
            # selectMenuCallback()'s "IPTVDM" dispatch below now
            self.close((_("Download manager"), "IPTVDM"))

        # keyMenu() (BLUE, the options-menu builder) lives as
        # openContextMenu() on _PlayerSelectorListMode above, shared with
        # the GRIDSUPPORT class - both ActionMaps in this class bind
        # "blue" to it now instead. Its own currList guard means BLUE
        # does nothing on an empty list, matching GRIDSUPPORT's behavior.

        def selectMenuCallback(self, ret):
            # ret is an IPTVChoiceBoxItem (not a plain (label, id) tuple) -
            # adapted back into the same plain id right here instead of
            # touching every `ret ==` comparison below.
            printDBG(">> PlayerSelectorWidget.selectMenuCallback")
            if ret:
                ret = ret.privateData
                if ret == "SORT_NAME":
                    self._sortByName()
                elif ret in ("CHANGE_REORDERING_MODE:ON", "CHANGE_REORDERING_MODE:OFF"):
                    self.changeReorderingMode()
                elif ret == "IPTVDM":
                    self.keyBlue()
                elif ret == "reset_group":
                    def keyDefaultsConfirm(result):
                        if result:
                            self.close((_("Disable not used services"), "reset_group", self.groupName))
                    message = self._resetMessage()
                    self.session.openWithCallback(keyDefaultsConfirm, MessageBox, text=message, type=MessageBox.TYPE_YESNO)
                elif ret in ["config_hosts", "config_groups"]:
                    self.close((_("Disable not used services"), ret))
                elif ret == "ADD_HOST_TO_GROUP":
                    self.addHostToGroup()
                elif ret == 'DEL_ITEM':
                    idx = self.lastSelection if self.listMode else (self.currLine * self.numOfCol + self.dispX)
                    self.deleteItemAt(idx)
                elif ret == 'INFO':
                    self.showInfo()
                elif ret == 'SETTINGS':
                    self.keySetup()
                elif ret == 'SEARCH':
                    self.openSearch()
                elif ret.startswith('FOLDER_'):
                    self._folderOption(ret)

        def deleteItemAt(self, idx):
            # searchResultBlueMenuCallback() can delete a specific search
            # result too, not just whatever's currently on-screen - same
            # idea as GRIDSUPPORT's own deleteItemAt(), which this mirrors,
            # except list mode still needs its self.lastSelection
            # bookkeeping kept in bounds since it (unlike grid mode's
            # self.pixmapList) isn't index-parallel with self.currList
            self._endReordering()
            if idx < self.numOfItems:
                del self.currList[idx]
                if not self.listMode:
                    del self.pixmapList[idx]
                elif idx < self.lastSelection or self.lastSelection >= len(self.currList):
                    # keeps the cached self.lastSelection valid for the
                    # other methods that still read it directly -
                    # reInitDisplayList()'s updateList() below leaves the
                    # widget's own native cursor as-is, same as
                    # GRIDSUPPORT's deleteItemAt(). Needs shifting not only
                    # when it falls out of bounds (list shrank below it)
                    # but also whenever the deleted item sat BEFORE it -
                    # every surviving item after idx moves down one
                    # position, so lastSelection has to move with it to
                    # keep pointing at the same logical item.
                    if self.lastSelection > 0:
                        self.lastSelection -= 1
                self._markLayoutDirty()
                self._entriesChanged()

        def changeReorderingMode(self):
            printDBG(">> PlayerSelectorWidget.changeReorderingMode")
            if self.simpleListMode:
                return
            if self.listMode:
                if not self.currList:
                    return
                if not self.reorderingMode:
                    if (self.numOfItems - self.numOfLockedItems) > 0:
                        self.reorderingMode = True
                        self.setSelectionImage("Sel")
                        self.moveIndex = self.lastSelection
                    else:
                        return
                else:
                    self.moveIndex = -1
                    self.reorderingMode = False
                    self.setSelectionImage("")
                # matches GRIDSUPPORT's own list-mode label toggle -
                # key_red starts as "Enable reordering" for both classes
                # (see the shared _initListMode()), so both need to flip
                # it the same way.
                self["key_red"].setText(_("Disable reordering") if self.reorderingMode else _("Enable reordering"))
                self.selectionChanged()
                return
            if not self.reorderingMode:
                # entering reordering only makes sense if there's
                # something left to reorder (numOfItems - locked items >
                # 0). The locked ones are taken out by their key, not by
                # their place, and put back at the end below.
                if (self.numOfItems - self.numOfLockedItems) > 0:
                    self.reorderingMode = True
                    locked = [idx for idx, item in enumerate(self.currList) if self._isLockedItem(item)]
                    if locked:
                        self.lockedEntries = [(self.currList[idx], self.pixmapList[idx]) for idx in locked]
                        for idx in reversed(locked):
                            del self.currList[idx]
                            del self.pixmapList[idx]
                        self.reInitDisplayList()
                else:
                    return
            else:
                if self.reorderingItemSelected:
                    self["marker"].setPixmap(self.markerPixmap)
                self.reorderingMode = False
                # before the list is built again: that moves the marker, and a picked up entry with it
                self.reorderingItemSelected = False
                if self.lockedEntries:
                    self.currList.extend([item for item, _pixmap in self.lockedEntries])
                    self.pixmapList.extend([pixmap for _item, pixmap in self.lockedEntries])
                    self.lockedEntries = []
                    self.reInitDisplayList()

            self.reorderingItemSelected = False
