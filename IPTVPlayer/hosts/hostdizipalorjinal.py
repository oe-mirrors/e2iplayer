# -*- coding: utf-8 -*-
LAST_MODIFIED = "25.12.2026"
# 11.12.2026 - new host for dizipalorjinal<N>.com (Turkish films and series, Next.js site): film lists, genres, years,
#   series -> seasons -> episodes, latest episodes, search (/api/v1/search). Streams: page iframes (videoplays player
#   via urlparser host_name "videoplays", other hosters by urlparser). Numbered domains: redirect followed, next probed
import json
import re
import time

from Components.config import ConfigText, config, getConfigListEntry
from Plugins.Extensions.IPTVPlayer.components.ihost import CBaseHostClass, CHostBase
from Plugins.Extensions.IPTVPlayer.components.iptvconfigmenu import IsMediaNamingNormalized, IsSidecarEnabled
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import SetIPTVPlayerLastHostError
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _
from Plugins.Extensions.IPTVPlayer.libs.moviemeta import getItemMeta, getMeta, getMetaByImdbId, metaArticle
from Plugins.Extensions.IPTVPlayer.libs.urlmetahelper import applySidecarToLinks, buildSidecarFromItem, decorateResolvedLinkItems, sidecarFromUrlMeta, sidecarMetaQuery
from Plugins.Extensions.IPTVPlayer.p2p3.manipulateStrings import ensure_str_deep
from Plugins.Extensions.IPTVPlayer.p2p3.UrlLib import urllib_quote_plus
from Plugins.Extensions.IPTVPlayer.tools.iptvnaming import formatSxxExx
from Plugins.Extensions.IPTVPlayer.tools.iptvpaging import addPagingItems, isJumpItem, jumpTarget, stripPagerKeys
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc
from Plugins.Extensions.IPTVPlayer.tools.iptvtypes import strwithmeta
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedfoldermixin import GenericFolderWatchedHostMixin, GenericFolderWatchedScraperMixin
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedhelper import IPTVWatchedHelper

config.plugins.iptvplayer.dizipalorjinal_domain = ConfigText(default="", fixed_size=False)


def GetConfigList():
    return [getConfigListEntry(_("Alternative domain:"), config.plugins.iptvplayer.dizipalorjinal_domain)]


def gettytul():
    return "https://dizipalorjinal30.com/"


# how many following domain numbers are tried when the known one does not answer
DOMAIN_PROBES = 5
PROBE_TIMEOUT = 8  # seconds per probed domain
# a page of the site (Next.js build with the "dizipal" posters store)
SITE_MARKER = "/storage/posters/"
# /bolumler/<show>-s<season>b<episode>
EPISODE_RE = re.compile(r"/bolumler/([^/\"?#]+?)-s(\d+)b(\d+)$")


def _jsonLoads(text):
    # stdlib json gives unicode on Python 2 - as UTF-8 str like the rest of the host's texts
    return ensure_str_deep(json.loads(text))


class DizipalOrjinal(GenericFolderWatchedScraperMixin, CBaseHostClass):
    # what a favourite needs to open the row again - nothing list/page specific
    FAV_FIELDS = ("name", "category", "type", "title", "url", "icon", "desc", "s_title", "season", "episode",
                  "meta_type", "meta_title", "meta_year", "meta_season", "meta_episode", "good_for_fav")

    def __init__(self):
        CBaseHostClass.__init__(self, {"history": "dizipalorjinal", "cookie": "dizipalorjinal.cookie"})
        self.HEADER = self.cm.getDefaultHeader(browser="chrome")
        self.defaultParams = {"header": self.HEADER, "use_cookie": True, "load_cookie": True, "save_cookie": True, "cookiefile": self.COOKIE_FILE}
        domain = config.plugins.iptvplayer.dizipalorjinal_domain.value.strip()
        self.userDomain = self.cm.isValidUrl(domain)
        self.MAIN_URL = domain.rstrip("/") + "/" if self.userDomain else gettytul()
        self.domainChecked = False
        self.domainRetryAt = 0
        films = ((_("Movies"), "filmler?sort=newest"), ("Türkçe Dublaj", "filmler?language_type=dublaj&sort=newest"),
                 ("Türkçe Altyazılı", "filmler?language_type=altyazi&sort=newest"), ("Yerli Filmler", "filmler?language_type=yerli&sort=newest"),
                 (_("Popular"), "filmler?sort=popular"), ("IMDb 7+", "filmler?sort=imdb&imdb_min=7"))
        self.MENU = [{"category": "list_items", "good_for_fav": True, "title": title, "url": path} for title, path in films]
        self.MENU += [{"category": "list_filter", "title": _("Genres"), "filter": "genre"},
                      {"category": "list_filter", "title": _("Year"), "filter": "year"},
                      {"category": "list_items", "good_for_fav": True, "title": _("Series"), "url": "diziler?sort=newest"},
                      {"category": "list_items", "good_for_fav": True, "title": "%s - %s" % (_("Series"), _("Popular")), "url": "diziler?sort=popular"},
                      {"category": "list_episodes_new", "good_for_fav": True, "title": _("Latest episodes"), "url": "bolumler"}]
        self.MENU += self.searchItems()
        self.watchedHelper = IPTVWatchedHelper("dizipalorjinal")
        self.wfInitFolderCache()

    ###################################################
    # pages / domain
    ###################################################
    def _checkDomain(self):
        # until a domain answered: follow the redirect of the known domain, a dead one -> the next numbers
        if self.domainChecked or self.userDomain or time.time() < self.domainRetryAt:
            return
        candidates = [self.MAIN_URL]
        num = self.cm.ph.getSearchGroups(self.MAIN_URL, r"dizipalorjinal(\d+)\.")[0]
        if num:
            candidates += [re.sub(r"dizipalorjinal\d+\.", "dizipalorjinal%d." % (int(num) + i), self.MAIN_URL) for i in range(1, DOMAIN_PROBES + 1)]
        for url in candidates:
            try:
                sts, data = self.cm.getPage(url, dict(self.defaultParams, with_metadata=True, timeout=PROBE_TIMEOUT))
            except Exception:
                printExc()
                continue
            if not sts or SITE_MARKER not in data:
                continue
            final = getattr(data, "meta", {}).get("url", "") or url
            base = self.cm.ph.getSearchGroups(final, r"^(https?://[^/]+)")[0]
            if base:
                self.MAIN_URL = base + "/"
            self.domainChecked = True
            printDBG("DizipalOrjinal domain: %s" % self.MAIN_URL)
            return
        self.domainRetryAt = time.time() + 60  # none answered: not again for every page of this list

    def _siteUrl(self, url):
        # relative paths and favourites of an older domain -> the current one
        url = str(url or "")
        if not re.match(r"^https?://", url):
            return self.MAIN_URL + url.lstrip("/")
        return re.sub(r"^https?://[^/]+/", self.MAIN_URL, url)

    def getPage(self, baseUrl, addParams=None, post_data=None):
        self._checkDomain()
        if addParams is None:
            addParams = dict(self.defaultParams)
        return self.cm.getPageCFProtection(self._siteUrl(baseUrl), addParams, post_data)

    def _path(self, url):
        return re.sub(r"^https?://[^/]+", "", str(url or "").strip()).rstrip("/")

    def _visible(self, data):
        # the page without its scripts (the Next.js payload repeats every link)
        return re.sub(r"(?s)<script\b.*?</script>", "", data)

    ###################################################
    # watched flag
    ###################################################
    def _getWatchedKeyForItem(self, cItem):
        try:
            if not isinstance(cItem, dict):
                return ""
            path = self._path(cItem.get("url", ""))
            if not path:
                return ""
            category = cItem.get("category", "")
            if category in ("video", "episode"):
                return "video:%s" % path
            if category == "dp_series":
                return "series:%s" % path
            if category == "dp_season":
                return "season:%s|%s" % (path, cItem.get("season", ""))
        except Exception:
            printExc()
        return ""

    def getFavouriteData(self, cItem):
        if cItem.get("good_for_fav"):
            return self.getFavouriteFieldsData(cItem)
        return CBaseHostClass.getFavouriteData(self, cItem)

    ###################################################
    # lists
    ###################################################
    def listFilter(self, cItem):
        # the genre / year choice of the film list's filter
        printDBG("DizipalOrjinal.listFilter |%s|" % cItem)
        sts, data = self.getPage("filmler")
        if not sts:
            return
        kind = cItem["filter"]
        for select in re.findall(r"(?s)<select[^>]*>(.*?)</select>", data):
            options = re.findall(r'<option value="([^"]*)"[^>]*>([^<]*)<', select)
            values = [value for value, _label in options if value]
            if not values:
                continue
            isYear = all(re.match(r"^\d{4}$", value) for value in values)
            if isYear != (kind == "year") or (kind == "genre" and not any(re.search(r"[a-z]", value) for value in values)):
                continue
            if kind == "genre" and set(values) <= set(("dublaj", "altyazi", "yerli", "newest", "imdb", "popular", "oldest")):
                continue
            for value, label in options:
                if value:
                    self.addDir({"name": "category", "good_for_fav": True, "category": "list_items", "title": self.cleanHtmlStr(label),
                                 "url": "filmler?%s=%s&sort=newest" % (kind, value)})
            return

    def _pageUrl(self, baseUrl, page):
        url = self._siteUrl(baseUrl)
        if page <= 1:
            return url
        return "%s%spage=%d" % (url, "&" if "?" in url else "?", page)

    def _addCard(self, card, cItem):
        url = self.cm.ph.getSearchGroups(card, r'href="(/(?:filmler|diziler)/[^"?#]+)"')[0]
        title = self.cleanHtmlStr(self.cm.ph.getSearchGroups(card, r"(?s)<h3[^>]*>(.*?)</h3>")[0])
        if not url or not title:
            return False
        url = self._siteUrl(url)
        year = self.cm.ph.getSearchGroups(card, r'text-white/70">(\d{4})</span>')[0]
        rating = self.cm.ph.getSearchGroups(card, r"</svg>\s*([\d.]+)\s*</span>")[0]
        icon = self.cm.ph.getSearchGroups(card, r'<img alt="[^"]*"[^>]+src="(/storage/[^"]+)"')[0]
        icon = self._siteUrl(icon) if icon else ""
        isSeries = "/diziler/" in url
        desc = " | ".join(x for x in (year, "IMDb %s" % rating if rating and rating not in ("0", "0.0") else "", _("Series") if isSeries else _("Movie")) if x)
        label = "%s (%s)" % (title, year) if IsMediaNamingNormalized() and year and not isSeries else title
        params = stripPagerKeys(dict(cItem))
        params.pop("base_url", None)
        params.update({"name": "category", "good_for_fav": True, "title": label, "url": url, "icon": icon, "desc": desc,
                       "meta_title": title, "meta_year": year})
        if isSeries:
            params.update({"category": "dp_series", "s_title": title, "meta_type": "tv"})
            self.addDir(params)
        else:
            params.update({"category": "video", "meta_type": "movie"})
            self.addVideo(params)
        return True

    def listItems(self, cItem):
        printDBG("DizipalOrjinal.listItems |%s|" % cItem)
        try:
            page = max(1, int(cItem.get("page", 1)))
        except (TypeError, ValueError):
            page = 1
        baseUrl = cItem.get("base_url") or cItem["url"]
        sts, data = self.getPage(self._pageUrl(baseUrl, page))
        if not sts:
            return
        data = self._visible(data)
        count = 0
        for card in data.split('<a class="group block"')[1:]:
            if self._addCard(card.split("</a>")[0], cItem):
                count += 1
        if not count:
            return
        pages = [int(p) for p in re.findall(r"[?&](?:amp;)?page=(\d+)", data)]
        lastPage = max(pages + [page])
        nextItem = stripPagerKeys(dict(cItem))
        nextItem["base_url"] = baseUrl
        url = self._siteUrl(baseUrl)
        addPagingItems(self, nextItem, page, page < lastPage, lastPage, "%s%spage={page}" % (url, "&" if "?" in url else "?"))

    def listNewEpisodes(self, cItem):
        printDBG("DizipalOrjinal.listNewEpisodes |%s|" % cItem)
        sts, data = self.getPage(cItem["url"])
        if not sts:
            return
        normalize = IsMediaNamingNormalized()
        seen = set()
        for card in self._visible(data).split('href="/bolumler/')[1:]:
            path = "/bolumler/" + card.split('"')[0]
            nums = EPISODE_RE.search(path)
            if not nums or path in seen:
                continue
            seen.add(path)
            texts = [self.cleanHtmlStr(t) for t in re.findall(r"(?s)<p[^>]*>(.*?)</p>", card.split("</a>")[0])]
            show = texts[0] if texts else nums.group(1)
            name = texts[2] if len(texts) > 2 else ""
            season, episode = nums.group(2), nums.group(3)
            title = "%s - %s" % (show, formatSxxExx(season, episode) if normalize else "%s. Sezon %s. Bölüm" % (season, episode))
            if name and not re.match(r"^\d+\.\s*Bölüm$", name):
                title = "%s - %s" % (title, name)
            icon = self.cm.ph.getSearchGroups(card, r'src="(/storage/[^"]+)"')[0]
            self.addVideo({"name": "category", "good_for_fav": True, "category": "episode", "title": title, "url": self._siteUrl(path),
                           "icon": self._siteUrl(icon) if icon else "", "desc": " | ".join(t for t in texts[1:] if t),
                           "s_title": show, "season": season, "episode": episode, "meta_type": "tv", "meta_title": show,
                           "meta_season": season, "meta_episode": episode})

    def listSearchResult(self, cItem, searchPattern, searchType):
        printDBG("DizipalOrjinal.listSearchResult cItem[%s], searchPattern[%s] searchType[%s]" % (cItem, searchPattern, searchType))
        params = dict(self.defaultParams)
        params["header"] = dict(self.HEADER, Accept="application/json", Referer=self.MAIN_URL + "arama")
        sts, data = self.getPage("api/v1/search?q=%s&per_page=50" % urllib_quote_plus(searchPattern.strip()), params)
        if not sts:
            return
        try:
            results = _jsonLoads(data).get("data") or []
        except Exception:
            printExc()
            return
        for item in results:
            if not isinstance(item, dict) or not item.get("slug") or not item.get("title"):
                continue
            isSeries = item.get("type") == "series"
            year = str(item.get("year") or "")
            title = item["title"]
            rating = item.get("imdb_rating")
            desc = " | ".join(x for x in (year, "IMDb %s" % rating if rating else "", _("Series") if isSeries else _("Movie")) if x)
            params = {"name": "category", "good_for_fav": True, "url": self._siteUrl("%s/%s" % ("diziler" if isSeries else "filmler", item["slug"])),
                      "icon": item.get("poster_url", ""), "desc": desc, "meta_title": title, "meta_year": year}
            if isSeries:
                params.update({"category": "dp_series", "title": title, "s_title": title, "meta_type": "tv"})
                self.addDir(params)
            else:
                params.update({"category": "video", "meta_type": "movie",
                               "title": "%s (%s)" % (title, year) if IsMediaNamingNormalized() and year else title})
                self.addVideo(params)

    ###################################################
    # series
    ###################################################
    def _episodes(self, data):
        # [(season, episode, url, name, aired)] of a series page (every season is in the page, the tabs only hide them)
        episodes = []
        seen = set()
        for row in self._visible(data).split('href="/bolumler/')[1:]:
            path = "/bolumler/" + row.split('"')[0]
            nums = EPISODE_RE.search(path)
            if not nums or path in seen:
                continue
            seen.add(path)
            row = row.split("</a>")[0]
            spans = [self.cleanHtmlStr(s) for s in re.findall(r"(?s)<span[^>]*>(.*?)</span>", row)]
            name = spans[1] if len(spans) > 1 else ""
            aired = spans[2] if len(spans) > 2 else ""
            episodes.append((int(nums.group(2)), int(nums.group(3)), self._siteUrl(path), name, aired))
        return episodes

    def listSeasons(self, cItem):
        printDBG("DizipalOrjinal.listSeasons |%s|" % cItem)
        sts, data = self.getPage(cItem["url"])
        if not sts:
            return
        episodes = self._episodes(data)
        seasons = sorted(set(e[0] for e in episodes))
        if not seasons:
            SetIPTVPlayerLastHostError(_("No streams are available for this title yet."))
            return
        if len(seasons) == 1:
            self.listEpisodes(dict(cItem, season=str(seasons[0])), data)
            return
        for season in seasons:
            params = dict(cItem)
            params.update({"category": "dp_season", "title": "%s - %s %s" % (cItem.get("s_title", cItem["title"]), _("Season"), season), "season": str(season)})
            self.addDir(params)

    def listEpisodes(self, cItem, data=None):
        printDBG("DizipalOrjinal.listEpisodes |%s|" % cItem)
        if data is None:
            sts, data = self.getPage(cItem["url"])
            if not sts:
                return
        sTitle = cItem.get("s_title", cItem["title"])
        normalize = IsMediaNamingNormalized()
        for season, episode, url, name, aired in sorted(self._episodes(data), key=lambda e: (e[0], e[1])):
            if str(season) != str(cItem.get("season", season)):
                continue
            title = "%s - %s" % (sTitle, formatSxxExx(season, episode) if normalize else "%s. Sezon %s. Bölüm" % (season, episode))
            if name and not re.match(r"^\d+\.\s*Bölüm$", name):
                title = "%s - %s" % (title, name)
            params = stripPagerKeys(dict(cItem))
            params.update({"good_for_fav": True, "category": "episode", "title": title, "url": url, "season": str(season), "episode": str(episode),
                           "meta_season": str(season), "meta_episode": str(episode), "desc": aired})
            self.addVideo(params)

    ###################################################
    # links
    ###################################################
    def getLinksForVideo(self, cItem):
        printDBG("DizipalOrjinal.getLinksForVideo [%s]" % cItem)
        pageUrl = self._siteUrl(cItem.get("url", ""))
        sts, data = self.getPage(pageUrl)
        if not sts:
            return []
        urltab = []
        for src in re.findall(r'<iframe[^>]+src="([^"]+)"', self._visible(data)):
            src = src.replace("&amp;", "&")
            if not self.cm.isValidUrl(src):
                continue
            meta = {"Referer": pageUrl}
            if "/player.html?video=" in src:
                # the site's own player (videoplays.<tld>): its domain may change
                meta["host_name"] = "videoplays"
            urltab.append({"name": "Dizipal" if meta.get("host_name") else self.up.getHostName(src), "url": strwithmeta(src, meta), "need_resolve": 1})
        if not urltab:
            SetIPTVPlayerLastHostError(_("No streams are available for this title yet."))
            return []
        ld = self._ldJson(data)
        if cItem.get("category") == "episode":
            metaQuery = sidecarMetaQuery("tv", cItem.get("meta_title", "") or cItem.get("s_title", ""), season=cItem.get("meta_season", ""), episode=cItem.get("meta_episode", ""))
        else:
            metaQuery = sidecarMetaQuery("movie", cItem.get("meta_title", ""), cItem.get("meta_year", ""), self._imdbId(data))
        return applySidecarToLinks(urltab, buildSidecarFromItem(cItem, IsSidecarEnabled(), self.cleanHtmlStr(ld.get("description", "")) or cItem.get("desc", ""), metaQuery))

    def getVideoLinks(self, videoUrl):
        printDBG("DizipalOrjinal.getVideoLinks [%s]" % videoUrl)
        videoUrl = strwithmeta(videoUrl)
        sidecar = sidecarFromUrlMeta(videoUrl, IsSidecarEnabled())
        if self.up.checkHostSupport(videoUrl) != 1:
            SetIPTVPlayerLastHostError(_("Hosting \"%s\" not supported.") % self.up.getHostName(videoUrl))
            return []
        return decorateResolvedLinkItems(self.up.getVideoLinkExt(videoUrl), sidecar)

    ###################################################
    # INFO
    ###################################################
    def _ldJson(self, data):
        # the Movie / TVSeries / TVEpisode object of the page's ld+json
        for block in re.findall(r'(?s)<script type="application/ld\+json"[^>]*>(.*?)</script>', data):
            try:
                obj = _jsonLoads(block)
            except Exception:
                continue
            objs = obj.get("@graph", [obj]) if isinstance(obj, dict) else (obj if isinstance(obj, list) else [])
            for item in objs:
                if isinstance(item, dict) and item.get("@type") in ("Movie", "TVSeries", "TVEpisode"):
                    return item
        return {}

    def _imdbId(self, data):
        return self.cm.ph.getSearchGroups(data, r"imdb\.com/title/(tt\d+)")[0]

    def getArticleContent(self, cItem):
        printDBG("DizipalOrjinal.getArticleContent [%s]" % cItem)
        info = {}
        icon = ""
        mediaType = "tv" if cItem.get("category") in ("dp_series", "dp_season", "episode") else "movie"
        title = cItem.get("meta_title", "") or cItem.get("s_title", "")
        year = cItem.get("meta_year", "")
        text = ""
        imdb = ""
        sts, data = self.getPage(cItem.get("url", ""))
        if sts:
            ld = self._ldJson(data)
            text = self.cleanHtmlStr(ld.get("description", ""))
            imdb = self._imdbId(data)
            altTitle = self.cleanHtmlStr(str(ld.get("alternateName", "") or ""))
            if altTitle and altTitle.lower() != title.lower():
                info["original_title"] = altTitle
            for key, field in (("director", "director"), ("actors", "actor")):
                people = ld.get(field) or []
                people = people if isinstance(people, list) else [people]
                names = ", ".join(p.get("name", "") for p in people[:10] if isinstance(p, dict) and p.get("name"))
                if names:
                    info[key] = names
            genres = ld.get("genre") or []
            if genres:
                info["genres"] = ", ".join(genres) if isinstance(genres, list) else str(genres)
            minutes = re.search(r"PT(?:(\d+)H)?(?:(\d+)M)?", str(ld.get("duration", "")))
            if minutes and (minutes.group(1) or minutes.group(2)):
                info["duration"] = "%d min" % (int(minutes.group(1) or 0) * 60 + int(minutes.group(2) or 0))
            if ld.get("numberOfSeasons"):
                info["seasons"] = str(ld["numberOfSeasons"])
            year = year or self.cm.ph.getSearchGroups(str(ld.get("datePublished", "") or ld.get("startDate", "")), r"(\d{4})")[0]
            image = ld.get("image")
            if isinstance(image, list) and image:
                image = image[0]
            if isinstance(image, str):
                icon = image
        if year:
            info["year"] = year
        meta = {}
        try:
            if imdb:
                meta = getMetaByImdbId(mediaType, imdb)
            if not meta and info.get("original_title"):
                meta = getMeta(mediaType, info["original_title"], year)
            if not meta:
                meta = getItemMeta(dict(cItem, meta_type=mediaType, meta_title=title, meta_year=year))
        except Exception:
            printExc()
        meta = meta or {}
        # the site's names only when the services have none (the INFO window shows them once)
        for siteKey, metaKey in (("actors", "cast"), ("director", "directors")):
            if metaKey in meta.get("info", {}):
                info.pop(siteKey, None)
        # the site's poster first: Cinemeta's (metahub) answers 404 for new titles
        poster = cItem.get("icon", "") or icon
        return metaArticle(cItem, dict(meta, poster="") if poster else meta, story=text, poster=poster, info=info)

    def handleService(self, index, refresh=0, searchPattern="", searchType=""):
        CBaseHostClass.handleService(self, index, refresh, searchPattern, searchType)
        if isJumpItem(self.currItem):
            self.currItem = jumpTarget(self, self.currItem)
        name = self.currItem.get("name", "")
        category = self.currItem.get("category", "")
        printDBG("handleService start\nhandleService: name[%s], category[%s] " % (name, category))
        self.currList = []
        if name is None:
            self.listsTab(self.MENU, {"name": "category"})
        elif category == "list_filter":
            self.listFilter(self.currItem)
        elif category == "list_items":
            self.listItems(self.currItem)
        elif category == "list_episodes_new":
            self.listNewEpisodes(self.currItem)
        elif category == "dp_series":
            self.listSeasons(self.currItem)
        elif category == "dp_season":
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
        CHostBase.__init__(self, DizipalOrjinal(), True, [])
        self.cachedRet = None
        self.refreshAfterWatchedFlagChange = False
        self.watchedHelper = IPTVWatchedHelper("dizipalorjinal")

    def withArticleContent(self, cItem):
        return cItem.get("category", "") in ("video", "episode", "dp_series", "dp_season")
