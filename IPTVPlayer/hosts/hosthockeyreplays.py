# -*- coding: utf-8 -*-
LAST_MODIFIED = "28.12.2026"
# 28.12.2026 - new host for hockeyreplays.com (NHL full game replays by season and team): uCoz catalogue like
#   mlblive.net (tools/ucozcatalog.py), the game page holds an ok.ru player
import re

from Plugins.Extensions.IPTVPlayer.components.ihost import CBaseHostClass, CHostBase
from Plugins.Extensions.IPTVPlayer.components.iptvconfigmenu import IsMediaNamingNormalized
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printExc
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedfoldermixin import GenericFolderWatchedHostMixin, GenericFolderWatchedScraperMixin
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedhelper import IPTVWatchedHelper
from Plugins.Extensions.IPTVPlayer.tools.ucozcatalog import DATE_RE, UcozCatalogMixin


def GetConfigList():
    return []


def gettytul():
    return "https://hockeyreplays.com/"


class HockeyReplays(UcozCatalogMixin, GenericFolderWatchedScraperMixin, CBaseHostClass):
    UCOZ_DEAD_NAV = ("/", "/dcma")

    def __init__(self):
        CBaseHostClass.__init__(self, {"history": "hockeyreplays", "cookie": "hockeyreplays.cookie"})
        self.MAIN_URL = gettytul()
        self.DEFAULT_ICON_URL = ""
        self.HEADER = self.cm.getDefaultHeader(browser="chrome")
        # the search answers 403 without the cookie of a page visited before
        self.defaultParams = {"header": self.HEADER, "with_metadata": True, "use_cookie": True, "load_cookie": True, "save_cookie": True, "cookiefile": self.COOKIE_FILE}
        self.watchedHelper = IPTVWatchedHelper("hockeyreplays")
        self.wfInitFolderCache()

    def _normTitle(self, title):
        # "Utah Mammoth @ Los Angeles Kings - NHL Regular Season - Full Game Replay - December 26, 2026"
        #   -> "Utah Mammoth vs. Los Angeles Kings - NHL Regular Season (2026-12-26)"
        if not IsMediaNamingNormalized():
            return title
        try:
            date = self._parseDate(title)
            out = re.sub(DATE_RE, "", title, flags=re.I) if date else title
            out = re.sub(r"\bFull Game Replay\b", "", out, flags=re.I)
            out = re.sub(r"\s+(?:@|vs\.?)\s+", " vs. ", out)
            out = " - ".join([part for part in [re.sub(r"\s+", " ", x).strip(" ,-") for x in out.split(" - ")] if part])
            if out:
                return "%s (%s)" % (out, date) if date else out
        except Exception:
            printExc()
        return title

    def _gameBody(self, data):
        # some ok.ru players are written by a script: hand them over as the <iframe> they become
        body = UcozCatalogMixin._gameBody(self, data)
        for url in re.findall(r"//(?:www\.)?ok\.ru/videoembed/\d+", data):
            if url not in body:
                body += '<iframe src="https:%s"></iframe>' % url
        return body


class IPTVHost(GenericFolderWatchedHostMixin, CHostBase):
    def __init__(self):
        CHostBase.__init__(self, HockeyReplays(), True, [])
        self.cachedRet = None
        self.refreshAfterWatchedFlagChange = False
        self.watchedHelper = IPTVWatchedHelper("hockeyreplays")

    def withArticleContent(self, cItem):
        return cItem.get("type") == "video"
