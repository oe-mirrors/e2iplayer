# -*- coding: utf-8 -*-
#
# Movie and series details (plot, poster, rating, cast...) for the info screen,
# looked up by title and year. The services switched on in the configuration are
# asked in the order TMDb, IMDb, TVmaze (series only), Cinemeta, OMDb until one
# knows the title. TMDb and OMDb need the user's own free API key; IMDb, TVmaze
# and Cinemeta need none. TMDb and IMDb have translated texts, the others English.
#
# Based on the TMDb/OMDb patch MOHAMED_OS posted for Bflix, whose tmdb.py was a
# port of cTMDb from Kodi-vStream (plugin.video.vstream/resources/lib/tmdb.py,
# GPLv3). Rewritten smaller: only the title search and the details call, and a
# JSON cache with expiry instead of the SQLite tables. The keyless TVmaze and
# Cinemeta fallbacks follow openATV's e2MDB plugin, the IMDb GraphQL request
# (anonymous, needs the referer) the oe-alliance IMDb plugin.
#
# A host puts meta_type ("movie" or "tv"), meta_title and meta_year into its
# items and returns getArticleContent(cItem) from its own getArticleContent().
# For titles in Arabic only a host passes skip=LATIN_ONLY to getMeta() (see isLatinTitle()).

import os
import re
import threading
import time
from html import unescape

from Components.config import config
from Plugins.Extensions.IPTVPlayer.libs.e2ijson import dumps as json_dumps, loads as json_loads
from Plugins.Extensions.IPTVPlayer.libs.pCommon import common
from Plugins.Extensions.IPTVPlayer.p2p3.UrlLib import urllib_quote, urllib_urlencode
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import GetCacheSubDir, GetDefaultLang, printDBG, printExc

TMDB_API_URL = "https://api.themoviedb.org/3/"
TMDB_POSTER_URL = "https://image.tmdb.org/t/p/w342"
IMDB_GRAPHQL_URL = "https://caching.graphql.imdb.com/"
# without a client name IMDb's GraphQL answers 403 since 11.2026 (CloudFront "Request blocked")
IMDB_CLIENT_NAME = "imdb-web-next-localized"
TVMAZE_API_URL = "https://api.tvmaze.com/"
CINEMETA_API_URL = "https://v3-cinemeta.strem.io/"
OMDB_API_URL = "https://www.omdbapi.com/"

CACHE_TTL = 7 * 24 * 3600  # titles which were found
CACHE_TTL_MISS = 24 * 3600  # titles no service knows
EPISODE_STILLS_RECHECK = 6 * 3600  # 16:9 stills of a season that lack a listed episode: asked again after
CACHE_MAX_ENTRIES = 1000
CACHE_WRITE_DELAY = 5  # seconds: the titles of a list are written to the cache file together

# country of the age rating where it is not the language code itself
CERT_COUNTRY = {"en": "US", "ar": "EG", "cs": "CZ", "el": "GR", "uk": "UA"}


def _cleanTitle(title):
    title = re.sub(r"[\W_]+", "", (title or "").lower(), flags=re.UNICODE)
    # Arabic spelling variants the sites mix: alef with hamza / madda -> alef, teh marbuta -> heh, alef maksura -> yeh
    return re.sub(u"[أإآ]", u"ا", title).replace(u"ة", u"ه").replace(u"ى", u"ي")


def isLatinTitle(title):
    # False for titles in Arabic (or another script) only: IMDb, Cinemeta and OMDb search English titles
    # and answer those with unrelated hits, a host can leave them out (getMeta skip=LATIN_ONLY).
    # A title of digits only ("1917", "2012") counts as Latin.
    letters = re.sub(r"[\W\d_]+", "", title or "", flags=re.UNICODE)
    return not letters or bool(re.search(r"[A-Za-z]", letters))


LATIN_ONLY = ("IMDb", "Cinemeta", "OMDb")


def _names(items, limit=3, key="name"):
    # unique names in their order, at most limit of them
    names = []
    for item in items or []:
        name = item.get(key) if isinstance(item, dict) else item
        if name and name not in names:
            names.append(name)
            if len(names) >= limit:
                break
    return ", ".join(names)


def _formatDuration(minutes):
    try:
        minutes = int(minutes)
    except (TypeError, ValueError):
        return ""
    if minutes <= 0:
        return ""
    if minutes < 60:
        return "%dmin" % minutes
    return "%dh %02dmin" % (minutes // 60, minutes % 60)


def _minutes(text):
    # "136 min" -> 136
    found = re.search(r"\d+", text or "")
    return int(found.group(0)) if found else 0


_ROMAN = {"i": 1, "v": 5, "x": 10}


def _titlePart(title):
    # ("cleaned title without the part number", part number) - the number is the last word: "Title 2", "Title: Part III",
    # "Title Teil 3"; without one it is part 1. A year ("Blade Runner 2049") is no part number
    m = re.match(r"(?i)^(.*?)[\s:_-]+(?:part|teil|chapter|vol\.?)?\s*([0-9]{1,2}|x{0,2}(?:ix|iv|v?i{0,3}))\s*$", title or "")
    if not m or not m.group(2) or not _cleanTitle(m.group(1)):
        return _cleanTitle(title), 1
    number = m.group(2).lower()
    if number.isdigit():
        return _cleanTitle(m.group(1)), int(number)
    values = [_ROMAN[c] for c in number]
    return _cleanTitle(m.group(1)), sum(-v if i + 1 < len(values) and v < values[i + 1] else v for i, v in enumerate(values))


def _otherPart(a, b):
    # True when two titles are different parts of one series: "Title 2" / "Title", "Title 2" / "Title 1",
    # "Title III" / "Title 2" ("Title 1" / "Title" is the same film)
    baseA, partA = _titlePart(a)
    baseB, partB = _titlePart(b)
    return bool(baseA) and baseA == baseB and partA != partB


def _pickResult(results, title, year, titleKeys, dateKey, strict=False):
    # the service's order is its relevance; a result with the same title wins,
    # then the one from the given year. strict: only results whose title is the
    # same or contains the other one (for the fuzzy keyless searches, which
    # always return something). Another part of a series ("Title" for "Title 2")
    # is never taken
    wanted = _cleanTitle(title)
    best, bestScore = None, -1
    for item in results[:20]:
        rawTitles = [item.get(k) or "" for k in titleKeys]
        titles = [_cleanTitle(t) for t in rawTitles]
        score = 0
        if wanted in titles:
            score += 2
        elif any(_otherPart(title, t) for t in rawTitles) or (strict and not any(t and (wanted in t or t in wanted) for t in titles)):
            continue
        if year and (item.get(dateKey) or "")[:4] == year:
            score += 1
        if score > bestScore:
            best, bestScore = item, score
    return best


def _result(title, plot, poster, info, source, imdbId=""):
    # imdb_id: the title's IMDb id ("tt0172495") where the service names it - the backdrop of exactly this title
    # (components/iptvbackdrop.py); not shown on the INFO page
    info = dict((k, str(v)) for k, v in info.items() if v)
    info["source"] = source
    imdbId = str(imdbId or "")
    return {"title": title or "", "plot": plot or "", "poster": poster or "", "info": info,
            "imdb_id": imdbId if imdbId.startswith("tt") else ""}


def _getJson(url, postData=None, headers=None):
    # None = no answer (network, wrong key, request limit), so the caller does not cache it
    params = {"timeout": 10}
    if headers:
        params["header"] = headers
    if postData is not None:
        params["raw_post_data"] = True
    sts, data = common().getPage(url, params, postData)
    if not sts:
        printDBG("moviemeta: request failed %s" % url.split("?")[0])
        return None
    try:
        return json_loads(data)
    except ValueError:
        printDBG("moviemeta: no JSON from %s" % url.split("?")[0])
        return None


def _getLanguage():
    lang = config.plugins.iptvplayer.meta_language.value
    if lang == "auto":
        lang = GetDefaultLang() or "en"
    return lang


def _getCountry(lang):
    return CERT_COUNTRY.get(lang, lang.upper())


class _MetaCache(object):
    # {key: [expiry time, result]} in CacheDir/moviemeta/moviemeta.json, read on first use

    def __init__(self):
        self.lock = threading.Lock()
        self.writeLock = threading.Lock()
        self.timer = None
        self.data = None

    def _load(self):
        if self.data is None:
            self.data = {}
            try:
                path = GetCacheSubDir("moviemeta", "moviemeta.json")
                if os.path.isfile(path):
                    with open(path, "r") as f:
                        data = json_loads(f.read())
                    if isinstance(data, dict):
                        self.data = data
            except Exception:
                printExc()
        return self.data

    def get(self, key):
        with self.lock:
            entry = self._load().get(key)
        if isinstance(entry, list) and len(entry) == 2 and entry[0] > time.time():
            return entry[1]
        return None

    def put(self, key, value, ttl):
        with self.lock:
            data = self._load()
            now = time.time()
            data[key] = [now + ttl, value]
            for k in [k for k, v in data.items() if not isinstance(v, list) or v[0] <= now]:
                del data[k]
            if len(data) > CACHE_MAX_ENTRIES:
                for k in sorted(data, key=lambda k: data[k][0])[:len(data) - CACHE_MAX_ENTRIES]:
                    del data[k]
            if self.timer is None:
                self.timer = threading.Timer(CACHE_WRITE_DELAY, self.flush)
                self.timer.daemon = True
                self.timer.start()

    def flush(self):
        with self.writeLock:
            try:
                with self.lock:
                    self.timer = None
                    text = json_dumps(self._load())
                path = GetCacheSubDir("moviemeta", "moviemeta.json")
                with open(path + ".tmp", "w") as f:
                    f.write(text)
                os.replace(path + ".tmp", path)
            except Exception as e:
                printDBG("moviemeta: cache not written: %s" % e)


gCache = _MetaCache()


# Every provider has find(mediaType, title, year) which returns a _result() dict,
# {} when the service does not know the title, or None when it gave no answer.

class _TMDb(object):
    NAME = "TMDb"

    def __init__(self, key, lang):
        self.key = key
        self.lang = lang

    def _call(self, path, params):
        params = dict(params)
        params.setdefault("language", self.lang)
        params["api_key"] = self.key
        return _getJson(TMDB_API_URL + path + "?" + urllib_urlencode(params))

    def find(self, mediaType, title, year):
        movie = mediaType == "movie"
        path = "search/movie" if movie else "search/tv"
        params = {"query": title}
        if year:
            params["year" if movie else "first_air_date_year"] = year
        data = self._call(path, params)
        if data is not None and not data.get("results") and year:
            # the site's year can be off by one (other release date)
            data = self._call(path, {"query": title})
        if data is None:
            return None
        titleKeys = ("title", "original_title") if movie else ("name", "original_name")
        hit = _pickResult(data.get("results") or [], title, year, titleKeys, "release_date" if movie else "first_air_date")
        if not hit:
            return {}

        details = self._call("%s/%s" % (mediaType, hit["id"]), {"append_to_response": "credits,release_dates" if movie else "credits,content_ratings,external_ids"})
        if details is None:
            return None
        if not details.get("overview") and self.lang != "en":
            # many titles have no translated plot yet
            english = self._call("%s/%s" % (mediaType, hit["id"]), {"language": "en"})
            if english:
                details["overview"] = english.get("overview") or ""
        return self._format(details, movie)

    def _certification(self, details, movie):
        country = _getCountry(self.lang)
        ratings = {}
        if movie:
            for entry in (details.get("release_dates") or {}).get("results") or []:
                certs = [r.get("certification") for r in entry.get("release_dates") or [] if r.get("certification")]
                if certs:
                    ratings[entry.get("iso_3166_1")] = certs[0]
        else:
            for entry in (details.get("content_ratings") or {}).get("results") or []:
                if entry.get("rating"):
                    ratings[entry.get("iso_3166_1")] = entry["rating"]
        return ratings.get(country) or ratings.get("US") or ""

    def _format(self, details, movie):
        info = {}
        title = details.get("title" if movie else "name") or ""
        original = details.get("original_title" if movie else "original_name") or ""
        if original and original != title:
            info["original_title"] = original
        date = details.get("release_date" if movie else "first_air_date") or ""
        if date:
            info["year"] = date[:4]
            info["released" if movie else "first_air_date"] = date
        if movie:
            info["duration"] = _formatDuration(details.get("runtime"))
        else:
            info["duration"] = _formatDuration((details.get("episode_run_time") or [0])[0])
            info["seasons"] = details.get("number_of_seasons") or ""
            info["episodes"] = details.get("number_of_episodes") or ""
            info["station"] = _names(details.get("networks"))
            info["creators"] = _names(details.get("created_by"))
        info["genres"] = _names(details.get("genres"), 5)
        if details.get("vote_count"):
            info["tmdb_rating"] = "%.1f/10" % details.get("vote_average", 0)
        info["status"] = details.get("status") or ""
        info["age_limit"] = self._certification(details, movie)
        info["country"] = _names(details.get("production_countries"))
        info["production"] = _names(details.get("production_companies"))

        credits = details.get("credits") or {}
        crew = credits.get("crew") or []
        info["directors"] = _names([c for c in crew if c.get("job") == "Director"])
        info["writers"] = _names([c for c in crew if c.get("department") == "Writing"])
        info["cast"] = _names(sorted(credits.get("cast") or [], key=lambda c: c.get("order", 999)), 5)

        poster = details.get("poster_path") or ""
        imdbId = details.get("imdb_id") or (details.get("external_ids") or {}).get("imdb_id") or ""
        return _result(title, details.get("overview"), TMDB_POSTER_URL + poster if poster else "", info, "TMDb (themoviedb.org)", imdbId)


class _IMDb(object):
    # IMDb's own GraphQL API as its website uses it: no key, but it only answers with
    # the imdb.com referer. Texts, genres and the age rating come in the language of
    # the X-Imdb-User-Language header where IMDb has them, else in English.
    NAME = "IMDb"

    SEARCH_QUERY = """query { mainSearch(first: 10, options: {searchTerm: %s, type: TITLE, titleSearchOptions: {type: [%s]}}) {
 edges { node { entity { ... on Title { id titleText { text } originalTitleText { text } releaseYear { year } } } } } } }"""
    TITLE_QUERY = """query { title(id: %s) { id titleText { text } originalTitleText { text } releaseYear { year }
 releaseDate { day month year } ratingsSummary { aggregateRating } metacritic { metascore { score } }
 certificate { rating } runtime { seconds } genres { genres { text } } primaryImage { url } plot { plotText { plainText } }
 countriesOfOrigin { countries { text } } episodes { seasons { number } }
 directors: credits(first: 3, filter: {categories: ["director"]}) { edges { node { name { nameText { text } } } } }
 writers: credits(first: 3, filter: {categories: ["writer"]}) { edges { node { name { nameText { text } } } } }
 cast: credits(first: 5, filter: {categories: ["actor", "actress"]}) { edges { node { name { nameText { text } } } } } } }"""

    def __init__(self, lang):
        self.lang = lang

    def _call(self, query):
        locale = "%s-%s" % (self.lang, _getCountry(self.lang))
        headers = {"Content-Type": "application/json", "Referer": "https://www.imdb.com/", "x-imdb-client-name": IMDB_CLIENT_NAME,
                   "X-Imdb-User-Language": locale, "X-Imdb-User-Country": _getCountry(self.lang)}
        data = _getJson(IMDB_GRAPHQL_URL, json_dumps({"query": query}), headers)
        if data is None or not isinstance(data.get("data"), dict):
            return None
        return data["data"]

    def find(self, mediaType, title, year):
        movie = mediaType == "movie"
        data = self._call(self.SEARCH_QUERY % (json_dumps(title), "MOVIE" if movie else "TV"))
        if data is None:
            return None
        results = []
        for edge in (data.get("mainSearch") or {}).get("edges") or []:
            entity = (edge.get("node") or {}).get("entity") or {}
            if entity.get("id"):
                results.append({"id": entity["id"], "title": (entity.get("titleText") or {}).get("text"),
                                "original": (entity.get("originalTitleText") or {}).get("text"),
                                "year": str((entity.get("releaseYear") or {}).get("year") or "")})
        hit = _pickResult(results, title, year, ("original", "title"), "year", strict=True)
        if not hit:
            return {}
        return self.findById(mediaType, hit["id"])

    def findById(self, mediaType, imdbId):
        data = self._call(self.TITLE_QUERY % json_dumps(imdbId))
        if data is None:
            return None
        return self._format(data["title"], mediaType == "movie") if data.get("title") else {}

    def _format(self, t, movie):
        def text(key):
            return (t.get(key) or {}).get("text") or ""

        def credits(key):
            return _names([((e.get("node") or {}).get("name") or {}).get("nameText") for e in (t.get(key) or {}).get("edges") or []], 5 if key == "cast" else 3, "text")

        date = t.get("releaseDate") or {}
        released = "%04d-%02d-%02d" % (date["year"], date["month"], date["day"]) if date.get("year") and date.get("month") and date.get("day") else ""
        rating = (t.get("ratingsSummary") or {}).get("aggregateRating")
        metascore = ((t.get("metacritic") or {}).get("metascore") or {}).get("score")
        info = {
            "original_title": text("originalTitleText") if text("originalTitleText") != text("titleText") else "",
            "year": (t.get("releaseYear") or {}).get("year") or "",
            "released" if movie else "first_air_date": released,
            "duration": _formatDuration(((t.get("runtime") or {}).get("seconds") or 0) // 60),
            "seasons": "" if movie else len((t.get("episodes") or {}).get("seasons") or []),
            "genres": _names((t.get("genres") or {}).get("genres"), 5, "text"),
            "imdb_rating": "%.1f/10" % rating if rating else "",
            "rating": "Metacritic %s/100" % metascore if metascore else "",
            "age_limit": (t.get("certificate") or {}).get("rating") or "",
            "country": _names((t.get("countriesOfOrigin") or {}).get("countries"), 3, "text"),
            "directors": credits("directors"),
            "writers": credits("writers"),
            "cast": credits("cast"),
        }
        # the full size picture is several MB, the CDN scales it on request
        poster = re.sub(r"\._V1_.*\.jpg$", "._V1_SX342.jpg", (t.get("primaryImage") or {}).get("url") or "")
        return _result(text("titleText"), ((t.get("plot") or {}).get("plotText") or {}).get("plainText"), poster, info, "IMDb (imdb.com)", t.get("id"))


class _TVmaze(object):
    NAME = "TVmaze"

    def find(self, mediaType, title, year):
        data = _getJson(TVMAZE_API_URL + "search/shows?" + urllib_urlencode({"q": title}))
        if data is None:
            return None
        shows = [r.get("show") for r in data if isinstance(r, dict) and r.get("show")] if isinstance(data, list) else []
        hit = _pickResult(shows, title, year, ("name",), "premiered", strict=True)
        if not hit and shows and not isLatinTitle(title):
            # an Arabic title finds the show through its alternative names ("المداح" -> "Al Maddah"):
            # the best two hits are checked against their akas
            for show in shows[:2]:
                akas = _getJson(TVMAZE_API_URL + "shows/%s/akas" % show.get("id"))
                if akas is None:
                    return None
                names = [{"name": a.get("name")} for a in akas if isinstance(a, dict)] if isinstance(akas, list) else []
                if _pickResult(names, title, "", ("name",), "", strict=True):
                    hit = show
                    break
        if not hit:
            return {}
        show = _getJson(TVMAZE_API_URL + "shows/%s?embed[]=cast&embed[]=crew&embed[]=seasons" % hit["id"])
        if show is None:
            return None
        embedded = show.get("_embedded") or {}
        network = show.get("network") or show.get("webChannel") or {}
        info = {
            "year": (show.get("premiered") or "")[:4],
            "first_air_date": show.get("premiered") or "",
            "duration": _formatDuration(show.get("averageRuntime") or show.get("runtime")),
            "seasons": len(embedded.get("seasons") or []),
            "station": network.get("name") or "",
            "creators": _names([c.get("person") for c in embedded.get("crew") or [] if c.get("type") == "Creator"]),
            "genres": _names(show.get("genres"), 5),
            "rating": "%s/10" % (show.get("rating") or {}).get("average") if (show.get("rating") or {}).get("average") else "",
            "status": show.get("status") or "",
            "country": ((network.get("country") or {}).get("name")) or "",
            "cast": _names([c.get("person") for c in embedded.get("cast") or []], 5),
        }
        plot = unescape(re.sub(r"<[^>]+>", "", show.get("summary") or "")).strip()
        return _result(show.get("name"), plot, (show.get("image") or {}).get("medium"), info, "TVmaze (tvmaze.com)",
                       (show.get("externals") or {}).get("imdb"))


class _Cinemeta(object):
    # the public catalogue of the Stremio media center, keyed by IMDb id
    NAME = "Cinemeta"

    def find(self, mediaType, title, year):
        kind = "movie" if mediaType == "movie" else "series"
        data = _getJson(CINEMETA_API_URL + "catalog/%s/top/search=%s.json" % (kind, urllib_quote(title)))
        if data is None:
            return None
        hit = _pickResult(data.get("metas") or [], title, year, ("name",), "releaseInfo", strict=True)
        if not hit or not hit.get("imdb_id"):
            return {}
        return self.findById(mediaType, hit["imdb_id"])

    def findById(self, mediaType, imdbId):
        kind = "movie" if mediaType == "movie" else "series"
        data = _getJson(CINEMETA_API_URL + "meta/%s/%s.json" % (kind, imdbId))
        if data is None:
            return None
        meta = data.get("meta") or {}
        if not meta:
            return {}
        info = {
            "year": (meta.get("releaseInfo") or "")[:4],
            "released": (meta.get("released") or "")[:10] if kind == "movie" else "",
            "first_air_date": (meta.get("released") or "")[:10] if kind == "series" else "",
            # series only have a placeholder runtime there
            "duration": _formatDuration(_minutes(meta.get("runtime"))) if kind == "movie" else "",
            "seasons": len(set(v.get("season") for v in meta.get("videos") or [] if v.get("season"))) if kind == "series" else "",
            "genres": _names(meta.get("genres") or meta.get("genre"), 5),
            "imdb_rating": "%s/10" % meta["imdbRating"] if meta.get("imdbRating") else "",
            "status": meta.get("status") or "",
            "country": meta.get("country") or "",
            "directors": _names(meta.get("director")),
            "writers": _names(meta.get("writer")),
            "cast": _names(meta.get("cast"), 5),
            "awards": meta.get("awards") or "",
        }
        poster = (meta.get("poster") or "").replace("/poster/small/", "/poster/medium/")
        return _result(meta.get("name"), meta.get("description"), poster, info, "Cinemeta (strem.io)", meta.get("imdb_id") or imdbId)


class _OMDb(object):
    NAME = "OMDb"

    def __init__(self, key):
        self.key = key

    def find(self, mediaType, title, year):
        params = {"t": title, "type": "movie" if mediaType == "movie" else "series", "plot": "full", "apikey": self.key}
        if year:
            params["y"] = year
        data = _getJson(OMDB_API_URL + "?" + urllib_urlencode(params))
        if data is not None and data.get("Response") != "True" and year:
            del params["y"]
            data = _getJson(OMDB_API_URL + "?" + urllib_urlencode(params))
        if data is None:
            return None
        return self._answer(data)

    def findById(self, mediaType, imdbId):
        return self._answer(_getJson(OMDB_API_URL + "?" + urllib_urlencode({"i": imdbId, "plot": "full", "apikey": self.key})))

    def _answer(self, data):
        if data is None:
            return None
        if data.get("Response") != "True":
            # "Movie not found!" / "Incorrect IMDb ID." are answers; "Invalid API key!" or "Request limit reached!" are not
            error = (data.get("Error") or "").lower()
            return {} if "not found" in error or "incorrect imdb id" in error else None
        return self._format(data)

    def _format(self, data):
        def value(key):
            v = data.get(key) or ""
            return "" if v == "N/A" else v

        # IMDb is shown on its own, the others (Rotten Tomatoes, Metacritic) as "Rating:"
        ratings = ["%s %s" % (r.get("Source"), r.get("Value")) for r in data.get("Ratings") or []
                   if r.get("Source") and r.get("Value") and r.get("Source") != "Internet Movie Database"]
        info = {
            "year": value("Year"),
            "released": value("Released"),
            "duration": _formatDuration(_minutes(value("Runtime"))),
            "genres": value("Genre"),
            "imdb_rating": "%s/10" % value("imdbRating") if value("imdbRating") else "",
            "rating": ", ".join(ratings),
            "rated": value("Rated"),
            "seasons": value("totalSeasons"),
            "country": value("Country"),
            "production": value("Production"),
            "directors": value("Director"),
            "writers": value("Writer"),
            "cast": value("Actors"),
            "awards": value("Awards"),
        }
        return _result(value("Title"), value("Plot"), value("Poster"), info, "OMDb (omdbapi.com)", value("imdbID"))


def _getProviders(mediaType):
    cp = config.plugins.iptvplayer
    providers = []
    if cp.meta_tmdb.value and cp.meta_tmdb_apikey.value.strip():
        providers.append(_TMDb(cp.meta_tmdb_apikey.value.strip(), _getLanguage()))
    if cp.meta_imdb.value:
        providers.append(_IMDb(_getLanguage()))
    if cp.meta_tvmaze.value and mediaType == "tv":
        providers.append(_TVmaze())
    if cp.meta_cinemeta.value:
        providers.append(_Cinemeta())
    if cp.meta_omdb.value and cp.meta_omdb_apikey.value.strip():
        providers.append(_OMDb(cp.meta_omdb_apikey.value.strip()))
    return providers


def _yearFits(meta, year, maxYearDiff):
    # a result without a year is accepted
    try:
        return abs(int(str((meta.get("info") or {}).get("year") or "")[:4]) - int(year)) <= maxYearDiff
    except ValueError:
        return True


def getMeta(mediaType, title, year="", skip=(), maxYearDiff=None):
    # {"title", "plot", "poster", "info": {ArticleContent.RICH_DESC_PARAMS key: text}} or {}
    # skip: provider names left out for this title, e.g. LATIN_ONLY for an Arabic title
    # maxYearDiff: the title search also answers for another film of the same name - with a known
    # year, a result further off than this many years is no match and the next service is asked
    title = (title or "").strip()
    year = str(year or "").strip()[:4]
    if mediaType not in ("movie", "tv") or not title:
        return {}
    providers = [p for p in _getProviders(mediaType) if p.NAME not in skip]
    if not providers:
        return {}  # all switched off or no API keys
    if not year.isdigit():
        year = ""
    what = "|".join((mediaType, _cleanTitle(title), year))
    accept = None
    if year and maxYearDiff is not None:
        what += "|%d" % maxYearDiff

        def accept(meta):
            return _yearFits(meta, year, maxYearDiff)
    meta = _lookup(providers, what, lambda p: p.find(mediaType, title, year), accept, current=_details)
    query = {"type": mediaType, "title": title, "year": year}
    if skip:
        query["skip"] = list(skip)
    if maxYearDiff is not None:
        query["maxYearDiff"] = maxYearDiff
    _recordInfoQuery(query, meta)
    return meta


def getItemMeta(cItem, checkLatin=True):
    # getMeta() for a list row with meta_type / meta_title / meta_year, {} for a row without them;
    # checkLatin: a title in another script leaves the LATIN_ONLY services out
    meta = {}
    if cItem.get("meta_type") and cItem.get("meta_title"):
        try:
            skip = LATIN_ONLY if checkLatin and not isLatinTitle(cItem["meta_title"]) else ()
            meta = getMeta(cItem["meta_type"], cItem["meta_title"], cItem.get("meta_year", ""), skip)
        except Exception:
            printExc()
    return meta


def metaArticle(cItem, meta, story="", poster="", info=None, desc=None):
    # the INFO window of a title: the getMeta() plot first, the site's own text after it when it says something else;
    # info = the site's info lines (the meta ones win), desc = the text without either (default: the row's desc)
    info = {} if info is None else info
    info.update(meta.get("info", {}))
    plot = meta.get("plot", "")
    text = plot or story or (cItem.get("desc", "") if desc is None else desc)
    if plot and story and story != plot:
        text = "%s[/br][/br]%s" % (plot, story)
    icon = meta.get("poster") or poster or cItem.get("icon", "")
    return [{"title": cItem.get("title", ""), "text": text, "images": [{"title": "", "url": icon}] if icon else [], "other_info": info}]


def getMetaByImdbId(mediaType, imdbId):
    # the same for a known IMDb id ("tt..."), from the services keyed by it: IMDb, Cinemeta, OMDb
    imdbId = (imdbId or "").strip()
    if mediaType not in ("movie", "tv") or not re.match(r"^tt\d+$", imdbId):
        return {}
    providers = [p for p in _getProviders(mediaType) if hasattr(p, "findById")]
    if not providers:
        return {}
    meta = _lookup(providers, "|".join((mediaType, imdbId)), lambda p: p.findById(mediaType, imdbId), current=_details)
    _recordInfoQuery({"type": mediaType, "title": "", "year": "", "imdb": imdbId}, meta)
    return meta


# 16:9 pictures (an episode's still, a title's backdrop) for the list icons, the info picture and the sidecar .jpg of
# every host which gives moviemeta the title (and season / episode). Switched by config.plugins.iptvplayer.meta_images_169;
# asked from the services in the same order as the details, the first one with a picture wins. TMDb, Cinemeta and TVmaze
# serve 16:9 files; IMDb's pictures are cut to 16:9 by its CDN.
TMDB_IMAGE_URL = "https://image.tmdb.org/t/p/"
IMDB_MIN_RATIO = 1.3  # below this a picture is a poster (portrait / square), not a still
IMDB_STILL_RATIO = 1.5  # a real still (16:9, 3:2) is at least this wide; 4:3 only if nothing wider exists

# one request per season: the episodes with their main picture (on IMDb often a poster or a 4:3 photo)
IMDB_EPISODES_QUERIES = (
    ("series", "series { episodeNumber { episodeNumber seasonNumber } } primaryImage { url width height }"),
    ("plain", "primaryImage { url width height }"),
)
_IMDB_EPISODES_QUERY = ("query { title(id: %%s) { episodes { episodes(first: 250, filter: {includeSeasons: [%%s]}) "
                        "{ edges { node { id %s } } } } } }")
# a second request for the episodes without a real still: their picture lists, all in one (an alias per episode)
IMDB_EPISODE_IMAGES_VARIANTS = (
    "images(first: 12) { edges { node { url width height } } }",
    "images(first: 12, filter: {types: [STILL_FRAME]}) { edges { node { url width height } } }",
)
IMDB_TITLE_IMAGES_QUERY = """query { title(id: %s) { images(first: 20) { edges { node { url width height } } }
 primaryImage { url width height } } }"""
IMDB_TITLE_IMAGES_QUERY_PLAIN = """query { title(id: %s) { primaryImage { url width height } } }"""


def isImages169():
    try:
        return bool(config.plugins.iptvplayer.meta_images_169.value)
    except Exception:
        return False


def _imdbRatio(img):
    img = img or {}
    try:
        return float(img.get("width") or 0) / float(img.get("height") or 1)
    except (TypeError, ValueError):
        return 0.0


def _imdbCrop169(img, width, minRatio=0):
    # the CDN scales and crops on request: a width x width*9/16 piece cut out of the picture.
    # Narrower than 16:9: scaled to the width, the piece from the middle (a bit above it for a portrait / square
    # picture, where faces are). Wider than 16:9 (2:1 ...): scaled to the height, the piece from the middle.
    img = img or {}
    url = img.get("url") or ""
    w, h = img.get("width") or 0, img.get("height") or 0
    if not url or not w or not h or float(w) / h < minRatio:
        return ""
    base = re.sub(r"\._V1_.*(\.\w+)$", r"._V1_\1", url)
    ext = os.path.splitext(base)[1] or ".jpg"
    outH = int(width * 9 / 16)
    scaledH = round(width * float(h) / w)
    if scaledH < outH:
        left = max(0, (round(outH * float(w) / h) - width) // 2)
        return base[:-len(ext)] + "QL75_UY%d_CR%d,0,%d,%d_%s" % (outH, left, width, outH, ext)
    top = int((scaledH - outH) * (0.5 if float(w) / h >= IMDB_MIN_RATIO else 0.35))
    return base[:-len(ext)] + "QL75_UX%d_CR0,%d,%d,%d_%s" % (width, top, width, outH, ext)


def _imdbWidest(images, width):
    # the landscape picture of a list that is closest to 16:9 (loses the least in the crop), cropped; "" if none
    stills = [i for i in images if _imdbRatio(i) >= IMDB_STILL_RATIO]
    if not stills:
        return ""
    return _imdbCrop169(min(stills, key=lambda i: abs(_imdbRatio(i) - 16.0 / 9)), width)


def _imdbEpisodeStills(imdb, ids, width):
    # {episode tt id: 16:9 url} of the stills in the picture lists of those episodes, one request for all of them
    for variant in IMDB_EPISODE_IMAGES_VARIANTS:
        query = "query { %s }" % " ".join("e%d: title(id: %s) { %s }" % (i, json_dumps(tt), variant) for i, tt in enumerate(ids))
        data = imdb._call(query)
        if data is None:
            continue
        found = {}
        for i, tt in enumerate(ids):
            images = [(e.get("node") or {}) for e in (((data.get("e%d" % i) or {}).get("images") or {}).get("edges")) or []]
            url = _imdbWidest(images, width)
            if url:
                found[tt] = url
        return found
    return {}


def _imdbId169(provider, mediaType, title, year, imdbId):
    # the IMDb id; "" = no such title, None = no answer
    if imdbId:
        return imdbId
    if not title:
        return ""
    data = provider._call(provider.SEARCH_QUERY % (json_dumps(title), "MOVIE" if mediaType == "movie" else "TV"))
    if data is None:
        return None
    results = []
    for edge in (data.get("mainSearch") or {}).get("edges") or []:
        entity = (edge.get("node") or {}).get("entity") or {}
        if entity.get("id"):
            results.append({"id": entity["id"], "title": (entity.get("titleText") or {}).get("text"),
                            "original": (entity.get("originalTitleText") or {}).get("text"),
                            "year": str((entity.get("releaseYear") or {}).get("year") or "")})
    hit = _pickResult(results, title, year, ("original", "title"), "year", strict=True)
    return hit["id"] if hit else ""


def _imdbImages169(provider, mediaType, title, year, imdbId, season, width):
    imdbId = _imdbId169(provider, mediaType, title, year, imdbId)
    if imdbId is None:
        return None
    if not imdbId:
        return {}
    if season == "":
        data = provider._call(IMDB_TITLE_IMAGES_QUERY % json_dumps(imdbId)) or provider._call(IMDB_TITLE_IMAGES_QUERY_PLAIN % json_dumps(imdbId))
        if data is None:
            return None
        t = data.get("title") or {}
        images = [(e.get("node") or {}) for e in (t.get("images") or {}).get("edges") or []]
        images.append(t.get("primaryImage") or {})
        url = _imdbWidest(images, width)
        return {"url": url} if url else {}
    edges = None
    for _name, fields in IMDB_EPISODES_QUERIES:
        data = provider._call(_IMDB_EPISODES_QUERY % fields % (json_dumps(imdbId), json_dumps(str(season))))
        if data is None:
            continue
        edges = ((((data.get("title") or {}).get("episodes") or {}).get("episodes") or {}).get("edges")) or []
        break
    if edges is None:
        return None
    episodes = []  # (number, tt id, main picture)
    for idx, edge in enumerate(edges):
        node = edge.get("node") or {}
        number = ((node.get("series") or {}).get("episodeNumber") or {}).get("episodeNumber") or (idx + 1)
        episodes.append((number, node.get("id") or "", node.get("primaryImage") or {}))
    # the main picture is taken if it is a real still; for the others the picture lists are asked
    need = [tt for number, tt, main in episodes if tt and _imdbRatio(main) < IMDB_STILL_RATIO]
    lists = _imdbEpisodeStills(provider, need, width) if need else {}
    result = {}
    for number, tt, main in episodes:
        if _imdbRatio(main) >= IMDB_STILL_RATIO:
            url = _imdbCrop169(main, width)
        elif lists.get(tt):
            url = lists[tt]
        else:
            url = _imdbCrop169(main, width, IMDB_MIN_RATIO)  # a 4:3 photo cropped; a poster is no still
        if url:
            result[str(number)] = url
    return {"episodes": result} if result else {}


def _tmdbImages169(provider, mediaType, title, year, imdbId, season, width):
    movie = mediaType == "movie"
    hit = None
    if imdbId:
        data = provider._call("find/" + imdbId, {"external_source": "imdb_id"})
        if data is None:
            return None
        found = data.get("movie_results" if movie else "tv_results") or []
        hit = found[0] if found else None
    if hit is None and title:
        params = {"query": title}
        if year:
            params["year" if movie else "first_air_date_year"] = year
        data = provider._call("search/movie" if movie else "search/tv", params)
        if data is None:
            return None
        titleKeys = ("title", "original_title") if movie else ("name", "original_name")
        hit = _pickResult(data.get("results") or [], title, year, titleKeys, "release_date" if movie else "first_air_date")
    if not hit:
        return {}
    if season == "":
        path = hit.get("backdrop_path")
        size = "w300" if width <= 300 else ("w780" if width <= 780 else "w1280")
        return {"url": TMDB_IMAGE_URL + size + path} if path else {}
    data = provider._call("tv/%s/season/%s" % (hit["id"], season), {})
    if data is None:
        return None
    result = {}
    for ep in data.get("episodes") or []:
        if ep.get("still_path") and ep.get("episode_number") is not None:
            result[str(ep["episode_number"])] = TMDB_IMAGE_URL + ("w300" if width <= 300 else "original") + ep["still_path"]
    return {"episodes": result} if result else {}


def _tvmazeImages169(provider, mediaType, title, year, imdbId, season, width):
    if mediaType != "tv" or season == "":
        return {}  # TVmaze has posters for shows, no landscape picture
    showId = None
    if imdbId:
        show = _getJson(TVMAZE_API_URL + "lookup/shows?" + urllib_urlencode({"imdb": imdbId}))
        showId = show.get("id") if isinstance(show, dict) else None
    if not showId and title:
        data = _getJson(TVMAZE_API_URL + "search/shows?" + urllib_urlencode({"q": title}))
        if data is None:
            return None
        shows = [r.get("show") for r in data if isinstance(r, dict) and r.get("show")] if isinstance(data, list) else []
        hit = _pickResult(shows, title, year, ("name",), "premiered", strict=True)
        showId = hit.get("id") if hit else None
    if not showId:
        return {}
    episodes = _getJson(TVMAZE_API_URL + "shows/%s/episodes" % showId)
    if not isinstance(episodes, list):
        return None if episodes is None else {}
    result = {}
    for ep in episodes:
        image = ep.get("image") or {}
        url = (image.get("medium") if width <= 400 else image.get("original")) or image.get("original")
        if str(ep.get("season")) == str(season) and ep.get("number") and url:
            result[str(ep["number"])] = url
    return {"episodes": result} if result else {}


def _cinemetaImages169(provider, mediaType, title, year, imdbId, season, width):
    kind = "movie" if mediaType == "movie" else "series"
    if not imdbId:
        if not title:
            return {}
        data = _getJson(CINEMETA_API_URL + "catalog/%s/top/search=%s.json" % (kind, urllib_quote(title)))
        if data is None:
            return None
        hit = _pickResult(data.get("metas") or [], title, year, ("name",), "releaseInfo", strict=True)
        imdbId = (hit or {}).get("imdb_id") or ""
        if not imdbId:
            return {}
    data = _getJson(CINEMETA_API_URL + "meta/%s/%s.json" % (kind, imdbId))
    if data is None:
        return None
    meta = data.get("meta") or {}
    if season == "":
        return {"url": meta["background"]} if meta.get("background") else {}
    result = {}
    for video in meta.get("videos") or []:
        number = video.get("episode") or video.get("number")
        if str(video.get("season")) == str(season) and number and video.get("thumbnail"):
            result[str(number)] = video["thumbnail"]
    return {"episodes": result} if result else {}


_IMAGES169 = {"TMDb": _tmdbImages169, "IMDb": _imdbImages169, "TVmaze": _tvmazeImages169, "Cinemeta": _cinemetaImages169}


def _images169(mediaType, title, year, imdbId, season, width, episodes=None, artwork=False):
    # {"url": picture} (the title's) or {"episodes": {"number": picture}} of a season ("" = the title's); {} when
    # no service has one. Cached like the details
    title = (title or "").strip()
    year = str(year or "").strip()[:4]
    imdbId = (imdbId or "").strip()
    if not re.match(r"^tt\d+$", imdbId):
        imdbId = ""
    if mediaType not in ("movie", "tv") or not (title or imdbId):
        return {}
    if season != "" and mediaType != "tv":
        return {}
    providers = [p for p in _getProviders(mediaType) if p.NAME in _IMAGES169]
    if artwork:
        # IMDb only has photos of scenes and events: asked after the services with a real backdrop (stable sort)
        providers.sort(key=lambda p: p.NAME == "IMDb")
    if not providers:
        return {}
    what = "|".join(("169", mediaType, _cleanTitle(title), year, imdbId, season, str(width)))

    def find(p):
        result = _IMAGES169[p.NAME](p, mediaType, title, year, imdbId, season, width)
        if result and season != "":
            result = dict(result, fetched=int(time.time()))
        return result

    current = None
    if season != "" and episodes:
        wanted = set(int(e) for e in episodes if str(e).isdigit())

        def current(meta):
            # a season whose asked episode has no picture yet (aired after the season was cached, the service
            # adds its still later): asked again, at most every EPISODE_STILLS_RECHECK
            have = set(int(k) for k in (meta.get("episodes") or {}) if str(k).isdigit())
            return wanted <= have or time.time() - (meta.get("fetched") or 0) < EPISODE_STILLS_RECHECK
    return _lookup(providers, what, find, current=current)


def getSeasonImages169(title, year="", season="", imdbId="", width=300, episodes=None):
    # {episode number: 16:9 picture url} of one season of a series, {} when no service has any. One request
    # per season and service, cached; episodes: the numbers the caller lists - one of them without a picture
    # asks the services again (see _images169)
    season = str(season or "").strip()
    if not season.isdigit():
        return {}
    result = _images169("tv", title, year, imdbId, season, width, episodes)
    return {int(k): v for k, v in (result.get("episodes") or {}).items()}


def getImage169(mediaType, title="", year="", season="", episode="", imdbId="", width=1280, artwork=False):
    # one 16:9 picture: the still of season / episode when both are given, else the title's backdrop. "" when no
    # service has one - the caller keeps its own picture then. artwork: a drawn backdrop rather than a photo of IMDb
    # (Cinemeta's is 1920 wide and may be a WebP: only for callers that convert the picture)
    if mediaType == "tv" and str(season or "").strip().isdigit() and str(episode or "").strip().isdigit():
        return getSeasonImages169(title, year, season, imdbId, width, [episode]).get(int(episode), "")
    return _images169(mediaType, title, year, imdbId, "", width, artwork=artwork).get("url", "")


# The lookup that answered on an item's INFO screen: CHostBase.getArticleContent (components/ihost.py) names the
# item with setInfoItem() while the host builds its INFO, getMeta() / getMetaByImdbId() note their first call
# with an answer. The download sidecar of that item asks the same (urlmetahelper.buildSidecarFromItem), also
# when INFO read the year / IMDb id / original title from a page the host's links do not load.
INFO_QUERIES_MAX = 300
_infoLocal = threading.local()
_infoQueries = {}
_infoLock = threading.Lock()


def _infoItemKey(cItem):
    return "%s|%s" % (cItem.get("url", ""), cItem.get("title", ""))


def setInfoItem(cItem):
    # cItem: the item whose INFO is built now in this thread, None when done
    key = _infoItemKey(cItem) if isinstance(cItem, dict) else None
    _infoLocal.key = key
    if key:
        with _infoLock:
            _infoQueries.pop(key, None)  # this INFO run answers anew


def _recordInfoQuery(query, meta):
    key = getattr(_infoLocal, "key", None)
    if not key or not meta:
        return
    with _infoLock:
        if key in _infoQueries:
            return  # the first lookup with an answer is the one INFO shows
        _infoQueries[key] = query
        while len(_infoQueries) > INFO_QUERIES_MAX:
            del _infoQueries[next(iter(_infoQueries))]  # the oldest (dicts keep the insertion order)


def getInfoQuery(cItem):
    # the query of getMeta / getMetaByImdbId that answered on the INFO of cItem in this session, or None
    with _infoLock:
        query = _infoQueries.get(_infoItemKey(cItem)) if isinstance(cItem, dict) else None
    return dict(query) if query else None


def _details(meta):
    # a cached answer of the details is current: no title ({}), or one with its IMDb id field (older ones have none,
    # see _result) - they are asked again once
    return not meta or "imdb_id" in meta


def _lookup(providers, what, find, accept=None, current=None):
    # first non-empty answer of the providers that accept() takes, cached; the cache key holds
    # the provider chain, so other settings do not get old answers
    chain = ",".join(p.NAME + (":" + p.lang if hasattr(p, "lang") else "") for p in providers)
    key = chain + "|" + what
    meta = gCache.get(key)
    if meta is not None and (current is None or meta.get("checked") or current(meta)):
        return meta
    # an older answer that is asked again (current() is False): kept when the services find nothing now
    stale = meta or {}
    answered = True
    for provider in providers:
        try:
            meta = find(provider)
        except Exception:
            printExc()
            meta = None
        if meta and accept is not None and not accept(meta):
            meta = {}  # an answer, just for another title
        if meta:
            gCache.put(key, meta, CACHE_TTL)
            return meta
        if meta is None:
            answered = False
    if stale:
        # not asked again before the time of a miss ("checked": current() still says no to it)
        gCache.put(key, dict(stale, checked=True), CACHE_TTL_MISS)
        return stale
    if answered:
        gCache.put(key, {}, CACHE_TTL_MISS)
    return {}  # a service gave no answer: not cached, tried again next time


def getArticleContent(cItem):
    # info screen content of an item with meta_type/meta_title/meta_year; the site's
    # description and icon stay when no service knows the title
    meta = getMeta(cItem.get("meta_type", ""), cItem.get("meta_title", ""), cItem.get("meta_year", ""))
    icon = meta.get("poster") or cItem.get("icon", "")
    if isImages169():
        # a 16:9 picture where a service has one: the episode's still (meta_season / meta_episode), else the title's backdrop
        icon = getImage169(cItem.get("meta_type", ""), cItem.get("meta_title", ""), cItem.get("meta_year", ""), cItem.get("meta_season", ""),
                           cItem.get("meta_episode", ""), cItem.get("meta_imdb", "")) or icon
    return [{"title": cItem.get("title", ""),
             "text": meta.get("plot") or cItem.get("desc", ""),
             "images": [{"title": "", "url": icon}] if icon else [],
             "other_info": meta.get("info", {})}]
