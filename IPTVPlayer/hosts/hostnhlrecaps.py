# -*- coding: utf-8 -*-
LAST_MODIFIED = "28.12.2026"
# 28.12.2026 - new host for nhlrecaps.net (NHL game recaps, short and long, without scores): the latest days and the
#   season of every team; the videos are the NHL's own on Brightcove (libs/urlparser.py)
import re

from Plugins.Extensions.IPTVPlayer.components.ihost import CBaseHostClass, CHostBase
from Plugins.Extensions.IPTVPlayer.components.iptvconfigmenu import IsSidecarEnabled
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import SetIPTVPlayerLastHostError
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _
from Plugins.Extensions.IPTVPlayer.libs.urlmetahelper import applySidecarToLinks, buildSidecarFromItem, decorateResolvedLinkItems, sidecarFromUrlMeta
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc
from Plugins.Extensions.IPTVPlayer.tools.iptvtypes import strwithmeta
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedfoldermixin import GenericFolderWatchedHostMixin, GenericFolderWatchedScraperMixin
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedhelper import IPTVWatchedHelper


def GetConfigList():
    return []


def gettytul():
    return "https://nhlrecaps.net/"


class NHLRecaps(GenericFolderWatchedScraperMixin, CBaseHostClass):
    TEAMS = {"ANA": "Anaheim Ducks", "BOS": "Boston Bruins", "BUF": "Buffalo Sabres", "CAR": "Carolina Hurricanes", "CBJ": "Columbus Blue Jackets",
             "CGY": "Calgary Flames", "CHI": "Chicago Blackhawks", "COL": "Colorado Avalanche", "DAL": "Dallas Stars", "DET": "Detroit Red Wings",
             "EDM": "Edmonton Oilers", "FLA": "Florida Panthers", "LAK": "Los Angeles Kings", "MIN": "Minnesota Wild", "MTL": "Montreal Canadiens",
             "NJD": "New Jersey Devils", "NSH": "Nashville Predators", "NYI": "New York Islanders", "NYR": "New York Rangers", "OTT": "Ottawa Senators",
             "PHI": "Philadelphia Flyers", "PIT": "Pittsburgh Penguins", "SEA": "Seattle Kraken", "SJS": "San Jose Sharks", "STL": "St. Louis Blues",
             "TBL": "Tampa Bay Lightning", "TOR": "Toronto Maple Leafs", "UTA": "Utah Mammoth", "VAN": "Vancouver Canucks", "VGK": "Vegas Golden Knights",
             "WPG": "Winnipeg Jets", "WSH": "Washington Capitals"}
    FAV_FIELDS = ("name", "category", "type", "url", "title", "icon", "desc", "game_id", "videos")

    def __init__(self):
        CBaseHostClass.__init__(self, {"history": "nhlrecaps", "cookie": "nhlrecaps.cookie"})
        self.MAIN_URL = gettytul()
        self.HEADER = self.cm.getDefaultHeader(browser="chrome")
        self.HEADER["Referer"] = self.MAIN_URL
        self.defaultParams = {"header": self.HEADER}
        self.MENU = [{"category": "list_items", "title": _("Latest"), "url": self.MAIN_URL, "good_for_fav": True},
                     {"category": "list_teams", "title": _("Teams"), "url": self.MAIN_URL + "archive/"}]
        self.watchedHelper = IPTVWatchedHelper("nhlrecaps")
        self.wfInitFolderCache()

    ###################################################
    # watched flag / favourites
    ###################################################
    def _getWatchedKeyForItem(self, cItem):
        try:
            if not isinstance(cItem, dict):
                return ""
            if cItem.get("type") == "video":
                return "video:%s" % cItem["game_id"] if cItem.get("game_id") else ""
            if cItem.get("category") == "list_items" and "team=" in str(cItem.get("url", "")):
                return "folder:%s" % cItem["url"]
        except Exception:
            printExc()
        return ""

    def getFavouriteData(self, cItem):
        return self.getFavouriteFieldsData(cItem)

    ###################################################
    # lists
    ###################################################
    def listTeams(self, cItem):
        printDBG("NHLRecaps.listTeams")
        sts, data = self.getPage(cItem["url"])
        if not sts:
            return
        teams = [(self.TEAMS.get(code, code), code) for code in re.findall(r'<option value="([A-Z]{3})">', re.sub(r"<!--.*?-->", "", data, flags=re.S))]
        for title, code in sorted(teams):
            # details=yes: the only list with the date of the played games (its scores are not shown)
            self.addDir({"name": "category", "category": "list_items", "good_for_fav": True, "title": title, "url": "%s?team=%s&details=yes" % (cItem["url"], code)})

    def listItems(self, cItem):
        printDBG("NHLRecaps.listItems [%s]" % cItem.get("url", ""))
        sts, data = self.getPage(cItem["url"])
        if not sts:
            return
        games = []
        seen = set()
        date = ""
        # in page order: the day (start page) or the date of the game (team page), then the card of the game
        for day, gameDay, gameId, teams, block in re.findall(r'<h3>(\d{4}-\d\d-\d\d)</h3>|<div class="gamedate">(\d{4}-\d\d-\d\d)</div>'
                                                             r'|<div class="wrap-video" data-gameid="(\d+)"><div class="imglink"><p class="teams">(.*?)</p>(.*?)</div></div></div>', data, re.S):
            if not gameId:
                date = day or gameDay
                continue
            videos = []
            for url, label in re.findall(r'<a class="open-player" href="([^"]+)"[^>]*>.*?<div>([^<]+)</div></a>', block, re.S):
                videos.append([self.cleanHtmlStr(label), url.replace("&amp;", "&")])
            if not videos or gameId in seen:
                continue
            seen.add(gameId)
            codes = self.cleanHtmlStr(teams)
            title = " @ ".join([self.TEAMS.get(code.strip(), code.strip()) for code in codes.split("@")])
            games.append((date, {"good_for_fav": True, "category": "video", "title": "%s (%s)" % (title, date) if date else title, "url": videos[0][1], "videos": videos, "game_id": gameId,
                                 "icon": self.getFullIconUrl(self.cm.ph.getSearchGroups(block, r'<img src="([^"]+)"')[0]), "desc": " - ".join([x for x in (codes, date) if x])}))
        # the team page starts with the first game of the season
        for _date, params in sorted(games, key=lambda game: game[0], reverse=True):
            self.addVideo(dict(cItem, **params))
        if not games:
            SetIPTVPlayerLastHostError(_("No streams are available for this title yet."))

    ###################################################
    # links / INFO
    ###################################################
    def getLinksForVideo(self, cItem):
        printDBG("NHLRecaps.getLinksForVideo [%s]" % cItem.get("url", ""))
        urltab = []
        # Long first
        for label, url in reversed(cItem.get("videos") or []):
            urltab.append({"name": label, "url": strwithmeta(url, {"Referer": self.MAIN_URL}), "need_resolve": 1})
        return applySidecarToLinks(urltab, buildSidecarFromItem(cItem, IsSidecarEnabled(), cItem.get("desc", "")))

    def getVideoLinks(self, videoUrl):
        printDBG("NHLRecaps.getVideoLinks [%s]" % videoUrl)
        return decorateResolvedLinkItems(self.up.getVideoLinkExt(videoUrl), sidecarFromUrlMeta(videoUrl, IsSidecarEnabled()))

    def getArticleContent(self, cItem):
        return [{"title": cItem.get("title", ""), "text": cItem.get("desc", ""), "images": [{"title": "", "url": cItem.get("icon", "") or self.DEFAULT_ICON_URL}], "other_info": {}}]

    def handleService(self, index, refresh=0, searchPattern="", searchType=""):
        CBaseHostClass.handleService(self, index, refresh, searchPattern, searchType)
        name = self.currItem.get("name", "")
        category = self.currItem.get("category", "")
        printDBG("NHLRecaps.handleService name[%s], category[%s]" % (name, category))
        self.currList = []
        if name is None:
            self.listsTab(self.MENU, {"name": "category"})
        elif category == "list_teams":
            self.listTeams(self.currItem)
        elif category == "list_items":
            self.listItems(self.currItem)
        else:
            printExc()
        CBaseHostClass.endHandleService(self, index, refresh)


class IPTVHost(GenericFolderWatchedHostMixin, CHostBase):
    def __init__(self):
        CHostBase.__init__(self, NHLRecaps(), False, [])
        self.cachedRet = None
        self.refreshAfterWatchedFlagChange = False
        self.watchedHelper = IPTVWatchedHelper("nhlrecaps")

    def withArticleContent(self, cItem):
        return cItem.get("type") == "video"
