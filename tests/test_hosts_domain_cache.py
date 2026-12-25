# "Alternative domain": the domain found once is kept for the running GUI - but only one that answered, and only for the
# setting it was found with.
import pytest

from host_stub_loader import loadHost

# host, class, setting, what the start page of the site contains
HOSTS = [("hawak", "Hawak", "hawak_alt_domain", "MELODYURL"), ("kirmalk", "KirMalk", "kirmalk_alt_domain", "video-card"),
         ("laroza", "Laroza", "laroza_alt_domain", u"فيديو لاروزا"), ("qfilm", "QFilm", "qfilm_alt_domain", "pm-video-thumb"),
         ("myseed", "MySeed", "myseed_alt_domain", u"ماي سيد MySeed"), ("kinogo", "KinoGo", "kinogo_alt_domain", "x")]
IDS = [x[0] for x in HOSTS]


def _open(module, cls, pages):
    # a new host object, as every time the user opens the host
    host = getattr(module, cls)()
    host.cm.pages = pages
    host.MAIN_URL = None
    host.selectDomain()
    return host


@pytest.mark.parametrize("name, cls, setting, marker", HOSTS, ids=IDS)
def test_changed_setting_is_used_at_once(name, cls, setting, marker):
    module = loadHost(name)
    option = getattr(module.config.plugins.iptvplayer, setting)
    other = "https://kinogo.other/" if name == "kinogo" else "https://other.example/"
    pages = [(module.gettytul(), marker), (other, marker)]
    option.value = ""
    first = _open(module, cls, pages)
    assert first.MAIN_URL == module.gettytul()
    # opened again: no request
    assert _open(module, cls, pages).cm.requests == []
    option.value = other
    assert _open(module, cls, pages).MAIN_URL == other
    option.value = ""
    assert _open(module, cls, pages).MAIN_URL == module.gettytul()


@pytest.mark.parametrize("name, cls, setting, marker", HOSTS, ids=IDS)
def test_failed_check_is_not_kept(name, cls, setting, marker):
    module = loadHost(name)
    getattr(module.config.plugins.iptvplayer, setting).value = ""
    assert _open(module, cls, []).MAIN_URL == module.gettytul()
    host = _open(module, cls, [("", marker)])
    assert host.cm.requests, "the next opening must check the domain again"


@pytest.mark.parametrize("name, cls, page, found", [
    ("okanime", "OkAnime", '<a href="https://ww9.okanime.xyz/anime-list">', "https://ww9.okanime.xyz/")])
def test_mirror_of_the_landing_page(name, cls, page, found):
    module = loadHost(name)
    assert _open(module, cls, []).MAIN_URL == module.gettytul()
    assert _open(module, cls, [("", page)]).MAIN_URL == found
    host = _open(module, cls, [])
    assert host.MAIN_URL == found and host.cm.requests == []


def test_ifushaar_redirect():
    module = loadHost("ifushaar")
    assert _open(module, "IFushaar", []).MAIN_URL == module.gettytul()
    module.REDIRECTOR_URL = "https://v9.ifushaar.com/home/"
    assert _open(module, "IFushaar", [("", "x")]).MAIN_URL == "https://v9.ifushaar.com/"
    assert _open(module, "IFushaar", []).MAIN_URL == "https://v9.ifushaar.com/"
