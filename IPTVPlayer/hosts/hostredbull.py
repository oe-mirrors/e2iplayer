# -*- coding: utf-8 -*-
LAST_MODIFIED = "28.12.2026"
# 28.12.2026 - redbull.tv is back, rewritten for the site's present API: films, shows with their episodes, events
#   (live and past), channels, search; HLS up to 1080p with subtitles
import re

from Plugins.Extensions.IPTVPlayer.components.ihost import CBaseHostClass, CHostBase
from Plugins.Extensions.IPTVPlayer.components.iptvconfigmenu import IsSidecarEnabled
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import SetIPTVPlayerLastHostError
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _
from Plugins.Extensions.IPTVPlayer.libs.e2ijson import loads as json_loads
from Plugins.Extensions.IPTVPlayer.libs.urlmetahelper import applySidecarToLinks, buildSidecarFromItem
from Plugins.Extensions.IPTVPlayer.libs.urlparserhelper import getDirectM3U8Playlist
from Plugins.Extensions.IPTVPlayer.p2p3.UrlLib import urllib_quote, urllib_quote_plus
from Plugins.Extensions.IPTVPlayer.tools.iptvpaging import addPagingItems, isJumpItem, jumpTarget, stripPagerKeys
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc
from Plugins.Extensions.IPTVPlayer.tools.iptvtypes import strwithmeta
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedfoldermixin import GenericFolderWatchedHostMixin, GenericFolderWatchedScraperMixin
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedhelper import IPTVWatchedHelper


def GetConfigList():
    return []


def gettytul():
    return "https://www.redbull.tv/"


class Redbull(GenericFolderWatchedScraperMixin, CBaseHostClass):
    API = "https://api.redbull.tv/v3/"
    STREAM_URL = "https://play.redbull.com/main/v1/rbtv/en/int/personal_computer/http/%s.m3u8"
    ICON_URL = "https://resources.redbull.tv/%s/%s/im:i:w_600,q_80"
    # the most rows the API gives at once
    PER_PAGE = 30
    COLLECTION_PER_PAGE = 20
    FAV_FIELDS = ("name", "category", "type", "url", "title", "icon", "desc", "rb_id", "content_type")

    def __init__(self):
        CBaseHostClass.__init__(self, {"history": "redbull", "cookie": "redbull.cookie"})
        self.MAIN_URL = gettytul()
        self.HEADER = self.cm.getDefaultHeader(browser="chrome")
        self.HEADER.update({"Referer": self.MAIN_URL, "Origin": self.MAIN_URL[:-1], "Accept": "application/json"})
        self.defaultParams = {"header": self.HEADER}
        self.token = ""
        self.MENU = [{"category": "list_product", "title": title, "rb_id": page, "url": self.MAIN_URL + page}
                     for title, page in (("Discover", "discover"), (_("Films"), "films"), (_("Shows"), "shows"), (_("Events"), "events"), (_("Channels"), "channels"))] + self.searchItems()
        self.watchedHelper = IPTVWatchedHelper("redbull")
        self.wfInitFolderCache()

    ###################################################
    # API
    ###################################################
    def _api(self, path):
        for attempt in (1, 2):
            if not self.token:
                sts, data = self.getPage(self.API + "session?category=personal_computer&os_family=http")
                try:
                    self.token = json_loads(data).get("token", "") if sts else ""
                except Exception:
                    printExc()
                if not self.token:
                    return {}
            sts, data = self.getPage(self.API + path, {"header": dict(self.HEADER, Authorization=self.token)})
            if sts:
                try:
                    data = json_loads(data)
                    return data if isinstance(data, dict) else {}
                except Exception:
                    printExc()
                return {}
            # the token runs out after some days: once more with a new one
            self.token = ""
        return {}

    ###################################################
    # watched flag / favourites
    ###################################################
    def _getWatchedKeyForItem(self, cItem):
        try:
            if isinstance(cItem, dict) and cItem.get("rb_id"):
                if cItem.get("type") == "video":
                    return "video:%s" % cItem["rb_id"]
                if cItem.get("category") == "list_product" and cItem.get("content_type") == "show":
                    return "show:%s" % cItem["rb_id"]
        except Exception:
            printExc()
        return ""

    def getFavouriteData(self, cItem):
        return self.getFavouriteFieldsData(cItem)

    ###################################################
    # lists
    ###################################################
    @staticmethod
    def _length(item):
        seconds = int(item.get("duration") or 0) // 1000
        if not seconds:
            return ""
        return "%d:%02d:%02d" % (seconds // 3600, seconds % 3600 // 60, seconds % 60) if seconds >= 3600 else "%d:%02d" % (seconds // 60, seconds % 60)

    def _icon(self, item):
        resources = item.get("resources") or []
        for name in ("rbtv_display_art_landscape", "rbtv_cover_art_landscape", "rbtv_background_landscape"):
            if name in resources:
                return self.ICON_URL % (urllib_quote(item["id"], safe=":"), name)
        return ""

    def _addItem(self, cItem, item):
        itemId = item.get("id", "")
        title = self.cleanHtmlStr(item.get("title", "") or "")
        if not itemId or not title:
            return
        kind = item.get("content_type", "")
        subtitle = self.cleanHtmlStr(item.get("subheading", "") or "")
        status = item.get("status") or {}
        lines = [subtitle, self._length(item)]
        if status.get("start_time") and status.get("code") not in ("post", "complete", "replay"):
            lines.append(" ".join([x for x in (status["start_time"][:16].replace("T", " ") + " UTC", self.cleanHtmlStr(status.get("label", "") or ""), self.cleanHtmlStr(status.get("message", "") or "")) if x]))
        lines.append(self.cleanHtmlStr(item.get("long_description", "") or item.get("short_description", "") or ""))
        params = stripPagerKeys(dict(cItem))
        for key in ("search_pattern", "collection", "group"):
            params.pop(key, None)
        params.update({"good_for_fav": True, "rb_id": itemId, "content_type": kind, "url": item.get("share_url") or self.MAIN_URL + itemId, "icon": self._icon(item),
                       "desc": "[/br]".join([x for x in lines if x])})
        if item.get("type") == "video" or kind == "film":
            # "Bike Check S1E3" stands in the subtitle of an episode
            if kind == "episode" and subtitle and subtitle != title:
                title = "%s - %s" % (subtitle, title)
            params.update({"category": "video", "title": title, "rb_id": re.sub(r"^page:", "", itemId)})
            self.addVideo(params)
        else:
            params.update({"category": "list_product", "title": title})
            self.addDir(params)

    def listProduct(self, cItem):
        printDBG("Redbull.listProduct [%s]" % cItem.get("rb_id", ""))
        data = self._api("products/%s" % urllib_quote(cItem["rb_id"], safe=":"))
        if cItem.get("content_type") == "show":
            self._listEpisodes(cItem, data)
        else:
            for link in data.get("links") or []:
                # the event itself (live or replay)
                if link.get("action") == "play" and link.get("id"):
                    self._addItem(cItem, dict(data, id=link["id"], type="video", content_type=""))
                    if self.currList:
                        self.currList[-1]["icon"] = self._icon(data) or cItem.get("icon", "")
        for collection in data.get("collections") or []:
            if collection.get("id"):
                params = stripPagerKeys(dict(cItem))
                params.update({"category": "list_collection", "good_for_fav": False, "title": self.cleanHtmlStr(collection.get("label", "")), "collection": collection["id"]})
                self.addDir(params)
        if not self.currList:
            # an announced event
            SetIPTVPlayerLastHostError(_("No streams are available for this title yet."))

    def _listEpisodes(self, cItem, show):
        # the API has no episode list of a show, the search finds them: "<show> S1E3" is the subtitle of an episode
        title = show.get("title") or cItem.get("title", "")
        episodes = {}
        pattern = re.compile(r"%s\s+S(\d+)\s*E(\d+)(.*)$" % re.escape(title), re.I)
        for offset in range(0, 4 * self.PER_PAGE, self.PER_PAGE):
            data = self._api("search?q=%s&limit=%d&offset=%d" % (urllib_quote_plus(title), self.PER_PAGE, offset))
            items = self._searchGroup(data, "Videos").get("items") or []
            found = 0
            for item in items:
                match = pattern.match(item.get("subheading", "") or "")
                if match:
                    found += 1
                    episodes[item["id"]] = ((int(match.group(1)), int(match.group(2)), match.group(3)), item)
            if not found or len(items) < self.PER_PAGE:
                break
        for link in show.get("links") or []:
            if link.get("action") == "play" and link.get("id") and link["id"] not in episodes:
                # the episode the site starts with, when the search misses it
                item = self._api("products/%s" % urllib_quote(link["id"], safe=":"))
                if item.get("id"):
                    match = pattern.match(item.get("subheading", "") or "")
                    key = (int(match.group(1)), int(match.group(2)), match.group(3)) if match else (0, 0, "")
                    episodes[link["id"]] = (key, dict(item, id=link["id"], type="video"))
        for _key, item in sorted(episodes.values(), key=lambda row: row[0]):
            self._addItem(cItem, item)

    def _listPaged(self, cItem, data, items, perPage):
        page = self._page(cItem)
        for item in items:
            self._addItem(cItem, item)
        try:
            total = int((data.get("meta") or {}).get("total") or 0)
        except (TypeError, ValueError):
            total = 0
        lastPage = (total + perPage - 1) // perPage
        if not self.currList and page == 1:
            SetIPTVPlayerLastHostError(_("No matching entries found.") if cItem.get("search_pattern") else _("Content not available"))
        addPagingItems(self, cItem, page, bool(items) and page < lastPage, lastPage)

    @staticmethod
    def _page(cItem):
        try:
            return max(1, int(cItem.get("page", 1) or 1))
        except (TypeError, ValueError):
            return 1

    def listCollection(self, cItem):
        printDBG("Redbull.listCollection [%s]" % cItem.get("collection", ""))
        data = self._api("collections/%s?limit=%d&offset=%d" % (urllib_quote(cItem["collection"], safe=":"), self.COLLECTION_PER_PAGE, (self._page(cItem) - 1) * self.COLLECTION_PER_PAGE))
        self._listPaged(cItem, data, data.get("items") or [], self.COLLECTION_PER_PAGE)

    ###################################################
    # search
    ###################################################
    @staticmethod
    def _searchGroup(data, label):
        for group in data.get("collections") or []:
            if group.get("label") == label:
                return group
        return {}

    def _search(self, cItem):
        return self._api("search?q=%s&limit=%d&offset=%d" % (urllib_quote_plus(cItem["search_pattern"]), self.PER_PAGE, (self._page(cItem) - 1) * self.PER_PAGE))

    def listSearchResult(self, cItem, searchPattern, searchType):
        printDBG("Redbull.listSearchResult [%s]" % searchPattern)
        cItem = dict(cItem)
        cItem.update({"category": "list_search", "search_pattern": searchPattern, "page": 1})
        data = self._search(cItem)
        for title, label in ((_("Videos"), "Videos"), (_("Films"), "Films"), (_("Shows"), "Shows"), (_("Events"), "Events")):
            group = self._searchGroup(data, label)
            if group.get("items"):
                params = stripPagerKeys(dict(cItem))
                params.update({"good_for_fav": False, "title": "%s (%s)" % (title, (group.get("meta") or {}).get("total", len(group["items"]))), "group": label, "url": ""})
                self.addDir(params)
        if not self.currList:
            SetIPTVPlayerLastHostError(_("No matching entries found."))

    def listSearch(self, cItem):
        group = self._searchGroup(self._search(cItem), cItem.get("group", ""))
        self._listPaged(cItem, group, group.get("items") or [], self.PER_PAGE)

    ###################################################
    # links / INFO
    ###################################################
    def getLinksForVideo(self, cItem):
        printDBG("Redbull.getLinksForVideo [%s]" % cItem.get("rb_id", ""))
        if not cItem.get("rb_id"):
            return []
        url = strwithmeta(self.STREAM_URL % urllib_quote(cItem["rb_id"], safe=":"), {"User-Agent": self.HEADER["User-Agent"], "Referer": self.MAIN_URL, "Origin": self.MAIN_URL[:-1]})
        urltab = []
        for item in getDirectM3U8Playlist(url, checkExt=False, checkContent=True, sortWithMaxBitrate=99999999):
            urltab.append({"name": item["name"], "url": item["url"], "need_resolve": 0})
        if not urltab:
            SetIPTVPlayerLastHostError(_("No streams are available for this title yet."))
            return []
        return applySidecarToLinks(urltab, buildSidecarFromItem(cItem, IsSidecarEnabled(), self.cleanHtmlStr(cItem.get("desc", ""))))

    def getArticleContent(self, cItem):
        return [{"title": cItem.get("title", ""), "text": cItem.get("desc", ""), "images": [{"title": "", "url": cItem.get("icon", "") or self.DEFAULT_ICON_URL}], "other_info": {}}]

    def handleService(self, index, refresh=0, searchPattern="", searchType=""):
        CBaseHostClass.handleService(self, index, refresh, searchPattern, searchType)
        if isJumpItem(self.currItem):
            self.currItem = jumpTarget(self, self.currItem)
        name = self.currItem.get("name", "")
        category = self.currItem.get("category", "")
        printDBG("Redbull.handleService name[%s], category[%s]" % (name, category))
        self.currList = []
        if name is None:
            self.listsTab(self.MENU, {"name": "category"})
        elif category == "list_product":
            self.listProduct(self.currItem)
        elif category == "list_collection":
            self.listCollection(self.currItem)
        elif category == "list_search":
            self.listSearch(self.currItem)
        elif category in ["search", "search_next_page"]:
            cItem = dict(self.currItem)
            cItem.update({"search_item": False, "name": "category"})
            self.listSearchResult(cItem, searchPattern, searchType)
        elif category == "search_history":
            self.listsHistory({"name": "history", "category": "search"}, "desc")
        else:
            printExc()
        CBaseHostClass.endHandleService(self, index, refresh)


class IPTVHost(GenericFolderWatchedHostMixin, CHostBase):
    def __init__(self):
        CHostBase.__init__(self, Redbull(), True, [])
        self.cachedRet = None
        self.refreshAfterWatchedFlagChange = False
        self.watchedHelper = IPTVWatchedHelper("redbull")

    def withArticleContent(self, cItem):
        return cItem.get("type") == "video"
