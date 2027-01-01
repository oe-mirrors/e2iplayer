# -*- coding: utf-8 -*-
LAST_MODIFIED = "01.01.2027"
# 05.04.2026 - Mr.X
# 10.10.2026 - kinoger.ch: Cloudflare + HostAdmin.online WAF, both through MyE2i (pCommon asks the cookie mode after
#              the Cloudflare one); default icon from the plugin, covers on the site with the solving User-Agent
# 11.10.2026 - moviemeta: meta_type / meta_title / meta_year on the items, INFO merged with libs/moviemeta (the site's
#              fields stay), download sidecar (the item's text + cover + the moviemeta query)
# 01.01.2027 - kinoger.com: the same site, only its search is behind Cloudflare (kinoger.ch: every page)
import re

from Plugins.Extensions.IPTVPlayer.components.ihost import CBaseHostClass, CHostBase
from Plugins.Extensions.IPTVPlayer.components.iptvconfigmenu import IsSidecarEnabled
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _
from Plugins.Extensions.IPTVPlayer.libs.botprotection import remembered_user_agent
from Plugins.Extensions.IPTVPlayer.libs.moviemeta import getMeta
from Plugins.Extensions.IPTVPlayer.libs.urlmetahelper import applySidecarToLinks, buildSidecarFromItem, decorateResolvedLinkItems, sidecarFromUrlMeta
from Plugins.Extensions.IPTVPlayer.p2p3.UrlLib import urllib_quote_plus
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc
from Plugins.Extensions.IPTVPlayer.tools.iptvtypes import strwithmeta

try:
    from itertools import zip_longest
except ImportError:
    from itertools import izip_longest as zip_longest


def GetConfigList():
    return []


def gettytul():
    return "https://kinoger.com/"


# moviemeta fields the site already shows under another key
SITE_INFO_KEYS = {"cast": "actors", "directors": "director"}


class KinoGer(CBaseHostClass):
    USE_CF_PROTECTION = True

    def __init__(self):
        CBaseHostClass.__init__(self, {"history": "kinoger", "cookie": "kinoger.cookie"})
        self.HEADER = self.cm.getDefaultHeader()
        # the site's anti-bot filter answers every full browser User-Agent with a JS verification page
        self.HEADER["User-Agent"] = "Mozilla/5.0"
        self.defaultParams = {"header": self.HEADER, "use_cookie": True, "load_cookie": True, "save_cookie": True, "cookiefile": self.COOKIE_FILE}
        # the site's own logo sits behind both checks - IconMenager would get 403 without the cookies
        self.MAIN_URL = gettytul()
        self.MENU = [{"category": "list_items", "title": "Neues", "url": self.MAIN_URL}, {"category": "list_items", "title": _("Series"), "url": self.getFullUrl("/stream/serie/")}, {"category": "list_genres", "title": "Genres"}] + self.searchItems()

    def getPage(self, url, addParams=None, post_data=None):
        # favourites and watched rows of the former address
        return CBaseHostClass.getPage(self, re.sub(r"^https?://(?:www\.)?kinoger\.ch/", self.MAIN_URL, url), addParams, post_data)

    def getFullIconUrl(self, url):
        url = self.getFullUrl(url)
        if url == "":
            return ""
        if not url.startswith(self.MAIN_URL):
            # most covers are on foreign picture hosts: the site's cookies are not for them
            return url
        cookieHeader = self.cm.getCookieHeader(self.COOKIE_FILE)
        # the cookies only work with the User-Agent of the browser that solved the checks
        userAgent = remembered_user_agent(self.COOKIE_FILE) or self.HEADER.get("User-Agent")
        return strwithmeta(url, {"Cookie": cookieHeader, "User-Agent": userAgent})

    def _metaParams(self, title, isSeries):
        # "Title (2026)" -> title + year; a series row may carry its season ("... Staffel 2" / "S01-S03"),
        # whose year is the season's, not the show's
        title = self.cleanHtmlStr(title)
        year = re.search(r"\s*\(((?:19|20)\d{2})\)", title)
        if year:
            title = (title[:year.start()] + title[year.end():]).strip()
            year = year.group(1)
        else:
            year = ""
        if isSeries:
            season = re.search(r"[\s\-]*\b(?:Staffel|Season)\b.*$|\s+S\d+(?:\s*-\s*S?\d+)?\s*$", title, re.IGNORECASE)
            if season:
                title, year = title[:season.start()], ""
        return {"meta_type": "tv" if isSeries else "movie", "meta_title": title.strip(" -"), "meta_year": year}

    def listItems(self, cItem):
        printDBG("KinoGer.listItems |%s|" % cItem)
        sts, data = self.getPage(cItem["url"])
        if not sts:
            return
        nextPage = self.cm.ph.getSearchGroups(data, '<a[^>]href="([^"]+)">vorw')[0]
        # one item per '"footercontrol">'-terminated block, read with flat searches: the former single
        # 'class="title".*?href=...*?src=...(.*?)"footercontrol">' DOTALL regex backtracked for minutes on a
        # page without the footer and froze the whole box (re holds the GIL)
        items = []
        for block in data.split('"footercontrol">')[:-1]:
            start = block.find('class="title"')
            if start < 0:
                continue
            link = re.search('href="([^"]+)">([^<]+)', block[start:])
            if not link:
                continue
            start += link.end()
            icon = re.search('src="([^"]+)', block[start:])
            if not icon:
                continue
            items.append((link.group(1), link.group(2), icon.group(1), block[start + icon.end():]))

        for url, title, icon, dummy in items:
            if title.startswith("KinoGer"):
                continue
            desc = re.compile('<div style="text-align:right;">(.*?)<div[^>]class', re.DOTALL).findall(dummy)
            params = dict(cItem)
            params.update({"good_for_fav": True, "category": "video", "title": self.cleanHtmlStr(title), "url": url, "icon": icon, "desc": self.cleanHtmlStr(desc[0]) if desc else ""})
            if "taffel" in title or "serie" in cItem["url"] or ">S0" in dummy:
                # seasons and episodes are copies of this row: they keep the show's meta keys
                params.update({"category": "list_seasons"})
                params.update(self._metaParams(title, True))
                self.addDir(params)
            else:
                params.update(self._metaParams(title, False))
                self.addVideo(params)
        if nextPage:
            params = dict(cItem)
            params.update({"good_for_fav": False, "title": _("Next page"), "url": self.getFullUrl(nextPage)})
            self.addDir(params)

    def listSeasons(self, cItem):
        printDBG("KinoGer.listSeasons")
        url = cItem["url"]
        icon = cItem["icon"]
        sts, data = self.getPage(url)
        if not sts:
            return
        season_lists = {}
        total = 0
        for key in ["sst", "ollhd", "pw", "go"]:
            container = re.compile(r"%s.show.*?</script>" % key, re.DOTALL).findall(data)
            if container:
                container = container[0]
                container = container.replace("[", "<").replace("]", ">")
                season_lists[key] = re.compile(r"<'([^>]+)", re.DOTALL).findall(container)
                total = max(total, len(season_lists[key]))
        for i in range(total):
            params = dict(cItem)
            title = "%s - Staffel %s" % (cItem.get("title"), i + 1)
            for key in ["sst", "ollhd", "pw", "go"]:
                if key in season_lists and i < len(season_lists[key]):
                    params.update({key: season_lists[key][i]})
            params.update({"good_for_fav": True, "category": "list_episodes", "title": title, "url": url, "icon": icon, "desc": cItem.get("desc", "")})
            self.addDir(params)

    def listEpisodes(self, cItem):
        printDBG("KinoGer.listEpisodes")
        icon = cItem["icon"]
        episode_lists = {}
        for key in ["sst", "ollhd", "pw", "go"]:
            if cItem.get(key):
                episode_lists[key] = re.compile("(http[^']+)", re.DOTALL).findall(cItem[key])
        liste = zip_longest(*[episode_lists[key] for key in ["sst", "ollhd", "pw", "go"] if key in episode_lists])
        for i, url in enumerate(liste, start=1):
            title = "%s - Episode %s" % (cItem.get("title"), i)
            params = dict(cItem)
            params.update({"good_for_fav": True, "title": title, "Episode": url, "icon": icon, "desc": cItem.get("desc", "")})
            self.addVideo(params)

    def listGenres(self, cItem):
        printDBG("KinoGer.Value")
        sts, data = self.getPage(self.MAIN_URL)
        if not sts:
            return
        data = self.cm.ph.getAllItemsBeetwenMarkers(data, 'class="sidelinks', "</ul>")
        if not data:
            return
        data = re.compile('href="([^"]+).*?/>([^<]+)', re.DOTALL).findall(data[0])
        for url, title in data:
            if "erie" in title or url == "/":
                continue
            params = dict(cItem)
            params.update({"good_for_fav": True, "category": "list_items", "title": title, "url": self.getFullUrl(url)})
            self.addDir(params)

    def listSearchResult(self, cItem, searchPattern, searchType):
        printDBG("KinoGer.listSearchResult cItem[%s], searchPattern[%s] searchType[%s]" % (cItem, searchPattern, searchType))
        cItem = dict(cItem)
        # "Next page" rows keep the search category but carry the next page URL
        if not cItem.get("url"):
            cItem["url"] = self.getFullUrl("?do=search&subaction=search&titleonly=3&story=%s&x=0&y=0&submit=submit" % urllib_quote_plus(searchPattern))
        self.listItems(cItem)

    def getLinksForVideo(self, cItem):
        printDBG("KinoGer.getLinksForVideo [%s]" % cItem)
        urltab = []
        if cItem.get("Episode"):
            data = re.compile("(http[^']+)", re.DOTALL).findall(str(cItem["Episode"]))
        else:
            sts, data = self.getPage(cItem["url"], self.defaultParams)
            if not sts:
                return []
            data = re.compile(r"show[^>]\d,[^>][^>]'([^']+)", re.DOTALL).findall(data)
        for url in data:
            urltab.append({"name": self.up.getHostName(url).capitalize(), "url": strwithmeta(self.getFullUrl(url), {"Referer": gettytul()}), "need_resolve": 1})
        return applySidecarToLinks(urltab, buildSidecarFromItem(cItem, IsSidecarEnabled()))

    def getVideoLinks(self, videoUrl):
        printDBG("KinoGer.getVideoLinks [%s]" % videoUrl)
        if self.cm.isValidUrl(videoUrl):
            sidecar = sidecarFromUrlMeta(videoUrl, IsSidecarEnabled())
            urlTab = decorateResolvedLinkItems(self.up.getVideoLinkExt(videoUrl), sidecar)
            for idx in range(len(urlTab)):
                try:
                    item = urlTab[idx]
                    url = item.get('url', '')
                    if not isinstance(url, strwithmeta):
                        continue
                    meta = getattr(url, 'meta', {})
                    if not isinstance(meta, dict):
                        continue
                    videoUrl = meta.get('video_url', '')
                    audioUrl = meta.get('audio_url', '')
                    proto = meta.get('iptv_proto', '')
                    if videoUrl != '' and audioUrl != '':
                        if proto == 'm3u8' or '.m3u8' in videoUrl.lower():
                            meta['iptv_ffmpeg_case'] = 'kinoger'
                            urlTab[idx]['url'] = strwithmeta(str(url), meta)
                            printDBG("KinoGer.getVideoLinks set iptv_ffmpeg_case=kinoger")
                except Exception:
                    printExc()
            return urlTab
        return []

    def getArticleContent(self, cItem):
        printDBG("KinoGer.getArticleContent [%s]" % cItem)
        otherInfo = {}
        sts, data = self.getPage(cItem["url"])
        if not sts:
            return []
        # prefer the list item's own desc (already complete, straight from
        # the listing page) over the detail page's <meta name="description">
        # tag - that meta tag is truncated mid-sentence on this site, so
        # treating it as the primary source and cItem['desc'] as only the
        # "meta tag was empty" fallback would mean the truncated text
        # always wins since it's non-empty
        desc = cItem.get("desc", "")
        if not desc:
            desc = self.cleanHtmlStr(self.cm.ph.getSearchGroups(data, 'description" content="([^"]+)')[0])
        actors = self.cleanHtmlStr(self.cm.ph.getSearchGroups(data, ">Schauspieler:([^<]+)")[0])
        if actors:
            otherInfo["actors"] = actors
        d = self.cleanHtmlStr(self.cm.ph.getSearchGroups(data, ">Regie:([^<]+)")[0])
        if d:
            otherInfo["director"] = d
        duration = self.cleanHtmlStr(self.cm.ph.getSearchGroups(data, ">Spielzeit:([^<]+)")[0])
        if duration:
            otherInfo["duration"] = duration
        # moviemeta: the site's fields stay, the services fill what the page does not show
        meta = {}
        if cItem.get("meta_title"):
            try:
                meta = getMeta(cItem.get("meta_type", ""), cItem["meta_title"], cItem.get("meta_year", ""))
            except Exception:
                printExc()
        for key, value in meta.get("info", {}).items():
            if key not in otherInfo and SITE_INFO_KEYS.get(key) not in otherInfo:
                otherInfo[key] = value
        if not desc:
            desc = meta.get("plot", "")
        icon = cItem.get("icon", "") or meta.get("poster", "") or self.DEFAULT_ICON_URL
        return [{"title": cItem["title"], "text": self.cleanHtmlStr(desc), "images": [{"title": "", "url": self.getFullUrl(icon)}], "other_info": otherInfo}]

    def handleService(self, index, refresh=0, searchPattern="", searchType=""):
        CBaseHostClass.handleService(self, index, refresh, searchPattern, searchType)
        name = self.currItem.get("name", "")
        category = self.currItem.get("category", "")
        printDBG("handleService start\nhandleService: name[%s], category[%s] " % (name, category))
        self.currList = []
        if name is None:
            self.listsTab(self.MENU, {"name": "category"})
        elif category == "list_items":
            self.listItems(self.currItem)
        elif category == "list_seasons":
            self.listSeasons(self.currItem)
        elif category == "list_episodes":
            self.listEpisodes(self.currItem)
        elif category == "list_genres":
            self.listGenres(self.currItem)
        elif category in ["search", "search_next_page"]:
            cItem = dict(self.currItem)
            cItem.update({"search_item": False, "name": "category"})
            self.listSearchResult(cItem, searchPattern, searchType)
        elif category == "search_history":
            self.listsHistory({"name": "history", "category": "search"}, "desc")
        else:
            printExc()
        CBaseHostClass.endHandleService(self, index, refresh)


class IPTVHost(CHostBase):

    def __init__(self):
        CHostBase.__init__(self, KinoGer(), True, [])

    def withArticleContent(self, cItem):
        return cItem["type"] == "video" or cItem.get("category") in ["list_seasons", "list_episodes"]
