# pCommon: a site found on its new domain by getPageCFProtection (the MyE2i browser followed the old domain's
# redirect, FaselHD fasel-hd.co -> faselhd.cc) - _movedUrl() picks the browser's host, _applyMovedHost() sends
# later requests there. pCommon itself needs enigma2, so only the helpers are taken out of the source.
import ast
import os
from urllib.parse import urlparse, urlunparse

import pytest

SOURCE = os.path.join(os.path.dirname(__file__), "..", "IPTVPlayer", "libs", "pCommon.py")
NAMES = ("_movedHosts", "_impersonateDomain", "_movedUrl", "_applyMovedHost")


class strwithmeta(str):
    def __new__(cls, value, meta=None):
        obj = str.__new__(cls, value)
        obj.meta = dict(meta or {})
        return obj


@pytest.fixture()
def ns():
    with open(SOURCE, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    nodes = [n for n in tree.body if (isinstance(n, ast.FunctionDef) and n.name in NAMES)
             or (isinstance(n, ast.Assign) and any(getattr(t, "id", None) in NAMES for t in n.targets))]
    assert len(nodes) == len(NAMES)
    namespace = {"urlparse": urlparse, "urlunparse": urlunparse, "strwithmeta": strwithmeta}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), SOURCE, "exec"), namespace)
    return namespace


def test_browser_on_new_domain(ns):
    moved = ns["_movedUrl"]("https://www.fasel-hd.co/movies/page/2?x=1", "https://www.faselhd.cc/movies/#e2itcf_sep_c=1")
    assert moved == "https://www.faselhd.cc/movies/page/2?x=1"  # path and query of the request, host of the browser


def test_same_site_is_no_move(ns):
    movedUrl = ns["_movedUrl"]
    assert movedUrl("https://faselhd.cc/a", "https://www.faselhd.cc/b") == ""  # only "www." differs
    assert movedUrl("https://faselhd.cc/a", "") == ""  # older extension without "url"
    assert movedUrl("https://faselhd.cc/a", "chrome-extension://abc/page.html") == ""


def test_apply_moved_host_keeps_meta(ns):
    ns["_movedHosts"]["www.fasel-hd.co"] = ("https", "www.faselhd.cc")
    url = strwithmeta("http://www.fasel-hd.co/img/a.jpg", {"Referer": "x"})
    out = ns["_applyMovedHost"](url)
    assert out == "https://www.faselhd.cc/img/a.jpg"
    assert out.meta == {"Referer": "x"}
    assert ns["_applyMovedHost"]("https://other.site/a") == "https://other.site/a"
