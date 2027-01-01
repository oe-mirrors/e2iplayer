# -*- coding: utf-8 -*-
LAST_MODIFIED = "01.01.2027"
# vipserije.com: movies and series with Serbian / Croatian / Bosnian subtitles (WordPress DooPlay)
import re

from Plugins.Extensions.IPTVPlayer.components.ihost import CBaseHostClass, CHostBase
from Plugins.Extensions.IPTVPlayer.components.iptvconfigmenu import IsMediaNamingNormalized, IsSidecarEnabled
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import SetIPTVPlayerLastHostError
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _
from Plugins.Extensions.IPTVPlayer.libs.moviemeta import getMeta
from Plugins.Extensions.IPTVPlayer.libs.urlmetahelper import applySidecarToLinks, buildSidecarFromItem, decorateResolvedLinkItems, sidecarFromUrlMeta, sidecarMetaQuery
from Plugins.Extensions.IPTVPlayer.p2p3.UrlLib import urllib_quote_plus
from Plugins.Extensions.IPTVPlayer.tools.iptvnaming import formatSxxExx
from Plugins.Extensions.IPTVPlayer.tools.iptvpaging import addPagingItems, isJumpItem, jumpTarget, stripPagerKeys
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc
from Plugins.Extensions.IPTVPlayer.tools.iptvtypes import strwithmeta
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedfoldermixin import GenericFolderWatchedHostMixin, GenericFolderWatchedScraperMixin
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedhelper import IPTVWatchedHelper


def GetConfigList():
    return []


def gettytul():
    return "https://vipserije.com/"


PAGING_KEYS = ("base_url", "page_tpl")
VIDEO_PATHS = ("/filmovi-online/", "/epizode/")
# the site's own redirect page of its second player: /vidsrc_player.php?imdb=tt... -> vidsrc
BACKUP_PLAYER = "/vidsrc_player.php"


class VipSerije(GenericFolderWatchedScraperMixin, CBaseHostClass):

    FAV_FIELDS = ("name", "category", "type", "url", "title", "icon", "s_title", "s_season", "s_episode",
                  "meta_type", "meta_title", "meta_year")

    def __init__(self):
        CBaseHostClass.__init__(self, {"history": "vipserije", "cookie": "vipserije.cookie"})
        self.MAIN_URL = gettytul()
        self.HEADER = self.cm.getDefaultHeader(browser="chrome")
        self.defaultParams = {"header": self.HEADER, "use_cookie": True, "load_cookie": True, "save_cookie": True, "cookiefile": self.COOKIE_FILE}
        self.MENU = [
            {"category": "list_items", "title": _("Movies"), "url": self.getFullUrl("filmovi-online/")},
            {"category": "list_items", "title": _("Series"), "url": self.getFullUrl("serije/")},
            {"category": "list_items", "title": _("New episodes"), "url": self.getFullUrl("epizode/")},
            {"category": "list_items", "title": _("Most viewed"), "url": self.getFullUrl("najgledaniji-filmovi-i-serije/")},
            {"category": "vs_genres", "title": _("Genres"), "url": self.getFullUrl("filmovi-online/")},
            {"category": "vs_years", "title": _("Year"), "url": self.getFullUrl("filmovi-online/")},
        ] + self.searchItems()
        self.watchedHelper = IPTVWatchedHelper("vipserije")
        self.wfInitFolderCache()

    ###################################################
    # helpers
    ###################################################
    def getPage(self, url, addParams=None, post_data=None):
        params = dict(self.defaultParams)
        if addParams:
            params.update(addParams)
        return self.cm.getPage(url, params, post_data)

    def _path(self, url):
        return re.sub(r"^https?://[^/]+", "", url or "").split("#")[0].split("?")[0].rstrip("/").lower()

    def _group(self, data, pattern):
        return self.cleanHtmlStr(self.cm.ph.getSearchGroups(data, pattern)[0])

    def _episodeTitle(self, show, season, episode, name):
        if IsMediaNamingNormalized() and show:
            return "%s - %s" % (show, formatSxxExx(season, episode))
        return " - ".join(x for x in (show, "S%d E%d" % (season, episode), name) if x)

    def getFavouriteData(self, cItem):
        if cItem.get("category") in ("vs_video", "vs_series", "vs_season"):
            return self.getFavouriteFieldsData(cItem)
        return CBaseHostClass.getFavouriteData(self, cItem)

    def _getWatchedKeyForItem(self, cItem):
        try:
            if not isinstance(cItem, dict):
                return ""
            category = cItem.get("category", "")
            prefix = {"vs_video": "video", "vs_series": "series", "vs_season": "season"}.get(category, "")
            path = self._path(cItem.get("url", "")) if prefix else ""
            if path and category == "vs_season":
                path = "%s#s%s" % (path, cItem.get("s_season", ""))
            return "%s:%s" % (prefix, path) if path else ""
        except Exception:
            printExc()
        return ""

    ###################################################
    # lists
    ###################################################
    def _listLinks(self, cItem, pattern):
        # genres and years: links of the menu / the sidebar
        sts, data = self.getPage(cItem["url"])
        if not sts:
            return
        seen = set()
        for url, label in re.findall(pattern, data):
            if url in seen:
                continue
            seen.add(url)
            params = stripPagerKeys(dict(cItem), PAGING_KEYS)
            params.update({"good_for_fav": True, "category": "list_items", "title": self.cleanHtmlStr(label), "url": url})
            self.addDir(params)

    def listGenres(self, cItem):
        self._listLinks(cItem, r'<a href="(https?://[^"]+/zanr/[^"]+)"[^>]*>([^<]+)</a>')

    def listYears(self, cItem):
        self._listLinks(cItem, r'<a href="(https?://[^"]+/godina/[^"]+)"[^>]*>\s*(\d{4})\s*</a>')

    def _addTitle(self, cItem, url, title, year, icon, fields):
        params = stripPagerKeys(dict(cItem), PAGING_KEYS)
        # "Revenge aka Zemsta": only the first name is known to the movie databases
        params.update({"name": "category", "good_for_fav": True, "url": url, "icon": self.getFullIconUrl(icon), "meta_title": title.split(" aka ")[0], "meta_year": year,
                       "desc": " | ".join("%s: %s" % (label, value) for label, value in fields if value)})
        if "/serije/" in url:
            params.update({"category": "vs_series", "title": title, "s_title": title, "meta_type": "tv"})
            self.addDir(params)
        else:
            params.update({"category": "vs_video", "title": "%s (%s)" % (title, year) if year and IsMediaNamingNormalized() else title, "meta_type": "movie"})
            self.addVideo(params)

    def _addEpisodeCard(self, cItem, item, url, name, icon):
        show = self._group(item, r'<span class="serie">([^<]+)<')
        numbers = re.search(r"<span>\s*S(\d+)\s*E(\d+)\s*</span>", item)
        params = stripPagerKeys(dict(cItem), PAGING_KEYS)
        params.update({"name": "category", "good_for_fav": True, "category": "vs_video", "url": url, "icon": self.getFullIconUrl(icon), "desc": name, "s_title": show,
                       "meta_type": "tv", "meta_title": show})
        if numbers:
            season, episode = int(numbers.group(1)), int(numbers.group(2))
            params.update({"title": self._episodeTitle(show, season, episode, name), "s_season": season, "s_episode": episode})
        else:
            params["title"] = " - ".join(x for x in (show, name) if x)
        self.addVideo(params)

    def _addCard(self, cItem, item):
        # a tile of the movie / series / episode lists or a row of the search result
        url, title = self.cm.ph.getSearchGroups(item, r'(?s)<(?:h3|div class="title")>\s*<a href="([^"]+)"[^>]*>(.*?)</a>', 2)
        title = self.cleanHtmlStr(title)
        if not title or not any(x in url for x in VIDEO_PATHS + ("/serije/",)):
            return False
        icon = self.cm.ph.getSearchGroups(item, r'<img[^>]+src="([^"]+)"')[0].replace("/t/p/w92/", "/t/p/w185/")
        if "/epizode/" in url:
            self._addEpisodeCard(cItem, item, url, title, icon)
            return True
        year = self._group(item, r'<span(?: class="year")?>\s*((?:19|20)\d{2})\s*</span>')
        genres = self.cm.ph.getDataBeetwenMarkers(item, '<div class="genres">', "</div>", False)[1]
        self._addTitle(cItem, url, title, year, icon, (
            (_("Year"), year),
            (_("Rating"), self._group(item, r">\s*IMDb:?\s*([\d.]+)\s*<")),
            (_("Duration"), self._group(item, r"<span>\s*(\d+ min)\s*</span>")),
            (_("Genres"), ", ".join(self.cleanHtmlStr(x) for x in re.findall(r'rel="tag">([^<]+)<', genres)))))
        return True

    def listItems(self, cItem):
        page = max(1, int(cItem.get("page", 1) or 1))
        baseUrl = cItem.get("base_url") or cItem["url"]
        tpl = cItem.get("page_tpl") or baseUrl.rstrip("/") + "/page/{page}/"
        url = tpl.replace("{page}", str(page)) if page > 1 else baseUrl
        printDBG("VipSerije.listItems [%s]" % url)
        sts, data = self.getPage(url)
        if not sts:
            return
        # the movie page repeats its "popular" row above the list on every page
        content = data[max(0, data.find('id="archive-content"')):]
        found = False
        for item in self.cm.ph.getAllItemsBeetwenMarkers(content, "<article", "</article>"):
            found = self._addCard(cItem, item) or found
        lastPage = int(self.cm.ph.getSearchGroups(data, r"<span>Page \d+ of (\d+)</span>")[0] or 0)
        listItem = dict(cItem)
        listItem.update({"category": "list_items", "base_url": baseUrl, "url": baseUrl, "page_tpl": tpl})
        addPagingItems(self, listItem, page, found and lastPage > page, lastPage, tpl)

    def listSearchResult(self, cItem, searchPattern, searchType):
        pattern = (searchPattern or "").strip()
        printDBG("VipSerije.listSearchResult [%s]" % pattern)
        if not pattern:
            return
        query = "?s=" + urllib_quote_plus(pattern)
        params = dict(cItem)
        params.update({"name": "category", "category": "list_items", "page": 1, "url": self.getFullUrl(query), "page_tpl": self.getFullUrl("page/{page}/" + query)})
        self.listItems(params)
        if not self.currList:
            SetIPTVPlayerLastHostError(_("No results found for: %s") % pattern)

    ###################################################
    # series -> seasons -> episodes
    ###################################################
    def _seasons(self, data):
        # {season: [(episode, url, name, date)]}
        seasons = {}
        for item in self.cm.ph.getAllItemsBeetwenMarkers(data, "<div class='numerando'>", "</li>"):
            numbers = re.search(r">\s*(\d+)\s*-\s*(\d+)\s*<", item)
            url, name = self.cm.ph.getSearchGroups(item, r"(?s)<a href='([^']+)'[^>]*>(.*?)</a>", 2)
            if numbers and url:
                row = (int(numbers.group(2)), url, self.cleanHtmlStr(name), self._group(item, r"<span class='date'>([^<]+)<"))
                seasons.setdefault(int(numbers.group(1)), []).append(row)
        return seasons

    def listSeries(self, cItem):
        printDBG("VipSerije.listSeries [%s]" % cItem.get("url", ""))
        sts, data = self.getPage(cItem["url"])
        if not sts:
            return
        seasons = self._seasons(data)
        if not seasons:
            SetIPTVPlayerLastHostError(_("No episodes found."))
            return
        if len(seasons) == 1:
            season = list(seasons)[0]
            self.listEpisodes(dict(cItem, s_season=season), seasons[season])
            return
        show = cItem.get("s_title", "") or cItem.get("title", "")
        for season in sorted(seasons):
            params = stripPagerKeys(dict(cItem), PAGING_KEYS)
            params.update({"good_for_fav": True, "category": "vs_season", "title": "%s - %s %d" % (show, _("Season"), season), "s_title": show, "s_season": season,
                           "desc": "%s: %d" % (_("Episodes"), len(seasons[season]))})
            self.addDir(params)

    def listEpisodes(self, cItem, episodes=None):
        printDBG("VipSerije.listEpisodes [%s]" % cItem.get("url", ""))
        season = cItem.get("s_season", 1)
        if episodes is None:
            sts, data = self.getPage(cItem["url"])
            if not sts:
                return
            episodes = self._seasons(data).get(season, [])
        show = cItem.get("s_title", "") or cItem.get("title", "")
        for episode, url, name, date in sorted(episodes):
            params = stripPagerKeys(dict(cItem), PAGING_KEYS)
            params.update({"good_for_fav": True, "category": "vs_video", "title": self._episodeTitle(show, season, episode, name), "url": url,
                           "desc": " | ".join(x for x in (name, date) if x), "s_title": show, "s_season": season, "s_episode": episode, "meta_type": "tv"})
            self.addVideo(params)

    ###################################################
    # links
    ###################################################
    def _playerUrl(self, post, nume, kind, referer):
        # DooPlay player: the answer is the <iframe> of the chosen row
        params = {"header": dict(self.HEADER, Referer=referer, Origin=self.MAIN_URL.rstrip("/"))}
        params["header"]["X-Requested-With"] = "XMLHttpRequest"
        sts, data = self.getPage(self.getFullUrl("wp-admin/admin-ajax.php"), params, {"action": "doo_player_ajax", "post": post, "nume": nume, "type": kind})
        if not sts:
            return ""
        url = self.cm.ph.getSearchGroups(data, r"""<iframe[^>]+src=["']([^"']+)["']""")[0].replace("&#038;", "&").replace("&amp;", "&")
        return self.getFullUrl(url) if url else ""

    def getLinksForVideo(self, cItem):
        url = cItem.get("url", "")
        printDBG("VipSerije.getLinksForVideo [%s]" % url)
        sts, data = self.getPage(url)
        if not sts:
            return []
        urltab, unsupported = [], []
        imdbId = ""
        for row in re.findall(r"<li[^>]+class='dooplay_player_option[^>]*>", data):
            post, nume, kind = [self.cm.ph.getSearchGroups(row, r"data-%s='([^']+)'" % x)[0] for x in ("post", "nume", "type")]
            playerUrl = self._playerUrl(post, nume, kind, url)
            if not playerUrl or playerUrl in [x["url"] for x in urltab]:
                continue
            if BACKUP_PLAYER in playerUrl:
                name = "vidsrc"
                imdbId = self.cm.ph.getSearchGroups(playerUrl, r"[?&]imdb=(tt\d+)")[0]
            else:
                name = self.up.getHostName(playerUrl)
                if self.up.checkHostSupport(playerUrl) != 1:
                    unsupported.append(name)
                    continue
            urltab.append({"name": name, "url": strwithmeta(playerUrl, {"Referer": url}), "need_resolve": 1})
        if not urltab:
            SetIPTVPlayerLastHostError(_("Only unsupported hosters available: %s") % ", ".join(unsupported) if unsupported else _("No stream available"))
            return []
        metaQuery = sidecarMetaQuery(cItem.get("meta_type", ""), cItem.get("meta_title", ""), cItem.get("meta_year", ""), imdbId, skip=())
        return applySidecarToLinks(urltab, buildSidecarFromItem(cItem, IsSidecarEnabled(), self._siteInfo(data)[0], metaQuery))

    def getVideoLinks(self, videoUrl):
        printDBG("VipSerije.getVideoLinks [%s]" % videoUrl)
        videoUrl = strwithmeta(videoUrl)
        sidecar = sidecarFromUrlMeta(videoUrl, IsSidecarEnabled())
        if BACKUP_PLAYER in videoUrl:
            self.getPage(str(videoUrl), {"header": dict(self.HEADER, Referer=videoUrl.meta.get("Referer", "") or self.MAIN_URL), "no_redirection": True})
            location = self.cm.meta.get("location", "")
            if not self.cm.isValidUrl(location) or self.up.checkHostSupport(location) != 1:
                SetIPTVPlayerLastHostError(_("No stream available"))
                return []
            videoUrl = strwithmeta(location, {"Referer": self.MAIN_URL})
        return decorateResolvedLinkItems(self.up.getVideoLinkExt(videoUrl), sidecar)

    ###################################################
    # INFO
    ###################################################
    def _siteInfo(self, data):
        # (plot, info fields); an episode page has neither
        block = self.cm.ph.getSearchGroups(data, r'(?s)<div[^>]+class="wp-content">(.*?)</div>')[0]
        plot = []
        for text in re.findall(r"(?s)<p[^>]*>(.*?)</p>", block):
            text = self.cleanHtmlStr(text)
            # the first paragraph of a series is advertising: "Serija X online sa prevodom besplatno u HD. ..."
            if text and not re.search(r"online sa prevodom (?:potpuno )?besplatno", text):
                plot.append(text)
        fields = {}
        for label, value in re.findall(r'(?s)<b class="variante">(.*?)</b>\s*<span class="valor">(.*?)</span>', data):
            fields[self.cleanHtmlStr(label)] = self.cleanHtmlStr(value)
        info = {"original_title": fields.get("Originalni naziv", ""), "rating": fields.get("IMDb ocena", "").split(" ")[0],
                "seasons": fields.get("Broj sezona", ""), "year": self.cm.ph.getSearchGroups(fields.get("Prva epizoda", ""), r"(\d{4})")[0]}
        return "[/br]".join(plot), dict((k, v) for k, v in info.items() if v)

    def getArticleContent(self, cItem):
        printDBG("VipSerije.getArticleContent [%s]" % cItem.get("url", ""))
        story, info = "", {}
        sts, data = self.getPage(cItem.get("url", ""))
        if sts:
            story, info = self._siteInfo(data)
        if cItem.get("meta_year"):
            info.setdefault("year", cItem["meta_year"])
        meta = {}
        try:
            if cItem.get("meta_type") and cItem.get("meta_title"):
                meta = getMeta(cItem["meta_type"], cItem["meta_title"], info.get("year", "")) or {}
        except Exception:
            printExc()
        info.update(meta.get("info", {}))
        text = story or meta.get("plot", "")
        if "/epizode/" in cItem.get("url", "") or not text:
            text = "[/br]".join(x for x in (cItem.get("desc", ""), text) if x)
        icon = meta.get("poster") or cItem.get("icon", "")
        return [{"title": cItem.get("title", ""), "text": text, "images": [{"title": "", "url": icon}] if icon else [], "other_info": info}]

    ###################################################
    # service
    ###################################################
    def handleService(self, index, refresh=0, searchPattern="", searchType=""):
        CBaseHostClass.handleService(self, index, refresh, searchPattern, searchType)
        if isJumpItem(self.currItem):
            self.currItem = jumpTarget(self, self.currItem)
        name = self.currItem.get("name", "")
        category = self.currItem.get("category", "")
        printDBG("VipSerije.handleService name[%s] category[%s]" % (name, category))
        self.currList = []
        if name is None:
            self.listsTab(self.MENU, {"name": "category"})
        elif category == "list_items":
            self.listItems(self.currItem)
        elif category == "vs_genres":
            self.listGenres(self.currItem)
        elif category == "vs_years":
            self.listYears(self.currItem)
        elif category == "vs_series":
            self.listSeries(self.currItem)
        elif category == "vs_season":
            self.listEpisodes(self.currItem)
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
        CHostBase.__init__(self, VipSerije(), True, [])
        self.cachedRet = None
        self.refreshAfterWatchedFlagChange = False
        self.watchedHelper = IPTVWatchedHelper("vipserije")

    def withArticleContent(self, cItem):
        return cItem.get("category", "") in ("vs_video", "vs_series", "vs_season")
