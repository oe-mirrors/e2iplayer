# Loads one host file (IPTVPlayer/hosts/host<name>.py) without Enigma2: the small modules without Enigma2 imports are
# the real ones, everything else is a stub. Used by the test_hosts_*.py tests. sys.modules is left as it was.
import importlib.util
import os
import sys
import types
from unittest import mock

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "IPTVPlayer")
PKG = "Plugins.Extensions.IPTVPlayer"
REAL = ("p2p3.pVer", "p2p3.UrlLib", "p2p3.manipulateStrings", "tools.iptvtypes", "tools.iptvnaming", "tools.iptvpaging", "libs.e2ijson",
        "iptvdm.batchdownload")
STUB_ROOTS = ("Plugins", "Components", "Screens", "Tools", "enigma")


class FakeCm(object):
    def __init__(self):
        self.meta = {}
        self.ph = mock.MagicMock()
        self.ph.getSearchGroups.side_effect = _searchGroups
        self.pages = []  # (part of the url, data) - the first hit answers
        self.requests = []

    def getDefaultHeader(self, browser=""):
        return {"User-Agent": "UA"}

    def getDefaultUserAgent(self, browser=""):
        return "UA"

    def getCookieHeader(self, cookiefile, *args):
        return ""

    def isValidUrl(self, url):
        return isinstance(url, str) and url.startswith(("http://", "https://"))

    def getBaseUrl(self, url):
        return "/".join(url.split("/")[:3]) + "/"

    def getPage(self, url, params=None, post_data=None):
        self.requests.append(url)
        for part, data in self.pages:
            if part in url:
                self.meta = {"url": url}
                page = PageData(data)
                page.meta = {"url": url}
                return True, page
        self.meta = {}
        return False, ""

    getPageCFProtection = getPage


class PageData(str):
    pass


def _searchGroups(data, pattern, grupsNum=1, ignoreCase=False):
    import re
    m = re.search(pattern, data, re.IGNORECASE if ignoreCase else 0)
    return [(m.group(i + 1) or "") if m else "" for i in range(grupsNum)]


class CBaseHostClass(object):
    MAIN_URL = None
    DEFAULT_ICON_URL = ""

    def __init__(self, params=None):
        self.cm = FakeCm()
        self.up = mock.MagicMock()
        self.currList = []
        self.currItem = {}
        self.COOKIE_FILE = ""

    def _add(self, params, kind):
        params = dict(params)
        params["type"] = kind
        self.currList.append(params)

    def addVideo(self, params):
        self._add(params, "video")

    def addAudio(self, params):
        self._add(params, "audio")

    def addDir(self, params):
        self._add(params, "category")

    def addMore(self, params):
        self._add(params, "more")

    def addMarker(self, params):
        self._add(params, "marker")

    def addArticle(self, params):
        self._add(params, "article")

    def listsTab(self, tab, cItem, kind="dir"):
        for item in tab:
            self.addDir(dict(cItem, **item))

    def searchItems(self):
        return []

    def getMainUrl(self):
        return self.MAIN_URL

    def getFullUrl(self, url, currUrl=None):
        if not url or url.startswith("http"):
            return url
        return (self.MAIN_URL or "") + url.lstrip("/")

    def getFullIconUrl(self, url, currUrl=None):
        return self.getFullUrl(url, currUrl)

    @staticmethod
    def cleanHtmlStr(text):
        import re
        return re.sub(r"<[^>]+>", " ", text or "").strip()


class _Mixin(object):
    def wfInitFolderCache(self):
        pass


def _fixed():
    return {
        "_": lambda text: text, "TranslateTXT": lambda text: text, "printDBG": lambda *args: None, "printExc": lambda *args: None,
        "CBaseHostClass": CBaseHostClass, "CHostBase": type("CHostBase", (object,), {}), "Screen": type("Screen", (object,), {}),
        "GenericFolderWatchedScraperMixin": _Mixin, "GenericFolderWatchedHostMixin": type("HostMixin", (object,), {}),
        "WatchedFlagHostMixin": type("WatchedFlagHostMixin", (object,), {}), "IsMediaNamingNormalized": lambda: False,
        "IsSidecarEnabled": lambda: False, "applySidecarToLinks": lambda links, sidecar: links, "MergeDicts": _mergeDicts,
        "GetAlternativeProxyUrl": lambda value: "", "E2ColoR": lambda name: "", "GetLocalPageSize": lambda size: size,
        "ensure_str_deep": lambda value: value,
    }


def _mergeDicts(*dicts):
    ret = {}
    for item in dicts:
        ret.update(item)
    return ret


class _StubModule(types.ModuleType):
    __path__ = []

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        value = FIXED[name] if name in FIXED else mock.MagicMock(name=name)
        setattr(self, name, value)
        return value


FIXED = _fixed()


class _Finder(object):
    @staticmethod
    def find_spec(fullname, path=None, target=None):
        if fullname.split(".")[0] not in STUB_ROOTS:
            return None
        short = fullname[len(PKG) + 1:] if fullname.startswith(PKG + ".") else ""
        if short in REAL:
            return importlib.util.spec_from_file_location(fullname, os.path.join(ROOT, *short.split(".")) + ".py")
        return importlib.util.spec_from_loader(fullname, _StubLoader())


class _StubLoader(object):
    @staticmethod
    def create_module(spec):
        return _StubModule(spec.name)

    @staticmethod
    def exec_module(module):
        pass


def loadHost(name):
    # -> the module of hosts/host<name>.py
    ours = [key for key in sys.modules if key.split(".")[0] in STUB_ROOTS]
    saved = dict((key, sys.modules.pop(key)) for key in ours)
    sys.meta_path.insert(0, _Finder)
    dontWrite, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec = importlib.util.spec_from_file_location("e2itest_host" + name, os.path.join(ROOT, "hosts", "host%s.py" % name))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.batchdownload = importlib.import_module(PKG + ".iptvdm.batchdownload")
        return module
    finally:
        sys.dont_write_bytecode = dontWrite
        sys.meta_path.remove(_Finder)
        for key in [key for key in sys.modules if key.split(".")[0] in STUB_ROOTS]:
            del sys.modules[key]
        sys.modules.update(saved)
