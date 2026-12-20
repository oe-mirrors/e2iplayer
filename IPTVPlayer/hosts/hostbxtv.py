# -*- coding: utf-8 -*-
LAST_MODIFIED = "20.12.2026"
# BX-TV (bx-tv.com): free live TV channels from all over the world (FAST / public streams) - all channels,
# categories, countries, languages and search, 18 channels a page; every channel page carries its stream address
import re

from Plugins.Extensions.IPTVPlayer.components.ihost import CBaseHostClass, CHostBase
from Plugins.Extensions.IPTVPlayer.components.iptvconfigmenu import IsSidecarEnabled
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _, SetIPTVPlayerLastHostError
from Plugins.Extensions.IPTVPlayer.libs.e2ijson import loads as json_loads
from Plugins.Extensions.IPTVPlayer.libs.urlmetahelper import buildSidecarFromItem, applySidecarToLinks, sidecarFromUrlMeta, decorateResolvedLinkItems
from Plugins.Extensions.IPTVPlayer.libs.urlparserhelper import getDirectM3U8Playlist, getMPDLinksWithMeta
from Plugins.Extensions.IPTVPlayer.p2p3.UrlLib import urllib_quote_plus
from Plugins.Extensions.IPTVPlayer.tools.iptvpaging import addPagingItems, isJumpItem, jumpTarget
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc, E2ColoR
from Plugins.Extensions.IPTVPlayer.tools.iptvtypes import strwithmeta


def GetConfigList():
    return []


def gettytul():
    return "https://bx-tv.com/"


# filters of the channel list, in the order the site builds its links (kept as bx_<name> in the items:
# "category" is the item field of the host lists)
FILTERS = ("category", "country", "language", "q")
ENTITIES = (("&quot;", '"'), ("&#039;", "'"), ("&#39;", "'"), ("&lt;", "<"), ("&gt;", ">"), ("&amp;", "&"))


def _unescape(text):
    for entity, char in ENTITIES:
        text = text.replace(entity, char)
    return text


class BXTV(CBaseHostClass):

    def __init__(self):
        CBaseHostClass.__init__(self, {"history": "bxtv", "cookie": "bxtv.cookie"})
        self.MAIN_URL = gettytul()
        self.HEADER = self.cm.getDefaultHeader(browser="chrome")
        self.defaultParams = {"header": self.HEADER, "use_cookie": True, "load_cookie": True, "save_cookie": True, "cookiefile": self.COOKIE_FILE}
        self.filterCache = {}

    ###################################################
    # helpers
    ###################################################
    def _page(self, url):
        sts, data = self.cm.getPage(url, self.defaultParams)
        if not sts or not data:
            SetIPTVPlayerLastHostError(_("The site did not answer with data (HTTP %s). It may be down or have moved.") % (self.cm.meta.get("status_code", 0) or _("no answer")))
            return ""
        return data

    def _listUrl(self, cItem, page):
        query = ["%s=%s" % (key, urllib_quote_plus(cItem["bx_" + key])) for key in FILTERS if cItem.get("bx_" + key)]
        if page > 1:
            query.append("page=%d" % page)
        return self.MAIN_URL + ("?" + "&".join(query) if query else "")

    def _filters(self):
        # the three select boxes of the start page: category, country, language (value, name)
        # (a start page without data is not cached: the next list asks again)
        data = "" if self.filterCache else self._page(self.MAIN_URL)
        if data:
            for name in ("category", "country", "language"):
                box = re.search(r'<select[^>]*name="%s".*?</select>' % name, data, re.S)
                options = re.findall(r'<option value="([^"]+)"[^>]*>([^<]+)', box.group(0)) if box else []
                self.filterCache[name] = [(value, self.cleanHtmlStr(title)) for value, title in options]
        return self.filterCache

    def _country(self, code):
        for value, title in self.filterCache.get("country", []):
            if value == code:
                return title
        return code.upper()

    ###################################################
    # lists
    ###################################################
    def listMainMenu(self, cItem):
        # good_for_fav only on the lists: the search rows carry a function as desc (no favourite)
        tab = [{"category": "bx_list", "title": _("Channels"), "good_for_fav": True},
               {"category": "bx_filter", "title": _("Categories"), "filter": "category", "good_for_fav": True},
               {"category": "bx_filter", "title": _("Countries"), "filter": "country", "good_for_fav": True},
               {"category": "bx_filter", "title": _("Language"), "filter": "language", "good_for_fav": True}] + self.searchItems()
        self.listsTab(tab, {"name": "category"})

    def listFilter(self, cItem):
        key = cItem["filter"]
        for value, title in self._filters().get(key, []):
            self.addDir({"name": "category", "category": "bx_list", "title": title, "bx_" + key: value, "good_for_fav": True})

    def listChannels(self, cItem):
        page = int(cItem.get("page", 1) or 1)
        data = self._page(self._listUrl(cItem, page))
        if not data:
            return
        self._filters()  # the country names
        # the channel grid: cards with an <h3> name (the start page adds rows of featured channels with <h4>);
        # every card starts with the favourite button that carries the channel as JSON
        for card in data.split("data-channel='")[1:]:
            end = card.find("'")
            if end < 0 or "<h3" not in card:
                continue
            try:
                channel = json_loads(_unescape(card[:end]))
            except Exception:
                printExc()
                continue
            if not isinstance(channel, dict) or not channel.get("slug") or not channel.get("name"):
                continue
            row = {"name": "category", "category": "bx_channel", "good_for_fav": True, "live": True, "title": self.cleanHtmlStr(channel["name"]),
                   "url": self.getFullUrl("watch/" + channel["slug"]), "icon": channel.get("logo") or self.DEFAULT_ICON_URL,
                   "country": self._country(channel.get("country") or "") if channel.get("country") else "",
                   "genre": (channel.get("category") or "").capitalize()}
            row["desc"] = " | ".join("%s%s:%s %s" % (E2ColoR("yellow"), label, E2ColoR("white"), value) for label, value in self._info(row))
            self.addVideo(row)
        pages = [int(x) for x in re.findall(r'href="[^"]*[?&]page=(\d+)', data)]
        lastPage = max(pages + [page])
        # the list url is built from the item (_listUrl), the template only enables the Jump row
        pageUrlTpl = self._listUrl(cItem, 1)
        pageUrlTpl += ("&" if "?" in pageUrlTpl else "?") + "page={page}"
        addPagingItems(self, dict(cItem, category="bx_list"), page, page < lastPage, lastPage, pageUrlTpl)

    def listSearchResult(self, cItem, searchPattern, searchType):
        self.listChannels(dict(cItem, category="bx_list", bx_q=searchPattern, page=1))

    def _info(self, row):
        return [(label, row.get(key, "")) for label, key in ((_("Country"), "country"), (_("Category"), "genre")) if row.get(key)]

    ###################################################
    # links
    ###################################################
    def getLinksForVideo(self, cItem):
        printDBG("BXTV.getLinksForVideo [%s]" % cItem.get("url", ""))
        if not cItem.get("url"):
            return []
        urltab = [{"name": cItem.get("title", "") or "BX-TV", "url": strwithmeta(cItem["url"], {}), "need_resolve": 1}]
        return applySidecarToLinks(urltab, buildSidecarFromItem(cItem, IsSidecarEnabled(), ""))

    def getVideoLinks(self, videoUrl):
        printDBG("BXTV.getVideoLinks [%s]" % videoUrl)
        if not self.cm.isValidUrl(videoUrl):
            return []
        sidecar = sidecarFromUrlMeta(videoUrl, IsSidecarEnabled())
        data = self._page(str(videoUrl))
        if not data:
            return []  # _page set the error
        stream = self.cm.ph.getSearchGroups(data, r'''originalStream\s*=\s*["']([^"']+)''')[0].replace("\\/", "/")
        if not self.cm.isValidUrl(stream):
            SetIPTVPlayerLastHostError(_("No stream available"))
            return []
        if self.cm.ph.getSearchGroups(data, r'''isEmbed\s*=\s*(\w+)''')[0] == "true":
            # a player page of another site (YouTube, a hoster): the urlparser
            links = self.up.getVideoLinkExt(strwithmeta(stream, {"Referer": self.MAIN_URL}))
        else:
            # the site's player: HLS and DASH, any other address (a TS server, an mp4) in the video element itself
            path = stream.split("?")[0]
            meta = {"User-Agent": self.HEADER["User-Agent"], "Referer": self.MAIN_URL, "iptv_livestream": not path.endswith(".mp4")}
            if ".mpd" in path:
                links = getMPDLinksWithMeta(strwithmeta(stream, meta), checkExt=False, sortWithMaxBandwidth=99999999)
            elif ".m3u8" in path:
                meta["iptv_proto"] = "m3u8"
                # a playlist without variants (or one the check could not read): the address itself
                links = getDirectM3U8Playlist(strwithmeta(stream, meta), checkExt=False, checkContent=True, sortWithMaxBitrate=99999999) or \
                    [{"name": "HLS", "url": strwithmeta(stream, meta)}]
            else:
                links = [{"name": "direct", "url": strwithmeta(stream, meta)}]
        return decorateResolvedLinkItems(links, sidecar)

    ###################################################
    # INFO
    ###################################################
    def getArticleContent(self, cItem):
        lines = [cItem.get("title", "")] + ["%s: %s" % row for row in self._info(cItem)]
        icon = cItem.get("icon", "")
        return [{"title": cItem.get("title", ""), "text": "[/br]".join(lines), "images": [{"title": "", "url": icon}] if icon else [], "other_info": {}}]

    ###################################################
    # service
    ###################################################
    def handleService(self, index, refresh=0, searchPattern="", searchType=""):
        CBaseHostClass.handleService(self, index, refresh, searchPattern, searchType)
        if isJumpItem(self.currItem):
            self.currItem = jumpTarget(self, self.currItem)
        name = self.currItem.get("name", "")
        category = self.currItem.get("category", "")
        printDBG("BXTV.handleService name[%s] category[%s]" % (name, category))
        self.currList = []
        if name is None:
            self.listMainMenu({"name": "category"})
        elif category == "bx_filter":
            self.listFilter(self.currItem)
        elif category == "bx_list":
            self.listChannels(self.currItem)
        elif category in ("search", "search_next_page"):
            cItem = dict(self.currItem)
            cItem.update({"search_item": False, "name": "category"})
            self.listSearchResult(cItem, searchPattern, searchType)
        elif category == "search_history":
            self.listsHistory({"name": "history", "category": "search"}, "desc", _("Type: "))
        else:
            printExc()
        CBaseHostClass.endHandleService(self, index, refresh)


class IPTVHost(CHostBase):

    def __init__(self):
        CHostBase.__init__(self, BXTV(), True, [])

    def withArticleContent(self, cItem):
        return cItem.get("category", "") == "bx_channel"
