# -*- coding: utf-8 -*-
# Offline tests of hostxxx.py list handlers and xxxparser.py branches: the real modules with Enigma2 stubbed and
# hand-written page snippets, no request leaves the PC. They check the logic (which page comes next, which quality is
# picked, that one odd card does not cost the list), not whether a site still looks like the snippet.
import hashlib
import importlib.util
import json
import os
import re
import sys
import types
from urllib.parse import urljoin

import pytest

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "IPTVPlayer")
PKG = "Plugins.Extensions.IPTVPlayer"


class _Any(object):
    # stands for every class, function and config entry the two modules import but the tests do not need
    value = ""

    def __init__(self, *args, **kwargs):
        pass

    def __call__(self, *args, **kwargs):
        return _Any()

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        value = _Any()
        setattr(self, name, value)
        return value


class _Str(str):
    def __new__(cls, value, meta=None):
        obj = str.__new__(cls, value)
        obj.meta = dict(meta or getattr(value, "meta", {}))
        return obj


class _Item(object):
    TYPE_CATEGORY, TYPE_VIDEO, TYPE_SEARCH, TYPE_ARTICLE, TYPE_MARKER = "CATEGORY", "VIDEO", "SEARCH", "ARTICLE", "MARKER"
    TYPE_SEARCH_HISTORY, TYPE_SEARCH_HISTORY_DELETE, TYPE_SEARCH_HISTORY_EDITOR = "SH", "SHD", "SHE"

    def __init__(self, name="", description="", type="", urlItems=[], urlSeparateRequest=0, iconimage="", possibleTypesOfSearch=None, imageType="", **kwargs):
        self.name, self.description, self.type, self.urlItems = name, description, type, urlItems
        self.urlSeparateRequest, self.iconimage, self.possibleTypesOfSearch = urlSeparateRequest, iconimage, possibleTypesOfSearch
        self.imageType = imageType


class _UrlItem(object):
    def __init__(self, name="", url="", urlNeedsResolve=0):
        self.name, self.url, self.urlNeedsResolve = name, url, urlNeedsResolve


class _Common(_Any):
    HTTP_JSON_HEADER = {}

    @staticmethod
    def getDefaultHeader(*args, **kwargs):
        return {"User-Agent": "test"}

    @staticmethod
    def getBaseUrl(url, *args):
        return re.match(r"https?://[^/]+/", url + "/").group(0)

    @staticmethod
    def getFullUrl(url, currUrl=""):
        return urljoin(currUrl, url)


class _BaseHost(object):
    def __init__(self, params=None):
        self.cm = _Common()
        self.currList = []


def _parsingHelper():
    # CParsingHelper cut out of pCommon.py (the module itself needs Enigma2)
    from Plugins.Extensions.IPTVPlayer.libs import ph
    from Plugins.Extensions.IPTVPlayer.p2p3 import manipulateStrings
    with open(os.path.join(ROOT, "libs", "pCommon.py"), encoding="utf-8") as f:
        src = f.read()
    start = src.index("class CParsingHelper:")
    names = {"re": re, "ph": ph, "printExc": lambda *a: None, "printDBG": lambda *a: None}
    names.update((k, getattr(manipulateStrings, k)) for k in dir(manipulateStrings) if not k.startswith("_"))
    exec(src[start:src.index("\nclass ", start + 10)], names)
    return names["CParsingHelper"]


def _load(tmpDir):
    def module(name, path=None, **attrs):
        mod = types.ModuleType(name)
        mod.__dict__.update(attrs)
        if path:
            mod.__path__ = [path]
        else:
            mod.__getattr__ = lambda attr: (_ for _ in ()).throw(AttributeError(attr)) if attr.startswith("__") else _Any
        sys.modules[name] = mod
        return mod

    module("Plugins", ROOT)
    module("Plugins.Extensions", ROOT)
    module(PKG, ROOT)
    for sub in ("components", "tools", "libs", "p2p3", "iptvdm", "libs.youtube_dl"):
        module(PKG + "." + sub, os.path.join(ROOT, *sub.split(".")))
    module("Components", ROOT + "/none")
    module("Components.config", config=_Any())
    module("Screens", ROOT + "/none")
    module("Screens.MessageBox", MessageBox=_Any())
    module("Tools", ROOT + "/none")
    module("Tools.Directories", resolveFilename=lambda *a: "", fileExists=os.path.exists)
    folder = lambda *a: os.path.join(tmpDir, a[-1]) if a and a[-1] else tmpDir  # noqa: E731
    module(PKG + ".tools.iptvtools", printDBG=lambda *a: None, printExc=lambda *a: None, byteify=lambda x, *a, **k: x, GetCookieDir=folder,
        GetConfigSubDir=folder, GetCacheSubDir=folder, GetTmpDir=folder, GetWatchedDir=folder, GetDefaultLang=lambda: "en",
        AtomicWriteText=lambda *a, **k: None, mkdirs=lambda *a: True, rm=lambda *a: True)
    module(PKG + ".tools.iptvtypes", strwithmeta=_Str)
    module(PKG + ".tools.iptvfilehost")
    module(PKG + ".tools.e2ijs", js_execute=None)
    module(PKG + ".components.ihost", IHost=object, RetHost=object, CDisplayListItem=_Item, CUrlItem=_UrlItem, CBaseHostClass=_BaseHost, ArticleContent=_Any)
    module(PKG + ".components.iptvplayerinit", TranslateTXT=lambda text: text, GetIPTVNotify=_Any(), SetIPTVPlayerLastHostError=lambda *a: None)
    for name in ("components.iptvconfigmenu", "components.configsecret", "components.iptvchoicebox", "components.e2ivkselector", "components.searchhistoryeditor",
            "components.asynccall", "components.iconmenager", "libs.linklisteditor", "iptvdm.iptvdh"):
        module(PKG + "." + name)
    module(PKG + ".libs.urlparser", urlparser=_Any())
    sys.modules[PKG + ".libs.urlparser"].urlparser.decorateUrl = lambda url, meta=None: _Str(url, meta)
    module(PKG + ".libs.pCommon", common=_Common)
    module(PKG + ".libs.youtube_dl.utils", clean_html=lambda html: re.sub("<[^>]+>", "", html))
    module(PKG + ".libs.urlparserhelper", getDirectM3U8Playlist=lambda *a, **k: [], localPlaylistUrl=lambda *a: None, unpackJSPlayerParams=lambda *a, **k: "", TEAMCASTPL_decryptPlayerParams=None)

    def real(name, *path):
        spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *path))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod

    parser = real(PKG + ".libs.xxxparser", "libs", "xxxparser.py")
    sys.modules[PKG + ".libs"].xxxparser = parser
    return real("hostxxx_for_site_tests", "hosts", "hostxxx.py"), parser


class Site(object):
    """The real Host with the pages of a dict {address pattern: html} instead of the network."""

    def __init__(self, module, parser):
        self.module, self.parser = module, parser
        self.host = module.Host()
        self.host.sessionEx = self
        self.host.cm.ph = _parsingHelper()
        self.boxes, self.requests, self.pages = [], [], {}
        for name in ("getPage", "getPageCFProtection"):
            setattr(self.host.cm, name, self.load)
        for name in ("getPage", "get_Page", "_getPage", "getPageWithCFBypass"):
            setattr(self.host, name, self.load)

    def open(self, *args, **kwargs):
        self.boxes.append(args)

    waitForFinishOpen = open

    def load(self, url, *args, **kwargs):
        self.requests.append("%s" % url)
        for pattern, html in self.pages.items():
            if re.search(pattern, "%s" % url):
                if html is None:
                    break
                self.host.listPages = (self.host.listPages + [(url, html)])[-3:]
                return True, _Str(html, {"url": "%s" % url, "status_code": 200})
        return False, None

    def handler(self, name, url, pages, Index=-1, rows=()):
        # the handler alone; rows: the list the user is in
        self.host.MAIN_URL = "/".join(url.split("/")[:3])
        self.pages, self.requests = pages, []
        self.host.listPages, self.host.currList = [], list(rows) or [_Item()]
        return self.host.listsItems(Index, url, name)

    def link(self, url, pages, mainUrl="", uhd=True):
        # the link the player gets for a video page
        self.host.MAIN_URL = mainUrl or "/".join(url.split("/")[:3])
        self.host.format4k = uhd
        self.pages, self.requests, self.boxes = pages, [], []
        return self.host.getResolvedURL(url)

    def choose(self, row, pages):
        # the row chosen by the user, with the paging rows of getListForItem()
        self.pages, self.requests = pages, []
        self.host.currList = [row]
        return self.host.getListForItem(0)


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    before = dict(sys.modules)
    try:
        yield Site(*_load(str(tmp_path_factory.mktemp("hostxxx"))))
    finally:
        for name in set(sys.modules) - set(before):
            del sys.modules[name]
        sys.modules.update(before)


@pytest.fixture(autouse=True)
def _fresh(site):
    site.host.searchWorker = False
    site.host.MAIN_URL = ""
    site.boxes = []


def _ids(value):
    return value[:40] if value.endswith("-clips") or "/" not in value and "<" not in value else ""


def videos(items):
    return [i for i in items if i.type == "VIDEO"]


def nextRow(items):
    rows = [i for i in items if i.imageType == "NEXT"]
    assert len(rows) <= 1
    return (rows[0].urlItems[0], rows[0].description.split(" ")[-1]) if rows else None


# ---- lists: next page

@pytest.mark.parametrize("name, url, html, nextUrl, number", [
    ("NEPORN-clips", "https://neporn.com/search/milf/", 'x from_videos:2">Next', "https://neporn.com/search?q=milf&mode=async&function=get_block"
        "&block_id=list_videos_videos_list_search_result&q=milf&category_ids=&sort_by=&from_videos=2&from_albums=2", "2"),
    ("ANYPORN-clips", "https://anyporn.com/newest/?sort_by=post_date&from=9", '<li class="next"><a data-parameters="from:10">Next</a><div class=\'item',
        "https://anyporn.com/newest/?sort_by=post_date&from=10", "10"),
    ("ANYPORN-clips", "https://anyporn.com/search/milf/", '<li class="next"><a data-parameters="from:2">Next</a><div class=\'item',
        "https://anyporn.com/search/milf/?from_videos=2", "2"),
    ("PORNDR-clips", "https://www.porndr.com/categories/18-year-old/", 'from:2">Next', "https://www.porndr.com/categories/18-year-old/2/", "2"),
    ("PORNDR-clips", "https://www.porndr.com/categories/18-year-old/2/", 'from:3">Next', "https://www.porndr.com/categories/18-year-old/3/", "3"),
    ("INDIANPORNTUBE-models", "https://indianporntube.net/models/page2.html",
        '<link rel="canonical" href="https://indianporntube.net/models/page2.html"><a class="next" href="page3.html">', "https://indianporntube.net/models/page3.html", "3"),
    ("HDTUBE-pornstars", "https://www.hdtube.porn/pornstars/", '<a href="https://www.hdtube.porn/pornstars/2/" rel="next">', "https://www.hdtube.porn/pornstars/2/", "2"),
    ("SEVEREPORN-clips", "https://severeporn.com/search/x/?mode=async&function=get_block&from_videos=2", 'next"><a data-parameters="from_videos:3">Next',
        "https://severeporn.com/search/x/?mode=async&function=get_block&block_id=list_videos_videos_list_search_result&from_videos=3", "3"),
    ("VAGINA-clips", "https://vagina.nl/sexfilms/newest", '<li class="next"><a href="/sexfilms/newest/page:12"', "https://vagina.nl/sexfilms/newest/page:12", "12"),
    ("TERKNL-clips", "https://www.terk.nl/?t=9", '<a href="/?t=10" class="next page"', "https://www.terk.nl/?t=10", "11"),
    ("NAKEDGIRLS-clips", "https://www.nakedgirls.mobi/a/2/", '<link href="https://www.nakedgirls.mobi/a/2/" rel="canonical"> more js data-page="3"',
        "https://www.nakedgirls.mobi/a/3/", "3"),
    ("cumlouder-girls", "https://www.cumlouder.com/girls/", '<link rel="next" href="https://www.cumlouder.com/girls/2/"/> class="btn-pagination" '
        'class="muestra-escena" href="/girl/a/"><img alt="A">', "https://www.cumlouder.com/girls/2/", "2"),
    ("TEENAGER365-clips", "https://teenager365.to/latest-updates/10/", '<link href="https://teenager365.to/latest-updates/10/" rel="canonical"/>'
        '<div class="pagination" id="x"><a data-parameters="from:11">Next</a></div>', "https://teenager365.to/latest-updates/11/", "11"),
    ("TEENAGER365-clips", "https://teenager365.to/search/b%C3%A4r/", '<div class="pagination" id="x"><a data-parameters="from:2">Next</a></div>',
        "https://teenager365.to/search/b%C3%A4r/?mode=async&function=get_block&block_id=list_videos_videos_list_search_result&q=b%C3%A4r&category_ids=&sort_by="
        "&from_videos=2&from_albums=2", "2"),
    ("PORNEKIP-clips", "https://www.pornekip.com/search/x/?mode=async&function=get_block&from_videos=2", '<div data-block-id="ab"><a data-parameters="from_videos:3">Next',
        "https://www.pornekip.com/search/x/?mode=async&function=get_block&block_id=ab&sort_by=&from_videos=3", "3"),
    ("DAFREEPORN-clips", "https://www.dafreeporn.com/search/x/?mode=async&from_videos=1", '<a data-parameters="from:2">Next',
        "https://www.dafreeporn.com/search/x/?mode=async&function=get_block&block_id=list_videos_videos_list_search_result&sort_by=&from_videos=2", "2"),
    ("MODPORN-clips", "https://modporn.com/search/x/?mode=async&from_videos=1", '<a data-parameters="from:2">Next',
        "https://modporn.com/search/x/?mode=async&function=get_block&block_id=list_videos_videos_list_search_result&q=x&category_ids=&sort_by=&from_videos=2&from_albums=2", "2"),
    ("MAXPORN-clips", "https://max.porn/top-rated/", '<div data-block-id="ab"><a data-parameters="sort_by:rating;from:2">\n<i>Next',
        "https://max.porn/top-rated/?mode=async&function=get_block&block_id=ab&sort_by=rating&from=2", "2"),
    ("TIKPORN-clips", "https://tik.porn/new", '<link rel="next" href="/new?page=2" >', "https://tik.porn/new?page=2", "2"),
], ids=_ids)
def test_next_page(site, name, url, html, nextUrl, number):
    assert nextRow(site.handler(name, url, {".": html})) == (nextUrl, number)


@pytest.mark.parametrize("name, url", [
    ("ORIENTAL SEX-clips", "https://www.oriental-sex.com/tube/9.html"),
    ("69TEENTUBE-clips", "https://69teentube.com/teen-videos/9/"),
    ("PARADISEHILL-folders", "https://en.paradisehill.cc/studios/?page=9"),
    ("BDSMTUBE-clips", "https://bdsm.one/best/p9/"),
    ("TIKPORN-clips", "https://tik.porn/new"),
], ids=_ids)
def test_last_page_has_no_next(site, name, url):
    assert nextRow(site.handler(name, url, {".": "<html></html>"})) is None


@pytest.mark.parametrize("name, url, html", [
    ("PORN4DAYS-clips", "https://porn4days.pw/newest/page9/", '<meta property="og:url" content="https://porn4days.pw/newest/page9">'
        '<li class="page-item active"><a class="page-link">9</a><li><a href="/newest/page9/">&raquo;</a></li></ol>'),
    ("PORNPAPA-clips", "https://www.pornpapa.com/latest-updates/9/", '<link href="https://www.pornpapa.com/latest-updates/9/" rel="canonical">'
        '<span class="disabled">9</span><a href="/latest-updates/9/">Next</a>'),
], ids=_ids)
def test_pager_link_to_the_same_page_is_no_next(site, name, url, html):
    assert nextRow(site.handler(name, url, {".": html})) is None


def test_xhamster_search_for_a_number(site):
    videoList = json.dumps([{"title": "t", "pageURL": "u%d" % i, "thumbURL": "x"} for i in range(44)])
    page = '<script>window.initials={"searchResult":{"videoThumbProps":%s}};</script>' % videoList
    assert nextRow(site.handler("XHAMSTER-clips", "https://xhamster.com/search/69", {".": page})) == ("https://xhamster.com/search/69?page=2", "2")


def test_uiporn_without_a_video_count_knows_no_last_page(site):
    page = '<link href="https://www.uiporn.com/latest-updates/" rel="canonical">%spagination-block <a data-parameters="from:2">Next</a>&raquo'
    jump = lambda html: [i.possibleTypesOfSearch for i in site.handler("UIPORN-clips", "https://www.uiporn.com/latest-updates/", {".": html}) if i.imageType == "JUMP"]  # noqa: E731
    assert jump(page % "") == []
    assert jump(page % "Videos (120)") == ["2"]


def test_xdporner_and_superporn_short_lists(site):
    card = 'item-box"><a href="/v/1"><img alt="T" src="/a.jpg">'
    assert len(videos(site.handler("XDPORNER-clips", "https://xdporner.com/category/x", {".": '<a href="/category/x?page=2">' + card}))) == 1
    assert site.handler("SUPERPORN-clips", "https://www.superporn.com/category/x", {".": '<b class="count-results">1,200 videos'}) == []


def test_bongacams_keeps_its_tab_on_page_two(site):
    answer = json.dumps({"models": [{"room": "public", "username": "a%d" % i, "display_name": "a", "thumb_image": "//x/a.{ext}", "vq": "hd"} for i in range(50)]})
    first = site.choose(_Item("Male", "", "CATEGORY", ["male"], "BONGACAMS-clips", "", "---male"), {".": answer})
    assert "livetab=male&online_only=true&offset=0&tag=male" in site.requests[-1]
    second = site.choose([i for i in first if i.imageType == "NEXT"][0], {".": answer})
    assert "livetab=male&online_only=true&offset=50&tag=male" in site.requests[-1]
    site.choose([i for i in second if i.imageType == "NEXT"][0], {".": answer})
    assert "livetab=male&online_only=true&offset=100&tag=male" in site.requests[-1]
    site.handler("BONGACAMS-clips", "blonde", {".": "<html>blocked</html>"})
    assert "livetab=females" in site.requests[0]


def test_next_page_of_the_global_search_counts_from_its_own_row(site):
    # (the counter of the Host belongs to the list opened last, these rows have no listPage)
    card = '<li class="item"><a href="/video/1/"><img alt="A" src="https://i.test/1.jpg"></a>'
    pages = {"veporn": json.dumps({"data": [], "nextCursor": "c"}), "bongacams": json.dumps({"models": [{"room": "public", "username": "a%d" % i, "display_name": "a", "thumb_image": "//x/a"} for i in range(50)]}),
        "familyporn": card + '<a class="next" href="/latest-updates/4/">Next</a>'}
    for name, url, mark in (("VEPORN-clips", "https://veporn.com/api?q=x&cursor=b", "next"), ("BONGACAMS-clips", "blonde", "Next"), ("familyporn-clips", "https://familyporn.tv/latest-updates/3/", None)):
        site.host.page = 40
        row = _Item("Next page", "Page: 3", possibleTypesOfSearch=mark, imageType="NEXT")
        items = site.handler(name, url, pages, Index=0, rows=[row])
        assert [i.description[-1:] for i in items if i.imageType == "NEXT"] == ["4"], name
    assert "offset=" not in site.requests[-1]


def test_whoreshub_more_categories(site):
    html = '<link href="https://www.whoreshub.com/categories/" rel="canonical"><a data-parameters="from:12">\n<span>Next'
    assert nextRow(site.handler("WHORESHUB", "https://www.whoreshub.com/categories/", {".": html})) == ("https://www.whoreshub.com/categories/12/", "12")


def test_xtits_more_categories(site):
    page = '<li class="next-pagin">\n<a href="/categories/%d/">Next</a>\n<li class="last">\n<a href="/categories/9/">Last</a>'
    assert nextRow(site.handler("XTITS", "https://www.xtits.com/categories/", {".": page % 2})) == ("https://www.xtits.com/categories/2/", "2")
    # last page: the first pager link leads back
    assert nextRow(site.handler("XTITS", "https://www.xtits.com/categories/9/", {".": page % 8})) is None
    assert nextRow(site.handler("XTITS", "https://www.xtits.com/categories/", {".": "<html></html>"})) is None


def test_familyporn_pages(site):
    card = '<li class="item"><a href="https://familyporn.tv/videos/1/"><img alt="It\'s one"></a>'
    pages = {r"/categories/2020/(\?sort_by=post_date|2/|3/)$": "<a>" + card}
    first = site.choose(_Item("c", "", "CATEGORY", ["https://familyporn.tv/categories/2020/?sort_by=post_date"], "familyporn-clips"), pages)
    second = [i for i in first if i.imageType == "NEXT"][0]
    assert second.urlItems[0] == "https://familyporn.tv/categories/2020/2/"
    assert videos(first)[0].name == "It's one"
    items = site.choose(second, pages)
    assert nextRow(items)[0] == "https://familyporn.tv/categories/2020/3/"
    # back in the first list and on again: still page 2, page 4 does not exist
    assert nextRow(site.choose(second, pages))[0] == "https://familyporn.tv/categories/2020/3/"
    assert nextRow(site.choose([i for i in items if i.imageType == "NEXT"][0], pages)) is None


# ---- lists: one odd card, a search, titles

@pytest.mark.parametrize("name, url, card", [
    ("LUSTYSEXTUBE", "https://lustysextube.com/categories/", 'th category" href="/c/%d/" category="A%d"> %s<'),
    ("LESB8", "https://lesb8.com/categories/", 'a class="item intr" href="/c/%d/" alt="A%d"><i>%s videos</i>'),
    ("BIGBOOBS", "https://bigboobsxxx.com/categories/", 'a class="intr" href="/c/%d/" title="A%d"><em> %s videos </em>'),
    ("TABOOTUBE", "https://www.tabootube.xxx/categories/", 'class="item" href="/c/%d/" title="A%d"><i>%s videos</i>'),
    ("LESLEZ", "https://leslez.com/categories/", 'section class="item"<a class="x" href="/c/%d/" title="A%d"> <i>%s videos</i>'),
    ("HOGTV", "https://hog.tv/categories", '"grid__item"><a href="/c/%d" title="A%d"><i class="counter">%s</i>'),
    ("FETISHSHRINE", "https://www.fetishshrine.com/categories/", '<a class="thumbs-list">class="thumb"><a href="/c/%d/" title="A%d"><i class="vids">%s</i>'),
    ("SHEMALETUBE", "https://www.shemaletubevideos.com/", '<div class="thumb"><a href="/c/%d.html" c title="A%d">Videos (%s)'),
], ids=_ids)
def test_category_without_a_plain_count(site, name, url, card):
    items = site.handler(name, url, {".": "<html>" + card % (1, 1, "250") + card % (2, 2, "1K") + card % (3, 3, "") + '<p class="bottom">'})
    pages = dict((i.name, i.possibleTypesOfSearch) for i in items if i.urlSeparateRequest == name + "-clips")
    assert pages["A1"] > 1 and not pages["A2"] and not pages["A3"]


@pytest.mark.parametrize("name, url, html", [
    ("LUSTYSEXTUBE-clips", "https://lustysextube.com/search/x/", '<link rel="canonical" href="https://lustysextube.com/search/x/"><a class="next" href="/search/x/2/">Next</a>'),
    ("LESB8-clips", "https://lesb8.com/search/x/", '<a class="infinitely_link" href="/search/x/2/" >'),
    ("SHEMALETUBE-clips", "https://www.shemaletubevideos.com/search/x/", '<a href="/search/x/2/" class="nn pagern">'),
], ids=_ids)
def test_search_does_not_take_the_page_count_of_the_menu(site, name, url, html):
    items = site.handler(name, url, {".": html}, rows=[_Item("last menu row", possibleTypesOfSearch=37)])
    assert nextRow(items)
    assert not [i for i in items if i.imageType == "JUMP" and i.possibleTypesOfSearch]


def test_vikiporn_tile_without_a_count(site):
    card = 'class="thumb"><a href="/c/%d/" title="A%d">%s'
    html = "categories-thumbs " + card % (1, 1, "(250)") + card % (2, 2, "") + "You can choose"
    assert "A1" in [i.name for i in site.handler("VIKIPORN", "https://www.vikiporn.com/categories/", {".": html})]


@pytest.mark.parametrize("name, url", [("HOGTV-clips", "https://hog.tv/search?q=x"), ("LESLEZ-clips", "https://leslez.com/search/x/"),
    ("FETISHSHRINE-clips", "https://www.fetishshrine.com/search/1/?q=x/"), ("VIKIPORN-clips", "https://www.vikiporn.com/search/?q=x"),
    ("XXXBUNKER-clips", "https://xxxbunker.com/search/x")], ids=_ids)
def test_search_without_the_menu_page_count(site, name, url):
    items = site.handler(name, url, {".": "<html></html>"}, rows=[_Item("last menu row", possibleTypesOfSearch=37)])
    assert not [i for i in items if i.imageType == "JUMP" and i.possibleTypesOfSearch == "37"]


@pytest.mark.parametrize("pad", [0, 4000])
@pytest.mark.parametrize("card", [
    '<div class="card"><a href="/video/%(n)d/clip"><img src="https://i.test/%(n)d.jpg"></a><span>1%(n)d:00</span><h3 class="title">It\'s %(n)d</h3>%(pad)s</div>',
    '<div class="card">%(pad)s<img src="https://i.test/%(n)d.jpg"><span>1%(n)d:00</span><h3 class="title">It\'s %(n)d</h3><a href="/video/%(n)d/clip">more</a></div>',
    '<li><a href="/video/%(n)d/clip"><img src="https://i.test/%(n)d.jpg"></a><p>%(pad)s</p><a href="/video/%(n)d/clip"><h3 class="title">It\'s %(n)d</h3></a><i>1%(n)d:00</i></li>',
])
def test_each_card_keeps_its_own_title_and_picture(site, card, pad):
    page = "<html><body><h1>x</h1><div>" + "".join(card % {"n": n, "pad": "x" * (pad // 2)} for n in range(1, 5)) + "</div></body></html>"
    for name, url in (("FAPLANE-clips", "https://faplane.com/new/"), ("FAPNFUCK-clips", "https://fapnfuck.com/new/")):
        rows = [(i.name, i.description[:7], i.iconimage) for i in videos(site.handler(name, url, {".": page}))]
        assert rows == [("It's %d" % n, "[1%d:00]" % n, "https://i.test/%d.jpg" % n) for n in range(1, 5)], name


def test_eroticmv_pictures(site):
    card = '<article><a href="https://eroticmv.com/film-%d/"><img src="p.png" data-src="https://i.test/%d.jpg"></a><a href="/genre/x/">G</a><h2><a href="https://eroticmv.com/film-%d/">Film %d</a></h2></article>'
    rows = videos(site.handler("EROTICMV-clips", "https://eroticmv.com/x/", {".": "".join(card % (n, n, n, n) for n in range(1, 5))}))
    assert [(i.name, i.iconimage) for i in rows] == [("Film %d" % n, "https://i.test/%d.jpg" % n) for n in range(1, 5)]


def test_redporn_single_pager_link(site):
    card = 'item js-thumb"><a href="/v/1" title="A"><img src="/a.jpg"><i>1:00</span>'
    assert len(videos(site.handler("REDPORN-clips", "https://www.redporn.xxx/c/", {".": '<ul class="b-pagi"><a href="/c/1/" >1</a><p class="clearfix">' + card}))) == 1


def test_global_search_without_hits_stays_empty(site):
    site.host.searchWorker = True
    for name in ("8KPORNER-clips", "HQFAP-clips"):
        assert site.handler(name, "https://8kporner.com/?search=x", {".": 'text-center no-videos-found'}) == []
    assert site.boxes == []


def test_titles_with_an_apostrophe(site):
    card = "<div class='item'><a href=\"https://anyporn.com/1/\"><img alt=\"It's Mom&amp;Dad\"></a>"
    assert videos(site.handler("ANYPORN-clips", "https://anyporn.com/newest/", {".": card}))[0].name == "It's Mom&Dad"
    card = 'rseothumb"><a href="/v/1"><img alt="Tom\'s &amp; Jerry" src="/a.jpg"></a><i class="dur">1:00</i>'
    assert videos(site.handler("ORIENTAL SEX-clips", "https://www.oriental-sex.com/tube/1.html", {".": card}))[0].name == "Tom's & Jerry"
    card = 'class="th" href="/rpn/1"><b class="title">Mrs. Smith | Part 2</b>'
    assert videos(site.handler("RUNPORN-clips", "https://run.porn/", {".": card}))[0].name == "Mrs. Smith | Part 2"
    text = site.host._attrText
    assert text("<img alt='a \"b\"' title=\"it's\">", "alt") == 'a "b"'
    assert text('<img alt="" title="x">', "alt") == ""


def test_4tube_keeps_the_letter_lists(site):
    page = '<a href="//www.4tube.com/category/anal">Anal</a><a href="/category/bbw">BBW</a><a href="/category/ass">Ass</a>'
    site.host.__dict__.pop("fourTubeLists", None)
    items = site.handler("4TUBE-categories", "https://www.4tube.com/a-z", {"/a-z": page})
    assert [i.urlItems[0] for i in items if i.urlSeparateRequest == "4TUBE-clips"][0] == "https://www.4tube.com/category/anal"
    items = site.handler("4TUBE-category-letter", "https://www.4tube.com/a-z#A", {"/a-z": page})
    assert [i.name for i in items] == ["Anal", "Ass"]
    assert site.requests == []


# ---- links: quality, requests, "no link"

def kvsPage(*heights):
    names = ["video_url", "video_alt_url", "video_alt_url2", "video_alt_url3"]
    rows = ["%s: 'https://cdn.test/get_file/1/%s/0/77/77_%dp.mp4/', postfix: '_%dp.mp4', %s_text: '%dp'" % (name, "a" * 42, h, h, name, h) for name, h in zip(names, heights)]
    return "<script>var flashvars = {\nvideo_id: '77',\nlicense_code: '$432515114269431',\n%s\n};</script>\"embedUrl\": \"https://e.test/embed/77\"," % ",\n".join(rows)


@pytest.mark.parametrize("url", [
    "https://faapy.com/videos/1/a/", "https://www.camhub.cc/videos/1/a/", "https://morehardporn.com/video/1/a/", "https://9vids.com/videos/1/a/",
    "https://www.pornekip.com/videos/1/a/", "https://www.fetishshrine.com/videos/1/a/", "https://www.uiporn.com/videos/1/a/", "https://mondetube.com/videos/1/a/",
    "https://www.inxxx.com/v/1/", "https://www.analdin.com/videos/1/a/", "https://www.pornicom.com/videos/1/a/", "https://ruleporn.com/a/", "https://www.megatube.xxx/a.html",
    "https://www.ah-me.com/videos/1/a/", "https://videosection.com/video/1", "https://www.tabootube.xxx/video/1/a/", "https://www.porndr.com/videos/1/a/", "https://www.3movs.com/videos/1/a/",
    "https://topvids.net/videos/1/a/", "https://www.deviants.com/videos/1/a/", "https://www.terk.nl/videos/1/a/", "https://hardsexvids.com/videos/1/a/", "https://www.milffox.com/a/",
    "https://www.justporn.com/video/1/a/", "https://shooshtime.com/videos/1/a/", "https://www.porn00.org/video/a/", "https://familyporn.tv/videos/1/a/", "https://hentai-moon.com/videos/1/a/",
    "https://www.cuckoldplacetube.com/videos/1/a/", "https://www.amazingcuckold.com/videos/1/a/", "https://shareanynudes.com/videos/1/a/", "https://www.lesbian8.com/videos/1/a/",
    "https://www.porngem.com/videos/1/a/", "https://www.xmegadrive.com/videos/1/a/",
], ids=lambda url: url.split("/")[2])
def test_best_quality_within_the_uhd_setting(site, url):
    assert "77_1080p.mp4" in site.link(url, {".": kvsPage(480, 720, 1080)})
    assert "77_1080p.mp4" in site.link(url, {".": kvsPage(480, 720, 1080, 2160)}, uhd=False)
    assert "77_2160p.mp4" in site.link(url, {".": kvsPage(480, 720, 1080, 2160)}, uhd=True)


@pytest.mark.parametrize("url", ["https://mondetube.com/videos/1/a/", "https://www.tabootube.xxx/video/a", "https://www.uiporn.com/videos/1/a/"], ids=lambda url: url.split("/")[2])
def test_quality_that_only_leads_to_the_login_is_no_link(site, url):
    # KVS, seen on the first two: the 720p entry of a guest is the page's own address with video_alt_url_redirect: '1'
    page = kvsPage(480).replace("};", ",video_alt_url: '%s', video_alt_url_text: '720p', video_alt_url_redirect: '1', video_alt_url_hd: '1'};" % url)
    assert "77_480p.mp4" in site.link(url, {".": page})


def test_oriental_sex_next_page_with_a_short_address(site):
    card = 'rseothumb"><a href="/v/1"><img alt="A" src="/a.jpg"></a><i class="dur">1:00</i>'
    rows = site.handler("ORIENTAL SEX-clips", "https://www.oriental-sex.com/tube/1.html", {".": card + '<a href="/tube/2.html" class="next" target="_self">'})
    assert nextRow(rows) == ("https://www.oriental-sex.com/tube/2.html", "2")


def test_hogtv_and_spankbang_quality_from_json(site):
    sources = json.dumps({"playerData": {"sources": [{"quality": "%dp" % h, "src": "//c.test/%d.mp4" % h} for h in (480, 720, 1080)]}})
    assert site.link("https://hog.tv/video/1/a", {".": sources}) == "https://c.test/1080.mp4"
    answer = json.dumps({"240p": ["https://c.test/240.mp4"], "480p": ["https://c.test/480.mp4"], "720p": ["https://c.test/720.mp4"], "320p": []})
    assert site.link("https://spankbang.com/a/video/b", {"api/videos/stream": answer, ".": '<div data-streamkey="k">'}) == "https://c.test/720.mp4"


@pytest.mark.parametrize("url, html, link", [
    ("https://fullxcinema.com/a/", "<meta contentURL content='https://c.test/a.mp4'>", "https://c.test/a.mp4"),
    ("https://teenxy.com/video/1/a/", "<source src='/get_file/a.mp4' type=", "https://teenxy.com/get_file/a.mp4"),
    ("https://warddogs.com/a/", "<video src='https://c.test/a.mp4'>", "https://c.test/a.mp4"),
    ("https://tik.porn/video/1", '"contentUrl":"https://c.test/a.mp4"', "https://c.test/a.mp4"),
    ("https://teenager365.to/videos/1/a/", kvsPage(720), "https://cdn.test/get_file/1/%s/0/77/77_720p.mp4/" % ("a" * 42)),
    ("https://hentaigasm.com/a/", "file: 'https://c.test/a.mp4'", "https://c.test/a.mp4"),
])
def test_video_page_is_loaded_once(site, url, html, link):
    site.host.cm.getURLRequestData = lambda params, *args: site.requests.append(params["url"]) or html
    assert site.link(url, {".": html}) == link
    assert site.requests.count(url) == 1

    def refused(*args):
        raise IOError("HTTP Error 403")
    site.host.cm.getURLRequestData = refused
    assert site.link(url, {".": html}) == link


@pytest.mark.parametrize("url, pages, link", [
    ("https://voe.sx/e/abc", {"sx/e/abc": "window.location.href = 'https://voe.test/e/abc';", "voe.test": "'hls': 'https://c.test/master.m3u8',"}, "https://c.test/master.m3u8"),
    ("https://www.katestube.com/videos/1/a/", {".": "license_code: 'x', video_url: 'https://c.test/a.mp4'"}, "https://c.test/a.mp4"),
    ("https://pornoflix.com/a/", {"player": "<a href='//c.test/a_720p.mp4'>", ".": '<div id="player">\n<iframe src="https://pornoflix.com/player/1">'}, "https://c.test/a_720p.mp4"),
    ("https://www.videosdemadurasx.com/a/", {".": 'player" content="https://e.test/1"'}, ""),
    ("https://pxp.news/a/", {".": "<html>"}, ""),
    ("https://porn4days.pw/a/", {".": "<div id=videoPlayer><iframe src='https://openload.co/embed/1'>"}, ""),
    ("https://9vids.com/videos/1/", {"embed": None, ".": "file: '/a.js', https://c.test/a.mp4?token=sesame&x=1 <iframe src='/embed/1'>"}, "https://c.test/a.mp4?token=sesame&x=1"),
    ("https://videosection.com/video/1", {".": 'streamUrl: "https:\\/\\/v.test\\/c\\/a\\/b\\/stream\\/x"'}, "https://v.test/c/a/b/stream/x"),
], ids=["voe", "katestube", "pornoflix", "videosdemadurasx", "pornxp", "porn4days", "9vids", "videosection"])
def test_link_of_a_page(site, url, pages, link):
    assert site.link(url, pages) == link
    assert not [request for request in site.requests if "embed/1" in request and "9vids" in request]


def test_jizzbunker_link_opened_from_another_site(site):
    pages = {"embed": "mp4 : 'x', 'src':'/get/a.mp4'", ".": '"embedUrl":"https:\\/\\/jizzbunker.com\\/embed\\/1"'}
    assert site.link("https://jizzbunker.com/1/a.html", pages, mainUrl="https://www.runporn.com") == "https://jizzbunker.com/get/a.mp4"


def test_site_that_does_not_answer_is_no_deleted_video(site):
    assert site.link("https://cambeauties.com/videos/1/", {}) == ""
    assert site.boxes == []


def test_xnxx_variant_keeps_its_headers(site, monkeypatch):
    monkeypatch.setattr(site.host, "_bestM3U8Variant", lambda *args, **kwargs: _Str("https://c.test/a%2Cb.m3u8", {"Referer": "r"}))
    link = site.link("https://www.xnxx.com/video-1/a", {".": "setVideoHLS('https://c.test/hls.m3u8');"})
    assert link == "https://c.test/a,b.m3u8" and link.meta.get("Referer") == "r"


def test_worldsex_cdn_with_range_support(site, monkeypatch):
    def load(url, params={}, *args, **kwargs):
        ranged = "Range" in params.get("header", {})
        html = "".join('<source src="https://c.test/a_%dp.mp4">' % h for h in (1080, 720, 480))
        return (False, None) if ranged else (True, _Str(html, {"url": "%s" % url, "status_code": 200}))
    monkeypatch.setattr(site.host.cm, "getPage", load)
    assert site.link("https://www.worldsex.com/videos/a.html", {".": "".join('<source src="https://c.test/a_%dp.mp4">' % h for h in (1080, 720, 480))}) == "https://c.test/a_1080p.mp4"


def test_page_without_a_link_is_not_loaded_nine_times(site):
    for url in ("https://www.tubewolf.com/movies/a/", "https://pornorussia.mobi/v/a.html"):
        assert site.link(url, {".": "<html></html>"}) == ""
        assert len(site.requests) == 2


def test_parser_of_a_link(site):
    site.host.MAIN_URL = "https://other.test"
    assert site.host.getParser("https://filemoon.sx/e/abc") == "xxxlist.txt"
    assert site.host.getParser("https://www.cuckoldsporn.com/videos/1/a/") == "https://www.cuckoldsporn.com"


# ---- texts

@pytest.mark.parametrize("text, plain", [
    ("Anna &#40;HD&#41;", "Anna (HD)"), ("A&#44; B", "A, B"), ("1&#47;2", "1/2"), ("5&#45;6", "5-6"), ("&#034;x&#034;", '"x"'), ("a&commat;b", "a@b"),
    ("Mom &Amp; Dad", "Mom & Dad"), ("&Quot;A&Quot;", '"A"'), ("A &Gt; B &Lt; C", "A > B < C"), ("It&#X27;s", "It's"), ("&lt;3", "<3"), ("Ren&eacute;e &copy;", "Ren\xe9e \xa9"),
    ("S&atilde;o caf&eacute; &#233;", "S\xe3o caf\xe9 \xe9"), ("&#x4e2d;", "\u4e2d"), ("AT&T; a&b;c", "AT&T; a&b;c"), ("&nothing;", "&nothing;"),
])
def test_entities_in_titles(site, text, plain):
    assert site.parser.decodeHtml(text) == plain


def test_escaped_link(site):
    assert site.parser.decodeUrl("https%3A%2F%2Fc.test%2Fa%20b%23c.mp4%3Fx%3D%252F") == "https://c.test/a%20b#c.mp4?x=%2F"


# ---- sites rebuilt in 12.2026

def test_avexxx_playback_address(site):
    answer = '{"url":"https://cdn.test/a.mp4","variants":[{"url":"https://cdn.test/480.mp4","height":480},{"url":"https://cdn.test/720.mp4","height":720}]}'
    link = site.link("https://avexxx.com/watch/a_1", {"/playback": answer, ".": '<div data-playback-url="/watch/a_1/playback">'})
    assert link.startswith("https://cdn.test/720.mp4")
    assert not site.link("https://avexxx.com/watch/a_1", {"/playback": "error", ".": '<div data-playback-url="/watch/a_1/playback">'})


def test_avexxx_list(site):
    card = '<article class="tube-card"><img src="https://cdn.test/p.jpg"><div class="tube-card-meta"><span>Today</span> <span>370 views</span></div><h2><a href="/watch/a_1" title="It&#39;s A">A</a></h2></article>'
    items = site.handler("AVEXXX-clips", "https://avexxx.com/videos", {".": card + '<a rel="next" href="/videos?page=2&amp;x=1">'})
    assert (items[0].name, items[0].urlItems[0].url) == ("It's A", "https://avexxx.com/watch/a_1")
    assert items[-1].urlItems[0] == "https://avexxx.com/videos?page=2&x=1"


def test_pimpbunny_next_page_of_a_search_is_the_videos_one(site):
    card = '<a class="_root_1 b6m-video" href="/videos/a/"><img src="https://pimpbunny.com/1.jpg?format=avif&amp;quality=100" alt="A"><div class="_duration_1">04:33</div></a>'
    pager = "".join('<a href="/search/x/?%s_page=2" aria-label="Next page">' % x for x in ("videos", "models", "albums"))
    items = site.handler("PIMPBUNNY-clips", "https://pimpbunny.com/search/x/", {".": card + pager})
    assert items[0].iconimage.endswith("format=avif&quality=100")
    assert items[-1].urlItems[0] == "https://pimpbunny.com/search/x/?videos_page=2"


def test_minified_netfapx_list(site):
    card = '<article\nclass=pinbox><a\nhref=https://netfapx.com/2026/12/%s/ ><img\nid=1 src=https://netfapx.com/%s.jpg width=350 alt="%s"></a></article>'
    page = "<link\nrel=next href=https://netfapx.com/page/2/ >" + card % ("a", "a", "A") + card % ("b", "b", "B")
    items = site.handler("NETFAPX-clips", "https://netfapx.com/", {".": page})
    assert [i.name for i in videos(items)] == ["A", "B"]
    assert items[-1].urlItems[0] == "https://netfapx.com/page/2/"


def test_bdsmtube_and_megatube_files(site):
    assert site.link("https://bdsm.one/vids/12/a/", {"/video/12/stream": '{"high":"https://v.test/h.mp4","low":"https://v.test/l.mp4"}'}).startswith("https://v.test/h.mp4")
    page = '<div data-hd="https://www.megatube.xxx/get_file/1/a.mp4/" data-sd="https://www.megatube.xxx/get_file/1/a_low.mp4/">'
    assert site.link("https://www.megatube.xxx/a.html", {".": page}) == "https://www.megatube.xxx/get_file/1/a.mp4"


def test_vagina_age_page_is_confirmed(site):
    gate = '<form method="post" action="/leeftijd"><input type="hidden" name="t" value="12ab"><input type="hidden" name="r" value="/x"></form>'
    page = '<div class="list-item "><a href="/sexfilms/view/a" class="thumbnail-link" title="A"><img src="data:x" data-src="https://c.test/1.jpg"></a>'
    items = site.handler("VAGINA-clips", "https://vagina.nl/sexfilms/newest", {"/leeftijd": page, ".": gate})
    assert videos(items)[0].urlItems[0].url == "https://vagina.nl/sexfilms/view/a"
    assert videos(site.handler("VAGINA-clips", "https://vagina.nl/sexfilms/newest", {".": gate})) == []


def test_xtremestream_token_player_over_the_local_server(site, monkeypatch):
    mask = hashlib.sha256(b"M|ab|tok").digest()
    manifest = json.dumps({"cdn": ["c.test"], "720": {"n": 1, "td": 6, "durs": [6]}}).encode()
    answers = {"key": b"k" * 16, "manifest": bytes(x ^ mask[i % 32] for i, x in enumerate(manifest))}
    served = []

    def local(name, playlist, keyPath, key):
        served.append((playlist, keyPath, key))
        return "http://127.0.0.1:1/dash/x.m3u8"
    monkeypatch.setattr(site.host.__class__, "_xtremestreamRead", lambda self, url, header: answers[url.split("&op=")[1]], raising=False)
    for helper, start, reason in ((local, "http://127.0.0.1:", "hlsseg1,hlsseg2"), (lambda *a: None, "", None)):
        monkeypatch.setattr(site.parser, "localPlaylistUrl", helper)
        url = site.host._xtremestreamToken("https://x.xtremestream.xyz", "ab", "tok", "https://x.xtremestream.xyz/p", "UA")
        assert url.startswith(start) and url.meta["iptv_buffering"] == "required" and url.meta.get("iptv_buffering_reason") == reason
    playlist, keyPath, key = served[0]
    assert 'URI="%s"' % keyPath in playlist and "https://c.test/cdn/down/ab/720_enc/7200.html" in playlist and key == b"k" * 16
