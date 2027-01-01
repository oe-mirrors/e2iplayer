# -*- coding: utf-8 -*-
LAST_MODIFIED = "01.01.2027"
# 18.10.2026 - new host (rewrite of the old Backup host)
#   lists: Latest / Popular / Kino pages (static), All films / series / documentaries and genres through
#   POST /aGET/List/ (First / Jump / Next page), search; series: season folder -> episodes
#   streams: /aGET/Mirror/ -> /redirect/<id> is a verification page of the site (pictures, questions), answered by the
#   user in the browser (MyE2i, _passGate); a solved mirror is kept for the session. The id is tied to the visitor's
#   IP (with IPv6 box and browser differ: "IP denied."), so the browser opens /aGET/Mirror/ itself
import json
import re
import time

from Plugins.Extensions.IPTVPlayer.components.ihost import CBaseHostClass, CHostBase
from Plugins.Extensions.IPTVPlayer.components.iptvconfigmenu import IsMediaNamingNormalized, IsSidecarEnabled
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import SetIPTVPlayerLastHostError
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _
from Plugins.Extensions.IPTVPlayer.libs.moviemeta import getMeta
from Plugins.Extensions.IPTVPlayer.libs.urlmetahelper import applySidecarToLinks, buildSidecarFromItem, decorateResolvedLinkItems, sidecarFromUrlMeta, sidecarMetaQuery
from Plugins.Extensions.IPTVPlayer.p2p3.manipulateStrings import ensure_str_deep
from Plugins.Extensions.IPTVPlayer.p2p3.UrlLib import urllib_quote_plus
from Plugins.Extensions.IPTVPlayer.tools.iptvnaming import formatSxxExx
from Plugins.Extensions.IPTVPlayer.tools.iptvpaging import addPagingItems, isJumpItem, jumpTarget
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import b64Decode, printDBG, printExc
from Plugins.Extensions.IPTVPlayer.tools.iptvtypes import strwithmeta
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedfoldermixin import GenericFolderWatchedHostMixin, GenericFolderWatchedScraperMixin
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedhelper import IPTVWatchedHelper


def _jsonLoads(text):
    # stdlib json gives unicode on Python 2 - as UTF-8 str like the rest of the host's texts
    return ensure_str_deep(json.loads(text))


def GetConfigList():
    return []


def gettytul():
    return "https://kinox.to/"


LIST_PAGE_SIZE = 60
# /gr/sys/lng/<id>.png (from /Options.html)
LANGS = {"1": "Deutsch", "2": "Englisch", "4": "Chinesisch", "5": "Spanisch", "6": "Französisch", "7": "Türkisch", "8": "Japanisch",
         "9": "Arabisch", "11": "Italienisch", "12": "Kroatisch", "13": "Serbisch", "14": "Bosnisch", "15": "Deutsch / Englisch",
         "16": "Niederländisch", "17": "Koreanisch", "24": "Griechisch", "25": "Russisch", "26": "Indisch"}

# MyE2i job: the browser opens the mirror's AJAX answer and goes on to the /redirect/<id> in it ("open", MyE2i 1.27),
# the user answers that verification page, the browser then lands on the hoster's page - its address (the first one that
# is not kinox) comes back
NAV_JOB = {"selector": "", "attr": "href", "load": 1, "open": r"/redirect/[0-9A-Za-z]+\?t=\d+", "pattern": r"^https?://(?!(?:[^/?#]*\.)?kinox\.)[^/?#]+/[^?#]*[A-Za-z0-9]"}


class Kinox(GenericFolderWatchedScraperMixin, CBaseHostClass):
    def __init__(self):
        CBaseHostClass.__init__(self, {"history": "kinox", "cookie": "kinox.cookie"})
        self.HEADER = self.cm.getDefaultHeader()
        self.defaultParams = {"header": self.HEADER, "use_cookie": True, "load_cookie": True, "save_cookie": True, "cookiefile": self.COOKIE_FILE}
        self.MAIN_URL = gettytul()
        self.MENU = [{"category": "list_menu", "title": _("Movies"), "f_type": "movie", "pages": (("Kino-filme.html", _("Cinema movies")), ("Latest-Filme.html", _("Latest")), ("Popular-Filme.html", _("Popular")), ("All-Filme.html", _("All")))},
                     {"category": "list_menu", "title": _("Series"), "f_type": "series", "pages": (("Latest-TVSerien.html", _("Latest")), ("Popular-TVSerien.html", _("Popular")), ("Fernseh-TVSerien.html", _("All")))},
                     {"category": "list_menu", "title": _("Documentaries"), "f_type": "documentation", "pages": (("Latest-Dokumentationen.html", _("Latest")), ("Popular-Dokumentationen.html", _("Popular")), ("Alle-Dokumentationen.html", _("All")))},
                     {"category": "list_genres", "title": _("Genres"), "url": self.getFullUrl("Genre.html")}] + self.searchItems()
        self.solvedLinks = {}
        self.watchedHelper = IPTVWatchedHelper("kinox")
        self.wfInitFolderCache()

    def getPage(self, baseUrl, addParams=None, post_data=None):
        if addParams is None:
            addParams = dict(self.defaultParams)
        sts, data = self.cm.getPageCFProtection(baseUrl.split("#", 1)[0], addParams, post_data)
        # 11.2026: every page of kinox.to is only <meta refresh url=https://kion.ru> (a foreign service, no kinox mirror)
        if sts and len(data) < 500:
            away = self.cm.ph.getSearchGroups(data, r"""http-equiv=["']refresh["'][^>]+url=(https?://[^"'>]+)""")[0]
            if away and "kinox" not in away:
                printDBG("Kinox.getPage [%s] -> refresh to [%s]" % (baseUrl, away))
                SetIPTVPlayerLastHostError("kinox.to is offline at the moment - the site only forwards to %s." % self.cm.getBaseUrl(away, True))
                return False, None
        return sts, data

    ###################################################
    # watched flag
    ###################################################
    def _getWatchedKeyForItem(self, cItem):
        try:
            if not isinstance(cItem, dict):
                return ""
            prefix = {"video": "video", "list_seasons": "series", "explore_item": "series", "list_episodes": "season"}.get(cItem.get("category", ""), "")
            url = re.sub(r"^https?://[^/]+", "", str(cItem.get("url", "") or "").strip())
            return "%s:%s" % (prefix, url) if (prefix and url) else ""
        except Exception:
            printExc()
        return ""

    ###################################################
    # lists
    ###################################################
    def listMenu(self, cItem):
        for page, title in cItem.get("pages", ()):
            self.addDir({"name": "category", "good_for_fav": True, "category": "list_items", "title": title, "url": self.getFullUrl(page), "f_type": cItem.get("f_type", "")})

    def listGenres(self, cItem):
        printDBG("Kinox.listGenres")
        sts, data = self.getPage(cItem["url"])
        if not sts:
            return
        seen = set()
        for url, title in re.findall(r'href="(/Genre/[^"]+)"[^>]*>([^<]+)<', data):
            title = self.cleanHtmlStr(title)
            if url in seen or not title:
                continue
            seen.add(url)
            self.addDir({"name": "category", "good_for_fav": True, "category": "list_items", "title": title, "url": self.getFullUrl(url)})

    def _addRows(self, data, fType):
        count = 0
        for item in data.split("<div onclick=\"location.href='")[1:]:
            path = item.split("'", 1)[0]
            if not path.startswith("/Stream/") or path == "/Stream/.html":
                continue
            title = self.cleanHtmlStr(self.cm.ph.getSearchGroups(item, r'<a title="([^"]*)"')[0]) or \
                self.cleanHtmlStr(self.cm.ph.getSearchGroups(item, r"<h1>(.*?)</h1>")[0])
            if not title:
                continue
            count += 1
            url = self.getFullUrl(path)
            icon = self.getFullIconUrl(self.cm.ph.getSearchGroups(item, r'<img[^>]+src="([^"]+\.(?:jpe?g|png|webp))"')[0])
            lang = LANGS.get(self.cm.ph.getSearchGroups(item, r"/lng/(\d+)\.png")[0], "")
            genres = ", ".join(self.cleanHtmlStr(g) for g in re.findall(r'href="/Genre/[^"]+"[^>]*>([^<]+)<', item))
            rating = self.cleanHtmlStr(self.cm.ph.getSearchGroups(item, r"IMDb:</b>\s*([0-9.]+)\s*/")[0])
            descLine = " | ".join(x for x in (lang, genres, "IMDb %s" % rating if rating else "") if x)
            desc = self.cleanHtmlStr(self.cm.ph.getSearchGroups(item, r'(?s)class="Descriptor">(.*?)</div>')[0])
            if descLine:
                desc = "%s[/br]%s" % (descLine, desc) if desc else descLine
            params = {"name": "category", "good_for_fav": True, "url": url, "icon": icon, "desc": desc, "title": title, "meta_title": title}
            if fType == "series":
                params.update({"category": "list_seasons", "meta_type": "tv"})
                self.addDir(params)
            elif fType in ("movie", "documentation"):
                params.update({"category": "video", "meta_type": "movie"})
                self.addVideo(params)
            else:
                # search / genres: the row does not say whether it is a film or a series
                params.update({"category": "explore_item"})
                self.addDir(params)
        return count

    def listItems(self, cItem):
        printDBG("Kinox.listItems |%s|" % cItem)
        try:
            page = max(1, int(cItem.get("page", 1)))
        except (TypeError, ValueError):
            page = 1
        fType = cItem.get("f_type", "")
        listParams = cItem.get("list_params", "")
        if not listParams:
            sts, data = self.getPage(cItem["url"])
            if not sts:
                return
            listParams = self.cleanHtmlStr(self.cm.ph.getSearchGroups(data, r'id="ListParams" value="([^"]+)"')[0])
            if not listParams:
                # a page without paging (Latest / Popular / Kino / search)
                self._addRows(data, fType)
                return
        try:
            params = _jsonLoads(listParams)
        except Exception:
            printExc()
            return
        fType = fType or params.get("fType", "")
        params["Length"] = LIST_PAGE_SIZE
        post = {"Page": page, "Per_Page": LIST_PAGE_SIZE, "ListMode": "cover", "additional": json.dumps(params, separators=(",", ":"))}
        addParams = dict(self.defaultParams)
        addParams["header"] = dict(self.HEADER, **{"X-Requested-With": "XMLHttpRequest", "Referer": cItem["url"]})
        sts, data = self.getPage(self.getFullUrl("/aGET/List/"), addParams, post)
        if not sts:
            return
        try:
            data = _jsonLoads(data)
            total = int(data.get("Total", 0) or 0)
            content = data.get("Content") or ""
        except Exception:
            printExc()
            return
        count = self._addRows(content, fType)
        lastPage = (total + LIST_PAGE_SIZE - 1) // LIST_PAGE_SIZE
        nextItem = dict(cItem)
        nextItem["list_params"] = listParams
        addPagingItems(self, nextItem, page, bool(count) and page < lastPage, lastPage)

    def _seasons(self, data):
        # [(season, [episodes])], the base of the episode request ("?Addr=..&SeriesID=..")
        select = self.cm.ph.getDataBeetwenMarkers(data, 'id="SeasonSelection"', "</select>", False)[1]
        base = self.cm.ph.getSearchGroups(select, r'rel="([^"]+)"')[0].replace("&amp;", "&")
        seasons = []
        for num, eps in re.findall(r'<option value="(\d+)" rel="([^"]*)"', select):
            seasons.append((num, [e for e in eps.split(",") if e.strip().isdigit()]))
        return base, seasons

    def _year(self, data):
        return self.cm.ph.getSearchGroups(data, r'<span class="Year">\((\d{4})\)</span>')[0]

    def listSeasons(self, cItem):
        printDBG("Kinox.listSeasons")
        url = cItem["url"].split("#", 1)[0]
        sts, data = self.getPage(url)
        if not sts:
            return
        base, seasons = self._seasons(data)
        year = self._year(data)
        if not seasons:
            # a film or documentary (search / genre rows)
            params = dict(cItem)
            params.update({"category": "video", "url": url, "meta_type": "movie", "meta_year": year})
            if IsMediaNamingNormalized() and year and year not in params["title"]:
                params["title"] = "%s (%s)" % (params["title"], year)
            self.addVideo(params)
            return
        for num, eps in seasons:
            if not eps:
                continue
            params = dict(cItem)
            params.update({"category": "list_episodes", "good_for_fav": True, "title": "%s - %s %s" % (cItem.get("title", ""), _("Season"), num), "url": "%s#s%s" % (url, num),
                           "s_title": cItem.get("title", ""), "s_season": num, "s_episodes": ",".join(eps), "ep_base": base,
                           "meta_type": "tv", "meta_year": year})
            self.addDir(params)

    def listEpisodes(self, cItem):
        printDBG("Kinox.listEpisodes")
        url = cItem["url"].split("#", 1)[0]
        season = cItem.get("s_season") or self.cm.ph.getSearchGroups(cItem["url"], r"#s(\d+)")[0]
        eps = [e for e in cItem.get("s_episodes", "").split(",") if e]
        if not eps:
            # opened from favourites without the season data
            sts, data = self.getPage(url)
            if not sts:
                return
            eps = dict(self._seasons(data)[1]).get(season, [])
        show = cItem.get("s_title", "") or cItem.get("meta_title", "")
        normalize = IsMediaNamingNormalized()
        for ep in eps:
            title = "%s - %s" % (show, formatSxxExx(season, ep)) if normalize else "%s - %s %s, %s %s" % (show, _("Season"), season, _("Episode"), ep)
            params = dict(cItem)
            params.update({"category": "video", "good_for_fav": True, "title": title, "url": "%s#s%se%s" % (url, season, ep), "s_episode": ep})
            self.addVideo(params)

    def listSearchResult(self, cItem, searchPattern, searchType):
        printDBG("Kinox.listSearchResult cItem[%s], searchPattern[%s] searchType[%s]" % (cItem, searchPattern, searchType))
        sts, data = self.getPage(self.getFullUrl("/Search.html?q=" + urllib_quote_plus(searchPattern.strip())))
        if sts:
            self._addRows(data, "")

    ###################################################
    # links
    ###################################################
    def getLinksForVideo(self, cItem):
        printDBG("Kinox.getLinksForVideo [%s]" % cItem)
        url = cItem.get("url", "")
        pageUrl = url.split("#", 1)[0]
        se = re.search(r"#s(\d+)e(\d+)$", url)
        sts, data = self.getPage(pageUrl)
        if not sts:
            return []
        sidecarTxt = self.cleanHtmlStr(self.cm.ph.getSearchGroups(data, r'(?s)class="Descriptore">(.*?)</div>')[0]) or cItem.get("desc", "")
        year = cItem.get("meta_year", "") or self._year(data)
        if se:
            base = cItem.get("ep_base", "") or self._seasons(data)[0]
            if not base:
                return []
            addParams = dict(self.defaultParams)
            addParams["header"] = dict(self.HEADER, **{"X-Requested-With": "XMLHttpRequest", "Referer": pageUrl})
            sts, data = self.getPage(self.getFullUrl("/aGET/MirrorByEpisode/%s&Season=%s&Episode=%s" % (base, se.group(1), se.group(2))), addParams)
            if not sts:
                return []
        urltab = []
        for item in re.findall(r'(?s)<li id="Hoster_\d+"(.*?)</li>', data):
            rel = self.cm.ph.getSearchGroups(item, r'rel="([^"]+)"')[0].replace("&amp;", "&")
            name = self.cleanHtmlStr(self.cm.ph.getSearchGroups(item, r'(?s)class="Named">(.*?)</div>')[0])
            if not rel or not name:
                continue
            mirrors = self.cm.ph.getSearchGroups(item, r"Mirror</b>:\s*\d+/(\d+)")[0]
            mirrors = int(mirrors) if mirrors.isdigit() else 1
            for num in range(1, mirrors + 1):
                mRel = re.sub(r"&Mirror=\d+", "", rel) + ("&Mirror=%d" % num if mirrors > 1 else "")
                label = "%s (%d/%d)" % (name, num, mirrors) if mirrors > 1 else name
                urltab.append({"name": label, "url": strwithmeta(self.getFullUrl("/aGET/Mirror/" + mRel), {"Referer": pageUrl}), "need_resolve": 1})
        if not urltab:
            SetIPTVPlayerLastHostError(_("No stream available"))
            return []
        metaQuery = sidecarMetaQuery(cItem.get("meta_type", ""), cItem.get("meta_title", ""), year, skip=())
        return applySidecarToLinks(urltab, buildSidecarFromItem(cItem, IsSidecarEnabled(), sidecarTxt, metaQuery))

    def _passGate(self, mirrorUrl):
        # the hoster url behind the verification page of this mirror, "" when the user did not pass the verification
        url = ""
        try:
            from Plugins.Extensions.IPTVPlayer.libs.recaptcha_mye2i import UnCaptchaReCaptcha
            answer = UnCaptchaReCaptcha().processCaptcha(time.time(), mirrorUrl, captchaType="NAV", captchaData=json.dumps(NAV_JOB),
                                                         hint=_("Open the page and get the link"))
            url = _jsonLoads(b64Decode(answer)).get("url", "") if answer else ""
        except Exception:
            printExc()
        if self.cm.isValidUrl(url):
            return url
        SetIPTVPlayerLastHostError(_("The site's browser check could not be passed."))
        return ""

    def getVideoLinks(self, videoUrl):
        printDBG("Kinox.getVideoLinks [%s]" % videoUrl)
        if not self.cm.isValidUrl(videoUrl):
            return []
        sidecar = sidecarFromUrlMeta(videoUrl, IsSidecarEnabled())
        mirrorUrl = str(videoUrl)
        hosterUrl = self.solvedLinks.get(mirrorUrl, "")
        if not hosterUrl:
            referer = strwithmeta(videoUrl).meta.get("Referer", self.MAIN_URL)
            addParams = dict(self.defaultParams)
            addParams["header"] = dict(self.HEADER, **{"X-Requested-With": "XMLHttpRequest", "Referer": referer})
            sts, data = self.getPage(mirrorUrl, addParams)
            if not sts:
                return []
            try:
                answer = _jsonLoads(data)
                stream, home = answer.get("Stream", ""), answer.get("HosterHome", "")
            except Exception:
                printExc()
                return []
            gate = self.cm.ph.getSearchGroups(stream, r'src="([^"]+)"')[0].replace("\\/", "/")
            if not gate:
                return []
            gate = self.getFullUrl(gate)
            hosterUrl = self._passGate(mirrorUrl) if "/redirect/" in gate else gate
            if not hosterUrl:
                return []
            if self.up.checkHostSupport(hosterUrl) != 1:
                # the hoster sent the browser on to one of its changing domains: the same video on its main domain
                path = self.cm.ph.getSearchGroups(hosterUrl, r"^https?://[^/]+(/(?:e|d|v|embed)[/-].+)")[0]
                mainUrl = home.rstrip("/") + path
                if path and self.up.checkHostSupport(mainUrl) == 1:
                    hosterUrl = mainUrl
            if self.up.checkHostSupport(hosterUrl) == 1:  # not an advert the browser went to
                self.solvedLinks[mirrorUrl] = hosterUrl
        printDBG("Kinox.getVideoLinks hoster[%s]" % hosterUrl)
        return decorateResolvedLinkItems(self.up.getVideoLinkExt(strwithmeta(hosterUrl, {"Referer": self.MAIN_URL})), sidecar)

    ###################################################
    # INFO
    ###################################################
    def getArticleContent(self, cItem):
        printDBG("Kinox.getArticleContent [%s]" % cItem)
        info = {}
        desc = ""
        year = cItem.get("meta_year", "")
        sts, data = self.getPage(cItem.get("url", ""))
        if sts:
            desc = self.cleanHtmlStr(self.cm.ph.getSearchGroups(data, r'(?s)class="Descriptore">(.*?)</div>')[0])
            year = year or self._year(data)
            if year:
                info["year"] = year
            table = self.cm.ph.getDataBeetwenMarkers(data, 'class="CommonModuleTable"', "</table>", False)[1]
            fields = {"imdb wertung:": "imdb_rating", "genre:": "genres", "schauspieler:": "actors", "regie:": "director", "fsk:": "age_limit", "laufzeit:": "duration"}
            for label, value in re.findall(r'(?s)<td class="Label"[^>]*>(.*?)</td>\s*<td class="Value"[^>]*>(.*?)</td>', table):
                key = fields.get(self.cleanHtmlStr(label).lower(), "")
                value = self.cleanHtmlStr(re.sub(r"<div class=\"IMDBRatingLinks\".*", "", value))
                if key and value:
                    info[key] = value
        meta = {}
        mediaType = cItem.get("meta_type", "")
        if mediaType:
            try:
                meta = getMeta(mediaType, cItem.get("meta_title", ""), year)
            except Exception:
                printExc()
        info.update(meta.get("info", {}))
        for siteKey, metaKey in (("actors", "cast"), ("director", "directors")):
            if metaKey in info:
                info.pop(siteKey, None)
        plot = meta.get("plot", "")
        text = desc or cItem.get("desc", "")
        if plot and text and plot != text:
            text = "%s[/br][/br]%s" % (text, plot)
        else:
            text = text or plot
        icon = cItem.get("icon", "") or meta.get("poster", "")
        return [{"title": cItem.get("title", ""), "text": text, "images": [{"title": "", "url": icon}] if icon else [], "other_info": info}]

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
        elif category == "list_menu":
            self.listMenu(self.currItem)
        elif category == "list_genres":
            self.listGenres(self.currItem)
        elif category == "list_items":
            self.listItems(self.currItem)
        elif category in ("list_seasons", "explore_item"):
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
        CHostBase.__init__(self, Kinox(), True, [])
        self.cachedRet = None
        self.refreshAfterWatchedFlagChange = False
        self.watchedHelper = IPTVWatchedHelper("kinox")

    def withArticleContent(self, cItem):
        return cItem.get("category", "") in ["video", "list_seasons", "explore_item", "list_episodes"]
