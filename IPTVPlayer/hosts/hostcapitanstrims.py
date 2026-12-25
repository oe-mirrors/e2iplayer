# -*- coding: utf-8 -*-
LAST_MODIFIED = "25.12.2026"
# capitanstrims.st: live sport (Flashscore match list, channels per match). The player builds its HLS playlist
#   from a WebSocket feed: a background client keeps writing it to a local m3u8 that hlsdl reads, with the
#   segments decoded out of their PNG pixels (16.11.2026) into local .ts files - or, with hlsdl 0.41+ (decodes
#   them itself), the remote segments (29.11.2026).
###################################################
# LOCAL import
###################################################
from Plugins.Extensions.IPTVPlayer.components.ihost import CBaseHostClass, CHostBase
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _, SetIPTVPlayerLastHostError
from Plugins.Extensions.IPTVPlayer.libs.e2ijson import loads as json_loads
from Plugins.Extensions.IPTVPlayer.libs.urlparserhelper import getDirectM3U8Playlist, requireDownloaderForDisguisedHls
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc, GetTmpDir
from Plugins.Extensions.IPTVPlayer.tools.iptvtypes import strwithmeta
from Plugins.Extensions.IPTVPlayer.p2p3.manipulateStrings import ensure_str
###################################################
# FOREIGN import
###################################################
import base64
import json
import os
import re
import socket
import ssl
import struct
import threading
import time
import zlib
try:
    from urllib.request import Request, urlopen
except ImportError:
    from urllib2 import Request, urlopen
###################################################


def GetConfigList():
    return []


def gettytul():
    return "https://capitanstrims.st/"


def _hlsdlDecodesPixelPng():
    # hlsdl 0.41+ decodes the pixel PNG segments itself: the feed then lists the remote segments
    try:
        from Plugins.Extensions.IPTVPlayer.iptvdm.iptvdh import DMHelper
        return DMHelper.hlsdlDecodesPixelPng()
    except Exception:
        printExc()
        return False


def pngPayload(data):
    # since 11.2026 the segments are real PNGs whose pixels are the MPEG-TS (hls.st sw.js decodePixelPng): IDAT
    # inflated, filter byte per row undone, alpha dropped, cut to the length of the "kwLn" chunk. None = no such PNG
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
            # the older format: a small image head in front of plain TS (hlsdl cuts it off itself)
            if data[pos + 12:pos + 13] == bytearray(b"\x47"):
                return None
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
        if kind:
            # Sub / Up / Average / Paeth (the site sends filter 0 only, plain slices)
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                if kind == 1:
                    p = a
                elif kind == 2:
                    p = b
                elif kind == 3:
                    p = (a + b) >> 1
                else:
                    pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                    p = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                row[i] = (row[i] + p) & 255
        rows.append(row)
        prev = row
    out = bytearray().join(rows)
    # drop the alpha byte of every pixel
    if colorType == 4:
        del out[1::2]
    elif colorType == 6:
        del out[3::4]
    if 0 <= kwln <= len(out):
        return bytes(out[:kwln])
    return bytes(out).rstrip(b"\x00\xff")


class CapitanPlaylistFeed(object):
    # WebSocket client for the live playlist of one channel token: wss://l2.strims24.st/ws sends a complete
    # media playlist about every 5 s after {"subscribe": token, "ref": <site url>}; it is written to a local
    # file the downloader re-reads. Ends on stop(), when no process has the file open any more (/proc), or after
    # MAX_LIFETIME.
    WS_HOST = "l2.strims24.st"
    WS_PATH = "/ws"
    ORIGIN = "https://hls.st"
    FILE_PREFIX = "capitanstrims_"
    SOCKET_TIMEOUT = 5
    FIRST_TIMEOUT = 8      # the first playlist comes right after the subscription
    # Cloudflare in front of the WebSocket host (l1 on 2026-10-25) answers most handshakes with 502 Bad Gateway or not at all, independent of the
    # token (the handshake comes before the subscription; 2026-10-25 about 1 in 7 got through). The site's
    # player reconnects every 2 s without limit, so keep trying for a while instead of a fixed number of tries.
    FIRST_BUDGET = 60      # seconds for the first playlist
    SILENT_LIMIT = 2       # subscriptions answered by no playlist at all = channel without picture -> give up
    RETRY_PAUSE = 1
    RECONNECT_BUDGET = 120  # a running feed gives up after this long without a playlist
    FRAME_TIMEOUT = 30     # no playlist for this long -> reconnect
    GRACE = 90             # time for the player selection / downloader start before the file must be in use
    CHECK_EVERY = 15
    IDLE_CHECKS = 2
    MAX_LIFETIME = 5 * 3600
    MAX_FRAME = 4 * 1024 * 1024  # a media playlist is a few KB
    START_SEGMENTS = 3     # the first local playlist starts this many segments before the live edge
    SEG_TIMEOUT = 20
    SEG_RETRIES = 2        # playlists a failed segment holds the local playlist back for
    SEG_KEEP = 2           # decoded segment files (2.5-4 MB each, /tmp is RAM) kept behind the current playlist

    _lock = threading.Lock()
    _active = []

    def __init__(self, token, path, userAgent, remoteSegments=False):
        self.token = token
        self.path = path
        self.userAgent = userAgent
        self.remoteSegments = remoteSegments  # hlsdl 0.41+ decodes the PNGs: list the remote segments as they are
        self.minSeq = None   # media sequence the local playlist starts at
        self.segFiles = {}   # media sequence -> decoded local .ts (or the remote url when it is no pixel PNG)
        self.segFails = {}   # media sequence -> failed downloads
        self.prefetch = {}   # media sequence -> (thread, result box): the next segment loads while one is decoded
        self.sock = None
        self.buf = bytearray()
        self.fragments = bytearray()
        self.stopEvent = threading.Event()
        self.worker = None
        self.failReason = ""  # why start() failed: "busy" (handshakes refused / unanswered) or "silent"

    ###################################################
    # public
    ###################################################
    @classmethod
    def stopUnused(cls):
        # a feed a recording still reads goes on; a stopped one removes its own files when its thread ends
        with cls._lock:
            feeds = list(cls._active)
        feeds = [feed for feed in feeds if not feed._playlistInUse()]
        with cls._lock:
            cls._active[:] = [feed for feed in cls._active if feed not in feeds]
        for feed in feeds:
            feed.stop()
        cls.removeStaleFiles()

    @classmethod
    def removeStaleFiles(cls):
        # playlists of feeds that ended without cleaning up (box restart)
        try:
            tmpDir = GetTmpDir()
            with cls._lock:
                inUse = tuple(os.path.basename(feed.path) for feed in cls._active)
            for name in os.listdir(tmpDir):
                # "<playlist>" itself, "<playlist>.part" and the decoded segments "<playlist>.<n>.ts"
                if name.startswith(cls.FILE_PREFIX) and not name.startswith(inUse):
                    os.remove(os.path.join(tmpDir, name))
        except Exception:
            printExc()

    def start(self):
        # synchronous part: connect, subscribe and wait for the first playlist, then the rest in the background
        playlist = ""
        startedAt = time.time()
        deadline = startedAt + self.FIRST_BUDGET
        attempt = 0
        silent = 0
        while True:
            attempt += 1
            connected = False
            try:
                self._connect()
                connected = True
                playlist = self._readPlaylist(self.FIRST_TIMEOUT)
                if not playlist:
                    silent += 1
                    printDBG("CapitanPlaylistFeed [%s] attempt %d: subscribed, but no playlist within %d s" % (self.token, attempt, self.FIRST_TIMEOUT))
            except Exception as e:
                if connected:
                    silent += 1
                printDBG("CapitanPlaylistFeed [%s] attempt %d failed [%s]" % (self.token, attempt, e))
            if playlist:
                break
            self._close()
            if silent >= self.SILENT_LIMIT:
                self.failReason = "silent"
                break
            if self.stopEvent.is_set() or time.time() + self.RETRY_PAUSE >= deadline:
                self.failReason = "busy"
                break
            time.sleep(self.RETRY_PAUSE)
        if not playlist:
            printDBG("CapitanPlaylistFeed [%s] no playlist after %d attempts / %d s (%s)" % (self.token, attempt, time.time() - startedAt, self.failReason))
            return False
        printDBG("CapitanPlaylistFeed [%s] first playlist on attempt %d after %d s" % (self.token, attempt, time.time() - startedAt))
        self._writePlaylist(playlist)
        with self._lock:
            self._active.append(self)
        # a daemon thread, not AsyncMethod: only sockets and files in it (no pCommon/pycurl), and a running feed
        # must not hold up the enigma2 shutdown
        self.worker = threading.Thread(target=self._run, name="CapitanPlaylistFeed")
        self.worker.daemon = True
        self.worker.start()
        return True

    def stop(self):
        self.stopEvent.set()

    ###################################################
    # background loop
    ###################################################
    def _run(self):
        startedAt = time.time()
        lastCheck = startedAt
        lastFrame = startedAt
        lastPlaylist = startedAt
        idleChecks = 0
        failures = 0
        reason = "stopped"
        try:
            while not self.stopEvent.is_set():
                now = time.time()
                if now - startedAt > self.MAX_LIFETIME:
                    reason = "max lifetime"
                    break
                if now - startedAt >= self.GRACE and now - lastCheck >= self.CHECK_EVERY:
                    lastCheck = now
                    inUse = self._playlistInUse()
                    if inUse is False:
                        idleChecks += 1
                        if idleChecks >= self.IDLE_CHECKS:
                            reason = "playlist not read any more"
                            break
                    else:
                        idleChecks = 0
                if self.sock is None:
                    if failures and time.time() - lastPlaylist > self.RECONNECT_BUDGET:
                        reason = "no playlist for %d s (%d failed connections)" % (time.time() - lastPlaylist, failures)
                        break
                    if failures and self.stopEvent.wait(2):
                        break
                    try:
                        self._connect()
                        lastFrame = time.time()
                    except Exception as e:
                        printDBG("CapitanPlaylistFeed reconnect failed [%s]" % e)
                        self._close()
                        failures += 1
                        continue
                try:
                    playlist = self._readPlaylist(self.SOCKET_TIMEOUT)
                except Exception as e:
                    printDBG("CapitanPlaylistFeed connection lost [%s]" % e)
                    self._close()
                    failures += 1
                    continue
                if playlist:
                    lastFrame = lastPlaylist = time.time()
                    failures = 0
                    self._writePlaylist(playlist)
                elif time.time() - lastFrame > self.FRAME_TIMEOUT:
                    printDBG("CapitanPlaylistFeed no playlist for %d s -> reconnect" % self.FRAME_TIMEOUT)
                    self._close()
                    failures += 1
        except Exception:
            printExc()
            reason = "exception"
        self._close()
        with self._lock:
            if self in self._active:
                self._active.remove(self)
        for path in [self.path, self.path + ".part"] + list(self.segFiles.values()):
            try:
                if os.path.isfile(path):
                    os.remove(path)
            except Exception:
                printExc()
        printDBG("CapitanPlaylistFeed [%s] ended: %s" % (self.token, reason))

    def _playlistInUse(self):
        # True/False: a process (hlsdl, ffmpeg, the shell around them) names the playlist in its command line;
        # None: no /proc (not Linux) - then only stop() and MAX_LIFETIME end the feed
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

    def _fetchSegment(self, url, seq):
        # one segment: a pixel PNG is decoded into a local .ts (hlsdl reads paths without "://" from disk),
        # anything else stays remote (hlsdl cuts an image head in front of plain TS itself); None = failed, retry
        if self.remoteSegments:
            return url
        try:
            ahead = seq in self.prefetch
            data, loadTime = self._takeDownload(url, seq)
            t1 = time.time()
            payload = pngPayload(data)
            # download/decode times tell a slow line from a slow box CPU (buffering reports)
            printDBG("CapitanPlaylistFeed segment %d: %d bytes in %.1f s%s, decoded in %.1f s" % (seq, len(data), loadTime, " ahead" if ahead else "", time.time() - t1))
        except Exception as e:
            printDBG("CapitanPlaylistFeed segment %d failed [%s]" % (seq, e))
            return None
        if payload is None:
            return url
        path = "%s.%d.ts" % (self.path, seq)
        try:
            with open(path, "wb") as f:
                f.write(payload)
        except Exception:
            printExc()
            return url
        return path

    def _download(self, url):
        # (data, seconds); raises on failure
        t0 = time.time()
        ctx = ssl._create_unverified_context()  # NOSONAR - like pCommon on the box: receivers lack CA certificates
        data = urlopen(Request(url, headers={"User-Agent": self.userAgent, "Accept": "*/*"}), timeout=self.SEG_TIMEOUT, context=ctx).read()
        return data, time.time() - t0

    def _prefetch(self, url, seq):
        # load a segment in the background while the one before is decoded: a feed that fell behind (slow line and
        # slow box CPU) then takes the longer of the two per segment, not their sum
        if seq in self.prefetch:
            return
        box = {}

        def load():
            try:
                box["result"] = self._download(url)
            except Exception as e:
                box["error"] = e
        thread = threading.Thread(target=load, name="CapitanPlaylistFeedPrefetch")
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
        lines = ensure_str(playlist).splitlines()
        seq = 0
        for line in lines:
            if line.startswith("#EXT-X-MEDIA-SEQUENCE:"):
                try:
                    seq = int(line.split(":", 1)[1].strip())
                except ValueError:
                    pass
        head, segments, tags = [], [], []
        for line in lines:
            line = line.strip()
            if not line:
                continue
            if line.startswith("#EXT-X-MEDIA-SEQUENCE:"):
                continue
            segTag = line.startswith(("#EXTINF", "#EXT-X-PROGRAM-DATE-TIME")) or line == "#EXT-X-DISCONTINUITY"
            if not segments and not tags and line.startswith("#") and not segTag:
                head.append(line)
            elif line.startswith("#"):
                tags.append(line)
            else:
                segments.append((seq, tags, line))
                seq += 1
                tags = []
        if not segments:
            return playlist
        if self.minSeq is None:
            self.minSeq = max(segments[0][0], segments[-1][0] - self.START_SEGMENTS + 1)
        segments = [s for s in segments if s[0] >= self.minSeq] or segments[-1:]
        out = head + ["#EXT-X-MEDIA-SEQUENCE:%d" % segments[0][0]]
        listed = 0
        missing = [(num, url) for num, _segTags, url in segments if num not in self.segFiles]
        for num, segTags, url in segments:
            if num not in self.segFiles:
                following = [item for item in missing if item[0] > num]
                if following and not self.remoteSegments:
                    self._prefetch(following[0][1], following[0][0])
                local = self._fetchSegment(url, num)
                if local is None:
                    # a failed download ends the local playlist (hlsdl must not get the undecoded PNG); the next
                    # playlist tries it again; after SEG_RETRIES (or as the first entry) it goes in as the remote url
                    self.segFails[num] = self.segFails.get(num, 0) + 1
                    if listed and self.segFails[num] <= self.SEG_RETRIES:
                        break
                    local = url
                self.segFiles[num] = local
            out.extend(segTags)
            out.append(self.segFiles[num])
            listed += 1
        # decoded files the downloader has had its chance to read
        for num in [n for n in self.segFails if n < segments[0][0]]:
            del self.segFails[num]
        for num in [n for n in self.prefetch if n < segments[0][0]]:
            del self.prefetch[num]  # slid out of the playlist (daemon thread, its data is dropped)
        for num in [n for n in self.segFiles if n < segments[0][0] - self.SEG_KEEP]:
            path = self.segFiles.pop(num)
            try:
                if "://" not in path and os.path.isfile(path):
                    os.remove(path)
            except Exception:
                printExc()
        return "\n".join(out) + "\n"

    def _writePlaylist(self, playlist):
        playlist = self._localize(playlist)
        # the reader must never see half a file: write next to it, then rename
        tmpPath = self.path + ".part"
        try:
            with open(tmpPath, "wb") as f:
                f.write(playlist.encode("utf-8") if not isinstance(playlist, bytes) else playlist)
            try:
                os.rename(tmpPath, self.path)
            except OSError:
                # Windows (harness): rename does not replace
                if os.path.isfile(self.path):
                    os.remove(self.path)
                os.rename(tmpPath, self.path)
        except Exception:
            printExc()

    ###################################################
    # WebSocket (RFC 6455, client side, text frames)
    ###################################################
    def _connect(self):
        self._close()
        raw = None
        try:
            # IPv4 first, then whatever the resolver gives
            for family in (socket.AF_INET, 0):
                try:
                    addr = socket.getaddrinfo(self.WS_HOST, 443, family, socket.SOCK_STREAM)[0]
                    raw = socket.socket(addr[0], addr[1], addr[2])
                    raw.settimeout(self.FIRST_TIMEOUT)
                    raw.connect(addr[4])
                    break
                except Exception:
                    if raw is not None:
                        raw.close()
                    raw = None
                    if family == 0:
                        raise
            if hasattr(ssl, "_create_unverified_context"):
                sock = ssl._create_unverified_context().wrap_socket(raw, server_hostname=self.WS_HOST)
            else:
                # Python 2.7 before 2.7.9: no SSLContext (and no SNI)
                sock = ssl.wrap_socket(raw)
        except Exception:
            if raw is not None:
                raw.close()
            raise
        self.sock = sock
        self.buf = bytearray()
        self.fragments = bytearray()
        key = ensure_str(base64.b64encode(os.urandom(16)))
        request = ("GET %s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\nOrigin: %s\r\nUser-Agent: %s\r\n\r\n") % (self.WS_PATH, self.WS_HOST, key, self.ORIGIN, self.userAgent)
        sock.sendall(request.encode("utf-8"))
        deadline = time.time() + self.FIRST_TIMEOUT
        while b"\r\n\r\n" not in self.buf:
            if time.time() > deadline or len(self.buf) > 16384:
                raise IOError("no WebSocket handshake answer")
            self._recvMore()
        end = self.buf.find(b"\r\n\r\n") + 4
        head = ensure_str(bytes(self.buf[:end]), errors="replace")
        del self.buf[:end]
        if " 101 " not in head.split("\r\n", 1)[0] + " ":
            raise IOError("WebSocket handshake refused: %s" % head.split("\r\n", 1)[0])
        sock.settimeout(self.SOCKET_TIMEOUT)
        self._sendFrame(0x1, json.dumps({"subscribe": self.token, "ref": gettytul()}).encode("utf-8"))

    def _close(self):
        sock = self.sock
        self.sock = None
        # bytes of a frame cut by the lost connection must not reach the parser of the next one
        self.buf = bytearray()
        self.fragments = bytearray()
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass

    def _recvMore(self):
        data = self.sock.recv(65536)
        if not data:
            raise EOFError("WebSocket closed by the server")
        self.buf.extend(bytearray(data))

    def _sendFrame(self, opcode, payload):
        payload = bytearray(payload)
        mask = bytearray(os.urandom(4))
        frame = bytearray([0x80 | opcode])
        n = len(payload)
        if n < 126:
            frame.append(0x80 | n)
        elif n < 65536:
            frame.append(0x80 | 126)
            frame.extend(bytearray(struct.pack(">H", n)))
        else:
            frame.append(0x80 | 127)
            frame.extend(bytearray(struct.pack(">Q", n)))
        frame.extend(mask)
        for i in range(n):
            payload[i] ^= mask[i % 4]
        frame.extend(payload)
        self.sock.sendall(bytes(frame))

    def _takeFrame(self):
        # one complete frame from the buffer: (fin, opcode, payload) or None
        buf = self.buf
        if len(buf) < 2:
            return None
        n = buf[1] & 0x7F
        pos = 2
        if n == 126:
            if len(buf) < 4:
                return None
            n = struct.unpack(">H", bytes(buf[2:4]))[0]
            pos = 4
        elif n == 127:
            if len(buf) < 10:
                return None
            n = struct.unpack(">Q", bytes(buf[2:10]))[0]
            pos = 10
        if n > self.MAX_FRAME:
            raise IOError("WebSocket frame too large (%d bytes)" % n)
        mask = None
        if buf[1] & 0x80:
            mask = buf[pos:pos + 4]
            pos += 4
        if len(buf) < pos + n:
            return None
        payload = bytearray(buf[pos:pos + n])
        if mask is not None and len(mask) == 4:
            for i in range(n):
                payload[i] ^= mask[i % 4]
        fin = bool(buf[0] & 0x80)
        opcode = buf[0] & 0x0F
        del buf[:pos + n]
        return fin, opcode, payload

    def _readPlaylist(self, timeout):
        # the next playlist within timeout seconds ('' = none in time); answers ping, raises on close / errors
        deadline = time.time() + timeout
        while True:
            frame = self._takeFrame()
            if frame is None:
                if time.time() >= deadline or self.stopEvent.is_set():
                    return ""
                try:
                    self._recvMore()
                except socket.timeout:
                    continue
                except ssl.SSLError as e:
                    if "timed out" in str(e):
                        continue
                    raise
                continue
            fin, opcode, payload = frame
            if opcode == 0x9:
                self._sendFrame(0xA, payload)
            elif opcode == 0x8:
                raise EOFError("WebSocket close frame")
            elif opcode in (0x0, 0x1):
                self.fragments.extend(payload)
                if fin:
                    text = ensure_str(bytes(self.fragments), errors="replace")
                    self.fragments = bytearray()
                    # like the site's service worker: only a playlist with segments counts
                    if "#EXTM3U" in text and "#EXTINF" in text:
                        return text
                    printDBG("CapitanPlaylistFeed other message [%s]" % text[:200])


class CapitanStrims(CBaseHostClass):
    # minutes a custom event runs without end_ts (site: SPORT_DURATIONS)
    CUSTOM_DURATIONS = {"football": 65, "basketball": 150, "hockey": 150, "tennis": 180}

    FEED_URL = "https://1.newsoccers.one/2/x/feed/f_%d_%d_2_en_1"
    FEED_SIGN = "SW9D1eZo"
    PLAYER_URL = "https://hls.st/echo/%s"
    TOKEN_RE = re.compile("^[0-9a-f]{32}$")
    LINK_SCHEME = "capitanstrims://"
    EARLY_LINKS = 15 * 60  # links work from 15 minutes before the start

    def __init__(self):
        CBaseHostClass.__init__(self, {"history": "CapitanStrims", "cookie": "capitanstrims.cookie"})
        self.USER_AGENT = self.cm.getDefaultUserAgent("chrome")
        self.HEADER = {"User-Agent": self.USER_AGENT, "Accept": "application/json, text/plain, */*",
                       "Accept-Language": "en-US,en;q=0.8", "Referer": gettytul()}
        self.defaultParams = {"header": self.HEADER}
        self.MAIN_URL = gettytul()
        self.DEFAULT_ICON_URL = self.getFullUrl("assets/apple-touch-icon.png")
        self.feedCache = {}
        # (site slug, API slug, title, Flashscore sport id - 0 = no Flashscore feed)
        self.SPORTS = (("football", "football", _("Football"), 1), ("basketball", "basketball", _("Basketball"), 3),
                       ("tennis", "tennis", _("Tennis"), 2), ("hockey", "hockey", _("Hockey"), 4),
                       ("mma", "mma", "MMA", 28), ("boxing", "boxing", _("Boxing"), 16),
                       ("nfl", "american-football", _("American football"), 5), ("baseball", "baseball", "Baseball", 6),
                       ("cricket", "cricket", _("Cricket"), 13), ("cycling", "cycling", "Cycling", 34),
                       ("darts", "darts", _("Darts"), 14), ("futsal", "futsal", _("Futsal"), 11),
                       ("golf", "golf", "Golf", 23), ("handball", "handball", _("Handball"), 7),
                       ("motorsport", "motorsport", _("Motorsport"), 31), ("snooker", "snooker", _("Snooker"), 15),
                       ("volleyball", "volleyball", _("Volleyball"), 12), ("waterpolo", "waterpolo", "Water polo", 0),
                       ("winter-sports", "winter-sports", _("Winter sports"), 37))

    ###################################################
    # helpers
    ###################################################
    def getJson(self, url):
        sts, data = self.getPage(url)
        if not sts:
            return None
        try:
            return json_loads(data)
        except Exception:
            printExc()
            return None

    def _feedEvents(self, sportId):
        # Flashscore mirror feed of yesterday + today (the site does the same for matches across midnight):
        # records split by "~", fields by "¬", key÷value; ZA = tournament (record before its matches)
        cached = self.feedCache.get(sportId)
        if cached and time.time() - cached[0] < 60:
            return cached[1]
        events = {}
        params = {"header": dict(self.HEADER, **{"X-Fsign": self.FEED_SIGN, "Origin": self.MAIN_URL.rstrip("/")})}
        for dayOffset in (-1, 0):
            sts, data = self.getPage(self.FEED_URL % (sportId, dayOffset), dict(params))
            if not sts or not data:
                continue
            tournament = ""
            for record in ensure_str(data).split("~"):
                fields = {}
                for field in record.split("¬"):
                    if "÷" in field:
                        key, value = field.split("÷", 1)
                        if key not in fields:
                            fields[key] = value
                if "ZA" in fields:
                    tournament = fields["ZA"]
                eventId = fields.get("AA")
                if not eventId:
                    continue
                try:
                    start = int(fields.get("AD", "0"))
                except ValueError:
                    start = 0
                events[eventId] = {"home": fields.get("AE", ""), "away": fields.get("AF", ""), "start": start,
                                   "status": fields.get("AB", ""), "tournament": tournament,
                                   "home_score": fields.get("AG", ""), "away_score": fields.get("AH", "")}
        self.feedCache[sportId] = (time.time(), events)
        return events

    def _timeLabel(self, ts):
        if not ts:
            return ""
        local = time.localtime(ts)
        if time.strftime("%Y%m%d", local) == time.strftime("%Y%m%d", time.localtime()):
            return time.strftime("%H:%M", local)
        return time.strftime("%d.%m. %H:%M", local)

    def _customEvent(self, item, sport):
        try:
            start = int(item.get("start_ts") or 0)
            end = int(item.get("end_ts") or 0)
        except (TypeError, ValueError):
            return None
        if not end:
            end = start + self.CUSTOM_DURATIONS.get(item.get("sport") or sport, 180) * 60
        now = time.time()
        if now >= end:
            return None
        name = (item.get("name") or "").strip()
        home, away = (name.split(" - ", 1) + [""])[:2] if " - " in name else (name, "")
        return {"home": home.strip(), "away": away.strip(), "start": start, "status": "2" if now >= start else "1",
                "tournament": "", "home_score": "", "away_score": ""}

    ###################################################
    # lists
    ###################################################
    def listMainMenu(self, cItem):
        for slug, apiSlug, title, sportId in self.SPORTS:
            self.addDir({"name": "category", "category": "sport", "title": title, "sport": apiSlug, "sport_id": sportId, "good_for_fav": True,
                         "url": self.getFullUrl("sports/%s" % slug if slug != "football" else "")})

    def listSport(self, cItem):
        apiSlug = cItem["sport"]
        sportId = cItem.get("sport_id", 0)
        data = self.getJson(self.getFullUrl("api/v1/%s/%s" % (apiSlug, time.strftime("%Y-%m-%d"))))
        items = (data or {}).get("items") or []
        events = self._feedEvents(sportId) if sportId and any(str(i.get("match_id", "")).startswith("FS:") for i in items) else {}
        rows = []
        for item in items:
            matchId = str(item.get("match_id", ""))
            if matchId.startswith("FS:"):
                event = events.get(matchId[3:])
                if event is None:
                    if sportId:
                        continue  # not in yesterday's / today's feed: finished or another day
                    event = {"home": matchId[3:], "away": "", "start": 0, "status": "", "tournament": "", "home_score": "", "away_score": ""}
                elif event["status"] not in ("1", "2"):
                    continue  # finished (its links lead to google.com) or cancelled
            elif matchId.startswith("CUST:"):
                event = self._customEvent(item, apiSlug)
                if event is None:
                    continue
            else:
                continue
            rows.append((matchId, event))
        # live first, then by start time
        rows.sort(key=lambda row: (0 if row[1]["status"] == "2" else 1, row[1]["start"]))
        for matchId, event in rows:
            live = event["status"] == "2"
            name = event["home"] if not event["away"] else "%s - %s" % (event["home"], event["away"])
            if live:
                title = "%s | %s" % (_("Live"), name)
            else:
                title = "%s | %s" % (self._timeLabel(event["start"]), name) if event["start"] else name
            desc = []
            if event["tournament"]:
                desc.append(event["tournament"])
            if live and event["home_score"] != "" and event["away_score"] != "":
                desc.append("%s %s:%s %s" % (event["home"], event["home_score"], event["away_score"], event["away"]))
            if event["start"]:
                desc.append(self._timeLabel(event["start"]) if live else _("Live stream starts %s") % self._timeLabel(event["start"]))
            self.addVideo({"name": "category", "category": "match", "title": title, "match_id": matchId, "start": event["start"],
                           "url": self.getFullUrl("match/%s" % matchId), "desc": "\n".join(desc), "good_for_fav": True, "live": True})

    ###################################################
    # links
    ###################################################
    def getLinksForVideo(self, cItem):
        matchId = cItem.get("match_id", "")
        printDBG("CapitanStrims.getLinksForVideo [%s]" % matchId)
        data = self.getJson(self.getFullUrl("api/v1/match/%s" % matchId))
        links = []
        for entry in (data or {}).get("custom_urls") or []:
            if not isinstance(entry, dict) or not entry.get("enabled", True):
                continue
            url = str(entry.get("url") or "").strip()
            name = entry.get("name") or "Stream"
            if entry.get("viewers"):
                name = "%s (%s)" % (name, entry["viewers"])
            if self.TOKEN_RE.match(url):
                links.append({"name": name, "url": self.LINK_SCHEME + url, "need_resolve": 1})
            elif url.startswith(("http://", "https://")):
                links.append({"name": name, "url": url, "need_resolve": 1})
        if not links:
            start = cItem.get("start", 0)
            if start and start - time.time() > self.EARLY_LINKS:
                SetIPTVPlayerLastHostError(_("Live stream starts %s") % self._timeLabel(start))
            else:
                SetIPTVPlayerLastHostError(_("No stream available"))
        return links

    def getVideoLinks(self, url):
        printDBG("CapitanStrims.getVideoLinks [%s]" % url)
        url = str(url)
        if url.startswith(self.LINK_SCHEME):
            return self._playToken(url[len(self.LINK_SCHEME):])
        # a stream address instead of a token (the site opens it in its embed player)
        if ".m3u8" in url.lower():
            meta = {"User-Agent": self.USER_AGENT, "Referer": self.PLAYER_URL % "", "iptv_livestream": True}
            return requireDownloaderForDisguisedHls(getDirectM3U8Playlist(strwithmeta(url, meta), checkExt=False, checkContent=True, sortWithMaxBitrate=99999999))
        return self.up.getVideoLinkExt(url)

    def _playToken(self, token):
        # an expired token: the player page answers 404 (iplayer24.me redirected to google.com)
        params = dict(self.defaultParams, no_redirection=True)
        params["header"] = dict(self.HEADER, Accept="text/html,application/xhtml+xml,*/*;q=0.8")
        self.cm.getPage(self.PLAYER_URL % token, params)
        if "google." in self.cm.meta.get("location", "") or self.cm.meta.get("status_code") == 404:
            SetIPTVPlayerLastHostError(_("The live stream is not available at the moment."))
            return []
        CapitanPlaylistFeed.stopUnused()
        # a new file name per start: a stopped feed of the same token deletes its own file when its thread ends
        path = GetTmpDir("%s%s_%x.m3u8" % (CapitanPlaylistFeed.FILE_PREFIX, token, int(time.time() * 1000)))
        feed = CapitanPlaylistFeed(token, path, self.USER_AGENT, _hlsdlDecodesPixelPng())
        if not feed.start():
            if feed.failReason == "busy":
                SetIPTVPlayerLastHostError("The stream server of the site is overloaded (refuses the connection) - please try again in a moment.")
            else:
                SetIPTVPlayerLastHostError(_("The live stream is not available at the moment."))
            return []
        return [{"name": "CAPITANSTRIMS", "url": self._playlistUrl(path)}]

    def _playlistUrl(self, path):
        # the local playlist as the downloader gets it: hlsdl reads paths without "://" from disk, the playlist and
        # the segments the feed decoded out of their PNGs
        meta = {"User-Agent": self.USER_AGENT, "iptv_proto": "m3u8", "iptv_buffering": "required", "iptv_livestream": True}
        return strwithmeta(path, meta)

    ###################################################
    # INFO
    ###################################################
    def getArticleContent(self, cItem):
        # the match row (tournament, score, start) and the channels the site has for it
        printDBG("CapitanStrims.getArticleContent [%s]" % cItem.get("match_id", ""))
        otherInfo = {}
        data = self.getJson(self.getFullUrl("api/v1/match/%s" % cItem.get("match_id", ""))) if cItem.get("match_id") else None
        channels = [str(entry.get("name") or "").strip() for entry in (data or {}).get("custom_urls") or [] if isinstance(entry, dict) and entry.get("enabled", True)]
        channels = [name for name in channels if name]
        if channels:
            otherInfo["station"] = ", ".join(channels)
        if cItem.get("start"):
            otherInfo["broadcast"] = self._timeLabel(cItem["start"])
        return [{"title": cItem.get("title", ""), "text": cItem.get("desc", ""), "images": [{"title": "", "url": cItem.get("icon", "") or self.DEFAULT_ICON_URL}], "other_info": otherInfo}]

    ###################################################
    # service
    ###################################################
    def handleService(self, index, refresh=0, searchPattern="", searchType=""):
        CBaseHostClass.handleService(self, index, refresh, searchPattern, searchType)
        name = self.currItem.get("name", "")
        category = self.currItem.get("category", "")
        printDBG("CapitanStrims.handleService name[%s] category[%s]" % (name, category))
        self.currList = []
        if name is None:
            self.listMainMenu(self.currItem)
        elif category == "sport":
            self.listSport(self.currItem)
        else:
            printExc()
        CBaseHostClass.endHandleService(self, index, refresh)


class IPTVHost(CHostBase):
    def __init__(self):
        CHostBase.__init__(self, CapitanStrims(), True, [])

    def withArticleContent(self, cItem):
        return cItem.get("category") == "match"
