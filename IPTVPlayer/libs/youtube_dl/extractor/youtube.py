#!/usr/bin/env python
# -*- coding: utf-8 -*-
import urllib.parse
import re
import threading
from urllib.parse import urlparse, urlunparse, unquote as _unquote
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _, SetIPTVPlayerLastHostError
from Plugins.Extensions.IPTVPlayer.libs.pCommon import common
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc, GetDefaultLang, byteify, GetCookieDir
from Plugins.Extensions.IPTVPlayer.tools.iptvtypes import strwithmeta
from Plugins.Extensions.IPTVPlayer.libs.e2ijson import loads as json_loads, dumps as json_dumps
from Plugins.Extensions.IPTVPlayer.libs import ph
from Plugins.Extensions.IPTVPlayer.libs.urlparserhelper import getDirectM3U8Playlist

from Plugins.Extensions.IPTVPlayer.tools.e2ijs import js_execute_ext, is_js_cached

from Plugins.Extensions.IPTVPlayer.p2p3.manipulateStrings import ensure_str

# InnerTube ANDROID player client. It hands unthrottled, un-ciphered
# progressive/adaptive URLs to an anonymous caller (verified: no &n=
# throttle param, full CDN speed), so no player-JS / signature / nsig
# work is needed on this path.
#
# Deliberately NOT yt-dlp's current fingerprint (21.x + androidSdkVersion
# 30 + Android 11 + contentCheckOk/racyCheckOk): YouTube challenges that
# exact combo with the "sign in to confirm you're not a bot" wall within
# a handful of requests. These are the older values the plain python3
# host has used for months without ever tripping it - keep them in step
# with origin/python3, do not chase yt-dlp here.
YT_ANDROID_CLIENT_VERSION = "20.32.35"
YT_ANDROID_SDK_VERSION = 35
YT_ANDROID_OS_VERSION = "15"
# VISIONOS player client: asked only when YouTube refuses the ANDROID one. Plain, un-ciphered URLs as well, and the
# HLS manifest of a live stream. Without the visitorData of a youtube.com page it mostly gets the bot wall.
YT_VISIONOS_CLIENT_VERSION = "1.02"
YT_VISIONOS_USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 15_7_3) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Safari/605.1.15"
# Asked only when YouTube refuses the two above with LOGIN_REQUIRED (the bot wall). IOS_PRODUCER has H.264 / AAC only.
YT_IOS_PRODUCER_CLIENT_VERSION = "0.147.945"
YT_IOS_CLIENT_VERSION = "21.26.4"
# the same API at the host the mobile apps use: ANDROID gets one more try there when every client met the wall
YT_PLAYER_URL = "https://www.youtube.com/youtubei/v1/player?prettyPrint=false"
YT_APPS_PLAYER_URL = "https://youtubei.googleapis.com/youtubei/v1/player?prettyPrint=false"
# TVHTML5 player request: this old version still lists formats, newer ones only SABR. Their addresses need YouTube's
# player JS (CYTPlayerSolver), without it googlevideo answers HTTP 403.
YT_TV_PLAYER_VERSION = "5.20260707"
# TVHTML5 = the only client that honours the OAuth bearer token; shared with
# the signed-in feeds in youtubeparser.py so player and browse stay in step
YT_TV_CLIENT_VERSION = "7.20250312.16.00"


class CYTPlayerSolver:
    # Runs YouTube's player JS for the values it hides in the stream addresses of the web / TV clients: the "n"
    # parameter (unchanged = HTTP 403) and the signature of a signatureCipher. The player is not parsed: the few
    # statements that build a stream address are found by their shape, copied into a function of our own at the end of
    # the player, and the whole script runs in quickjs / duktape (js_execute_ext). Only the "tcl" build of the player
    # has this shape; it belongs to a signatureTimestamp ending in 001.
    PLAYER_URL = "https://www.youtube.com/s/player/%s/player_ias_tcl.vflset/en_US/base.js"
    PLAYER_END = "})(_yt_player);"
    LOCK = threading.Lock()
    # m = new X(c, !0); m[pool[key ^ k]](...);  if (f) decode(.., .., e, f, m);
    RE_BUILD_URL = re.compile(
        r"(?P<state>(?:[\w$.]+\[[^\[\]]{1,30}\]=[\w$]+\^\d+[;,]\s*)?)"
        r"(?:var )?(?P<m>[\w$]+)=new (?P<cls>[\w$.]+)\((?P<c>[\w$]+),!0\)[;,]\s*"
        r"(?P<set>(?P=m)\[(?P<pool>[\w$.]+)\[(?P<key>[\w$]+)\^\s*(?P<k>\d+)\]\]\([^(),]{1,40},[^(),]{1,40}\))[;,]\s*"
        r"(?:if\([\w$]+\)(?:var )?|[\w$]+&&\()[\w$]+="
        r"(?P<decode>[\w$.]+\((?:(?P=key)\^\s*)?\d+,\s*(?:(?P=key)\^\s*)?\d+,\s*(?P<e>[\w$]+),\s*(?P<f>[\w$]+),\s*(?P=m)\))")
    JS_ENV = """var e2iG=(function(){return this;})();var globalThis=e2iG,self=e2iG,window=e2iG;
var location={hash:'',host:'www.youtube.com',hostname:'www.youtube.com',href:'https://www.youtube.com/watch?v=e2i',origin:'https://www.youtube.com',password:'',pathname:'/watch',port:'',protocol:'https:',search:'?v=e2i',username:''};
if(typeof Duktape!=='undefined')e2iG.Reflect=undefined;
var document={},navigator={},XMLHttpRequest=function(){},e2iSolve=null;
"""
    JS_SOLVE = """
var e2iPool=%(pool)s;
function e2iBuild(%(key)s,%(c)s,%(e)s,%(f)s){var %(m)s;%(state)s;%(m)s=new %(cls)s(%(c)s,!0);%(set)s;if(%(f)s)%(decode)s;return %(m)s}
e2iSolve=function(nList,sigList){
  var out={n:{},sig:{}},key=null,base='https://youtube.com/watch?v=e2i',i;
  for(i=0;i<e2iPool.length&&key===null;i++){
    if(e2iPool[i]!=='set')continue;
    try{if(e2iBuild(i^%(k)s,base,'s').get('alr')==='yes')key=i^%(k)s;}catch(e){}
  }
  function run(sig,n){
    var url=e2iBuild(key,base,'s',sig?encodeURIComponent(sig):undefined),names,k;
    url.set('n',n);
    names=Object.keys(Object.getPrototypeOf(url));
    for(k=0;k<names.length;k++){if(!/^(constructor|set|get|clone)$/.test(names[k])){url[names[k]]();break;}}
    return url;
  }
  if(key===null)return out;
  for(i=0;i<nList.length;i++)out.n[nList[i]]=run('',nList[i]).get('n');
  for(i=0;i<sigList.length;i++)out.sig[sigList[i]]=decodeURIComponent(run(sigList[i],'x').get('s'));
  return out;
};
"""

    def __init__(self, cm):
        self.cm = cm

    @classmethod
    def getPlayerInfo(cls, page):
        # (signatureTimestamp, address of the player JS) from a youtube.com page, ("", "") without
        sts = ph.search(page, r'"STS":([0-9]{5})')[0]
        playerId = ph.search(page, r"/s\\?/player\\?/([0-9a-f]{8})\\?/")[0]
        if not sts or not playerId:
            return "", ""
        return sts + "001", cls.PLAYER_URL % playerId

    def _getScript(self, playerUrl):
        sts, data = self.cm.getPage(playerUrl)
        if not sts:
            return ""
        matches = []
        # the full expression only around its fixed part, it is slow on 3 MB
        for item in re.finditer(r",!0\)[;,]\s*[\w$]+\[", data):
            match = self.RE_BUILD_URL.search(data, max(0, item.start() - 120), item.end() + 300)
            if match and match.start() < item.start() < match.end():
                matches.append(match)
        end = data.rfind(self.PLAYER_END)
        printDBG("CYTPlayerSolver [%s] size[%d] matches[%d] end[%d]" % (playerUrl, len(data), len(matches), end))
        if len(matches) != 1 or end < 0:
            return ""
        names = matches[0].groupdict()
        names["state"] = names["state"].rstrip().rstrip(";,")
        return self.JS_ENV + data[:end] + self.JS_SOLVE % names + data[end:]

    def solve(self, playerUrl, nList, sigList):
        # returns ({n: solved n}, {signature: solved signature}), empty when it failed
        with self.LOCK:
            jsname = "ytplayer"
            jshash = "2_" + playerUrl.split("/s/player/", 1)[-1]
            code = ""
            if not is_js_cached(jsname, jshash):
                code = self._getScript(playerUrl)
                if not code:
                    return {}, {}
            request = "print(JSON.stringify(e2iSolve(%s,%s)));" % (json_dumps(nList), json_dumps(sigList))
            ret = js_execute_ext([{"name": jsname, "code": code, "hash": jshash}, {"code": request}], {"duk_memory_mb": 64})
        try:
            if ret["sts"] and 0 == ret["code"]:
                data = json_loads(ret["data"].strip().split("\n")[-1])
                return data["n"], data["sig"]
        except Exception:
            printExc()
        return {}, {}


def reportExtractorError(text):
    # Not an exception. This used to be named ExtractorError, shadowing the
    # real class from youtube_dl.utils, so `raise ExtractorError(...)` raised
    # None -> a spurious TypeError on every deep failure. It only surfaces
    # the message now; callers return an empty result themselves.
    printDBG(text)
    SetIPTVPlayerLastHostError(_(text))


class YoutubeIE(object):
    """Information extractor for youtube.com."""

    _VALID_URL = r"""^
                     (
                         (?:https?://)?                                       # http(s):// (optional)
                         (?:youtu\.be/|(?:\w+\.)?youtube(?:-nocookie)?\.com/|
                            tube\.majestyc\.net/)                             # the various hostnames, with wildcard subdomains
                         (?:.*?\#/)?                                          # handle anchor (#/) redirect urls
                         (?:                                                  # the various things that can precede the ID:
                             (?:(?:v|embed|e)/)                               # v/ or embed/ or e/
                             |(?:                                             # or the v= param in all its forms
                                 (?:watch(?:_popup)?(?:\.php)?)?              # preceding watch(_popup|.php) or nothing (like /?v=xxxx)
                                 (?:\?|\#!?)                                  # the params delimiter ? or # or #!
                                 (?:.*?&)?                                    # any other preceding param (like /?s=tuff&v=xxxx)
                                 v=
                             )
                         )?                                                   # optional -> youtube.com/xxxx is OK
                     )?                                                       # all until now is optional -> you can pass the naked ID
                     ([0-9A-Za-z_-]+)                                         # here is it! the YouTube video ID
                     (?(1).+)?                                                # if we found the ID, everything can follow
                     $"""
    _NEXT_URL_RE = r"[\?&]next_url=([^&]+)"
    # Listed in order of quality
    _available_formats_prefer_free = [
        "38",
        "46",
        "37",
        "45",
        "22",
        "44",
        "35",
        "43",
        "34",
        "18",
        "6",
        "5",
        "36",
        "17",
        "13",
        # Apple HTTP Live Streaming
        "96",
        "95",
        "94",
        "93",
        "92",
        "132",
        "151",
        # 3D
        "85",
        "102",
        "84",
        "101",
        "83",
        "100",
        "82",
        # Dash video
        "138",
        "248",
        "137",
        "247",
        "136",
        "246",
        "245",
        "244",
        "135",
        "243",
        "134",
        "242",
        "133",
        "160",
        "298",
        "299",
        # Dash audio, 5.1 (only offered for some videos)
        "380",
        "328",
        "258",
        "327",
        "256",
        # Dash audio (251: Opus in WebM, only used with YouTubeParser's Opus option)
        "172",
        "141",
        "251",
        "171",
        "140",
        "139",
    ]

    _video_extensions = {
        "13": "3gp",
        "17": "3gp",
        "18": "mp4",
        "22": "mp4",
        "36": "3gp",
        "37": "mp4",
        "38": "mp4",
        "43": "webm",
        "44": "webm",
        "45": "webm",
        "46": "webm",
        # 3d videos
        "82": "mp4",
        "83": "mp4",
        "84": "mp4",
        "85": "mp4",
        "100": "webm",
        "101": "webm",
        "102": "webm",
        # Apple HTTP Live Streaming
        "92": "mp4",
        "93": "mp4",
        "94": "mp4",
        "95": "mp4",
        "96": "mp4",
        "132": "mp4",
        "151": "mp4",
        # Dash mp4
        "133": "mp4v",
        "134": "mp4v",
        "135": "mp4v",
        "136": "mp4v",
        "137": "mp4v",
        "138": "mp4v",
        "160": "mp4v",
        "298": "mp4v",
        "299": "mp4v",
        # Dash mp4 audio
        "139": "mp4a",
        "140": "mp4a",
        "141": "mp4a",
        # Dash mp4 audio 5.1: HE-AAC, AAC-LC, AAC, E-AC-3, AC-3
        "256": "mp4a",
        "258": "mp4a",
        "327": "mp4a",
        "328": "mp4a",
        "380": "mp4a",
        # Dash webm audio: Opus ~150 kbit/s
        "251": "webma",
        # Dash webm
        "171": "webm",
        "172": "webm",
        "242": "webm",
        "243": "webm",
        "244": "webm",
        "245": "webm",
        "246": "webm",
        "247": "webm",
        "248": "webm",
        "271": "webmv",
        "313": "webmv",
        "315": "webmv",
        "mpd": "mpd",
    }
    _video_dimensions = {
        "5": "240x400",
        "6": "???",
        "13": "???",
        "17": "144x176",
        "18": "360x640",
        "22": "720x1280",
        "34": "360x640",
        "35": "480x854",
        "36": "240x320",
        "37": "1080x1920",
        "38": "3072x4096",
        "43": "360x640",
        "44": "480x854",
        "45": "720x1280",
        "46": "1080x1920",
        "82": "360p",
        "83": "480p",
        "84": "720p",
        "85": "1080p",
        "92": "240p",
        "93": "360p",
        "94": "480p",
        "95": "720p",
        "96": "1080p",
        "100": "360p",
        "101": "480p",
        "102": "720p",
        "132": "240p",
        "151": "72p",
        "133": "240p",
        "134": "360p",
        "135": "480p",
        "136": "720p",
        "137": "1080p",
        "138": ">1080p",
        "139": "48k",
        "140": "128k",
        "141": "256k",
        "160": "192p",
        "171": "128k",
        "172": "256k",
        "242": "240p",
        "243": "360p",
        "244": "480p",
        "245": "480p",
        "246": "480p",
        "247": "720p",
        "248": "1080p",
        "251": "160k",
        "256": "192k 5.1",
        "258": "384k 5.1",
        "327": "256k 5.1",
        "328": "384k 5.1",
        "380": "384k 5.1",
        "298": "720p60",
        "299": "1080p60",
        "271": "1440p",
        "313": "2160p",
        "315": "2160p60"
    }

    IE_NAME = "youtube"

    def __init__(self, params={}):
        proxyURL = params.get("proxyURL", "")
        useProxy = params.get("useProxy", False)
        self.cm = common(proxyURL, useProxy)
        self.cm.HOST = "Mozilla/5.0 (X11; Linux x86_64; rv:148.0) Gecko/20100101 Firefox/148.0"  # 'Mpython-urllib/2.7'

    def _extract_id(self, url):
        video_id = ""
        mobj = re.match(self._VALID_URL, url, re.VERBOSE)
        if mobj is not None:
            video_id = mobj.group(2)

        return video_id

    _YT_INITIAL_DATA_RE = r'(?:window\s*\[\s*["\']ytInitialData["\']\s*\]|ytInitialData)\s*=\s*({.+?})\s*;'
    _YT_INITIAL_PLAYER_RESPONSE_RE = r"ytInitialPlayerResponse\s*=\s*({.+?})\s*;"
    _YT_INITIAL_BOUNDARY_RE = r"(?:var\s+meta|</script|\n)"

    def _extract_yt_initial_variable(self, webpage, regex, video_id, name):
        return json_loads(self._search_regex((r"%s\s*%s" % (regex, self._YT_INITIAL_BOUNDARY_RE), regex), webpage, name, default="{}"))

    def _extract_caption_tracks(self, video_id, source=None):
        # source may be a player_response dict, a watch-page HTML string, or
        # None (fetch the watch page). YouTube dropped the old
        # api/timedtext?type=list endpoint; captionTracks in the player
        # response is the only listing now.
        if isinstance(source, dict):
            player_response = source
        else:
            webpage = source
            if webpage is None:
                url = "https://www.youtube.com/watch?v=%s&hl=%s&has_verified=1" % (video_id, GetDefaultLang())
                sts, webpage = self.cm.getPage(url)
                if not sts:
                    return []
            player_response = self._extract_yt_initial_variable(webpage, self._YT_INITIAL_PLAYER_RESPONSE_RE, video_id, "initial player response")
        try:
            return player_response["captions"]["playerCaptionsTracklistRenderer"]["captionTracks"] or []
        except Exception:
            printDBG("youtube - captionTracks not found in player response")
            return []

    @staticmethod
    def _caption_track_name(lang):
        name = lang.get("name", {})
        if isinstance(name, dict):
            if name.get("simpleText"):
                return name["simpleText"]
            for run in name.get("runs", []):
                if run.get("text"):
                    return run["text"]
        return lang.get("languageCode", "")

    def _caption_tracks_to_subs(self, tracks, want_asr, start_idx=0):
        sub_tracks = []
        for lang in tracks or []:
            try:
                if (lang.get("kind") == "asr") != want_asr:
                    continue
                sub_url = urllib.parse.unquote_plus(lang["baseUrl"])
                sub_format = self.cm.ph.getSearchGroups(sub_url + "&", r"[\?&]fmt=([^\?^&]+)[\?&]")[0]
                if sub_format != "":
                    sub_url = sub_url.replace(sub_format, "vtt")
                else:
                    sub_url = sub_url + "&fmt=vtt"
                sub_lang = lang["languageCode"]
                sub_tracks.append({"title": self._caption_track_name(lang) or sub_lang, "url": sub_url, "lang": sub_lang, "ytid": start_idx + len(sub_tracks), "format": "vtt"})
            except Exception:
                printExc()
        return sub_tracks

    def _get_automatic_captions(self, video_id, webpage=None):
        # ASR (auto-generated) caption tracks
        return self._caption_tracks_to_subs(self._extract_caption_tracks(video_id, webpage), want_asr=True)

    def _get_subtitles(self, video_id, source=None):
        # manually authored / community caption tracks
        return self._caption_tracks_to_subs(self._extract_caption_tracks(video_id, source), want_asr=False)

    def _real_extract(self, url, allowVP9=False, authHeader=None, getVisitorData=None, getPlayerInfo=None):
        # authHeader: {"Authorization": "Bearer ..."} when the user is signed
        # in - lets the player request reach members-only / age-restricted
        # content. getVisitorData: function returning YouTube's visitorData,
        # only called for the VISIONOS and TV clients. getPlayerInfo: the
        # same for the player JS (signatureTimestamp, address), TV client only.
        # Broken into named steps below (was one 250+ line function);
        # each step's inputs/outputs are just what's in its signature/return.
        authHeader = authHeader or {}
        url = self._followNextUrlRedirect(url)
        video_id = self._extract_id(url)

        isGoogleDoc, video_id, sts, playerUrl, player_response, cookieFile = \
            self._resolvePlayerResponse(url, video_id, authHeader, getVisitorData, getPlayerInfo)

        if isGoogleDoc and not sts:
            reportExtractorError("Unable to download video webpage")
            return []
        if not player_response:
            reportExtractorError("Unable to get player response")
            return []

        if playerUrl and not self._solveStreamUrls(player_response.get("streamingData") or {}, playerUrl):
            SetIPTVPlayerLastHostError(_("Decrypt Signatures Error"))
            return []

        video_info = player_response.get("videoDetails", {})
        video_duration = video_info.get("lengthSeconds", "")

        video_url_list, is_m3u8 = self._extractFormatUrls(player_response, video_info, video_id, allowVP9)
        if not video_url_list:
            return []

        cookieHeader = self.cm.getCookieHeader(cookieFile) if isGoogleDoc else None
        return self._buildResults(video_id, player_response, video_url_list, video_duration, is_m3u8, isGoogleDoc, cookieHeader)

    def _followNextUrlRedirect(self, url):
        # follow a next_url= redirect (old age-verification style link) if present
        mobj = re.search(self._NEXT_URL_RE, url)
        if mobj:
            # https
            return "https://www.youtube.com/" + _unquote(mobj.group(1)).lstrip("/")
        return url

    @staticmethod
    def _describeStreams(streamingData):
        # what a player answer offers, for the debug log
        formats = (streamingData.get("formats") or []) + (streamingData.get("adaptiveFormats") or [])
        return "direct[%d] cipher[%d] hls[%s] sabr[%s]" % (len([f for f in formats if f.get("url")]),
                                                          len([f for f in formats if f.get("signatureCipher") or f.get("cipher")]),
                                                          bool(streamingData.get("hlsManifestUrl")), bool(streamingData.get("serverAbrStreamingUrl")))

    def _resolvePlayerResponse(self, url, video_id, authHeader, getVisitorData=None, getPlayerInfo=None):
        # Resolves the player response for a video, or for a legacy embedded
        # Google Doc ("yt-video-id" placeholder). Returns (isGoogleDoc,
        # video_id, sts, playerUrl, player_response, cookieFile) -
        # player_response is None when nothing playable was found, playerUrl
        # is only set when its stream addresses need the player JS.
        player_response = None
        if "yt-video-id" == video_id:
            video_id = self.cm.ph.getSearchGroups(url + "&", r"[\?&]docid=([^\?^&]+)[\?&]")[0]
            isGoogleDoc = True
            cookieFile = GetCookieDir("docs.google.com.cookie")
            sts = self.cm.getPage(url)[0]
            return isGoogleDoc, video_id, sts, "", player_response, cookieFile

        isGoogleDoc = False
        cookieFile = None
        lang = GetDefaultLang()
        # Normally one request per video (ANDROID) - a footprint that rarely
        # trips the bot wall. VISIONOS only follows when ANDROID brought no
        # streams, the rest (wallOnly) only after a LOGIN_REQUIRED.
        android = ("3", YT_ANDROID_CLIENT_VERSION, False,
                   "com.google.android.youtube/%s(Linux; U; Android %s) gzip" % (YT_ANDROID_CLIENT_VERSION, YT_ANDROID_OS_VERSION),
                   "'clientVersion': '%s', 'clientName': 'ANDROID', 'androidSdkVersion': %s, 'osName': 'Android', 'osVersion': '%s'" % (YT_ANDROID_CLIENT_VERSION, YT_ANDROID_SDK_VERSION, YT_ANDROID_OS_VERSION))
        iosDevice = "'deviceMake': 'Apple', 'deviceModel': 'iPhone16,2', 'osName': 'iPhone', 'osVersion': '18.3.2.22D82'"
        iosAgent = "%s/%s (iPhone16,2; U; CPU iOS 18_3_2 like Mac OS X;)"
        it_clients = [
            android,
            ("101", YT_VISIONOS_CLIENT_VERSION, False, YT_VISIONOS_USER_AGENT,
             "'clientVersion': '%s', 'clientName': 'VISIONOS', 'deviceMake': 'Apple', 'deviceModel': 'RealityDevice17,1', 'osName': 'visionOS', 'osVersion': '26.5.23O471'" % YT_VISIONOS_CLIENT_VERSION),
            ("92", YT_IOS_PRODUCER_CLIENT_VERSION, False, iosAgent % ("com.google.ios.youtubeproducer", YT_IOS_PRODUCER_CLIENT_VERSION),
             "'clientVersion': '%s', 'clientName': 'IOS_PRODUCER', %s" % (YT_IOS_PRODUCER_CLIENT_VERSION, iosDevice)),
            ("5", YT_IOS_CLIENT_VERSION, False, iosAgent % ("com.google.ios.youtube", YT_IOS_CLIENT_VERSION),
             "'clientVersion': '%s', 'clientName': 'IOS', %s" % (YT_IOS_CLIENT_VERSION, iosDevice)),
        ]
        it_clients = [(YT_PLAYER_URL, client[0] in ("92", "5"), client) for client in it_clients]
        it_clients.append((YT_APPS_PLAYER_URL, True, android))
        playerUrl = ""
        ageReason = ""
        if authHeader:
            # Signed in: InnerTube only accepts the OAuth bearer token on
            # the TVHTML5 client (ANDROID/IOS/WEB + bearer -> HTTP 400), so
            # it is added as a last-resort client and is the only one the
            # token is attached to. It honours the token for age-restricted
            # / members content and gets past the bot wall (authenticated),
            # so it is tried even after an anonymous LOGIN_REQUIRED.
            it_clients.append((YT_PLAYER_URL, False, ("7", YT_TV_PLAYER_VERSION, True,
                                                      "Mozilla/5.0 (ChromiumStylePlatform) Cobalt/Version",
                                                      "'clientName': 'TVHTML5', 'clientVersion': '%s'" % YT_TV_PLAYER_VERSION)))
        botWalled = False
        loginRequired = False
        sts = False
        for playerRequestUrl, wallOnly, (cname, cver, extraChecks, ua, client_ctx) in it_clients:
            if wallOnly and not loginRequired:
                continue
            clientLabel = "%s @%s" % (cname, playerRequestUrl.split("/")[2])
            playbackContext = ""
            header = {"User-Agent": ua, "Content-Type": "application/json", "Origin": "https://www.youtube.com", "X-YouTube-Client-Name": cname, "X-YouTube-Client-Version": cver}
            if cname == "7":
                header.update(authHeader)
                # without it the TV client answers "The page needs to be reloaded"
                timestamp, tvPlayerUrl = getPlayerInfo() if getPlayerInfo else ("", "")
                if timestamp:
                    playbackContext = " 'playbackContext': {'contentPlaybackContext': {'signatureTimestamp': %s}}," % timestamp
            if cname in ("101", "7"):
                visitorData = getVisitorData() if getVisitorData else ""
                if visitorData:
                    header["X-Goog-Visitor-Id"] = visitorData
                    client_ctx += ", 'visitorData': '%s'" % visitorData
            http_params = {"header": header, "raw_post_data": True}
            # contentCheckOk/racyCheckOk only on the authenticated client -
            # sending them anonymously is part of the yt-dlp fingerprint
            checks = " 'contentCheckOk': true, 'racyCheckOk': true," if extraChecks else ""
            post_data = "{'videoId': '%s',%s%s 'params': '2AMB', 'context': {'client': {'hl': '%s', %s,}}}" % (video_id, checks, playbackContext, lang, client_ctx)
            sts, data = self.cm.getPage(playerRequestUrl, http_params, post_data)
            if not sts:
                printDBG("_real_extract: player client %s -> request failed" % clientLabel)
                continue
            try:
                pr = json_loads(data)
            except Exception:
                printDBG("_real_extract: player client %s -> no JSON answer" % clientLabel)
                continue
            status = pr.get("playabilityStatus", {}).get("status", "") if isinstance(pr, dict) else ""
            streamingData = (pr.get("streamingData") or {}) if isinstance(pr, dict) else {}
            printDBG("_real_extract: player client %s -> %s %s" % (clientLabel, status or "no status", self._describeStreams(streamingData)))
            if cname == "7" and streamingData and not streamingData.get("hlsManifestUrl") and \
                    (pr.get("videoDetails", {}).get("isLive") or "direct[0] cipher[0]" in self._describeStreams(streamingData)):
                # SABR only, or a running live stream in single fragments: not playable here
                continue
            if streamingData:
                player_response = pr
                if cname == "7":
                    playerUrl = tvPlayerUrl
                break
            if status in ("LOGIN_REQUIRED", "ERROR", "UNPLAYABLE", "AGE_VERIFICATION_REQUIRED"):
                player_response = pr
                # the first refusal is the real one: the TV client answers "The page needs to be reloaded" whatever the cause
                ageReason = ageReason or pr.get("playabilityStatus", {}).get("reason", "")
                printDBG("_real_extract: player client %s reason: %s" % (clientLabel, pr.get("playabilityStatus", {}).get("reason", "")))
                reason = (pr.get("playabilityStatus", {}).get("reason", "") or "").lower()
                loginRequired = loginRequired or status == "LOGIN_REQUIRED"
                if status == "LOGIN_REQUIRED" and ("bot" in reason or "sign in to confirm" in reason):
                    # YouTube's "sign in to confirm you're not a bot" wall.
                    # It can hit one client and spare the other, so the rest
                    # of the short list still gets its one try each; the
                    # watch page is gated the same way and is skipped.
                    botWalled = True

        # last resort: the watch page's ytInitialPlayerResponse (its URLs
        # need sig + nsig descrambling, so worse quality, but sometimes the
        # only thing left) - skip it when we're already bot-walled, it is
        # gated too and only adds another flagged request
        if not botWalled and not (player_response and player_response.get("streamingData")):
            sts, wp = self.cm.getPage("https://www.youtube.com/watch?v=%s&bpctr=9999999999&has_verified=1&" % video_id)
            if sts:
                wr = self._extract_yt_initial_variable(wp, self._YT_INITIAL_PLAYER_RESPONSE_RE, video_id, "initial player response")
                if wr and wr.get("streamingData"):
                    player_response = wr
                    # the page's own addresses can only be solved when it uses the "tcl" player itself
                    timestamp, pagePlayerUrl = CYTPlayerSolver.getPlayerInfo(wp)
                    playerUrl = pagePlayerUrl if timestamp and '"STS":%s' % timestamp in wp else ""

        if not (player_response and player_response.get("streamingData")):
            # nothing playable - almost always an age / sign-in wall, which
            # no anonymous YouTube client can pass any more
            SetIPTVPlayerLastHostError(ageReason or _("This video requires you to sign in to a YouTube account."))

        return isGoogleDoc, video_id, sts, playerUrl, player_response, cookieFile

    def _extractFormatUrls(self, player_response, video_info, video_id, allowVP9):
        # Returns (video_url_list, is_m3u8) built from streamingData's
        # formats/adaptiveFormats, or from the HLS manifest instead when it's
        # a live broadcast or nothing else was playable.
        url_map = {}
        audio_tracks = {}
        video_url_list = {}

        try:
            is_m3u8 = "no"
            streaming_data = player_response.get("streamingData", {}) or {}
            # some clients (TVHTML5, a few age/members responses) return only
            # adaptiveFormats and no muxed "formats" list at all
            url_data_str = list(streaming_data.get("formats", []) or [])
            url_data_str += list(streaming_data.get("adaptiveFormats", []) or [])
            # mime type, size and bitrate per itag: the player's DASH manifest of a video with several audio languages
            self._formatInfo = {}
            for url_data in url_data_str:
                if url_data.get("itag"):
                    self._formatInfo[str(url_data["itag"])] = {"mime": url_data.get("mimeType", ""), "width": url_data.get("width", 0),
                                                               "height": url_data.get("height", 0), "bandwidth": url_data.get("bitrate", 0)}

            for url_data in url_data_str:

                printDBG(str(url_data))

                if not url_data.get("url"):
                    # SABR only, or a signatureCipher _solveStreamUrls could not resolve
                    continue
                url_item = {"url": url_data["url"]}

                track = url_data.get("audioTrack") or {}
                if track.get("id"):
                    # one itag per language (a dubbed video has itag 140 in every language): collected, one is picked below
                    url_item.update(self._audioTrackInfo(url_data, url_item["url"]))
                    audio_tracks.setdefault(str(url_data["itag"]), []).append(url_item)
                    continue
                url_map[str(url_data["itag"])] = url_item
            for itag, tracks in audio_tracks.items():
                url_map[itag] = self._pickAudioTrack(tracks)
            video_url_list = self._get_video_url_list(url_map, allowVP9)
        except Exception:
            printExc()

        # A currently-running live stream is served as server-side fragmented
        # DASH from googlevideo - a plain GET of those adaptiveFormats URLs
        # yields a stream exteplayer3/ffmpeg cannot demux (and the merge://
        # A/V downloader only ever grabs one fragment), so for a live video
        # the HLS manifest is the only thing that actually plays. Prefer it
        # even though adaptiveFormats are present. isLive is only set while
        # the broadcast is live; a finished stream's VOD has isLive absent
        # and keeps the normal DASH path.
        is_live = bool(video_info.get("isLive"))
        manifest_url = player_response.get("streamingData", {}).get("hlsManifestUrl")
        if manifest_url and (not video_url_list or is_live):
            manifest_url = _unquote(manifest_url, None)
            hls_url_list = self._extract_hls_variants(manifest_url, allowVP9)
            if not hls_url_list:
                hls_url_list = self._get_video_url_list(self._extract_from_m3u8(manifest_url, video_id), allowVP9)
            if hls_url_list:
                is_m3u8 = "yes"
                video_url_list = hls_url_list

        return video_url_list, is_m3u8

    @staticmethod
    def _audioTrackInfo(url_data, url):
        # language ("en-US.4" -> "en"), name ("English (US) (Original)") and role of a multi-language audio format:
        # xtags in its URL say acont=original / dubbed / dubbed-auto / descriptive (and drc=1 for the volume-levelled copy)
        track = url_data.get("audioTrack") or {}
        xtags = _unquote(ph.search(url, r"[?&]xtags=([^&]+)")[0] or "", None)
        role = ph.search(xtags, r"acont=([a-z-]+)")[0]
        if not role and "(Original)" in track.get("displayName", ""):
            role = "original"
        return {"audio_lang": track["id"].split(".")[0].split("-")[0].lower(), "audio_label": track.get("displayName", ""),
                "audio_role": role, "audio_default": bool(track.get("audioIsDefault")),
                "audio_drc": bool(url_data.get("isDrc")) or "drc=1" in xtags}

    def _pickAudioTrack(self, tracks):
        # the language of one audio itag after "Audio track" in the YouTube settings: the original, or the box language
        # where YouTube has it (else the original); never the volume-levelled (DRC) or audio-description copy while
        # another one exists. The other one of the two (box language / original) goes along as extra_audios: a download
        # takes it as a second track when "All audio tracks ... into the file" is on (MergeDownloader)
        try:
            from Components.config import config
            pref = config.plugins.iptvplayer.ytAudioLang.value
        except Exception:
            pref = "original"
        boxLang = (GetDefaultLang() or "").lower()
        plain = [t for t in tracks if not t["audio_drc"] and t["audio_role"] != "descriptive"] or tracks

        def first(cond):
            for t in plain:
                if cond(t):
                    return t
            return None

        original = first(lambda t: t["audio_role"] == "original")
        inBoxLang = first(lambda t: t["audio_lang"] == boxLang and t["audio_role"] == "original") or first(lambda t: t["audio_lang"] == boxLang)
        fallback = original or first(lambda t: t["audio_default"]) or plain[0]
        if pref == "system":
            chosen, other = inBoxLang or fallback, original
        else:
            chosen, other = fallback, inBoxLang
        chosen = dict(chosen)
        if other and other["audio_lang"] != chosen["audio_lang"]:
            chosen["extra_audios"] = [{"url": other["url"], "lang": other["audio_lang"], "title": other["audio_label"]}]
        # playback (exteplayer3): the chosen track first, then the original, box language, English and YouTube's default
        # as DASH audio tracks to switch in the player's audio menu (YouTubeParser -> iptv_player_audios); one per language
        audios, langs = [], set()
        for t in [chosen, original, inBoxLang, first(lambda t: t["audio_lang"] == "en"), first(lambda t: t["audio_default"])]:
            if t and t["audio_lang"] not in langs and len(audios) < 4:
                langs.add(t["audio_lang"])
                audios.append({"url": t["url"], "lang": t["audio_lang"], "title": t["audio_label"]})
        if len(audios) > 1:
            chosen["player_audios"] = audios
        printDBG("YoutubeIE._pickAudioTrack %d tracks, pref[%s] box[%s] -> %s, extra %s" % (
            len(tracks), pref, boxLang, chosen["audio_label"], [e["title"] for e in chosen.get("extra_audios", [])]))
        return chosen

    def _solveStreamUrls(self, streamingData, playerUrl):
        # Web / TV client formats: puts the solved "n" and signature into every address, in place. A format that could
        # not be solved is dropped (googlevideo would refuse it). False when nothing is left to play.
        formats = []
        nList = []
        sigList = []
        for key in ("formats", "adaptiveFormats"):
            for item in streamingData.get(key) or []:
                url = item.get("url") or ""
                sig, sigParam = "", ""
                if not url:
                    cipher = dict(urllib.parse.parse_qsl(ensure_str(item.get("signatureCipher") or item.get("cipher") or "")))
                    url, sig, sigParam = cipher.get("url", ""), cipher.get("s", ""), cipher.get("sp", "signature")
                nParam = _unquote(ph.search(url, r"[?&]n=([^&]+)")[0])
                if nParam and nParam not in nList:
                    nList.append(nParam)
                if sig and sig not in sigList:
                    sigList.append(sig)
                formats.append((item, url, nParam, sig, sigParam))
        nSolved, sigSolved = {}, {}
        if nList or sigList:
            nSolved, sigSolved = CYTPlayerSolver(self.cm).solve(playerUrl, nList, sigList)
        count = 0
        for item, url, nParam, sig, sigParam in formats:
            item.pop("url", None)
            if not url or (nParam and not nSolved.get(nParam)) or (sig and not sigSolved.get(sig)):
                continue
            if nParam:
                url = re.sub(r"([?&]n=)[^&]+", lambda m: m.group(1) + urllib.parse.quote(nSolved[nParam], safe=""), url)
            if sig:
                url += "&%s=%s" % (sigParam, urllib.parse.quote(sigSolved[sig], safe=""))
            item["url"] = url
            count += 1
        printDBG("YoutubeIE._solveStreamUrls n[%d/%d] signatures[%d/%d] formats[%d/%d]" % (len(nSolved), len(nList), len(sigSolved), len(sigList), count, len(formats)))
        return count > 0 or bool(streamingData.get("hlsManifestUrl"))

    def _buildResults(self, video_id, player_response, video_url_list, video_duration, is_m3u8, isGoogleDoc, cookieHeader):
        caption_tracks = self._extract_caption_tracks(video_id, player_response)
        manual_sub_tracks = self._caption_tracks_to_subs(caption_tracks, False)
        sub_tracks = manual_sub_tracks + self._caption_tracks_to_subs(caption_tracks, True, start_idx=len(manual_sub_tracks))
        results = []
        for format_param, url_item in video_url_list:
            # Extension
            # an HLS variant of _extract_hls_variants brings its own (itags like 300 / 301 are in neither table)
            video_extension = url_item.get("ext") or self._video_extensions.get(format_param, "flv")
            video_format = url_item.get("format") or self._video_dimensions.get(format_param, "???")
            video_real_url = url_item["url"]
            if len(sub_tracks):
                video_real_url = strwithmeta(video_real_url, {"external_sub_tracks": sub_tracks})
            if isGoogleDoc:
                video_real_url = strwithmeta(video_real_url, {"Cookie": cookieHeader})

            results.append(
                {
                    "id": video_id,
                    "itag": format_param,
                    "url": video_real_url,
                    "uploader": "",
                    "title": "",
                    "ext": video_extension,
                    "format": video_format,
                    "thumbnail": "",
                    "duration": video_duration,
                    "player_url": "",
                    "m3u8": is_m3u8,
                }
            )
            # a multi-language audio format (_pickAudioTrack): its language / name and the second track for a download
            for key in ("audio_lang", "audio_label", "extra_audios", "player_audios"):
                if url_item.get(key):
                    results[-1][key] = url_item[key]
            if is_m3u8 != "yes" and getattr(self, "_formatInfo", {}).get(str(format_param)):
                results[-1]["dash_info"] = self._formatInfo[str(format_param)]

        return results

    def _extract_hls_variants(self, manifest_url, allowVP9=False):
        # every variant of the live master by its RESOLUTION / FRAME-RATE / CODECS instead of the itag list:
        # 720p60 / 1080p60 come as itag 300 / 301 (and newer ones), which _get_video_url_list dropped - a 60 fps
        # live stream stopped at 480p (itag 94). A variant with a separate AUDIO rendition becomes a merge://
        # link (getDirectM3U8Playlist). One link per height: 60 fps first, then AVC (VP9 only when allowed, AV1
        # never - boxes do not decode it), then the higher bitrate. The label "<height>p" is what
        # YouTubeParser._filterFormatLists accepts for HLS.
        variants = []
        for item in getDirectM3U8Playlist(manifest_url, checkExt=False):
            height = min(item.get("width") or 0, item.get("height") or 0) or item.get("height") or 0
            if not height:
                continue
            codecs = set((item.get("codecs") or "").lower().split(","))
            if "av01" in codecs:
                continue
            isVP9 = bool(codecs & set(("vp09", "vp9")))
            if isVP9 and not allowVP9:
                continue
            url = item["url"]
            fps = ph.search(item.get("name", ""), r" ([0-9.]+)fps")[0]
            videoUrl = url.meta.get("video_url", "") if str(url).startswith("merge://") else url
            itag = self._search_regex(r"/itag/(\d+)/", str(videoUrl), "itag", default="")
            label = "%dp" % height
            key = (height, 1 if fps and float(fps) > 35 else 0, 0 if isVP9 else 1, int(item.get("bitrate") or 0))
            variants.append((key, itag or label, {"url": url, "ext": "mp4", "format": label}))
        variants.sort(key=lambda x: x[0], reverse=True)
        result = []
        seen = set()
        for key, itag, url_item in variants:
            if url_item["format"] not in seen:
                seen.add(url_item["format"])
                result.append((itag, url_item))
        printDBG("YoutubeIE._extract_hls_variants %s" % [(itag, url_item["format"]) for itag, url_item in result])
        return result

    def _extract_from_m3u8(self, manifest_url, video_id):
        url_map = {}

        def _get_urls(_manifest):
            lines = _manifest.split("\n")
            urls = [l for l in lines if l and not l.startswith("#")]
            return urls

        sts, manifest = self.cm.getPage(manifest_url)
        if not sts:
            return url_map
        for format_url in _get_urls(manifest):
            itag = self._search_regex(r"itag/(\d+?)/", format_url, "itag", default="")
            if itag:
                url_map[itag] = {"url": format_url}
        return url_map

    def _search_regex(self, pattern, string, name, default=None, fatal=True, flags=0):
        compiled_regex_type = type(re.compile(""))
        mobj = None
        if isinstance(pattern, (str, compiled_regex_type)):
            mobj = re.search(pattern, string, flags)
        else:
            for p in pattern:
                mobj = re.search(p, string, flags)
                if mobj:
                    break

        if mobj:
            # return the first matching group
            return next(g for g in mobj.groups() if g is not None)
        elif default is not None:
            return default
        elif fatal:
            raise Exception("Unable to extract %s" % name)
        else:
            printDBG("unable to extract %s" % name)
            return None

    def _get_video_url_list(self, url_map, allowVP9=False):
        format_list = list(self._available_formats_prefer_free)  # available_formats
        if allowVP9:
            format_list.extend(["313", "315", "271"])
        existing_formats = [x for x in format_list if x in url_map]

        return [(f, url_map[f]) for f in existing_formats]  # All formats
