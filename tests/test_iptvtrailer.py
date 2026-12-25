# Offline test of the trailer search (components/iptvtrailer.py): the pure functions - title of a row, YouTube id,
# the host's own trailer, the order / dedup / early stop of the sources. Enigma2 and the network are stubbed.
import importlib.util
import os
import sys
import types

import pytest

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "IPTVPlayer")


class _Value(object):
    def __init__(self, value):
        self.value = value


@pytest.fixture
def trailer():
    settings = types.SimpleNamespace(trailer_language=_Value('de'), trailer_search_suffix=_Value(''),
                                     trailer_autoplay=_Value(False), meta_tmdb=_Value(False), meta_tmdb_apikey=_Value(''))
    saved = {}

    def stub(name, **attrs):
        saved[name] = sys.modules.get(name)
        mod = types.ModuleType(name)
        mod.__dict__.update(attrs)
        sys.modules[name] = mod

    base = "Plugins.Extensions.IPTVPlayer"
    for name in ("Plugins", "Plugins.Extensions", base, base + ".components", base + ".libs", base + ".tools", base + ".p2p3",
                 "Components", "Screens"):
        stub(name)
    stub(base + ".components.asynccall", AsyncMethod=object)
    stub(base + ".components.iptvchoicebox", IPTVChoiceBoxItem=object, openChoiceBox=lambda *a, **k: None)
    stub(base + ".components.iptvplayerinit", TranslateTXT=lambda t: t)
    stub(base + ".libs.moviemeta", _getLanguage=lambda: 'de')
    stub(base + ".p2p3.UrlLib", urllib_quote_plus=lambda t: t.replace(' ', '+'))
    stub(base + ".tools.iptvtools", printDBG=lambda *a: None, printExc=lambda *a: None, eConnectCallback=object,
         StripColorCodes=lambda t: t)
    stub("Components.config", config=types.SimpleNamespace(plugins=types.SimpleNamespace(iptvplayer=settings)))
    stub("Screens.MessageBox", MessageBox=object)
    stub("enigma", eTimer=object)
    spec = importlib.util.spec_from_file_location("iptvtrailer_test", os.path.join(ROOT, "components", "iptvtrailer.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.test_settings = settings
    yield module
    for name, mod in saved.items():
        if mod is None:
            del sys.modules[name]
        else:
            sys.modules[name] = mod


@pytest.mark.parametrize("name,expected", [
    ("Eclipse - Kampf der Magier", ("Eclipse - Kampf der Magier", "")),
    ("Steps (2026)", ("Steps", "2026")),
    ("Blade Runner 2099 - Staffel 1", ("Blade Runner 2099", "")),
    ("The Office S02E05 Halloween", ("The Office", "")),
    ("Dune: Part Two [2024] 4K HDR", ("Dune: Part Two", "2024")),
])
def test_clean_title(trailer, name, expected):
    assert trailer.cleanTitle(name) == expected


def test_row_query_prefers_the_hosts_meta_fields(trailer):
    raw = {'meta_title': 'Steps', 'meta_year': '2026-11-20', 'meta_type': 'movie'}
    assert trailer.rowQuery('Steps (2026) [HD]', raw) == ('Steps', '2026', 'movie')
    assert trailer.rowQuery('Steps', {'meta_year': 'n/a'}) == ('Steps', '', '')


@pytest.mark.parametrize("value,expected", [
    ("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=1", "dQw4w9WgXcQ"),
    ("https://youtu.be/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
    ("https://www.youtube.com/embed/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
    ("dQw4w9WgXcQ", "dQw4w9WgXcQ"),
    ("https://example.com/trailer.mp4", ""),
    ("", ""),
])
def test_youtube_id(trailer, value, expected):
    assert trailer.youtubeId(value) == expected


def test_host_trailers_youtube_and_direct_url(trailer):
    hits = trailer.hostTrailers({'youtube_trailer': 'dQw4w9WgXcQ', 'trailer_url': 'https://cdn.example/t.mp4'}, 'Steps')
    assert [h['source'] for h in hits] == ['host', 'host']
    assert hits[0]['url'].endswith('v=dQw4w9WgXcQ') and not hits[0].get('direct')
    assert hits[1]['direct'] and hits[1]['url'] == 'https://cdn.example/t.mp4'
    # a direct url is played as it is, without the YouTube resolver
    assert trailer.resolveTrailer(hits[1]) == ['https://cdn.example/t.mp4']


def test_trailer_cover_only_without_a_cover_of_the_row(trailer, monkeypatch, tmp_path):
    saved = []

    class _Common(object):
        HOST = 'UA'

        def saveWebFile(self, target, url, addParams={}):
            saved.append(url)
            with open(target, 'wb') as f:
                f.write(b'\xff\xd8jpeg')
            return {'sts': True}

    monkeypatch.setitem(sys.modules, 'Plugins.Extensions.IPTVPlayer.libs.pCommon', types.SimpleNamespace(common=_Common))
    sys.modules['Plugins.Extensions.IPTVPlayer.tools.iptvtools'].GetTmpDir = lambda name='': os.path.join(str(tmp_path), name)
    monkeypatch.setattr(trailer, 'resolveTrailer', lambda hit: ['https://v.example/a.mp4'])
    (tmp_path / 'e2i_trailer_cover_old0000000.jpg').write_bytes(b'x')
    hit = trailer._hit('dQw4w9WgXcQ', 'A')
    urls, cover = trailer.resolveTrailerWithCover(hit, True)
    assert urls == ['https://v.example/a.mp4'] and saved == ['https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg']
    assert cover == os.path.join(str(tmp_path), 'e2i_trailer_cover_dQw4w9WgXcQ.jpg') and os.path.isfile(cover)
    assert not (tmp_path / 'e2i_trailer_cover_old0000000.jpg').exists()
    # the row has a cover of its own: no download
    assert trailer.resolveTrailerWithCover(hit, False) == (['https://v.example/a.mp4'], '') and len(saved) == 1
    # a direct url of the host has no picture
    assert trailer.downloadTrailerCover({'icon': '', 'video_id': ''}) == ''


def test_find_trailers_dedup_and_first_only(trailer, monkeypatch):
    calls = []
    monkeypatch.setattr(trailer, 'tmdbTrailers', lambda *a: calls.append('tmdb') or [trailer._hit('aaaaaaaaaaa', 'A')])
    monkeypatch.setattr(trailer, 'youtubeTrailers', lambda *a: calls.append('yt') or [trailer._hit('aaaaaaaaaaa', 'A again'),
                                                                                      trailer._hit('bbbbbbbbbbb', 'B')])
    hits = trailer.findTrailers('Steps', '2026', 'movie', {})
    assert [h['video_id'] for h in hits] == ['aaaaaaaaaaa', 'bbbbbbbbbbb'] and calls == ['tmdb', 'yt']
    # "Play the first trailer at once": the YouTube search is not made when TMDb had one
    del calls[:]
    hits = trailer.findTrailers('Steps', '2026', 'movie', {}, True)
    assert [h['video_id'] for h in hits] == ['aaaaaaaaaaa'] and calls == ['tmdb']


def _youtube_order(trailer, monkeypatch, title, titles):
    items = [{'type': 'video', 'video_id': '%011d' % i, 'title': t} for i, t in enumerate(titles)]

    class _Parser(object):
        def getSearchResult(self, *args):
            return items

    monkeypatch.setitem(sys.modules, 'Plugins.Extensions.IPTVPlayer.libs.youtubeparser', types.SimpleNamespace(YouTubeParser=_Parser))
    return [h['title'] for h in trailer.youtubeTrailers(title, '', 'de')]


def test_youtube_trailers_of_the_film_first(trailer, monkeypatch):
    # box 29.11.: YouTube's answer to "12 Dates bis Weihnachten Trailer Deutsch" (first 11 rows, in its order)
    titles = _youtube_order(trailer, monkeypatch, '12 Dates bis Weihnachten', [
        'SNOOPY PRÄSENTIERT: 12 Tage bis Weihnachten Trailer German Deutsch (2026) Apple TV [4K]',
        'VIOLENT NIGHT 2: Eine Tödliche Bescherung Trailer German Deutsch (2026) David Harbour [4K]',
        '40 DATES AND 40 NIGHTS Trailer German Deutsch (2026) Exklusiv [4K]',
        'WHICH BRINGS ME TO YOU Trailer German Deutsch (2024) Lucy Hale',
        'MAY DECEMBER Trailer German Deutsch (2024)',
        'EIN DATE ZU WEIHNACHTEN Trailer German Deutsch (2022) Exklusiv',
        'GEKLAUTE WEIHNACHTEN Trailer German Deutsch (2026) Arnold Schwarzenegger, Alan Ritchson [4K]',
        'The 12 Dates of Christmas | Official Trailer | Hulu',
        'The 12 Dates Of Christmas | Official Trailer | Disney+ UK [UNTERTITEL]',
        'THE 12 DATES OF CHRISTMAS Offizieller Trailer (2026) Lucy Hale',
        'THE 12 DATES OF CHRISTMAS Trailer (2026) Lucy Hale [4K]',
    ])
    assert all(t.upper().startswith('THE 12 DATES OF CHRISTMAS') for t in titles[:4])
    assert titles[4].startswith('SNOOPY') and titles[-1].startswith('VIOLENT NIGHT 2')
    # "Dark Matter - Der Zeitenläufer": the series' trailers before the other films ("ETERNITY", "SACRIFICE")
    titles = _youtube_order(trailer, monkeypatch, 'Dark Matter - Der Zeitenläufer', [
        'Dark Matter - Trailer Deutsch - Syfy',
        'DARK MATTER - DER ZEITENLÄUFER Trailer German Deutsch (2024) Apple TV+ / @FilmtoastDE [4K]',
        'ETERNITY Trailer German Deutsch (2025) Elizabeth Olsen, Miles Teller [4K]',
        'DARK MATTER - DER ZEITENLÄUFER Staffel 2 Trailer German Deutsch (2026) Apple TV',
        'SACRIFICE Trailer German Deutsch (2026) Chris Evans, Anya Taylor-Joy [4K]',
    ])
    assert titles[:2] == ['DARK MATTER - DER ZEITENLÄUFER Trailer German Deutsch (2024) Apple TV+ / @FilmtoastDE [4K]',
                          'DARK MATTER - DER ZEITENLÄUFER Staffel 2 Trailer German Deutsch (2026) Apple TV']
    assert titles[2] == 'Dark Matter - Trailer Deutsch - Syfy' and titles[3:] == ['ETERNITY Trailer German Deutsch (2025) Elizabeth Olsen, Miles Teller [4K]',
                                                                                'SACRIFICE Trailer German Deutsch (2026) Chris Evans, Anya Taylor-Joy [4K]']


def test_title_score(trailer):
    assert trailer.titleScore('12 Dates bis Weihnachten', 'The 12 Dates of Christmas | Official Trailer | Hulu') == 1.5
    assert trailer.titleScore('12 Dates bis Weihnachten', 'SNOOPY PRÄSENTIERT: 12 Tage bis Weihnachten Trailer') == 0.5
    # the title after a leading "Trailer:"
    assert trailer.titleScore('Steps', 'Trailer: Steps (2026)') == 1
    assert trailer.titleScore('', 'Anything') == 0


def test_search_suffix(trailer):
    assert trailer.searchSuffix('de') == 'Trailer Deutsch'
    assert trailer.searchSuffix('xx') == 'Trailer'
    trailer.test_settings.trailer_search_suffix.value = ' Kinotrailer HD '
    assert trailer.searchSuffix('de') == 'Kinotrailer HD'


def test_title_without_anything_to_search_for(trailer, monkeypatch):
    # "[REC]": MENU -> Trailer said nothing at all
    opened = []
    session = type("Session", (), {"open": lambda self, screen, text, **kwargs: opened.append(text)})()
    monkeypatch.setattr(trailer, "eTimer", lambda: type("Timer", (), {"timeout": None})())
    monkeypatch.setattr(trailer, "eConnectCallback", lambda *args: None)
    monkeypatch.setattr(trailer, "MessageBox", type("MessageBox", (), {"TYPE_INFO": 1}))
    search = trailer.IPTVTrailer(type("Owner", (), {"session": session})())
    search.start("[REC]")
    assert opened == ['No trailer found for "[REC]".'] and not search.isBusy()
