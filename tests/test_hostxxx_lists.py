# Offline tests for the lists of IPTVPlayer/hosts/hostxxx.py: the real hostxxx.py and xxxparser.py are loaded with stand-ins
# for everything that needs Enigma2, the pages are made up - no request leaves the PC.
import base64
import hashlib
import importlib.util
import json
import os
import re
import sys
import threading
import types

import pytest

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "IPTVPlayer")
BASE = "Plugins.Extensions.IPTVPlayer"


class _Item(object):
	def __init__(self, default=None, **kwargs):
		self.value = default

	def save(self):
		pass


class _Config(object):
	def __getattr__(self, name):
		value = _Config()
		setattr(self, name, value)
		return value


class _Meta(str):
	def __new__(cls, value, meta=None):
		obj = str.__new__(cls, value)
		obj.meta = dict(meta or {})
		return obj


class _Row(object):
	TYPE_CATEGORY, TYPE_VIDEO, TYPE_SEARCH, TYPE_ARTICLE, TYPE_MARKER, TYPE_PICTURE = "CATEGORY", "VIDEO", "SEARCH", "ARTICLE", "MARKER", "PICTURE"
	TYPE_SEARCH_HISTORY, TYPE_SEARCH_HISTORY_DELETE, TYPE_SEARCH_HISTORY_EDITOR = "SH", "SHD", "SHE"

	def __init__(self, name="", description="", type="", urlItems=[], urlSeparateRequest=0, iconimage="", possibleTypesOfSearch=None, imageType=""):
		self.name, self.description, self.type, self.urlItems = name, description, type, urlItems
		self.urlSeparateRequest, self.iconimage, self.possibleTypesOfSearch, self.imageType = urlSeparateRequest, iconimage, possibleTypesOfSearch, imageType


class _Url(object):
	def __init__(self, name="", url="", urlNeedsResolve=0):
		self.name, self.url, self.urlNeedsResolve = name, url, urlNeedsResolve


class _RetHost(object):
	OK, ERROR, NOT_IMPLEMENTED = "OK", "ERROR", "NOT_IMPLEMENTED"

	def __init__(self, status, value=None, message=""):
		self.status, self.value, self.message = status, value or [], message


class _Web(object):
	# the page downloads: pages = [(address pattern, page or HTTP status)], requests = what was asked for
	pages, requests, params = [], [], []


class _Common(object):
	def __init__(self):
		self.meta = {}

	@staticmethod
	def getDefaultHeader(browser=None):
		return {"User-Agent": "UA %s" % browser}

	def getPage(self, url, params=None, post_data=None):
		_Web.requests.append("%s" % url)
		_Web.params.append(dict(params or {}))
		for pattern, page in _Web.pages:
			if re.search(pattern, "%s" % url):
				if isinstance(page, int):
					self.meta = {"status_code": page}
					return False, None
				self.meta = {"status_code": 200}
				return True, page
		self.meta = {}
		return False, None

	def getPageCFProtection(self, url, params=None, post_data=None):
		return self.getPage(url, params, post_data)

	def getURLRequestData(self, params, post_data=None):
		_Web.requests.append("past getPage: %s" % params["url"])
		raise OSError("timed out")

	def getCookieHeader(self, *args, **kwargs):
		return ""

	def getFullUrl(self, url, mainUrl=""):
		return url


class _HostBase(object):
	def __init__(self, params=None):
		self.cm = _Common()
		self.history = types.SimpleNamespace(getHistoryList=lambda: [], addHistoryItem=lambda *args: None)
		self.sessionEx = types.SimpleNamespace(waitForFinishOpen=lambda *args, **kwargs: (True,))


class _HostError(object):
	text = ""

	@classmethod
	def set(cls, text=""):
		cls.text = text

	@classmethod
	def get(cls, clear=True):
		text = cls.text
		if clear:
			cls.text = ""
		return text


def _urlparser():
	return types.SimpleNamespace(checkHostSupport=lambda url: 0)


_urlparser.decorateUrl = lambda url, meta=None: _Meta(url, meta)


def _cut(relPath, start, end):
	with open(os.path.join(ROOT, relPath), encoding="utf-8") as f:
		source = f.read()
	begin = source.index(start)
	return source[begin:source.index(end, begin + 10)]


@pytest.fixture(scope="module")
def xxx(tmp_path_factory):
	folder = str(tmp_path_factory.mktemp("hostxxx"))
	before = dict(sys.modules)
	for name in [n for n in sys.modules if n.split(".")[0] in ("Plugins", "Components", "Screens", "Tools")]:
		del sys.modules[name]

	def module(name, path=None, **names):
		mod = types.ModuleType(name)
		mod.__dict__.update(names)
		if path:
			mod.__path__ = [path]
		sys.modules[name] = mod
		return mod

	def nothing(*args, **kwargs):
		return None

	def load(name, *path):
		spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *path))
		mod = importlib.util.module_from_spec(spec)
		sys.modules[name] = mod
		spec.loader.exec_module(mod)
		return mod

	module("Plugins", "")
	module("Plugins.Extensions", "")
	module(BASE, ROOT)
	for sub in ("components", "tools", "libs", "p2p3", "iptvdm"):
		module(BASE + "." + sub, os.path.join(ROOT, sub))
	module(BASE + ".libs.youtube_dl", os.path.join(ROOT, "libs", "youtube_dl"))
	module("Components", "")
	module("Components.config", config=_Config(), ConfigSelection=_Item, ConfigYesNo=_Item, ConfigDirectory=_Item, ConfigText=_Item, configfile=_Item(), getConfigListEntry=lambda *args: args)
	module("Screens", "")
	module("Screens.MessageBox", MessageBox=types.SimpleNamespace(TYPE_YESNO=0, TYPE_INFO=1, TYPE_ERROR=3))
	module("Tools", "")
	module("Tools.Directories", resolveFilename=lambda *args: "", SCOPE_PLUGINS=0, fileExists=os.path.exists)
	inFolder = lambda *args: os.path.join(folder, args[-1] if args else "")  # noqa: E731
	module(BASE + ".tools.iptvtools", printDBG=nothing, printExc=nothing, byteify=lambda value, *args, **kwargs: value, GetCookieDir=lambda *args: folder,
		GetConfigSubDir=inFolder, GetCacheSubDir=inFolder, AtomicWriteText=nothing, GetTmpDir=lambda *args: folder)
	module(BASE + ".tools.iptvtypes", strwithmeta=_Meta)
	module(BASE + ".tools.iptvfilehost", IPTVFileHost=object)
	module(BASE + ".tools.iptvwatchedhelper", IPTVWatchedHelper=object)
	module(BASE + ".tools.iptvpaging", takePresetJumpPage=nothing)
	module(BASE + ".tools.e2ijs", js_execute=nothing)
	module(BASE + ".iptvdm.iptvdh", DMHelper=object)
	module(BASE + ".components.ihost", IHost=object, CDisplayListItem=_Row, RetHost=_RetHost, CUrlItem=_Url, CBaseHostClass=_HostBase, ArticleContent=object)
	module(BASE + ".components.iptvplayerinit", TranslateTXT=lambda text: text, GetIPTVNotify=lambda: types.SimpleNamespace(push=nothing),
		SetIPTVPlayerLastHostError=_HostError.set, GetIPTVPlayerLastHostError=_HostError.get)
	module(BASE + ".components.configsecret", ConfigSecret=_Item)
	module(BASE + ".components.iptvconfigmenu", IsSidecarEnabled=lambda: False)
	module(BASE + ".components.iptvchoicebox", IPTVChoiceBoxItem=object, IPTVChoiceBoxWidget=object)
	module(BASE + ".components.e2ivkselector", GetVirtualKeyboard=nothing, GetNumericKeyboard=nothing)
	module(BASE + ".components.searchhistoryeditor", SearchHistoryEditor=object)
	module(BASE + ".components.asynccall", IsThreadTerminated=lambda *args: False, AsyncMethod=nothing)
	module(BASE + ".libs.linklisteditor", openLinkListFileEditor=nothing)
	module(BASE + ".libs.urlparser", urlparser=_urlparser)
	module(BASE + ".libs.urlparserhelper", getDirectM3U8Playlist=nothing, localPlaylistUrl=lambda *a: None, unpackJSPlayerParams=nothing, TEAMCASTPL_decryptPlayerParams=nothing)
	module(BASE + ".libs.urlmetahelper", buildSidecarFromItem=nothing, decorateUrl=nothing)
	module(BASE + ".libs.pCommon", common=_Common)
	module(BASE + ".libs.youtube_dl.utils", clean_html=lambda text: re.sub("<[^>]*>", "", text))
	names = {"re": re, "ph": importlib.import_module(BASE + ".libs.ph"), "printExc": nothing, "printDBG": nothing}
	names.update((k, v) for k, v in importlib.import_module(BASE + ".p2p3.manipulateStrings").__dict__.items() if not k.startswith("_"))
	exec(_cut("libs/pCommon.py", "class CParsingHelper:", "\nclass "), names)
	_Common.ph = names["CParsingHelper"]

	try:
		yield load(BASE + ".hosts_hostxxx", "hosts", "hostxxx.py")
	finally:
		for name in [n for n in sys.modules if n not in before]:
			del sys.modules[name]
		sys.modules.update(before)


@pytest.fixture
def host(xxx):
	_Web.pages, _Web.requests, _Web.params = [], [], []
	_HostError.text = ""
	return xxx.Host()


def _row(url, handler, extra=None, **attrs):
	row = _Row("x", "x", _Row.TYPE_CATEGORY, [url], handler, "", extra)
	for name, value in attrs.items():
		setattr(row, name, value)
	return row


def _open(host, row, page):
	_Web.pages = page if isinstance(page, list) else [(".", page)]
	_Web.requests[:], _Web.params[:] = [], []
	_HostError.text = ""
	host.currList = [row]
	return host.getListForItem(0, 0, row)


def _next(rows):
	found = [row for row in rows if row.imageType == "NEXT"]
	return found[0] if found else None


def _videos(rows):
	return [row for row in rows if row.type == _Row.TYPE_VIDEO]


def _chain(host, row, pages):
	# the pages one after the other over "Next page": the addresses asked for
	asked = []
	for page in pages:
		rows = _open(host, row, page)
		asked.append(_Web.requests[0])
		row = _next(rows)
		if row is None:
			break
	return asked


# --- failed lists -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("result", [None, "", OSError("boom")])
def test_failed_handler_is_an_empty_list(host, result):
	def listsItems(Index, url, name=""):
		if isinstance(result, Exception):
			raise result
		return result
	host.listsItems = listsItems
	assert _open(host, _row("https://site.com/", "SITE-clips"), "") == []
	host.SEARCH_proc = "SITE-search"
	assert host.getSearchResults("word") == []


def test_failed_request_is_named(host):
	assert _open(host, _row("https://www.pornheed.com/new", "PORNHEED-clips"), 503) == []
	assert "HTTP 503" in _HostError.text
	assert _open(host, _row("https://www.pornheed.com/new", "PORNHEED-clips"), []) == []
	assert "no answer" in _HostError.text


def test_changed_page_is_named(host):
	def listsItems(Index, url, name=""):
		host.cm.getPage(url)
		return re.search("gone", "page").group(1)
	host.listsItems = listsItems
	assert _open(host, _row("https://site.com/", "SITE-clips"), "page") == []
	assert _HostError.text == "The page layout of SITE has changed."


def test_own_reason_of_a_handler_stays(host):
	def listsItems(Index, url, name=""):
		host.cm.getPage(url)
		_HostError.set("blocked in your country")
	host.listsItems = listsItems
	assert _open(host, _row("https://site.com/", "SITE-clips"), 403) == []
	assert _HostError.text == "blocked in your country"


def test_exit_is_not_swallowed(host):
	# EXIT ends the list thread with SystemExit
	def listsItems(Index, url, name=""):
		raise SystemExit
	host.listsItems = listsItems
	with pytest.raises(SystemExit):
		_open(host, _row("https://site.com/", "SITE-clips"), "")


def test_failed_second_page_keeps_the_way_back(host):
	first = _row("https://site.com/new/", "PORNHEED-clips")
	row = _row("https://site.com/new/2", "PORNHEED-clips", imageType="NEXT", listPage=2, firstItem=first, jumpTemplate="https://site.com/new/{page}")
	rows = _open(host, row, 500)
	assert rows[0].type == _Row.TYPE_ARTICLE and "HTTP 500" in rows[0].name
	assert "PREVIOUS" in [r.imageType for r in rows]


def test_link_request_error_is_named(host, xxx, monkeypatch):
	def resolve(self, url):
		return self.cm.getPage(url)[1].index("x")
	monkeypatch.setattr(xxx.XXXParser, "getResolvedURL", resolve)
	_Web.pages = [(".", 404)]
	assert host.getResolvedURL("https://site.com/v/1") == ""
	assert "HTTP 404" in _HostError.text
	_HostError.text, _Web.pages = "", [(".", "page")]
	assert host.getResolvedURL("https://site.com/v/1") == ""
	assert _HostError.text == "Video link not found."
	monkeypatch.setattr(xxx.XXXParser, "getResolvedURL", lambda self, url: self.cm.getPage(url)[1])
	_HostError.text, _Web.pages = "", [(".", 410)]
	assert not host.getResolvedURL("https://site.com/v/1")
	assert "HTTP 410" in _HostError.text


# --- paging helpers ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("url, page, expected", [
	("https://s.com/new/", 2, "https://s.com/new/2/"),
	("https://s.com/new/2/", 3, "https://s.com/new/3/"),
	("https://s.com/new/02", "3", "https://s.com/new/3/"),
	("https://s.com/18-year-old/", 2, "https://s.com/18-year-old/2/"),
	("https://s.com/categories/69/", 2, "https://s.com/categories/69/2/"),
	("https://s.com/categories/69/2/", 3, "https://s.com/categories/69/3/"),
	("https://s.com/tags/x/?sort_by=post_date", 2, "https://s.com/tags/x/2/?sort_by=post_date"),
	("https://s.com/new/", "", ""),
	("https://s.com/new/", "abc", "")])
def test_next_path_url(host, url, page, expected):
	assert host.nextPathUrl(url, page) == expected


def test_listed_page(host):
	host.currList = [_row("u", "X-clips"), _row("u", "X-clips", imageType="NEXT", listPage=4), _Row("Next page", "Page: 7", _Row.TYPE_CATEGORY, ["u"], "X-clips", imageType="NEXT")]
	assert [host.listedPage(n) for n in (-1, 0, 1, 2)] == [1, 1, 4, 7]


@pytest.mark.parametrize("label, url, page", [
	("https://s.com/new/12/", "https://s.com/new/12/", "Page: 12"),
	("https://s.com/videos?sort=x&amp;page=3", "https://s.com/videos?sort=x&amp;page=3", "Page: 3"),
	("5", "https://s.com/x", "Page: 5")])
def test_next_row_names_the_page(host, label, url, page):
	row = host.getNextItem(label, url, "X-clips")
	assert row.description == page
	assert "&amp;" not in row.urlItems[0]


# --- page 2, 3 ... of the sites -----------------------------------------------------------------------------------------

def _txxx(videos=1, pages=None):
	page = {"videos": [{"title": "T", "video_id": n, "scr": "s", "duration": "1:00", "post_date": "d"} for n in range(videos)]}
	if pages is not None:
		page["pages"] = pages
	return json.dumps(page)


@pytest.mark.parametrize("name, site", [("TUBEPORNCLASSIC", "tubepornclassic.com"), ("txxx", "txxx.com"), ("hclips", "hclips.com")])
def test_txxx_network_paging(host, name, site):
	template = "https://" + site + "/api/json/videos/86400/str/latest-updates/60/categories.18.%d.all..day.json"
	pages = [_txxx(pages=3)] * 4
	assert _chain(host, _row(template % 1, name + "-clips"), pages) == [template % 1, template % 2, template % 3]
	# a row of the global search: page 2 of another Host, no page counter there
	row = _Row("Next page", "Page: 2", _Row.TYPE_CATEGORY, [template % 2], name + "-clips", imageType="NEXT")
	assert _next(_open(host, row, _txxx(pages=9))).urlItems[0] == template % 3
	assert _next(_open(host, _row(template % 1, name + "-clips"), _txxx(videos=0))) is None


XOZILLA = '''<div class="list-videos"><a href="https://www.xozilla.com/v/1/" class="item"><img alt="T" data-original="https://i/1.jpg"><div class="duration">5:00</div></a><div class="pagination-holder">%s'''
XOZILLA_LAST = '<li class="last"><a data-parameters="sort_by:post_date;from:3">Last</a></li>'


def test_xozilla(host):
	url = "https://www.xozilla.com/categories/18-year-old/"
	assert _chain(host, _row(url, "XOZILLA-clips"), [XOZILLA % XOZILLA_LAST] * 4) == [url, url + "2/", url + "3/"]
	# a list of one page has no "Last"
	rows = _open(host, _row(url, "XOZILLA-clips"), XOZILLA % "")
	assert len(_videos(rows)) == 1 and _next(rows) is None


def test_camstreams(host):
	card = 'x<div class="item  "><a href="https://camstreams.tv/v/1/" title="T" ><img alt="T" data-original="https://i/1.jpg"></a></div>'
	pager = '<li class="next"><a href="/x/">Next</a></li>'
	url = "https://camstreams.tv/categories/2024/"
	assert _chain(host, _row(url, "CAMSTREAMS-clips"), [card + pager, card + pager, card + pager]) == [url, url + "2/", url + "3/"]
	assert len(_Web.requests) == 1  # the pager answers whether there is a next page
	rows = _open(host, _row(url, "CAMSTREAMS-clips"), [("/2/$", 404), (".", card)])
	assert len(_videos(rows)) == 1 and _next(rows) is None


def test_xxxshake(host):
	card = 'x<div class="item"><a href="https://xxxshake.com/v/1/" title="T"><img src="https://i/1.jpg" alt="T"><div class="duration">5:00</div></a></div>'
	assert _chain(host, _row("https://xxxshake.com/tags/18yo/", "XXXSHAKE-clips"), [card] * 3) == ["https://xxxshake.com/tags/18yo/", "https://xxxshake.com/tags/18yo/2", "https://xxxshake.com/tags/18yo/3"]
	assert _next(_open(host, _row("https://xxxshake.com/new/", "XXXSHAKE-clips"), "empty")) is None


def test_camwhoresbay(host):
	page = 'x<div class="video-item   "><a href="https://www.camwhoresbay.com/v/1/"><img data-original="https://i/x.jpg" alt="T"></a></div><a data-parameters="sort_by:post_date;from:%d">Next</a>'
	url = "https://www.camwhoresbay.com/latest-updates/"
	assert _chain(host, _row(url, "CAMWHORESBAY-clips"), [page % 2, page % 3, page % 4]) == [url, url + "2/", url + "3/"]


def test_camhub_categories(host):
	page = '<div class="thumb item"><a href="https://www.camhub.cc/categories/a/"><span class="title">Anal</span></a></div><li class="next"><a data-parameters="sort_by:title;from:%d">\n x Next'
	url = "https://www.camhub.cc/categories/"
	assert _chain(host, _row(url, "CAMHUB"), [page % 2, page % 3, page % 4]) == [url, url + "2/", url + "3/"]
	assert _next(_open(host, _row(url + "11/", "CAMHUB"), page % 12)).urlItems[0] == url + "12/"


@pytest.mark.parametrize("name", ["PORNBIMBO", "PORNFD"])
def test_kvs_search_and_canonical(host, name):
	page = '''<link href="https://s.com/new/%s" rel="canonical"/><div class="item  "><a href="https://s.com/v/1" title="T" ><img data-original="https://i/1.jpg" alt="T"></a><div class="duration">5:00</div></div>
<span class="current"><span>%d</span></span>\n<a data-parameters="q:x;from_videos:%d">Next</a>'''
	async_ = "?mode=async&function=get_block&block_id=list_videos_videos_list_search_result&from_videos=%d"
	url = "https://s.com/search/x/"
	assert _chain(host, _row(url, name + "-clips"), [page % ("", 1, 2), page % ("", 2, 3), page % ("", 3, 4)]) == [url, url + async_ % 2, url + async_ % 3]
	# the address the page gives for itself holds its page
	url = "https://s.com/new/"
	assert _chain(host, _row(url, name + "-clips"), [page % ("", 1, 2), page % ("2/", 2, 3), page % ("3/", 3, 4)]) == [url, url + "2/", url + "3/"]


@pytest.mark.parametrize("menu, sort", [("rating.html", "rating"), ("popular.html", "video_viewed"), ("longest.html", "duration"), ("newest.html", "post_date")])
def test_jizzboom_keeps_the_order(host, menu, sort):
	card = 'x<div class="item  "><a href="https://jizzboom.com/v/1"><img src="https://i/1.jpg" alt="T"></a><span class="fa-watch">5:00</span></div>'
	rows = _open(host, _row("https://jizzboom.com/" + menu, "JIZZBOOM-clips"), card + '<a data-parameters="from:2">Next</a>')
	assert "sort_by=%s&from=2" % sort in _next(rows).urlItems[0]
	rows = _open(host, _row("https://jizzboom.com/" + menu, "JIZZBOOM-clips"), card + '<a data-parameters="sort_by:%s;from:2">Next</a>' % sort)
	assert "sort_by=%s&from=2" % sort in _next(rows).urlItems[0]


def test_pornheed_behind_page_9(host):
	host.MAIN_URL = "https://www.pornheed.com"
	page = '''<a href="/categories">Categories</a><li id="v1"><a href="/video/1"><img src="i.jpg" title="T" alt=""></a></li><div class="pagelist"><a class='current'>10</a><a href="/new/11">11</a>'''
	row = _next(_open(host, _row("https://www.pornheed.com/new/10", "PORNHEED-clips", imageType="NEXT", listPage=10), page))
	assert row.urlItems[0] == "https://www.pornheed.com/new/11"
	assert row.description == "Page: 11"


def test_playvids_channel_stays_a_channel(host):
	page = '<div id="v1"><a href="/v/1"><img src="//i/1.jpg" alt="T"></a><div class="duration">5:00</div></div><ul class="pagination"><li><a href="/channel/x?page=2">2</a></li></ul>'
	rows = _open(host, _row("https://www.playvids.com/channel/x", "PLAYVIDS-clips", "channels"), page)
	assert len(_videos(rows)) == 1
	assert len(_videos(_open(host, _next(rows), page))) == 1


def test_crocotube_pager_on_one_line(host):
	page = '''<div class="thumb"><a href="/v/1/x/"><img src="//i/1.jpg" alt="T"></a><span class="duration">5:00</span></div>
<div class="pagination"><a href="/c/1/">Prev</a><a href="/c/1/">1</a><span class="pagination-current">2</span><a href="/c/3/">3</a><a href="/c/3/">Next</a> </div>'''
	assert _next(_open(host, _row("https://crocotube.com/c/2/", "CROCOTUBE-clips"), page)).urlItems[0] == "https://crocotube.com/c/3/"


def test_xxxdan_two_digit_page(host):
	page = '<a href="https://xxxdan.com/v/1"><i class="video-card"></i><img src="https://i/1.jpg" alt="T"><span class="video-card__duration">5:00</span></a><link rel="next" href="https://xxxdan.com/newest?page=12">'
	row = _Row("Next page", "Page: 11", _Row.TYPE_CATEGORY, ["https://xxxdan.com/newest?page=11"], "XXXDAN-clips", imageType="NEXT")
	assert _next(_open(host, row, page)).description == "Page: 12"


def test_hentaimoon_search_for_a_number(host):
	page = '<div class="item"><a href="https://hentai-moon.com/videos/1/x/" title="T"></a></div>' * 20
	url = "https://hentai-moon.com/search/2024/"
	assert _chain(host, _row(url, "HENTAIMOON"), [page] * 3) == [url, url + "2/", url + "3/"]


def test_punishbang_search_with_percent(host):
	page = 'x js-item"><a href="https://p.com/v/1" title="T"><span class="flag">5:00</span></a>\n<li class="next pager">\n<a data-block-id="b" data-parameters="from:2" class="page"'
	url = "https://www.punishbang.com/search/m%C3%A4dchen/"
	assert _next(_open(host, _row(url, "PUNISHBANG-clips"), page)).urlItems[0].startswith(url + "?mode=async")


def test_everycamgirl_drops_the_known_half(host):
	card = '<div class="ecg-card"><a class="name" href="%s"></a><img alt="N%d" \nsrc="https://i/1.jpg"></div>'
	rooms = ["https://bongacams.com/a", "https://bongacams.com/b", "/c", "/d", "/e", "/f"]
	page = "x" + "".join(card % (room, n) for n, room in enumerate(rooms))
	rows = _open(host, _row("https://everycamgirl.com/search?q=x&page=2", "EVERYCAMGIRL-clips"), page)
	assert [row.name for row in _videos(rows)] == ["N3", "N4", "N5"]


@pytest.mark.parametrize("kind", ["szukaj", "ranking", "filmy", "fotki"])
def test_zbiornik_pager(host, kind):
	row = _row("https://mini.zbiornik.com/x", "ZBIORNIKMINI-" + kind)
	assert _next(_open(host, row, '<ul class="pager"></ul>')) is None
	assert not _HostError.text
	assert _next(_open(host, row, '<ul class="pager"><a href="/x/2">n</a></ul>')).urlItems[0] == "https://mini.zbiornik.com/x/2"
	assert _next(_open(host, row, '<ul class="pager"><a href="https://mini.zbiornik.com/x/2">n</a></ul>')).urlItems[0] == "https://mini.zbiornik.com/x/2"


# --- rows of the lists ------------------------------------------------------------------------------------------------

def test_xvideos_titles_and_requests(host):
	card = '<div id="video_1" ><a href="/video1/a"><img data-src="https://i/1.jpg"></a><p class="title"><a href="/video1/a" title="%s">x</a> <span class="duration">5 min</span></p></div>'
	rows = _open(host, _row("https://www.xvideos.com/new/1", "xvideos-clips"), card % "Verified couple" + card % "&Oacute;scar acci&oacute;n")
	assert [row.name for row in _videos(rows)] == ["Verified couple", "\u00d3scar acci\u00f3n"]
	assert _Web.requests == ["https://www.xvideos.com/new/1"]


@pytest.mark.parametrize("name, url, page", [
	("AHME-clips", "https://www.ah-me.com/popular/", 'x item  drclass"><a href="https://www.ah-me.com/v/1"><img src="https://i/1.jpg" alt="T"></a><div class="duration">5:00</div>'),
	("TNAFLIX-clips", "https://www.tnaflix.com/new/", 'x data-num="1"><a href="/v/1" data-x><img src="https://i/1.jpg" alt="T"></a><div class="duration">5:00</div>')])
def test_requests_go_through_the_hosts_own_download(host, name, url, page):
	assert len(_videos(_open(host, _row(url, name), page))) == 1
	assert _Web.requests == [url]


@pytest.mark.parametrize("name, cookie", [("hentaigasm-clips", "hentaigasm.cookie"), ("PORNHAT-clips", "pornhat.cookie"), ("RUSPORN-clips", "rusporn.cookie"),
	("zbporn-results", "zbporn.cookie"), ("zbporn-clips", "zbporn.cookie"), ("ALPHAPORNO-clips", "alphaporno.cookie"), ("XGROOVY-clips", "cookies.dat")])
def test_own_page_settings(host, name, cookie):
	# in the global search these lists open without their menu, after the lists of another site
	host.defaultParams = {"header": {"Accept": "application/json"}, "use_cookie": True, "cookiefile": "other.cookie"}
	_open(host, _row("https://site.com/new/", name), "page")
	assert os.path.basename(_Web.params[0]["cookiefile"]) == cookie
	assert (_Web.params[0].get("header") or {}).get("Accept") != "application/json"


def test_pornohammer_lists_unrated_videos(host):
	page = '''<div class="thumb"><a href="/v/1"> <img data-src="//i/1.jpg" alt="New one"></a><span class="duration">5:00</span></div>
<div class="thumb"><a href="/v/2"> <img data-src="//i/2.jpg" alt="Rated one"></a><span class="duration">5:00</span><i title="90%"></i></div>'''
	rows = _videos(_open(host, _row("https://www.pornohammer.com/neue-pornos/", "PORNOHAMMER-clips"), page))
	assert [(row.name, "Item Rate" in row.description) for row in rows] == [("New One", False), ("Rated One", True)]


def test_sexmature_second_layout(host):
	page = '<div class="thumbs-back"><div class="cur"><a href="/v/1" title="T"><img src="//i/1.jpg" alt="T"></a><span class="tim">5:00</span></div>//console.log(\'c1exec: \', c1exec);'
	assert len(_videos(_open(host, _row("https://www.sexmature.xxx/videos", "SEXMATURE-clips"), page))) == 1


def test_zedporn_category_address(host):
	rows = _open(host, _row("https://zedporn.com", "zedporn"), 'Categories<<li><a href="/categories/anal/" title="Anal"></a></li>Categories<')
	assert [row.urlItems[0] for row in rows if row.name == "Anal"] == ["https://zedporn.com/categories/anal/"]


@pytest.mark.parametrize("name, url, card", [
	("HENTAIMOON", "https://hentai-moon.com/latest-updates/", '<div class="item"><a href="https://hentai-moon.com/videos/1/x/" title="%s"></a></div>'),
	("HENTAICITY", "https://www.hentaicity.com/videos/straight/all-recent.html", '<div class="outer-item"><a href="/video/x.html" class="thumb-img"></a><a class="video-title" title="%s"></a></div>'),
	("TOKYOMOTION", "https://www.tokyomotion.net/videos?o=mr", '<div class="well well-sm"><a href="/video/1/x"><span class="video-title">%s</span></a></div>')])
def test_blocked_titles(host, name, url, card):
	page = "x" + card % "Good" * 19 + card % "Shotacon"
	rows = _open(host, _row(url, name), page)
	assert [row.name for row in _videos(rows)] == ["Good"] * 19
	assert _next(rows) is not None  # the page was full


def test_hentaidude_episode_order(host):
	url = "https://hentaidude.xxx/watch/show/"
	page = '<meta property="og:title" content="Show - x">' + "".join('<a href="%sepisode-%d/">' % (url, n) for n in (10, 9, 2, 1))
	assert [row.name for row in _open(host, _row(url, "HENTAIDUDE-series"), page)] == ["Show - Episode 1", "Show - Episode 2", "Show - Episode 9", "Show - Episode 10"]


@pytest.mark.parametrize("name, url, page", [
	("DRTUBER-clips", "https://www.drtuber.com/new", '<a href="/video/1/x"><img src="https://i/1.jpg" alt="T"><em>%s</em></a>'),
	("youporn-clips", "https://www.youporn.com/browse/", 'x data-video-id="1"><a href="/watch/1/"><img src="https://i/1.jpg" alt="T"></a><span> %s </span>')])
@pytest.mark.parametrize("time", ["1:02:03", "12:34", "05:06"])
def test_run_time_over_an_hour(host, name, url, page, time):
	assert "[%s]" % time in _videos(_open(host, _row(url, name), page % time))[0].description


@pytest.mark.parametrize("image, expected", [("/thumbs/1.jpg", "https://sexu.com/thumbs/1.jpg"), ("//cdn.com/1.jpg", "https://cdn.com/1.jpg")])
def test_picture_address(host, image, expected):
	page = '<li class="grid__item"><a href="/1"><img data-original="%s" alt="T"></a></li>' % image
	assert _videos(_open(host, _row("https://sexu.com/latest", "sexu-clips"), page))[0].iconimage == expected


def test_xxxlist_entries_do_not_inherit(host):
	items = [{"group": "g", "title_in_group": "A", "full_title": "A", "url": "https://a/1.mp4", "icon": "https://a/1.jpg", "desc": "first"},
		{"group": "g", "title_in_group": "B", "full_title": "B", "url": "https://a/2.mp4"}]
	host.currFileHost, host.sortList = types.SimpleNamespace(getAllItems=lambda sort: items), False
	rows = _open(host, _row("g", "XXXLIST-clips"), "")
	assert [(row.iconimage, "first" in row.description) for row in rows] == [("https://a/1.jpg", True), ("", False)]


@pytest.mark.parametrize("name, url", [("OKXXX", "https://ok.xxx"), ("PORNREWIND", "https://www.pornrewind.com/categories/")])
def test_fixed_menus_ask_for_no_page(host, name, url):
	rows = _open(host, _row(url, name), 500)
	assert len(rows) > 10 and _Web.requests == []
	assert not any("Videos:" in row.description for row in rows)


# --- video info, Watchlist --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("tag, text", [
	("""<meta property="og:description" content="Tom's 'best' day">""", "Tom's 'best' day"),
	("""<meta content="Tom's day" property="og:description">""", "Tom's day"),
	("""<meta property='og:description' content='The "big" one'>""", 'The "big" one'),
	("""<meta property="og:description" content="two\nlines">""", "two lines")])
def test_meta_text_with_quotes(xxx, tag, text):
	assert " ".join(xxx.parseVideoPageInfo("<html>" + tag + '<meta property="og:image" content="https://i.com/1.jpg">').get("description", "").split()) == text


def _watchlist(xxx, data):
	with open(xxx.watchlistFile(), "w") as f:
		f.write(data if isinstance(data, str) else json.dumps(data))
	xxx._watchlist["data"] = None


def test_delete_watchlist_folder_moves_its_subfolders_up(xxx, host):
	folders = {"A": [1], "A/B": [2], "A/B/C": [3], "b": [4], "A/a": [5], "A/a/x": [6], "A/x": [7]}
	_watchlist(xxx, {"root": [], "folders": dict((name, [{"url": "https://a/%d" % n} for n in numbers]) for name, numbers in folders.items())})
	plugin = xxx.IPTVHost.__new__(xxx.IPTVHost)
	plugin.host, plugin.currList = host, []
	plugin.markWatchedRows = lambda rows, rebuild=True: rows
	plugin.watchlistAction({"xxx_wl": "delfolder", "xxx_folder": "A"})
	xxx._watchlist["data"] = None  # as read again from the file
	data = xxx.loadWatchlist()
	assert [e["url"][-1] for e in data["root"]] == ["1"]
	# "B" joins "b" with its subfolder, "a" (named like the deleted folder) and "x" stay apart
	assert dict((name, "".join(e["url"][-1] for e in entries)) for name, entries in data["folders"].items()) == {"b": "42", "b/C": "3", "a": "5", "a/x": "6", "x": "7"}


def test_unreadable_watchlist_is_kept(xxx):
	_watchlist(xxx, '{"root": [{"url": "https://a/1"},')
	assert xxx.loadWatchlist() == {"root": [], "folders": {}}
	with open(xxx.watchlistFile() + ".bak") as f:
		assert f.read().startswith('{"root"')


def test_selection_search_keeps_the_site(host, xxx, monkeypatch):
	# search mode "Selection": the handler builds the links of the hits from MAIN_URL, which still named the site opened before
	monkeypatch.setattr(xxx.config.plugins.iptvplayer.xxxsearchmode, "value", "1", raising=False)
	host.SEARCH_proc = "main-menu"
	rows = [row for row in _open(host, _row("term", "SEARCH"), "") if ("%s" % row.urlSeparateRequest).startswith("SELECTSEARCH-")]
	assert len(rows) > 50
	sites = dict((name or key, xxx.get_base_url(url)) for table in (xxx.SITEDATA, xxx.SITEDATA_CAMS, xxx.SITEDATA_HENTAI) for key, (url, name, _search) in table.items())
	assert [row for row in rows if row.siteMain != sites[row.urlSeparateRequest[len("SELECTSEARCH-"):]]] == []
	seen = []
	monkeypatch.setattr(host, "listRows", lambda *args: seen.append(host.MAIN_URL) or [])
	host.MAIN_URL = "https://another.example"
	host.currList = rows[:1]
	host.getListForItem(0, 0, rows[0])
	assert seen == [rows[0].siteMain]


def test_info_names_of_referenced_persons(xxx):
	# 24PORN: the video names its actors only by "@id", the names follow in the same block
	graph = [{"@type": "VideoObject", "name": "T", "actor": [{"@id": "https://a.com/p/anna/#person"}, {"@id": "https://a.com/p/gone/#person"}, {"name": "Eva"}], "author": {"@id": "https://a.com/#org"}},
		{"@type": "Person", "@id": "https://a.com/p/anna/#person", "name": "Anna"}, {"@type": "Organization", "@id": "https://a.com/#org", "name": "A Studio"}]
	info = xxx.parseVideoPageInfo('<script type="application/ld+json">' + json.dumps({"@graph": graph}) + "</script>")
	assert info["actors"] == ["Anna", "Eva"]
	assert info["production"] == "A Studio"


def test_info_text_without_escaped_tags(xxx):
	# TABOOTUBE: the description holds its tags escaped, on the video page even twice
	for page in ("&lt;p&gt;Watch A &amp; B&lt;/p&gt; 1 < 2", "&amp;lt;p&amp;gt;Watch A &amp; B&amp;lt;/p&amp;gt; 1 < 2"):
		assert xxx.parseVideoPageInfo('<meta property="og:description" content="%s">' % page)["description"] == "Watch A & B 1 < 2"


def test_pornoreino_cards(host):
	card = '''<div class="video-card  "><a href="https://en.pornoreino.com/videos/a-b" title="A B" data-rt="1:2"><img src="https://i/1.jpg" alt="It's A B" data-preview="x"/>
<span class="num">61K</span><span class="sr-only"> views</span><span class="num">82%</span><span class="sr-only"> liked</span><span class="duration"><span class="num">34:56</span></span></a></div>'''
	page = card + '<a class="page-btn next" aria-label="Next" href="/latest-updates/2" rel="next">'
	rows = _open(host, _row("https://en.pornoreino.com/latest-updates", "PORNOREINO-clips"), page)
	assert [(row.name, row.urlItems[0].url) for row in _videos(rows)] == [("It's A B", "https://en.pornoreino.com/videos/a-b")]
	assert _next(rows).urlItems[0] == "https://en.pornoreino.com/latest-updates/2"


@pytest.mark.parametrize("working, expected", [(("a",), ("", ["a"])), (("c",), ("", ["a", "b", "c"])), ((), ("link", ["a", "b", "c"]))])
def test_selftest_asks_more_than_one_video(host, xxx, monkeypatch, working, expected):
	asked = []

	def link(video, checkStream):
		asked.append(video.name)
		return ("", ["ok"]) if video.name in working else ("link", ["no link"])
	videos = [_row("https://x/%s" % name, 0, name=name, type="VIDEO") for name in "abc"]
	monkeypatch.setattr(host, "_selfTestLink", link, raising=False)
	monkeypatch.setattr(host, "listsItems", lambda *args: videos)
	monkeypatch.setitem(type(host).listsItems.__globals__, "fixListImages", lambda items: items)
	ok, failed, detail = host._selfTestSite("https://x", "x", ["link"])
	assert (",".join(failed), asked) == expected
	assert ok is (not failed) and detail.count("no link") == len(failed)


def _mye2iSite(asked, answered):
	# a site behind a browser check: libs/recaptcha_mye2i.py notes the page, 'open' False after a cancelled window
	def site(siteUrl, handler, checks):
		run = threading.current_thread().e2iMyE2iRun
		asked.append(run["open"])
		run["sites"].append(siteUrl + "/page")
		if not run["open"] or not answered:
			run["open"] = False
			return False, ["list"], "no videos"
		return True, [], "20 videos"
	return site


@pytest.mark.parametrize("withMyE2i, answered, stage", [(False, True, "mye2i"), (True, True, ""), (True, False, "mye2i")])
def test_selftest_browser_check_is_no_failure(host, monkeypatch, withMyE2i, answered, stage):
	asked = []
	host.sessionEx = types.SimpleNamespace(messages=[])
	monkeypatch.setattr(host, "_selfTestSite", _mye2iSite(asked, answered), raising=False)
	result = host._selfTestOne("X", "https://x.com", "X", [], withMyE2i)
	assert asked == [withMyE2i] and result["ok"] is (not stage) and result["stage"] == stage
	assert ("x.com" in result["detail"]) is bool(stage)
	assert threading.current_thread().e2iMyE2iRun is None


def test_selftest_menu_has_a_run_for_the_mye2i_sites(host, monkeypatch):
	last = {"time": 1, "checks": ["link"], "sites": {"A": {"ok": True}, "B": {"ok": False, "stage": "list"}, "C": {"ok": False, "stage": "mye2i"}, "D": {"ok": False, "stage": "mye2i"}}}
	runs = []
	monkeypatch.setattr(host, "_selfTestLoad", lambda: last, raising=False)
	monkeypatch.setattr(host, "_selfTest", lambda checks, keys=None, withMyE2i=False: runs.append((checks, sorted(keys), withMyE2i)) or {}, raising=False)
	monkeypatch.setattr(host, "_selfTestSites", lambda: [], raising=False)
	monkeypatch.setattr(host, "_selfTestChecks", lambda: [], raising=False)
	monkeypatch.setattr(host, "_selfTestReportPath", lambda: "/tmp/x.txt", raising=False)
	urls = [row.urlItems[0] for row in host.listsItems(-1, "menu", "XXXTEST")]
	assert urls == ["quick|all", "full|all", "full|failed", "full|mye2i", "result"]
	host.listsItems(-1, "full|failed", "XXXTEST")
	host.listsItems(-1, "full|mye2i", "XXXTEST")
	assert runs == [(["link"], ["B"], False), (["link"], ["C", "D"], True)]
	assert " 1 ok, 1 " in host._selfTestSummary(last) and "2 need MyE2i" in host._selfTestSummary(last)


def test_mye2i_site_asks_once_and_keeps_the_release(host, xxx, monkeypatch):
	asked, answer = [], [(True, _Meta("page", {}))]

	def cf(url, params=None, post_data=None):
		asked.append((url, params["impersonate"], "hostxxx_" in params["cookiefile"]))
		return answer[0]
	monkeypatch.setattr(host.cm, "getPageCFProtection", cf, raising=False)
	_Web.pages, _Web.requests = [(".", 403)], []
	refused = type(host).__init__.__globals__["_mye2iRefused"]
	refused.clear()
	assert host.cm.getPage("https://en.xtapes.tw/a", {})[0] and asked == [("https://en.xtapes.tw/a", False, True)] and not _Web.requests
	# the requests of getPageCFProtection itself and those of the global search stay normal ones
	host.cm.getPage("https://en.xtapes.tw/a", {"CFProtection": True})
	monkeypatch.setattr(host, "askMyE2i", False, raising=False)
	host.cm.getPage("https://en.xtapes.tw/a", {})
	monkeypatch.setattr(host, "askMyE2i", True, raising=False)
	host.cm.getPage("https://notxtapes.tw/a", {})
	assert len(asked) == 1 and len(_Web.requests) == 3
	# refused although released: the next pages do not open the window again
	answer[0] = (False, _Meta("", {"status_code": 403}))
	host.cm.getPage("https://en.xtapes.tw/b", {})
	host.cm.getPage("https://en.xtapes.tw/c", {})
	assert len(asked) == 2
	refused.clear()
	# a self-test run without windows is no refusal
	threading.current_thread().e2iMyE2iRun = {"open": False, "sites": []}
	try:
		host.cm.getPage("https://en.xtapes.tw/b", {})
	finally:
		threading.current_thread().e2iMyE2iRun = None
	assert not refused


def test_allpornstream_cards(host, xxx):
	# the cards since 12.2026: "isolate" in the class, posts without data-images show the picture of the site's image service
	card = ('<div class="group relative isolate flex h-full min-h" data-href="/post/%s" data-title="Clip %s"%s><img alt="x" srcSet="/api/images?src=x&amp;width=96 96w"'
		' src="/api/images?src=https%%3A%%2F%%2Fimg.example%%2F%s.webp&amp;width=1080"/><span class="backdrop-blur-sm">12:34</span></div>')
	page = card % ("1", "1", ' data-images="[&quot;https://cdn.example/1.webp&quot;,&quot;https://cdn.example/2.webp&quot;]"', "1") + card % ("2", "2", "", "2")
	rows = host.movieEntries(xxx.MOVIE_NETWORK["ALLPORNSTREAM"], page, "https://allpornstream.com/posts?page=1")
	assert [tuple("%s" % x for x in row) for row in rows] == [
		("Clip 1", "https://allpornstream.com/post/1", "https://cdn.example/1.webp", "12:34"),
		("Clip 2", "https://allpornstream.com/post/2", "https://allpornstream.com/api/images?src=https%3A%2F%2Fimg.example%2F2.webp&width=1080", "12:34")]


# --- a search without results ---------------------------------------------------------------------------------------

def _iptvHost(xxx, host):
	player = xxx.IPTVHost.__new__(xxx.IPTVHost)
	player.host, player.prevIndex, player.prevList, player.lastCall = host, [], [], None
	player.currList = host.currList = [_row("https://site.com/", "SITE")]
	player.markWatchedRows = lambda rows, rebuild=True: rows
	return player


@pytest.mark.parametrize("page", [404, 410, "<html><a href='/'>no videos</a></html>"])
@pytest.mark.parametrize("site", ["ANALPORNVIDS", "CUMLOUDER", "HQFAP", "LAPIPPA", "NAIJAPORNSITE", "PORNHEED", "RUSPORN", "XNXX"])
def test_search_without_results_says_the_same(xxx, host, site, page):
	# no message box, no menu of the site as result, no "may be down" for a 404
	boxes = []
	host.sessionEx = types.SimpleNamespace(open=lambda *args, **kwargs: boxes.append(args), waitForFinishOpen=lambda *args, **kwargs: boxes.append(args))
	name = {"XNXX": "xnxx", "CUMLOUDER": "cumlouder"}.get(site, site)
	host.getPageWithCFBypass = lambda url, *args, **kwargs: host.cm.getPage(url)
	_Web.pages, _HostError.text = [(".", page)], ""
	player = _iptvHost(xxx, host)
	host.SEARCH_proc = name + "-search"
	ret = player.getSearchResults("qzxv")
	assert ret.value == [] and boxes == [] and _HostError.text == ""
	if site not in ("CUMLOUDER", "RUSPORN"):
		assert "qzxv" in ret.message
	assert ret.message


def test_blocked_search_names_the_reason(xxx, host):
	_Web.pages, _HostError.text = [(".", 403)], ""
	player = _iptvHost(xxx, host)
	host.SEARCH_proc = "PORNHEED-search"
	ret = player.getSearchResults("qzxv")
	assert ret.value == [] and ret.message == "" and "HTTP 403" in _HostError.text


def test_ok_on_an_empty_list_asks_again(xxx, host):
	calls, answers = [], [[], [], [_row("https://site.com/v", "", "V")]]

	def listsItems(Index, url, name=""):
		calls.append((url, name, host.SEARCH_proc))
		host.SEARCH_proc = "changed"
		return answers.pop(0)
	host.listsItems = listsItems
	player = _iptvHost(xxx, host)
	menu = player.currList
	host.SEARCH_proc = "SITE-search"
	assert player.getSearchResults("word").value == []
	assert player.getCurrentList(0).value == [] and len(calls) == 1
	assert player.getCurrentList(1).value == [] and len(player.prevList) == 1
	assert len(player.getCurrentList(1).value) == 1 and len(player.prevList) == 1
	assert calls == [("word", "SEARCH", "SITE-search")] * 3
	player.getCurrentList(1)  # a list with rows is not asked again
	assert len(calls) == 3
	assert player.getPrevList().value == menu


def test_xnxx_search_links(host):
	card = '<div id="video_1ab2" class="thumb-block with-uploader"><a href="/search-video/eAE9/f3d1"><img data-src="https://t/a.jpg"/></a><p><a href="/search-video/eAE9/f3d1" title="Best Friend&#039;s Mom - Two">x</a></p></div><script>xv.thumbs.prepareVideo(\'1ab2\');</script>'
	rows = _videos(_open(host, _row("https://www.xnxx.com/search/a", "xnxx-clips"), card))
	assert [row.urlItems[0].url for row in rows] == ["https://www.xnxx.com/video-1ab2/best_friend_s_mom_-_two"]


def test_naijapornsite_cards(host):
	host.getPageWithCFBypass = lambda url, *args, **kwargs: host.cm.getPage(url)
	page = '<article class="video-card"><a class="thumb" href="https://naijapornsite.com/v/" aria-label="A &amp; B"><img class="p" src="https://n/a.jpg"><span class="duration">8:00</span></a><div class="meta"><span>1,370 views</span></div></article>' \
		'<article class="video-card loop-ad-card"><a href="https://ad/" aria-label="AD"></a></article>' \
		'<span class="page-numbers current">1</span><a class="page-numbers" href="https://naijapornsite.com/page/1527/?s=a">1,527</a><a class="next page-numbers" href="https://naijapornsite.com/page/2/?s=a">Next</a>'
	rows = _open(host, _row("https://naijapornsite.com/page/1/?s=a", "NAIJAPORNSITE-clips"), page)
	assert [(row.name, row.urlItems[0].url) for row in _videos(rows)] == [("A & B", "https://naijapornsite.com/v/")]
	assert "[8:00]" in _videos(rows)[0].description and "1,370" in _videos(rows)[0].description
	assert _next(rows).urlItems[0] == "https://naijapornsite.com/page/2/?s=a"
	assert [row.fixedPage for row in rows if row.imageType == "LAST"] == [1527]


def _searchSite(answers):
	# a made-up site: one list of videos, its search answers from the table {term: rows}
	def listsItems(Index, url, name=""):
		host = listsItems.host
		if name == "SITE-search":
			rows = answers[url]
			if isinstance(rows, str):
				host.sessionEx.open(None, rows)
				return []
			return list(rows)
		host.SEARCH_proc = "SITE-search"
		return [_row("s", "SITE-search", "Search")] + _rows("menu", 3)
	return listsItems


def _rows(name, count):
	rows = []
	for n in range(count):
		row = _row("https://site.com/%s/%d" % (name, n), "", "%s %d" % (name, n))
		row.type, row.urlItems = _Row.TYPE_VIDEO, [_Url("", "https://site.com/%s/%d" % (name, n), 1)]
		rows.append(row)
	return rows


def _menuRows():
	row = _row("", "", "Search")
	row.type = _Row.TYPE_SEARCH
	return [row]


@pytest.mark.parametrize("milf, massage, none, stage, note", [
	(_rows("milf", 9), _rows("massage", 9), [], [], "search 9"),
	(_rows("milf", 9), _rows("massage", 9), _rows("top", 7), [], "finds 7"),
	(_rows("milf", 9), _rows("massage", 9), _menuRows(), ["search-none"], "menu of the site"),
	(_rows("milf", 9), _rows("massage", 9), "NO VIDEOS", ["search-none"], "message box"),
	(_rows("top", 9), _rows("top", 9), [], ["search-same"], 'search "massage" = search "milf"'),
	(_rows("milf", 1) + _rows("top", 20), _rows("massage", 1) + _rows("top", 20), [], [], "mostly the same"),
	(_rows("a", 9), _rows("b", 9), [], [], "no title"),
])
def test_self_test_of_the_search(xxx, host, monkeypatch, milf, massage, none, stage, note):
	monkeypatch.setattr(xxx.config.plugins.iptvplayer.xxxselftest_term, "value", "milf", raising=False)
	host.sessionEx = xxx._SelfTestSession()
	host.listsItems = _searchSite({"milf": milf, "massage": massage, xxx.SELFTEST_NO_TERM: none})
	host.listsItems.host = host
	ok, failed, detail = host._selfTestSite("https://site.com", "SITE", ["search"])
	assert failed == stage and ok == (not stage)
	assert note in detail


@pytest.mark.parametrize("status, requests", [(404, 1), (410, 1), (403, 3)])
def test_missing_page_is_not_asked_again(xxx, host, monkeypatch, status, requests):
	monkeypatch.setattr(xxx, "sleep", lambda seconds: None)
	_Web.pages, _Web.requests[:] = [(".", status)], []
	assert not host.getPageWithCFBypass("https://site.com/search/x")[0]
	assert len(_Web.requests) == requests


def test_milffox_without_answer(host):
	assert _open(host, _row("https://www.milffox.com/categories/", "MILFFOX"), 503) == []
	assert "HTTP 503" in _HostError.text


# --- the reason a video gave no link, LAPIPPA, TEREBON ------------------------------------------------------------------

def _answer(xxx, page, status, text=""):
	# what pCommon.getPage() tells libs/hostererrors.py about the answer
	xxx.hostererrors.noteAnswer(page, {}, 200 <= status < 300, text, {"url": page, "status_code": status})
	return text


@pytest.mark.parametrize("status, text, own, expected", [
	(404, "", "", "The video has been removed."),
	(403, "", "", "HTTP 403"),
	(200, "<html><body><p>This video is private</p></body></html>", "", "This video is a private video."),
	(200, "<html><body><p>Hello</p></body></html>", "", "No stream available"),
	(404, "", "The model is offline or in a private show.", "The model is offline or in a private show."),
])
def test_video_without_link_names_the_reason(host, xxx, monkeypatch, status, text, own, expected):
	assert xxx.hostererrors is not None
	_HostError.text = ""

	def resolve(self, url):
		_answer(xxx, url, status, text)
		if own:
			_HostError.set(own)
		return ""
	monkeypatch.setattr(xxx.XXXParser, "getResolvedURL", resolve)
	assert host.getResolvedURL("https://site.com/v/1") == ""
	assert expected in _HostError.text
	_HostError.text = ""


def test_video_with_link_says_nothing(host, xxx, monkeypatch):
	_HostError.text = ""
	monkeypatch.setattr(xxx.XXXParser, "getResolvedURL", lambda self, url: _answer(xxx, url, 404) or "https://cdn.com/1.mp4")
	assert host.getResolvedURL("https://site.com/v/1") == "https://cdn.com/1.mp4"
	assert _HostError.text == ""


def test_parser_opens_no_message_boxes():
	with open(os.path.join(ROOT, "libs", "xxxparser.py"), encoding="utf-8") as f:
		assert "MessageBox" not in f.read()


def test_script_cookie(xxx):
	page = '<script>var t="",D="terebon.net",P="89.246.101",S="KEY",N=Math.floor(1000.492),T=500;document.cookie="vh_h="+B(M(e+"|"+P+"|"+S))</script>'
	digest = base64.urlsafe_b64encode(hashlib.md5(b"1500|89.246.101|KEY").digest()).decode().rstrip("=")
	assert xxx.scriptCookie(page) == "vh_h=%s; vh_e=1500" % digest
	assert xxx.scriptCookie("<html>403</html>") == xxx.scriptCookie(None) == xxx.scriptCookie('document.cookie="vh_h="') == ""


def test_lapippa_search_opens_the_category(host, monkeypatch):
	page = '<a href="/kategorie/milfs-beim-analsex">MILFs beim Analsex</a><a href="/kategorie/milf-pornos">MILF Pornos</a><a href="/kategorie/oma-pornos">Oma Pornos</a>'
	card = '<a class="kachel" href="/video/7/x"><img src="https://l.com/1.jpg"><span class="dauer">1:00</span><span class="titel">Film</span><span class="meta">3</span></a>'
	asked = []

	def load(url, *args, **kwargs):
		asked.append(url)
		return True, page if url.endswith("/kategorien") else card
	monkeypatch.setattr(host, "getPageWithCFBypass", load)
	host.currList = [_row("", "")]
	assert [r.name for r in host.listsItems(-1, "milf", "LAPIPPA-search")] == ["Film"]
	assert asked[-1] == "https://www.lapippa.com/kategorie/milf-pornos"
	assert host.listsItems(-1, "qzxvkwjyp", "LAPIPPA-search") == []


def test_page_request_has_a_time_limit(xxx, monkeypatch):
	asked = []
	monkeypatch.setattr(_Common, "getPage", lambda self, url, params=None, post_data=None: asked.append((params or {}).get("timeout")) or (True, "page"))
	host = xxx.Host()
	host.cm.getPage("https://site.com/")
	host.cm.getPage("https://site.com/", {"timeout": 7})
	assert asked == [xxx.PAGE_TIMEOUT, 7]


def test_release_of_the_check_goes_to_pictures_and_streams(xxx, host, monkeypatch):
	# bondagevalley.cc: thumbnails (m.) and videos (t.) answered 403 without the cookie and User-Agent of the check
	files = []

	def solved(image, cookie):
		files.append(cookie)
		return xxx.strwithmeta(image, {"Referer": "https://x/", "User-Agent": "UA", "Cookie": "cf_clearance=1"})
	monkeypatch.setattr(host, "cfImage", solved)
	row = _row("", "")
	row.iconimage = "https://m.bondagevalley.cc/1.jpg"
	assert host.mye2iImages([row])[0].iconimage.meta["Cookie"] == "cf_clearance=1"
	video = host.mye2iMedia(xxx.strwithmeta("https://t.bondagevalley.cc/1.webm", {"Referer": "https://bondagevalley.cc/watch/1", "User-Agent": "other"}))
	assert video.meta == {"Referer": "https://bondagevalley.cc/watch/1", "User-Agent": "UA", "Cookie": "cf_clearance=1"}
	assert files == ["hostxxx_bondagevalley.cc.cookie"] * 2
	# another site never sees the release, an empty answer stays what it is
	assert host.mye2iMedia("https://cdn.example/1.mp4") == "https://cdn.example/1.mp4" and host.mye2iMedia([]) == []
	assert len(files) == 2


# --- MyE2i in the global search -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("setting, windows", [(False, 0), (True, 1)])
def test_global_search_opens_no_more_mye2i_windows_than_wanted(xxx, host, monkeypatch, setting, windows):
	# sites behind a browser check: no window with the setting off, none after the first cancelled one with it on
	opened, seen, lock = [], [], threading.Lock()

	class _Helper(object):
		searchBusy, askMyE2i = False, None

		def __init__(self):
			self.sessionEx = types.SimpleNamespace(messages=[])

		def listsItems(self, index, pattern, name):
			run = threading.current_thread().e2iMyE2iRun
			with lock:
				seen.append(self.askMyE2i)
				run["sites"].append(name)
				if run["open"]:
					opened.append(name)
					run["open"] = False
			return []

	def start(fnc):
		return lambda *args: threading.Thread(target=fnc, args=args).start()
	monkeypatch.setattr(xxx, "AsyncMethod", start)
	monkeypatch.setattr(xxx.config.plugins.iptvplayer.xxxsearchmye2i, "value", setting, raising=False)
	monkeypatch.setattr(host, "newSearchWorker", _Helper, raising=False)
	monkeypatch.setattr(host, "showProgress", lambda *args: None, raising=False)
	jobs = [("SITE%d" % nr, "https://site%d.com" % nr) for nr in range(12)]
	assert host.searchSitesAtOnce(jobs, "milf", {}, None, [], len(jobs)) is True
	assert len(seen) == 12 and set(seen) == {setting} and len(opened) == windows


def test_own_video_file_is_no_player_page(host):
	# cremz.com: the file sits under /stream/, it was loaded as a player page (the whole film)
	_Web.pages, _Web.requests[:] = [(".", "")], []
	page = '<video><source src="https://www.cremz.com/stream/1/71/5/5.mp4" type="video/mp4"></video>'
	mirrors = host._pageMirrors(page, "https://www.cremz.com/videos/5/x/")
	assert [link for _label, link in mirrors] == ["https://www.cremz.com/stream/1/71/5/5.mp4"] and not _Web.requests


def test_pornxp_plays_the_best_file(host):
	# its page lists 360p, 1080p, 720p
	files = ["//v.net/a/44689976113/360.mp4", "//v.net/b/44689976834/1080.mp4", "//v.net/c/44689976283/720.mp4"]
	_Web.pages = [(".", "".join('<source src="%s" title="x" type="video/mp4">' % link for link in files))]
	assert host.getResolvedURL("https://pxp.news/videos/1") == "https:" + files[1]


def test_kvs_pager_that_counts_in_from1(xxx):
	# fapcat.com: "from1:03" in the block's links, every answer shows a window of numbers; page 2 is not the last one
	def pager(pages):
		return "".join('<a class="item" href="#videos" data-action="ajax" data-container-id="list_pagination" data-block-id="list" data-parameters="sort_by:post_date;from1:%02d">%02d</a>' % (p, p) for p in pages)
	page, url = xxx.kvsNextPage(pager((2, 3, 4)), "https://www.fapcat.com/latest-updates/")
	assert page == "2" and "from1=02" in url
	page, url = xxx.kvsNextPage(pager((1, 3, 4)), url)
	assert page == "3" and "from1=03" in url
	# an answer without a pager goes on up to the last page known
	page, url = xxx.kvsNextPage("", url)
	assert page == "4" and "from1=04" in url
	assert xxx.kvsNextPage("", url) == ("", "")
