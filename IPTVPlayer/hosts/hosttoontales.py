# -*- coding: utf-8 -*-
LAST_MODIFIED = "28.12.2026"
# 28.12.2026 - new host for toontales.net (classic cartoon shorts, English): lists by series and character, the
#   page of a cartoon holds a direct MP4. The site has no search on the server: the video sitemap is searched
import re

from Plugins.Extensions.IPTVPlayer.components.ihost import CBaseHostClass, CHostBase
from Plugins.Extensions.IPTVPlayer.components.iptvconfigmenu import GetLocalPageSize, IsSidecarEnabled
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import SetIPTVPlayerLastHostError
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _
from Plugins.Extensions.IPTVPlayer.libs.e2ijson import loads as json_loads
from Plugins.Extensions.IPTVPlayer.libs.urlmetahelper import applySidecarToLinks, buildSidecarFromItem
from Plugins.Extensions.IPTVPlayer.tools.iptvpaging import addPagingItems, isJumpItem, jumpTarget, stripPagerKeys
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc
from Plugins.Extensions.IPTVPlayer.tools.iptvtypes import strwithmeta
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedfoldermixin import GenericFolderWatchedHostMixin, GenericFolderWatchedScraperMixin
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedhelper import IPTVWatchedHelper


def GetConfigList():
    return []


def gettytul():
    return "https://www.toontales.net/"


class ToonTales(GenericFolderWatchedScraperMixin, CBaseHostClass):
    SEARCH_PER_PAGE = 50
    SERIES_PATH = "series/"
    CHARACTERS_PATH = "characters/"
    FAV_FIELDS = ("name", "category", "type", "url", "title", "icon", "desc", "s_title")

    def __init__(self):
        CBaseHostClass.__init__(self, {"history": "toontales", "cookie": "toontales.cookie"})
        self.MAIN_URL = gettytul()
        self.HEADER = self.cm.getDefaultHeader(browser="chrome")
        self.HEADER["Referer"] = self.MAIN_URL
        self.defaultParams = {"header": self.HEADER}
        self.sitemap = []
        self.MENU = [{"category": "list_groups", "title": _("All series"), "url": self.MAIN_URL + self.SERIES_PATH},
                     {"category": "list_groups", "title": "Characters", "url": self.MAIN_URL + self.CHARACTERS_PATH},
                     {"category": "list_items", "title": _("All"), "url": self.MAIN_URL, "good_for_fav": True}] + self.searchItems()
        self.watchedHelper = IPTVWatchedHelper("toontales")
        self.wfInitFolderCache()

    ###################################################
    # watched flag / favourites
    ###################################################
    def _getWatchedKeyForItem(self, cItem):
        try:
            if not isinstance(cItem, dict):
                return ""
            url = str(cItem.get("url", "") or "").strip()
            if not url:
                return ""
            if cItem.get("type") == "video":
                return "video:%s" % url
            if cItem.get("category") == "list_items" and url != self.MAIN_URL:
                return "folder:%s" % url
        except Exception:
            printExc()
        return ""

    def getFavouriteData(self, cItem):
        return self.getFavouriteFieldsData(cItem)

    ###################################################
    # lists
    ###################################################
    def _groups(self, url):
        # the cards of /series/ and the chips of /characters/: [(url, title, icon, desc)]
        sts, data = self.getPage(url)
        if not sts:
            return []
        groups = []
        for href, block in re.findall(r'<a class="scard" href="([^"]+)">(.*?)</a>', data, re.S):
            title = self.cleanHtmlStr(self.cm.ph.getSearchGroups(block, r"<h2>(.*?)</h2>")[0])
            count = self.cleanHtmlStr(self.cm.ph.getSearchGroups(block, r'<span class="n">(.*?)</span>')[0])
            text = self.cleanHtmlStr(self.cm.ph.getSearchGroups(block, r'<span class="t">(.*?)</span>')[0])
            groups.append((self.getFullUrl(href), title, self._icon(block), "[/br]".join([x for x in (count, text) if x])))
        for section in re.findall(r'<section class="cgroup">(.*?)</section>', data, re.S):
            series = self.cleanHtmlStr(self.cm.ph.getSearchGroups(section, r"<h2>([^<]+)")[0])
            for href, name, count in re.findall(r'<a href="([^"]+)">([^<]+)<i>(\d+)</i>', section):
                groups.append((self.getFullUrl(href), self.cleanHtmlStr(name), "", "%s[/br]%s cartoons" % (series, count)))
        return [group for group in groups if group[1]]

    def _addGroup(self, group):
        url, title, icon, desc = group
        self.addDir({"name": "category", "category": "list_items", "good_for_fav": True, "title": title, "s_title": title, "url": url, "icon": icon, "desc": desc})

    def listGroups(self, cItem):
        printDBG("ToonTales.listGroups [%s]" % cItem.get("url", ""))
        for group in self._groups(cItem["url"]):
            self._addGroup(group)

    def _icon(self, block):
        icon = self.cm.ph.getSearchGroups(block, r'<img[^>]+?src="([^"]+)"')[0]
        return self.getFullIconUrl(icon.replace("-240.jpg", "-480.jpg")) if icon else ""

    def _pageNumber(self, cItem):
        try:
            return max(1, int(cItem.get("page", 1) or 1))
        except (TypeError, ValueError):
            return 1

    def _addCartoon(self, cItem, url, title, icon, desc):
        params = stripPagerKeys(dict(cItem))
        params.update({"good_for_fav": True, "category": "video", "title": title, "url": url, "icon": icon, "desc": desc})
        self.addVideo(params)

    def listItems(self, cItem):
        printDBG("ToonTales.listItems [%s]" % cItem)
        page = self._pageNumber(cItem)
        # the list's own url; the pager rows carry the one of their page
        base = re.sub(r"page/\d+/$", "", cItem["url"])
        sts, data = self.getPage(base if page == 1 else "%spage/%d/" % (base, page))
        if not sts:
            return
        seen = set()
        for href, block in re.findall(r'<a class="c" href="([^"]+)">(.*?)</a>', data, re.S):
            title = self.cleanHtmlStr(self.cm.ph.getSearchGroups(block, r"<b>(.*?)</b>")[0])
            if not title or href in seen:
                continue
            seen.add(href)
            self._addCartoon(cItem, self.getFullUrl(href), title, self._icon(block), self.cleanHtmlStr(self.cm.ph.getSearchGroups(block, r"<i>(.*?)</i>")[0]))
        path = re.escape(re.sub(r"^https?://[^/]+", "", base))
        pages = [int(number) for number in re.findall(r'href="%spage/(\d+)/"' % path, data)]
        # the start page only links page 2
        lastPage = max(pages + [page]) if len(set(pages)) > 1 or page > 1 else 0
        addPagingItems(self, cItem, page, bool(seen) and page + 1 in pages, lastPage, base + "page/{page}/")

    ###################################################
    # search
    ###################################################
    def _sitemap(self):
        # [(url, title)] of all cartoons, the title from the address
        if not self.sitemap:
            sts, data = self.getPage(self.MAIN_URL + "video-sitemap.xml")
            if sts:
                for url, slug in re.findall(r"<loc>(https?://[^<]+?/([^/<]+)/)</loc>", data):
                    self.sitemap.append((url, slug.replace("-", " ").title()))
        return self.sitemap

    @staticmethod
    def _words(text):
        return re.sub(r"[^a-z0-9]+", " ", text.lower().replace("'", "")).split()

    def listSearchResult(self, cItem, searchPattern, searchType):
        printDBG("ToonTales.listSearchResult [%s]" % searchPattern)
        cItem = dict(cItem)
        cItem.update({"category": "list_search", "search_pattern": searchPattern, "page": 1})
        self.listSearch(cItem)

    def listSearch(self, cItem):
        words = self._words(cItem.get("search_pattern", ""))
        page = self._pageNumber(cItem)
        if words and page == 1:
            # series and characters whose name matches come first
            for path in (self.SERIES_PATH, self.CHARACTERS_PATH):
                for group in self._groups(self.MAIN_URL + path):
                    if all(word in " ".join(self._words(group[1])) for word in words):
                        self._addGroup(group)
        found = [row for row in self._sitemap() if all(word in row[1].lower() for word in words)] if words else []
        try:
            size = max(1, int(GetLocalPageSize(self.SEARCH_PER_PAGE)))
        except Exception:
            size = self.SEARCH_PER_PAGE
        lastPage = (len(found) + size - 1) // size
        params = dict(cItem)
        params.pop("search_pattern", None)
        for url, title in found[(page - 1) * size:page * size]:
            self._addCartoon(params, url, title, "", "")
        if not self.currList:
            SetIPTVPlayerLastHostError(_("No matching entries found."))
        addPagingItems(self, cItem, page, page < lastPage, lastPage)

    ###################################################
    # links / INFO
    ###################################################
    def _videoObject(self, data):
        for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', data, re.S):
            try:
                obj = json_loads(block)
                if isinstance(obj, dict) and obj.get("@type") == "VideoObject":
                    return obj
            except Exception:
                printExc()
        return {}

    def getLinksForVideo(self, cItem):
        printDBG("ToonTales.getLinksForVideo [%s]" % cItem.get("url", ""))
        sts, data = self.getPage(cItem.get("url", ""))
        if not sts:
            return []
        info = self._videoObject(data)
        url = self.cm.ph.getSearchGroups(data, r'<video[^>]+?\ssrc="([^"]+)"')[0] or info.get("contentUrl", "")
        url = self.getFullUrl(url.replace("&amp;", "&")) if url else ""
        if not self.cm.isValidUrl(url):
            SetIPTVPlayerLastHostError(_("Content not available"))
            return []
        urltab = [{"name": "MP4", "url": strwithmeta(url, {"Referer": cItem["url"], "User-Agent": self.HEADER["User-Agent"]}), "need_resolve": 0}]
        if not cItem.get("icon"):
            # a search row has no picture
            cItem = dict(cItem, icon=info.get("thumbnailUrl", "") or "")
        return applySidecarToLinks(urltab, buildSidecarFromItem(cItem, IsSidecarEnabled(), self.cleanHtmlStr(info.get("description", "") or "") or cItem.get("desc", "")))

    def getArticleContent(self, cItem):
        printDBG("ToonTales.getArticleContent [%s]" % cItem.get("url", ""))
        sts, data = self.getPage(cItem.get("url", ""))
        info = self._videoObject(data) if sts else {}
        otherInfo = {}
        length = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", info.get("duration", "") or "")
        if length:
            hours, minutes, seconds = [int(x or 0) for x in length.groups()]
            otherInfo["duration"] = "%d:%02d" % (hours * 60 + minutes, seconds)
        icon = info.get("thumbnailUrl", "") or cItem.get("icon", "") or self.DEFAULT_ICON_URL
        return [{"title": self.cleanHtmlStr(info.get("name", "") or cItem.get("title", "")), "text": self.cleanHtmlStr(info.get("description", "") or "") or cItem.get("desc", ""),
                 "images": [{"title": "", "url": icon}], "other_info": otherInfo}]

    def handleService(self, index, refresh=0, searchPattern="", searchType=""):
        CBaseHostClass.handleService(self, index, refresh, searchPattern, searchType)
        if isJumpItem(self.currItem):
            self.currItem = jumpTarget(self, self.currItem)
        name = self.currItem.get("name", "")
        category = self.currItem.get("category", "")
        printDBG("ToonTales.handleService name[%s], category[%s]" % (name, category))
        self.currList = []
        if name is None:
            self.listsTab(self.MENU, {"name": "category"})
        elif category == "list_groups":
            self.listGroups(self.currItem)
        elif category == "list_items":
            self.listItems(self.currItem)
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
        CHostBase.__init__(self, ToonTales(), True, [])
        self.cachedRet = None
        self.refreshAfterWatchedFlagChange = False
        self.watchedHelper = IPTVWatchedHelper("toontales")

    def withArticleContent(self, cItem):
        return cItem.get("type") == "video"
