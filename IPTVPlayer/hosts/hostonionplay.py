# -*- coding: utf-8 -*-
LAST_MODIFIED = "25.12.2026"
# onionplay.ae: English movies and series (WordPress DooPlay); its search sits behind Cloudflare, the
# sitemaps of its movies and series are searched instead
import re
import time

from Plugins.Extensions.IPTVPlayer.components.ihost import CBaseHostClass, CHostBase
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _, SetIPTVPlayerLastHostError
from Plugins.Extensions.IPTVPlayer.components.iptvconfigmenu import IsSidecarEnabled, IsMediaNamingNormalized
from Plugins.Extensions.IPTVPlayer.libs.e2ijson import loads as json_loads
from Plugins.Extensions.IPTVPlayer.libs.moviemeta import getMeta
from Plugins.Extensions.IPTVPlayer.libs.urlmetahelper import buildSidecarFromItem, applySidecarToLinks, sidecarMetaQuery
from Plugins.Extensions.IPTVPlayer.libs.urlparserhelper import getDirectM3U8Playlist
from Plugins.Extensions.IPTVPlayer.tools.iptvnaming import formatSxxExx
from Plugins.Extensions.IPTVPlayer.tools.iptvpaging import addPagingItems, isJumpItem, jumpTarget, stripPagerKeys
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc, E2ColoR
from Plugins.Extensions.IPTVPlayer.tools.iptvtypes import strwithmeta
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedhelper import IPTVWatchedHelper
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedfoldermixin import GenericFolderWatchedScraperMixin, GenericFolderWatchedHostMixin


def GetConfigList():
    return []


def gettytul():
    return "https://onionplay.ae/"


COLOR_CODE_RE = re.compile(r"\\c[0-9A-Fa-f]{8}")
PAGING_KEYS = ("base_url", "page_tpl")
# /episodes/<show>-season-2-episode-7/
EPISODE_URL_RE = re.compile(r"/episodes/[^\"'\s]*?-season-(\d+)-episode-(\d+)/?")
# var x = [n, n, ...]; x.forEach(function f(value) { y += String.fromCharCode(parseInt(value) - OFFSET); } );
DOCWRITE_RE = re.compile(r"var\s+(\w+)\s*=\s*\[([\d,\s]+)\];\s*\1\.forEach\(function\s*\w*\s*\(\w+\)\s*\{\s*\w+\s*\+=\s*String\.fromCharCode\(parseInt\(\w+\)\s*-\s*(\d+)\);?\s*\}\s*\);")
TYPE_PATHS = ("/movies/", "/series/", "/seasons/", "/episodes/")
# the sitemaps the search reads (movies-sitemap1.xml, movies-sitemap2.xml ..., tvshows-sitemap.xml)
SITEMAP_RE = re.compile(r"<loc>(https?://[^<]+/(?:movies|tvshows)-sitemap\d*\.xml)</loc>")
# the movie and series pages listed in them
SITEMAP_ITEM_RE = re.compile(r"<loc>(https?://[^<]+/(?:movies|series)/[^/<]+/?)</loc>")
SITEMAP_TTL = 3600
SEARCH_MAX = 100


def _stripColors(text):
    return COLOR_CODE_RE.sub("", text or "")


def _splitTitle(title):
    # "Ebenezer 2026" -> ("Ebenezer", "2026"); the site puts the year at the end of every title
    m = re.match(r"^(.*?)\s*\(?((?:19|20)\d{2})\)?\s*$", (title or "").strip())
    return (m.group(1).strip(" :-"), m.group(2)) if m and m.group(1).strip() else ((title or "").strip(), "")


def _displayTitle(title, year, raw, normalize):
    # normalized: "Title (2026)"; else the title as the site writes it
    return "%s (%s)" % (title, year) if normalize and year else raw


def _episodeTitle(show, season, episode, name, normalize):
    # season 0: an episode url without numbers
    if normalize and show and season:
        return "%s - %s" % (show, formatSxxExx(season, episode))
    return " - ".join(x for x in (show, "S%d E%d" % (season, episode) if season else "", name) if x)


def _decodeDocWrites(data):
    # the player block of the movie / episode pages is hidden in document.write(String.fromCharCode(...))
    out = []
    for m in DOCWRITE_RE.finditer(data or ""):
        try:
            offset = int(m.group(3))
            out.append("".join(chr(int(x) - offset) for x in m.group(2).split(",") if x.strip()))
        except (ValueError, OverflowError):
            printExc()
    return "\n".join(out)


class OnionPlay(GenericFolderWatchedScraperMixin, CBaseHostClass):

    FAV_FIELDS = ("name", "category", "type", "url", "title", "icon", "s_title", "s_season", "s_episode",
                  "meta_type", "meta_title", "meta_year")

    def __init__(self):
        CBaseHostClass.__init__(self, {"history": "onionplay", "cookie": "onionplay.cookie"})
        self.MAIN_URL = gettytul()
        self.HEADER = self.cm.getDefaultHeader(browser="chrome")
        self.defaultParams = {"header": self.HEADER, "use_cookie": True, "load_cookie": True, "save_cookie": True, "cookiefile": self.COOKIE_FILE}
        self.MENU = [
            {"category": "list_items", "title": _("Movies"), "url": self.getFullUrl("/movies/")},
            {"category": "list_items", "title": _("Series"), "url": self.getFullUrl("/series/")},
            {"category": "list_items", "title": _("New episodes"), "url": self.getFullUrl("/episodes/")},
            {"category": "op_genres", "title": _("Genres"), "url": self.MAIN_URL},
        ] + self.searchItems()
        self.watchedHelper = IPTVWatchedHelper("onionplay")
        self.wfInitFolderCache()
        # (time, [url]) of the movie and series sitemaps
        self.sitemapCache = (0, [])

    ###################################################
    # helpers
    ###################################################
    def getPage(self, url, addParams=None, post_data=None):
        params = dict(self.defaultParams)
        if addParams:
            params.update(addParams)
        return self.cm.getPage(url, params, post_data)

    def _path(self, url):
        return re.sub(r"^https?://[^/]+", "", url or "").rstrip("/").lower()

    def getFavouriteData(self, cItem):
        if cItem.get("category") in ("op_video", "op_series", "op_season"):
            return self.getFavouriteFieldsData(cItem)
        return CBaseHostClass.getFavouriteData(self, cItem)

    def _getWatchedKeyForItem(self, cItem):
        try:
            if not isinstance(cItem, dict):
                return ""
            category = cItem.get("category", "")
            prefix = {"op_video": "video", "op_series": "series", "op_season": "season"}.get(category, "")
            path = self._path(cItem.get("url", "")) if prefix else ""
            if path and category == "op_season":
                path = "%s#s%s" % (path, cItem.get("s_season", ""))
            return "%s:%s" % (prefix, path) if path else ""
        except Exception:
            printExc()
        return ""

    ###################################################
    # lists
    ###################################################
    def listGenres(self, cItem):
        sts, data = self.getPage(cItem["url"])
        if not sts:
            return
        seen = set()
        for href, label in re.findall(r'<a href="(https?://[^"]+/genre/[^"]+)"[^>]*>([^<]+)</a>', data):
            label = self.cleanHtmlStr(label)
            if not label or href in seen:
                continue
            seen.add(href)
            params = stripPagerKeys(dict(cItem), PAGING_KEYS)
            params.update({"category": "list_items", "title": label, "url": href, "good_for_fav": True})
            self.addDir(params)

    def _paging(self, data, page):
        # (url template with "{page}", last page, has a next page)
        nextUrl = self.cm.ph.getSearchGroups(data, r"data-op-page='next'\s+href=\"([^\"]+)\"")[0] or \
            self.cm.ph.getSearchGroups(data, r'<link rel="next" href="([^"]+)"')[0]
        lastPage = self.cm.ph.getSearchGroups(data, r"Page \d+ of (\d+)")[0]
        lastPage = int(lastPage) if lastPage else 0
        tpl = ""
        if nextUrl:
            tpl = re.sub(r"/page/\d+", "/page/{page}", nextUrl.replace("&#038;", "&").replace("{", "{{").replace("}", "}}"), count=1)
        return tpl, lastPage, bool(nextUrl) or lastPage > page

    def _cardTitle(self, item):
        title = self.cm.ph.getSearchGroups(item, r"(?s)<h3[^>]*>\s*<a[^>]*>(.*?)</a>")[0] or \
            self.cm.ph.getSearchGroups(item, r'(?s)<div class="title">\s*<a[^>]*>(.*?)</a>')[0] or \
            self.cm.ph.getSearchGroups(item, r'<img[^>]+alt="([^"]+)"')[0]
        return self.cleanHtmlStr(title)

    def _addCard(self, item, normalize):
        url = ""
        for href in re.findall(r'<a href="([^"]+)"', item):
            if any(p in href for p in TYPE_PATHS):
                url = href
                break
        if not url:
            return ""
        icon = self.cm.ph.getSearchGroups(item, r'<img[^>]+src="([^"]+)"')[0]
        rating = self.cleanHtmlStr(self.cm.ph.getSearchGroups(item, r'(?s)class="rating-quality">(.*?)</span>\s*</div>')[0])
        params = {"name": "category", "good_for_fav": True, "url": url, "icon": self.getFullIconUrl(icon)}
        if "/episodes/" in url:
            self._addEpisodeCard(item, url, params, normalize)
            return url
        rawTitle = self._cardTitle(item)
        if not rawTitle:
            return ""
        title, year = _splitTitle(rawTitle)
        fields = ((_("Year"), year, "cyan"), (_("Rating"), rating if rating not in ("", "0.0") else "", "green"))
        params.update({"desc": " | ".join("%s%s:%s %s" % (E2ColoR(c), label, E2ColoR("white"), v) for label, v, c in fields if v),
                       "meta_title": title, "meta_year": year})
        params["title"] = _displayTitle(title, year, rawTitle, normalize)
        if "/series/" in url or "/seasons/" in url:
            params.update({"category": "op_series", "s_title": title, "meta_type": "tv"})
            self.addDir(params)
        else:
            params.update({"category": "op_video", "meta_type": "movie"})
            self.addVideo(params)
        return url

    def _addEpisodeCard(self, item, url, params, normalize):
        show = self.cleanHtmlStr(self.cm.ph.getSearchGroups(item, r'<span[^>]+class="serie">([^<]+)<')[0])
        name = self._cardTitle(item)
        m = EPISODE_URL_RE.search(url)
        season, episode = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
        params.update({"category": "op_video", "title": _episodeTitle(show, season, episode, name, normalize), "desc": name, "s_title": show, "s_season": season, "s_episode": episode,
                       "meta_type": "tv", "meta_title": show, "meta_year": ""})
        self.addVideo(params)

    def listItems(self, cItem):
        page = cItem.get("page", 1)
        baseUrl = cItem.get("base_url") or cItem["url"]
        tpl = cItem.get("page_tpl", "")
        url = baseUrl if page <= 1 or not tpl else tpl.format(page=page)
        printDBG("OnionPlay.listItems [%s]" % url)
        sts, data = self.getPage(url)
        if not sts:
            return
        # the archive grid only: the "Featured" row above it repeats the same titles on every page
        content = data
        for marker in ('id="archive-content"', 'class="search-page"', 'class="module"'):
            idx = data.find(marker)
            if idx >= 0:
                content = data[idx:]
                break
        content = content.split('class="pagination"')[0]
        normalize = IsMediaNamingNormalized()
        seen = set()
        for item in re.split(r"<article\b", content)[1:]:
            if "post-featured-" in item[:80]:
                continue
            added = self._addCard(item.split("</article>")[0], normalize)
            if added:
                seen.add(added)
        pageTpl, lastPage, hasNext = self._paging(data, page)
        pageTpl = pageTpl or tpl
        listItem = dict(cItem)
        listItem.update({"category": "list_items", "base_url": baseUrl, "url": baseUrl, "page_tpl": pageTpl})
        addPagingItems(self, listItem, page, hasNext and bool(seen) and bool(pageTpl), lastPage, pageTpl)

    def _seasons(self, data):
        # {season: [(episode, url, name)]}; the numbers come from the episode urls
        seasons, seen = {}, set()
        # the show page writes the block with single quotes (<div id='seasons'>), the season page with double ones
        idx = max(data.find("id='seasons'"), data.find('id="seasons"'))
        block = data[idx:] if idx >= 0 else data
        for li in self.cm.ph.getAllItemsBeetwenMarkers(block, "<li", "</li>"):
            m = EPISODE_URL_RE.search(li)
            if not m:
                continue
            url = self.cm.ph.getSearchGroups(li, r"""href=["']([^"']*/episodes/[^"']+)["']""")[0]
            season, episode = int(m.group(1)), int(m.group(2))
            name = self.cleanHtmlStr(self.cm.ph.getSearchGroups(li, r"""(?s)<div class=["']episodiotitle["']>\s*<a[^>]*>(.*?)</a>""")[0])
            if url and url not in seen:
                seen.add(url)
                seasons.setdefault(season, []).append((episode, url, name))
        return seasons

    def listSeries(self, cItem):
        printDBG("OnionPlay.listSeries [%s]" % cItem.get("url", ""))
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
            params.update({"good_for_fav": True, "category": "op_season", "title": "%s - %s %d" % (show, _("Season"), season), "s_title": show, "s_season": season})
            self.addDir(params)

    def listEpisodes(self, cItem, episodes=None):
        printDBG("OnionPlay.listEpisodes [%s]" % cItem.get("url", ""))
        season = cItem.get("s_season", 1)
        if episodes is None:
            sts, data = self.getPage(cItem["url"])
            if not sts:
                return
            episodes = self._seasons(data).get(season, [])
        normalize = IsMediaNamingNormalized()
        show = cItem.get("s_title", "") or cItem.get("title", "")
        for episode, url, name in sorted(episodes):
            params = stripPagerKeys(dict(cItem), PAGING_KEYS)
            params.update({"good_for_fav": True, "category": "op_video", "title": _episodeTitle(show, season, episode, name, normalize), "url": url, "desc": name,
                           "s_title": show, "s_season": season, "s_episode": episode, "meta_type": "tv"})
            self.addVideo(params)

    def _sitemapUrls(self):
        # every movie and series address of the site (about 6500), read again after an hour
        if self.sitemapCache[1] and time.time() - self.sitemapCache[0] < SITEMAP_TTL:
            return self.sitemapCache[1]
        sts, data = self.getPage(self.getFullUrl("/sitemap_index.xml"))
        if not sts:
            return []
        urls = []
        for sitemap in SITEMAP_RE.findall(data):
            sts, data = self.getPage(sitemap)
            if sts:
                urls.extend(SITEMAP_ITEM_RE.findall(data))
        if urls:
            self.sitemapCache = (time.time(), urls)
        return urls

    def listSearchResult(self, cItem, searchPattern, searchType):
        printDBG("OnionPlay.listSearchResult [%s]" % searchPattern)
        # the site's search (?s=, /search/, its JSON search) answers every request with a Cloudflare challenge:
        # the words are looked up in the addresses of the sitemaps ("/movies/batman-forever-1995/") instead
        words = re.findall(r"[a-z0-9]+", searchPattern.lower())
        if not words:
            return
        normalize = IsMediaNamingNormalized()
        found = 0
        for url in self._sitemapUrls():
            slug = url.rstrip("/").rsplit("/", 1)[-1]
            parts = slug.split("-")
            if not all(w in parts for w in words):
                continue
            rawTitle = " ".join(p.capitalize() for p in parts)
            title, year = _splitTitle(rawTitle)
            params = stripPagerKeys(dict(cItem), PAGING_KEYS)
            params.update({"name": "category", "good_for_fav": True, "url": url, "icon": "", "desc": year,
                           "title": _displayTitle(title, year, rawTitle, normalize), "meta_title": title, "meta_year": year})
            if "/series/" in url:
                params.update({"category": "op_series", "s_title": title, "meta_type": "tv"})
                self.addDir(params)
            else:
                params.update({"category": "op_video", "meta_type": "movie"})
                self.addVideo(params)
            found += 1
            if found >= SEARCH_MAX:
                break
        if not found:
            SetIPTVPlayerLastHostError(_("No results found for: %s") % searchPattern.strip())

    ###################################################
    # links
    ###################################################
    def _siteInfo(self, data):
        story = self.cleanHtmlStr(self.cm.ph.getSearchGroups(data, r'(?s)<div class="extra_note">.*?<h2[^>]*>(.*?)</h2>')[0]) or \
            self.cleanHtmlStr(self.cm.ph.getSearchGroups(data, r'<meta name="description" content="([^"]*)"')[0])
        poster = self.cm.ph.getSearchGroups(data, r'(?s)<div class="poster">\s*<img[^>]+src="([^"]+)"')[0]
        info = {}
        extra = self.cm.ph.getDataBeetwenMarkers(data, '<div class="extra">', "</div>", False)[1]
        info["year"] = self.cm.ph.getSearchGroups(extra, r"((?:19|20)\d{2})</span>")[0]
        info["duration"] = self.cleanHtmlStr(self.cm.ph.getSearchGroups(extra, r"class='runtime'>([^<]+)<")[0])
        info["country"] = self.cleanHtmlStr(self.cm.ph.getSearchGroups(extra, r"class='country'>([^<]+)<")[0])
        info["genres"] = ", ".join(self.cleanHtmlStr(g) for g in re.findall(r'href="[^"]+/genre/[^"]+" rel="tag">([^<]+)<', data))
        info["rating"] = self.cleanHtmlStr(self.cm.ph.getSearchGroups(data, r'<b id="repimdb"><strong>([^<]+)<')[0])
        return story, poster, {k: v for k, v in info.items() if v}

    def _ajaxEmbed(self, post, nume, kind, nonce, referer):
        # DooPlay "admin_ajax" play method: {"embed_url": "...", "type": "iframe"}
        header = dict(self.HEADER)
        header.update({"Referer": referer, "Origin": self.MAIN_URL.rstrip("/"), "X-Requested-With": "XMLHttpRequest"})
        params = {"header": header}
        postData = {"action": "doo_player_ajax", "post": post, "nume": nume, "type": kind}
        if nonce:
            postData["nonce"] = nonce
        sts, data = self.getPage(self.getFullUrl("/wp-admin/admin-ajax.php"), params, postData)
        if not sts:
            return ""
        try:
            embed = json_loads(data).get("embed_url", "")
        except Exception:
            embed = ""
        if "<iframe" in (embed or ""):
            embed = self.cm.ph.getSearchGroups(embed, r'src="([^"]+)"')[0]
        return embed or ""

    def _playerRows(self, player, data, referer):
        # [(label, url)] of the DooPlay player rows: the inline iframe of the row, else admin-ajax
        rows = []
        nonce = self.cm.ph.getSearchGroups(data, r'var dtAjax = \{[^}]*"nonce":"([^"]+)"')[0]
        for li in re.findall(r"<li[^>]+class='dooplay_player_option[^']*'[^>]*>.*?</li>", player, re.S):
            nume = self.cm.ph.getSearchGroups(li, r"data-nume='([^']+)'")[0]
            # the server name without its ◎ / ◉ marks (replace, not strip: on py2 strip would take single bytes)
            server = self.cleanHtmlStr(self.cm.ph.getSearchGroups(li, r"<span class='server'>(.*?)</span>")[0])
            label = " ".join(x for x in (server.replace("◎", "").replace("◉", "").strip(),
                                         self.cleanHtmlStr(self.cm.ph.getSearchGroups(li, r"<span class='title'>(.*?)</span>")[0])) if x)
            box = self.cm.ph.getSearchGroups(player, r"(?s)<div id='source-player-%s'[^>]*>(.*?)</div>\s*</div>" % re.escape(nume))[0]
            src = self.cm.ph.getSearchGroups(box, r"<iframe[^>]+data-src='([^']+)'")[0] or self.cm.ph.getSearchGroups(box, r"<iframe[^>]+src='([^']+)'")[0]
            if not src and "no_ajax" not in player:
                src = self._ajaxEmbed(self.cm.ph.getSearchGroups(li, r"data-post='([^']+)'")[0], nume,
                                      self.cm.ph.getSearchGroups(li, r"data-type='([^']+)'")[0], nonce, referer)
            if src:
                rows.append((label or "ONIONPLAY", src.strip().replace("&#038;", "&").replace("&amp;", "&")))
        return rows

    def _overlayLinks(self, data, seen):
        # the sources overlay ("op-director"): only the embeds urlparser can play
        urltab = []
        for src, label in re.findall(r'(?s)<button[^>]+class="opd-btn opd-source"[^>]+data-url="([^"]+)"[^>]*>(.*?)</button>', data):
            src = src.replace("&amp;", "&")
            if src in seen or not self.up.checkHostSupport(src):
                continue
            seen.add(src)
            urltab.append({"name": self.cleanHtmlStr(label) or self.up.getHostName(src), "url": strwithmeta(src, {"Referer": self.MAIN_URL}), "need_resolve": 1})
        return urltab

    def getLinksForVideo(self, cItem):
        url = cItem.get("url", "")
        printDBG("OnionPlay.getLinksForVideo [%s]" % url)
        sts, data = self.getPage(url)
        if not sts:
            return []
        story, _poster, info = self._siteInfo(data)
        player = _decodeDocWrites(data)
        urltab, seen = [], set()
        for label, src in self._playerRows(player, data, url):
            if src.startswith("//"):
                src = "https:" + src
            if src in seen or not self.cm.isValidUrl(src):
                continue
            seen.add(src)
            name = label if "hmac-player" in src else "%s (%s)" % (self.up.getHostName(src), label)
            urltab.append({"name": name, "url": strwithmeta(src, {"Referer": url}), "need_resolve": 1})
        urltab.extend(self._overlayLinks(data, seen))
        if not urltab:
            SetIPTVPlayerLastHostError(_("No stream available"))
            return []
        mediaType = cItem.get("meta_type", "")
        metaQuery = sidecarMetaQuery(mediaType, cItem.get("meta_title", ""), cItem.get("meta_year", "") or info.get("year", ""), "", skip=())
        return applySidecarToLinks(urltab, buildSidecarFromItem(dict(cItem, desc=_stripColors(cItem.get("desc", ""))), IsSidecarEnabled(), story, metaQuery))

    def _hmacSource(self, data):
        # the HLS of the hmac player: a plain .m3u8 url, or PlayerJS's {file: "..."} (also with an "#2" / "#3" encoded value
        # that the guest script decodes; that case is logged, not guessed)
        for pattern in (r"""["'](https?:(?:\\?/){2}[^"'\s]+?\.m3u8[^"'\s]*)["']""",
                        r"""(?:file|src|source|hls|url)["']?\s*[:=]\s*["']((?:https?:)?(?:\\?/)[^"']+)["']"""):
            hls = self.cm.ph.getSearchGroups(data, pattern, ignoreCase=True)[0]
            if hls and not hls.startswith("#") and not hls.split("?")[0].endswith(".js"):
                return hls.replace("\\/", "/")
        return ""

    def getVideoLinks(self, videoUrl):
        printDBG("OnionPlay.getVideoLinks [%s]" % videoUrl)
        url = str(videoUrl)
        if "hmac-player" not in url:
            return self.up.getVideoLinkExt(videoUrl)
        # the site's own server: an HLS player page, signed (ts / token) when the movie page was opened
        referer = getattr(videoUrl, "meta", {}).get("Referer", "") or self.MAIN_URL
        sts, data = self.getPage(url, {"header": dict(self.HEADER, Referer=referer)})
        if not sts:
            return []
        hls = self._hmacSource(data)
        if not hls:
            # the inline scripts only (the page starts with a long <style> block): what sets up PlayerJS
            scripts = [x.strip() for x in re.findall(r"(?s)<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", data) if x.strip()]
            printDBG("OnionPlay.getVideoLinks no m3u8 in the hmac player, scripts >>>\n%s\n<<<" % "\n----\n".join(scripts)[:12000])
            SetIPTVPlayerLastHostError(_("No stream available"))
            return []
        hls = self.getFullUrl(hls, url)
        meta = {"Referer": url, "Origin": self.MAIN_URL.rstrip("/"), "User-Agent": self.HEADER.get("User-Agent", "")}
        return getDirectM3U8Playlist(strwithmeta(hls, meta), checkExt=False, checkContent=True, sortWithMaxBitrate=99999999)

    ###################################################
    # INFO
    ###################################################
    def getArticleContent(self, cItem):
        printDBG("OnionPlay.getArticleContent [%s]" % cItem.get("url", ""))
        story, poster, info = "", "", {}
        sts, data = self.getPage(cItem.get("url", ""))
        if sts:
            story, poster, info = self._siteInfo(data)
        meta = {}
        mediaType = cItem.get("meta_type", "")
        try:
            if mediaType and cItem.get("meta_title"):
                meta = getMeta(mediaType, cItem["meta_title"], cItem.get("meta_year", "") or info.get("year", ""))
        except Exception:
            printExc()
        info.update(meta.get("info", {}))
        plot = meta.get("plot", "")
        text = story or plot or _stripColors(cItem.get("desc", ""))
        icon = poster or meta.get("poster") or cItem.get("icon", "")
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
        printDBG("OnionPlay.handleService name[%s] category[%s]" % (name, category))
        self.currList = []
        if name is None:
            self.listsTab(self.MENU, {"name": "category"})
        elif category == "op_genres":
            self.listGenres(self.currItem)
        elif category == "list_items":
            self.listItems(self.currItem)
        elif category == "op_series":
            self.listSeries(self.currItem)
        elif category == "op_season":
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
        CHostBase.__init__(self, OnionPlay(), True, [])
        self.cachedRet = None
        self.refreshAfterWatchedFlagChange = False
        self.watchedHelper = IPTVWatchedHelper("onionplay")

    def withArticleContent(self, cItem):
        return cItem.get("category", "") in ("op_video", "op_series", "op_season")
