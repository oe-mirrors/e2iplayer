# -*- coding: utf-8 -*-
LAST_MODIFIED = "17.12.2026"
# 06.04.2026 - MR.X
# 17.12.2026 - rewritten for guardaseriex.my (Next.js site, Italian series): lists of the site's explore page (sort orders,
#   genres, years, countries, A-Z), search, seasons and the available episodes from the site, links VixSrc and vidxgo
#   by the IMDb id, watched flag, favourites, sidecar, INFO via moviemeta merged with the site's fields
import re

from Plugins.Extensions.IPTVPlayer.components.ihost import CBaseHostClass, CHostBase
from Plugins.Extensions.IPTVPlayer.components.iptvconfigmenu import IsMediaNamingNormalized, IsSidecarEnabled
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import SetIPTVPlayerLastHostError
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _
from Plugins.Extensions.IPTVPlayer.libs.e2ijson import loads as json_loads
from Plugins.Extensions.IPTVPlayer.libs.moviemeta import getMeta, getMetaByImdbId
from Plugins.Extensions.IPTVPlayer.libs.urlmetahelper import applySidecarToLinks, buildSidecarFromItem, sidecarMetaQuery
from Plugins.Extensions.IPTVPlayer.p2p3.manipulateStrings import ensure_str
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
    return "https://guardaseriex.my/"


VIXSRC_URL = "https://vixsrc.to/"
VIDXGO_URL = "https://v.vidxgo.co/"
PER_PAGE = 60  # series per page of the explore list


class GuardaSerie(GenericFolderWatchedScraperMixin, CBaseHostClass):
    def __init__(self):
        CBaseHostClass.__init__(self, {"history": "GuardaSerie", "cookie": "GuardaSerie.cookie"})
        self.HEADER = self.cm.getDefaultHeader(browser="chrome")
        self.defaultParams = {"header": self.HEADER, "use_cookie": True, "load_cookie": True, "save_cookie": True, "cookiefile": self.COOKIE_FILE}
        self.MAIN_URL = gettytul()
        self.MENU = [{"category": "list_items", "title": _("Series"), "f_query": ""},
                     {"category": "list_items", "title": _("Latest episodes"), "f_query": "sort=puntata"},
                     {"category": "list_items", "title": _("Recently added"), "f_query": "sort=recenti"},
                     {"category": "list_items", "title": _("Most popular"), "f_query": "sort=popolari"},
                     {"category": "list_items", "title": _("Top rated"), "f_query": "sort=voto"},
                     {"category": "list_filter", "title": _("Genres"), "f_key": "g"},
                     {"category": "list_filter", "title": _("Year"), "f_key": "anno"},
                     {"category": "list_filter", "title": _("Countries"), "f_key": "l"},
                     {"category": "list_filter", "title": _("A-Z"), "f_key": "lettera"}] + self.searchItems()
        self.watchedHelper = IPTVWatchedHelper("guardaserie")
        self.wfInitFolderCache()

    def getPage(self, baseUrl, addParams=None, post_data=None):
        if addParams is None:
            addParams = dict(self.defaultParams)
        return self.cm.getPage(baseUrl.split("#", 1)[0], addParams, post_data)

    ###################################################
    # watched flag
    ###################################################
    def _getWatchedKeyForItem(self, cItem):
        try:
            if not isinstance(cItem, dict):
                return ""
            prefix = {"list_seasons": "series", "list_episodes": "season"}.get(cItem.get("category", ""), "")
            if cItem.get("type", "") == "video":
                prefix = "video"
            url = re.sub(r"^https?://[^/]+", "", str(cItem.get("url", "") or "").strip())
            return "%s:%s" % (prefix, url) if (prefix and url) else ""
        except Exception:
            printExc()
        return ""

    ###################################################
    # helpers
    ###################################################
    @staticmethod
    def _flightData(data):
        # the text of the page's Next.js flight chunks (self.__next_f.push([1,"..."]))
        parts = []
        for chunk in re.findall(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)</script>', data, re.S):
            try:
                parts.append(ensure_str(json_loads('"%s"' % chunk)))
            except Exception:
                pass
        return "".join(parts)

    @staticmethod
    def _jsonArray(text, key):
        # the json array of "key":[...] in text (strings with brackets skipped), [] when there is none
        start = text.find('"%s":[' % key)
        if start < 0:
            return []
        start = text.find("[", start)
        depth, inString, escape = 0, False, False
        for pos in range(start, len(text)):
            char = text[pos]
            if inString:
                if escape:
                    escape = False
                elif char == "\\":
                    escape = True
                elif char == '"':
                    inString = False
            elif char == '"':
                inString = True
            elif char in "[{":
                depth += 1
            elif char in "]}":
                depth -= 1
                if depth == 0:
                    try:
                        value = json_loads(text[start:pos + 1])
                        return value if isinstance(value, list) else []
                    except Exception:
                        printExc()
                        return []
        return []

    def _imgUrl(self, data, path):
        # tmdb style poster paths ("/abc.jpg") on the site's image host
        if not path:
            return ""
        if path.startswith("http"):
            return path
        base = self.cm.ph.getSearchGroups(data, r'(https://img\.[^/"]+/t/p/)')[0] or "https://img.guardaseriex.my/t/p/"
        return base + "w342" + path

    def _siteInfo(self, data):
        # the fields of a series page: (info dict, plot, year, imdb id)
        info = {}
        year, plot = "", ""
        for raw in re.findall(r'<script type="application/ld\+json">(.*?)</script>', data, re.S):
            try:
                item = json_loads(raw)
            except Exception:
                continue
            if not isinstance(item, dict) or item.get("@type") != "TVSeries":
                continue
            plot = self.cleanHtmlStr(ensure_str(item.get("description") or ""))
            year = ensure_str(item.get("datePublished") or "")[:4]
            genres = item.get("genre") or []
            if genres:
                info["genres"] = ", ".join(ensure_str(x) for x in (genres if isinstance(genres, list) else [genres]))
            rating = (item.get("aggregateRating") or {}).get("ratingValue")
            if rating:
                info["rating"] = ensure_str(rating)
            break
        if not re.match(r"^(?:19|20)\d\d$", year):
            year = ""
        if year:
            info["year"] = year
        meta = self.cm.ph.getDataBeetwenNodes(data, ("<p", ">", "gs-meta"), ("</p", ">"), False)[1]
        status = [self.cleanHtmlStr(x) for x in re.findall(r"<span>([^<]+)</span>", meta)]
        status = [x for x in status if x and not re.match(r"^\d", x)]
        if status:
            info["status"] = status[0]
        plot = plot or self.cleanHtmlStr(self.cm.ph.getSearchGroups(data, r'<meta name="description" content="([^"]*)"')[0])
        imdb = self.cm.ph.getSearchGroups(data, r'\\?"imdb\\?":\\?"(tt\d+)')[0]
        return info, plot, year, imdb

    def _pageInfo(self, cItem):
        # imdb id, plot and year of a series: from the row, else from its page
        imdb, plot, year = cItem.get("imdb", ""), cItem.get("plot", ""), cItem.get("s_year", "")
        if not imdb:
            sts, data = self.getPage(cItem["url"])
            if sts:
                _info, plot, year, imdb = self._siteInfo(data)
        return imdb, plot, year

    ###################################################
    # lists
    ###################################################
    def _addTiles(self, data, cItem):
        count = 0
        seen = set()
        for attrs, inner in re.findall(r'<a class="cv"([^>]*)>(.*?)</a>', data, re.S):
            url = self.cm.ph.getSearchGroups(attrs, r'href="([^"]+)"')[0]
            title = self.cleanHtmlStr(self.cm.ph.getSearchGroups(attrs, r'title="([^"]+)"')[0])
            if "/serie-tv/" not in url or not title or url in seen:
                continue
            seen.add(url)
            count += 1
            icon = self.cm.ph.getSearchGroups(inner, r'<img[^>]+src="([^"]+)"')[0]
            rating = self.cm.ph.getSearchGroups(attrs, r'data-voto="([^"]+)"')[0]
            seasons = self.cleanHtmlStr(self.cm.ph.getDataBeetwenNodes(inner, ("<div", ">", "cv-m"), ("</div", ">"), False)[1])
            desc = " | ".join(x for x in (seasons, "%s: %s" % (_("Rating"), rating) if rating else "") if x)
            params = stripPagerKeys(dict(cItem), ("f_query",))
            params.update({"good_for_fav": True, "category": "list_seasons", "title": title, "s_title": title, "url": self.getFullUrl(url),
                           "icon": self.getFullIconUrl(icon) if icon else self.DEFAULT_ICON_URL, "desc": desc, "meta_type": "tv"})
            self.addDir(params)
        return count

    def listItems(self, cItem):
        printDBG("GuardaSerie.listItems |%s|" % cItem)
        page = max(1, int(cItem.get("page", 1) or 1))
        query = cItem.get("f_query", "")
        pageTpl = self.getFullUrl("esplora") + "?" + (query + "&" if query else "") + "page={page}"
        sts, data = self.getPage(pageTpl.format(page=page))
        if not sts:
            return
        count = self._addTiles(data, cItem)
        total = int(self.cm.ph.getSearchGroups(data, r'class="gsf-conta">(\d+)')[0] or 0)
        lastPage = max(page, (total + PER_PAGE - 1) // PER_PAGE)
        hasNext = bool(count) and (lastPage > page or 'class="carica"' in data)
        addPagingItems(self, dict(cItem), page, hasNext, lastPage if lastPage > page or not hasNext else 0, pageTpl)

    def listFilter(self, cItem):
        # the values of one filter of the explore page (genre, year, country, letter)
        sts, data = self.getPage(self.getFullUrl("esplora"))
        if not sts:
            return
        key = cItem.get("f_key", "")
        for value, title in re.findall(r'<input[^>]+name="%s"[^>]+value="([^"]+)"[^>]*/?>\s*<span>([^<]+)</span>' % re.escape(key), data):
            self.addDir(dict(cItem, good_for_fav=True, category="list_items", title=self.cleanHtmlStr(title), f_query="%s=%s" % (key, value)))

    def listSearchResult(self, cItem, searchPattern, searchType):
        printDBG("GuardaSerie.listSearchResult [%s]" % searchPattern)
        sts, data = self.getPage(self.getFullUrl("cerca?q=%s" % urllib_quote_plus(searchPattern.strip())))
        if not sts:
            return
        # the site answers with one page of at most 60 series
        if not self._addTiles(data, cItem):
            SetIPTVPlayerLastHostError(_("No matching entries found."))

    def _seriesPage(self, cItem):
        # (series page html, flight text) of a series
        sts, data = self.getPage(cItem["url"])
        if not sts:
            return "", ""
        return data, self._flightData(data)

    def listSeasons(self, cItem):
        printDBG("GuardaSerie.listSeasons |%s|" % cItem)
        url = cItem["url"].split("#", 1)[0]
        data, text = self._seriesPage(dict(cItem, url=url))
        info, plot, year, imdb = self._siteInfo(data) if data else ({}, "", "", "")
        seasons = [s for s in self._jsonArray(text, "stagioni") if isinstance(s, dict) and s.get("season_number") and s.get("disponibili")]
        if not imdb or not seasons:
            SetIPTVPlayerLastHostError(_("No streams are available for this title yet."))
            return
        sTitle = cItem.get("s_title", "") or cItem["title"]
        fields = {"s_title": sTitle, "s_year": year, "imdb": imdb, "plot": plot}
        if len(seasons) == 1:
            season = str(seasons[0]["season_number"])
            self.listEpisodes(dict(cItem, category="list_episodes", season=season, url="%s#s%s" % (url, season), **fields))
            return
        normalize = IsMediaNamingNormalized()
        for item in seasons:
            season = str(item["season_number"])
            seasonTag = formatSxxExx(season) if normalize else "%s %s" % (_("Season"), season)
            overview = self.cleanHtmlStr(ensure_str(item.get("overview") or "")) or plot
            params = stripPagerKeys(dict(cItem))
            params.update(fields)
            params.update({"good_for_fav": True, "category": "list_episodes", "title": "%s - %s" % (sTitle, seasonTag), "season": season,
                           "url": "%s#s%s" % (url, season), "icon": self._imgUrl(data, ensure_str(item.get("poster_path") or "")) or cItem.get("icon", ""),
                           "desc": "%s: %s/%s[/br]%s" % (_("Episodes"), item.get("disponibili"), item.get("totali") or item.get("disponibili"), overview)})
            self.addDir(params)

    def listEpisodes(self, cItem):
        printDBG("GuardaSerie.listEpisodes |%s|" % cItem)
        url = cItem["url"].split("#", 1)[0]
        season = str(cItem.get("season", "") or self.cm.ph.getSearchGroups(cItem["url"], r"#s(\d+)")[0])
        imdb, plot, year = self._pageInfo(dict(cItem, url=url))
        sts, data = self.getPage("%s/stagione-%s" % (url.rstrip("/"), season))
        episodes = self._jsonArray(self._flightData(data), "episodi") if sts else []
        episodes = [e for e in episodes if isinstance(e, dict) and str(e.get("season_number")) == season and e.get("episode_number") and e.get("stream_available")]
        if not imdb or not episodes:
            SetIPTVPlayerLastHostError(_("No streams are available for this title yet."))
            return
        sTitle = cItem.get("s_title", "") or cItem["title"]
        normalize = IsMediaNamingNormalized()
        for item in episodes:
            episode = str(item["episode_number"])
            name = self.cleanHtmlStr(ensure_str(item.get("name") or ""))
            if normalize:
                title = "%s - %s" % (sTitle, formatSxxExx(season, episode))
            else:
                title = "%s - %s %s - %s %s" % (sTitle, _("Season"), season, _("Episode"), episode)
            if name and not re.match(r"^(?:Episod(?:e|io)|Chapitre|Folge)\s*\d+$", name, re.I):
                title = "%s - %s" % (title, name)
            epPlot = self.cleanHtmlStr(ensure_str(item.get("overview") or ""))
            runtime = "%s min" % item["runtime"] if item.get("runtime") else ""
            params = stripPagerKeys(dict(cItem))
            params.update({"good_for_fav": True, "category": "video", "title": title, "s_title": sTitle, "url": "%s#s%se%s" % (url, season, episode),
                           "icon": ensure_str(item.get("foto") or "") or cItem.get("icon", ""), "season": season, "episode": episode, "imdb": imdb,
                           "s_year": year, "plot": plot, "desc": "[/br]".join(x for x in (runtime, epPlot or plot) if x), "meta_type": "tv"})
            self.addVideo(params)

    ###################################################
    # links
    ###################################################
    def getLinksForVideo(self, cItem):
        printDBG("GuardaSerie.getLinksForVideo [%s]" % cItem.get("url", ""))
        imdb, plot, year = self._pageInfo(cItem)
        season, episode = str(cItem.get("season", "") or ""), str(cItem.get("episode", "") or "")
        if not imdb or not season or not episode:
            SetIPTVPlayerLastHostError(_("No streams are available for this title yet."))
            return []
        # VixSrc takes the IMDb id; vidxgo (the site's own player) the IMDb digits
        urltab = [{"name": "VixSrc", "url": strwithmeta("%stv/%s/%s/%s?lang=it" % (VIXSRC_URL, imdb, season, episode), {"Referer": self.MAIN_URL}), "need_resolve": 1},
                  {"name": "vidxgo", "url": strwithmeta("%s%s/%s/%s" % (VIDXGO_URL, imdb[2:], season, episode), {"Referer": self.MAIN_URL}), "need_resolve": 1}]
        # the lookup of the INFO view (getMetaByImdbId, else getMeta by title)
        metaQuery = sidecarMetaQuery("tv", cItem.get("s_title", "") or cItem.get("title", ""), year, imdbId=imdb, skip=())
        return applySidecarToLinks(urltab, buildSidecarFromItem(cItem, IsSidecarEnabled(), plot, metaQuery=metaQuery))

    ###################################################
    # INFO
    ###################################################
    def getArticleContent(self, cItem):
        printDBG("GuardaSerie.getArticleContent [%s]" % cItem.get("url", ""))
        info, plot, year, imdb = {}, cItem.get("plot", ""), cItem.get("s_year", ""), cItem.get("imdb", "")
        sts, data = self.getPage(cItem.get("url", ""))
        if sts:
            info, sitePlot, siteYear, siteImdb = self._siteInfo(data)
            plot, year, imdb = sitePlot or plot, siteYear or year, imdb or siteImdb
        title = cItem.get("s_title", "") or cItem.get("title", "")
        meta = {}
        try:
            if imdb:
                meta = getMetaByImdbId("tv", imdb)
            if not meta:
                meta = getMeta("tv", title, year)
        except Exception:
            printExc()
        info.update(meta.get("info", {}))
        text = cItem.get("desc", "") if cItem.get("type") == "video" and cItem.get("desc") else plot
        metaPlot = meta.get("plot", "")
        if metaPlot and text and metaPlot != text:
            text = "%s[/br][/br]%s" % (text, metaPlot)
        else:
            text = text or metaPlot
        icon = cItem.get("icon", "") or meta.get("poster", "") or self.DEFAULT_ICON_URL
        return [{"title": cItem.get("title", ""), "text": text, "images": [{"title": "", "url": icon}], "other_info": info}]

    def handleService(self, index, refresh=0, searchPattern="", searchType=""):
        CBaseHostClass.handleService(self, index, refresh, searchPattern, searchType)
        if isJumpItem(self.currItem):
            self.currItem = jumpTarget(self, self.currItem)
        name = self.currItem.get("name", "")
        category = self.currItem.get("category", "")
        printDBG("GuardaSerie.handleService name[%s], category[%s]" % (name, category))
        self.currList = []
        if name is None:
            self.listsTab(self.MENU, {"name": "category"})
        elif category == "list_items":
            self.listItems(self.currItem)
        elif category == "list_filter":
            self.listFilter(self.currItem)
        elif category == "list_seasons":
            self.listSeasons(self.currItem)
        elif category == "list_episodes":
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
        CHostBase.__init__(self, GuardaSerie(), True, [])
        self.cachedRet = None
        self.refreshAfterWatchedFlagChange = False
        self.watchedHelper = IPTVWatchedHelper("guardaserie")

    def withArticleContent(self, cItem):
        return cItem.get("type") == "video" or cItem.get("category", "") in ("list_seasons", "list_episodes")
