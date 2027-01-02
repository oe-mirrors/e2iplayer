# -*- coding: utf-8 -*-
LAST_MODIFIED = "02.01.2027"
# 03.10.2026 - new host for lookmovie2.to (www.lookmovie2.to)
#   English movies and TV shows, all through the JSON API of the site (02.01.2027: the pages are empty JavaScript shells now):
#   /v2/movies|shows/index?sort=-date_added&filter[genre]=<id>&page=N, /v2/episodes/index (newest episodes),
#   /v2/movies|shows/search?q=, /v2/shows/view?slug=..&expand=episodes.
#   Streams: /v2/movies/view?slug= resp. /v2/episodes/view?id= with expand=streams,subtitles (one HLS per quality + VTT).
#   + watched flag / downloaded flag / name normalisation / sidecar / favourites / paging (First / Jump / Next).
import re

from Plugins.Extensions.IPTVPlayer.components.ihost import CBaseHostClass, CHostBase
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _, SetIPTVPlayerLastHostError
from Plugins.Extensions.IPTVPlayer.components.iptvconfigmenu import IsSidecarEnabled, IsMediaNamingNormalized
from Plugins.Extensions.IPTVPlayer.libs.e2ijson import loads as json_loads
from Plugins.Extensions.IPTVPlayer.libs.moviemeta import getMeta, getMetaByImdbId
from Plugins.Extensions.IPTVPlayer.libs.urlmetahelper import buildSidecarFromItem, applySidecarToLinks, sidecarMetaQuery
from Plugins.Extensions.IPTVPlayer.p2p3.UrlLib import urllib_quote, urllib_quote_plus, urllib_unquote
from Plugins.Extensions.IPTVPlayer.tools.iptvnaming import formatSxxExx
from Plugins.Extensions.IPTVPlayer.tools.iptvpaging import addPagingItems, isJumpItem, jumpTarget, stripPagerKeys
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc
from Plugins.Extensions.IPTVPlayer.tools.iptvtypes import strwithmeta
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedhelper import IPTVWatchedHelper
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedfoldermixin import GenericFolderWatchedScraperMixin, GenericFolderWatchedHostMixin


def GetConfigList():
    return []


def gettytul():
    return "https://www.lookmovie2.to/"


# ids of the API's genre filter
GENRES = {"movies": ((28, "Action"), (12, "Adventure"), (16, "Animation"), (35, "Comedy"), (80, "Crime"), (99, "Documentary"), (18, "Drama"),
                     (14, "Fantasy"), (36, "History"), (27, "Horror"), (10402, "Music"), (9648, "Mystery"), (10749, "Romance"), (878, "Sci-Fi"),
                     (53, "Thriller"), (10752, "War"), (37, "Western")),
          "shows": ((28, "Action"), (10759, "Action & Adventure"), (12, "Adventure"), (16, "Animation"), (35, "Comedy"), (80, "Crime"),
                    (99, "Documentary"), (18, "Drama"), (14, "Fantasy"), (36, "History"), (27, "Horror"), (10402, "Music"), (9648, "Mystery"),
                    (10749, "Romance"), (878, "Sci-Fi"), (10765, "Sci-Fi & Fantasy"), (53, "Thriller"), (10752, "War"), (10768, "War & Politics"),
                    (37, "Western"))}


class LookMovie(GenericFolderWatchedScraperMixin, CBaseHostClass):
    FAV_FIELDS = ("name", "category", "type", "url", "title", "s_title", "slug", "season", "episode", "id_episode",
                  "series_url", "icon", "desc", "meta_type", "meta_title", "meta_year", "imdb")

    def __init__(self):
        CBaseHostClass.__init__(self, {"history": "lookmovie", "cookie": "lookmovie.cookie"})
        self.HEADER = self.cm.getDefaultHeader(browser="chrome")
        self.defaultParams = {"header": self.HEADER, "use_cookie": True, "load_cookie": True, "save_cookie": True, "cookiefile": self.COOKIE_FILE}
        self.MAIN_URL = gettytul()
        self.API_URL = "https://lmscript.xyz/"
        self.MENU = [{"category": "lm_sub", "title": _("Movies"), "kind": "movies"},
                     {"category": "lm_sub", "title": _("Series"), "kind": "shows"}] + self.searchItems()

        self.watchedHelper = IPTVWatchedHelper("lookmovie")
        self.wfInitFolderCache()

    ###################################################
    # watched flag
    ###################################################
    def _getWatchedKeyForItem(self, cItem):
        try:
            if not isinstance(cItem, dict):
                return ""
            category = cItem.get("category", "")
            url = str(cItem.get("url", "") or "").strip()
            if cItem.get("type", "") in ("video", "audio"):
                return "video:%s" % url if url else ""
            if category == "lm_show":
                return "series:%s" % url if url else ""
            if category == "lm_season":
                slug = str(cItem.get("slug", "") or "").strip()
                season = str(cItem.get("season", "") or "").strip()
                return "season:%s|%s" % (slug, season) if slug and season else ""
            return ""
        except Exception:
            printExc()
        return ""

    ###################################################
    # naming
    ###################################################
    def _movieTitle(self, title, year):
        if IsMediaNamingNormalized() and year:
            return "%s (%s)" % (title, year)
        return title

    def _episodeTitle(self, sTitle, season, episode, epName=""):
        if IsMediaNamingNormalized():
            return "%s - %s" % (sTitle, formatSxxExx(season, episode))
        title = "%s - %s %s, %s %s" % (sTitle, _("Season"), season, _("Episode"), episode)
        return "%s - %s" % (title, epName) if epName else title

    ###################################################
    # lists
    ###################################################
    def _api(self, url):
        # JSON of the site's API, {} on an error
        params = dict(self.defaultParams)
        params["header"] = dict(self.HEADER)
        params["header"].update({"Referer": self.MAIN_URL, "Origin": self.MAIN_URL.rstrip("/"), "Accept": "application/json, text/plain, */*"})
        sts, data = self.getPage(url, params)
        if not sts:
            if self.cm.meta.get("status_code") == 429:
                SetIPTVPlayerLastHostError(_("Too many requests. Please try again later."))
            return {}
        try:
            data = json_loads(data)
        except Exception:
            printExc()
            return {}
        return data if isinstance(data, dict) else {}

    def _listUrl(self, kind, genre=""):
        url = "%sv2/%s/index?sort=-date_added" % (self.API_URL, kind)
        if genre:
            url += "&filter%%5Bgenre%%5D=%s" % genre
        return url + "&page=1"

    def _episodesUrl(self):
        return self.API_URL + "v2/episodes/index?sort=-air_date&expand=show&page=1"

    def _apiListUrl(self, url):
        # list addresses of the old site (favourites) -> API
        if url.startswith(self.API_URL):
            return url
        kind = "shows" if "/shows" in url else "movies"
        genre = self.cm.ph.getSearchGroups(url, r"/genre/([^/?#]+)")[0]
        if genre:
            name = re.sub(r"[^a-z]+", "", urllib_unquote(genre).lower().replace("&amp;", "").replace("and", ""))
            for genreId, title in GENRES[kind]:
                if name == re.sub(r"[^a-z]+", "", title.lower()) or (name == "sciencefiction" and genreId == 878):
                    return self._listUrl(kind, genreId)
        elif kind == "shows" and "/shows/filter" not in url:
            return self._episodesUrl()
        return self._listUrl(kind)

    def listSub(self, cItem):
        kind = cItem["kind"]
        tab = []
        if kind == "shows":
            tab.append({"category": "list_items", "title": _("Newest Episodes"), "url": self._episodesUrl()})
        tab.append({"category": "list_items", "title": _("Latest") if kind == "movies" else "%s - %s" % (_("Series"), _("Latest")), "url": self._listUrl(kind)})
        tab.append({"category": "list_genres", "title": _("Genres"), "url": self.getFullUrl("%s/genres" % kind)})
        params = dict(cItem)
        params.pop("title", None)
        self.listsTab(tab, params)

    def listGenres(self, cItem):
        for genreId, title in GENRES[cItem["kind"]]:
            params = dict(cItem)
            params.update({"good_for_fav": True, "category": "list_items", "title": title, "url": self._listUrl(cItem["kind"], genreId)})
            self.addDir(params)

    def _fixUrl(self, url):
        url = (url or "").replace("&amp;", "&")
        return "https:" + url if url.startswith("//") else url

    def _poster(self, item):
        poster = item.get("poster") or {}
        if not isinstance(poster, dict):
            return ""
        return self._fixUrl(poster.get("w300") or poster.get("w400") or poster.get("w200") or "")

    def _addItem(self, cItem, item):
        # a movie, a series or (with "show") an episode of the API
        show = item.get("show")
        media = show if isinstance(show, dict) else item
        slug = media.get("slug") or ""
        title = self.cleanHtmlStr(media.get("title") or "")
        if not slug or not title:
            return False
        kind = "movies" if media.get("resource_type") == "movie" else "shows"
        year = str(media.get("year") or "")
        rating = media.get("imdb_rating")
        desc = " | ".join([t for t in (year, "IMDb %s" % rating if rating else "", media.get("quality_label") or "") if t])
        plot = self.cleanHtmlStr(item.get("description") or "")
        params = stripPagerKeys(dict(cItem), ("search_pattern", "page_tpl"))
        params.update({"good_for_fav": True, "icon": self._poster(media), "slug": slug, "imdb": media.get("imdb_id") or "",
                       "desc": "[/br]".join([t for t in (desc, plot) if t]), "s_title": title,
                       "meta_type": "movie" if kind == "movies" else "tv", "meta_title": title, "meta_year": year})
        if kind == "movies":
            params.update({"category": "lm_movie", "url": self.getFullUrl("movies/view/%s" % slug), "title": self._movieTitle(title, year)})
            self.addVideo(params)
            return True
        seriesUrl = self.getFullUrl("shows/view/%s" % slug)
        if media is not item:
            self._addEpisode(params, item, title, seriesUrl, params["desc"])
            return True
        params.update({"category": "lm_show", "url": seriesUrl, "title": title})
        self.addDir(params)
        return True

    def _addEpisode(self, cItem, item, sTitle, seriesUrl, desc):
        season, episode, epId = str(item.get("season")), str(item.get("episode")), str(item.get("id"))
        params = dict(cItem)
        params.update({"good_for_fav": True, "category": "lm_episode", "s_title": sTitle, "season": season, "episode": episode,
                       "title": self._episodeTitle(sTitle, season, episode, self.cleanHtmlStr(item.get("title") or "")),
                       "id_episode": epId, "series_url": seriesUrl, "desc": desc,
                       "url": "%s?season=%s&episode=%s&id_episode=%s" % (seriesUrl, season, episode, epId)})
        self.addVideo(params)

    def listItems(self, cItem, paging=True):
        # returns the url of the next page ("" when there is none)
        printDBG("LookMovie.listItems |%s|" % cItem["url"])
        url = self._apiListUrl(cItem["url"])
        data = self._api(url)
        cnt = 0
        for item in data.get("items") or []:
            if isinstance(item, dict) and self._addItem(cItem, item):
                cnt += 1
        meta = data.get("_meta") or {}
        page, lastPage = int(meta.get("currentPage") or 1), int(meta.get("pageCount") or 0)
        tpl = re.sub(r"([?&]page=)\d+", r"\1{page}", url, count=1)
        hasNext = cnt > 0 and page < lastPage and "{page}" in tpl
        if paging:
            addPagingItems(self, dict(cItem), page, hasNext, lastPage, tpl)
        return tpl.replace("{page}", str(page + 1)) if hasNext else ""

    def listSearchResult(self, cItem, searchPattern, searchType):
        printDBG("LookMovie.listSearchResult [%s]" % searchPattern)
        query = urllib_quote_plus(searchPattern)
        for kind, title in (("movies", "%s: %s" % (_("More results"), _("Movies"))), ("shows", "%s: %s" % (_("More results"), _("Series")))):
            params = dict(cItem)
            params.update({"category": "list_items", "kind": kind, "url": "%sv2/%s/search?q=%s&page=1" % (self.API_URL, kind, query)})
            nextUrl = self.listItems(params, False)
            if nextUrl:
                params.update({"good_for_fav": False, "title": title, "url": nextUrl, "page": 2})
                self.addDir(params)

    def _getEpisodes(self, slug):
        data = self._api("%sv2/shows/view?slug=%s&expand=episodes" % (self.API_URL, urllib_quote(slug)))
        return [e for e in data.get("episodes") or [] if isinstance(e, dict) and e.get("id") and e.get("season") is not None]

    def listSeasons(self, cItem):
        printDBG("LookMovie.listSeasons |%s|" % cItem["url"])
        seasons = sorted(set([int(e["season"]) for e in self._getEpisodes(cItem["slug"])]))
        if not seasons:
            SetIPTVPlayerLastHostError(_("No episodes available yet."))
            return
        sTitle = cItem.get("s_title", cItem["title"])
        for season in seasons:
            params = dict(cItem)
            params.update({"good_for_fav": True, "category": "lm_season", "title": "%s - %s %s" % (sTitle, _("Season"), season),
                           "s_title": sTitle, "season": str(season), "series_url": cItem["url"],
                           "url": "%s?season=%s" % (cItem["url"], season)})
            self.addDir(params)

    def listEpisodes(self, cItem):
        printDBG("LookMovie.listEpisodes |%s| season %s" % (cItem.get("slug", ""), cItem.get("season", "")))
        eps = [e for e in self._getEpisodes(cItem["slug"]) if str(e["season"]) == str(cItem["season"])]
        eps.sort(key=lambda e: int(e.get("episode") or 0))
        for e in eps:
            desc = [e.get("air_date") or "", self.cleanHtmlStr(e.get("description") or "")]
            self._addEpisode(cItem, e, cItem.get("s_title", cItem["title"]), cItem.get("series_url", cItem["url"]), "[/br]".join([t for t in desc if t]))

    ###################################################
    # links
    ###################################################
    def _subtitles(self, data):
        subs = []
        urls = set()
        seen = {}
        for sub in data.get("subtitles") or []:
            url = self._fixUrl(sub.get("url")) if isinstance(sub, dict) else ""
            if not url.lower().endswith((".vtt", ".srt")) or url in urls:
                continue
            urls.add(url)
            lang = (sub.get("iso_code") or "").split("-")[0].lower()
            title = sub.get("language") or lang or "?"
            seen[title] = seen.get(title, 0) + 1
            if seen[title] > 1:
                title = "%s #%d" % (title, seen[title])
            subs.append({"title": title, "lang": lang if len(lang) in (2, 3) else "", "url": url, "format": url[-3:].lower()})
        return subs

    def getLinksForVideo(self, cItem):
        printDBG("LookMovie.getLinksForVideo [%s]" % cItem.get("url", ""))
        if cItem.get("category") == "lm_movie":
            query = "movies/view?slug=%s" % urllib_quote(cItem.get("slug", ""))
        else:
            query = "episodes/view?id=%s" % cItem.get("id_episode", "")
        if query.endswith("="):
            return []
        data = self._api("%sv2/%s&expand=streams,subtitles" % (self.API_URL, query))
        meta = {"User-Agent": self.HEADER["User-Agent"], "Referer": self.MAIN_URL, "Origin": self.MAIN_URL.rstrip("/"), "iptv_proto": "m3u8"}
        subs = self._subtitles(data)
        if subs:
            meta["external_sub_tracks"] = subs
        links = []
        streams = data.get("streams")
        for quality, url in (streams.items() if isinstance(streams, dict) else []):
            url = self._fixUrl(url)
            if not self.cm.isValidUrl(url):
                continue
            res = int(self.cm.ph.getSearchGroups(str(quality), r'(\d+)')[0] or 0)
            links.append((res, {"name": "%sp HLS" % res if res else str(quality), "url": strwithmeta(url, dict(meta)), "need_resolve": 0}))
        links.sort(key=lambda x: -x[0])
        urltab = [x[1] for x in links]
        if not urltab:
            if self.cm.meta.get("status_code") != 429:
                SetIPTVPlayerLastHostError(_("No streams are available for this title yet."))
            return []
        # moviemeta query of INFO: the card's IMDb id first
        metaQuery = sidecarMetaQuery(cItem.get("meta_type", ""), cItem.get("meta_title", ""), cItem.get("meta_year", ""), cItem.get("imdb", ""), skip=())
        return applySidecarToLinks(urltab, buildSidecarFromItem(cItem, IsSidecarEnabled(), metaQuery=metaQuery))

    ###################################################
    # info / favourites
    ###################################################
    def _siteInfo(self, kind, slug):
        data = self._api("%sv2/%s/view?slug=%s" % (self.API_URL, kind, urllib_quote(slug)))
        duration = data.get("duration")
        return {"desc": self.cleanHtmlStr(data.get("description") or ""), "poster": self._poster(data), "year": str(data.get("year") or ""),
                "duration": "%s min" % duration if duration else "",
                "genres": ", ".join([g.get("title") or "" for g in data.get("genres") or [] if isinstance(g, dict)])}

    def getArticleContent(self, cItem):
        printDBG("LookMovie.getArticleContent [%s]" % cItem.get("url", ""))
        mediaType = cItem.get("meta_type", "")
        info = {"desc": "", "poster": "", "year": "", "duration": "", "genres": ""}
        if cItem.get("slug"):
            info = self._siteInfo("movies" if mediaType == "movie" else "shows", cItem["slug"])
        meta = {}
        try:
            if cItem.get("imdb"):
                meta = getMetaByImdbId(mediaType, cItem["imdb"])
            if not meta:
                meta = getMeta(mediaType, cItem.get("meta_title", ""), cItem.get("meta_year", "") or info["year"])
        except Exception:
            printExc()
            meta = {}
        otherInfo = dict(meta.get("info", {}) or {})
        for key in ("year", "duration", "genres"):
            if info[key]:
                otherInfo.setdefault(key, info[key])
        text = meta.get("plot", "") or info["desc"] or cItem.get("desc", "")
        icon = meta.get("poster", "") or info["poster"] or cItem.get("icon", "")
        return [{"title": cItem.get("title", ""), "text": text,
                 "images": [{"title": "", "url": icon}] if icon else [],
                 "other_info": otherInfo}]

    def getFavouriteData(self, cItem):
        if cItem.get("meta_type"):
            return self.getFavouriteFieldsData(cItem)
        return CBaseHostClass.getFavouriteData(self, cItem)

    def handleService(self, index, refresh=0, searchPattern="", searchType=""):
        CBaseHostClass.handleService(self, index, refresh, searchPattern, searchType)
        if isJumpItem(self.currItem):
            self.currItem = jumpTarget(self, self.currItem)
        name = self.currItem.get("name", "")
        category = self.currItem.get("category", "")
        printDBG("LookMovie.handleService name[%s] category[%s]" % (name, category))
        self.currList = []
        if name is None:
            self.listsTab(self.MENU, {"name": "category"})
        elif category == "lm_sub":
            self.listSub(self.currItem)
        elif category == "list_genres":
            self.listGenres(self.currItem)
        elif category == "list_items":
            self.listItems(self.currItem)
        elif category == "lm_show":
            self.listSeasons(self.currItem)
        elif category == "lm_season":
            self.listEpisodes(self.currItem)
        elif category in ["search", "search_next_page"]:
            cItem = dict(self.currItem)
            cItem.update({"search_item": False, "name": "category"})
            self.listSearchResult(cItem, searchPattern, searchType)
        elif category == "search_history":
            self.listsHistory({"name": "history", "category": "search"}, "desc", _("Type: "))
        else:
            printExc()
        CBaseHostClass.endHandleService(self, index, refresh)


class IPTVHost(GenericFolderWatchedHostMixin, CHostBase):
    def __init__(self):
        CHostBase.__init__(self, LookMovie(), True, [])
        self.cachedRet = None
        self.refreshAfterWatchedFlagChange = False
        self.watchedHelper = IPTVWatchedHelper("lookmovie")

    def withArticleContent(self, cItem):
        return bool(cItem.get("meta_type"))
