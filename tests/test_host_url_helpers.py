# Offline tests of url helpers taken from the host sources (they need Enigma2 to import):
# - selectDomain(): the domain found once per session belongs to the "alternative domain" setting it was found with,
#   and only a domain that answered with the site is remembered
# - the url clean-up of the Arabic hosts: raw Arabic slugs become percent-encoded, a search word with & + # % arrives
#   at the site as it was typed
import ast
import os
import re
from urllib.parse import quote, unquote

import pytest

HOSTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "IPTVPlayer", "hosts")


class Base(object):

    @staticmethod
    def getFullUrl(self_or_url, url=None):
        url = self_or_url if url is None else url
        return url if url.startswith("http") else "https://site.example/" + url.lstrip("/")


def _load(host, func, ns, className=None):
    """the class of a host with only the method func and the simple class attributes"""
    with open(os.path.join(HOSTS, "host%s.py" % host), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for cls in [n for n in tree.body if isinstance(n, ast.ClassDef)]:
        body = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in (func, "_isSite")]
        if [n for n in body if n.name == func]:
            break
    body += [n for n in cls.body if isinstance(n, ast.Assign) and n.targets[0].id.startswith("DOMAIN_CACHE")]
    stub = ast.ClassDef(name=cls.name, bases=[ast.Name(id="CBaseHostClass", ctx=ast.Load())], keywords=[], body=body, decorator_list=[])
    ns = dict({"re": re, "urllib_quote": quote, "urllib_unquote": unquote, "printExc": lambda *a: None, "printDBG": lambda *a: None,
               "CBaseHostClass": Base}, **ns)
    exec(compile(ast.fix_missing_locations(ast.Module(body=[stub], type_ignores=[])), host, "exec"), ns)
    return ns[cls.name]


class Page(str):
    """a page that holds every marker the hosts look for"""

    def __contains__(self, _marker):
        return True

    def lower(self):
        return self


class Cm(object):

    def __init__(self, dead):
        self.dead = dead
        self.meta = {}

    def isValidUrl(self, url):
        return url.startswith("http")

    def getBaseUrl(self, url):
        return re.match(r"https?://[^/]+/", url).group(0)

    def getPage(self, url, *_args):
        self.meta = {} if self.dead else {"url": url, "status_code": 200}
        data = Page("")
        data.meta = self.meta
        return not self.dead, data

    getPageCFProtection = getPage


class AnyUrl(object):

    def match(self, url):
        return url.startswith("http")

    def findall(self, _data):
        return []


class Setting(object):
    value = ""


ALT_DOMAIN_HOSTS = {"aflamtop": "", "ahwaktv": "", "alfajertv": "", "alooytv": "", "aradrama": "aradramtv", "cimacity": "", "cimalight": "",
                    "cimalina": "", "cpasmal": "", "dulourd": "", "egydead": "", "filmoflix": "", "fivetv": "", "shoffree": "", "showbox": "",
                    "topcinema": "", "wecima": "", "wecimacx": ""}


def _domainHost(host, setting):
    plugin = type("Plugin", (), {"%s_alt_domain" % (ALT_DOMAIN_HOSTS[host] or host): setting})
    config = type("Config", (), {"plugins": type("Plugins", (), {"iptvplayer": plugin})})
    default = "https://default.example/"
    cls = _load(host, "selectDomain", {
        "config": config, "gettytul": lambda: default, "DOMAINS": (default,), "MIRRORS": (), "DEFAULT_DOMAIN": default, "ENTRY_DOMAIN": default,
        "HUB_URL": "https://hub.example/", "SITE_MARKER": "x", "SITE_URL_RE": AnyUrl(), "SITE_DOMAIN_RE": AnyUrl(),
        "GetCookieDir": lambda name: name})

    def domain(dead=False):
        obj = cls()
        obj.MAIN_URL, obj.HEADER, obj.defaultParams = None, {}, {}
        obj.cm = Cm(dead)
        obj.getPage = obj.cm.getPage
        obj._params = obj.getProxy = lambda: {}
        obj._isBlocked = lambda data: False
        obj._isSite = lambda url, data: True
        obj.selectDomain()
        return obj.MAIN_URL

    return cls, domain


@pytest.mark.parametrize("host", sorted(ALT_DOMAIN_HOSTS))
def test_changed_alternative_domain_is_used_at_once(host):
    setting = Setting()
    _cls, domain = _domainHost(host, setting)
    assert domain() == "https://default.example/"
    setting.value = "https://new.example"
    assert domain() == "https://new.example/"
    # the same setting: the domain found before, without a request
    assert domain(dead=True) == "https://new.example/"
    setting.value = ""
    assert domain() == "https://default.example/"


@pytest.mark.parametrize("host", sorted(ALT_DOMAIN_HOSTS))
def test_domain_without_an_answer_is_not_remembered(host):
    cls, domain = _domainHost(host, Setting())
    domain(dead=True)
    assert not cls.DOMAIN_CACHE


QUERY_HOSTS = {"3seq": "_canonUrl", "aflaam": "_canonUrl", "aflamfree": "_quote", "aflamtop": "_rebase", "ahwaktv": "_rebase", "akoam": "_canonUrl",
               "akwamold": "_canonUrl", "alfajertv": "_rebase", "animeup": "_quote", "animezid": "_quote", "aradrama": "_rebase",
               "asi1tv": "_canonUrl", "asia2tv": "_quote", "asia4arabs": "_quote", "cimacity": "_rebase", "cimaclub": "_canonUrl",
               "cimalight": "_rebase", "cimanow": "_quote", "cinemana": "_quote", "egydead": "_canonUrl", "faselhdcom": "_canonUrl",
               "fivetv": "_rebase", "shoffree": "_rebase", "shooflive": "_quote", "wecima": "_canonUrl", "wikicourses": "_canonUrl",
               "witanime": "_canonUrl"}


class NoDomain(object):

    def sub(self, _new, url, *_args):
        return url


def _clean(host, url):
    cls = _load(host, QUERY_HOSTS[host], {"SITE_URL_RE": NoDomain(), "SITE_DOMAIN_RE": NoDomain()})
    obj = cls()
    obj.MAIN_URL = "https://site.example/"
    return getattr(obj, QUERY_HOSTS[host])(url)


@pytest.mark.parametrize("host", sorted(QUERY_HOSTS))
def test_search_word_keeps_its_special_characters(host):
    word = "Tom & J+C #1 100%"
    slug = "مسلسل"
    url = _clean(host, "https://site.example/%s/?s=%s&amp;page=2" % (slug, quote(word)))
    path, query = url.split("?", 1)
    assert path.lower() == "https://site.example/%s/" % quote(slug).lower()
    word2, page = query.split("&")
    assert unquote(word2) == "s=" + word and page == "page=2"
    # cleaning a clean url changes nothing (watched keys, favourites, downloaded marker)
    assert _clean(host, url) == url


@pytest.mark.parametrize("host", sorted(set(QUERY_HOSTS) - {"faselhdcom"}))
def test_raw_arabic_in_a_pager_link_is_encoded(host):
    url = _clean(host, "https://site.example/search?q=مسلسل&page=2")
    assert url.lower() == ("https://site.example/search?q=%s&page=2" % quote("مسلسل")).lower()


@pytest.mark.parametrize("host", ("3seq", "akwamold", "cimanow"))
def test_search_word_in_the_path_keeps_its_special_characters(host):
    word = "What? A/B #1 100%"
    url = _clean(host, "https://site.example/search/%s/page/2/" % quote(word, safe=""))
    assert "?" not in url and "#" not in url
    assert unquote(url.split("/search/")[1].rsplit("/page/")[0]) == word
    assert _clean(host, url) == url
