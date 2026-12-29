# -*- coding: utf-8 -*-
# The reason why a hoster gave no link, for all parsers of urlparser.py at one place: urlparser.getVideoLink() opens a
# record, pCommon's getPage() notes every answer in it, and when the parser returned nothing and said nothing itself,
# the message comes from these answers (no additional request):
#   1. what the hoster says: a whole sentence in the visible text of a page (SENTENCES), a common value of a JSON
#      answer (API_VALUES), a playlist / manifest with DRM keys
#   2. the last request: connection error or HTTP status, with the name of the server
#   3. otherwise "No stream available"
# Texts of a single hoster and its own error numbers belong into its parser, whose message always wins - only when it is
# a general one (_generalMessages) and the reason found here is not, both are shown, one line each.
import errno
import re
import socket
import threading
import unicodedata

from Plugins.Extensions.IPTVPlayer.components.asynccall import IsThreadTerminated
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import GetIPTVPlayerLastHostError, SetIPTVPlayerLastHostError, TranslateTXT as _
from Plugins.Extensions.IPTVPlayer.libs.botprotection import detect as detectProtection, KIND_BLOCK
from Plugins.Extensions.IPTVPlayer.libs.e2ijson import loads as json_loads
from Plugins.Extensions.IPTVPlayer.p2p3.UrlParse import urlparse
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc

try:
    from html import unescape
except ImportError:  # python 2
    from HTMLParser import HTMLParser
    unescape = HTMLParser().unescape

MAX_ANSWERS = 8
MAX_TEXT = 200000

REMOVED, REGION, PROCESSING, PREMIUM, EXPIRED, PRIVATE, UNAVAILABLE = 'removed', 'region', 'processing', 'premium', 'expired', 'private', 'unavailable'

# English: patterns for one sentence (lower case, no accents); it has to begin with them, see _LEAD
_LEAD = r"^(?:(?:error|404|410|oops|sorry|we are sorry|we're sorry|unfortunately|the|this|that|your|requested)\b[\s,:!.]*)*"
_FILE = r"(?:file|video|movie)\b (?:(?:you (?:are|were) looking for|you requested) )?"
_BE = r"(?:(?:is|was|could|can|has|have|been|be) )*"
SENTENCE_RES = [(kind, re.compile(_LEAD + pattern)) for kind, pattern in (
    (PRIVATE, r"video is (?:a )?private\b"),
    (PROCESSING, _FILE + r"is (?:still |currently |now )*(?:being )?(?:processed|processing|converted|converting|encoded|encoding)\b"),
    (EXPIRED, r"link (?:has |is )?expired\b"),
    (PREMIUM, r"(?:is premium video\b|(?:video|file|content) is (?:only )?(?:available )?(?:only )?for premium (?:users|members)\b)"),
    (REGION, r"(?:countries are not allowed\b|(?:video|file|content|resource) is (?:not available|unavailable|blocked|restricted) in your (?:country|region)\b|unavailable for legal reasons\b)"),
    (REMOVED, _FILE + _BE + r"(?:not (?:been )?(?:be )?found\b|deleted\b|removed\b|no longer (?:available|exists?)\b|(?:does not|doesn't) exist\b)"),
    (REMOVED, r"(?:we )?(?:can't|can not|cannot|couldn't|could not) find (?:the|this|your) (?:video|file)\b"),
)]
# other languages: sentences as the hosters write them; a sentence of the page has to begin with one of them
SENTENCES = (
    (REMOVED, u"Materiał na który wskazywał ten link został usunięty"),  # Polish (cda.pl)
    (REMOVED, u"Видео не найдено"),  # Russian (ok.ru)
    (REMOVED, u"Відео не знайдено"),  # Ukrainian (ok.ru, moonanime.art)
    (REMOVED, u"Файл не знайдено"),  # Ukrainian (ashdi.vip)
    (UNAVAILABLE, u"Контент недоступний"),  # Ukrainian (hdvbua.pro: removed as well as not licensed here)
    (REMOVED, u"Video bulunamadı"),  # Turkish (ok.ru)
    (REMOVED, u"Video wurde nicht gefunden"),  # German (ok.ru)
    (UNAVAILABLE, u"Video nicht verfügbar"),  # German (andromedans.live)
    (REMOVED, u"Videoul nu a fost găsit"),  # Romanian (ok.ru)
    (REMOVED, u"Le fichier demandé n'existe pas"),  # French (1fichier.com)
    (REMOVED, u"Tento soubor již neexistuje"),  # Czech (sledujteto.cz)
    (REMOVED, u"Tento soubor již není dostupný"),  # Czech (fastshare.cloud)
)
# "the video may have been removed", "if the file was deleted, ...", "Video deleted? Report it"
_DOUBT_RE = re.compile(r"\?|\b(?:if|some|may|might|when|unless)\b")
_LETTERS = {0x142: u'l', 0x131: u'i', 0x111: u'd', 0x2019: u"'", 0x2018: u"'", 0xa0: u' '}

# JSON answers: the fields that tell the state, and the values that mean the same everywhere ("_" and "-" are spaces)
API_FIELDS = ('error', 'message', 'msg', 'error_description', 'status', 'file_status', 'reason', 'type', 'value')
API_GROUPS = ('error', 'data', 'file', 'video', 'result')
API_VALUES = {}
for _kind, _values in (
        (REMOVED, ('deleted', 'removed', 'not found', 'object not found')),
        (PROCESSING, ('processing', 'encoding', 'converting')),
        (EXPIRED, ('link expired', 'token expired')),
        (REGION, ('geo blocked', 'geoblocked', 'geoblock', 'geo restricted', 'country blocked', 'region blocked')),
        (PREMIUM, ('premium only', 'premium required'))):
    API_VALUES.update((value, _kind) for value in _values)

# FairPlay, Widevine, PlayReady in a HLS key line / a DASH ContentProtection (SAMPLE-AES with an open key is no DRM)
_DRM_RE = re.compile(r'(?:#EXT-X-(?:SESSION-)?KEY:[^\r\n]*|<(?:\w+:)?ContentProtection\b[^>]*)'
                     r'(?:skd://|com\.apple\.streamingkeydelivery|edef8ba9-79d6-4ace-a3c8-27dcd51d21ed|9a04f079-9840-4286-ab92-e65be0885f95|com\.microsoft\.playready)', re.I)

_DNS, _PROXY, _CONNECT, _TIMEOUT, _SSL, _VERIFY, _EMPTY, _CUT = 'dns', 'proxy', 'connect', 'timeout', 'ssl', 'verify', 'empty', 'cut'
CURL_ERRORS = {5: _PROXY, 6: _DNS, 7: _CONNECT, 28: _TIMEOUT, 35: _SSL, 51: _VERIFY, 58: _SSL, 60: _VERIFY, 77: _VERIFY, 83: _VERIFY, 91: _VERIFY,
               52: _EMPTY, 16: _CUT, 18: _CUT, 55: _CUT, 56: _CUT, 92: _CUT}

_running = threading.local()


class HosterMessage(str):
    """a message made here: one of the next link replaces it (a message of a host or parser stays)"""
    twoLines = False  # "Reported by the host" + "Found by E2iPlayer", see iptvplayerinit.lastHostErrorText()


class _Record(object):
    def __init__(self, url):
        self.url = url
        self.answers = []
        self.pageCame = False  # any request with a 2xx answer


def _messages(kind):
    # built at each use: the language can change
    return {
        REMOVED: _("The video has been removed."),
        REGION: _("This content is not available in your region."),
        PROCESSING: _("The hoster is still processing this video. Please try again later."),
        PREMIUM: _("This video is Premium-only content."),
        EXPIRED: _("The link has expired. Please open the video again."),
        PRIVATE: _("This video is a private video."),
        UNAVAILABLE: _("Content not available"),
        _DNS: _("Could not resolve host."),
        _PROXY: _("Could not resolve proxy."),
        _CONNECT: _("Failed to connect to host."),
        _TIMEOUT: _("Operation timed out."),
        _SSL: _("SSL connect error."),
        _VERIFY: _("SSL verification failure."),
        _EMPTY: _("Server returned nothing."),
        _CUT: _("The connection to the server was interrupted."),
    }[kind]


def _generalMessages():
    # they say no more than that there is no link
    return (_("No stream available"), _("Content not available"), _("Video link not found."), _("No valid links available."),
            _("No streams are available for this title yet."))


def _bothMessages(own, reason):
    message = HosterMessage(_("Reported by the host: %s") % own + "\n" + _("Found by E2iPlayer: %s") % reason)
    message.twoLines = True
    return message


def requestErrorKind(error):
    """what an exception of the urllib path means ('' = nothing known), pCommon keeps it in its metadata"""
    reason = getattr(error, 'reason', None)
    if isinstance(reason, Exception):
        error = reason
    text = str(error)
    if isinstance(error, socket.gaierror):
        return _DNS
    if isinstance(error, socket.timeout) or 'timed out' in text:
        return _TIMEOUT
    if 'CERTIFICATE' in text:
        return _VERIFY
    if 'SSL' in type(error).__name__ or '[SSL' in text:
        return _SSL
    code = getattr(error, 'errno', None)
    if code in (errno.ECONNREFUSED, errno.EHOSTUNREACH, errno.ENETUNREACH):
        return _CONNECT
    if code in (errno.ECONNRESET, errno.EPIPE) or type(error).__name__ in ('IncompleteRead', 'RemoteDisconnected', 'BadStatusLine'):
        return _CUT
    return ''


def noteAnswer(url, params, sts, data, meta):
    """called by pCommon.getPage() after every request; does nothing outside of urlparser.getVideoLink()"""
    records = getattr(_running, 'records', None)
    if not records:
        return
    try:
        meta = dict(meta or {})
        meta.update(getattr(data, 'meta', None) or {})
        host = _hostName(meta.get('url') or url)
        if host in ('127.0.0.1', 'localhost'):
            return
        try:
            status = int(meta.get('status_code') or 0)
        except (TypeError, ValueError):
            status = 0
        text = data if hasattr(data, 'lower') else ''
        record = records[-1]
        record.pageCame = record.pageCame or 200 <= status < 300
        record.answers.append({'host': host, 'status': status, 'meta': meta, 'text': (meta.get('body_head') or text)[:MAX_TEXT],
                               'empty': sts and status == 200 and not data and 'max_data_size' not in params and params.get('return_data', True)})
        del record.answers[:-MAX_ANSWERS]
    except Exception:
        printExc()


def resolve(parser, url):
    """parser(url); without a link and without a message of the parser the reason is set as last host error"""
    records = getattr(_running, 'records', None)
    if records is None:
        records = _running.records = []
    before = GetIPTVPlayerLastHostError()  # and cleared: what is there afterwards comes from the parser
    record = _Record(url)
    records.append(record)
    links, failed = None, True
    try:
        links = parser(url)
        failed = False
        return links
    finally:
        records.pop()
        try:
            _finish(records, record, links, failed, before)
        except Exception:
            printExc()


def _finish(records, record, links, failed, before):
    own = GetIPTVPlayerLastHostError(False)
    if links or (own and own not in _generalMessages()) or _cancelled():
        # nothing to add, a message of the parser stays as it is
        if records:
            records[-1].pageCame = records[-1].pageCame or bool(links)
            records[-1].answers.append({} if links else {'message': own})
        if not own and before:
            SetIPTVPlayerLastHostError(before)
        return
    if not own and record.answers:
        # the general message of the parser that was asked last by this one
        own = record.answers[-1].get('own', '')
    message = _reason(record, failed)
    printDBG('hostererrors: no link, parser [%s], reason [%s]' % (own, message))
    if records:
        # called by another parser: the last word is that one's, it makes the message
        records[-1].answers.append({'message': message, 'own': own})
        SetIPTVPlayerLastHostError(before)
        return
    if own:
        # not when the reason is just as general (or missing)
        SetIPTVPlayerLastHostError(_bothMessages(own, message) if message and message not in _generalMessages() else HosterMessage(own))
        return
    if before and not (message and isinstance(before, HosterMessage)):
        SetIPTVPlayerLastHostError(before)
    elif message:
        SetIPTVPlayerLastHostError(HosterMessage(message))


def _cancelled():
    # the user left while the link was looked up; a thread without the marks of asynccall cannot be cancelled
    return hasattr(threading.current_thread(), '_iptvplayer_ext') and IsThreadTerminated()


def _hostName(url):
    try:
        host = urlparse(str(url)).netloc.split('@')[-1].split(':')[0].lower()
        return host[4:] if host.startswith('www.') else host
    except Exception:
        return ''


def _reason(record, failed):
    if not record.answers:
        return ''
    last = record.answers[-1]
    if last.get('message'):
        return last['message']
    jsonSeen = False
    for answer in reversed(record.answers):
        text = answer.get('text')
        if not text:
            continue
        head = text.lstrip()[:200]
        if head[:1] in ('{', '['):
            kind = '' if jsonSeen else apiState(text)
            jsonSeen = True
        elif head.startswith('#EXTM3U') or '<MPD' in head or head.startswith('<?xml'):
            if _DRM_RE.search(text):
                return _("Video with DRM protection.")
            kind = ''
        else:
            kind = pageState(text)
            if kind == UNAVAILABLE and answer['status'] in (404, 410):
                kind = ''  # the status says more
        if kind:
            return _messages(kind)
    if last:
        message = _requestReason(record, last)
        if message:
            return message
    # a crash of the parser has its own line in the message box
    return '' if failed else _("No stream available")


def _requestReason(record, answer):
    meta, status = answer['meta'], answer['status']
    curlError = meta.get('pycurl_error') or meta.get('curl_error')
    kind = meta.get('request_error') or (CURL_ERRORS.get(curlError[0], '') if curlError else '')
    if not kind and answer['empty']:
        kind = _EMPTY
    if kind:
        message = _messages(kind)
    elif status < 400:
        return ''
    elif status in (404, 410) and not record.pageCame:
        # nothing but this answer: the link itself is gone. A player page by title id never had the title
        if re.search(r'/(?:movie|tv)/', str(record.url)):
            return _("No streams are available for this title yet.")
        return _messages(REMOVED)
    elif status == 451:
        return _messages(REGION)
    else:
        found = detectProtection(status, meta, answer['text'], meta.get('url', '')) if status in (403, 429, 503) else None
        if found is not None and found.kind != KIND_BLOCK:
            message = _("The site's browser check could not be passed.")
        elif status == 429:
            message = _("Too many requests. Please try again later.")
        elif status == 503:
            message = _("The service is overloaded. Please try again later.")
        else:
            message = _("The server answers with an error (HTTP %s).") % status
    return '%s: %s' % (answer['host'], message) if answer['host'] and kind != _PROXY else message


def _normalize(text):
    if isinstance(text, bytes):
        text = text.decode('utf-8', 'ignore')
    text = unicodedata.normalize('NFD', text.lower().translate(_LETTERS))
    return u''.join(c for c in text if not unicodedata.combining(c))


_SENTENCES = [(kind, _normalize(sentence)) for kind, sentence in SENTENCES]


def _visibleText(page):
    page = re.sub(r'(?is)<!--.*?-->|<(script|style|noscript|template)\b.*?</\1\s*>', u'\n', page)
    page = re.sub(r'(?is)<(script|style)\b.*', u'\n', page)  # cut off within a script
    page = re.sub(r'(?is)<(\w+)\b[^>]*\bdisplay\s*:\s*none[^>]*>.*?</\1\s*>', u'\n', page)
    return unescape(re.sub(r'<[^>]*>', u'\n', page))


def _sentenceState(sentence):
    sentence = u' '.join(sentence.split())
    if len(sentence) < 8 or len(sentence) > 200 or _DOUBT_RE.search(sentence):
        return ''
    for kind, pattern in SENTENCE_RES:
        if pattern.search(sentence):
            return kind
    for kind, known in _SENTENCES:
        if sentence.startswith(known) and not sentence[len(known):len(known) + 1].isalnum():
            return kind
    return ''


def _textState(text):
    text = _normalize(text).replace(u'\u2013', u'-').replace(u'\u2014', u'-')
    for sentence in re.split(r'[\r\n|]+|\s-\s|[.!:]\s', text):
        kind = _sentenceState(sentence)
        if kind:
            return kind
    return ''


def pageState(page):
    """REMOVED, REGION ... when the visible text of a page says so in a whole sentence, else ''"""
    if isinstance(page, bytes):  # python 2
        page = page.decode('utf-8', 'ignore')
    if u'<' not in page and len(page) > 2000:
        return ''  # a script or data, not a page
    text = _visibleText(page)
    if text.strip().strip(u'.!').lower() == u'not found':
        return REMOVED
    return _textState(text)


def apiState(text):
    """the same for a JSON answer: only the fields that tell the state"""
    try:
        data = json_loads(text)
    except Exception:
        return ''
    if not isinstance(data, dict):
        return ''
    for group in [data] + [data[name] for name in API_GROUPS if isinstance(data.get(name), dict)]:
        for name in API_FIELDS:
            value = group.get(name)
            if not hasattr(value, 'lower'):
                continue
            kind = API_VALUES.get(u' '.join(re.split(r'[\s_-]+', _normalize(value).strip()))) or _textState(value.replace('_', ' '))
            if kind:
                return kind
    return ''
