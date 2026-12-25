# -*- coding: utf-8 -*-
LAST_MODIFIED = "25.12.2026"
# Coding: BY MOHAMED_OS
# Ported to the python3 framework (06.10.2026):
#   - TimStreams (tim-streams.com, mirror timst.top - NXDOMAIN since 28.10.2026): the JSON API
#     <domain>/api/channels | /api/live-upcoming | /api/replays
#   - live TV channels per genre (the API's genres, local paging), events (start time converted from
#     America/New_York to the box time, "Live" once started), replays (VOD, watched flag)
#   - grandemx.org players: the page evals an XOR-obfuscated script holding SIGNED_URL (HLS) or a
#     .../p/<token> url that answers the XOR-ed HLS url (28.10.2026); shoewiki.click players: the token in
#     <meta name="tk">, the ticket url fixed in the player bundle (28.11.2026) - all decoded here; segments
#     that are real PNGs with the MPEG-TS in their pixels go through a local playlist of decoded .ts (hlsdl 0.41+
#     decodes them itself, the local playlist then lists the remote segments); other stream
#     urls (voe.sx ... on replays) go through urlparser; VIP streams are marked
#   - favourites re-open from the API (stored streams as fallback), INFO with the site's event info
#   - removed: the unused AES-GCM SECRET_KEY / decrypt_url, the unused *.pages.dev worker url and the
#     dead api.vixnuvew.uk base (NXDOMAIN), the hard-coded genre table (the API sends its own)
import binascii
import calendar
import os
import re
import ssl
import struct
import threading
import time
import zlib
try:
    from urllib.request import Request, urlopen
    from urllib.parse import urljoin
except ImportError:
    from urllib2 import Request, urlopen
    from urlparse import urljoin

from Plugins.Extensions.IPTVPlayer.components.ihost import CBaseHostClass, CHostBase
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _, SetIPTVPlayerLastHostError
from Plugins.Extensions.IPTVPlayer.components.iptvconfigmenu import IsSidecarEnabled
from Plugins.Extensions.IPTVPlayer.libs.e2ijson import loads as json_loads
from Plugins.Extensions.IPTVPlayer.libs.urlmetahelper import buildSidecarFromItem, applySidecarToLinks, sidecarFromUrlMeta, decorateResolvedLinkItems
from Plugins.Extensions.IPTVPlayer.libs.urlparserhelper import getDirectM3U8Playlist, requireDownloaderForDisguisedHls
from Plugins.Extensions.IPTVPlayer.tools.iptvpaging import addPagingItems
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc, E2ColoR, GetTmpDir, StripColorCodes
from Plugins.Extensions.IPTVPlayer.tools.iptvtypes import strwithmeta
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedhelper import IPTVWatchedHelper
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedfoldermixin import GenericFolderWatchedScraperMixin, GenericFolderWatchedHostMixin


def GetConfigList():
    return []


def gettytul():
    return "https://tim-streams.com/"


MIRROR_URL = "https://timst.top/"
PAGE_SIZE = 100
# kind -> (API endpoint, list key)
API = {"channel": ("channels", "channels"), "event": ("live-upcoming", "events"), "replay": ("replays", "replays")}
ROW_CATEGORY = {"channel": "ts_channel", "event": "ts_event", "replay": "ts_replay"}
VIDEO_CATEGORIES = tuple(ROW_CATEGORY.values())
# ((array[i] ^ xor) - sub + 256) % 256 of the grandemx.org player script
DECODE_RE = re.compile(r"\(\(\s*(\w+)\s*\[\s*\w+\s*\]\s*\^\s*(\w+)\s*\)\s*-\s*(\w+)\s*\+\s*256\s*\)\s*%\s*256")
# shoewiki.click players: /js/bundle.js asks <meta name="tu"> or this base + <meta name="tk">
TICKET_URL = "https://tims-001.servehttp.com/p/"


def _domain(url):
    m = re.match(r"^https?://(?:www\.)?([^/:?#]+)", url or "")
    return m.group(1).lower() if m else ""


def _decodeSignedUrl(data, token):
    # .../p/<token> answers the HLS url XOR-ed: byte 0 = seed, then byte[i] ^ token[(i-1) % len] ^ ((seed + i - 1) & 255)
    data = bytearray(data or b"")
    if len(data) < 2 or not token:
        return ""
    seed = data[0]
    return "".join(chr(data[i] ^ ord(token[(i - 1) % len(token)]) ^ ((seed + i - 1) & 255)) for i in range(1, len(data))).strip()


def _addRows(row, prev):
    # PNG "Up" filter for a whole row at once: bytewise (row + prev) & 255 on big integers (no carry between bytes)
    size = len(row)
    if not size:
        return bytearray()
    a = int(binascii.hexlify(bytes(row)), 16)
    b = int(binascii.hexlify(bytes(prev)), 16)
    low = int("7f" * size, 16)
    total = ((a & low) + (b & low)) ^ ((a ^ b) & int("80" * size, 16))
    return bytearray(binascii.unhexlify("%0*x" % (2 * size, total)))


def pngPayload(data):
    # segments that are real PNGs with the MPEG-TS in their pixels (28.11.2026, tiktokcdn "...~tplv-tiktokx-origin.image"):
    # IDAT inflated, the filter of every row undone, alpha dropped; the pixel bytes start with "KWP1" + 4-byte length
    # (a "kwLn" chunk holds the length on other sites). None = no such PNG (plain TS, or TS behind a small image head)
    data = bytearray(data)
    if data[:8] != bytearray(b"\x89PNG\r\n\x1a\n"):
        return None
    pos, width, height, depth, colorType, interlace, kwln, idat = 8, 0, 0, 0, 0, 0, -1, []
    while pos + 12 <= len(data):
        length, chunk = struct.unpack(">I4s", bytes(data[pos:pos + 8]))
        body = data[pos + 8:pos + 8 + length]
        if chunk == b"IHDR":
            width, height, depth, colorType, _c, _f, interlace = struct.unpack(">IIBBBBB", bytes(body))
        elif chunk == b"kwLn" and length == 4:
            kwln = struct.unpack(">I", bytes(body))[0]
        elif chunk == b"IDAT":
            idat.append(bytes(body))
        elif chunk == b"IEND":
            if data[pos + 12:pos + 13] == bytearray(b"\x47"):
                return None  # the older format: MPEG-TS behind the image (hlsdl cuts the head off itself)
            break
        pos += 12 + length
    bpp = {0: 1, 2: 3, 4: 2, 6: 4}.get(colorType)
    if depth != 8 or interlace or not bpp or not idat:
        return None
    raw = bytearray(zlib.decompress(b"".join(idat)))
    stride = width * bpp
    rows = []
    prev = bytearray(stride)
    for y in range(height):
        start = y * (stride + 1)
        kind = raw[start]
        row = raw[start + 1:start + 1 + stride]
        if kind > 4:
            raise ValueError("bad PNG filter %d in row %d" % (kind, y))
        if kind == 2:
            row = _addRows(row, prev)
        elif kind:
            # Sub / Average / Paeth depend on the bytes just decoded: byte by byte
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                b = prev[i]
                if kind == 1:
                    p = a
                elif kind == 3:
                    p = (a + b) >> 1
                else:
                    c = prev[i - bpp] if i >= bpp else 0
                    pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                    p = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                row[i] = (row[i] + p) & 255
        rows.append(row)
        prev = row
    out = bytearray().join(rows)
    if colorType == 4:
        del out[1::2]
    elif colorType == 6:
        del out[3::4]
    if out[:4] == bytearray(b"KWP1"):
        size = struct.unpack(">I", bytes(out[4:8]))[0]
        return bytes(out[8:8 + size]) if size <= len(out) - 8 else None
    if 0 <= kwln <= len(out):
        return bytes(out[:kwln])
    return None


def _httpGet(url, headers, timeout):
    # urllib, not pCommon: runs in the feed thread too (pycurl fails in a plain thread); no CA check like pCommon
    # on the box (receivers lack CA certificates)
    ctx = ssl._create_unverified_context() if hasattr(ssl, "_create_unverified_context") else None  # NOSONAR
    request = Request(url, headers=headers)
    response = urlopen(request, timeout=timeout, context=ctx) if ctx else urlopen(request, timeout=timeout)
    return response.read()


def _text(data):
    return data.decode("utf-8", "replace") if isinstance(data, bytes) else data


def _metaContent(data, name):
    # content of <meta name="..." content="..."> (either attribute order)
    for tag in re.findall(r"<meta\b[^>]*>", data or "", re.I):
        if re.search(r"\bname\s*=\s*[\"']%s[\"']" % re.escape(name), tag, re.I):
            m = re.search(r"\bcontent\s*=\s*[\"']([^\"']*)[\"']", tag, re.I)
            return m.group(1).strip() if m else ""
    return ""


def _ticketPlaylist(videoUrl, mainUrl, userAgent):
    # a fresh media playlist url of a shoewiki.click player (the feed thread: urllib only); "" = none
    page = _text(_httpGet(videoUrl, {"User-Agent": userAgent, "Referer": mainUrl, "Accept": "text/html,*/*;q=0.8"}, 20))
    token = _metaContent(page, "tk")
    ticketUrl = _metaContent(page, "tu") or (TICKET_URL + token if re.match(r"^[0-9a-zA-Z]+$", token) else "")
    if not ticketUrl:
        return ""
    playerUrl = "https://%s/" % _domain(videoUrl)
    headers = {"User-Agent": userAgent, "Referer": playerUrl, "Origin": playerUrl[:-1]}
    url = _decodeSignedUrl(_httpGet(ticketUrl, headers, 20), ticketUrl.rsplit("/", 1)[-1])
    if not url.startswith("http"):
        return ""
    playlist = _text(_httpGet(url, headers, 20))
    # a master playlist: its variant with the highest bandwidth
    best, bandwidth = "", -1
    lines = playlist.splitlines()
    for idx, line in enumerate(lines):
        if line.startswith("#EXT-X-STREAM-INF") and idx + 1 < len(lines):
            m = re.search(r"BANDWIDTH=(\d+)", line)
            value = int(m.group(1)) if m else 0
            if value > bandwidth and lines[idx + 1].strip() and not lines[idx + 1].startswith("#"):
                best, bandwidth = urljoin(url, lines[idx + 1].strip()), value
    return best or url


def _hlsdlDecodesPixelPng():
    # hlsdl 0.41+ decodes the pixel PNG segments itself: the feed then lists the remote segments
    try:
        from Plugins.Extensions.IPTVPlayer.iptvdm.iptvdh import DMHelper
        return DMHelper.hlsdlDecodesPixelPng()
    except Exception:
        printExc()
        return False


class TimPixelFeed(object):
    # keeps a local copy of a live media playlist whose segments are pixel PNGs: polls the remote playlist, decodes
    # every new segment into a local .ts and lists those (hlsdl reads paths without "://" from disk). Ends on stop(),
    # when no process has the playlist open any more (/proc), or after MAX_LIFETIME. A playlist url that stops
    # answering (it expires after a few hours) is fetched anew through refresh(). remoteSegments (hlsdl 0.41+
    # decodes the PNGs itself): the remote segment urls are listed, nothing is downloaded or decoded here.
    FILE_PREFIX = "timstreams_feed_"
    TIMEOUT = 20
    SEG_TIMEOUT = 10
    START_SEGMENTS = 3     # the first local playlist starts this many segments before the live edge
    SEG_RETRIES = 2        # playlists a failed segment holds the local playlist back for
    SEG_KEEP = 2           # decoded segment files (1.5-2 MB each, /tmp is RAM) kept behind the current playlist
    FAIL_LIMIT = 3         # failed playlist requests in a row -> refresh() the playlist url
    GIVE_UP = 120          # seconds without a playlist -> end
    GRACE = 90             # time for the player selection / downloader start before the file must be in use
    CHECK_EVERY = 15
    IDLE_CHECKS = 2
    MAX_LIFETIME = 6 * 3600
    SEGMENT_EXTS = ("ts", "m4s", "mp4", "m4v", "m4a", "aac", "mp3", "vtt", "webvtt", "cmfv", "cmfa", "fmp4")

    _lock = threading.Lock()
    _active = []

    def __init__(self, url, path, headers, refresh=None, remoteSegments=False):
        self.url = url
        self.path = path
        self.headers = headers
        self.refresh = refresh
        self.remoteSegments = remoteSegments
        self.minSeq = None   # media sequence the local playlist starts at
        self.segFiles = {}   # media sequence -> decoded local .ts
        self.segFails = {}   # media sequence -> failed downloads
        self.prefetch = {}   # media sequence -> (thread, result box): the next segment loads while one is decoded
        self.pollEvery = 3.0
        self.stopEvent = threading.Event()
        self.worker = None
        self.failReason = ""  # why start() failed: "plain" (no pixel PNGs), "playlist", "segment"

    @classmethod
    def stopAll(cls):
        with cls._lock:
            feeds = list(cls._active)
            del cls._active[:]
        for feed in feeds:
            feed.stop()
        # playlists / segments of feeds that ended without cleaning up (box restart)
        tmpDir = GetTmpDir()
        try:
            names = [name for name in os.listdir(tmpDir) if name.startswith(cls.FILE_PREFIX)]
        except Exception:
            printExc()
            names = []
        for name in names:
            try:
                os.remove(os.path.join(tmpDir, name))
            except Exception as e:
                printDBG("TimPixelFeed cannot remove %s [%s]" % (name, e))

    def start(self):
        # synchronous part: the first playlist and its newest segments, then the rest in the background
        playlist = self._fetchPlaylist()
        if not playlist:
            self.failReason = "playlist"
            return False
        segments = self._segments(playlist)
        if not segments:
            self.failReason = "playlist"
            return False
        path = segments[-1][2].split("?", 1)[0].split("#", 1)[0].rsplit("/", 1)[-1]
        if "." in path and path.rsplit(".", 1)[-1].lower() in self.SEGMENT_EXTS:
            self.failReason = "plain"
            return False
        if self.remoteSegments:
            # hlsdl tells pixel PNGs, image heads and plain TS apart itself: only the playlist (ticket refresh) here
            self._writePlaylist(playlist)
            if not self.segFiles:
                self.failReason = "playlist"
                return False
            return self._startWorker()
        # the newest segment tells whether these are pixel PNGs (and is the first one the local playlist lists)
        try:
            t0 = time.time()
            data = _httpGet(segments[-1][2], self.headers, self.TIMEOUT)
            t1 = time.time()
            payload = pngPayload(data)
            printDBG("TimPixelFeed first segment: %d bytes in %.1f s, decoded in %.1f s" % (len(data), t1 - t0, time.time() - t1))
        except Exception as e:
            printDBG("TimPixelFeed first segment failed [%s]" % e)
            self.failReason = "segment"
            return False
        if payload is None:
            self.failReason = "plain"
            return False
        seq = segments[-1][0]
        try:
            with open("%s.%d.ts" % (self.path, seq), "wb") as f:
                f.write(payload)
            self.segFiles[seq] = "%s.%d.ts" % (self.path, seq)
        except Exception:
            printExc()
        self._writePlaylist(playlist)
        if not self.segFiles:
            self.failReason = "segment"
            return False
        return self._startWorker()

    def _startWorker(self):
        with self._lock:
            self._active.append(self)
        # a daemon thread, not AsyncMethod: only urllib and files in it (no pCommon/pycurl), and a running feed
        # must not hold up the enigma2 shutdown
        self.worker = threading.Thread(target=self._run, name="TimPixelFeed")
        self.worker.daemon = True
        self.worker.start()
        return True

    def stop(self):
        self.stopEvent.set()

    def _run(self):
        startedAt = lastCheck = lastPlaylist = time.time()
        idleChecks = failures = 0
        reason = "stopped"
        try:
            while not self.stopEvent.wait(self.pollEvery):
                now = time.time()
                if now - startedAt > self.MAX_LIFETIME:
                    reason = "max lifetime"
                    break
                if now - startedAt >= self.GRACE and now - lastCheck >= self.CHECK_EVERY:
                    lastCheck = now
                    if self._playlistInUse() is False:
                        idleChecks += 1
                        if idleChecks >= self.IDLE_CHECKS:
                            reason = "playlist not read any more"
                            break
                    else:
                        idleChecks = 0
                playlist = self._fetchPlaylist()
                if playlist:
                    failures = 0
                    lastPlaylist = time.time()
                    self._writePlaylist(playlist)
                    continue
                failures += 1
                if time.time() - lastPlaylist > self.GIVE_UP:
                    reason = "no playlist for %d s" % (time.time() - lastPlaylist)
                    break
                if failures >= self.FAIL_LIMIT and self.refresh:
                    try:
                        url = self.refresh()
                    except Exception:
                        printExc()
                        url = ""
                    printDBG("TimPixelFeed refreshed playlist url [%s]" % url)
                    if url:
                        self.url = url
                        failures = 0
        except Exception:
            printExc()
            reason = "exception"
        with self._lock:
            if self in self._active:
                self._active.remove(self)
        for path in [self.path, self.path + ".part"] + list(self.segFiles.values()):
            try:
                if os.path.isfile(path):
                    os.remove(path)
            except Exception:
                printExc()
        printDBG("TimPixelFeed [%s] ended: %s" % (os.path.basename(self.path), reason))

    def _playlistInUse(self):
        # True/False: a process (hlsdl, the shell around it) names the playlist in its command line; None: no /proc
        if not os.path.isdir("/proc"):
            return None
        name = os.path.basename(self.path).encode("utf-8")
        try:
            for pid in os.listdir("/proc"):
                if not pid.isdigit():
                    continue
                try:
                    with open("/proc/%s/cmdline" % pid, "rb") as f:
                        if name in f.read():
                            return True
                except Exception:
                    continue
        except Exception:
            printExc()
            return None
        return False

    def _fetchPlaylist(self):
        try:
            playlist = _text(_httpGet(self.url, self.headers, self.TIMEOUT))
        except Exception as e:
            printDBG("TimPixelFeed playlist failed [%s]" % e)
            return ""
        if "#EXTM3U" not in playlist or "#EXT-X-STREAM-INF" in playlist:
            printDBG("TimPixelFeed no media playlist [%s]" % playlist[:200])
            return ""
        duration = re.search(r"#EXT-X-TARGETDURATION:\s*(\d+)", playlist)
        if duration:
            self.pollEvery = min(max(int(duration.group(1)) / 2.0, 1.0), 6.0)
        return playlist

    def _segments(self, playlist):
        # [(media sequence, [tags], absolute url)] and the head tags in self.head
        lines = [line.strip() for line in _text(playlist).splitlines() if line.strip()]
        seq = 0
        for line in lines:
            if line.startswith("#EXT-X-MEDIA-SEQUENCE:"):
                try:
                    seq = int(line.split(":", 1)[1].strip())
                except ValueError:
                    pass
        self.head, segments, tags = [], [], []
        for line in lines:
            if line.startswith("#EXT-X-MEDIA-SEQUENCE:"):
                continue
            segTag = line.startswith(("#EXTINF", "#EXT-X-PROGRAM-DATE-TIME")) or line == "#EXT-X-DISCONTINUITY"
            if not segments and not tags and line.startswith("#") and not segTag:
                self.head.append(line)
            elif line.startswith("#"):
                tags.append(line)
            else:
                segments.append((seq, tags, urljoin(self.url, line)))
                seq += 1
                tags = []
        return segments

    def _fetchSegment(self, url, seq):
        # one segment decoded into a local .ts; None = failed (download, or not a pixel PNG). The image CDN sometimes
        # stalls (hlsdl: "Timeout was reached"): a short timeout and one more try right away
        if self.remoteSegments:
            return url
        payload = None
        for attempt in range(2):
            try:
                ahead = not attempt and seq in self.prefetch
                data, loadTime = self._takeDownload(url, seq) if not attempt else self._download(url)
                t1 = time.time()
                payload = pngPayload(data)
                # download/decode times tell a slow line from a slow box CPU (buffering reports); "ahead": loaded
                # while the segment before was decoded
                printDBG("TimPixelFeed segment %d: %d bytes in %.1f s%s, decoded in %.1f s" % (seq, len(data), loadTime, " ahead" if ahead else "", time.time() - t1))
                break
            except Exception as e:
                printDBG("TimPixelFeed segment %d try %d failed [%s]" % (seq, attempt + 1, e))
                if self.stopEvent.is_set():
                    break
        if payload is None:
            printDBG("TimPixelFeed segment %d not decoded" % seq)
            return None
        path = "%s.%d.ts" % (self.path, seq)
        try:
            with open(path, "wb") as f:
                f.write(payload)
        except Exception:
            printExc()
            return None
        return path

    def _download(self, url):
        # (data, seconds); raises on failure
        t0 = time.time()
        data = _httpGet(url, self.headers, self.SEG_TIMEOUT)
        return data, time.time() - t0

    def _prefetch(self, url, seq):
        # load a segment in the background while the one before is decoded: a feed that fell behind (slow line and
        # slow box CPU, 1080p/4K) then takes the longer of the two per segment, not their sum (box log 29.11.)
        if seq in self.prefetch:
            return
        box = {}

        def load():
            try:
                box["result"] = self._download(url)
            except Exception as e:
                box["error"] = e
        thread = threading.Thread(target=load, name="TimPixelFeedPrefetch")
        thread.daemon = True
        thread.start()
        self.prefetch[seq] = (thread, box)

    def _takeDownload(self, url, seq):
        item = self.prefetch.pop(seq, None)
        if item is None:
            return self._download(url)
        thread, box = item
        thread.join(self.SEG_TIMEOUT + 5)
        if "result" in box:
            return box["result"]
        raise box.get("error") or IOError("segment %d: the download ahead did not finish" % seq)

    def _localize(self, playlist):
        # the playlist with the decoded local segments, from minSeq on (no backlog fetched at the start)
        segments = self._segments(playlist)
        if not segments:
            return ""
        if self.minSeq is None:
            self.minSeq = max(segments[0][0], segments[-1][0] - self.START_SEGMENTS + 1)
        segments = [s for s in segments if s[0] >= self.minSeq] or segments[-1:]
        out = self.head + ["#EXT-X-MEDIA-SEQUENCE:%d" % segments[0][0]]
        listed = 0
        missing = [(num, url) for num, _segTags, url in segments if num not in self.segFiles]
        for num, segTags, url in segments:
            if num not in self.segFiles:
                if self.stopEvent.is_set():
                    break
                following = [item for item in missing if item[0] > num]
                if following and not self.remoteSegments:
                    self._prefetch(following[0][1], following[0][0])
                local = self._fetchSegment(url, num)
                if local is None:
                    # the local playlist ends at a failed segment (hlsdl must not get the PNG); the next playlists try it
                    # again, after SEG_RETRIES the local playlist goes on behind it (hlsdl follows the media sequence)
                    self.segFails[num] = self.segFails.get(num, 0) + 1
                    if self.segFails[num] <= self.SEG_RETRIES:
                        break
                    self.minSeq = num + 1
                    out = self.head + ["#EXT-X-MEDIA-SEQUENCE:%d" % self.minSeq]
                    listed = 0
                    continue
                self.segFiles[num] = local
            out.extend(segTags)
            out.append(self.segFiles[num])
            listed += 1
        for num in [n for n in self.segFails if n < segments[0][0]]:
            del self.segFails[num]
        for num in [n for n in self.prefetch if n < segments[0][0]]:
            del self.prefetch[num]  # slid out of the playlist (daemon thread, its data is dropped)
        for num in [n for n in self.segFiles if n < segments[0][0] - self.SEG_KEEP]:
            path = self.segFiles.pop(num)
            try:
                if os.path.isfile(path):
                    os.remove(path)
            except Exception:
                printExc()
        return "\n".join(out) + "\n" if listed else ""

    def _writePlaylist(self, playlist):
        playlist = self._localize(playlist)
        if not playlist:
            return
        # the reader must never see half a file: write next to it, then rename
        tmpPath = self.path + ".part"
        try:
            with open(tmpPath, "wb") as f:
                f.write(playlist.encode("utf-8"))
            try:
                os.rename(tmpPath, self.path)
            except OSError:
                # Windows (harness): rename does not replace
                if os.path.isfile(self.path):
                    os.remove(self.path)
                os.rename(tmpPath, self.path)
        except Exception:
            printExc()


def _nthSunday(year, month, nth):
    # day of the month of the nth Sunday (calendar: Monday = 0)
    first = (6 - calendar.weekday(year, month, 1)) % 7 + 1
    return first + 7 * (nth - 1)


def _etToTimestamp(value):
    # "2026-10-06T14:45" in America/New_York (EDT from the 2nd Sunday of March to the 1st Sunday of November) -> UTC timestamp
    m = re.match(r"^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d)", value or "")
    if not m:
        return 0
    year, month, day, hour, minute = [int(x) for x in m.groups()]
    dstStart = (3, _nthSunday(year, 3, 2), 2)
    dstEnd = (11, _nthSunday(year, 11, 1), 2)
    offset = 4 if dstStart <= (month, day, hour) < dstEnd else 5
    return calendar.timegm((year, month, day, hour, minute, 0)) + offset * 3600


class TimStreams(GenericFolderWatchedScraperMixin, CBaseHostClass):

    FAV_FIELDS = ("name", "category", "type", "url", "title", "icon", "desc", "kind", "slug", "streams", "live")

    def __init__(self):
        CBaseHostClass.__init__(self, {"history": "timstreams", "cookie": "timstreams.cookie"})
        self.MAIN_URL = gettytul()
        self.HEADER = self.cm.getDefaultHeader(browser="chrome")
        self.defaultParams = {"header": self.HEADER, "use_cookie": True, "load_cookie": True, "save_cookie": True, "cookiefile": self.COOKIE_FILE}
        self.apiCache = {}
        self.watchedHelper = IPTVWatchedHelper("timstreams")
        self.wfInitFolderCache()

    ###################################################
    # helpers
    ###################################################
    def _getApi(self, kind):
        # {"channels"|"events"|"replays": [...], "genres": [...]} of the current domain, else of the mirror
        if kind in self.apiCache:
            return self.apiCache[kind]
        endpoint = API[kind][0]
        params = dict(self.defaultParams)
        params["header"] = dict(self.HEADER, Accept="application/json", Referer=self.MAIN_URL)
        for domain in [self.MAIN_URL] + [d for d in (gettytul(), MIRROR_URL) if d != self.MAIN_URL]:
            sts, data = self.cm.getPage(domain + "api/" + endpoint, params)
            if not sts:
                continue
            try:
                data = json_loads(data)
            except Exception:
                printExc()
                continue
            if isinstance(data, dict) and isinstance(data.get(API[kind][1]), list):
                if domain != self.MAIN_URL:
                    printDBG("TimStreams: switching to %s" % domain)
                    self.MAIN_URL = domain
                self.apiCache[kind] = data
                return data
        return {}

    @staticmethod
    def _genres(data):
        # {id: name} incl. sub categories
        genres = {}
        for genre in data.get("genres") or []:
            if isinstance(genre, dict):
                genres[genre.get("id")] = genre.get("name", "")
                for sub in genre.get("sub_categories") or []:
                    if isinstance(sub, dict):
                        genres[("sub", sub.get("id"))] = sub.get("name", "")
        return genres

    @staticmethod
    def _localTime(timestamp, fmt="%d.%m. %H:%M"):
        return time.strftime(fmt, time.localtime(timestamp)) if timestamp else ""

    def _icon(self, url):
        url = (url or "").replace("&amp;", "&").strip()
        if not url.startswith("http"):
            return ""
        return strwithmeta(url, {"User-Agent": self.HEADER.get("User-Agent")})

    def _streams(self, entry):
        return [{"name": s.get("name") or "%s %d" % (_("Server"), idx + 1), "url": s.get("url", ""), "vip": bool(s.get("vip"))}
                for idx, s in enumerate(s for s in entry.get("streams") or [] if isinstance(s, dict) and s.get("url"))]

    def _info(self, kind, entry, genres):
        # [(INFO key, label, value)] of an API entry for desc / INFO
        rows = [("genre", _("Genre"), genres.get(entry.get("genre"), ""))]
        if entry.get("sub_genre"):
            rows.append(("category", _("Category"), genres.get(("sub", entry.get("sub_genre")), "")))
        if kind == "event":
            rows.append(("broadcast", _("Start"), self._localTime(_etToTimestamp(entry.get("time")), "%d.%m.%Y %H:%M")))
        elif kind == "replay":
            rows.append(("released", _("Date"), entry.get("date", "")))
        if entry.get("flag"):
            rows.append(("country", _("Country"), entry["flag"].upper()))
        rows.append(("source", _("Server"), ", ".join(s["name"] + (" (VIP)" if s["vip"] else "") for s in self._streams(entry))))
        return [row for row in rows if row[2]]

    def _row(self, kind, entry, genres):
        slug = entry.get("url", "")
        name = (entry.get("name") or "").strip()
        if not slug or not name:
            return None
        title = name
        if kind == "event":
            start = _etToTimestamp(entry.get("time"))
            title = "%s - %s" % (_("Live") if start <= time.time() else self._localTime(start), name) if start else name
        desc = " | ".join(["%s%s:%s %s" % (E2ColoR("yellow"), label, E2ColoR("white"), value) for _key, label, value in self._info(kind, entry, genres)])
        row = {"name": "category", "category": ROW_CATEGORY[kind], "good_for_fav": True, "title": title, "kind": kind, "slug": slug,
               "url": "%swatch/%s" % (self.MAIN_URL, slug), "icon": self._icon(entry.get("logo")), "desc": desc,
               "streams": self._streams(entry)}
        if kind != "replay":
            row["live"] = True
        return row

    def _findEntry(self, cItem):
        kind = cItem.get("kind", "")
        if kind not in API:
            return {}, {}
        data = self._getApi(kind)
        for entry in data.get(API[kind][1], []):
            if isinstance(entry, dict) and entry.get("url") == cItem.get("slug"):
                return entry, self._genres(data)
        return {}, self._genres(data)

    def getFavouriteData(self, cItem):
        if cItem.get("category") in VIDEO_CATEGORIES:
            return self.getFavouriteFieldsData(cItem)
        return CBaseHostClass.getFavouriteData(self, cItem)

    ###################################################
    # watched flag (replays only - channels and events are live)
    ###################################################
    def _getWatchedKeyForItem(self, cItem):
        if isinstance(cItem, dict) and cItem.get("category") == "ts_replay" and cItem.get("slug"):
            return "video:replay/%s" % cItem["slug"]
        return ""

    ###################################################
    # lists
    ###################################################
    def listMainMenu(self, cItem):
        self.listsTab([{"category": "ts_genres", "title": _("Channels"), "kind": "channel"},
                       {"category": "ts_list", "title": _("Events"), "kind": "event"},
                       {"category": "ts_list", "title": _("Replay"), "kind": "replay"}], cItem)

    def listGenres(self, cItem):
        data = self._getApi("channel")
        channels = [c for c in data.get("channels", []) if isinstance(c, dict)]
        genres = self._genres(data)
        self.addDir({"name": "category", "category": "ts_list", "title": "%s (%d)" % (_("All"), len(channels)), "kind": "channel", "genre": "", "good_for_fav": True})
        for genreId, genreName in genres.items():
            if isinstance(genreId, tuple):
                continue
            count = len([c for c in channels if c.get("genre") == genreId])
            if count:
                self.addDir({"name": "category", "category": "ts_list", "title": "%s (%d)" % (genreName, count), "kind": "channel", "genre": genreId, "good_for_fav": True})

    def listItems(self, cItem):
        kind = cItem.get("kind", "")
        page = cItem.get("page", 1)
        data = self._getApi(kind)
        genres = self._genres(data)
        entries = [e for e in data.get(API[kind][1], []) if isinstance(e, dict)]
        if kind == "channel" and cItem.get("genre", "") != "":
            entries = [e for e in entries if e.get("genre") == cItem["genre"]]
        if kind == "event":
            entries.sort(key=lambda e: e.get("time") or "")
        rows = [r for r in (self._row(kind, e, genres) for e in entries) if r]
        lastPage = max(1, (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE)
        for row in rows[(page - 1) * PAGE_SIZE: page * PAGE_SIZE]:
            self.addVideo(row)
        addPagingItems(self, dict(cItem), page, page < lastPage, lastPage)

    ###################################################
    # links
    ###################################################
    def getLinksForVideo(self, cItem):
        printDBG("TimStreams.getLinksForVideo [%s]" % cItem.get("slug", ""))
        entry = self._findEntry(cItem)[0]
        streams = self._streams(entry) if entry else cItem.get("streams", [])
        urltab = []
        for stream in streams:
            name = "%s (VIP)" % stream["name"] if stream.get("vip") else stream["name"]
            urltab.append({"name": "%s - %s" % (name, _domain(stream["url"])), "url": strwithmeta(stream["url"], {"Referer": self.MAIN_URL}), "need_resolve": 1})
        if not urltab:
            SetIPTVPlayerLastHostError(_("No stream available"))
            return []
        return applySidecarToLinks(urltab, buildSidecarFromItem(cItem, IsSidecarEnabled(), ""))

    def _decodePlayer(self, data):
        # (function(){var _a=[49,39,...],_b=71,_c=214,_s="",_i;for(...){_s+=String.fromCharCode(((_a[_i]^_b)-_c+256)%256);}window["ev"+"al"](_s);})()
        # names and numbers change on every request: the formula names the array and the two constants
        # (variables declared anywhere in the page, or literal numbers)
        formula = DECODE_RE.search(data)
        if not formula:
            return ""
        values = [self.cm.ph.getSearchGroups(data, r"\b%s\s*=\s*\[([\d,\s]+)\]" % re.escape(formula.group(1)))[0]]
        for token in formula.group(2, 3):
            values.append(token if token.isdigit() else self.cm.ph.getSearchGroups(data, r"\b%s\s*=\s*(\d+)\b" % re.escape(token))[0])
        if not all(values):
            return ""
        xorC, subC = int(values[1]), int(values[2])
        return "".join(chr(((int(v) ^ xorC) - subC) % 256) for v in values[0].split(",") if v.strip())

    def _getBytes(self, url, playerUrl):
        # binary answer: getPage hands back text (pycurl decodes it as UTF-8), the file keeps the bytes
        params = dict(self.defaultParams)
        params["header"] = dict(self.HEADER, Referer=playerUrl, Origin=playerUrl[:-1])
        tmpFile = GetTmpDir("timstreams_token.bin")
        try:
            if self.cm.saveWebFile(tmpFile, url, params).get("sts"):
                with open(tmpFile, "rb") as f:
                    return f.read()
        except Exception:
            printExc()
        finally:
            if os.path.isfile(tmpFile):
                os.remove(tmpFile)
        return b""

    def _resolvePlayer(self, videoUrl):
        params = dict(self.defaultParams)
        params["header"] = dict(self.HEADER, Referer=self.MAIN_URL)
        sts, data = self.cm.getPage(videoUrl, params)
        if not sts:
            # 29.11.: a removed player answers 404 "Link not found" (Sky Sport 6 NZ)
            SetIPTVPlayerLastHostError(_("No stream available"))
            return []
        playerUrl = "https://%s/" % _domain(self.cm.meta.get("url", "") or str(videoUrl))
        meta = {"iptv_proto": "m3u8", "iptv_livestream": True, "User-Agent": self.HEADER.get("User-Agent"), "Referer": playerUrl, "Origin": playerUrl[:-1]}
        script = self._decodePlayer(data)
        hlsUrl = self.cm.ph.getSearchGroups(script, r"SIGNED_URL\s*=\s*[\"']([^\"']+)[\"']")[0]
        # fix 281026: the script holds a .../p/<token> url instead, its answer is the XOR-ed HLS url
        tokenUrl = "" if hlsUrl else self.cm.ph.getSearchGroups(script, r"[\"'](https?://[^\"']+/p/[^\"'/?#]+)[\"']")[0]
        if not hlsUrl and not tokenUrl:
            # fix 281126: shoewiki.click players have no script, the bundle builds the ticket url from the meta tags
            tokenUrl = _metaContent(data, "tu")
            token = _metaContent(data, "tk")
            if not tokenUrl and re.match(r"^[0-9a-zA-Z]+$", token):
                tokenUrl = TICKET_URL + token
        if tokenUrl:
            hlsUrl = _decodeSignedUrl(self._getBytes(tokenUrl, playerUrl), tokenUrl.rsplit("/", 1)[-1])
            printDBG("TimStreams._resolvePlayer [%s]" % hlsUrl)
        hlsUrl = hlsUrl or self.cm.ph.getSearchGroups(data, r"data-signed-url=[\"']([^\"']+)[\"']")[0]
        if not self.cm.isValidUrl(hlsUrl):
            return None  # not this player
        links = getDirectM3U8Playlist(strwithmeta(hlsUrl, meta), checkExt=False, checkContent=True, sortWithMaxBitrate=99999999)
        if not links:
            # the site lists the channel, its stream server answers 502 "Upstream error" (29.11.: some Sky channels)
            SetIPTVPlayerLastHostError(_("The live stream is not available at the moment."))
            return []
        # fix 281126: segments that are real PNGs with the MPEG-TS in their pixels (box log 28.11.: hlsdl cut them at a
        # random 0x47, the player stopped after seconds) - a local playlist of the decoded segments
        pixel = self._pixelFeedLinks(links, videoUrl, meta)
        if pixel is not None:
            return pixel
        # fix 071026: the segments are WEBP images with the MPEG-TS data behind (box log 07.10. #4, no player opened
        # them) - the check sends such streams to the curl-impersonate helper, which cuts the image header off
        return requireDownloaderForDisguisedHls(links)

    def _pixelFeedLinks(self, links, videoUrl, meta):
        # [link to the local playlist], [] = such a stream that failed, None = no pixel PNG segments
        if not links:
            return None
        url = links[0]["url"]
        headers = {"User-Agent": meta["User-Agent"], "Referer": meta["Referer"], "Origin": meta["Origin"]}
        TimPixelFeed.stopAll()
        # a new file name per start: a stopped feed deletes its own files when its thread ends
        path = GetTmpDir("%s%x.m3u8" % (TimPixelFeed.FILE_PREFIX, int(time.time() * 1000)))
        mainUrl, userAgent = self.MAIN_URL, meta["User-Agent"]
        remote = _hlsdlDecodesPixelPng()
        feed = TimPixelFeed(str(url), path, headers, lambda: _ticketPlaylist(str(videoUrl), mainUrl, userAgent), remote)
        started = feed.start()
        printDBG("TimStreams._pixelFeedLinks [%s] started[%s] reason[%s] hlsdl decodes[%s]" % (url, started, feed.failReason, remote))
        if started:
            # hlsdl reads paths without "://" from disk: the local playlist and the decoded segments (or the remote
            # ones, fetched with the player's Referer / Origin)
            localMeta = {"User-Agent": userAgent, "Referer": meta["Referer"], "Origin": meta["Origin"], "iptv_proto": "m3u8",
                         "iptv_buffering": "required", "iptv_livestream": True}
            return [{"name": "TimStreams", "url": strwithmeta(path, localMeta)}]
        if feed.failReason == "plain":
            return None
        if feed.failReason == "playlist":
            return None  # requireDownloaderForDisguisedHls / the player report it as before
        SetIPTVPlayerLastHostError(_("The live stream is not available at the moment."))
        return []

    def getVideoLinks(self, videoUrl):
        printDBG("TimStreams.getVideoLinks [%s]" % videoUrl)
        if not self.cm.isValidUrl(videoUrl):
            return []
        sidecar = sidecarFromUrlMeta(videoUrl, IsSidecarEnabled())
        if self.up.checkHostSupport(videoUrl) == 1:
            return decorateResolvedLinkItems(self.up.getVideoLinkExt(videoUrl), sidecar)
        links = self._resolvePlayer(videoUrl)
        if links is None:
            # an unknown player page: let urlparser try its generic way
            links = self.up.getVideoLinkExt(videoUrl)
            if not links:
                SetIPTVPlayerLastHostError(_("No stream available"))
        if not links:
            return []  # _resolvePlayer set its own message
        return decorateResolvedLinkItems(links, sidecar)

    ###################################################
    # INFO
    ###################################################
    def getArticleContent(self, cItem):
        entry, genres = self._findEntry(cItem)
        info = {}
        if entry:
            rows = self._info(cItem.get("kind", ""), entry, genres)
            for key, _label, value in rows:
                info[key] = value
            if entry.get("viewers") is not None:
                info["views"] = str(entry["viewers"])
            text = "[/br]".join([entry.get("name", "")] + ["%s: %s" % (label, value) for _key, label, value in rows])
        else:
            text = StripColorCodes(cItem.get("desc", "")).replace(" | ", "[/br]")
        icon = cItem.get("icon", "")
        return [{"title": cItem.get("title", ""), "text": text, "images": [{"title": "", "url": icon}] if icon else [], "other_info": info}]

    ###################################################
    # service
    ###################################################
    def handleService(self, index, refresh=0, searchPattern="", searchType=""):
        CBaseHostClass.handleService(self, index, refresh, searchPattern, searchType)
        name = self.currItem.get("name", "")
        category = self.currItem.get("category", "")
        printDBG("TimStreams.handleService name[%s] category[%s]" % (name, category))
        self.currList = []
        if refresh or name is None:
            self.apiCache = {}  # live data: fresh on every refresh / new start
        if name is None:
            self.listMainMenu({"name": "category"})
        elif category == "ts_genres":
            self.listGenres(self.currItem)
        elif category == "ts_list":
            self.listItems(self.currItem)
        else:
            printExc()
        CBaseHostClass.endHandleService(self, index, refresh)


class IPTVHost(GenericFolderWatchedHostMixin, CHostBase):

    def __init__(self):
        CHostBase.__init__(self, TimStreams(), True, [])
        self.cachedRet = None
        self.refreshAfterWatchedFlagChange = False
        self.watchedHelper = IPTVWatchedHelper("timstreams")

    def withArticleContent(self, cItem):
        return cItem.get("category", "") in VIDEO_CATEGORIES
