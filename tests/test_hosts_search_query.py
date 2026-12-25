# Search words with "&", "#", "+" or "%" and Arabic words must reach the site as they were typed: the helpers that bring
# the sites' links into one percent-encoded form must not unquote the query.
from urllib.parse import parse_qs, quote_plus, unquote, urlsplit

import pytest

from host_stub_loader import loadHost

WORDS = u"Tom & Jerry #1 100% a+b حب"
# host, class, helper of the finished url, query key
HOSTS = [("hawak", "Hawak", "_rebase", "keywords"), ("ifushaar", "IFushaar", "_rebase", "s"), ("kirmalk", "KirMalk", "_rebase", "keywords"),
         ("laroza", "Laroza", "_rebase", "keywords"), ("qfilm", "QFilm", "_rebase", "keywords"), ("myseed", "MySeed", "_rebase", "word"),
         ("okanime", "OkAnime", "_rebase", "q"), ("movizhome", "MovizHome", "_canonUrl", "s"), ("mycima", "MyCima", "_canonUrl", "keywords"),
         ("moviztime", "MovizTime", "_canonUrl", "s"), ("q3isk", "Q3isk", "_canonUrl", "query"), ("ristoanime", "RistoAnime", "_canonUrl", "s"),
         ("krmzy", "Krmzy", "_canonUrl", "s"), ("ifilm", "IFilmArabicHost", "_fullUrl", "searchstring")]


def _host(name, cls):
    module = loadHost(name)
    host = getattr(module, cls)()
    host.MAIN_URL = host.MAIN_URL or module.gettytul()
    return host


@pytest.mark.parametrize("name, cls, helper, key", HOSTS, ids=[x[0] for x in HOSTS])
def test_search_words_survive(name, cls, helper, key):
    host = _host(name, cls)
    canon = getattr(host, helper)
    url = host.MAIN_URL + "find/?%s=%s&page=2" % (key, quote_plus(WORDS))
    # the helpers run more than once on the same url (list, pager, request)
    for _i in range(3):
        url = canon(url)
        assert parse_qs(urlsplit(url).query) == {key: [WORDS], "page": ["2"]}, url
    assert url.isascii()


@pytest.mark.parametrize("name, cls, helper, key", HOSTS, ids=[x[0] for x in HOSTS])
def test_raw_arabic_links_become_ascii(name, cls, helper, key):
    host = _host(name, cls)
    canon = getattr(host, helper)
    raw = host.MAIN_URL + u"قسم/a b/?%s=أنت محبوبي&page=2" % key
    url = canon(raw)
    assert url.isascii() and unquote(url) == raw
    # the raw and the encoded form of a slug are the same page, also with small hex digits
    slug = host.MAIN_URL + u"قسم/"
    encoded = host.MAIN_URL + "%d9%82%d8%b3%d9%85/"
    assert canon(slug) == canon(encoded) == canon(canon(slug))


def test_krmzy_search_words_in_the_path():
    host = _host("krmzy", "Krmzy")
    asked = []
    host.listItems = lambda cItem: asked.append(host._canonUrl(cItem["url"]))
    host.listSearchResult({}, " what? 50% A/B #1 & c ", "")
    assert asked == [host.MAIN_URL + "search/what%2050%20A%20B%201%20&%20c/"]


@pytest.mark.parametrize("words", [u"küche & bad", u"schön", u"Straße 100%"])
def test_movie2kcx_search(words):
    host = _host("movie2kcx", "Movie2kcx")
    host.getPage("%ssearch?q=%s&page=1" % (host.MAIN_URL, quote_plus(words)))
    assert parse_qs(urlsplit(host.cm.requests[-1]).query)["q"] == [words]
    # raw links of the site
    host.getPage(host.MAIN_URL + u"genres/Komödie x")
    assert host.cm.requests[-1] == host.MAIN_URL + "genres/Kom%C3%B6die%20x"
