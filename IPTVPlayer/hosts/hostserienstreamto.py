# -*- coding: utf-8 -*-
LAST_MODIFIED = "25.12.2026"
# 23.08.2026 - withArticleContent() now checks type for episodes, fixes wrong Info text on episode press, getSuggestionsProvider() added (forces Google search suggestions) - Kamikaze24
import os
import re
import threading
import time

from Plugins.Extensions.IPTVPlayer.components.e2ivkselector import GetVirtualKeyboard
try:
    from Plugins.Extensions.IPTVPlayer.components.e2ivkselector import GetNumericKeyboard
except ImportError:  # E2iPlayer builds without the numeric keypad - full keyboard instead
    GetNumericKeyboard = None
from Plugins.Extensions.IPTVPlayer.components.asynccall import AsyncMethod, MainSessionWrapper
from Components.config import ConfigSelection, config, getConfigListEntry, ConfigYesNo
from Plugins.Extensions.IPTVPlayer.components.configsecret import ConfigLogin, ConfigSecret
from Plugins.Extensions.IPTVPlayer.components.ihost import CBaseHostClass, CHostBase, RetHost
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _, SetIPTVPlayerLastHostError
from Plugins.Extensions.IPTVPlayer.libs.e2ijson import loads as json_loads, dumps as json_dumps
from Plugins.Extensions.IPTVPlayer.libs.moviemeta import getMetaByImdbId, getImage169, getSeasonImages169, isImages169
from Plugins.Extensions.IPTVPlayer.libs.pCommon import common
from Plugins.Extensions.IPTVPlayer.p2p3.manipulateStrings import ensure_str
from Plugins.Extensions.IPTVPlayer.p2p3.UrlLib import urllib_quote_plus
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc, GetCacheSubDir
try:
    from Plugins.Extensions.IPTVPlayer.tools.iptvpaging import takePresetJumpPage
except ImportError:  # E2iPlayer builds without the CH- page preset (e.g. zadmario): the Jump always asks
    def takePresetJumpPage():
        return None
from Plugins.Extensions.IPTVPlayer.tools.iptvtypes import strwithmeta
from Plugins.Extensions.IPTVPlayer.libs.urlmetahelper import buildSidecar, sidecarFromUrlMeta, sidecarMetaQuery, infoSidecarMetaQuery, decorateUrl, decorateResolvedLinkItems
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedhelper import IPTVWatchedHelper
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedhostmixin import WatchedFlagHostMixin
from Plugins.Extensions.IPTVPlayer.tools.iptvnaming import formatSxxExx
from Plugins.Extensions.IPTVPlayer.components.iptvconfigmenu import IsSidecarEnabled, IsMediaNamingNormalized


config.plugins.iptvplayer.serienstreamto_hosts = ConfigSelection(default="http://186.2.175.5/", choices=[("http://186.2.175.5/", "186.2.175.5"), ("https://serienstream.to/", "serienstream.to"), ("https://serienstream.cx/", "serienstream.cx")])  # NOSONAR
config.plugins.iptvplayer.serienstreamto_uselogin = ConfigYesNo(default=False)
config.plugins.iptvplayer.serienstreamto_login = ConfigLogin(default="", fixed_size=False)
config.plugins.iptvplayer.serienstreamto_password = ConfigSecret(default="", fixed_size=False)
config.plugins.iptvplayer.serienstreamto_mkv = ConfigYesNo(default=True)


def GetConfigList():
    # "Allow watched flag to be set" / "The color of the viewed item" / "Create sidecar
    # files" now live in the global E2iPlayer settings (components/iptvconfigmenu.py),
    # not per-host
    optionList = [getConfigListEntry(_("Use login") + ":", config.plugins.iptvplayer.serienstreamto_uselogin),
                  getConfigListEntry(_("e-mail") + ":", config.plugins.iptvplayer.serienstreamto_login),
                  getConfigListEntry(_("password") + ":", config.plugins.iptvplayer.serienstreamto_password),
                  getConfigListEntry(_("Create MKV") + ":", config.plugins.iptvplayer.serienstreamto_mkv)]
    optionList.append(getConfigListEntry(_("host") + ":", config.plugins.iptvplayer.serienstreamto_hosts))
    return optionList


def gettytul():
    return "https://serienstream.to/"


def language(item):
    lang_map = {"german": "(DE)", "english": "(EN)", "english-german": "(EN/DE-UT)", "japanese-english": "(JP/EN-UT)"}
    flags = re.findall(r'<use href="#icon-flag-([^"]+)', item)
    return "" if not flags else " ".join(lang_map.get(f, f) for f in flags)


class SerienStreamTo(CBaseHostClass):
    USE_CF_PROTECTION = True

    def __init__(self):
        CBaseHostClass.__init__(self, {"history": "SerienStreamTo", "cookie": "SerienStreamTo.cookie"})
        self.HEADER = self.cm.getDefaultHeader()
        self.defaultParams = {"header": self.HEADER, "use_cookie": True, "load_cookie": True, "save_cookie": True, "cookiefile": self.COOKIE_FILE}
        self.MAIN_URL = config.plugins.iptvplayer.serienstreamto_hosts.value
        self.DEFAULT_ICON_URL = "https://raw.githubusercontent.com/oe-mirrors/e2iplayer/gh-pages/Thumbnails/serienstream.to.png"
        self.cacheSeriesSeasons = {}
        # "Neueste Episoden" covers: series path -> [cover path, imdb id, time], kept on disk across restarts
        self.COVER_FILE = GetCacheSubDir("SerienStreamTo", "covers.json")
        self.COVER_MAX_AGE = 30 * 24 * 3600  # a renewed cover gets a new address
        self.coverLock = threading.Lock()
        self.coverPending = set()
        self.coverCache = self._loadCoverCache()
        self.sessionEx = MainSessionWrapper()
        self.watchedHelper = IPTVWatchedHelper('serienstreamto')
        self.MENU = [{"category": "list_items", "title": _("Series"), "url": self.getFullUrl("suche")},
                     {"category": "list_newepisodes", "title": "Neueste Episoden"},
                     {"category": "list_home_cards", "title": "Im Trend", "card": "trend-card"},
                     {"category": "list_home_cards", "title": "Neu auf S.to", "card": "continue-card"},
                     {"category": "list_popular", "title": "Beliebte Serien", "url": self.getFullUrl("beliebte-serien")},
                     {"category": "list_items", "title": _("Collections"), "url": self.getFullUrl("sammlungen")},
                     {"category": "list_value", "title": _("Genres"), "s": ">Genres</h2>"},
                     {"category": "list_AZ", "title": "A-Z"},
                     {"category": "list_value", "title": _("Country"), "s": ">Länder</h2>"},
                     {"category": "list_value", "title": _("Persons"), "s": ">Personen</h2>"},
                     {"category": "list_items", "title": _("All"), "url": self.getFullUrl("serien")}] + self.searchItems()

    def _useLegacyTitles(self):
        # the site's raw "Series - Episode N - name" form; the normalised
        # "Series - SxxExx - name - lang" form is the default. Governed by the
        # one global switch shared with the mediathek hosts and hdfilme.
        return not IsMediaNamingNormalized()

    def _getWatchedKeyForItem(self, cItem):
        try:
            if not isinstance(cItem, dict):
                return ""
            itemType = str(cItem.get("type", "") or "").strip()
            category = str(cItem.get("category", "") or "").strip()
            if itemType in ["video", "audio"]:
                url = str(cItem.get("url", "") or "").strip()
                if url == "":
                    return ""
                return "url:%s" % url
            if category == "list_episodes":
                seriesUrl = str(cItem.get("series_url", "") or "").strip()
                seasonNum = str(cItem.get("season_num", "") or "").strip()
                if seriesUrl == "" or seasonNum == "":
                    return ""
                return "season:%s|%s" % (seriesUrl, seasonNum)
            if category == "list_seasons":
                url = str(cItem.get("url", "") or "").strip()
                if url == "":
                    return ""
                return "series:%s" % url
            if category == "list_newepisodes":
                url = str(cItem.get("url", "") or "").strip()
                if url == "":
                    return ""
                return "url:%s" % url
            return ""
        except Exception:
            printExc()
            return ""

    def _buildCurrentSeasonItem(self):
        return {"category": "list_episodes", "series_url": self.currItem.get("series_url", ""), "season_num": str(self.currItem.get("season_num", ""))}

    def _buildSeriesItem(self, seriesUrl):
        return {"category": "list_seasons", "url": seriesUrl}

    def _propagateEpisodeWatchedState(self, item):
        # recomputes season+series state right when an episode's own watched/started
        # state changes, instead of relying on listEpisodes()/listSeasons() being
        # re-run later - the "refresh from cache" shortcut used after playback/marking
        # often skips that
        try:
            if not isinstance(item, dict):
                return
            seriesUrl = str(item.get("series_url", "") or "").strip()
            seasonNum = str(item.get("season_num", "") or "").strip()
            if seriesUrl == "" or seasonNum == "":
                return
            seasonParent = {"category": "list_episodes", "series_url": seriesUrl, "season_num": seasonNum}
            seasonEpisodes = [child for child in self.currList if isinstance(child, dict) and child.get("type", "") in ["video", "audio"]]
            if seasonEpisodes:
                self.watchedHelper.updateParentWatchedState(seasonParent, seasonEpisodes, self._getWatchedKeyForItem)
            seasonChildren = self.cacheSeriesSeasons.get(seriesUrl, [])
            if seasonChildren:
                self.watchedHelper.updateParentWatchedState({"category": "list_seasons", "url": seriesUrl}, seasonChildren, self._getWatchedKeyForItem)
        except Exception:
            printExc()

    def getJumpItem(self, max_page, page, url, name):
        name = (name or "category").split('-')[0] + "-JUMP"
        if max_page:
            return {"good_for_fav": False, "title": "%s %s/%s" % (_("Jump"), page, max_page),
                    "desc": _("Jump to a selected page, max: {}").format(max_page),
                    "category": "jump_to_page", "type": "category", "url": url, "name": name,
                    "icon": "", "max_page": max_page, "current_page": page, "image_type": "JUMP"}
        else:
            return {"good_for_fav": False, "title": _("Jump"),
                    "desc": _("Jump to a selected page"),
                    "category": "jump_to_page", "type": "category", "url": url, "name": name,
                    "icon": "", "max_page": max_page, "current_page": page, "image_type": "JUMP"}

    def jumpToPage(self, cItem):
        printDBG("SerienStreamTo.jumpToPage begin")
        root_url = cItem["url"]
        root_url = re.sub(r"/\d+/?$", "/", root_url)
        root_url = re.sub(r"\?page=\d+|&page=\d+", "", root_url).rstrip("?&")
        printDBG("ROOT JUMP: [%s]" % root_url)
        max_page = int(cItem.get("max_page", 99))
        if max_page < 1:
            max_page = 99
        current_page = int(cItem.get("current_page", 1))
        if current_page > max_page:
            current_page = max_page
        title = _("Jump to a selected page, max: {}").format(max_page) if max_page else _("Jump to a selected page")
        # None: no keypad in this E2iPlayer build, switched off, or the System keyboard selected
        numKeyboard = GetNumericKeyboard() if GetNumericKeyboard is not None else None
        # CH- one page back from a page reached by a jump: the page before, without asking
        preset = takePresetJumpPage()
        if preset:
            ret = str(preset)
        elif numKeyboard is not None:
            ret = self.sessionEx.waitForFinishOpen(numKeyboard, title=title, text=str(current_page), additionalParams={'min_value': 1, 'max_value': max_page})
        else:
            ret = self.sessionEx.waitForFinishOpen(GetVirtualKeyboard(), title=title, text=str(current_page))
        if isinstance(ret, tuple) and len(ret):
            ret = ret[0]
        if not ret or not ret.strip():
            page = current_page
        elif ret.isdigit():
            page = int(ret)
        else:
            page = current_page
        if page < 1:
            page = 1
        if page > max_page:
            page = max_page
        sep = "?" if "?" not in root_url else "&"
        jump_url = root_url + sep + "page=%s" % page
        printDBG("JUMP von %d → %d: [%s]" % (current_page, page, jump_url))
        jump_cItem = dict(cItem)
        jump_cItem.pop("image_type", None)
        jump_cItem.pop("imageType", None)
        jump_cItem.update({"url": jump_url, "category": "list_items", "page": page, "max_page": max_page, "current_page": page})
        if (jump_cItem.get("name", "") or "").endswith("-JUMP"):
            jump_cItem["name"] = "category"
        # a new item, the jump row itself stays as it is: a refresh loads this page, opening the row asks again
        self.currItem = jump_cItem
        self.listItems(jump_cItem)

    def getMaxPageFromPagination(self, html):
        pages = []
        for m in re.finditer(r'href="[^"]*page=(\d+)[^"]*"', html, re.IGNORECASE):
            try:
                pages.append(int(m.group(1)))
            except Exception:
                pass
        return max(pages) if pages else None

    def extractImdbId(self, data):
        if not data:
            return ""
        imdb_match = re.search(r"\b(tt\d{7,10})\b", data, re.IGNORECASE)
        return imdb_match.group(1) if imdb_match else ""

    def getImdbMeta(self, imdb_id):
        # details for the IMDb id from libs/moviemeta (IMDb and Cinemeta need no key, OMDb as set
        # under "Metadata providers"): {"title", "plot", "poster", "info": {...}} or {}. moviemeta keeps
        # its answers itself (and notes the one of an INFO for the item's download sidecar)
        if not imdb_id or not re.match(r"^tt\d{7,10}$", imdb_id):
            return {}
        try:
            return getMetaByImdbId("tv", imdb_id)
        except Exception:  # the lists must not fail because of the extra details
            printExc()
            return {}

    def getIMDBRating(self, imdb_id):
        # "8.4" or "-"
        rating = self.getImdbMeta(imdb_id).get("info", {}).get("imdb_rating", "")
        return rating.split("/")[0] if rating else "-"

    def listItems(self, cItem):
        printDBG("SerienStreamTo.listItems |%s|" % cItem)
        sts, htm = self.getPage(cItem["url"])
        if not sts:
            return
        max_page = self.getMaxPageFromPagination(htm)
        page = cItem.get("page", 1)
        baseItem = dict(cItem)
        baseItem.pop("image_type", None)
        baseItem.pop("imageType", None)
        if (baseItem.get("name", "") or "").endswith("-JUMP"):
            baseItem["name"] = "category"
        baseItem.pop("desc", None)
        data = self.cm.ph.getAllItemsBeetwenMarkers(htm, 'class="col-6', "</div>")
        if not data:
            data = self.cm.ph.getAllItemsBeetwenMarkers(htm, 'class="series-item"', "</li>")
        if not data:
            data = self.cm.ph.getAllItemsBeetwenMarkers(htm, 'class="collection-item-cover', "</small>")
        if data is None:
            data = []
        seen = set()  # /suche renders its result grid twice
        for item in data:
            url = self.getFullUrl(self.cm.ph.getSearchGroups(item, 'href="([^"]+)')[0])
            if url in seen:
                continue
            seen.add(url)
            icon = self.getFullIconUrl(self.cm.ph.getSearchGroups(item, 'src="([^"]+)')[0])
            if 'class="series-item"' in item:
                # /serien: data-search is the lower-case search text with the alternative names, the link text the title
                title = self.cm.ph.getSearchGroups(item, r'<a[^>]+>([^<]+)</a>')[0] or self.cm.ph.getSearchGroups(item, 'data-search="([^"]+)')[0]
            else:
                title = self.cm.ph.getSearchGroups(item, 'title="([^"]+)')[0]
            params = dict(baseItem)
            for key in ("page", "max_page", "current_page"):
                params.pop(key, None)
            params.update({"good_for_fav": True, "category": "list_seasons", "title": self.cleanHtmlStr(title), "url": url, "icon": icon, "desc": ""})
            if "/sammlung/" in url:
                params.update({"category": "list_items"})
            self.watchedHelper.updateHostItemFlag(self, params, self._getWatchedKeyForItem)
            self.addDir(params)
        if max_page and max_page > 1:
            self.addDir({"title": "************************", "category": "empty"})
            self.addDir(self.getJumpItem(max_page, page, cItem["url"], baseItem.get("name", "category")))
            # the search answers "/suche?term=x&amp;page=2"
            nextPage = self.cm.ph.getSearchGroups(htm, r'class="page-link"\s*href="([^"]+?)"\s*rel="next"')[0].replace("&amp;", "&")
            if nextPage:
                next_params = dict(baseItem)
                next_params.update({"page": page + 1, "title": _("Next page"), "max_page": max_page, "current_page": page + 1, "category": "list_items", "url": self.getFullUrl(nextPage)})
                self.addDir(next_params)

    def AZ(self, cItem):
        az = [chr(t) for t in range(ord("A"), ord("Z") + 1)] + ["0-9"]
        for title in az:
            url = "katalog/" + title
            params = dict(cItem)
            params.update({"good_for_fav": False, "category": "list_items", "title": title, "url": self.getFullUrl(url)})
            self.addDir(params)

    def listSeasons(self, cItem):
        printDBG("SerienStreamTo.listSeasons")
        sts, data = self.getPage(cItem["url"])
        if not sts:
            return
        trailer = self.cm.ph.getSearchGroups(data, 'data-trailer-url="([^"]+)')[0]
        desc = self.cleanHtmlStr(self.cm.ph.getSearchGroups(data, 'description-text">([^<]+)')[0])
        icon = self.getFullIconUrl(self._seriesCover(data))
        imdb_id = self.extractImdbId(data)
        printDBG("IMDb DEBUG listSeasons id=[%s]" % imdb_id)
        imdb_rating = self.getIMDBRating(imdb_id) if imdb_id else "-"
        printDBG("IMDb DEBUG listSeasons rating=[%s]" % imdb_rating)
        data = self.cm.ph.getAllItemsBeetwenMarkers(data, 'id="season-nav">', "</ul>")
        if not data:
            return
        data = re.compile(r'href="([^"]+).*?data-season-pill="(\d+)', re.DOTALL).findall(data[0])
        seriesUrl = cItem.get("url", "")
        self.cacheSeriesSeasons[seriesUrl] = []
        for url, se in data:
            imdb_text = (" | IMDb: %s" % imdb_rating) if imdb_rating != "-" else ""
            title = "%s - %s" % (cItem["title"], _("Movies") if se == "0" else _("Season") + " " + str(se))
            desc_show = desc + imdb_text
            params = dict(cItem)
            params.update({"good_for_fav": True, "category": "list_episodes", "title": title,
            "url": self.getFullUrl(url), "icon": icon, "desc": desc_show,
            "imdb_rating": imdb_rating, "imdb_id": imdb_id, "imdb_lookup_url": self.getFullUrl(url),
            "series_url": seriesUrl, "series_title": cItem["title"], "season_num": str(se)})
            if trailer:
                params.update({"trailer": trailer})
            self.watchedHelper.updateHostItemFlag(self, params, self._getWatchedKeyForItem)
            self.addDir(params)
            self.cacheSeriesSeasons[seriesUrl].append({"category": "list_episodes", "url": self.getFullUrl(url), "series_url": seriesUrl, "season_num": str(se)})

        seasonItems = self.cacheSeriesSeasons.get(seriesUrl, [])
        if seasonItems:
            self.watchedHelper.updateParentWatchedState({"category": "list_seasons", "url": seriesUrl}, seasonItems, self._getWatchedKeyForItem)

    def listEpisodes(self, cItem):
        printDBG("SerienStreamTo.listEpisodes")
        sts, data = self.getPage(cItem["url"])
        if not sts:
            return
        data = self.cm.ph.getAllItemsBeetwenMarkers(data, 'class="episode-row', "</tr>")
        episodeItems = []
        # 16:9 stills per episode (config "Use 16:9 pictures"): one request per season and service; the site's own icon stays where there is none
        stills = {}
        seasonNo = str(cItem.get("season_num", "")) or self.cm.ph.getSearchGroups(cItem.get("url", ""), r'/staffel-(\d+)')[0]
        imdb169 = cItem.get("imdb_id", "")
        if isImages169() and seasonNo.isdigit() and (re.match(r"^tt\d{7,10}$", imdb169) or cItem.get("series_title")):
            # the listed episode numbers: a new episode without a cached still asks the services again
            listed = [self.cm.ph.getSearchGroups(item, r'cell">(\d+)')[0] for item in data if "Releases soon" not in item]
            stills = getSeasonImages169(cItem.get("series_title", ""), "", seasonNo, imdb169 if re.match(r"^tt\d{7,10}$", imdb169) else "", episodes=listed)
        for item in data:
            url = self.getFullUrl(self.cm.ph.getSearchGroups(item, "location='([^']+)'")[0])
            name = self.cleanHtmlStr(self.cm.ph.getSearchGroups(item, 'title="([^"]+)">')[0])
            ep = self.cleanHtmlStr(self.cm.ph.getSearchGroups(item, r'cell">(\d+)')[0])
            if "Releases soon" in name:
                continue
            if self._useLegacyTitles():
                ep_prefix = "" if ("Episode" in name or "Folge" in name) else "%s %s - " % (_("Episode"), ep)
                title = "%s - %s%s %s" % (cItem["title"], ep_prefix, name, language(item))
            else:
                season_num = str(cItem.get("season_num", ""))
                if not season_num:
                    season_num = self.cm.ph.getSearchGroups(cItem.get("title", ""), r'Staffel\s+(\d+)')[0]
                if not season_num:
                    season_num = self.cm.ph.getSearchGroups(cItem.get("url", ""), r'/staffel-(\d+)')[0]
                season_num = int(season_num) if str(season_num).isdigit() else 0
                series_title = cItem.get("series_title", "") or cItem.get("title", "").split(" - Staffel")[0].strip()
                ep_num = int(ep) if ep.isdigit() else 0
                se_tag = formatSxxExx(season_num, ep_num) if season_num > 0 and ep_num > 0 else ""
                lang = language(item)
                lang_suffix = " - %s" % lang if lang else ""
                title = "%s - %s - %s%s" % (series_title, se_tag, name, lang_suffix) if se_tag else "%s - %s%s" % (series_title, name, lang_suffix)
            params = dict(cItem)
            params.update({"good_for_fav": True, "title": title, "url": url, "type": "video",
            # cItem is the season item (category="list_episodes") - clear it here so this
            # episode isn't mistaken for its own season/series container elsewhere
            "category": "",
            "imdb_lookup_url": cItem.get("imdb_lookup_url", "") or cItem.get("url", ""),
            "series_url": cItem.get("series_url", "") or cItem.get("url", ""),
            "season_num": str(cItem.get("season_num", ""))})
            if ep.isdigit():
                params["meta_season"], params["meta_episode"] = seasonNo, ep
                if stills.get(int(ep)):
                    params["icon"] = stills[int(ep)]
            self.watchedHelper.updateHostItemFlag(self, params, self._getWatchedKeyForItem)
            self.addVideo(params)
            episodeItems.append(params)

        if episodeItems:
            seasonParent = {"category": "list_episodes", "series_url": episodeItems[0].get("series_url", ""), "season_num": episodeItems[0].get("season_num", "")}
            self.watchedHelper.updateParentWatchedState(seasonParent, episodeItems, self._getWatchedKeyForItem)

    def _seriesCover(self, data):
        # the portrait cover of a series or episode page; the first data-src is the 16:9 backdrop, kept as
        # the fallback, and the covers of the recommended series below carry no data-srcset
        return self.cm.ph.getSearchGroups(data, r'data-src="([^"]*/images/channel/[^"]+)"\s+data-srcset=')[0] or self.cm.ph.getSearchGroups(data, 'data-src="([^"]+)')[0]

    def _coverKey(self, seriesUrl):
        # the path only ("/serie/fire-country/"), so the cache survives a change of the host address
        return re.sub(r"^https?://[^/]+", "", seriesUrl or "").rstrip("/") + "/"

    def _loadCoverCache(self):
        cache = {}
        try:
            if os.path.isfile(self.COVER_FILE):
                with open(self.COVER_FILE, "r") as f:
                    data = json_loads(f.read())
                oldest = time.time() - self.COVER_MAX_AGE
                for key, value in data.items():
                    if len(value) == 3 and value[2] > oldest:
                        cache[ensure_str(key)] = [ensure_str(value[0]), ensure_str(value[1]), value[2]]
        except Exception:
            printExc()
        return cache

    def _saveCoverCache(self):
        # a backdrop fallback stays for this session only, the series may get its cover later
        try:
            with self.coverLock:
                data = dict((k, v) for k, v in self.coverCache.items() if "/images/channel/" in v[0])
                tmp = self.COVER_FILE + ".tmp"
                with open(tmp, "w") as f:
                    f.write(json_dumps(data))
                os.rename(tmp, self.COVER_FILE)
        except Exception:
            printExc()

    def _cachedCover(self, seriesUrl):
        with self.coverLock:
            return self.coverCache.get(self._coverKey(seriesUrl))

    def _coverWorker(self, todo, state):
        # one of the parallel cover loaders, with its own connection object (self.cm is not shared between
        # threads). A plain getPage on purpose: getPageCFProtection would open the MyE2i browser check from
        # the background and always write the cookie file. An error answer leaves the series for the next time.
        try:
            cm = common()
            params = {"header": dict(self.HEADER), "use_cookie": True, "load_cookie": True, "save_cookie": False, "cookiefile": self.COOKIE_FILE, "ignore_http_code_ranges": []}
            while True:
                with self.coverLock:
                    if not todo:
                        break
                    seriesUrl = todo.pop(0)
                try:
                    sts, data = cm.getPage(seriesUrl, dict(params))
                    if sts:
                        entry = [self._seriesCover(data), self.extractImdbId(data), time.time()]
                        printDBG("SerienStreamTo._coverWorker [%s] %s" % (seriesUrl, entry))
                        with self.coverLock:
                            self.coverCache[self._coverKey(seriesUrl)] = entry
                except Exception:
                    printExc()
        finally:
            with self.coverLock:
                state["running"] -= 1
                last = state["running"] <= 0
                if last:
                    self.coverPending.difference_update(state["urls"])
            if last:  # the last worker of the batch writes the cache file once
                self._saveCoverCache()
                state["done"].set()

    def _fetchCovers(self, seriesUrls, maxWait=3.0, maxWorkers=6):
        # loads the missing covers in parallel and waits at most maxWait seconds; what is not done by
        # then keeps loading in the background and shows the next time the list is opened
        with self.coverLock:
            todo = [url for url in seriesUrls if url not in self.coverPending]
            self.coverPending.update(todo)
        if not todo:
            return
        state = {"running": min(maxWorkers, len(todo)), "urls": list(todo), "done": threading.Event()}
        try:
            for _i in range(state["running"]):
                AsyncMethod(self._coverWorker)(todo, state)
        except Exception:  # the list is shown without the covers
            printExc()
            return
        state["done"].wait(maxWait)

    def listNewEpisodes(self, cItem):
        printDBG("SerienStreamTo.listNewEpisodes")
        sts, data = self.getPage(self.getFullUrl("neue-episoden"))
        if not sts:
            return
        # the site's full table of the last days; an episode added in two languages has two rows
        rows = []
        byUrl = {}
        for item in self.cm.ph.getAllItemsBeetwenMarkers(data, "<tr>", "</tr>"):
            href = self.cm.ph.getSearchGroups(item, r'href="(/serie/[^"]+/staffel-\d+/episode-\d+)')[0]
            if not href:
                continue
            url = self.getFullUrl(href)
            lang = language(item)
            row = byUrl.get(url)
            if row is not None:
                if lang and lang not in row["lang"]:
                    row["lang"].append(lang)
                continue
            badges = re.findall(r'class="badge[^"]*">([^<]+)', item)
            byUrl[url] = row = {"url": url, "name": self.cleanHtmlStr(self.cm.ph.getSearchGroups(item, r'fw-medium">([^<]+)')[0]), "se": self.cleanHtmlStr(badges[0]) if badges else "", "ep": self.cleanHtmlStr(badges[1]) if len(badges) > 1 else "",
                                "date": self.cleanHtmlStr(self.cm.ph.getSearchGroups(item, r'text-white">([^<]+)')[0]), "lang": [lang] if lang else []}
            rows.append(row)
        missing = []
        for row in rows:
            row["series_url"] = re.sub(r'/staffel-\d+/episode-\d+/?$', '/', row["url"])
            if row["series_url"] not in missing and self._cachedCover(row["series_url"]) is None:
                missing.append(row["series_url"])
        if missing:
            self._fetchCovers(missing)
        for row in rows:
            name, se, ep = row["name"], row["se"], row["ep"]
            lang = " ".join(row["lang"])
            if self._useLegacyTitles():
                title = "%s - %s - %s%s" % (name, se, ep, (" %s" % lang if lang else ""))
            else:
                season_num = self.cm.ph.getSearchGroups(se, r'(\d+)')[0]
                episode_num = self.cm.ph.getSearchGroups(ep, r'(\d+)')[0]
                season_ep = formatSxxExx(season_num, episode_num) if season_num and episode_num else "%s %s" % (se, ep)
                title = "%s - %s%s" % (name, season_ep, (" - %s" % lang) if lang else "")
            cover = self._cachedCover(row["series_url"])
            params = dict(cItem)
            params.update({"good_for_fav": False, "title": title, "url": row["url"], "icon": self.getFullIconUrl(cover[0]) if cover else "", "desc": row["date"], "imdb_id": cover[1] if cover else "", "imdb_rating": "-", "imdb_lookup_url": row["series_url"]})
            self.watchedHelper.updateHostItemFlag(self, params, self._getWatchedKeyForItem)
            self.addVideo(params)

    def _addSeriesCard(self, cItem, url, title, icon, desc=""):
        # season links ("Neue Staffeln diese Woche") open the whole series, so the
        # watched key stays "series:<url>" like in listItems()
        url = self.getFullUrl(re.sub(r'/staffel-\d+/?$', '', url))
        title = self.cleanHtmlStr(title)
        if not url or not title:
            return
        params = dict(cItem)
        params.update({"good_for_fav": True, "category": "list_seasons", "title": title, "url": url, "icon": self.getFullIconUrl(icon), "desc": desc})
        self.watchedHelper.updateHostItemFlag(self, params, self._getWatchedKeyForItem)
        self.addDir(params)

    def _cardIcon(self, item):
        icon = self.cm.ph.getSearchGroups(item, 'data-src="([^"]+)')[0]
        if not icon:
            icon = self.cm.ph.getSearchGroups(item, r'<img[^>]+?src="(?!data:)([^"]+)')[0]
        return icon

    def listHomeCards(self, cItem):
        # start page rows "Im Trend" (trend-card) and "Neu auf S.to" (continue-card)
        printDBG("SerienStreamTo.listHomeCards")
        sts, data = self.getPage(self.getMainUrl())
        if not sts:
            return
        for item in self.cm.ph.getAllItemsBeetwenMarkers(data, '<article class="%s' % cItem["card"], "</article>"):
            url = self.cm.ph.getSearchGroups(item, 'href="(/serie/[^"]+)')[0]
            title = self.cm.ph.getSearchGroups(item, 'alt="([^"]+)')[0]
            rank = self.cm.ph.getSearchGroups(item, r'trend-rank">\s*(\d+)')[0]
            self._addSeriesCard(cItem, url, title, self._cardIcon(item), ("Platz %d" % int(rank)) if rank else "")

    def _popularSections(self, data):
        # /beliebte-serien: "Neue Staffeln diese Woche", "Meistgesehen gerade" and one row per genre
        # (title, cards, is_genre_row) - the genre rows carry <h3>, the two top rows <h2>
        heads = [(m.start(), self.cleanHtmlStr(m.group(2)), m.group(1) == "3") for m in re.finditer(r'<h([23])[^>]*>(.*?)</h[23]>', data, re.DOTALL)]
        heads.append((len(data), "", False))
        sections = []
        for (start, title, isGenre), (end, _t, _g) in zip(heads, heads[1:]):
            cards = self.cm.ph.getAllItemsBeetwenMarkers(data[start:end], "<a ", "</a>")
            cards = [card for card in cards if 'class="show-card' in card]
            if title and cards:
                sections.append((title, cards, isGenre))
        return sections

    def listPopular(self, cItem):
        printDBG("SerienStreamTo.listPopular")
        sts, data = self.getPage(cItem["url"])
        if not sts:
            return
        for idx, (title, _cards, isGenre) in enumerate(self._popularSections(data)):
            if isGenre:
                title = "Beliebt: %s" % title
            else:
                # drop the leading emoji of "🔥 Meistgesehen gerade"
                title = title.split(" ", 1)[-1] if " " in title and not title[:1].isalnum() else title
            params = dict(cItem)
            params.update({"good_for_fav": False, "category": "list_popular_section", "title": title, "section": idx, "desc": ""})
            self.addDir(params)

    def listPopularSection(self, cItem):
        printDBG("SerienStreamTo.listPopularSection")
        sts, data = self.getPage(cItem["url"])
        if not sts:
            return
        sections = self._popularSections(data)
        idx = cItem.get("section", 0)
        if idx >= len(sections):
            return
        for item in sections[idx][1]:
            url = self.cm.ph.getSearchGroups(item, 'href="([^"]+)')[0]
            title = self.cm.ph.getSearchGroups(item, 'alt="([^"]+)')[0]
            season = self.cm.ph.getSearchGroups(item, r'season-badge">\s*Season\s*(\d+)')[0]
            self._addSeriesCard(cItem, url, title, self._cardIcon(item), (_("Season") + " " + season) if season else "")

    def listValue(self, cItem):
        printDBG("SerienStreamTo.listValue")
        sts, data = self.getPage(self.getFullUrl("suche"))
        if not sts:
            return
        data = self.cm.ph.getAllItemsBeetwenMarkers(data, cItem["s"], "</ul>")
        if not data:
            return
        data = re.compile('href="([^"]+).*?>([^<]+)', re.DOTALL).findall(data[0])
        dub = set()
        for url, title in data:
            if url not in dub:
                dub.add(url)
                params = dict(cItem)
                params.update({"good_for_fav": True, "category": "list_items", "title": self.cleanHtmlStr(title), "url": self.getFullUrl(url)})
                self.watchedHelper.updateHostItemFlag(self, params, self._getWatchedKeyForItem)
                self.addDir(params)

    def listSearchResult(self, cItem, searchPattern, searchType):
        printDBG("SerienStreamTo.listSearchResult cItem[%s], searchPattern[%s] searchType[%s]" % (cItem, searchPattern, searchType))
        cItem = dict(cItem)
        cItem["url"] = self.getFullUrl("suche?term=%s" % urllib_quote_plus(searchPattern))
        self.listItems(cItem)

    def getLinksForVideo(self, cItem):
        printDBG("SerienStreamTo.getLinksForVideo [%s]" % cItem)
        # NOTE: marking the item "started" happens later, in iptvplayerwidget.py's
        # playVideo() - not here. This method resolves links for both actually
        # streaming AND downloading, and can also fail/return nothing, so marking
        # here would (and used to) tag failed attempts and downloads as "started" too.
        urltab = []
        sidecarEnabled = IsSidecarEnabled()
        sts, data = self.getPage(cItem["url"])
        if not sts:
            return []
        # sidecar: the site's text + picture of the page fetched for the links (as getArticleContent reads
        # them); the download manager adds the moviemeta details of the IMDb id INFO looks up (an episode page
        # without one: the id of its imdb_lookup_url when INFO already fetched that page - no extra request here)
        sidecarTxt = ""
        sidecarImg = ""
        sidecarMeta = {}
        if sidecarEnabled:
            sidecarTxt, sidecarImg = self._pageTextIcon(data)
            sidecarTxt = sidecarTxt or re.sub(r" \| IMDb: \S+$", "", cItem.get("desc", ""))
            sidecarImg = sidecarImg or cItem.get("icon", "")
            # "Neueste Episoden" rows without a cached cover have no id of their own: the lookup of their INFO, when it was opened
            imdb_id = cItem.get("imdb_id", "") or self.extractImdbId(data)
            sidecarMeta = infoSidecarMetaQuery(cItem, sidecarMetaQuery("tv", imdbId=imdb_id, season=cItem.get("meta_season", ""), episode=cItem.get("meta_episode", "")) if re.match(r"^tt\d{7,10}$", imdb_id) else {})
        sidecar = buildSidecar(sidecarEnabled, sidecarTxt, sidecarImg, meta=sidecarMeta)
        data = self.cm.ph.getAllItemsBeetwenMarkers(data, 'id="episode-links"', "</article>")
        if not data:
            return []
        data = re.compile(r'data-play-url="([^"]+).*?data-provider-name="([^"]+).*?data-language-label="([^"]+)', re.DOTALL).findall(data[0])
        for url, title, lang in data:
            fullUrl = decorateUrl(self.getFullUrl(url), referer=config.plugins.iptvplayer.serienstreamto_hosts.value, sidecar=sidecar)
            urltab.append({"name": "%s (%s)" % (title, lang), "url": fullUrl, "need_resolve": 1})
        if cItem.get("trailer"):
            trailerUrl = decorateUrl(cItem.get("trailer"), sidecar=sidecar)
            urltab.append({"name": "Trailer", "url": trailerUrl, "need_resolve": 1})
        return urltab

    def getVideoLinks(self, url):
        printDBG("SerienStreamTo.getVideoLinks [%s]" % url)
        cfgSidecarEnabled = IsSidecarEnabled()
        cfgMkvEnabled = config.plugins.iptvplayer.serienstreamto_mkv.value
        sidecar = sidecarFromUrlMeta(url, cfgSidecarEnabled)

        def _addFinalMeta(videoLinks):
            return decorateResolvedLinkItems(videoLinks, sidecar=sidecar, mkvEnabled=cfgMkvEnabled)
        if "youtube" in url:
            return _addFinalMeta(self.up.getVideoLinkExt(url))
        params = dict(self.defaultParams)
        params["no_redirection"] = True
        sts, data = self.cm.getPage(url, params)
        if self.cm.meta.get("status_code") == 302:
            if self.cm.meta.get("location"):
                url = self.cm.meta.get("location")
                if self.cm.isValidUrl(url):
                    return _addFinalMeta(self.up.getVideoLinkExt(url))
        elif sts:
            if "frameBridge" in data:
                SetIPTVPlayerLastHostError("Der Link ist geschützt ein s.to Login ist nötig. \nGeben Sie Login und Passwort in der Host Konfiguration (blau) ein und versuchen Sie es erneut.")
                return []
            url = self.cm.ph.getSearchGroups(data, 'href="([^"]+)')[0]
            if self.cm.isValidUrl(url):
                return _addFinalMeta(self.up.getVideoLinkExt(url))
        return []

    def _pageTextIcon(self, data):
        # the site's description and picture of a show / episode page - for INFO and the download sidecar
        desc = self.cm.ph.getDataBeetwenMarkers(data, '<div class="small text-body lh-lg mb-3">', "</div>", withMarkers=False)[1]
        if not desc:
            desc = self.cm.ph.getSearchGroups(data, 'description-text">([^<]+)')[0]
        return self.cleanHtmlStr(desc), self.getFullIconUrl(self._seriesCover(data))

    def getArticleContent(self, cItem):
        printDBG("SerienStreamTo.getArticleContent [%s]" % cItem)
        otherInfo = {}
        sts, data = self.getPage(cItem["url"])
        if not sts:
            return []
        desc, icon = self._pageTextIcon(data)
        icon = strwithmeta(icon or cItem.get("icon", ""))
        imdb_id = cItem.get("imdb_id", "") or self.extractImdbId(data)
        if not imdb_id:
            lookup_url = cItem.get("imdb_lookup_url", "")
            if lookup_url and lookup_url != cItem.get("url", ""):
                sts2, data2 = self.getPage(lookup_url)
                if sts2:
                    imdb_id = self.extractImdbId(data2)
        printDBG("IMDb DEBUG article id=[%s]" % imdb_id)
        if isImages169() and re.match(r"^tt\d{7,10}$", imdb_id or ""):
            # the episode's 16:9 still (the series' backdrop on a series page), else the page's picture
            img169 = getImage169("tv", cItem.get("series_title", ""), "", cItem.get("meta_season", ""), cItem.get("meta_episode", ""), imdb_id)
            if img169:
                icon = strwithmeta(img169)
        meta = self.getImdbMeta(imdb_id)
        imdb_rating = self.getIMDBRating(imdb_id) if imdb_id else "-"
        printDBG("IMDb DEBUG article rating=[%s]" % imdb_rating)
        if imdb_rating != "-":
            otherInfo["imdb_rating"] = imdb_rating
        bc = self.cm.ph.getAllItemsBeetwenMarkers(data, 'class="flex-grow-1">', "</span>")
        if bc:
            bc = self.cm.ph.getSearchGroups(bc[0], 'title="([^"]+)')[0]
            if bc and "-0001" not in bc:  # "Nov 30, -0001 00:00": the site has no date for the episode
                otherInfo["broadcast"] = bc
        fields = {"country": '<strong class="me-1">Land:</strong>', "director": '<strong class="me-1">Regisseur:</strong>', "actors": '<strong class="me-1">Besetzung:</strong>', "genres": '<strong class="me-1">Genre:</strong>', "production": '<strong class="me-1">Produzent:</strong>'}
        for key, pattern in fields.items():
            value = self.cm.ph.getAllItemsBeetwenMarkers(data, pattern, "</li>")
            if value:
                val = re.findall('light">([^<]+)', value[0])
                if val:
                    otherInfo[key] = ", ".join(val)
        episode = {"country": '<strong class="me-1">Land:</strong>', "director": ">Regisseure</div>", "actors": ">Besetzung</div>", "production": ">Produzenten</div>"}
        for key, pattern in episode.items():
            value = self.cm.ph.getAllItemsBeetwenMarkers(data, pattern, "</div>")
            if value:
                val = re.findall('title="([^"]+)', value[0])
                if val:
                    otherInfo[key] = ", ".join(val)
        # the site's German details stay, the metadata service fills in what the page lacks
        # (year, age rating, seasons...); the same fields under another name are not doubled
        sameAs = {"directors": "director", "cast": "actors", "genre": "genres"}
        for key, value in meta.get("info", {}).items():
            if key != "imdb_rating" and key not in otherInfo and sameAs.get(key) not in otherInfo:
                otherInfo[key] = value
        return [{"title": cItem["title"], "text": desc or meta.get("plot", ""), "images": [{"title": "", "url": icon}], "other_info": otherInfo}]

    def login(self):
        login = config.plugins.iptvplayer.serienstreamto_login.value.strip()
        passw = config.plugins.iptvplayer.serienstreamto_password.value.strip()
        if login == "" and passw == "":
            return
        lurl = self.getFullUrl("/login")
        sts, data = self.getPage(lurl)
        if sts:
            token = self.cm.ph.getSearchGroups(data, r'csrf-token" content="([^"]+)')
            post = {"_token": token[0], "email": login, "password": passw}
            params = dict(self.defaultParams)
            params["no_redirection"] = True
            self.cm.getPage(lurl, params, post_data=post)
            if self.cm.meta.get("status_code") == 302 and self.cm.meta.get("location") != lurl:
                printDBG("Login OK")
            else:
                printDBG("Login fehlgeschlagen")

    def handleService(self, index, refresh=0, searchPattern="", searchType=""):
        CBaseHostClass.handleService(self, index, refresh, searchPattern, searchType)
        name = self.currItem.get("name", "")
        category = self.currItem.get("category", "")
        printDBG("handleService start\nhandleService: name[%s], category[%s] " % (name, category))
        self.currList = []
        if category == "jump_to_page" or ((name or "").endswith("-JUMP")):
            self.jumpToPage(self.currItem)
        elif name is None:
            self.listsTab(self.MENU, {"name": "category"})
            if config.plugins.iptvplayer.serienstreamto_uselogin.value:
                self.login()
        elif category == "list_items":
            self.listItems(self.currItem)
        elif category == "list_seasons":
            self.listSeasons(self.currItem)
        elif category == "list_episodes":
            self.listEpisodes(self.currItem)
        elif category == "list_value":
            self.listValue(self.currItem)
        elif category == "list_AZ":
            self.AZ(self.currItem)
        elif category == "list_newepisodes":
            self.listNewEpisodes(self.currItem)
        elif category == "list_home_cards":
            self.listHomeCards(self.currItem)
        elif category == "list_popular":
            self.listPopular(self.currItem)
        elif category == "list_popular_section":
            self.listPopularSection(self.currItem)
        elif category in ["search", "search_next_page"]:
            cItem = dict(self.currItem)
            cItem.update({"search_item": False, "name": "category"})
            self.listSearchResult(cItem, searchPattern, searchType)
        elif category == "search_history":
            self.listsHistory({"name": "history", "category": "search"}, "desc")
        elif category == "empty":
            pass
        else:
            printExc()
        CBaseHostClass.endHandleService(self, index, refresh)


class IPTVHost(WatchedFlagHostMixin, CHostBase):
    def __init__(self):
        CHostBase.__init__(self, SerienStreamTo(), True, [])
        self.cachedRet = None
        self.refreshAfterWatchedFlagChange = False
        self.watchedHelper = IPTVWatchedHelper('serienstreamto')

    def _setWatchedStateForSeasonItem(self, seasonItem, action):
        try:
            seasonKey = self.host._getWatchedKeyForItem(seasonItem)
            if seasonKey == '':
                return False
            seasonUrl = str(seasonItem.get('url', '') or '').strip()
            if seasonUrl == '':
                return False
            sts, data = self.host.getPage(seasonUrl)
            if not sts:
                return False
            data = self.host.cm.ph.getAllItemsBeetwenMarkers(data, 'class="episode-row', "</tr>")
            changed = False
            for item in data:
                url = self.host.getFullUrl(self.host.cm.ph.getSearchGroups(item, "location='([^']+)'")[0])
                name = self.host.cleanHtmlStr(self.host.cm.ph.getSearchGroups(item, 'title="([^"]+)">')[0])
                ep = self.host.cleanHtmlStr(self.host.cm.ph.getSearchGroups(item, r'cell">(\d+)')[0])
                if "Releases soon" in name:
                    continue
                if self.host._useLegacyTitles():
                    ep_prefix = "" if ("Episode" in name or "Folge" in name) else "%s %s - " % (_("Episode"), ep)
                    title = "%s - %s%s %s" % (seasonItem.get('title', '') or self.host.currItem.get('title', ''), ep_prefix, name, language(item))
                else:
                    season_num = str(seasonItem.get('season_num', ''))
                    if not season_num:
                        season_num = self.host.cm.ph.getSearchGroups(seasonItem.get('title', ''), r'Staffel\s+(\d+)')[0]
                    if not season_num:
                        season_num = self.host.cm.ph.getSearchGroups(seasonItem.get('url', ''), r'/staffel-(\d+)')[0]
                    season_num = int(season_num) if str(season_num).isdigit() else 0
                    series_title = seasonItem.get('series_title', '') or (seasonItem.get('title', '') or self.host.currItem.get('title', '')).split(" - Staffel")[0].strip()
                    ep_num = int(ep) if ep.isdigit() else 0
                    se_tag = formatSxxExx(season_num, ep_num) if season_num > 0 and ep_num > 0 else ""
                    lang = language(item)
                    lang_suffix = " - %s" % lang if lang else ""
                    title = "%s - %s - %s%s" % (series_title, se_tag, name, lang_suffix) if se_tag else "%s - %s%s" % (series_title, name, lang_suffix)
                params = dict(seasonItem)
                params.update({"good_for_fav": True, "title": title, "url": url, "type": "video",
                "imdb_lookup_url": seasonItem.get("imdb_lookup_url", "") or seasonItem.get("url", ""),
                "series_url": seasonItem.get("series_url", "") or seasonItem.get("url", ""),
                "season_num": str(seasonItem.get("season_num", ""))})
                episodeKey = self.host._getWatchedKeyForItem(params)
                if episodeKey == '':
                    continue
                if action == 'set_watched_flag':
                    changed = self.watchedHelper.markItemWatched(params, episodeKey) or changed
                else:
                    changed = self.watchedHelper.unmarkItemWatched(params, episodeKey) or changed
            if action == 'set_watched_flag':
                changed = self.watchedHelper.markItemWatched(seasonItem, seasonKey) or changed
            else:
                changed = self.watchedHelper.unmarkItemWatched(seasonItem, seasonKey) or changed
            return changed
        except Exception:
            printExc()
            return False

    def _setWatchedStateForSeriesItem(self, seriesItem, action):
        try:
            seriesUrl = str(seriesItem.get('url', '') or '').strip()
            if seriesUrl == '':
                return False
            changed = False
            for seasonItem in self.host.cacheSeriesSeasons.get(seriesUrl, []):
                if seasonItem.get('url', ''):
                    changed = self._setWatchedStateForSeasonItem(seasonItem, action) or changed
            seriesKey = self.host._getWatchedKeyForItem(seriesItem)
            if seriesKey != '':
                if action == 'set_watched_flag':
                    changed = self.watchedHelper.markItemWatched(seriesItem, seriesKey) or changed
                else:
                    changed = self.watchedHelper.unmarkItemWatched(seriesItem, seriesKey) or changed
            return changed
        except Exception:
            printExc()
            return False

    def performCustomAction(self, privateData):
        ret = self.watchedHelper.performCustomAction(privateData)
        if ret.status == RetHost.OK:
            self.refreshAfterWatchedFlagChange = True
            try:
                action = privateData.get('action', '')
                if action in ('unset_watched_flag', 'set_watched_flag'):
                    idx = privateData.get('item_index', -1)
                    item = self.host.currList[idx] if 0 <= idx < len(self.host.currList) else {}
                    category = item.get('category', '')
                    if category == 'list_episodes':
                        self._setWatchedStateForSeasonItem(item, action)
                        seasonParent = dict(item)
                        seasonParent.pop('isWatched', None)
                        seasonItems = []
                        for child in self.host.currList:
                            if isinstance(child, dict) and child.get('type', '') in ['video', 'audio']:
                                seasonItems.append(child)
                        if seasonItems:
                            self.watchedHelper.updateParentWatchedState(seasonParent, seasonItems, self.host._getWatchedKeyForItem)
                        seriesUrl = str(item.get('series_url', '') or '').strip()
                        if seriesUrl != '':
                            seasonItems = self.host.cacheSeriesSeasons.get(seriesUrl, [])
                            if seasonItems:
                                self.watchedHelper.updateParentWatchedState({'category': 'list_seasons', 'url': seriesUrl}, seasonItems, self.host._getWatchedKeyForItem)
                    elif category == 'list_seasons':
                        self._setWatchedStateForSeriesItem(item, action)
                        seriesUrl = str(item.get('url', '') or '').strip()
                        if seriesUrl != '':
                            seasonItems = self.host.cacheSeriesSeasons.get(seriesUrl, [])
                            if seasonItems:
                                self.watchedHelper.updateParentWatchedState({'category': 'list_seasons', 'url': seriesUrl}, seasonItems, self.host._getWatchedKeyForItem)
                    elif item.get('type', '') in ['video', 'audio']:
                        self.watchedHelper.updateItemFlag(item, self.host._getWatchedKeyForItem(item))
                        self.host._propagateEpisodeWatchedState(item)
            except Exception:
                printExc()
        return ret

    def getSuggestionsProvider(self, index=-1):
        from Plugins.Extensions.IPTVPlayer.suggestions.google import SuggestionsProvider as google_Provider
        return RetHost(status=RetHost.OK, value=[google_Provider()])

    def withArticleContent(self, cItem):
        return cItem.get("type", "") in ["video", "audio"] or cItem.get("category", "") in ["list_seasons", "list_episodes", "list_newepisodes"]
