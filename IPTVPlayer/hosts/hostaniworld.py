# -*- coding: utf-8 -*-
LAST_MODIFIED = "01.01.2027"
# 02.02.2026 - Mr.X
#   - search: no crash on an empty / non-JSON ajax answer, only series links (no season / episode / page links)
#   - "All" (2500+ series) and "Latest episodes" are paged here (100 rows), genre / A-Z lists use the site's
#     pages with First page / Jump / Next page (last page from the pager)
#   - series -> seasons ("Filme" included) -> episodes; watched flag (stable page-path keys, series -> season ->
#     episode), downloaded flag on the episode url, favourites, name normalisation ("Show - SxxExx"), sidecar,
#     INFO via moviemeta (the series' IMDb id) + the site's description / cast / episode synopsis
import os
import re

from Components.config import config
from Plugins.Extensions.IPTVPlayer.components.captcha_helper import CaptchaHelper
from Plugins.Extensions.IPTVPlayer.components.ihost import CBaseHostClass, CHostBase
from Plugins.Extensions.IPTVPlayer.components.iptvconfigmenu import IsMediaNamingNormalized, IsSidecarEnabled
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import SetIPTVPlayerLastHostError
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _
from Plugins.Extensions.IPTVPlayer.libs.e2ijson import loads as json_loads
from Plugins.Extensions.IPTVPlayer.libs.moviemeta import getMeta, getMetaByImdbId
from Plugins.Extensions.IPTVPlayer.libs.urlmetahelper import applySidecarToLinks, buildSidecarFromItem, decorateResolvedLinkItems, sidecarFromUrlMeta, sidecarMetaQuery
from Plugins.Extensions.IPTVPlayer.libs.urlparserhelper import altchaPayload
from Plugins.Extensions.IPTVPlayer.p2p3.UrlLib import urllib_quote_plus, urllib_unquote
from Plugins.Extensions.IPTVPlayer.tools.iptvnaming import formatSxxExx
from Plugins.Extensions.IPTVPlayer.tools.iptvpaging import addPagingItems, isJumpItem, jumpTarget, stripPagerKeys
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc
from Plugins.Extensions.IPTVPlayer.tools.iptvtypes import strwithmeta
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedfoldermixin import GenericFolderWatchedHostMixin, GenericFolderWatchedScraperMixin
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedhelper import IPTVWatchedHelper


def GetConfigList():
    return []


def gettytul():
    return "https://aniworld.to/"


PAGE_SIZE = 100  # rows per page of the lists the site sends in one piece
LANG_CODES = {"deutsch": "DE", "englisch": "EN", "japanisch": "JPN"}


class AniWorld(GenericFolderWatchedScraperMixin, CBaseHostClass, CaptchaHelper):
    USE_CF_PROTECTION = True

    FAV_FIELDS = ("name", "category", "type", "url", "title", "icon", "desc", "s_title", "s_season", "s_episode", "s_url",
                  "meta_type", "meta_title", "meta_year")

    def __init__(self):
        CBaseHostClass.__init__(self, {"history": "AniWorld", "cookie": "AniWorld.cookie"})
        self.HEADER = self.cm.getDefaultHeader(browser="chrome")
        self.defaultParams = {"header": self.HEADER, "use_cookie": True, "load_cookie": True, "save_cookie": True, "cookiefile": self.COOKIE_FILE}
        self.MAIN_URL = gettytul()
        self.DEFAULT_ICON_URL = self.getFullUrl("apple-touch-icon.png")
        self.MENU = [
            {"category": "list_shelf", "title": _("New"), "shelf": "Neu auf AniWorld"},
            {"category": "list_popular", "title": _("Popular"), "url": self.getFullUrl("beliebte-animes")},
            {"category": "list_newepisodes", "title": _("Latest episodes"), "url": self.getFullUrl("neue-episoden")},
            {"category": "list_items", "title": _("All"), "url": self.getFullUrl("animes")},
            {"category": "list_az", "title": _("A-Z")},
            {"category": "list_genres", "title": _("Genres"), "url": self.getFullUrl("beliebte-animes")}] + self.searchItems()
        self.watchedHelper = IPTVWatchedHelper("aniworld")
        self.wfInitFolderCache()
        self.listCache = {}

    ###################################################
    # helpers
    ###################################################
    def getFullIconUrl(self, url, currUrl=None):
        # the covers sit behind the same bot check as the pages: they need its cookies and User-Agent
        url = CBaseHostClass.getFullIconUrl(self, url, currUrl)
        if not url.startswith("http") or "aniworld" not in self.up.getDomain(url):
            return url
        return strwithmeta(url, {"Cookie": self._cookieHeader(), "User-Agent": self.HEADER.get("User-Agent")})

    def _cookieHeader(self):
        # read again only when the cookie file changes (this runs for every row)
        try:
            stat = os.stat(self.COOKIE_FILE)
            key = (stat.st_mtime, stat.st_size)
        except OSError:
            key = None  # getCookieHeader logs a traceback for a cookie file that does not exist yet
        cache = getattr(self, "_cookieCache", None)
        if cache is None or cache[0] != key:
            cache = self._cookieCache = (key, self.cm.getCookieHeader(self.COOKIE_FILE) if key is not None else "")
        return cache[1]

    @staticmethod
    def _path(url):
        # domain independent identity of a page; the series pages moved from /anime/stream/<name> to /anime/<name>
        # (12.2026), the old form stays the key so the watched flags set before keep working
        path = re.sub(r"^https?://[^/]+", "", url or "").split("?")[0].split("#")[0].rstrip("/").lower()
        return re.sub(r"^/anime/(?!stream/)", "/anime/stream/", path)

    @staticmethod
    def _seasonOf(url):
        # "staffel-3" -> 3, the films ("staffel-0", formerly "filme") -> 0
        num = re.search(r"/staffel-(\d+)", url or "")
        return int(num.group(1)) if num else 0

    @staticmethod
    def _seriesUrlOf(url):
        return re.sub(r"/(?:staffel-\d+|filme)(?:/.*)?$", "", url or "")

    def getFavouriteData(self, cItem):
        if cItem.get("category") in ("aw_video", "aw_series", "aw_season"):
            return self.getFavouriteFieldsData(cItem)
        return CBaseHostClass.getFavouriteData(self, cItem)

    ###################################################
    # watched flag
    ###################################################
    def _getWatchedKeyForItem(self, cItem):
        try:
            if not isinstance(cItem, dict):
                return ""
            prefix = {"aw_video": "video", "aw_series": "series", "aw_season": "season"}.get(cItem.get("category", ""), "")
            path = self._path(cItem.get("url", "")) if prefix else ""
            return "%s:%s" % (prefix, path) if path else ""
        except Exception:
            printExc()
        return ""

    ###################################################
    # lists
    ###################################################
    def _seriesParams(self, cItem, url, title, icon="", desc=""):
        params = stripPagerKeys(dict(cItem), ("base_url", "shelf", "section"))
        params.update({"name": "category", "good_for_fav": True, "category": "aw_series", "title": title, "url": self._seriesUrlOf(url), "icon": icon, "desc": desc,
                       "s_title": title, "s_url": self._seriesUrlOf(url), "meta_type": "tv", "meta_title": title})
        for key in ("s_season", "s_episode", "meta_year"):
            params.pop(key, None)
        return params

    def _addSeries(self, cItem, items):
        for item in items:
            self.addDir(self._seriesParams(cItem, item["url"], item["title"], self.getFullIconUrl(item.get("icon", "")), item.get("desc", "")))

    def _cardIcon(self, item):
        # the covers load lazily: data-src, else a src that is not the placeholder gif
        return self.cm.ph.getSearchGroups(item, 'data-src="([^"]+)')[0] or self.cm.ph.getSearchGroups(item, r'<img\b[^>]*?\ssrc="(?!data:)([^"]+)')[0]

    def _parseCards(self, data):
        # the cover cards of the genre / A-Z pages, the popular rows and the search results
        items = []
        seen = set()
        for item in re.findall(r'(?s)<a [^>]*href="(?:https?://[^/"]+)?/anime/[^"]+"[^>]*class="[^"]*(?:show-card|show-cover)[^"]*".*?</a>(?:\s*<div class="card-body.*?</div>)?', data):
            url = self.getFullUrl(self.cm.ph.getSearchGroups(item, 'href="([^"]+)')[0])
            title = self.cleanHtmlStr(self.cm.ph.getSearchGroups(item, 'alt="([^"]+)')[0] or self.cm.ph.getSearchGroups(item, r'show-title[^>]*title="([^"]+)')[0])
            if not url or not title or url in seen:
                continue
            seen.add(url)
            items.append({"url": url, "title": title, "icon": self._cardIcon(item)})
        return items

    def _parseSeriesIndex(self, data):
        # /animes: every series as a text link, grouped by letter
        items = []
        seen = set()
        for item in self.cm.ph.getAllItemsBeetwenMarkers(data, 'class="series-item"', "</li>"):
            url = self.getFullUrl(self.cm.ph.getSearchGroups(item, 'href="([^"]+)')[0])
            title = self.cleanHtmlStr(self.cm.ph.getSearchGroups(item, r"<a[^>]*>([^<]+)</a>")[0])
            if url and title and url not in seen:
                seen.add(url)
                items.append({"url": url, "title": title})
        return items

    def _cachedList(self, url, parser):
        # lists the site sends in one piece are read once per session folder and paged here
        if url not in self.listCache:
            sts, data = self.getPage(url)
            if not sts:
                return []
            self.listCache = {url: parser(data)}
        return self.listCache.get(url, [])

    def listItems(self, cItem):
        page = max(1, int(cItem.get("page", 1) or 1))
        baseUrl = cItem.get("base_url") or cItem["url"]
        printDBG("AniWorld.listItems [%s] page %d" % (baseUrl, page))
        listItem = dict(cItem)
        listItem.update({"category": "list_items", "base_url": baseUrl, "url": baseUrl})
        if re.search(r"/animes/?(?:\?|$)", baseUrl):
            items = self._cachedList(baseUrl, self._parseSeriesIndex)
            start = (page - 1) * PAGE_SIZE
            self._addSeries(cItem, items[start:start + PAGE_SIZE])
            lastPage = (len(items) + PAGE_SIZE - 1) // PAGE_SIZE
            addPagingItems(self, listItem, page, page < lastPage, lastPage, baseUrl)
            return
        url = baseUrl if page <= 1 else "%s%spage=%d" % (baseUrl, "&" if "?" in baseUrl else "?", page)
        sts, data = self.getPage(url)
        if not sts:
            return
        items = self._parseCards(data)
        self._addSeries(cItem, items)
        nums = [int(n) for n in re.findall(r'href="[^"]*[?&]page=(\d+)', data)]
        lastPage = max(nums + [page])
        addPagingItems(self, listItem, page, bool(items) and lastPage > page, lastPage, "%s%spage={page}" % (baseUrl, "&" if "?" in baseUrl else "?"))

    def listAZ(self, cItem):
        for letter in ["0-9"] + [chr(c) for c in range(ord("A"), ord("Z") + 1)]:
            params = dict(cItem)
            params.update({"good_for_fav": True, "category": "list_items", "title": letter, "url": self.getFullUrl("katalog/" + letter)})
            self.addDir(params)

    def _sections(self, data, tags="23"):
        # (title, block) of the page parts under each <h2>/<h3> heading
        heads = [(m.start(), self.cleanHtmlStr(m.group(1))) for m in re.finditer(r"(?s)<h[%s][^>]*>(.*?)</h[%s]>" % (tags, tags), data)]
        heads.append((len(data), ""))
        return [(title, data[start:end]) for (start, title), (end, _t) in zip(heads, heads[1:]) if title]

    def listGenres(self, cItem):
        # /beliebte-animes: one row per genre, its heading and the link to the whole genre
        sts, data = self.getPage(cItem["url"])
        if not sts:
            return
        seen = set()
        for title, block in self._sections(data, "3"):
            url = self.cm.ph.getSearchGroups(block, r'href="((?:https?://[^/"]+)?/genre/[^"?]+)"')[0]
            if not url or url in seen:
                continue
            seen.add(url)
            params = stripPagerKeys(dict(cItem), ("base_url",))
            params.update({"good_for_fav": True, "category": "list_items", "title": title, "url": self.getFullUrl(url)})
            self.addDir(params)

    def listPopular(self, cItem):
        # /beliebte-animes: "Meistgesehen gerade" and one row per genre
        sts, data = self.getPage(cItem["url"])
        if not sts:
            return
        for idx, (title, block) in enumerate(self._sections(data)):
            if not self._parseCards(block):
                continue
            title = title.split(" ", 1)[-1] if " " in title and not title[:1].isalnum() else title  # the leading emoji
            params = dict(cItem)
            params.update({"good_for_fav": False, "category": "list_popular_section", "title": title, "section": idx})
            self.addDir(params)

    def listPopularSection(self, cItem):
        sts, data = self.getPage(cItem["url"])
        if not sts:
            return
        sections = self._sections(data)
        idx = cItem.get("section", 0)
        if idx < len(sections):
            self._addSeries(cItem, self._parseCards(sections[idx][1]))

    def listShelf(self, cItem):
        # a row of the start page ("Neu auf AniWorld")
        sts, data = self.getPage(self.MAIN_URL)
        if not sts:
            return
        data = self.cm.ph.getDataBeetwenMarkers(data, 'aria-label="%s"' % cItem["shelf"], "</ul>", False)[1]
        items = []
        for item in self.cm.ph.getAllItemsBeetwenMarkers(data, "<li", "</li>"):
            url = self.getFullUrl(self.cm.ph.getSearchGroups(item, 'href="([^"]+)')[0])
            title = self.cleanHtmlStr(self.cm.ph.getSearchGroups(item, r'v2-poster__title"[^>]*>([^<]+)')[0])
            if url and title:
                items.append({"url": url, "title": title, "icon": self._cardIcon(item),
                              "desc": self.cleanHtmlStr(self.cm.ph.getSearchGroups(item, r'v2-poster__sub"[^>]*>([^<]+)')[0])})
        self._addSeries(cItem, items)

    def _seriesInfo(self, data):
        desc = self.cleanHtmlStr(self.cm.ph.getSearchGroups(data, r"(?s)data-desc-body>(.*?)</span>")[0])
        icon = self.cm.ph.getSearchGroups(data, r'data-src="(/media/images/channel/desktop/[^"]+)"')[0]
        year = self.cm.ph.getSearchGroups(data, r'href="/jahr/(\d{4})"')[0]
        imdb = self.cm.ph.getSearchGroups(data, r"imdb\.com/title/(tt\d+)")[0]
        return desc, self.getFullIconUrl(icon) if icon else "", year, imdb

    def listSeasons(self, cItem):
        printDBG("AniWorld.listSeasons [%s]" % cItem.get("url"))
        sts, data = self.getPage(cItem["url"])
        if not sts:
            return
        desc, icon, year, _imdb = self._seriesInfo(data)
        show = cItem.get("s_title") or cItem.get("title", "")
        block = self.cm.ph.getDataBeetwenMarkers(data, 'id="season-nav"', "</ul>", False)[1]
        seasons = []
        for url, num in re.findall(r'(?s)href="([^"]+)"[^>]*?data-season-pill="(\d+)"', block):
            url = self.getFullUrl(url)
            if url not in [s[1] for s in seasons]:
                seasons.append((int(num), url))
        seasons.sort(key=lambda s: (s[0] == 0, s[0]))  # films after the seasons
        for num, url in seasons:
            label = "Filme" if num == 0 else "Staffel %d" % num
            params = stripPagerKeys(dict(cItem), ("base_url", "shelf", "section"))
            params.update({"good_for_fav": True, "category": "aw_season", "title": "%s - %s" % (show, label), "url": url, "icon": icon or cItem.get("icon", ""),
                           "desc": desc or cItem.get("desc", ""), "s_title": show, "s_season": num, "s_url": self._seriesUrlOf(cItem["url"]), "meta_year": year})
            self.addDir(params)

    @staticmethod
    def _rowLanguages(item):
        # the language chips of an episode row: "DE" (dubbed), "Sub: DE" (Japanese with subtitles)
        langs = []
        for kind, name in re.findall(r'(?s)lang-chip--(dub|sub)".*?title="([^"]+)"', item):
            code = LANG_CODES.get(name.strip().lower(), name.strip())
            lang = code if kind == "dub" else "Sub: %s" % code
            if lang not in langs:
                langs.append(lang)
        return ", ".join(langs)

    def listEpisodes(self, cItem):
        printDBG("AniWorld.listEpisodes [%s]" % cItem.get("url"))
        sts, data = self.getPage(cItem["url"])
        if not sts:
            return
        normalize = IsMediaNamingNormalized()
        show = cItem.get("s_title") or cItem.get("title", "")
        season = cItem.get("s_season", self._seasonOf(cItem["url"]))
        for item in self.cm.ph.getAllItemsBeetwenMarkers(data, 'class="episode-row', "</tr>"):
            url = self.getFullUrl(self.cm.ph.getSearchGroups(item, r"location='([^']+)'")[0])
            if not url:
                continue
            nameDe = self.cleanHtmlStr(self.cm.ph.getSearchGroups(item, r'episode-title-ger"[^>]*>(.*?)</strong>')[0])
            nameEn = self.cleanHtmlStr(self.cm.ph.getSearchGroups(item, r'(?s)episode-title-eng"[^>]*>(.*?)</span>')[0])
            name = nameDe or nameEn
            episode = self.cm.ph.getSearchGroups(item, r'episode-number-cell">\s*(\d+)')[0] or self.cm.ph.getSearchGroups(url, r"/(?:episode|film)-(\d+)")[0]
            if normalize and season and episode:
                title = "%s - %s" % (show, formatSxxExx(season, episode))
            elif normalize and name:
                title = "%s - %s" % (show, name)
            else:
                label = "Film %s" % episode if not season else "%s %s" % (_("Episode"), episode)
                title = "%s - %s%s" % (cItem["title"], label, " - " + name if name else "")
            params = stripPagerKeys(dict(cItem), ("base_url", "shelf", "section"))
            params.update({"good_for_fav": True, "category": "aw_video", "title": title, "url": url, "s_title": show, "s_season": season, "s_episode": episode,
                           "desc": "[/br]".join(x for x in (name, nameEn if nameDe else "", self._rowLanguages(item)) if x)})
            self.addVideo(params)

    def _parseNewEpisodes(self, data):
        # one row per episode and language; the languages of one episode are put together
        items = []
        byUrl = {}
        for item in self.cm.ph.getAllItemsBeetwenMarkers(data, "<tr", "</tr>"):
            href = self.cm.ph.getSearchGroups(item, r'href="([^"]*/anime/[^"]+/(?:staffel-\d+/episode|filme/film)-\d+)"')[0]
            if not href:
                continue
            url = self.getFullUrl(href)
            lang = self.cleanHtmlStr(self.cm.ph.getSearchGroups(item, r'track-lang-compact"[^>]*aria-label="([^"]+)"')[0])
            row = byUrl.get(url)
            if row is None:
                badges = re.findall(r'class="badge[^"]*">([^<]+)', item)
                row = byUrl[url] = {"url": url, "show": self.cleanHtmlStr(self.cm.ph.getSearchGroups(item, r'fw-medium">([^<]+)')[0]),
                                    "se": " ".join(self.cleanHtmlStr(b) for b in badges[:2]), "date": self.cleanHtmlStr(self.cm.ph.getSearchGroups(item, r'text-white">([^<]+)')[0]),
                                    "langs": []}
                items.append(row)
            if lang and lang not in row["langs"]:
                row["langs"].append(lang)
        return [row for row in items if row["show"]]

    def listNewEpisodes(self, cItem):
        page = max(1, int(cItem.get("page", 1) or 1))
        baseUrl = cItem.get("base_url") or cItem.get("url") or self.getFullUrl("neue-episoden")
        printDBG("AniWorld.listNewEpisodes page %d" % page)
        normalize = IsMediaNamingNormalized()
        items = self._cachedList(baseUrl, self._parseNewEpisodes)
        start = (page - 1) * PAGE_SIZE
        for item in items[start:start + PAGE_SIZE]:
            url = item["url"]
            season, episode = self._seasonOf(url), self.cm.ph.getSearchGroups(url, r"/(?:episode|film)-(\d+)")[0]
            if not season and episode:  # season 0 holds the films ("Film 23" as in the episode list)
                title = "%s - Film %s" % (item["show"], episode)
            elif normalize and season and episode:
                title = "%s - %s" % (item["show"], formatSxxExx(season, episode))
            else:
                title = " - ".join(x for x in (item["show"], item["se"]) if x)
            params = stripPagerKeys(dict(cItem), ("base_url",))
            params.update({"good_for_fav": True, "category": "aw_video", "title": title, "url": url, "desc": "[/br]".join(x for x in (item["date"], ", ".join(item["langs"])) if x),
                           "s_title": item["show"], "s_season": season, "s_episode": episode, "s_url": self._seriesUrlOf(url), "meta_type": "tv", "meta_title": item["show"]})
            self.addVideo(params)
        lastPage = (len(items) + PAGE_SIZE - 1) // PAGE_SIZE
        listItem = dict(cItem)
        listItem.update({"category": "list_newepisodes", "base_url": baseUrl, "url": baseUrl})
        addPagingItems(self, listItem, page, page < lastPage, lastPage, baseUrl)

    def listSearchResult(self, cItem, searchPattern, searchType):
        printDBG("AniWorld.listSearchResult [%s]" % searchPattern)
        searchPattern = (searchPattern or "").strip()
        if not searchPattern:
            return
        sts, data = self.getPage(self.getFullUrl("suche?term=%s" % urllib_quote_plus(searchPattern)))
        if not sts:
            return
        # only the "Animes" block (the page also lists episodes, news and FAQs)
        block = self.cm.ph.getDataBeetwenMarkers(data, 'id="search-block-shows"', "</section>", False)[1]
        cItem = dict(cItem)
        cItem["name"] = "category"
        self._addSeries(cItem, self._parseCards(block))

    ###################################################
    # links
    ###################################################
    def _releaseNote(self, data):
        # an episode that is not out yet: "Diese Episode wurde noch nicht veröffentlicht. Erwartete Veröffentlichung: <date>"
        stage = self.cm.ph.getDataBeetwenMarkers(data, 'class="episode-layout__stage', "</section>", False)[1]
        alert = self.cm.ph.getSearchGroups(stage, r'(?s)<div class="alert alert-warning[^>]*>(.*?)</div>')[0]
        date = self.cleanHtmlStr(self.cm.ph.getSearchGroups(alert, r"(?s)<small[^>]*>([^<]*\d{2}\.\d{2}\.\d{4}.*?)</small>")[0])
        # the heading without its warning sign, which the skin fonts do not have
        head = re.sub(r"^[^A-Za-z]+", "", self.cleanHtmlStr(self.cm.ph.getSearchGroups(alert, r"(?s)<strong>(.*?)</strong>")[0]))
        return [head, date] if date else []

    def getLinksForVideo(self, cItem):
        printDBG("AniWorld.getLinksForVideo [%s]" % cItem.get("url"))
        urltab = []
        sts, data = self.getPage(cItem["url"])
        if not sts:
            return []
        # the INFO lookup: always a series, the page's IMDb id / year
        _desc, _icon, year, imdb = self._seriesInfo(data)
        metaQuery = sidecarMetaQuery("tv", cItem.get("s_title") or cItem.get("meta_title"), year, imdb, skip=())
        block = self.cm.ph.getDataBeetwenMarkers(data, 'id="episode-links"', "</article>", False)[1]
        for url, hoster, lang in re.findall(r'(?s)data-play-url="([^"]+)".*?data-provider-name="([^"]+)".*?data-language-label="([^"]+)"', block):
            name = "%s (%s)" % (self.cleanHtmlStr(hoster), self.cleanHtmlStr(lang))
            urltab.append({"name": name, "url": strwithmeta(self.getFullUrl(url.replace("&amp;", "&")), {"Referer": cItem["url"]}), "need_resolve": 1})
        if not urltab:
            SetIPTVPlayerLastHostError("\n".join(self._releaseNote(data)) or _("No stream available"))
            return []
        return applySidecarToLinks(urltab, buildSidecarFromItem(cItem, IsSidecarEnabled(), "", metaQuery))

    def _passGate(self, playUrl, pageUrl):
        # the play link (/r?t=...) answers a "frameBridge" page instead of the redirect: the site's player form posts the
        # link token back to /r with its CSRF token and a solved Cloudflare Turnstile (+ ALTCHA on the "turnstile_altcha"
        # tier); the answer is the redirect to the hoster. "" when the gate is not passed.
        sts, data = self.getPage(pageUrl)
        if not sts:
            return ""
        gate = self.cm.ph.getSearchGroups(data, r'(<div[^>]+id="episode-redirect-gate-root"[^>]*>)')[0]
        form = self.cm.ph.getDataBeetwenMarkers(data, 'id="player-prepare-form"', "</form>", False)[1]
        csrf = self.cm.ph.getSearchGroups(form, r'name="_token"\s+value="([^"]+)"')[0]
        tier = self.cm.ph.getSearchGroups(gate, r'data-redirect-gate-tier="([^"]*)"')[0] or "none"
        sitekey = self.cm.ph.getSearchGroups(gate, r'data-turnstile-sitekey="([^"]+)"')[0]
        token = self.cm.ph.getSearchGroups(playUrl, r"[?&]t=([^&]+)")[0]
        printDBG("AniWorld._passGate tier[%s] sitekey[%s] csrf[%s]" % (tier, sitekey, bool(csrf)))
        if not csrf or not token:
            return ""
        post = {"_token": csrf, "t": urllib_unquote(token)}
        if sitekey and tier != "none":
            # no captcha service set ("Auto"): MyE2i, else the user only gets a wiki hint
            bypass = config.plugins.iptvplayer.captcha_bypass.value or "mye2i"
            answer = self.processCaptcha(sitekey, pageUrl, bypassCaptchaService=bypass, captchaType="cf_re")[0]
            if not answer:
                SetIPTVPlayerLastHostError(_("Captcha was not entered."))
                return ""
            post["cf-turnstile-response"] = answer
        if "altcha" in tier:
            challengeUrl = self.cm.ph.getSearchGroups(gate, r'data-altcha-challenge-url="([^"]+)"')[0]
            challenge = None
            if challengeUrl:
                params = dict(self.defaultParams, header=dict(self.HEADER, Referer=pageUrl, Accept="application/json"))
                sts, challenge = self.cm.getPage(self.getFullUrl(challengeUrl.replace("&amp;", "&")), params)
                try:
                    challenge = json_loads(challenge) if sts else None
                except Exception:
                    challenge = None
            payload = altchaPayload(challenge) if isinstance(challenge, dict) else ""
            if payload:
                post["altcha"] = payload
        params = dict(self.defaultParams, header=dict(self.HEADER, Referer=pageUrl, Origin=self.getMainUrl().rstrip("/")))
        params["no_redirection"] = True
        sts, data = self.cm.getPage(self.getFullUrl("r"), params, post)
        location = self.cm.meta.get("location", "")
        printDBG("AniWorld._passGate status[%s] location[%s]" % (self.cm.meta.get("status_code"), location))
        if location and self.cm.isValidUrl(location) and "aniworld" not in self.up.getDomain(location):
            return location
        if sts and "frameBridge" in data:
            err = self.cm.ph.getSearchGroups(data, r'var err\s*=\s*"([^"]+)"')[0]
            printDBG("AniWorld._passGate refused [%s]" % err)
        SetIPTVPlayerLastHostError(_("It looks like some kind of protection. Try again later."))
        return ""

    def getVideoLinks(self, url):
        printDBG("AniWorld.getVideoLinks [%s]" % url)
        url = strwithmeta(url)
        sidecar = sidecarFromUrlMeta(url, IsSidecarEnabled())
        pageUrl = url.meta.get("Referer", "")
        params = dict(self.defaultParams, header=dict(self.HEADER, Referer=pageUrl or self.MAIN_URL))
        params["no_redirection"] = True
        sts, data = self.cm.getPage(str(url), params)
        location = self.cm.meta.get("location", "")
        if not (location and self.cm.isValidUrl(location) and "aniworld" not in self.up.getDomain(location)):
            location = ""
            if sts and "frameBridge" in (data or "") and pageUrl:
                location = self._passGate(str(url), pageUrl)
        if location:
            return decorateResolvedLinkItems(self.up.getVideoLinkExt(location), sidecar)
        return []

    ###################################################
    # INFO
    ###################################################
    def getArticleContent(self, cItem):
        printDBG("AniWorld.getArticleContent [%s]" % cItem.get("url"))
        sts, data = self.getPage(cItem["url"])
        if not sts:
            data = ""
        desc, icon, year, imdb = self._seriesInfo(data)
        info = {}
        if year:
            info["year"] = year
        fields = {"country": "Land", "director": "Regisseur", "actors": "Besetzung", "production": "Produzent"}
        for key, label in fields.items():
            block = self.cm.ph.getSearchGroups(data, r"(?s)<strong[^>]*>%s:</strong>(.*?)</li>" % label)[0]
            value = [self.cleanHtmlStr(v) for v in re.findall(r"<a[^>]*>([^<]+)</a>", block)]
            if value:
                info[key] = ", ".join(value[:6])
        meta = {}
        try:
            if imdb:
                meta = getMetaByImdbId("tv", imdb)
            if not meta and (cItem.get("s_title") or cItem.get("meta_title")):
                meta = getMeta("tv", cItem.get("s_title") or cItem.get("meta_title"), year)
        except Exception:
            printExc()
        info.update(meta.get("info", {}))
        text = desc or meta.get("plot", "") or cItem.get("desc", "")
        if cItem.get("category") == "aw_video":
            epTitle = self.cleanHtmlStr(self.cm.ph.getSearchGroups(data, r'(?s)episode-title__main">(.*?)</span>')[0])
            epDesc = self.cleanHtmlStr(self.cm.ph.getSearchGroups(data, r'(?s)<div class="small text-body lh-lg mb-3">(.*?)</div>')[0])
            # a new episode often has no synopsis yet: then the series' one below its title
            text = "[/br]".join(x for x in [epTitle] + self._releaseNote(data) + [epDesc or text] if x)
        icon = icon or meta.get("poster") or cItem.get("icon", "")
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
        printDBG("AniWorld.handleService name[%s] category[%s]" % (name, category))
        self.currList = []
        if name is None:
            self.listsTab(self.MENU, {"name": "category"})
        elif category == "list_items":
            self.listItems(self.currItem)
        elif category in ("aw_series", "list_seasons"):
            self.listSeasons(self.currItem)
        elif category in ("aw_season", "list_episodes"):
            self.listEpisodes(self.currItem)
        elif category == "list_az":
            self.listAZ(self.currItem)
        elif category == "list_genres":
            self.listGenres(self.currItem)
        elif category == "list_popular":
            self.listPopular(self.currItem)
        elif category == "list_popular_section":
            self.listPopularSection(self.currItem)
        elif category == "list_shelf":
            self.listShelf(self.currItem)
        elif category == "list_newepisodes":
            self.listNewEpisodes(self.currItem)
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
        CHostBase.__init__(self, AniWorld(), True, [])
        self.cachedRet = None
        self.refreshAfterWatchedFlagChange = False
        self.watchedHelper = IPTVWatchedHelper("aniworld")

    def withArticleContent(self, cItem):
        return cItem.get("category", "") in ("aw_video", "aw_series", "aw_season")
