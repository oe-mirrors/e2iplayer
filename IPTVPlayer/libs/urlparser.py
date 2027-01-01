# -*- coding: utf-8 -*-
from ast import literal_eval
import base64
from binascii import hexlify, unhexlify
import codecs
from hashlib import md5, sha256
from json import JSONDecoder
import os
from random import choice as random_choice, randint, uniform
import re
import string
import struct
import subprocess
import threading
import time
import zlib
from os import urandom
from Components.config import config
from Screens.MessageBox import MessageBox
from Plugins.Extensions.IPTVPlayer.components.asynccall import MainSessionWrapper
from Plugins.Extensions.IPTVPlayer.components.captcha_helper import CaptchaHelper
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import GetIPTVNotify, GetIPTVSleep, SetIPTVPlayerLastHostError, TranslateTXT as _
from Plugins.Extensions.IPTVPlayer.iptvdm.iptvdh import DMHelper
from Plugins.Extensions.IPTVPlayer.libs import curlimpersonate, hostererrors, ph, pyaes, torrserver  # fix 071026: curlimpersonate (parserVIDZY)
from Plugins.Extensions.IPTVPlayer.libs.aesgcm import python_aesgcm
from Plugins.Extensions.IPTVPlayer.libs.e2ijson import loads as json_loads, dumps as json_dumps
from Plugins.Extensions.IPTVPlayer.libs.ecdsa import NIST256p as ECDSA_NIST256p, SigningKey as ECDSA_SigningKey
from Plugins.Extensions.IPTVPlayer.libs.jsunpack import get_packed_data
from Plugins.Extensions.IPTVPlayer.libs.pCommon import common
from Plugins.Extensions.IPTVPlayer.libs.secretbox import secretbox as nacl_secretbox
from Plugins.Extensions.IPTVPlayer.libs.subtitlesmatch import langCode, normalizeTitle
from Plugins.Extensions.IPTVPlayer.libs.torrserver import isTorrentLink
from Plugins.Extensions.IPTVPlayer.libs.urlparserhelper import altchaPayload, captchaParser, decorateUrl, extePlayer3PlaysAnyHls, getDirectM3U8Playlist, getImpersonateM3U8Playlist, getMPDLinksWithMeta, localPlaylistUrl, requireDownloaderForDisguisedHls, unpackJSPlayerParams, VIDUPME_decryptPlayerParams, safeEvalExpression
from Plugins.Extensions.IPTVPlayer.libs.youtube_dl.utils import clean_html
from Plugins.Extensions.IPTVPlayer.p2p3.manipulateStrings import ensure_binary, ensure_str
from Plugins.Extensions.IPTVPlayer.p2p3.pVer import isPY2
from Plugins.Extensions.IPTVPlayer.p2p3.UrlLib import urllib_quote, urllib_unquote, urllib_urlencode
from Plugins.Extensions.IPTVPlayer.p2p3.UrlParse import parse_qs, urljoin, urlparse
from Plugins.Extensions.IPTVPlayer.tools.e2ijs import QJS_PATH, js_execute, js_execute_ext, quickjs_available
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import CSelOneLink, GetCookieDir, GetJSCacheDir, GetJSScriptFile, GetTmpDir, Which, b64urlEncode, printDBG, printExc, rm
from Plugins.Extensions.IPTVPlayer.tools.iptvtypes import strwithmeta

if not isPY2():
    basestring = str
    xrange = range

# players whose domain rotates: found by the shape of their url when the domain is not in the host map
# (Collaps / HDVB: vid<n>.<domain>/movie|serial/<hash>/iframe)
COLLAPS_IFRAME_RE = re.compile(r"^https?://vid\d*\.[^/]+/(?:movie|serial)/[0-9a-f]+/iframe")

# parserFASTPLAY: local playlists of the last played title in the temp folder (removed when the next one starts)
FASTPLAY_TMP_PREFIX = "fastplay_"


def generate_vrf(movie_id, user_id):
    key = sha256(user_id.encode("utf-8")).digest()
    aes = pyaes.AESModeOfOperationCBC(key, iv=b"\x00" * 16)
    p_len = 16 - len(movie_id) % 16
    plaintext = movie_id + chr(p_len) * p_len
    ciphertext = aes.encrypt(plaintext)
    encoded = base64.b64encode(ciphertext).decode()
    url_safe = encoded.replace("+", "-").replace("/", "_").replace("=", "")
    return url_safe


def rc4(cipher_text, key):
    def compat_ord(c):
        return ord(c) if isinstance(c, str) else c

    res = ensure_binary("")
    cipher_text = base64.b64decode(cipher_text)
    key_len = len(key)
    S = list(range(256))
    j = 0
    for i in range(256):
        j = (j + S[i] + ord(key[i % key_len])) % 256
        S[i], S[j] = S[j], S[i]
    i = 0
    j = 0
    for m in range(len(cipher_text)):
        i = (i + 1) % 256
        j = (j + S[i]) % 256
        S[i], S[j] = S[j], S[i]
        k = S[(S[i] + S[j]) % 256]
        res += struct.pack("B", k ^ compat_ord(cipher_text[m]))
    return ensure_str(res)


def random_seed(length=10, data=""):
    return data + "".join(random_choice(string.ascii_letters + string.digits) for x in range(length))


def girc(data, url, co=None):
    cm = common()
    hdrs = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:138.0) Gecko/20100101 Firefox/138.0", "Referer": url}
    rurl = "https://www.google.com/recaptcha/api.js"
    aurl = "https://www.google.com/recaptcha/api2"
    key = re.search(r'(?:src="{0}\?.*?render|data-sitekey)="?([^"]+)'.format(rurl), data)
    if key:
        if co is None:
            co = base64.b64encode((url[:-1] + ":443").encode()).replace(b"=", b"")
        key = key.group(1)
        rurl = "{0}?render={1}".format(rurl, key)
        sts, data = cm.getPage(rurl, {"header": hdrs})
        if not sts:
            return ""
        v = re.findall("releases/([^/]+)", data)
        v = v[0]
        rdata = {"ar": 1, "k": key, "co": co, "hl": "en", "v": v, "size": "invisible", "cb": "123456789"}
        sts, data = cm.getPage("{0}/anchor?{1}".format(aurl, urllib_urlencode(rdata)), {"header": hdrs})
        if not sts:
            return ""
        rtoken = re.search('recaptcha-token.+?="([^"]+)', data)
        pdata = {"v": v, "reason": "q", "k": key, "c": rtoken.group(1), "sa": "", "co": co}
        hdrs.update({"Referer": aurl})
        sts, data = cm.getPage("{0}/reload?k={1}".format(aurl, key), {"header": hdrs}, pdata)
        if not sts:
            return ""
        gtoken = re.search('rresp","([^"]+)', data)
        if gtoken:
            return gtoken.group(1)
    return ""


def cryptoJSAesDecrypt(encrypted, passphrase):
    # CryptoJS.AES.decrypt(<JSON {ct, iv, s}>, passphrase): OpenSSL EVP_BytesToKey (MD5) -> AES-256-CBC, PKCS#7;
    # the plain text, None when the passphrase does not fit
    try:
        # only the 32 key bytes are derived - the IV comes with the data
        salt, password, key, prev = unhexlify(encrypted["s"]), ensure_binary(passphrase), b"", b""
        while len(key) < 32:
            prev = md5(prev + password + salt).digest()
            key += prev
        decrypter = pyaes.Decrypter(pyaes.AESModeOfOperationCBC(key[:32], unhexlify(encrypted["iv"])))
        plain = decrypter.feed(base64.b64decode(encrypted["ct"]))
        return ensure_str(plain + decrypter.feed())
    except Exception:
        return None


class urlparser:
    def __init__(self):
        self.cm = common()
        self.pp = pageParser()
        self.hostMap = {
            "0gomovies.beer": self.pp.parserHQQ,  # add 061026
            "19turanosephantasia.com": self.pp.parserVOESX,  # add 061026
            "1azayf9w.xyz": self.pp.parserBYSE,
            "1fichier.com": self.pp.parser1FICHIERCOM,
            "1vid.xyz": self.pp.parserJWPLAYER,
            "20demidistance9elongations.com": self.pp.parserVOESX,  # add 061026
            "2embed.cc": self.pp.parser2EMBED,  # add 211126 (filma365: server list, StreamWish first)
            "30sensualizeexpression.com": self.pp.parserVOESX,  # add 061026
            "321naturelikefurfuroid.com": self.pp.parserVOESX,  # add 061026
            "35volitantplimsoles5.com": self.pp.parserVOESX,  # add 061026
            "360.yandex.ru": self.pp.parserYANDEXDISK,
            "449unceremoniousnasoseptal.com": self.pp.parserVOESX,  # add 061026
            "4yftwvrdz7.sbs": self.pp.parserJWPLAYER,
            "6sfkrspw4u.sbs": self.pp.parserJWPLAYER,  # add 061026
            "71stream.one": self.pp.parserR2EMBED,  # add 031026
            "745mingiestblissfully.com": self.pp.parserVOESX,  # add 061026
            "74k.io": self.pp.parserJWPLAYER,  # add 071026 (74k.io/e/<id>, packed StreamWish player, xtapes)
            "81u6xl9d.xyz": self.pp.parserBYSE,
            "88z.io": self.pp.parserSBS,  # add 071026 (88z.io/#<id>, xtapes)
            "96ar.com": self.pp.parserBYSE,
            # a
            "abkrzkr.sbs": self.pp.parserJWPLAYER,  # add 061026
            "abkrzkz.sbs": self.pp.parserJWPLAYER,  # add 061026
            "abstream.to": self.pp.parserJWPLAYER,  # add 041026
            "abysscdn.com": self.pp.parserABYSS,
            "abyssplayer.com": self.pp.parserABYSS,
            "adblocktape.wiki": self.pp.parserSTREAMTAPE,
            "adrianmissionminute.com": self.pp.parserVOESX,  # add 061026
            "advertape.net": self.pp.parserSTREAMTAPE,  # add 061026
            "advtpe.com": self.pp.parserSTREAMTAPE,  # add 061026
            "afguti.com": self.pp.parserABYSS,  # add 151126 (filmoton)
            "aflamy.pro": self.pp.parserALBAPLAYER,  # add 091026
            "agbsb.com": self.pp.parserSTREAMUP,
            "aiavh.com": self.pp.parserJWPLAYER,
            "ajmidyad.sbs": self.pp.parserJWPLAYER,  # add 061026
            "ajmidyadfihayh.sbs": self.pp.parserJWPLAYER,  # add 061026
            "alhayabambi.sbs": self.pp.parserJWPLAYER,  # add 061026
            "alions.pro": self.pp.parserJWPLAYER,  # add 061026
            "all3do.com": self.pp.parserDOOD,
            "alleneconomicmatter.com": self.pp.parserVOESX,  # add 061026
            "allisonargueworker.com": self.pp.parserVOESX,  # add 151226
            "anafast.cyou": self.pp.parserJWPLAYER,
            "anafast.online": self.pp.parserJWPLAYER,  # add 061026
            "anafast.org": self.pp.parserJWPLAYER,  # add 061026
            "anafast.space": self.pp.parserJWPLAYER,  # add 101026 (krmzy / anaplayer servers)
            "anafasts.com": self.pp.parserJWPLAYER,  # add 061026
            "anaplayer.online": self.pp.parserALBAPLAYER,  # add 031026 (w.anaplayer.online/albaplayer/<slug>/)
            "andromedans.live": self.pp.parserANDROMEDANS,  # add 051226 (iframe.andromedans.live, megakino)
            "anime4low.sbs": self.pp.parserJWPLAYER,
            "anime4up": self.pp.parserANIME4UP,  # add 111226 (hostanimeup sets host_name - the player domain changes)
            "anime7u.com": self.pp.parserJWPLAYER,  # add 061026
            "ankrzkz.sbs": self.pp.parserJWPLAYER,  # add 061026
            "ankrznm.sbs": self.pp.parserJWPLAYER,  # add 061026
            "ano.cx": self.pp.parserSTREAMUP,  # add 061026
            "anonmp4.art": self.pp.parserANONMP4,  # add 061026
            "anonmp4.help": self.pp.parserANONMP4,
            "anonstream.co": self.pp.parserJWPLAYER,  # add 211126 (3seq, moflixstream)
            "antecoxalbobbing1010.com": self.pp.parserVOESX,  # add 061026
            "anthra.to": self.pp.parserANTHRA,  # add 121226 (player.anthra.to, onionplay "AnThra")
            "antiadtape.com": self.pp.parserSTREAMTAPE,
            "apinchcaseation.com": self.pp.parserVOESX,  # add 061026
            "arabveturk.com": self.pp.parserJWPLAYER,
            "archive.org": self.pp.parserARCHIVEORG,
            "arianathankspecial.com": self.pp.parserVOESX,  # add 171126
            "ashleyhardat.com": self.pp.parserVOESX,  # add 271026
            "ashortl.ink": self.pp.parserVIDMOLYME,
            "asianembed.cam": self.pp.parserSBS,  # add 061026
            "asnwish.com": self.pp.parserJWPLAYER,
            "atabkhha.sbs": self.pp.parserJWPLAYER,  # add 061026
            "atabknha.sbs": self.pp.parserJWPLAYER,  # add 061026
            "atabknhk.sbs": self.pp.parserJWPLAYER,  # add 061026
            "atabknhs.sbs": self.pp.parserJWPLAYER,  # add 061026
            "audaciousdefaulthouse.com": self.pp.parserVOESX,  # add 061026
            "audinifer.com": self.pp.parserJWPLAYER,  # add 061026 (StreamWish mirror, e.g. pornbusy)
            "availedsmallest.com": self.pp.parserVOESX,  # add 061026
            "awish.pro": self.pp.parserJWPLAYER,
            "azipcdn.com": self.pp.parserJWPLAYER,  # add 061026
            # b
            "bbc.co.uk": self.pp.parserBBC,
            "bestwish.lol": self.pp.parserJWPLAYER,
            "bgwp.cc": self.pp.parserJWPLAYER,
            "bigclatterhomesguideservice.com": self.pp.parserVOESX,  # add 061026
            "bigshare.io": self.pp.parserJWPLAYER,
            "bigwarp.art": self.pp.parserJWPLAYER,
            "bigwarp.cc": self.pp.parserJWPLAYER,
            "bigwarp.io": self.pp.parserJWPLAYER,
            "bigwarp.pro": self.pp.parserJWPLAYER,
            "bigwings.io": self.pp.parserJWPLAYER,
            "bingezove.com": self.pp.parserJWPLAYER,
            "bitchute.com": self.pp.parserBITCHUTE,  # add 241026
            "boonlessbestselling244.com": self.pp.parserVOESX,  # add 061026
            "boosteradx.online": self.pp.parserBYSE,
            "bradleyviewdoctor.com": self.pp.parserVOESX,  # add 061026
            "brightmindwave.com": self.pp.parserHQQ,  # add 061026
            "brittanytotalunder.com": self.pp.parserVOESX,  # add 010127 (filmclub)
            "brittneystandardwestern.com": self.pp.parserVOESX,  # add 061026
            "brucevotewithin.com": self.pp.parserVOESX,  # add 061026
            "btg549.filmoviplex.com": self.pp.parserABYSS,
            "bufsao.com": self.pp.parserSTREAMUP,  # add 271026
            "byse.sx": self.pp.parserBYSE,
            "bysebuho.com": self.pp.parserBYSE,
            "bysedikamoum.com": self.pp.parserBYSE,
            "bysefujedu.com": self.pp.parserBYSE,
            "bysejikuar.com": self.pp.parserBYSE,
            "bysekoze.com": self.pp.parserBYSE,
            "byselapuix.com": self.pp.parserBYSE,
            "byseqekaho.com": self.pp.parserBYSE,
            "byseraguci.com": self.pp.parserBYSE,
            "bysesayeveum.com": self.pp.parserBYSE,
            "bysesukior.com": self.pp.parserBYSE,
            "bysetayico.com": self.pp.parserBYSE,
            "bysevepoin.com": self.pp.parserBYSE,
            "bysewihe.com": self.pp.parserBYSE,
            "bysezejataos.com": self.pp.parserBYSE,
            "bysezoxexe.com": self.pp.parserBYSE,
            # c
            "callistanise.com": self.pp.parserJWPLAYER,
            "caseyimpactstation.com": self.pp.parserVOESX,  # add 061026
            "caseyseemavoid.com": self.pp.parserVOESX,  # add 211126 (wiflix)
            "casthq.to": self.pp.parserJWPLAYER,  # add 061026
            "cd189tryo7.sbs": self.pp.parserJWPLAYER,  # add 061026
            "cda.pl": self.pp.parserCDA,
            "cdn-vids.xyz": self.pp.parserVIDSP,  # add 091026 (vidsp.net's HLS CDN, sNN.cdn-vids.xyz/hls2/...)
            "cdn1.site": self.pp.parserJWPLAYER,
            "cdnplus.org": self.pp.parserJWPLAYER,  # add 061026 (shooflive)
            "cdnplus.sbs": self.pp.parserJWPLAYER,  # add 031026
            "cdnplus.space": self.pp.parserJWPLAYER,
            "cdnwish.com": self.pp.parserJWPLAYER,
            "charlestoughrace.com": self.pp.parserVOESX,  # add 061026
            "christopheruntilpoint.com": self.pp.parserVOESX,  # add 061026
            "chromotypic.com": self.pp.parserVOESX,  # add 061026
            "chuckle-tube.com": self.pp.parserVOESX,
            "chunkzer.com": self.pp.parserCHUNKZER,  # add 010127
            "cilootv.store": self.pp.parserJWPLAYER,  # add 061026
            "cimanowtv.com": self.pp.parserCIMANOWTV,  # add 111026
            "cindyeyefinal.com": self.pp.parserVOESX,  # add 061026
            "cinegrab.com": self.pp.parserBYSE,
            "cinemar.cc": self.pp.parserCINEMAR,  # add 061126
            "cinemathek.online": self.pp.parserJWPLAYER,  # add 061026
            "claireguessthousand.com": self.pp.parserVOESX,  # add 211026
            "cloud.mail.ru": self.pp.parserCOUDMAILRU,
            "cloudorchestranova.com": self.pp.parserVIDSRC,
            "content.st": self.pp.parserCONTENTST,  # add 211126 (moflixstream)
            "coolciima.online": self.pp.parserJWPLAYER,  # add 061026
            "counterclockwisejacky.com": self.pp.parserVOESX,  # add 061026
            "coverapi.store": self.pp.parserCOVERAPI,
            "crownmakermacaronicism.com": self.pp.parserVOESX,  # add 061026
            "crystaltreatmenteast.com": self.pp.parserVOESX,  # add 061026
            "csst.online": self.pp.parserSST,
            "cyamidpulverulence530.com": self.pp.parserVOESX,  # add 061026
            "cybervynx.com": self.pp.parserJWPLAYER,
            "czzbgnw.com": self.pp.parserSTREAMUP,  # add 211126 (/api/stream like vidara, filmclub)
            # d
            "d-s.io": self.pp.parserDOOD,
            "d.arabseed.top": self.pp.parserJWPLAYER,  # 211126
            "d.tube": self.pp.parserDTUBE,  # add 241026 (docchi; play.d.tube via the parent domain)
            "d0000d.com": self.pp.parserDOOD,
            "d000d.com": self.pp.parserDOOD,
            "d000d.xyz": self.pp.parserDOOD,  # add 081026
            "d0o0d.com": self.pp.parserDOOD,
            "dai.ly": self.pp.parserDAILYMOTION,  # add 201126 (short links dai.ly/<id>)
            "dailymotion.com": self.pp.parserDAILYMOTION,
            "dancima.shop": self.pp.parserJWPLAYER,
            "darkibox.com": self.pp.parserJWPLAYER,
            "davioad.com": self.pp.parserJWPLAYER,
            "derricknationtop.com": self.pp.parserVOESX,  # add 211026
            "devideosrc.co": self.pp.parserMEINECLOUD,
            "dhcplay.com": self.pp.parserJWPLAYER,
            "dhtpre.com": self.pp.parserJWPLAYER,
            "dianaavoidthey.com": self.pp.parserVOESX,  # add 061026
            "diananatureforeign.com": self.pp.parserVOESX,  # add 061026
            "dingtezuni.com": self.pp.parserJWPLAYER,
            "dinisglows.com": self.pp.parserJWPLAYER,  # add 061026
            "dintezuvio.com": self.pp.parserJWPLAYER,
            "disk.yandex.com": self.pp.parserYANDEXDISK,
            "disk.yandex.ru": self.pp.parserYANDEXDISK,
            "dizipal": self.pp.parserDIZIPAL,  # add 141126 (hostdizipal sets host_name - the player domain changes)
            "dlions.pro": self.pp.parserJWPLAYER,  # add 061026
            "do0od.com": self.pp.parserDOOD,
            "do7go.com": self.pp.parserDOOD,
            "donaldlineelse.com": self.pp.parserVOESX,  # add 061026
            "dood.cx": self.pp.parserDOOD,
            "dood.la": self.pp.parserDOOD,
            "dood.li": self.pp.parserDOOD,
            "dood.pm": self.pp.parserDOOD,
            "dood.re": self.pp.parserDOOD,
            "dood.sh": self.pp.parserDOOD,
            "dood.so": self.pp.parserDOOD,
            "dood.stream": self.pp.parserDOOD,
            "dood.to": self.pp.parserDOOD,
            "dood.watch": self.pp.parserDOOD,
            "dood.wf": self.pp.parserDOOD,
            "dood.work": self.pp.parserDOOD,
            "dood.ws": self.pp.parserDOOD,
            "dood.yt": self.pp.parserDOOD,
            "doodcdn.io": self.pp.parserDOOD,
            "doodporn.xyz": self.pp.parserJWPLAYER,  # add 061026
            "doods.pro": self.pp.parserDOOD,
            "doods.to": self.pp.parserVEEV,
            "doodstream.co": self.pp.parserDOOD,
            "doodstream.com": self.pp.parserDOOD,
            "dooodster.com": self.pp.parserDOOD,
            "dooood.com": self.pp.parserDOOD,
            "doply.net": self.pp.parserDOOD,
            "dpstream.fyi": self.pp.parserJWPLAYER,
            "dr0pstream.com": self.pp.parserJWPLAYER,
            "drakkar.st": self.pp.parserDRAKKAR,
            "dropload.co": self.pp.parserJWPLAYER,
            "dropload.io": self.pp.parserJWPLAYER,
            "dropload.pro": self.pp.parserJWPLAYER,
            "dropload.tv": self.pp.parserJWPLAYER,
            "ds2play.com": self.pp.parserDOOD,
            "ds2video.com": self.pp.parserDOOD,
            "dsvplay.com": self.pp.parserDOOD,
            "dumbalag.com": self.pp.parserJWPLAYER,
            "dwish.pro": self.pp.parserJWPLAYER,  # add 061026
            "dzo.vidplayer.live": self.pp.parserSBS,  # add 061026
            # e
            "e4xb5c2xnz.sbs": self.pp.parserJWPLAYER,  # add 061026
            "earnvids.xyz": self.pp.parserJWPLAYER,  # add 031026
            "eb8gfmjn71.sbs": self.pp.parserJWPLAYER,
            "edbrdl7pab.sbs": self.pp.parserJWPLAYER,
            "edwardarriveoften.com": self.pp.parserVOESX,  # add 061026
            "eghjrutf.sbs": self.pp.parserJWPLAYER,  # add 061026
            "eghzrutw.sbs": self.pp.parserJWPLAYER,  # add 061026
            "egsyxurh.sbs": self.pp.parserJWPLAYER,  # add 061026
            "egsyxutd.sbs": self.pp.parserJWPLAYER,  # add 061026
            "egtpgrvh.sbs": self.pp.parserJWPLAYER,
            "egybestvid.com": self.pp.parserJWPLAYER,  # add 211126 (egybest "CimaBox")
            "ellenpoliticalfollow.com": self.pp.parserVOESX,  # add 061026
            "embed.hamml.com": self.pp.parserVIDHLS,  # add 051226 (moviztime, a 302 to vidhls.com)
            "embed69.org": self.pp.parserEMBED69,  # add 241026
            "embedorigin.cc": self.pp.parserEMBEDORIGIN,  # add 211126 (moflixstream)
            "embedplay.upns.ink": self.pp.parserSBS,  # add 061026
            "embedplayabyss.top": self.pp.parserABYSS,
            "embedplayapiupn.upns.xyz": self.pp.parserSBS,  # add 061026
            "embedplaybyse.top": self.pp.parserBYSE,
            "embedsun.cc": self.pp.parserVIDMOLYME,  # add 091026 (vidmoly mirror: bflix, filmehd "Filesun")
            "embedwish.com": self.pp.parserJWPLAYER,
            "emmmmbed.com": self.pp.parserEMMMMBED,  # add 131126 (Turnstile gate, moiflix)
            "emturbovid.com": self.pp.parserJWPLAYER,
            "en.embedz.net": self.pp.parserJWPLAYER,
            "erikcoldperson.com": self.pp.parserVOESX,  # add 061026
            "eugenemakedraw.com": self.pp.parserVOESX,  # add 061026
            # f
            "f16px.com": self.pp.parserBYSE,
            "fastplay.mom": self.pp.parserFASTPLAY,  # add 191126 (setfilmizle "SetPlay")
            "fastream.to": self.pp.parserJWPLAYER,
            "fastvid.cam": self.pp.parserJWPLAYER,  # add 041026
            "fastvip.space": self.pp.parserJWPLAYER,  # add 081026
            "fdewsdc.sbs": self.pp.parserJWPLAYER,
            "fenixsite.rpmvid.com": self.pp.parserRPMSHARE,  # add 201226 (fenixsite, rpmshare panel)
            "fhjabs.com": self.pp.parserSTREAMUP,  # add 261126
            "figeterpiazine.com": self.pp.parserVOESX,  # add 061026
            "file-upload.com": self.pp.parserJWPLAYER,  # add 061026
            "file-upload.in": self.pp.parserJWPLAYER,  # add 061026
            "file-upload.org": self.pp.parserJWPLAYER,
            "filedecrypt.link": self.pp.parserSBS,  # add 061026
            "filefactory.com": self.pp.parserFILEFACTORYCOM,
            "filelions.co": self.pp.parserJWPLAYER,  # add 061026
            "filelions.com": self.pp.parserJWPLAYER,  # add 061026
            "filelions.live": self.pp.parserJWPLAYER,
            "filelions.online": self.pp.parserJWPLAYER,
            "filelions.site": self.pp.parserJWPLAYER,
            "filelions.to": self.pp.parserJWPLAYER,
            "filelions.xyz": self.pp.parserJWPLAYER,  # add 061026
            "filemoon.art": self.pp.parserBYSE,
            "filemoon.eu": self.pp.parserBYSE,
            "filemoon.link": self.pp.parserBYSE,
            "filemoon.nl": self.pp.parserBYSE,
            "filemoon.org": self.pp.parserFILEMOONORG,  # add 181026 (not byse: /<x>/<id>/embed with data-hls-url)
            "filehost.net": self.pp.parserFILEHOST,  # add 281226
            "filemoon.sx": self.pp.parserBYSE,
            "filemoon.to": self.pp.parserBYSE,
            "filemoon.wf": self.pp.parserBYSE,
            "fileone.tv": self.pp.parserFILEONETV,
            "filesunny-play.com": self.pp.parserFILESUNNY,  # add 201226 (fenixsite)
            "filewatch.space": self.pp.parserJWPLAYER,  # add 081026
            "film77.xyz": self.pp.parserJWPLAYER,  # add 131126 (packed jwplayer, brstej)
            "filmi9.upns.xyz": self.pp.parserSBS,  # add 061026
            "firefreestream.space": self.pp.parserFIRESTREAM,  # add 010127 (moflixstream; frstream.life goes there)
            "firestream.site": self.pp.parserFIRESTREAM,  # add 061026
            "firestream.to": self.pp.parserFIRESTREAM,
            "fittingcentermondaysunday.com": self.pp.parserVOESX,  # add 061026
            "fiuosba.com": self.pp.parserSTREAMUP,  # add 041026 - strmup mirror (mlblive)
            "flaswish.com": self.pp.parserJWPLAYER,
            "flimmer.rpmvip.com": self.pp.parserSBS,  # add 061026
            "flyf.lat": self.pp.parserFLYFILE,
            "flyfile.app": self.pp.parserFLYFILE,
            "forafile.com": self.pp.parserJWPLAYER,
            "fraudclatterflyingcar.com": self.pp.parserVOESX,  # add 061026
            "freedisc.pl": self.pp.parserFREEDISC,
            "frstream.life": self.pp.parserFIRESTREAM,  # add 041126
            "fsdcmo.sbs": self.pp.parserJWPLAYER,
            "fsprotect.link": self.pp.parserFSPROTECT,  # add 111226 (french-stream: Turnstile gate in front of the hosters)
            "fsst.online": self.pp.parserSST,
            "fviplions.com": self.pp.parserJWPLAYER,  # add 061026
            # g
            "gamoneinterrupted.com": self.pp.parserVOESX,  # add 061026
            "garylargeavailable.com": self.pp.parserVOESX,  # add 061026
            "gbadosadl.com": self.pp.parserSTREAMUP,  # add 091026 (coflix kokoflix grandline_go "Filmoon", /api/stream like vidara)
            "gbsagbo.com": self.pp.parserSTREAMUP,
            "generatesnitrosate.com": self.pp.parserVOESX,  # add 061026
            "gettapeads.com": self.pp.parserSTREAMTAPE,  # add 061026
            "ghbrisk.com": self.pp.parserJWPLAYER,
            "giobeqw.com": self.pp.parserSTREAMUP,  # add 111226
            "goodstream.one": self.pp.parserJWPLAYER,
            "goodstream.uno": self.pp.parserJWPLAYER,
            "goodstream.vip": self.pp.parserSTREAMCASH,
            "goofy-banana.com": self.pp.parserVOESX,
            "google.com": self.pp.parserGOOGLE,
            "goqbiqgfas.com": self.pp.parserSTREAMUP,  # add 111226
            "goubqq.com": self.pp.parserSTREAMUP,  # add 111226
            "govid.live": self.pp.parserGOVID,  # add 031026
            "govid.site": self.pp.parserJWPLAYER,
            "graceaddresscommunity.com": self.pp.parserVOESX,  # add 061026
            "gradehgplus.com": self.pp.parserJWPLAYER,  # add 061026
            "greaseball6eventual20.com": self.pp.parserVOESX,  # add 061026
            "gscdn.cam": self.pp.parserJWPLAYER,
            "gsfomqu.sbs": self.pp.parserJWPLAYER,  # add 061026
            "gsfqzmqu.sbs": self.pp.parserJWPLAYER,
            "guidon40hyporadius9.com": self.pp.parserVOESX,  # add 061026
            "gupload.site": self.pp.parserGUPLOAD,  # add 061026
            "gupload.xyz": self.pp.parserGUPLOAD,
            "guxhag.com": self.pp.parserJWPLAYER,  # add 061026
            "gvfiosuab.co": self.pp.parserSTREAMUP,  # add 271126
            "gvfiosuab.com": self.pp.parserSTREAMUP,  # add 101226
            # h
            "hailindihg.com": self.pp.parserJWPLAYER,  # add 061026
            "hanerix.com": self.pp.parserJWPLAYER,  # add 061026 (StreamWish mirror, e.g. pornbusy)
            "haxloppd.com": self.pp.parserJWPLAYER,
            "hayaatieadhab.sbs": self.pp.parserJWPLAYER,  # add 061026
            "hd-vk.com": self.pp.parserJWPLAYER,  # add 131126 (packed jwplayer, brstej)
            "hdbestvd.online": self.pp.parserJWPLAYER,
            "hdfilmcehennemi.mobi": self.pp.parserHDFILMCEHENNEMI,  # add 241026 (hdfilmcehennemi "Close" player)
            "hdfilmcehennemi.nl": self.pp.parserHDFILMCEHENNEMI,  # add 241026 (hdfilmcehennemi /rplayer/ "Rapidrame")
            "hdfilmcehennemi.ws": self.pp.parserHDFILMCEHENNEMI,  # add 241026 (redirects to the current domain)
            "hdsplay.xyz": self.pp.parserJWPLAYER,  # add 071026 (VidHide /v/ player, e.g. jetanimes)
            "hdsplay2.xyz": self.pp.parserBYSE,  # add 071026 (Byse /e/ player, e.g. jetanimes)
            "hdup1.com": self.pp.parserJWPLAYER,  # add 131126 (packed jwplayer, brstej)
            "hdup20.com": self.pp.parserJWPLAYER,  # add 131126 (packed jwplayer, brstej)
            "hdup400.com": self.pp.parserJWPLAYER,  # add 031026 (s1.hdup400.com via the parent domain)
            "heatherdiscussionwhen.com": self.pp.parserVOESX,  # add 061026
            "hexload.com": self.pp.parserHEXLOAD,
            "hexupload.net": self.pp.parserHEXLOAD,
            "hgbazooka.com": self.pp.parserJWPLAYER,  # add 061026
            "hgcloud.to": self.pp.parserJWPLAYER,
            "hglamioz.com": self.pp.parserJWPLAYER,  # add 061026 (StreamWish mirror, e.g. pornbusy)
            "hglink.to": self.pp.parserJWPLAYER,
            "hgplaycdn.com": self.pp.parserJWPLAYER,
            "hlsflast.com": self.pp.parserJWPLAYER,
            "hlsplayer.org": self.pp.parserJWPLAYER,
            "hlswish.com": self.pp.parserJWPLAYER,
            "host44.top": self.pp.parserHOST44,  # add 241026 (bajeczki.tv player)
            "housecardsummerbutton.com": self.pp.parserVOESX,  # add 061026
            "hqq.ac": self.pp.parserHQQ,
            "hqq.to": self.pp.parserHQQ,
            "hqq.tv": self.pp.parserHQQ,
            "hubcloud.ist": self.pp.parserHUBCLOUD,  # add 131126
            "hubcloud.mov": self.pp.parserHUBCLOUD,  # add 161126
            "hubcloud.one": self.pp.parserHUBCLOUD,  # add 131126 (-> hubcloud.ist -> hubcloud.pw)
            "hubcloud.pw": self.pp.parserHUBCLOUD,  # add 131126 (4khdhub)
            "hubdrive.blog": self.pp.parserHUBCLOUD,  # add 131126 (HubDrive /file/<id>, 4khdhub)
            "hubdrive.sbs": self.pp.parserHUBCLOUD,  # add 131126
            "hubdrive.space": self.pp.parserHUBCLOUD,  # add 131126 (-> hubdrive.tips -> hubdrive.sbs)
            "hubdrive.tips": self.pp.parserHUBCLOUD,  # add 131126 (-> hubdrive.sbs)
            # i
            "ianrequireadult.com": self.pp.parserVOESX,  # add 061026
            "iimag.top": self.pp.parserIIMAG,  # add 211126 (stardima: /embed2/?id=<hoster url>)
            "incvideo1.online": self.pp.parserSST,  # add 061026
            "iosbgaigo.com": self.pp.parserSTREAMUP,  # add 061026 (/api/stream like vidara, kokoflix redirect in movix)
            "iplayerhls.com": self.pp.parserJWPLAYER,
            "isbfga.online": self.pp.parserSTREAMUP,  # add 061026
            "isbfga.space": self.pp.parserSTREAMUP,  # add 061026
            "isbfga.store": self.pp.parserSTREAMUP,  # add 061026
            # j
            "jamesbornmain.com": self.pp.parserVOESX,  # add 061026
            "jamespatterncamera.com": self.pp.parserVOESX,  # add 271026
            "jamessoundcost.com": self.pp.parserVOESX,  # add 061026
            "jamiesamewalk.com": self.pp.parserVOESX,  # add 061026
            "jasminetesttry.com": self.pp.parserVOESX,  # add 061026
            "javggvideo.xyz": self.pp.parserJWPLAYER,  # add 061026
            "javlion.xyz": self.pp.parserJWPLAYER,  # add 061026
            "javplaya.com": self.pp.parserJWPLAYER,  # add 061026
            "javsw.me": self.pp.parserJWPLAYER,
            "jayservicestuff.com": self.pp.parserVOESX,  # add 061026
            "jeanprofessorcentral.com": self.pp.parserVOESX,  # add 061026
            "jefferycontrolmodel.com": self.pp.parserVOESX,  # add 061026
            "jennifercertaindevelopment.com": self.pp.parserVOESX,  # add 061026
            "jennifereconomicgive.com": self.pp.parserVOESX,  # add 061026
            "jeremyparticipantanything.com": self.pp.parserVOESX,  # add 061026
            "jessicachoosemake.com": self.pp.parserVOESX,  # add 061026
            "jessicayeahcatch.com": self.pp.parserVOESX,  # add 061026
            "jilliandescribecompany.com": self.pp.parserVOESX,  # add 061026
            "jodwish.com": self.pp.parserJWPLAYER,
            "johnalwayssame.com": self.pp.parserVOESX,  # add 061026
            "johnbeyondnation.com": self.pp.parserVOESX,  # add 061026
            "johnfullwonder.com": self.pp.parserVOESX,  # add 061026
            "jonathansociallike.com": self.pp.parserVOESX,  # add 061026
            "josephseveralconcern.com": self.pp.parserVOESX,  # add 061026
            "juliaeachsomeone.com": self.pp.parserVOESX,  # add 111226
            "juliewomanwish.com": self.pp.parserVOESX,  # add 061026
            "justupload.io": self.pp.parserJWPLAYER,
            # k
            "katherineschoolphone.com": self.pp.parserVOESX,  # add 061026
            "kathleenmemberhistory.com": self.pp.parserVOESX,  # add 061026
            "katomen.online": self.pp.parserJWPLAYER,  # add 061026
            "katomen.store": self.pp.parserJWPLAYER,  # add 061026
            "kellywhatcould.com": self.pp.parserVOESX,  # add 061026
            "kennethofficialitem.com": self.pp.parserVOESX,  # add 061026
            "khadhnayad.sbs": self.pp.parserJWPLAYER,  # add 061026
            "kharabnahs.sbs": self.pp.parserJWPLAYER,  # add 061026
            "kinoger.embed4me.vip": self.pp.parserSBS,
            "kinoger.p2pplay.pro": self.pp.parserSBS,
            "kinoger.pw": self.pp.parserSTREAMUP,
            "kinoger.re": self.pp.parserSBS,
            "kinoger.ru": self.pp.parserVOESX,
            "kinoger.seekplays.pro": self.pp.parserSBS,
            "klcams.com": self.pp.parserBYSE,  # add 061026
            "kory.4meplayer.pro": self.pp.parserSBS,  # add 061026
            "krakenfiles.com": self.pp.parserKRAKENFILES,  # add 131126
            "kravaxxa.com": self.pp.parserJWPLAYER,
            "kristiesoundsimply.com": self.pp.parserVOESX,  # add 061026
            # l
            "l1afav.net": self.pp.parserBYSE,
            "lancewhosedifficult.com": self.pp.parserVOESX,  # add 061026
            "larhu.website": self.pp.parserJWPLAYER,  # add 081026
            "launchreliantcleaverriver.com": self.pp.parserVOESX,  # add 061026
            "lauradaydo.com": self.pp.parserVOESX,  # add 061026
            "liiivideo.com": self.pp.parserJWPLAYER,  # add 081026
            "lisatrialidea.com": self.pp.parserVOESX,  # add 061026
            "live.streamtheworld.com": self.pp.parserSTREAMTHEWORLD,  # add 061226 (<n>.live.streamtheworld.com)
            "loadvid.com": self.pp.parserLOADVID,  # add 071026 (cdn.loadvid.com, pornbusy)
            "lolololo.store": self.pp.parserSBS,  # add 031026 (Streamp2p "#id" player, not the earnvids lolololu.website)
            "lolololu.website": self.pp.parserJWPLAYER,
            "lookmovie2.skin": self.pp.parserJWPLAYER,  # add 061026
            "loritrainingstate.com": self.pp.parserVOESX,  # add 101226
            "loriwithinfamily.com": self.pp.parserVOESX,  # add 061026
            "lplaygo.com": self.pp.parserJWPLAYER,  # add 171126
            "lukecomparetwo.com": self.pp.parserVOESX,  # add 061026
            "lukesitturn.com": self.pp.parserVOESX,  # add 061026
            "lulu.st": self.pp.parserJWPLAYER,
            "lulust.com": self.pp.parserJWPLAYER,
            "lulustream.com": self.pp.parserJWPLAYER,
            "luluvdo.com": self.pp.parserJWPLAYER,
            "luluvdoo.com": self.pp.parserJWPLAYER,
            "luluvid.com": self.pp.parserJWPLAYER,
            "luluvido.com": self.pp.parserJWPLAYER,  # add 061026
            "luplaylu.com": self.pp.parserJWPLAYER,  # add 281226 (LuluStream)
            "lumiawatch.top": self.pp.parserJWPLAYER,  # add 061026
            "luvstream.cc": self.pp.parserJWPLAYER,  # add 071026 (watchxxxfree)
            "lycoris.cafe": self.pp.parserLYCORIS,  # add 241026 (docchi)
            # m
            "m1xdrop.bz": self.pp.parserMIXDROP,  # add 041026
            "m1xdrop.click": self.pp.parserMIXDROP,
            "m1xdrop.com": self.pp.parserMIXDROP,
            "m1xdrop.net": self.pp.parserMIXDROP,
            "ma2d.store": self.pp.parserJWPLAYER,  # add 061026
            "mariatheserepublican.com": self.pp.parserVOESX,  # add 061026
            "marissasharecareer.com": self.pp.parserVOESX,  # add 061026
            "matriculant401merited.com": self.pp.parserVOESX,  # add 061026
            "matthewhotelscience.com": self.pp.parserVOESX,  # add 061026
            "maxfinishseveral.com": self.pp.parserVOESX,  # add 061026
            "maxstream.video": self.pp.parserMAXSTREAM,
            "md3b0j6hj.com": self.pp.parserMIXDROP,
            "mdbekjwqa.pw": self.pp.parserMIXDROP,
            "mdfx9dc8n.net": self.pp.parserMIXDROP,
            "mdy48tn97.com": self.pp.parserMIXDROP,
            "mdzsmutpcvykb.net": self.pp.parserMIXDROP,
            "mediadelivery.net": self.pp.parserMEDIADELIVERY,  # add 131126 (Bunny Stream: iframe. / player.)
            "mediafire.com": self.pp.parserMEDIAFIRECOM,
            "medixiru.com": self.pp.parserJWPLAYER,  # add 061026 (StreamWish mirror, e.g. pornbusy)
            "megamax.cam": self.pp.parserMEGAMAX,  # add 031026
            "megamax.me": self.pp.parserMEGAMAX,  # add 031026
            "megankiddifference.com": self.pp.parserVOESX,
            "megatuktuk.store": self.pp.parserMEGAMAX,  # add 031026
            "megatuktuk.top": self.pp.parserMEGAMAX,  # add 171126
            "meinecloud.click": self.pp.parserMEINECLOUD,
            "metagnathtuggers.com": self.pp.parserVOESX,  # add 061026
            "mfw09.org": self.pp.parserBYSE,
            "michaelapplysome.com": self.pp.parserVOESX,  # add 061026
            "miiiixdrop.net": self.pp.parserMIXDROP,
            "miiixdrop.net": self.pp.parserMIXDROP,
            "miixdrop.net": self.pp.parserMIXDROP,
            "mikaylaarealike.com": self.pp.parserVOESX,  # add 061026
            "minochinos.com": self.pp.parserJWPLAYER,
            "miravd.com": self.pp.parserJWPLAYER,  # add 081026
            "mivalyo.com": self.pp.parserJWPLAYER,
            "mixdroop.bz": self.pp.parserMIXDROP,
            "mixdroop.co": self.pp.parserMIXDROP,
            "mixdrop.ag": self.pp.parserMIXDROP,
            "mixdrop.bz": self.pp.parserMIXDROP,
            "mixdrop.ch": self.pp.parserMIXDROP,
            "mixdrop.club": self.pp.parserMIXDROP,
            "mixdrop.co": self.pp.parserMIXDROP,
            "mixdrop.cv": self.pp.parserMIXDROP,  # add 271026
            "mixdrop.gl": self.pp.parserMIXDROP,
            "mixdrop.is": self.pp.parserMIXDROP,
            "mixdrop.ms": self.pp.parserMIXDROP,
            "mixdrop.my": self.pp.parserMIXDROP,
            "mixdrop.nu": self.pp.parserMIXDROP,
            "mixdrop.ps": self.pp.parserMIXDROP,
            "mixdrop.sb": self.pp.parserMIXDROP,
            "mixdrop.si": self.pp.parserMIXDROP,
            "mixdrop.sn": self.pp.parserMIXDROP,
            "mixdrop.sx": self.pp.parserMIXDROP,
            "mixdrop.to": self.pp.parserMIXDROP,
            "mixdrop.top": self.pp.parserMIXDROP,
            "mixdrop.vc": self.pp.parserMIXDROP,
            "mixdrop21.net": self.pp.parserMIXDROP,
            "mixdrop23.net": self.pp.parserMIXDROP,
            "mixdropjmk.pw": self.pp.parserMIXDROP,
            "mixdrp.click": self.pp.parserMIXDROP,
            "mixdrp.co": self.pp.parserMIXDROP,
            "mixdrp.to": self.pp.parserMIXDROP,
            "mlions.pro": self.pp.parserJWPLAYER,  # add 061026
            "mload.cam": self.pp.parserABYSS,  # add 101226
            "mloadm.cam": self.pp.parserABYSS,  # add 101226
            "moflix-stream.click": self.pp.parserJWPLAYER,
            "moflix-stream.fans": self.pp.parserJWPLAYER,
            "moflix-stream.link": self.pp.parserBYSE,
            "moflix.rpmplay.xyz": self.pp.parserSBS,
            "moflix.upns.xyz": self.pp.parserSBS,
            "mohahhda.site": self.pp.parserJWPLAYER,  # add 061026
            "moonmov.pro": self.pp.parserBYSE,
            "morencius.com": self.pp.parserJWPLAYER,
            "motvy55.store": self.pp.parserJWPLAYER,  # add 061026
            "moviesapi.club": self.pp.parserVIDSRC,
            "moviesapi.to": self.pp.parserMOVIESAPI,  # upd 181026 (own player: Vidora API, then the VidSpark servers)
            "mp4plus.cyou": self.pp.parserJWPLAYER,
            "mp4plus.org": self.pp.parserJWPLAYER,
            "mp4plus.space": self.pp.parserJWPLAYER,  # add 101026 (krmzy)
            "mp4upload.com": self.pp.parserJWPLAYER,
            "mwdy.cc": self.pp.parserJWPLAYER,  # add 081026
            "mwish.pro": self.pp.parserJWPLAYER,  # add 061026
            "mxdrop.click": self.pp.parserMIXDROP,  # add 271026
            "mxdrop.sx": self.pp.parserMIXDROP,
            "mxdrop.to": self.pp.parserMIXDROP,
            "mxdrop.top": self.pp.parserMIXDROP,
            "mxzhxco8dft.com": self.pp.parserSTREAMUP,  # add 211126 (/api/stream like vidara, cpasmieux "Filmoon", movix)
            "my3cloud.com": self.pp.parserDOOD,  # add 051226 (cda-hd, forum)
            "mysportzfy.com": self.pp.parserJWPLAYER,
            "myvidplay.com": self.pp.parserDOOD,
            # n
            "n1mwq.org": self.pp.parserBYSE,  # add 151126 (Byse frontend, videoteka)
            "nathanfromsubject.com": self.pp.parserVOESX,  # add 061026
            "ncdn22.xyz": self.pp.parserHQQ,  # add 061026
            "nectareousoverelate.com": self.pp.parserVOESX,  # add 061026
            "netembed.xyz": self.pp.parserVIDSRC,  # add 101026 (ask4movie, vidsrc network)
            "netu.ac": self.pp.parserHQQ,
            "netu.filmoviplex.com": self.pp.parserHQQ,
            "netu.to": self.pp.parserHQQ,
            "netu.tv": self.pp.parserHQQ,
            "niramirus.com": self.pp.parserJWPLAYER,  # add 061026 (StreamWish mirror, e.g. pornbusy)
            "nonesnanking.com": self.pp.parserVOESX,  # add 061026
            "nuvorel.top": self.pp.parserJWPLAYER,  # add 211126 (StreamRuby: all Ruby domains redirect here)
            # o
            "oafsuwb.com": self.pp.parserSTREAMUP,  # add 101226
            "obeywish.com": self.pp.parserJWPLAYER,
            "odnoklassniki.ru": self.pp.parserOKRU,
            "odysee.com": self.pp.parserJWPLAYER,
            "odysseusa.cc": self.pp.parserSTREAMUP,
            "ogbnequ.club": self.pp.parserSTREAMUP,  # add 010127 (filmclub)
            "ogbnequ.com": self.pp.parserSTREAMUP,  # add 010127 (basketballvideo)
            "ogbnequ.vip": self.pp.parserSTREAMUP,  # add 010127 (vidara redirect in kinox)
            "ogladaj.me": self.pp.parserVOESX,  # add 041026
            "oisauh.com": self.pp.parserSTREAMUP,  # add 261126
            "ok.ru": self.pp.parserOKRU,
            "okhd.site": self.pp.parserJWPLAYER,  # add 031026 (mp4./mp5.okhd.site via the parent domain)
            "okstream.online": self.pp.parserJWPLAYER,  # add 211126 (egybest, topcinema)
            "onnetwork.tv": self.pp.parserONNETWORK,  # add 131126 (video.onnetwork.tv/embed.php, wpolscepl)
            "ougbas.xyz": self.pp.parserSTREAMUP,  # add 061026
            "oyohd.one": self.pp.parserHQQ,  # add 061026
            # p
            "pamelachangemission.com": self.pp.parserVOESX,  # add 061026
            "paulkitchendark.com": self.pp.parserVOESX,  # add 061026
            "peachify.top": self.pp.parserPEACHIFY,
            "peeplayer.com": self.pp.parserPEESTREAM,  # add 161126 (premiumsmart.eu "PeeStream" mirror)
            "peestream.com": self.pp.parserPEESTREAM,  # add 161126
            "peytonepre.com": self.pp.parserJWPLAYER,
            "pixeldrain.com": self.pp.parserPIXELDRAIN,  # add 171026
            "pixeldrain.dev": self.pp.parserPIXELDRAIN,  # add 131126
            "playembed.online": self.pp.parserJWPLAYER,  # add 061026
            "player.cuevana.ac": self.pp.parserHQQ,  # add 241026 (white-label Netu/waaw player, cuevana3)
            "player.pelisserieshoy.com": self.pp.parserEMBED69,  # add 241026 (embed69.org mirror, sololatino)
            "player.sorozatok.me": self.pp.parserHQQ,  # add 061026
            "player.zilla-networks.com": self.pp.parserZILLA,  # add 241026 (animeav1 "HLS" server)
            "players.brightcove.net": self.pp.parserBRIGHTCOVE,  # add 281226 (nhlrecaps)
            "playerwish.com": self.pp.parserJWPLAYER,
            "playhydrax.com": self.pp.parserABYSS,  # add 101226
            "playmate.to": self.pp.parserPLAYMATE,
            "playmogo.com": self.pp.parserDOOD,
            "playnixes.com": self.pp.parserJWPLAYER,  # add 061026 (StreamWish mirror, e.g. pornbusy)
            "playvid.streamcasthub.store": self.pp.parserSBS,  # add 241026 (old bajeczki.tv posts)
            "pluss24.com": self.pp.parserJWPLAYER,  # add 081026
            "pofqwn.com": self.pp.parserSTREAMUP,  # add 101226
            "polsatsport.pl": self.pp.parserJWPLAYER,
            "poophq.com": self.pp.parserVEEV,
            "ppzj-youtube.cfd": self.pp.parser9STREAM,  # add 201126 (9stream, m4ufreetv/m4ustream "#NM")
            # q
            "q7v3k8m2p1.top": self.pp.parserMEGAMAX,  # add 091026
            "qvid.cc": self.pp.parserALBAPLAYER,  # add 091026
            # r
            "rapid-cloud.co": self.pp.parserVIDCLOUD,
            "rapidvid.net": self.pp.parserRAPIDVID,  # add 241026 (fullhdfilmizlesene)
            "rapidvid.org": self.pp.parserRAPIDVID,  # add 241026 (fullhdfilmizlesene)
            "realfinanceblogcenter.com": self.pp.parserVOESX,  # add 061026
            "rebeccaneverbase.com": self.pp.parserVOESX,  # add 061026
            "reputationsheriffkennethsand.com": self.pp.parserVOESX,  # add 061026
            "richardsignfish.com": self.pp.parserVOESX,  # add 061026
            "roberteachfinal.com": self.pp.parserVOESX,  # add 061026
            "robertordercharacter.com": self.pp.parserVOESX,  # add 061026
            "robertplacespace.com": self.pp.parserVOESX,  # add 061026
            "rpmhub.site": self.pp.parserSBS,  # add 081026
            "rpmshare.rpmstream.live": self.pp.parserRPMSHARE,  # add 061126
            "rubystm.com": self.pp.parserJWPLAYER,
            "rubystream.xyz": self.pp.parserJWPLAYER,  # add 061026
            "rubyvid.com": self.pp.parserJWPLAYER,  # add 061026
            "rubyvidhub.com": self.pp.parserJWPLAYER,
            "rumble.com": self.pp.parserRUMBLE,  # add 241026 (docchi, lycoris.cafe)
            "rutube.ru": self.pp.parserRUTUBE,  # add 201126 (ritsatv, geoarabic)
            "ryderjet.com": self.pp.parserJWPLAYER,
            # s
            "s3taku.pro": self.pp.parserJWPLAYER,
            "sandratableother.com": self.pp.parserVOESX,  # add 061026
            "sandrataxeight.com": self.pp.parserVOESX,  # add 061026
            "savefiles.com": self.pp.parserJWPLAYER,
            "sb1254w9megshle.org": self.pp.parserBYSE,
            "scatch176duplicities.com": self.pp.parserVOESX,  # add 061026
            "scloud.online": self.pp.parserSTREAMTAPE,
            "secvideo1.online": self.pp.parserSST,  # add 061026
            "seekplayer.vip": self.pp.parserSBS,
            "seen.st": self.pp.parserSEENST,  # add 201226 (fenixsite)
            "sendvid.com": self.pp.parserSENDVID,  # fix 071026
            "sethniceletter.com": self.pp.parserVOESX,  # add 061026
            "setplay": self.pp.parserSETPLAY,  # add 111226 (hostsetfilmizle sets host_name - the bridge domain changes)
            "setplay.sbs": self.pp.parserSETPLAY,  # add 191126 (setfilmizle bridge page -> fastplay.mom)
            "setplay.skin": self.pp.parserSETPLAY,  # add 111226 (setfilmizle bridge page, new domain)
            "sevstar933krop.com": self.pp.parserCOLLAPS,  # add 131126 (Collaps / HDVB vid<n>. player, kinogo; other domains: COLLAPS_IFRAME_RE)
            "sfastwish.com": self.pp.parserJWPLAYER,
            "shadwo.pro": self.pp.parserALBAPLAYER,  # add 181026 (w.shadwo.pro/albaplayer/ -> anaplayer.online, aflamfree series)
            "shanelocaldog.com": self.pp.parserVOESX,  # add 201126
            "shannoncoldalready.com": self.pp.parserVOESX,  # add 041126
            "shannonpersonalcost.com": self.pp.parserVOESX,  # add 061026
            "share4max.com": self.pp.parserMEGAMAX,  # add 031026
            "share4max.org": self.pp.parserMEGAMAX,  # add 211026 (cimalina: its only server, "Hosting unknown" before)
            "sharevideo.pl": self.pp.parserSHAREVIDEO,
            "shavetape.cash": self.pp.parserSTREAMTAPE,
            "simpulumlamerop.com": self.pp.parserVOESX,  # add 061026
            "smoki.cc": self.pp.parserVOESX,  # add 061026
            "smoothpre.com": self.pp.parserJWPLAYER,
            "soundcloud.com": self.pp.parserSOUNDCLOUDCOM,
            "soundfiles.eu": self.pp.parserSOUNDFILES,  # add 131126
            "sportsonline.si": self.pp.parserJWPLAYER,
            "sportsonline.to": self.pp.parserJWPLAYER,
            "srbe84.vidplayer.live": self.pp.parserSBS,  # add 061026
            "sruby.xyz": self.pp.parserJWPLAYER,  # add 061026
            "stape.fun": self.pp.parserSTREAMTAPE,
            "stbhg.click": self.pp.parserJWPLAYER,  # add 061026
            "stbturbo.xyz": self.pp.parserJWPLAYER,  # add 061026
            "stellarconductornexus.com": self.pp.parserVIDSRC,  # add 131126 (vidsrc player host)
            "stevenfamilyedge.com": self.pp.parserVOESX,  # add 061026
            "stevenimaginelittle.com": self.pp.parserVOESX,  # add 061026
            "stmix.io": self.pp.parserSTREAMUP,
            "stmruby.com": self.pp.parserJWPLAYER,  # add 061026
            "strawberriesporail.com": self.pp.parserVOESX,  # add 061026
            "strcloud.club": self.pp.parserSTREAMTAPE,
            "strcloud.link": self.pp.parserSTREAMTAPE,
            "streama.in": self.pp.parserSTREAMAIN,  # add 131126 (301 -> streamain.com)
            "streamable.com": self.pp.parserSTREAMABLE,
            "streamadblocker.xyz": self.pp.parserSTREAMTAPE,
            "streamadblockplus.com": self.pp.parserSTREAMTAPE,
            "streamain.com": self.pp.parserSTREAMAIN,  # add 131126
            "streamcash.to": self.pp.parserSTREAMCASH,
            "streamcorecdn.com": self.pp.parserSTREAMCORECDN,  # add 111226 (dizipalorjinal player of some series)
            "streamff.com": self.pp.parserSTREAMFF,  # add 131126
            "streamfile.net": self.pp.parserJWPLAYER,  # add 091026
            "streamhihi.com": self.pp.parserJWPLAYER,
            "streamhls.to": self.pp.parserJWPLAYER,
            "streamix.so": self.pp.parserSTREAMUP,
            "streamlyplayer.online": self.pp.parserBYSE,
            "streamlyplayero.online": self.pp.parserBYSE,
            "streamnoads.com": self.pp.parserSTREAMTAPE,
            "streamruby.com": self.pp.parserJWPLAYER,
            "streamta.pe": self.pp.parserSTREAMTAPE,
            "streamta.site": self.pp.parserSTREAMTAPE,
            "streamtape.cc": self.pp.parserSTREAMTAPE,
            "streamtape.com": self.pp.parserSTREAMTAPE,
            "streamtape.net": self.pp.parserSTREAMTAPE,
            "streamtape.site": self.pp.parserSTREAMTAPE,
            "streamtape.to": self.pp.parserSTREAMTAPE,
            "streamtape.xyz": self.pp.parserSTREAMTAPE,
            "streamtapeadblock.art": self.pp.parserSTREAMTAPE,  # add 061026
            "streamtapeadblockuser.xyz": self.pp.parserSTREAMTAPE,  # add 061026
            "streamtheworld.com": self.pp.parserSTREAMTHEWORLD,  # add 061226
            "streamup.cc": self.pp.parserSTREAMUP,  # add 061026
            "streamup.ws": self.pp.parserSTREAMUP,
            "streamusk.com": self.pp.parserSTREAMUSK,  # add 131126
            "streamwish.com": self.pp.parserJWPLAYER,  # add 061026
            "streamwish.fun": self.pp.parserJWPLAYER,
            "streamwish.site": self.pp.parserJWPLAYER,  # add 061026
            "streamwish.to": self.pp.parserJWPLAYER,
            "strmup.cc": self.pp.parserSTREAMUP,
            "strmup.to": self.pp.parserSTREAMUP,
            "strmwis.xyz": self.pp.parserJWPLAYER,  # add 061026
            "strp2p.live": self.pp.parserSBS,  # add 091026 (filma365.strp2p.live)
            "strp2p.site": self.pp.parserSBS,
            "strtape.cloud": self.pp.parserSTREAMTAPE,
            "strtape.site": self.pp.parserSTREAMTAPE,  # add 061026
            "strtapeadblock.me": self.pp.parserSTREAMTAPE,  # add 061026
            "strtpe.link": self.pp.parserSTREAMTAPE,
            "strwish.com": self.pp.parserJWPLAYER,  # add 061026
            "strwish.xyz": self.pp.parserJWPLAYER,  # add 061026
            "sufbgao.space": self.pp.parserSTREAMUP,  # add 061026
            "sufbgao.xyz": self.pp.parserSTREAMUP,  # add 061026
            "sufgbva.co": self.pp.parserSTREAMUP,  # add 271126
            "superplayer.ws": self.pp.parserJWPLAYER,  # add 211126 (supervideo.cc redirects here)
            "supervideo.cc": self.pp.parserJWPLAYER,
            "susanexpectcare.com": self.pp.parserVOESX,  # add 091126
            "swdyu.com": self.pp.parserJWPLAYER,
            "swhoi.com": self.pp.parserJWPLAYER,
            "swiftplayers.com": self.pp.parserJWPLAYER,
            "swishsrv.com": self.pp.parserJWPLAYER,
            # t
            "t1.p2pplay.pro": self.pp.parserSBS,  # add 061026
            "tapeadsenjoyer.com": self.pp.parserSTREAMTAPE,
            "tapeadvertisement.com": self.pp.parserSTREAMTAPE,
            "tapeblocker.com": self.pp.parserSTREAMTAPE,
            "tapewithadblock.org": self.pp.parserSTREAMTAPE,
            "taylorplayer.com": self.pp.parserJWPLAYER,  # add 061026
            "techradar.ink": self.pp.parserJWPLAYER,  # add 061026
            "telyn610zoanthropy.com": self.pp.parserVOESX,  # add 061026
            "tenstream.net": self.pp.parserJWPLAYER,
            "teresapoliticallearn.com": self.pp.parserVOESX,  # add 061026
            "thebesthosterv.com": self.pp.parserSTREAMUP,  # add 061026
            "timberwoodanotia.com": self.pp.parserVOESX,  # add 061026
            "timmaybealready.com": self.pp.parserVOESX,  # add 061026
            "tinycat-voe-fashion.com": self.pp.parserVOESX,  # add 061026
            "toddpartneranimal.com": self.pp.parserVOESX,  # add 061026
            "toxitabellaeatrebates306.com": self.pp.parserVOESX,  # add 061026
            "tpead.net": self.pp.parserSTREAMTAPE,  # add 061026
            "tracylocalschool.com": self.pp.parserVOESX,  # add 061026
            "trakx.lol": self.pp.parserTRAKX,  # add 211126 (cpasmieux: redirect to Dood / BYSE ...)
            "trgsfjll.sbs": self.pp.parserJWPLAYER,  # add 061026
            "tryzendm.com": self.pp.parserJWPLAYER,  # add 061026
            "tuktuk.rpmvid.com": self.pp.parserSBS,  # add 061026
            "tuktuk.upns.one": self.pp.parserSBS,
            "tuktukcimamulti.buzz": self.pp.parserJWPLAYER,  # add 061026
            "tuktukcinema.store": self.pp.parserJWPLAYER,  # add 061026
            "turboembed.com": self.pp.parserVSEMBED,  # add 211126 (StreamWish mirror, e.g. pornbusy; short ids = new player, /e/ ids -> JW)
            "turboviplay.com": self.pp.parserJWPLAYER,
            "tusfiles.com": self.pp.parserUSERSCLOUDCOM,
            "tusfiles.net": self.pp.parserUSERSCLOUDCOM,
            "tvp.pl": self.pp.parserTVP,
            "twitter.com": self.pp.parserTWITTER,  # add 131126 (status urls; mobile. via the subdomain fallback)
            # u
            "uasopt.com": self.pp.parserJWPLAYER,  # add 061026
            "ult4vid.one": self.pp.parserR2EMBED,  # add 031026
            "ultra.rpmvid.site": self.pp.parserSBS,  # add 061026
            "ultrastream.online": self.pp.parserSBS,
            "un-block-voe.net": self.pp.parserVOESX,  # add 061026
            "uns.bio": self.pp.parserSBS,  # add 241026 (UPNShare, animeav1.uns.bio via the parent domain)
            "up4fun.top": self.pp.parserJWPLAYER,
            "up4stream.com": self.pp.parserJWPLAYER,
            "upbolt.to": self.pp.parserJWPLAYER,  # add 061026 (asia4arabs; /e/ page is a click-to-play form)
            "upbom.cam": self.pp.parserJWPLAYER,  # add 121026 (movizland)
            "updown.cam": self.pp.parserJWPLAYER,  # add 061026
            "updown.icu": self.pp.parserJWPLAYER,
            "upload18.org": self.pp.parserUPLOAD18,  # add 071026 (pornbusy)
            "upn.one": self.pp.parserSBS,  # add 031026 (lodynet.upn.one and other subdomains via the parent domain)
            "upns.live": self.pp.parserSBS,  # add 031026 (lodynet.upns.live)
            "upns.online": self.pp.parserSBS,  # add 061026 (ristoanime.upns.online)
            "upns.pro": self.pp.parserSBS,  # add 061026 (flemmix.upns.pro via the parent domain, wiflix)
            "uptodatefinishconferenceroom.com": self.pp.parserVOESX,  # add 061026
            "upzone.cc": self.pp.parserUPZONECC,
            "upzur.com": self.pp.parserUPZUR,  # add 091026
            "uqload.bz": self.pp.parserJWPLAYER,
            "uqload.co": self.pp.parserJWPLAYER,  # add 061026
            "uqload.com": self.pp.parserJWPLAYER,
            "uqload.cx": self.pp.parserJWPLAYER,
            "uqload.io": self.pp.parserJWPLAYER,
            "uqload.is": self.pp.parserJWPLAYER,  # add 031026
            "uqload.net": self.pp.parserJWPLAYER,
            "uqload.org": self.pp.parserJWPLAYER,  # add 061026
            "uqload.vc": self.pp.parserJWPLAYER,
            "uqload.ws": self.pp.parserJWPLAYER,
            "uqloads.xyz": self.pp.parserJWPLAYER,
            "userscloud.com": self.pp.parserUSERSCLOUDCOM,
            # v
            "v-o-e-unblock.com": self.pp.parserVOESX,  # add 061026
            "v.turkvearab.com": self.pp.parserJWPLAYER,
            "v.vidxgo.co": self.pp.parserVIDXGO,  # add 291026 (altadefinizionex, guardaseriex)
            "valeronevijao.com": self.pp.parserVOESX,  # add 061026
            "veev.pro": self.pp.parserVEEV,  # add 061026
            "veev.to": self.pp.parserVEEV,
            "vfaststream.co": self.pp.parserSTREAMUP,  # add 091026
            "vfaststream.com": self.pp.parserSTREAMUP,  # add 061026
            "vibuxer.com": self.pp.parserJWPLAYER,  # add 061026 (StreamWish mirror, e.g. pornbusy)
            "vidara.so": self.pp.parserSTREAMUP,
            "vidara.to": self.pp.parserSTREAMUP,
            "vidaraa.cc": self.pp.parserSTREAMUP,
            "vidarax.cc": self.pp.parserSTREAMUP,
            "vidavaca.net": self.pp.parserSTREAMUP,
            "vidavra.cc": self.pp.parserSTREAMUP,
            "vidcore.io": self.pp.parserVIDCORE,
            "vidcore.net": self.pp.parserVIDCORE,
            "vide0.net": self.pp.parserDOOD,
            "videa.hu": self.pp.parserVIDEA,
            "videakid.hu": self.pp.parserVIDEA,
            "videasy.net": self.pp.parserVIDEASY,
            "videasy.to": self.pp.parserVIDEASY,
            "videopark.top": self.pp.parserVIDEOPARK,  # add 191126 (jetfilmizle "Vip")
            "videoplays": self.pp.parserVIDEOPLAYS,  # add 111226 (hostdizipalorjinal sets host_name - the player domain changes)
            "videoplays.cfd": self.pp.parserVIDEOPLAYS,  # add 111226 (dizipalorjinal player)
            "viderea.online": self.pp.parserSTREAMUP,  # add 061026
            "videzz.net": self.pp.parserJWPLAYER,
            "vidfast.pro": self.pp.parserVIDCORE,
            "vidfast.vc": self.pp.parserVIDCORE,
            "vidhide.com": self.pp.parserJWPLAYER,  # add 061026
            "vidhide.fun": self.pp.parserJWPLAYER,  # add 061026
            "vidhidefast.com": self.pp.parserJWPLAYER,  # add 061026
            "vidhidehub.com": self.pp.parserJWPLAYER,
            "vidhideplus.com": self.pp.parserJWPLAYER,
            "vidhidepre.com": self.pp.parserJWPLAYER,  # add 061026
            "vidhidepro.com": self.pp.parserJWPLAYER,  # add 061026
            "vidhidevip.com": self.pp.parserJWPLAYER,  # add 031026
            "vidhls.com": self.pp.parserVIDHLS,  # add 051226 (moviztime, before resolved in the host)
            "vidlink.pro": self.pp.parserVIDLINK,
            "vidlo.us": self.pp.parserJWPLAYER,  # add 211026
            "vidload.co": self.pp.parserVIDLOADCO,
            "vidmatrixa.com": self.pp.parserSTREAMUP,
            "vidmoly.biz": self.pp.parserVIDMOLYME,
            "vidmoly.cam": self.pp.parserHQQ,  # add 061026
            "vidmoly.cc": self.pp.parserSBS,  # add 201126 (upns-style /#<id> player, not the vidmoly.me family)
            "vidmoly.me": self.pp.parserVIDMOLYME,
            "vidmoly.net": self.pp.parserVIDMOLYME,
            "vidmoly.org": self.pp.parserVIDMOLYME,
            "vidmoly.to": self.pp.parserVIDMOLYME,
            "vidmoviesb.xyz": self.pp.parserJWPLAYER,  # add 061026
            "vidneo.cc": self.pp.parserVIDNEO,
            "vidnest.fun": self.pp.parserVIDNEST,
            "vidnest.io": self.pp.parserJWPLAYER,
            "vidnest.live": self.pp.parserJWPLAYER,  # add 061026
            "vidoba.cyou": self.pp.parserJWPLAYER,
            "vidoba.org": self.pp.parserJWPLAYER,
            "vidoba.space": self.pp.parserJWPLAYER,  # add 101026 (krmzy)
            "vidora.stream": self.pp.parserJWPLAYER,
            "vidoza.co": self.pp.parserJWPLAYER,
            "vidoza.net": self.pp.parserJWPLAYER,
            "vidoza.org": self.pp.parserJWPLAYER,
            "vidply.com": self.pp.parserDOOD,
            "vidroba.com": self.pp.parserJWPLAYER,  # add 061026
            "vidrock.net": self.pp.parserVIDROCK,
            "vids.st": self.pp.parserVIDSST,
            "vidsonic.net": self.pp.parserVIDSONIC,
            "vidsp.net": self.pp.parserVIDSP,  # add 091026 (v.vidsp.net/embed-<code>.html, 3seq)
            "vidspark.to": self.pp.parserMOVIESAPI,  # add 181026 (cdn.vidspark.to, the moviesapi.to fallback player)
            "vidspeed.cc": self.pp.parserJWPLAYER,  # add 061026
            "vidspeed.cyou": self.pp.parserJWPLAYER,  # add 061026 (vidspeed.org mirror, shooflive)
            "vidspeed.org": self.pp.parserJWPLAYER,
            "vidspeed.space": self.pp.parserJWPLAYER,
            "vidspeeds.com": self.pp.parserJWPLAYER,  # add 061026
            "vidspeeds.org": self.pp.parserJWPLAYER,  # add 061026
            "vidsrc-embed.ru": self.pp.parserVIDSRC,
            "vidsrc.bz": self.pp.parserVIDSRC,
            "vidsrc.cc": self.pp.parserMEGAFILES,
            "vidsrc.do": self.pp.parserVIDSRC,
            "vidsrc.fyi": self.pp.parserVIDSRC,
            "vidsrc.gd": self.pp.parserVIDSRC,
            "vidsrc.io": self.pp.parserVIDSRC,
            "vidsrc.me": self.pp.parserVIDSRC,
            "vidsrc.mn": self.pp.parserVIDSRC,
            "vidsrc.mov": self.pp.parserVIDSRC,
            "vidsrc.pm": self.pp.parserVIDSRC,
            "vidsrc.sh": self.pp.parserVIDSRC,
            "vidsrc.si": self.pp.parserVIDSRC,  # add 211126 (embed.vidsrc.si, cineb "VIP server")
            "vidsrc.to": self.pp.parserVIDSRC,
            "vidsrc.tw": self.pp.parserVIDSRC,
            "vidsrc.vc": self.pp.parserVIDSRC,
            "vidstorm.ru": self.pp.parserVIDROCK,  # add 181026 (vidrock clone)
            "vidstorm.to": self.pp.parserVIDROCK,  # add 181026
            "vidtube.cam": self.pp.parserJWPLAYER,
            "vidtube.one": self.pp.parserJWPLAYER,
            "vidtube.pro": self.pp.parserJWPLAYER,
            "vidup.to": self.pp.parserVIDCORE,
            "vidvara.biz": self.pp.parserSTREAMUP,
            "vidvara.fit": self.pp.parserSTREAMUP,  # add 061026
            "vidvara.lol": self.pp.parserSTREAMUP,  # add 061026
            "vidvara.online": self.pp.parserSTREAMUP,  # add 061026
            "vidvara.site": self.pp.parserSTREAMUP,  # add 061026
            "vidwara.art": self.pp.parserSTREAMUP,  # add 061026
            "vidwara.biz": self.pp.parserSTREAMUP,  # add 061026
            "vidwara.cc": self.pp.parserSTREAMUP,  # add 061026
            "vidwara.fit": self.pp.parserSTREAMUP,  # add 061026
            "vidwara.site": self.pp.parserSTREAMUP,  # add 061026
            "vidzy.cc": self.pp.parserVIDZY,  # add 061026 (movix, cpasmieux)
            "vidzy.live": self.pp.parserVIDZY,  # add 061026 (same player and file ids as vidzy.cc)
            "vidzy.lol": self.pp.parserVIDZY,  # add 061026 (same player and file ids as vidzy.cc)
            "vidzy.org": self.pp.parserVIDZY,  # update 061026: JWPLAYER only found the decoy url
            "viewdara.com": self.pp.parserSTREAMUP,  # add 061026
            "vimeo.com": self.pp.parserVIMEO,
            "vimeos.net": self.pp.parserJWPLAYER,  # add 241026 (packed jwplayer, hls2; cinecalidad)
            "vinovo.si": self.pp.parserVINOVO,
            "vinovo.to": self.pp.parserVINOVO,
            "vixcloud.cc": self.pp.parserVIXSRC,  # add 291026 (StreamingCommunity embeds)
            "vixeo.io": self.pp.parserVIDSONIC,
            "vixsrc.to": self.pp.parserVIXSRC,
            "vk.com": self.pp.parserVK,
            "vk.ru": self.pp.parserVK,
            "vkvd298.okcdn.ru": self.pp.parserVK,
            "vkvideo.ru": self.pp.parserVK,
            "voe-un-block.com": self.pp.parserVOESX,  # add 061026
            "voe-unblock.com": self.pp.parserVOESX,  # add 061026
            "voe-unblock.net": self.pp.parserVOESX,  # add 061026
            "voe.sx": self.pp.parserVOESX,
            "voembed.net": self.pp.parserJWPLAYER,  # add 091026 (coflix anime, jwplayer sources in plain text)
            "voeun-block.net": self.pp.parserVOESX,  # add 061026
            "voeunbl0ck.com": self.pp.parserVOESX,  # add 061026
            "voeunblck.com": self.pp.parserVOESX,  # add 061026
            "voeunblk.com": self.pp.parserVOESX,  # add 061026
            "voeunblock.com": self.pp.parserVOESX,  # add 061026
            "volvovideo.top": self.pp.parserJWPLAYER,  # add 061026
            "vood78.xyz": self.pp.parserJWPLAYER,  # add 131126 (film77 player domain, brstej)
            "vortexvisionworks.com": self.pp.parserVORTEXVISION,  # add 131126
            "vrra.top": self.pp.parserVRRATOP,
            "vsembed.com": self.pp.parserVSEMBED,  # add 211126 (StreamWish's new player - not vsembed.ru/.su = vidsrc)
            "vsembed.ru": self.pp.parserVIDSRC,
            "vsembed.su": self.pp.parserVIDSRC,
            "vsonic.click": self.pp.parserVIDSONIC,  # add 061026
            "vsports.pt": self.pp.parserJWPLAYER,
            "vtbe.net": self.pp.parserJWPLAYER,  # add 061026
            "vtbe.to": self.pp.parserJWPLAYER,
            "vtplay.net": self.pp.parserJWPLAYER,  # add 061026
            "vtube.network": self.pp.parserJWPLAYER,
            "vtube.to": self.pp.parserJWPLAYER,
            "vvide0.com": self.pp.parserDOOD,
            # w
            "w1tv.xyz": self.pp.parserSBS,  # add 061026
            "waaw.ac": self.pp.parserHQQ,
            "waaw.to": self.pp.parserHQQ,
            "waaw.tv": self.pp.parserHQQ,
            "walterprettytheir.com": self.pp.parserVOESX,  # add 061026
            "wasuytm.store": self.pp.parserSBS,
            "watch.brstream.cc": self.pp.parserSTREAMEMBED,  # add 061026
            "watch.ezplayer.me": self.pp.parserSBS,
            "watch.gxplayer.xyz": self.pp.parserSTREAMEMBED,
            "watch.streamcasthub.store": self.pp.parserSBS,  # add 061026
            "watchadsontape.com": self.pp.parserSTREAMTAPE,
            "wavehd.com": self.pp.parserJWPLAYER,
            "webcamera.mobi": self.pp.parserWEBCAMERAPL,
            "webcamera.pl": self.pp.parserWEBCAMERAPL,
            "wexiostream.com": self.pp.parserWEXIOSTREAM,  # add 201226 (fenixsite)
            "wishembed.pro": self.pp.parserJWPLAYER,
            "wishfast.top": self.pp.parserJWPLAYER,  # add 061026
            "wishonly.site": self.pp.parserJWPLAYER,
            "wolfdyslectic.com": self.pp.parserVOESX,  # add 061026
            "worldcdn.online": self.pp.parserCIMANOWTV,  # add 111026 (CimaNow's own player since 11.10.2026)
            "wrzucaj.pl": self.pp.parserSST,
            # x
            "x.com": self.pp.parserTWITTER,  # add 131126
            "xcoic.com": self.pp.parserBYSE,
            # y
            "yadi.sk": self.pp.parserYANDEXDISK,
            "yadmalik.sbs": self.pp.parserJWPLAYER,  # add 061026
            "ykfrtza.com": self.pp.parserSTREAMUP,  # add 261026 (kokoflix grandline_go "Filmoon", /api/stream like vidara)
            "yodelswartlike.com": self.pp.parserVOESX,  # add 061026
            "younetu.com": self.pp.parserHQQ,
            "younetu.org": self.pp.parserHQQ,  # add 081026
            "yourupload.com": self.pp.parserJWPLAYER,
            "youtu.be": self.pp.parserYOUTUBE,
            "youtube-nocookie.com": self.pp.parserYOUTUBE,
            "youtube.com": self.pp.parserYOUTUBE,
            "yucache.net": self.pp.parserJWPLAYER,  # add 061026
            # z
            "z1ekv717.fun": self.pp.parserBYSE,
        }

    @staticmethod
    def getDomain(url, onlyDomain=True):
        parsed_uri = urlparse(url)
        if onlyDomain:
            domain = "{uri.netloc}".format(uri=parsed_uri)
        else:
            domain = "{uri.scheme}://{uri.netloc}/".format(uri=parsed_uri)
        return domain

    @staticmethod
    def decorateUrl(url, metaParams={}):
        return decorateUrl(url, metaParams)

    @staticmethod
    def decorateParamsFromUrl(baseUrl, overwrite=False):
        # called for every line of a playlist, and the addresses of IPTV providers contain the login: not logged
        tmp = baseUrl.split("|")
        baseUrl = strwithmeta(tmp[0].strip(), strwithmeta(baseUrl).meta)
        KEYS_TAB = list(DMHelper.HANDLED_HTTP_HEADER_PARAMS)
        KEYS_TAB.extend(["iptv_audio_url", "iptv_proto", "Host", "Accept", "MPEGTS-Live", "PROGRAM-ID"])
        if len(tmp) == 2:
            baseParams = tmp[1].strip()
            try:
                params = parse_qs(baseParams)
                printDBG("PARAMS FROM URL %s" % sorted(params))
                for key in params.keys():
                    if key not in KEYS_TAB:
                        continue
                    if not overwrite and key in baseUrl.meta:
                        continue
                    try:
                        baseUrl.meta[key] = params[key][0]
                    except Exception:
                        printExc()
            except Exception:
                printExc()
        baseUrl = urlparser.decorateUrl(baseUrl)
        return baseUrl

    def getHostName(self, url, nameOnly=False):
        hostName = strwithmeta(url).meta.get("host_name", "")
        if not hostName and url.startswith("magnet:?"):
            # the tracker urls (tr=http://...) inside a magnet link are not its host
            hostName = "magnet"
        elif not hostName:
            match = re.search(r"https?://(?:www\.)?([^/?#:]+)", url)
            if match:
                hostName = match.group(1)
                if nameOnly:
                    n = hostName.split(".")
                    try:
                        hostName = n[-2]
                    except Exception:
                        printExc()
            hostName = hostName.lower()
        printDBG("_________________getHostName: [%s] -> [%s]" % (url, hostName))
        return hostName

    def getParser(self, url, host=None):
        if None is host:
            host = self.getHostName(url)
        if host == "magnet" or isTorrentLink(url):
            return self.pp.parserTORRSERVER
        parser = self.hostMap.get(host, None)
        if None is parser:
            host2 = host[host.find(".") + 1:]
            printDBG("urlparser.getParser II try host[%s]->host2[%s]" % (host, host2))
            parser = self.hostMap.get(host2, None)
        if None is parser and COLLAPS_IFRAME_RE.match(str(url)):
            parser = self.pp.parserCOLLAPS
        return parser

    def checkHostSupport(self, url):
        # -1 - not supported
        #  0 - unknown
        #  1 - supported
        host = self.getHostName(url)
        # quick fix
        if host == "facebook.com" and ("likebox.php" in url or "like.php" in url or "/groups/" in url):
            return 0
        ret = 0
        parser = self.getParser(url, host)
        if None is not parser:
            return 1
        elif self.isHostsNotSupported(host):
            return -1
        return ret

    def isHostsNotSupported(self, host):
        return host in ["rapidgator.net"]

    def getMegamaxMirrors(self, url):
        # the hoster mirrors of a Megamax link, unresolved ([] for any other link): hosts list them as own servers
        if self.getParser(url) != self.pp.parserMEGAMAX:
            return []
        try:
            return self.pp.megamaxMirrors(url)
        except Exception:
            printExc()
            return []

    def getEmbed69Mirrors(self, url):  # add 241026
        # the hoster mirrors of an embed69.org player page, unresolved, named "<language> <hoster>" ([] for any
        # other link): hosts list them as own servers
        if self.getParser(url) != self.pp.parserEMBED69:
            return []
        try:
            return self.pp.embed69Mirrors(url)
        except Exception:
            printExc()
            return []

    def getCollapsPlaylist(self, url):  # add 131126
        # the seasons / episodes / voice-overs of a Collaps player iframe (see pageParser.collapsPlaylist), unresolved:
        # hosts list them as their own episodes (the host knows the iframe by its url pattern, no domain check here)
        try:
            return self.pp.collapsPlaylist(url)
        except Exception:
            printExc()
            return {}

    def getVideoLinkExt(self, url):
        urltab = []
        try:
            ret = self.getVideoLink(url, True)
            if isinstance(ret, basestring):
                if len(ret) > 0:
                    host = self.getHostName(url)
                    urltab.append({"name": host, "url": ret})
            elif isinstance(ret, (list, tuple)):
                urltab = ret
            for idx in range(len(urltab)):
                url = strwithmeta(urltab[idx]["url"])
                if not self.cm.isValidUrl(url):
                    continue
                if "User-Agent" not in url.meta:
                    url.meta["User-Agent"] = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:144.0) Gecko/20100101 Firefox/144.0"
                    urltab[idx]["url"] = url
        except Exception:
            printExc()
        return urltab

    def getVideoLink(self, url, acceptsList=False):
        try:
            url = self.decorateParamsFromUrl(url)
            nUrl = ""
            parser = self.getParser(url)
            if None is not parser:
                nUrl = hostererrors.resolve(parser, url)
            else:
                host = self.getHostName(url)
                if self.isHostsNotSupported(host):
                    SetIPTVPlayerLastHostError(_('Hosting "%s" not supported.') % host)
                else:
                    SetIPTVPlayerLastHostError(_('Hosting "%s" unknown.') % host)
            if isinstance(nUrl, (list, tuple)):
                if acceptsList:
                    return nUrl
                if len(nUrl) > 0:
                    return nUrl[0]["url"]

            return nUrl
        except Exception:
            printExc()
        return False


# add 061026: rotating-domain families, after ResolveURL (Gujal00) streamwish.py / filelions.py.
# StreamWish domains are often DMCA-blocked or gone, the same file id plays on the current mirrors;
# dhcplay / hglink / hgcloud links belong to a second mirror group
STREAMWISH_DOMAINS = frozenset((
    "streamwish.com", "streamwish.to", "ajmidyad.sbs", "khadhnayad.sbs", "yadmalik.sbs", "hayaatieadhab.sbs", "kharabnahs.sbs",
    "atabkhha.sbs", "atabknha.sbs", "atabknhk.sbs", "atabknhs.sbs", "abkrzkr.sbs", "abkrzkz.sbs", "wishembed.pro", "mwish.pro",
    "strmwis.xyz", "awish.pro", "dwish.pro", "vidmoviesb.xyz", "embedwish.com", "cilootv.store", "uqloads.xyz",
    "tuktukcinema.store", "doodporn.xyz", "ankrzkz.sbs", "volvovideo.top", "streamwish.site", "wishfast.top", "ankrznm.sbs",
    "sfastwish.com", "eghjrutf.sbs", "eghzrutw.sbs", "guxhag.com", "playembed.online", "egsyxurh.sbs", "egtpgrvh.sbs",
    "flaswish.com", "obeywish.com", "cdnwish.com", "javsw.me", "cinemathek.online", "trgsfjll.sbs", "fsdcmo.sbs",
    "hailindihg.com", "anime4low.sbs", "mohahhda.site", "ma2d.store", "dancima.shop", "swhoi.com", "gsfqzmqu.sbs",
    "jodwish.com", "swdyu.com", "strwish.com", "asnwish.com", "kravaxxa.com", "wishonly.site", "playerwish.com",
    "katomen.store", "hlswish.com", "streamwish.fun", "swishsrv.com", "iplayerhls.com", "hlsflast.com", "4yftwvrdz7.sbs",
    "ghbrisk.com", "hgbazooka.com", "eb8gfmjn71.sbs", "cybervynx.com", "edbrdl7pab.sbs", "stbhg.click", "dhcplay.com",
    "strwish.xyz", "gradehgplus.com", "tryzendm.com", "hglink.to", "dumbalag.com", "haxloppd.com", "davioad.com",
    "uasopt.com", "hgcloud.to",
))
STREAMWISH_MIRRORS = ("hglamioz.com", "hgplaycdn.com", "niramirus.com", "playnixes.com", "medixiru.com")
STREAMWISH_MIRRORS_HG = ("hanerix.com", "audinifer.com", "vibuxer.com")
STREAMWISH_HG_DOMAINS = frozenset(("dhcplay.com", "hglink.to", "hgcloud.to"))
# FileLions / VidHide domains that no longer serve the player; the files play on callistanise.com
FILELIONS_DEAD_DOMAINS = frozenset((
    "filelions.com", "filelions.to", "ajmidyadfihayh.sbs", "alhayabambi.sbs", "vidhideplus.com", "azipcdn.com", "mlions.pro",
    "alions.pro", "dlions.pro", "mivalyo.com", "vidhidefast.com", "filelions.live", "motvy55.store", "filelions.xyz",
    "lumiawatch.top", "filelions.online", "fviplions.com", "egsyxutd.sbs", "filelions.site", "filelions.co", "vidhidepre.com",
    "vidhidepro.com", "vidhidevip.com", "e4xb5c2xnz.sbs", "taylorplayer.com", "ryderjet.com", "techradar.ink", "anime7u.com",
    "coolciima.online", "gsfomqu.sbs", "bingezove.com", "katomen.online", "vidhide.fun", "6sfkrspw4u.sbs", "dingtezuni.com",
    "dinisglows.com", "dintezuvio.com",
    "earnvids.xyz",  # add 211126: a parked domain now; the EarnVids files play on callistanise.com
))
FILELIONS_LIVE_HOST = "callistanise.com"
# the embedding site on the allow list of the earnvids.xyz uploads (TopCinema's current domain; topcinemaa.co is refused)
EARNVIDS_REFERER = "https://topcinemaa.one/"
# add 211126: LuluStream domains without DNS (survey 21.11.2026); the same file ids play on lulustream.com
LULU_DEAD_DOMAINS = frozenset(("lulust.com", "luluvdo.com", "luluvdoo.com", "luluvid.com", "luluvido.com"))
LULU_LIVE_HOST = "lulustream.com"
# vidsp.net (parserVIDSP): the /dl answer {"file", "seed"} is XTEA-CBC encrypted, the key is an XTEA-CBC hash of
# the seed; seed and plain text have the digits 0<->5, 1<->6, 2<->7 swapped. Key and IV of the hash: "abcd" "bcde" ...
VIDSP_DIGIT_SWAP = {"0": "5", "1": "6", "2": "7", "5": "0", "6": "1", "7": "2"}
VIDSP_HASH_KEY = (0x61626364, 0x62636465, 0x63646566, 0x64656667)
VIDSP_IV = VIDSP_HASH_KEY[:2]
XTEA_DELTA = 0x9E3779B9
MASK32 = 0xFFFFFFFF


def _xteaMix(v):
    return ((((v << 4) & MASK32) ^ (v >> 5)) + v) & MASK32


def _xteaEncrypt(v0, v1, key):
    total = 0
    for _i in range(32):
        v0 = (v0 + (_xteaMix(v1) ^ ((total + key[total & 3]) & MASK32))) & MASK32
        total = (total + XTEA_DELTA) & MASK32
        v1 = (v1 + (_xteaMix(v0) ^ ((total + key[(total >> 11) & 3]) & MASK32))) & MASK32
    return v0, v1


def _xteaDecrypt(v0, v1, key):
    total = (XTEA_DELTA * 32) & MASK32
    for _i in range(32):
        v1 = (v1 - (_xteaMix(v0) ^ ((total + key[(total >> 11) & 3]) & MASK32))) & MASK32
        total = (total - XTEA_DELTA) & MASK32
        v0 = (v0 - (_xteaMix(v1) ^ ((total + key[total & 3]) & MASK32))) & MASK32
    return v0, v1


def _vidspSwapDigits(text):
    return "".join(VIDSP_DIGIT_SWAP.get(c, c) for c in text)


def _vidspKey(seed):
    # [pad length] + seed, zero padded to 16 bytes; two XTEA-CBC chains over the 8 byte halves of every block
    seed = bytearray(ensure_binary(seed))
    data = bytearray([(16 - (len(seed) + 1) % 16) % 16]) + seed
    data += bytearray(-len(data) % 16)
    words = struct.unpack(">%dI" % (len(data) // 4), bytes(data))
    h1 = h2 = VIDSP_IV
    for i in range(0, len(words), 4):
        a = _xteaEncrypt(words[i] ^ h1[0], words[i + 1] ^ h1[1], VIDSP_HASH_KEY)
        b = _xteaEncrypt(words[i + 2] ^ h2[0], words[i + 3] ^ h2[1], VIDSP_HASH_KEY)
        h1, h2 = (a[1], b[0]), (b[1], a[0])
    return h1 + h2


def vidspDecrypt(fileStr, seed):
    # base64url -> XTEA-CBC (IV "abcdbcde") -> first byte & 7 = padding at the end; "" for anything malformed
    try:
        raw = bytearray(base64.b64decode(ensure_str(fileStr).replace("-", "+").replace("_", "/") + "=" * (-len(fileStr) % 4)))
    except Exception:
        printExc()
        return ""
    if not raw or len(raw) % 8:
        return ""
    key = _vidspKey(_vidspSwapDigits(ensure_str(seed)))
    words = struct.unpack(">%dI" % (len(raw) // 4), bytes(raw))
    iv = VIDSP_IV
    out = []
    for i in range(0, len(words), 2):
        v0, v1 = _xteaDecrypt(words[i], words[i + 1], key)
        out.extend((v0 ^ iv[0], v1 ^ iv[1]))
        iv = (words[i], words[i + 1])
    plain = bytearray(struct.pack(">%dI" % len(out), *out))
    plain = plain[1:len(plain) - (plain[0] & 7)]
    return ensure_str(_vidspSwapDigits(plain.decode("latin-1")))


def _removeOldPlaylists(prefix):
    # local playlists of earlier titles: the tokens in them are valid for a few hours only
    try:
        for name in os.listdir(GetTmpDir()):
            if name.startswith(prefix) and os.path.getmtime(GetTmpDir(name)) < time.time() - 4 * 3600:
                rm(GetTmpDir(name))
    except Exception:
        printExc()


def _resolveTimeIsUp(start, links):
    # servers asked one after another: with links found the user does not wait for more than a minute
    return time.time() - start > (60 if links else 120)


class pageParser(CaptchaHelper):
    HTTP_HEADER = {"User-Agent": "Mozilla/5.0 (Windows NT 6.1; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/59.0.3071.115 Safari/537.36", "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8", "Content-type": "application/x-www-form-urlencoded"}
    FICHIER_DOWNLOAD_NUM = 0

    def __init__(self):
        self.cm = common()
        self.captcha = captchaParser()
        self.ytParser = None
        self.bbcIE = None
        self.COOKIE_PATH = GetCookieDir("")

    def getPageCF(self, baseUrl, addParams={}, post_data=None):
        addParams["cloudflare_params"] = {"cookie_file": addParams["cookiefile"], "User-Agent": addParams["header"]["User-Agent"]}
        sts, data = self.cm.getPageCFProtection(baseUrl, addParams, post_data)
        return sts, data

    def getYTParser(self):
        if self.ytParser is None:
            try:
                from Plugins.Extensions.IPTVPlayer.libs.youtubeparser import YouTubeParser

                self.ytParser = YouTubeParser()
            except Exception:
                printExc()
                self.ytParser = None
        return self.ytParser

    def getBBCIE(self):
        if self.bbcIE is None:
            try:
                from Plugins.Extensions.IPTVPlayer.libs.youtube_dl.extractor.bbc import BBCCoUkIE

                self.bbcIE = BBCCoUkIE()
            except Exception:
                self.bbcIE = None
                printExc()
        return self.bbcIE

    def parserVRRATOP(self, baseUrl):
        printDBG("parserVRRATOP baseUrl[%s]" % baseUrl)
        urltab = []
        HTTP_HEADER = self.cm.getDefaultHeader()
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            return []
        handshake = self.cm.ph.getSearchGroups(data, r"""var HANDSHAKE = "([^"]+)";""")[0]
        if not handshake:
            handshake = self.cm.ph.getSearchGroups(data, r"""HANDSHAKE\s*=\s*["']([^"^']+?)["']""")[0]
        if not handshake:
            printDBG("parserVRRATOP: Handshake token not found")
            return []
        api_url = "https://vrra.top/api/manifest"
        HTTP_HEADER.update({"Content-Type": "application/json", "X-Requested-With": "XMLHttpRequest", "Referer": baseUrl})
        json_data = json_dumps({"h": handshake})
        sts, resp = self.cm.getPage(api_url, {"header": HTTP_HEADER, "raw_post_data": True}, json_data)
        if not sts:
            printDBG("parserVRRATOP: API request failed")
            return []
        try:
            resp_json = json_loads(resp)
            video_url = resp_json.get("url", "")
        except TypeError:
            printDBG("parserVRRATOP: Failed to parse JSON response")
            return []
        if video_url and self.cm.isValidUrl(video_url):
            host = "https://vrra.top/"
            url = urlparser.decorateUrl(video_url, {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": host, "Origin": host[:-1], "iptv_proto": "m3u8"})
            if ".m3u8" in video_url:
                urltab.extend(getDirectM3U8Playlist(url, sortWithMaxBitrate=99999999))
            else:
                urltab.append({"name": "vrra.top", "url": url})
        return urltab

    def parserFREEDISC(self, baseUrl):  # update 101026: current user agent, no traceback for a page without ld+json
        urltab = []
        COOKIE_FILE = GetCookieDir("FreeDiscPL.cookie")
        HTTP_HEADER = {"User-Agent": self.cm.getDefaultHeader(browser="chrome")["User-Agent"], "Accept": "text/html", "Accept-Encoding": "gzip, deflate"}
        params = {"header": HTTP_HEADER, "cookiefile": COOKIE_FILE, "use_cookie": True, "save_cookie": True, "load_cookie": True}
        videoId = self.cm.ph.getSearchGroups(baseUrl, r"""\,f\-([0-9]+?)[^0-9]""")[0]
        if videoId == "":
            videoId = self.cm.ph.getSearchGroups(baseUrl, """/video/([0-9]+?)[^0-9]""")[0]
        rest = baseUrl.split("/")[-1].split(",")[-1]
        idx = rest.rfind("-")
        if idx != -1:
            rest = rest[:idx] + ".mp4"
            videoUrl = "https://stream.freedisc.pl/video/%s/%s" % (videoId, rest)
            try:
                params2 = dict(params)
                params2["max_data_size"] = 0
                params2["header"] = dict(HTTP_HEADER)
                params2["header"].update({"Referer": "https://freedisc.pl/static/player/v612/jwplayer.flash.swf"})
                sts, data = self.cm.getPage(videoUrl, params2)
                if self.cm.meta["status_code"] == 200:
                    cookieHeader = self.cm.getCookieHeader(COOKIE_FILE, [], False)
                    urltab.append({"name": "[prepared] freedisc.pl", "url": urlparser.decorateUrl(self.cm.meta["url"], {"Cookie": cookieHeader, "Referer": params2["header"]["Referer"], "User-Agent": params2["header"]["User-Agent"]})})
            except Exception:
                printExc()
        params.update({"load_cookie": False, "cookiefile": GetCookieDir("FreeDiscPL_2.cookie")})
        tmpUrls = []
        if "/embed/" not in baseUrl:
            sts, data = self.cm.getPage(baseUrl, params)
            if not sts:
                return urltab
            tmp = self.cm.ph.getDataBeetwenMarkers(data, '<script type="application/ld+json">', "</script>", False)[1]
            if tmp.strip():
                try:
                    tmp = json_loads(tmp)
                    tmp = tmp["embedUrl"].split("?file=")
                    if tmp[1].startswith("https"):
                        urltab.append({"name": "freedisc.pl", "url": urlparser.decorateUrl(tmp[1], {"Referer": tmp[0], "User-Agent": HTTP_HEADER["User-Agent"]})})
                        tmpUrls.append(tmp[1])
                except Exception:
                    printExc()
            videoUrl = self.cm.ph.getSearchGroups(data, """<iframe[^>]+?src=["'](http[^"^']+?/embed/[^"^']+?)["']""", 1, True)[0]
        else:
            videoUrl = baseUrl
        if videoUrl != "":
            params["load_cookie"] = True
            params["header"]["Referer"] = baseUrl
            sts, data = self.cm.getPage(videoUrl, params)
            if sts:
                videoUrl = self.cm.ph.getSearchGroups(data, """data-video-url=["'](http[^"^']+?)["']""", 1, True)[0]
                if videoUrl == "":
                    videoUrl = self.cm.ph.getSearchGroups(data, r"""player.swf\?file=(http[^"^']+?)["']""", 1, True)[0]
                if videoUrl.startswith("https") and videoUrl not in tmpUrls:
                    urltab.append({"name": "freedisc.pl", "url": urlparser.decorateUrl(videoUrl, {"Referer": "https://freedisc.pl/static/player/v612/jwplayer.flash.swf", "User-Agent": HTTP_HEADER["User-Agent"]})})
        return urltab

    def parserCDA(self, inUrl):
        printDBG("parserCDA inUrl[%r]" % inUrl)
        COOKIE_FILE = GetCookieDir("cdapl.cookie")
        self.cm.clearCookie(COOKIE_FILE, removeNames=["vToken"])
        HTTP_HEADER = {"User-Agent": "Mozilla/5.0 (PlayStation 4 4.71) AppleWebKit/601.2 (KHTML, like Gecko)"}
        defaultParams = {"header": HTTP_HEADER, "use_cookie": True, "load_cookie": True, "save_cookie": True, "cookiefile": COOKIE_FILE}

        def getPage(url):
            sts, data = self.cm.getPage(url, defaultParams)
            if self.cm.meta.get("status_code") == 429:
                GetIPTVSleep().Sleep(61)
                sts, data = self.cm.getPage(url, defaultParams)
            return sts, data

        def _decorateUrl(inUrl, referer):
            cookies = []
            cj = self.cm.getCookie(COOKIE_FILE)
            for cookie in cj:
                if (cookie.name == "vToken" and cookie.path in inUrl) or cookie.name == "PHPSESSID":
                    cookies.append("%s=%s;" % (cookie.name, cookie.value))
            retUrl = strwithmeta(inUrl)
            retUrl.meta["User-Agent"] = HTTP_HEADER["User-Agent"]
            retUrl.meta["Referer"] = referer
            retUrl.meta["Cookie"] = " ".join(cookies)
            retUrl.meta["iptv_proto"] = "http"
            retUrl.meta["iptv_urlwithlimit"] = False
            retUrl.meta["iptv_livestream"] = False
            return retUrl

        def getVideoData(data):
            tmp = self.cm.ph.getDataBeetwenMarkers(data, "player_data='", "'", False)[1].strip()
            if tmp == "":
                tmp = self.cm.ph.getDataBeetwenMarkers(data, 'player_data="', '"', False)[1].strip()
            if tmp:
                try:
                    return json_loads(clean_html(tmp).replace("&quot;", '"')).get("video") or {}
                except Exception:
                    printExc()
            return {}

        def decodeFile(dat):
            # obfuscated progressive mp4 link (same decoding as ResolveURL / yt-dlp cda)
            if not dat or self.cm.isValidUrl(dat):
                return dat or ""
            for marker in ("_XDDD", "_CDA", "_ADC", "_CXD", "_QWE", "_Q5", "_IKSDE"):
                dat = dat.replace(marker, "")
            dat = "".join(chr(33 + (ord(c) + 14) % 94) if 32 < ord(c) < 127 else c for c in urllib_unquote(dat))
            dat = dat.replace(".cda.mp4", "").replace(".2cda.pl", ".cda.pl").replace(".3cda.pl", ".cda.pl")
            if "/upstream" in dat:
                return "https://" + dat.replace("/upstream", ".mp4/upstream")
            return "https://" + dat + ".mp4"

        if "/video/" not in inUrl and "ebd.cda.pl/" not in inUrl:
            # a cda page that is not a video page: look for the link to the video
            sts, data = getPage(inUrl)
            if sts:
                sts, match = self.cm.ph.getDataBeetwenMarkers(data, "Link do tego video:", "</a>", False)
                if sts:
                    match = self.cm.ph.getSearchGroups(match, 'href="([^"]+?)"')[0]
                else:
                    match = self.cm.ph.getSearchGroups(data, "link[ ]*?:[ ]*?'([^']+?/video/[^']+?)'")[0]
                if match.startswith("http"):
                    inUrl = match
        if "/video/" in inUrl:
            inUrl = "https://ebd.cda.pl/620x368/" + self.cm.ph.getSearchGroups(inUrl + "/", "/video/([^/]+?)/")[0]
        else:
            inUrl = inUrl.split("?", 1)[0].rstrip("/")
            if inUrl.endswith("/vfilm"):
                inUrl = inUrl[:-6]

        sts, data = getPage(inUrl)
        video = getVideoData(data) if sts else {}
        if not video:
            if sts and ("pakietu premium" in data or "premiumAccess(" in data):
                SetIPTVPlayerLastHostError(_("This video is Premium-only content."))
            elif self.cm.meta.get("status_code") == 404:
                SetIPTVPlayerLastHostError(_("The video has been removed."))
            return []

        videoUrls = []
        if video.get("file"):
            # legacy progressive mp4: one embed page per quality, each with its own obfuscated "file"
            qualities = video.get("qualities") or {}
            for name, code in list(qualities.items()) or [("", "")]:
                if name == "auto":
                    continue
                pageUrl = inUrl
                qVideo = video
                if name and code != video.get("quality"):
                    pageUrl = "%s/vfilm?wersja=%s&a=1&t=0" % (inUrl, name)
                    sts, qData = getPage(pageUrl)
                    qVideo = getVideoData(qData) if sts else {}
                url = decodeFile(qVideo.get("file", ""))
                if url.startswith("http") and url not in [item["url"] for item in videoUrls]:
                    videoUrls.append({"name": ("cda.pl %s" % name).strip(), "url": _decorateUrl(url, pageUrl)})
            videoUrls.sort(key=lambda item: int(self.cm.ph.getSearchGroups(item["name"], r"(\d+)p")[0] or 0), reverse=True)
        if not videoUrls and (video.get("manifest_drm_proxy") or video.get("manifest_drm_header")):
            SetIPTVPlayerLastHostError(_("Video with DRM protection."))
            return []
        hlsUrl = video.get("manifest_apple", "")
        if not videoUrls and hlsUrl:
            # cda now serves only DASH/HLS manifests ("file" is empty); the CDN wants the player User-Agent
            hlsUrl = urlparser.decorateUrl(hlsUrl, {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": inUrl})
            for item in getDirectM3U8Playlist(hlsUrl, checkExt=False, checkContent=True, sortWithMaxBitrate=999999999):
                if item.get("width") and item.get("height"):
                    item["name"] = "cda.pl %dx%d" % (item["width"], item["height"])
                else:
                    item["name"] = "cda.pl " + item["name"]
                videoUrls.append(item)
        return videoUrls

    def parserDAILYMOTION(self, baseUrl):  # fix 180226
        printDBG("parserDAILYMOTION %s" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        # add 131126: meta "embedder" (the site whose player the video is limited to, e.g. kanald.com.tr) - the
        # metadata only answers with that embedder ("KanalD has limited its access"); fresh cookies, no video page
        embedder = baseUrl.meta.get("embedder", "")
        COOKIE_FILE = self.COOKIE_PATH + "dailymotion.cookie"
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome") if embedder else self.cm.getDefaultHeader()
        httpParams = {"header": HTTP_HEADER, "use_cookie": True, "save_cookie": True, "load_cookie": True, "cookiefile": COOKIE_FILE, "collect_all_headers": True}
        video_id = re.search(r"(?:video=|/video/|//dai\.ly/)([A-Za-z0-9]+)", baseUrl)
        if not video_id:
            printDBG("parserDAILYMOTION -- Video id not found")
            return []
        urlsTab = []
        metadataUrl = "https://www.dailymotion.com/player/metadata/video/" + video_id.group(1)
        if embedder:
            metadataUrl += "?embedder=" + urllib_quote(embedder, safe="")
            sts, data = self.cm.getPage(metadataUrl, dict(httpParams, load_cookie=False))
        else:
            sts, data = self.cm.getPage(baseUrl, httpParams)
            sts, data = self.cm.getPage(metadataUrl, httpParams)
        if sts:
            try:
                metadata = json_loads(data)
                error = metadata.get("error")
                if error:
                    # e.g. DM005 "removed" (410) - the keys vary, raw_message is not always there
                    title = error.get("title") or error.get("raw_message") or error.get("message") or ""
                    printDBG("Error accessing metadata: %s " % title)
                    SetIPTVPlayerLastHostError(title or _("Content not available"))
                    return []
                for quality, media_list in metadata["qualities"].items():
                    for m in media_list:
                        media_url = m.get("url")
                        media_type = m.get("type")
                        if not media_url or media_type == "application/vnd.lumberjack.manifest":
                            continue
                        # embedder-limited video: no dailymotion Referer (as kanald's own resolver requested it)
                        media_url = urlparser.decorateUrl(media_url, {} if embedder else {"Referer": baseUrl})
                        if media_type == "application/x-mpegURL":
                            # variantCheck=False: the variants end in "#cell=...", without it their separate audio (live) is lost
                            tmpTab = getDirectM3U8Playlist(media_url, False, variantCheck=False, checkContent=True, sortWithMaxBitrate=99999999, cookieParams={"header": HTTP_HEADER, "cookiefile": COOKIE_FILE, "use_cookie": True, "save_cookie": True, "load_cookie": True})
                            cookieHeader = self.cm.getCookieHeader(COOKIE_FILE)
                            for tmp in tmpTab:
                                hlsMeta = {"iptv_proto": "m3u8", "Cookie": cookieHeader, "User-Agent": HTTP_HEADER["User-Agent"]}
                                urlMeta = getattr(tmp["url"], "meta", {})
                                if tmp["url"].startswith("merge://") and urlMeta.get("video_url") and urlMeta.get("audio_url"):
                                    hlsMeta.update({"video_url": strwithmeta(urlMeta["video_url"].split("#", 1)[0], hlsMeta), "audio_url": strwithmeta(urlMeta["audio_url"].split("#", 1)[0], hlsMeta), "ff_out_container": "mpegts"})
                                    redirectUrl = urlparser.decorateUrl("merge://audio_url|video_url", hlsMeta)
                                else:
                                    hlsUrl = self.cm.ph.getSearchGroups(tmp["url"], r"""(https?://[^'^"]+?\.m3u8[^'^"]*?)#?""")[0]
                                    redirectUrl = strwithmeta(hlsUrl, hlsMeta)
                                urlsTab.append({"name": "dailymotion.com: %sp hls" % (tmp.get("heigth", "0")), "url": redirectUrl, "quality": tmp.get("heigth", "0")})
                        else:
                            urlsTab.append({"name": quality, "url": media_url})
            except Exception:
                printExc()
        return urlsTab

    def parserVIMEO(self, baseUrl):  # add 031026 (ResolveURL vimeo.py: player config JSON)
        # vimeo.com/<id>[/<hash>], vimeo.com/channels|groups|showcase/.../<id>, player.vimeo.com/video/<id>[?h=<hash>]
        printDBG("parserVIMEO baseUrl[%s]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        match = re.search(r"/videos?/(\d{5,})(?:/([0-9a-f]{6,}))?(?:[/?#]|$)", baseUrl)
        if not match:
            match = re.search(r"vimeo\.com/(?:[^/?#]+/)*?(\d{5,})(?:/([0-9a-f]{6,}))?(?:[/?#]|$)", baseUrl)
        if not match:
            return []
        videoId = match.group(1)
        videoHash = match.group(2) or self.cm.ph.getSearchGroups(baseUrl, r"[?&]h=([0-9a-f]+)")[0]
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        HTTP_HEADER["Referer"] = baseUrl.meta.get("Referer", "") or "https://vimeo.com/"
        query = ("?h=%s" % videoHash) if videoHash else ""
        playerUrl = "https://player.vimeo.com/video/%s%s" % (videoId, query)

        playerConfig = None
        sts, data = self.cm.getPage(playerUrl, {"header": HTTP_HEADER})
        if sts:
            start = data.find("window.playerConfig")
            start = data.find("{", start) if start > -1 else -1
            if start > -1:
                try:
                    from json import JSONDecoder
                    # raw_decode only finds where the object ends; json_loads parses it the plugin's way
                    # (utf-8 str on Python 2)
                    end = JSONDecoder().raw_decode(data, start)[1]
                    playerConfig = json_loads(data[start:end])
                except Exception:
                    printExc()
        if not isinstance(playerConfig, dict):
            sts, data = self.cm.getPage("https://player.vimeo.com/video/%s/config%s" % (videoId, query), {"header": HTTP_HEADER})
            try:
                playerConfig = json_loads(data) if sts else None
            except Exception:
                playerConfig = None
        if not isinstance(playerConfig, dict) or not isinstance(playerConfig.get("request"), dict):
            SetIPTVPlayerLastHostError(_("Vimeo: this video is private, removed or may only be played on the site that embeds it."))
            return []

        playerHeader = {"Referer": "https://player.vimeo.com/", "Origin": "https://player.vimeo.com", "User-Agent": HTTP_HEADER["User-Agent"]}
        subTracks = []
        for track in playerConfig["request"].get("text_tracks") or []:
            subUrl = track.get("url", "")
            if subUrl.startswith("/"):
                subUrl = "https://player.vimeo.com" + subUrl
            if self.cm.isValidUrl(subUrl):
                subTracks.append({"title": track.get("label") or track.get("lang", ""), "url": subUrl, "lang": track.get("lang", ""), "format": "vtt"})

        urlTab = []
        files = playerConfig["request"].get("files") or {}
        for item in sorted(files.get("progressive") or [], key=lambda x: int(x.get("height", 0) or 0), reverse=True):
            if item.get("url"):
                meta = dict(playerHeader)
                if subTracks:
                    meta["external_sub_tracks"] = subTracks
                urlTab.append({"name": "vimeo.com: %s mp4" % item.get("quality", ""), "url": urlparser.decorateUrl(item["url"], meta)})

        hls = files.get("hls") or {}
        cdns = hls.get("cdns") or {}
        cdnOrder = [hls.get("default_cdn")] + sorted([key for key in cdns if key != hls.get("default_cdn")])
        hlsUrl = ""
        drm = False
        for cdn in cdnOrder:
            for key in ("avc_url", "url"):
                url = (cdns.get(cdn) or {}).get(key, "")
                if not url:
                    continue
                if "/drm/" in url:
                    drm = True
                    continue
                hlsUrl = url
                break
            if hlsUrl:
                break
        if hlsUrl:
            meta = dict(playerHeader)
            meta["iptv_proto"] = "m3u8"
            if subTracks:
                meta["external_sub_tracks"] = subTracks
            urlTab.extend(getDirectM3U8Playlist(urlparser.decorateUrl(hlsUrl, meta), checkExt=False, checkContent=True, sortWithMaxBitrate=99999999))
        if not urlTab and drm:
            SetIPTVPlayerLastHostError(_("Video with DRM protection."))
        return urlTab

    def parserVK(self, baseUrl):  # update 211126 - public videos without a login (video.getEmbed); login path unchanged
        printDBG("parserVK url[%s]" % baseUrl)
        COOKIE_FILE = GetCookieDir("vkcom.cookie")
        HTTP_HEADER = {"User-Agent": self.cm.getDefaultUserAgent("chrome")}
        params = {"header": HTTP_HEADER, "cookiefile": COOKIE_FILE, "use_cookie": True, "save_cookie": True, "load_cookie": True}

        def _doLogin(login, password):
            rm(COOKIE_FILE)
            loginUrl = "https://vk.com/login"
            sts, data = self.cm.getPage(loginUrl, params)
            if not sts:
                return False
            data = self.cm.ph.getDataBeetwenMarkers(data, '<form method="post"', "</form>", False, False)[1]
            action = self.cm.ph.getSearchGroups(data, """action=['"]([^'^"]+?)['"]""")[0]
            post_data = dict(re.findall(r'<input[^>]*name="([^"]*)"[^>]*value="([^"]*)"[^>]*>', data))
            post_data.update({"email": login, "pass": password})
            if not self.cm.isValidUrl(action):
                return False
            params["header"]["Referer"] = loginUrl
            sts, data = self.cm.getPage(action, params, post_data)
            if not sts:
                return False
            sts, data = self.cm.getPage("https://vk.com/", params)
            if not sts:
                return False
            if "logout_link" not in data:
                return False
            return True

        def _hlsOrNothing(hlsUrl, meta):
            if not self.cm.isValidUrl(hlsUrl):
                return []
            return getDirectM3U8Playlist(strwithmeta(hlsUrl, meta), checkExt=False, checkContent=True, sortWithMaxBitrate=999999999)

        def _embedApi(ids, videoHash):
            # add 211126: the embed page is an app now - the player asks api.vkvideo.ru video.getEmbed with the
            # anonymous web token of the page; public videos play without a login (files: mp4_<height>, hls_ondemand)
            embedUrl = "https://vkvideo.ru/video_ext.php?oid=%s&id=%s" % ids.groups() + ("&hash=" + videoHash if videoHash else "")
            sts, data = self.cm.getPage(embedUrl, {"header": HTTP_HEADER})
            token = ph.search(data, r'''webToken\s*:\s*\{\s*"access_token"\s*:\s*"([^"]+)''')[0] if sts else ""
            if not token:
                printDBG("parserVK no anonymous web token")
                return []
            post = {"owner_id": ids.group(1), "video_id": ids.group(2), "access_token": token}
            if videoHash:
                post["hash"] = videoHash
            header = dict(HTTP_HEADER, Origin="https://vkvideo.ru", Referer="https://vkvideo.ru/")
            files = {}
            for attempt in range(3):  # like the player: an answer without files now and then, the next one has them
                sts, data = self.cm.getPage("https://api.vkvideo.ru/method/video.getEmbed?v=5.289", {"header": header}, post)
                try:
                    js = json_loads(data) if sts else {}
                except Exception:
                    printExc()
                    js = {}
                if js.get("error"):
                    printDBG("parserVK video.getEmbed error %s" % js["error"])
                    return []
                files = ((js.get("response") or {}).get("video") or {}).get("files") or {}
                if files:
                    break
                printDBG("parserVK video.getEmbed without files (attempt %d)" % (attempt + 1))
            meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": "https://vkvideo.ru/"}
            links = []
            for height in sorted((int(k[4:]) for k in files if re.match(r"mp4_\d+$", k)), reverse=True):
                links.append({"name": "vk.com: %dp" % height, "url": strwithmeta(files["mp4_%d" % height], meta)})
            return links or _hlsOrNothing(files.get("hls_ondemand", ""), meta)

        def _alVideo(ids):
            # add 211126: second way without a login, after ResolveURL vk.py - POST al_video.php?act=show: the player
            # params (url<height>, hls / hls_live / hls_ondemand) in the "payload" list, also for live videos
            header = dict(HTTP_HEADER, Referer="https://vk.com/", Origin="https://vk.com")
            header["X-Requested-With"] = "XMLHttpRequest"
            sts, data = self.cm.getPage("https://vk.com/al_video.php?act=show", {"header": header}, {"act": "show", "al": "1", "video": "%s_%s" % ids.groups()})
            try:
                js = json_loads(data[4:] if data.startswith("<!--") else data) if sts else {}
            except Exception:
                printExc()
                js = {}
            player = {}
            for item in (js.get("payload") or []) if isinstance(js, dict) else []:
                for entry in item if isinstance(item, list) else []:
                    if isinstance(entry, dict) and isinstance(entry.get("player"), dict) and entry["player"].get("params"):
                        player = entry["player"]["params"][0]
            if not isinstance(player, dict):
                return []
            meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": "https://vk.com/"}
            links = []
            for height in sorted((int(k[3:]) for k in player if re.match(r"url\d+$", k)), reverse=True):
                if self.cm.isValidUrl(player["url%d" % height]):
                    links.append({"name": "vk.com: %dp" % height, "url": strwithmeta(player["url%d" % height], meta)})
            return links or _hlsOrNothing(player.get("hls") or player.get("hls_live") or player.get("hls_ondemand") or "", meta)

        if baseUrl.startswith("http://"):  # NOSONAR
            baseUrl = "https" + baseUrl[4:]
        ids = re.search(r"[?&]oid=(-?\d+)&(?:amp;)?id=(\d+)", baseUrl) or re.search(r"video(-?\d+)_(\d+)", baseUrl)
        if ids:
            videoHash = ph.search(baseUrl, r"[?&](?:amp;)?hash=([0-9a-f]+)")[0]
            movieUrls = _embedApi(ids, videoHash)
            if not movieUrls:
                printDBG("parserVK video.getEmbed gave nothing -> al_video.php")
                movieUrls = _alVideo(ids)
            if movieUrls:
                return movieUrls
        sts, data = self.cm.getPage(baseUrl, params)
        if not sts:
            return False
        login = config.plugins.iptvplayer.vkcom_login.value
        password = config.plugins.iptvplayer.vkcom_password.value
        # first call of this session: no remembered login yet (not an error)
        if not hasattr(self, "vkcom_login"):
            rm(COOKIE_FILE)
            self.vkcom_login = ""
            self.vkcom_pass = ""
        vkcom_login = self.vkcom_login
        vkcom_pass = self.vkcom_pass
        if '<div id="video_ext_msg">' in data or vkcom_login != login or vkcom_pass != password:
            rm(COOKIE_FILE)
            self.vkcom_login = login
            self.vkcom_pass = password
            if login.strip() == "" or password.strip() == "":
                # the embed's own reason first (e.g. "hidden by privacy settings") - a login only helps if it has access
                siteMsg = self.cm.ph.getDataBeetwenMarkers(data, '<div id="video_ext_msg">', "</div>", False)[1]
                siteMsg = clean_html(siteMsg).strip()
                msg = _("To watch videos from https://vk.com/ you need to login.\nPlease fill your login and password in the IPTVPlayer configuration.")
                sessionEx = MainSessionWrapper()
                sessionEx.waitForFinishOpen(MessageBox, (siteMsg + "\n\n" + msg) if siteMsg else msg, type=MessageBox.TYPE_INFO, timeout=10)
                return False
            elif not _doLogin(login, password):
                sessionEx = MainSessionWrapper()
                sessionEx.waitForFinishOpen(MessageBox, _('Login user "%s" to https://vk.com/ failed!\nPlease check your login data in the IPTVPlayer configuration.') % login, type=MessageBox.TYPE_INFO, timeout=10)
                return False
            else:
                sts, data = self.cm.getPage(baseUrl, params)
                if not sts:
                    return False
        movieUrls = []
        # fix 201026: "trailer": {"mp4_240": ..., "mp4_1080": ...} next to the video's "files" is the short silent hover
        # preview - its links looked like a second set of qualities and played a few seconds without sound (box log)
        data = re.sub(r'''"trailer"\s*:\s*\{[^{}]*\}''', '"trailer":{}', data)
        item = self.cm.ph.getSearchGroups(data, r"""['"]?cache([0-9]+?)['"]?[=:]['"]?(http[^"]+?\.mp4[^;^"^']*)[;"']""", 2)
        if item[1] != "":
            cacheItem = {"name": "vk.com: " + item[0] + "p (cache)", "url": item[1].replace("\\/", "/")}
        else:
            cacheItem = None
        tmpTab = re.findall(r"""['"]?url([0-9]+?)['"]?[=:]['"]?(http[^"]+?\.mp4[^;^"^']*)[;"']""", data)
        # current player params: "mp4_720":"https:\/\/vkvd...okcdn.ru\/?..." (no .mp4 in the url)
        tmpTab.extend(re.findall(r'''"mp4_([0-9]+)":"(https?:[^"]+)"''', data))
        # prepare urls list without duplicates
        for item in tmpTab:
            item = list(item)
            if item[1].endswith("&amp"):
                item[1] = item[1][:-4]
            item[1] = item[1].replace("\\/", "/")
            found = False
            for urlItem in movieUrls:
                if item[1] == urlItem["url"]:
                    found = True
                    break
            if not found:
                movieUrls.append({"name": "vk.com: " + item[0] + "p", "url": item[1]})
        # move default format to first position in urls list
        # default format should be a configurable
        DEFAULT_FORMAT = "vk.com: 720p"
        defaultItem = None
        for idx in range(len(movieUrls)):
            if movieUrls[idx]["name"] == DEFAULT_FORMAT:
                defaultItem = movieUrls[idx]
                del movieUrls[idx]
                break
        movieUrls = movieUrls[::-1]
        if None is not defaultItem:
            movieUrls.insert(0, defaultItem)
        if None is not cacheItem:
            movieUrls.insert(0, cacheItem)
        # the stream urls are bound to the browser family of the page request (srcAg=CHROME):
        # another User-Agent in the player gets "400 Bad Request"
        for item in movieUrls:
            item["url"] = strwithmeta(item["url"], {"User-Agent": HTTP_HEADER["User-Agent"]})
        if not movieUrls:
            hlsUrl = self.cm.ph.getSearchGroups(data, r'''"hls":"(https?:[^"]+)"''')[0].replace("\\/", "/")
            if hlsUrl:
                movieUrls = getDirectM3U8Playlist(strwithmeta(hlsUrl, {"User-Agent": HTTP_HEADER["User-Agent"]}), checkExt=False, checkContent=True, sortWithMaxBitrate=999999999)
        return movieUrls

    def parserYOUTUBE(self, url):
        def __getLinkQuality(itemLink):
            val = itemLink["format"].split("x", 1)[0].split("p", 1)[0]
            try:
                val = int(val) if "x" in itemLink["format"] else int(val) - 1
                return val
            except Exception:
                return 0

        if None is not self.getYTParser():
            try:
                height = config.plugins.iptvplayer.ytDefaultformat.value
                dash = self.getYTParser().isDashAllowed()
                vp9 = self.getYTParser().isVP9Allowed()
            except Exception:
                printDBG("parserYOUTUBE default ytDefaultformat not available here")
                height = "360"
                dash = False
                vp9 = False
            tmpTab, dashTab = self.getYTParser().getDirectLinks(url, dash, dashSepareteList=True, allowVP9=vp9)
            videoUrls = []
            for item in tmpTab:
                url = strwithmeta(item["url"], {"youtube_id": item.get("id", "")})
                videoUrls.append({"name": "YouTube | {0}: {1}".format(item["ext"], item["format"]), "url": url, "format": item.get("format", "")})
            for item in dashTab:
                url = strwithmeta(item["url"], {"youtube_id": item.get("id", "")})
                if item.get("ext", "") == "mpd":
                    videoUrls.append({"name": "YouTube | dash: " + item["name"], "url": url, "format": item.get("format", "")})
                else:
                    videoUrls.append({"name": "YouTube | custom dash: " + item["format"], "url": url, "format": item.get("format", "")})
            videoUrls = CSelOneLink(videoUrls, __getLinkQuality, int(height)).getSortedLinks()
            return videoUrls
        return False

    def parserFILEONETV(self, baseUrl):  # check 030126
        printDBG("parserFILEONETV baseUrl[%s]" % baseUrl)
        url = baseUrl.replace("show/player", "v")
        sts, data = self.cm.getPage(url)
        if not sts:
            return False
        tmp = self.cm.ph.getDataBeetwenMarkers(data, "setup({", "});", True)[1]
        videoUrl = self.cm.ph.getSearchGroups(tmp, """file[^"^']+?["'](https?://[^"^']+?)['"]""")[0]
        if videoUrl == "":
            videoUrl = self.cm.ph.getSearchGroups(data, r"""<source[^>]+?src=([^'^"]+?)\s[^>]*?video/mp4""")[0]
        if videoUrl.startswith("//"):
            videoUrl = "https:" + videoUrl
        if self.cm.isValidUrl(videoUrl):
            return videoUrl
        return False

    def parserUSERSCLOUDCOM(self, baseUrl):  # Need test
        printDBG("parserUSERSCLOUDCOM baseUrl[%s]\n" % baseUrl)
        HTTP_HEADER = {"User-Agent": "Mozilla/5.0 (Linux; U; Android 4.1.1; en-us; androVM for VirtualBox ('Tablet' version with phone caps) Build/JRO03S) AppleWebKit/534.30 (KHTML, like Gecko) Version/4.0 Safari/534.30"}
        COOKIE_FILE = GetCookieDir("userscloudcom.cookie")
        rm(COOKIE_FILE)
        params = {"header": HTTP_HEADER, "cookiefile": COOKIE_FILE, "use_cookie": True, "save_cookie": True, "load_cookie": True}
        sts, data = self.cm.getPage(baseUrl, params)
        if not sts:
            return False
        cUrl = self.cm.meta.get("url", baseUrl)
        errorTab = ["File Not Found", "File was deleted"]
        for errorItem in errorTab:
            if errorItem in data:
                SetIPTVPlayerLastHostError(_(errorItem))
                break
        tmp = self.cm.ph.getDataBeetwenMarkers(data, '<div id="player_code"', "</div>", True)[1]
        tmp = self.cm.ph.getDataBeetwenMarkers(tmp, ">eval(", "</script>")[1]
        # unpack and decode params from JS player script code
        tmp = unpackJSPlayerParams(tmp, VIDUPME_decryptPlayerParams)
        if tmp is not None:
            data = tmp + data
        videoUrl = self.cm.ph.getSearchGroups(data, r"""['"]?file['"]?[ ]*:[ ]*['"]([^"^']+)['"],""")[0]
        if self.cm.isValidUrl(videoUrl):
            return videoUrl
        videoUrl = self.cm.ph.getSearchGroups(data, """<source[^>]+?src=['"]([^'^"]+?)['"][^>]+?["']video""")[0]
        if self.cm.isValidUrl(videoUrl):
            return videoUrl
        sts, data = self.cm.ph.getDataBeetwenMarkers(data, 'method="POST"', "</Form>", False, False)
        if not sts:
            return False
        post_data = dict(re.findall(r'<input[^>]*name="([^"]*)"[^>]*value="([^"]*)"[^>]*>', data))
        params["header"]["Referer"] = cUrl
        params["max_data_size"] = 0
        sts, data = self.cm.getPage(cUrl, params, post_data)
        if sts and "text" not in self.cm.meta["content-type"]:
            return self.cm.meta["url"]

    def parserUPZONECC(self, baseUrl):  # Need test
        printDBG("parserUPZONECC baseUrl[%r]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader()
        referer = baseUrl.meta.get("Referer")
        if referer:
            HTTP_HEADER["Referer"] = referer
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            return False
        cUrl = self.cm.meta["url"]
        if "/embed" not in cUrl:
            url = self.cm.getFullUrl("/embed/" + cUrl.rsplit("/", 1)[(-1)], cUrl)
            sts, tmp = self.cm.getPage(url, {"header": HTTP_HEADER})
            if not sts:
                return False
            data += tmp
            cUrl = self.cm.meta["url"]
        blob = ph.search(data, """['"]([a-zA-Z0-9=]{128,512})['"]""")[0]
        if not blob:
            # upzone.cc caps free-user transfer and then serves a stripped
            # "premium only" page with no player payload (Polish: "Transfer dla
            # darmowych uzytkownikow zostal wyczerpany ... PREMIUM").
            if "wyczerpany" in data or "PREMIUM" in data:
                SetIPTVPlayerLastHostError(_("upzone.cc: free transfer limit reached - PREMIUM account required."))
            return False
        js_params = [{"path": GetJSScriptFile("upzonecc.byte")}]
        js_params.append({"code": "print(cnc(atob('%s')));" % blob})
        ret = js_execute_ext(js_params)
        streamUrl = (ret.get("data", "") if ret else "").strip()
        if not streamUrl:
            return False
        url = self.cm.getFullUrl(streamUrl, cUrl)
        return strwithmeta(url, {"Referer": cUrl, "User-Agent": HTTP_HEADER["User-Agent"]})

    def parser1FICHIERCOM(self, baseUrl):  # Need test
        printDBG("parser1FICHIERCOM baseUrl[%s]" % baseUrl)
        HTTP_HEADER = {
            "User-Agent": "Mozilla/%s%s" % (pageParser.FICHIER_DOWNLOAD_NUM, pageParser.FICHIER_DOWNLOAD_NUM),
            "Accept": "*/*",
            "Accept-Language": "pl,en-US;q=0.7,en;q=0.3",
            "Accept-Encoding": "gzip, deflate",
        }
        pageParser.FICHIER_DOWNLOAD_NUM += 1
        COOKIE_FILE = GetCookieDir("1fichiercom.cookie")
        params = {"header": HTTP_HEADER, "cookiefile": COOKIE_FILE, "use_cookie": True, "load_cookie": True, "save_cookie": True}
        rm(COOKIE_FILE)
        login = config.plugins.iptvplayer.fichiercom_login.value
        password = config.plugins.iptvplayer.fichiercom_password.value
        logedin = False
        if login != "" and password != "":
            url = "https://1fichier.com/login.pl"
            post_data = {"mail": login, "pass": password, "lt": "on", "purge": "on", "valider": "Send"}
            params["header"]["Referer"] = url
            sts, data = self.cm.getPage(url, params, post_data)
            if sts:
                if "My files" in data:
                    logedin = True
                else:
                    error = clean_html(self.cm.ph.getDataBeetwenMarkers(data, '<div class="bloc2"', "</div>")[1])
                    sessionEx = MainSessionWrapper()
                    sessionEx.waitForFinishOpen(MessageBox, _("Login on {0} failed.").format("https://1fichier.com/") + "\n" + error, type=MessageBox.TYPE_INFO, timeout=5)
        sts, data = self.cm.getPage(baseUrl, params)
        if not sts:
            return False
        error = clean_html(self.cm.ph.getDataBeetwenNodes(data, ("<div", ">", "bloc"), ("</div", ">"), False)[1])
        if error != "":
            SetIPTVPlayerLastHostError(error)
        notice = clean_html(self.cm.ph.getDataBeetwenNodes(data, ("<div", ">", "notice"), ("</div", ">"), False)[1])
        # fix 041026: guest page = 'var ct = 60;' countdown, the POST is refused ("all free guest slots in use") before it ends
        countdown = int(self.cm.ph.getSearchGroups(data, r"""var\s+ct\s*=\s*([0-9]+)""")[0] or 0)
        data = self.cm.ph.getDataBeetwenNodes(data, ("<form", ">", "post"), ("</form", ">"), caseSensitive=False)[1]
        printDBG("++++")
        action = self.cm.ph.getSearchGroups(data, """action=['"]([^'^"]+?)['"]""", ignoreCase=True)[0]
        tmp = self.cm.ph.getAllItemsBeetwenMarkers(data, "<input", ">", caseSensitive=False)
        all_post_data = {}
        for item in tmp:
            name = self.cm.ph.getSearchGroups(item, """name=['"]([^'^"]+?)['"]""", ignoreCase=True)[0]
            value = self.cm.ph.getSearchGroups(item, """value=['"]([^'^"]+?)['"]""", ignoreCase=True)[0]
            all_post_data[name] = value
        if "adzone" not in all_post_data and "dl_no_ssl" not in all_post_data:
            # no download form: file removed (404 page) or layout changed (fix 041026: the form has no adzone field any more)
            SetIPTVPlayerLastHostError(notice or error or _("Content not available"))
            return False
        if "use_credits" in data:
            all_post_data["use_credits"] = "on"
            logedin = True
        else:
            logedin = False
        error = clean_html(self.cm.ph.getDataBeetwenMarkers(data, '<span style="color:red">', "</div>")[1])
        if error != "" and not logedin:
            timeout = self.cm.ph.getSearchGroups(error, r"""wait\s+([0-9]+)\s+([a-zA-Z]{3})""", 2, ignoreCase=True)
            printDBG(timeout)
            if timeout[1].lower() == "min":
                timeout = int(timeout[0]) * 60
            elif timeout[1].lower() == "sec":
                timeout = int(timeout[0])
            else:
                timeout = 0
            printDBG(timeout)
            if timeout > 0:
                sessionEx = MainSessionWrapper()
                sessionEx.waitForFinishOpen(MessageBox, error, type=MessageBox.TYPE_INFO, timeout=timeout)
            else:
                SetIPTVPlayerLastHostError(error)
        else:
            SetIPTVPlayerLastHostError(error)
        post_data = {"dl_no_ssl": "on"}
        if "adzone" in all_post_data:
            post_data["adzone"] = all_post_data["adzone"]
        action = urljoin(baseUrl, action)
        if logedin:
            params["max_data_size"] = 0
            params["header"]["Referer"] = baseUrl
            sts = self.cm.getPage(action, params, post_data)[0]
            if not sts:
                return False
            if "text" not in self.cm.meta.get("content-type", ""):
                videoUrl = self.cm.meta["url"]
            else:
                SetIPTVPlayerLastHostError(error)
                videoUrl = ""
        else:
            if countdown > 0:
                GetIPTVSleep().Sleep(min(countdown, 120) + 1)
            params["header"]["Referer"] = baseUrl
            sts, data = self.cm.getPage(action, params, post_data)
            if not sts:
                return False
            videoUrl = self.cm.ph.getSearchGroups(data, """<a[^>]+?href=['"](https?://[^'^"]+?)['"][^>]+?ok btn-general""")[0]
            if not videoUrl:
                # fix 041026: refusal reason in <div class="notice"> ("High demand: all free guest slots are currently in use.")
                notice = clean_html(self.cm.ph.getDataBeetwenNodes(data, ("<div", ">", "notice"), ("</div", ">"), False)[1])
                if notice:
                    SetIPTVPlayerLastHostError(notice)
        error = clean_html(self.cm.ph.getDataBeetwenNodes(data, ("<div", ">", "bloc"), ("</div", ">"), False)[1])
        if error != "":
            SetIPTVPlayerLastHostError(error)
        printDBG(">>> videoUrl[%s]" % videoUrl)
        if self.cm.isValidUrl(videoUrl):
            return videoUrl
        return False

    def parser9STREAM(self, baseUrl):  # add 201126 - 9stream player (if9.ppzj-youtube.cfd/play/<id>, m4ufreetv/m4ustream "#NM")
        # appv1.js (obfuscated): idfile_enc/idUser_enc AES-256-GCM (key = 32 ascii chars, iv = 12 ascii chars) ->
        # POST DOMAIN_API data=AES-GCM({idfile, iduser, domain_play, unixTimestamp}) -> {"status":"success",
        # "type":"url-m3u8-encv1","data":<AES-GCM playlist url>}; socket.io is only the view counter
        printDBG("parser9STREAM baseUrl[%s]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        referer = baseUrl.meta.get("Referer", "")
        HTTP_HEADER = self.cm.getDefaultHeader()
        if referer:
            HTTP_HEADER["Referer"] = referer
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            return []
        fileEnc = self.cm.ph.getSearchGroups(data, r'''idfile_enc\s*=\s*["']([^"']+)''')[0]
        userEnc = self.cm.ph.getSearchGroups(data, r'''idUser_enc\s*=\s*["']([^"']+)''')[0]
        api = self.cm.ph.getSearchGroups(data, r'''DOMAIN_API\s*=\s*["']([^"']+)''')[0]
        if not fileEnc or not userEnc or not self.cm.isValidUrl(api):
            SetIPTVPlayerLastHostError(clean_html(self.cm.ph.getSearchGroups(data, r'''showMsg\(["']([^"']+)''')[0]) or _("Content not available"))
            return []
        subTracks = []
        try:
            for sub in json_loads(self.cm.ph.getSearchGroups(data, r"data_subs\s*=\s*'([^']*)'")[0] or "[]"):
                if self.cm.isValidUrl(sub.get("file", "")):
                    label = sub.get("label") or ""
                    lang = {"turkish": "tr", "english": "en", "french": "fr", "german": "de", "spanish": "es", "portuguese": "pt", "arabic": "ar"}.get(label.lower(), label.lower()[:2])
                    subTracks.append({"title": label or lang, "url": sub["file"], "lang": lang, "format": "vtt"})
        except Exception:
            printExc()

        def aesGcm(text, key, iv, encrypt=False):
            cipher = python_aesgcm.new(ensure_binary(key))
            if encrypt:
                return ensure_str(base64.b64encode(bytes(cipher.seal(ensure_binary(iv), ensure_binary(text)))))
            plain = cipher.open(ensure_binary(iv), base64.b64decode(text))
            return ensure_str(bytes(plain)) if plain else ""

        try:
            idFile = aesGcm(fileEnc, "7bd30d612d2bb1bda34743f8608e68c1", "v3M9zQ2pX7k1")
            idUser = aesGcm(userEnc, "7bd30d612d2bb1bda34743f8608e68c2", "v3M9zQ2pX7k2")
            # domain_play = the embedding site (document.referrer origin), "no-domain" without one
            domain = "/".join(referer.split("/")[:3]) if referer.startswith("http") else "no-domain"
            # the player's key order (py2 dicts have none)
            payload = '{"idfile":%s,"iduser":%s,"domain_play":%s,"unixTimestamp":%d}' % (json_dumps(idFile), json_dumps(idUser), json_dumps(domain), int(time.time()))
            post = aesGcm(payload, "7bd30d612d2bb1bda34743f8608e68c3", "v3M9zQ2pX7k3", True)
        except Exception:
            # new keys on the site: the ids no longer decrypt
            printExc()
            SetIPTVPlayerLastHostError(_("Content not available"))
            return []
        origin = "/".join(baseUrl.split("/")[:3])
        API_HEADER = dict(HTTP_HEADER)
        API_HEADER.update({"Referer": baseUrl, "Origin": origin, "Content-Type": "application/x-www-form-urlencoded"})
        sts, data = self.cm.getPage(api, {"header": API_HEADER}, {"data": post})
        if not sts:
            return []
        try:
            data = json_loads(data)
            url = data.get("data") or ""
            if data.get("status") != "success" or not url:
                # without an embedding site: {"status":"error","msg":"The domain does not allow playback!"}
                SetIPTVPlayerLastHostError(clean_html(data.get("msg") or "") or _("Content not available"))
                return []
            if data.get("type") == "url-m3u8-encv1":
                url = aesGcm(url, "9bd30d612d2bb1bda34743f8608e68c4", "z3M9zQ2pX7k4")
        except Exception:
            printExc()
            return []
        if not self.cm.isValidUrl(url):
            return []
        url = urlparser.decorateUrl(url, {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": origin + "/", "Origin": origin, "external_sub_tracks": subTracks})
        # media playlist without variants; the extensionless segments 302 to <cdn>/....html serving MPEG-TS
        # (text/plain) -> hlsdl buffering
        return requireDownloaderForDisguisedHls(getDirectM3U8Playlist(url, checkExt=False, variantCheck=False, checkContent=True, sortWithMaxBitrate=99999999))

    def parserGOOGLE(self, baseUrl):  # fix 171026 - Google Drive files (geoarabic and others)
        # drive/docs.google.com/file/d/<id>, .../uc?id=<id>: Drive no longer has the fmt_stream_map player data;
        # the public download address (confirm=t skips the "virus scan" page of big files) answers with the file
        # itself, Range requests work. A page instead of the file = private, removed or over its download quota.
        printDBG("parserGOOGLE baseUrl[%s]" % baseUrl)
        fileId = self.cm.ph.getSearchGroups(baseUrl, r"(?:/file/d/|[?&]id=|[?&]docid=)([A-Za-z0-9_-]{25,})")[0]
        if not fileId:
            return []
        HTTP_HEADER = self.cm.getDefaultHeader()
        url = "https://drive.usercontent.google.com/download?id=%s&export=download&confirm=t" % fileId
        params = {"header": dict(HTTP_HEADER, Range="bytes=0-1"), "ignore_http_code_ranges": [(206, 206)]}
        sts, _data = self.cm.getPage(url, params)
        contentType = self.cm.meta.get("content-type", "")
        if not sts or not contentType.startswith(("video/", "audio/", "application/octet-stream")):
            printDBG("parserGOOGLE no file: status[%s] type[%s]" % (self.cm.meta.get("status_code", ""), contentType))
            SetIPTVPlayerLastHostError(_("Content not available"))
            return []
        name = self.cm.ph.getSearchGroups(self.cm.meta.get("content-disposition", ""), r'filename="?([^";]+)')[0]
        return [{"name": "drive.google.com %s" % name if name else "drive.google.com", "url": strwithmeta(url, {"User-Agent": HTTP_HEADER["User-Agent"]})}]

    def parserRUMBLE(self, baseUrl):  # add 241026
        # rumble.com/embed/<id>/ (docchi, lycoris.cafe) or a rumble.com/<id>-<slug>.html page. The player JSON
        # (embedJS) sits behind a Cloudflare rule that refuses browser user agents without a browser TLS
        # fingerprint - a non-browser user agent passes; the CDN takes it as well
        printDBG("parserRUMBLE baseUrl[%s]" % baseUrl)
        HTTP_HEADER = {"User-Agent": "okhttp/4.12.0", "Accept": "*/*"}
        videoId = self.cm.ph.getSearchGroups(baseUrl, r"/embed/([^/?#]+)")[0]
        if not videoId and ".html" in baseUrl:
            sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
            data = data if sts else ""
            videoId = self.cm.ph.getSearchGroups(data, r"""rumble\.com/embed/([^/?#"'\\]+)""")[0] or self.cm.ph.getSearchGroups(data, r'"video"\s*:\s*"([^"]+)"')[0]
        if not videoId:
            return []
        sts, data = self.cm.getPage("https://rumble.com/embedJS/u3/?request=video&ver=2&v=%s" % videoId, {"header": HTTP_HEADER})
        try:
            data = json_loads(data) if sts else {}
        except Exception:
            printExc()
            data = {}
        streams = (data.get("ua") or {}) if isinstance(data, dict) else {}
        if not streams:
            SetIPTVPlayerLastHostError(_("Content not available"))
            return []

        def _quality(key):
            try:
                return int(key)
            except Exception:
                return 0

        meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": "https://rumble.com/"}
        urltab = []
        mp4 = streams.get("mp4") or {}
        for quality in sorted(mp4, key=_quality, reverse=True):
            url = (mp4[quality] or {}).get("url", "") if isinstance(mp4[quality], dict) else ""
            if self.cm.isValidUrl(url):
                urltab.append({"name": "rumble.com %sp mp4" % quality, "url": urlparser.decorateUrl(url, meta)})
        hls = [x.get("url", "") for x in (streams.get("hls") or {}).values() if isinstance(x, dict) and x.get("url")]
        if hls:
            # fix 241026: the variants and segments sit in .tar files with a byte range ("...gaa.tar?r_file=media-0.ts"),
            # which ffmpeg >= 7.1.1 (exteplayer3) refuses ("not in allowed_segment_extensions", box log) - via hlsdl
            variants = getDirectM3U8Playlist(urlparser.decorateUrl(hls[0], meta), checkExt=False, checkContent=True, sortWithMaxBitrate=99999999)
            for item in variants:
                # the variant urls end in ".tar" - without this they would count as plain https files
                item["url"] = strwithmeta(item["url"], dict(getattr(item["url"], "meta", {}), iptv_proto="m3u8"))
            urltab.extend(requireDownloaderForDisguisedHls(variants))
        return urltab

    def parserDTUBE(self, baseUrl):  # add 241026
        # play.d.tube/?v=<id>, d.tube/watch/<id>, d.tube/embed/<id> (docchi): the API names the HLS master
        printDBG("parserDTUBE baseUrl[%s]" % baseUrl)
        videoId = self.cm.ph.getSearchGroups(baseUrl, r"(?:[?&]v=|/watch/|/embed/)([0-9a-zA-Z_-]+)")[0]
        if not videoId:
            return []
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER["Referer"] = "https://d.tube/"
        sts, data = self.cm.getPage("https://api.d.tube/videos/%s" % videoId, {"header": HTTP_HEADER})
        try:
            data = json_loads(data) if sts else {}
        except Exception:
            printExc()
            data = {}
        url = (data.get("video_url") or "") if isinstance(data, dict) else ""
        if not self.cm.isValidUrl(url):
            SetIPTVPlayerLastHostError(_("Content not available"))
            return []
        url = urlparser.decorateUrl(url, {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": "https://d.tube/"})
        if ".m3u8" in url:
            return getDirectM3U8Playlist(url, checkContent=True, sortWithMaxBitrate=99999999)
        return [{"name": "d.tube", "url": url}]

    def parserLYCORIS(self, baseUrl):  # add 241026
        # www.lycoris.cafe/embed?id=<AniList id>&episode=<nr> (docchi): /api/embed has the OpenDrive (od.lk) MP4s
        # per quality and the Polish subtitles (ASS on pixeldrain), else a Rumble mirror
        printDBG("parserLYCORIS baseUrl[%s]" % baseUrl)
        animeId = self.cm.ph.getSearchGroups(baseUrl, r"[?&]id=([0-9]+)")[0]
        episode = self.cm.ph.getSearchGroups(baseUrl, r"[?&]episode=([0-9]+)")[0]
        if not animeId or not episode:
            return []
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER["Referer"] = str(baseUrl)
        sts, data = self.cm.getPage("https://www.lycoris.cafe/api/embed?id=%s&episode=%s" % (animeId, episode), {"header": HTTP_HEADER})
        try:
            data = json_loads(data) if sts else {}
        except Exception:
            printExc()
            data = {}
        info = (data.get("episodeInfo") or {}) if isinstance(data, dict) else {}
        subTracks = []
        subUrl = ensure_str(info.get("PL") or "")
        if self.cm.isValidUrl(subUrl):
            subTracks.append({"title": "Polski", "url": subUrl, "lang": "pl", "format": "ass"})
        urltab = []
        source = info.get("primarySource") or {}
        for key, label in (("FHD", "1080p"), ("HD", "720p"), ("SD", "480p")):
            url = ensure_str(source.get(key) or "") if isinstance(source, dict) else ""
            if self.cm.isValidUrl(url):
                urltab.append({"name": "lycoris.cafe %s" % label, "url": urlparser.decorateUrl(url, {"User-Agent": HTTP_HEADER["User-Agent"], "external_sub_tracks": subTracks})})
        rumbleUrl = ensure_str(info.get("rumbleLink") or "")
        if not urltab and self.cm.isValidUrl(rumbleUrl):
            for item in self.parserRUMBLE(rumbleUrl):
                item["url"] = strwithmeta(item["url"], dict(item["url"].meta, external_sub_tracks=subTracks))
                urltab.append(item)
        if not urltab:
            SetIPTVPlayerLastHostError(_("Content not available"))
        return urltab

    def parserZILLA(self, baseUrl):  # add 241026
        # player.zilla-networks.com/play/<32 hex> (animeav1 "HLS"): fMP4 HLS with .html segments. Cloudflare answers
        # the segments with 403 unless the request carries "Sec-Fetch-Site: same-origin" (Referer/Origin alone do not help)
        printDBG("parserZILLA baseUrl[%s]" % baseUrl)
        videoId = self.cm.ph.getSearchGroups(baseUrl, r"/(?:play|m3u8)/([0-9a-fA-F]{32})")[0]
        if not videoId:
            return []
        host = "https://player.zilla-networks.com"
        HTTP_HEADER = self.cm.getDefaultHeader()
        meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": "%s/play/%s" % (host, videoId), "Origin": host, "Sec-Fetch-Site": "same-origin"}
        url = urlparser.decorateUrl("%s/m3u8/%s" % (host, videoId), meta)
        urltab = requireDownloaderForDisguisedHls(getDirectM3U8Playlist(url, checkExt=False, checkContent=True, sortWithMaxBitrate=99999999))
        # fix 241026: the video is AV1 (box log: sound only, no picture) - the media playlist has no CODECS, so the
        # init segment tells; the link gets "AV1" in its name like getDirectM3U8Playlist() marks such variants
        sts, init = self.cm.getPage("%s/segs/%s/init.html" % (host, videoId), {"header": dict(HTTP_HEADER, **meta)})
        if sts and "av01" in init:
            for item in urltab:
                item["name"] = ("%s AV1" % item.get("name", "")).strip()
        return urltab

    def parserRAPIDVID(self, baseUrl):  # add 241026
        # rapidvid.org|net/vx|vod/<id> (fullhdfilmizlesene): jwplayer page, 404 without a Referer of the film site
        # or of rapidvid itself. The config is window._p8 (vx) or av('...') (vod): reversed base64, each byte minus
        # 1/3/2 ("K9L" key), base64 again. cm = H.264 HLS (Turkish + original audio as EXT-X-MEDIA groups), tm =
        # the AV1 tier, ct = VTT subtitles. The MPEG-TS segments are disguised as .jpg
        printDBG("parserRAPIDVID baseUrl[%s]" % baseUrl)

        def decode(value):
            value = value[::-1]
            raw = bytearray(base64.b64decode(value + "=" * (-len(value) % 4)))
            text = ensure_str(bytes(bytearray((c - (1, 3, 2)[i % 3]) & 0xFF for i, c in enumerate(raw))))
            return ensure_str(base64.b64decode(text + "=" * (-len(text) % 4)))

        host = "https://%s/" % urlparser.getDomain(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader()
        data = ""
        referers = [getattr(baseUrl, "meta", {}).get("Referer", ""), host]
        for referer in [x for i, x in enumerate(referers) if x and x not in referers[:i]]:
            HTTP_HEADER["Referer"] = referer
            sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER, "ignore_http_code_ranges": [(404, 404)]})
            data = data if sts else ""
            if "_p8=" in data or "av('" in data:
                break
        hlsUrl = ""
        tracks = []
        try:
            p8 = self.cm.ph.getSearchGroups(data, r"""window\._p8\s*=\s*['"]([^'"]+)['"]""")[0]
            if p8:
                cfg = json_loads(decode(p8))
                hlsUrl = ensure_str(cfg.get("cm") or cfg.get("tm") or "")
                tracks = cfg.get("ct") or []
            else:
                av = self.cm.ph.getSearchGroups(data, r"""["']file["']\s*:\s*av\(\s*['"]([^'"]+)['"]""")[0]
                if av:
                    hlsUrl = decode(av)
                else:
                    # older pages: "file": "\x68\x74..." (hex escaped)
                    hexUrl = self.cm.ph.getSearchGroups(data, r"""["']file["']\s*:\s*["']((?:\\x[0-9a-fA-F]{2})+)["']""")[0]
                    hlsUrl = ensure_str(unhexlify(hexUrl.replace("\\x", ""))) if hexUrl else ""
                tracksJson = self.cm.ph.getSearchGroups(data, r"""jwSetup\.tracks\s*=\s*(\[.*?\]);""")[0]
                tracks = json_loads(tracksJson) if tracksJson else []
        except Exception:
            printExc()
        if not self.cm.isValidUrl(hlsUrl):
            SetIPTVPlayerLastHostError(_("Video link not found."))
            return []
        subTracks = []
        for track in tracks if isinstance(tracks, list) else []:
            subUrl = ensure_str(track.get("file") or "") if isinstance(track, dict) else ""
            if not self.cm.isValidUrl(subUrl) or track.get("kind", "captions") != "captions":
                continue
            label = ensure_str(track.get("label") or "").strip()
            # "Türkçe Altyazı", "İngilizce Altyazı", "Forced" (the Turkish forced subtitles)
            lang = "en" if "ngilizce" in label or "english" in label.lower() else "tr"
            subTracks.append({"title": label or lang, "url": subUrl, "lang": lang, "format": "vtt"})
        meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": host, "Origin": host[:-1]}
        if subTracks:
            meta["external_sub_tracks"] = subTracks
        url = urlparser.decorateUrl(hlsUrl, dict(meta, iptv_proto="m3u8"))
        # the variant urls have no .m3u8 extension (variantCheck=False); the 1080p variant claims ~130 Mbit/s
        return requireDownloaderForDisguisedHls(getDirectM3U8Playlist(url, checkExt=False, variantCheck=False, checkContent=True, sortWithMaxBitrate=999999999))

    def parserPIXELDRAIN(self, baseUrl):  # add 171026 - pixeldrain.com/u/<id> (aflamfree download links)
        # the file API answers with the file itself (Range works); its info tells when the file is blocked
        # (abuse, removed) or needs a captcha after the free transfer limit
        printDBG("parserPIXELDRAIN baseUrl[%s]" % baseUrl)
        # update 131126: pixeldrain.dev and /file/<id> links too (HubCloud's PixelServer)
        fileId = self.cm.ph.getSearchGroups(baseUrl, r"pixeldrain\.[a-z]+/(?:u|file|api/file)/([A-Za-z0-9]+)")[0]
        HTTP_HEADER = self.cm.getDefaultHeader()
        # add 291226: /d/<folder id>/<path> of a shared folder (pornbusy.com), a file or the videos of the folder
        folderPath = self.cm.ph.getSearchGroups(baseUrl, r"pixeldrain\.[a-z]+/(?:d|api/filesystem)/([^?#]+)")[0]
        if folderPath:
            api = "https://pixeldrain.com/api/filesystem"
            sts, data = self.cm.getPage("%s/%s?stat" % (api, folderPath), {"header": HTTP_HEADER, "ignore_http_code_ranges": [(400, 499)]})
            try:
                info = json_loads(data) if sts else {}
            except Exception:
                printExc()
                info = {}
            urltab = []
            for item in (info.get("path") or [])[-1:] + (info.get("children") or []):
                if item.get("type") == "file" and str(item.get("file_type")).startswith("video/"):
                    url = strwithmeta(api + urllib_quote(ensure_str(item["path"])), {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": "https://pixeldrain.com/d/%s" % folderPath})
                    urltab.append({"name": "pixeldrain %s" % ensure_str(item["name"]), "url": url})
            if not urltab:
                SetIPTVPlayerLastHostError(info.get("message") or _("Content not available"))
            return urltab
        if not fileId:
            return []
        sts, data = self.cm.getPage("https://pixeldrain.com/api/file/%s/info" % fileId, {"header": HTTP_HEADER, "ignore_http_code_ranges": [(400, 499)]})
        try:
            info = json_loads(data) if sts else {}
        except Exception:
            printExc()
            info = {}
        if not info.get("success") or not info.get("can_download", True) or info.get("availability"):
            SetIPTVPlayerLastHostError(info.get("availability_message") or info.get("message") or _("Content not available"))
            return []
        url = strwithmeta("https://pixeldrain.com/api/file/%s" % fileId, {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": "https://pixeldrain.com/u/%s" % fileId})
        return [{"name": ("pixeldrain %s" % info.get("name", "")).strip(), "url": url}]

    def parserBRIGHTCOVE(self, baseUrl):  # add 281226 - players.brightcove.net/<account>/<player>_<embed>/index.html?videoId=<id>
        # the player's script holds the policy key for the playback API; only unencrypted sources are taken
        printDBG("parserBRIGHTCOVE baseUrl[%s]" % baseUrl)
        match = re.search(r"brightcove\.net/(\d+)/([^/?#]+)/.*?[?&]videoId=((?:ref:)?[^&#]+)", baseUrl)
        if not match:
            return []
        account, player, videoId = match.groups()
        HTTP_HEADER = self.cm.getDefaultHeader()
        sts, data = self.cm.getPage("https://players.brightcove.net/%s/%s/index.min.js" % (account, player), {"header": HTTP_HEADER})
        if not sts:
            return []
        key = self.cm.ph.getSearchGroups(data, r'''policyKey["']?\s*:\s*["']([^"']+)["']''')[0]
        if not key:
            return []
        header = dict(HTTP_HEADER, Accept="application/json;pk=%s" % key, Referer="https://players.brightcove.net/", Origin="https://players.brightcove.net")
        sts, data = self.cm.getPage("https://edge.api.brightcove.com/playback/v1/accounts/%s/videos/%s" % (account, videoId), {"header": header, "ignore_http_code_ranges": [(400, 499)]})
        try:
            data = json_loads(data) if sts else {}
        except Exception:
            printExc()
            data = {}
        if not isinstance(data, dict) or not data.get("sources"):
            # an error answer is a list: [{"error_code": "VIDEO_NOT_FOUND", ...}] / ACCESS_DENIED with CLIENT_GEO
            SetIPTVPlayerLastHostError(_("Content not available"))
            return []
        hlsUrls, mp4 = [], []
        for item in data["sources"]:
            url = item.get("src", "")
            if not url.startswith("http") or item.get("key_systems"):
                continue
            url = url.replace("http://", "https://")
            if "mpegurl" in item.get("type", "").lower() or ".m3u8" in url:
                if url not in hlsUrls:
                    hlsUrls.append(url)
            elif item.get("container") == "MP4" and url not in [x[1] for x in mp4]:
                mp4.append((item.get("height") or 0, url))
        meta = {"User-Agent": HTTP_HEADER["User-Agent"]}
        urltab = []
        for url in hlsUrls:
            urltab = getDirectM3U8Playlist(strwithmeta(url, meta), checkExt=False, checkContent=True, sortWithMaxBitrate=99999999)
            if urltab:
                break
        for height, url in sorted(mp4, reverse=True):
            urltab.append({"name": "MP4 %sp" % height if height else "MP4", "url": strwithmeta(url, meta)})
        return urltab

    def parserHUBCLOUD(self, baseUrl):  # add 131126 - HubCloud /drive/<id> and HubDrive /file/<id> (4khdhub)
        # HubDrive only wraps the HubCloud file ([HubCloud Server] button); the HubCloud page links a gamerxyt
        # "generate" page whose buttons are the direct file servers (FSL / FSLv2 / 10Gbps / PixelServer)
        printDBG("parserHUBCLOUD baseUrl[%s]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        params = {"header": HTTP_HEADER, "use_cookie": True, "load_cookie": True, "save_cookie": True, "cookiefile": GetCookieDir("hubcloud.cookie")}
        if baseUrl.meta.get("http_proxy"):
            params["http_proxy"] = baseUrl.meta["http_proxy"]  # the host's proxy setting
        target = str(baseUrl)
        sts, data = self.cm.getPage(target, params)
        if not sts:
            return []
        if "/file/" in target:
            target = self.cm.ph.getSearchGroups(data, r'href="(https?://[^"]+/drive/[^"]+)"')[0]
            if not target:
                return []
            sts, data = self.cm.getPage(target, params)
            if not sts:
                return []
        generate = self.cm.ph.getSearchGroups(data, r"var url = '([^']+)'")[0] or self.cm.ph.getSearchGroups(data, r'id="download" href="([^"]+)"')[0]
        if not generate:
            return []
        sts, data = self.cm.getPage(generate, dict(params, header=dict(HTTP_HEADER, Referer=target)))
        if not sts:
            return []
        urltab = []
        # the <a ... href="http(s)://..."> Download [Server] / Download File </a> buttons (the last href of the tag)
        for attrs, label in re.findall(r"""<a([^>]*)>(?:\s*<i[^>]*>\s*</i>)?\s*(Download \[[^\]]+\]|Download File)\s*</a>""", data):
            link = (re.findall(r'href="(https?://[^"]+)"', attrs) or [""])[-1].replace("&amp;", "&")
            if not link:
                continue
            server = (self.cm.ph.getSearchGroups(label, r"\[(?:Server\s*:\s*)?([^\]]+)\]")[0] or label).strip()
            if "Buzz" in label:
                continue  # fuckingfast.net behind a Cloudflare check
            if "10Gbps" in label:
                # redirects one by one until the location carries link=<file url>
                referer = generate
                for _i in range(4):
                    sts, page = self.cm.getPage(link, dict(params, header=dict(HTTP_HEADER, Referer=referer), use_cookie=False, no_redirection=True, with_metadata=True))
                    location = page.meta.get("location", "") if sts else ""
                    if not location:
                        break
                    if "link=" in location:
                        link = urllib_unquote(location.split("link=", 1)[1])
                        break
                    referer, link = link, urljoin(link, location)
                else:
                    link = ""
            elif "pixeldra" in link:
                # the button holds a dummy id, a script sets the real one: var pxl = "https://pixeldrain.dev/u/<id>"
                pxl = self.cm.ph.getSearchGroups(data, r'var pxl\s*=\s*"([^"]+)"')[0] or link
                for item in self.parserPIXELDRAIN(strwithmeta(pxl)):
                    urltab.append({"name": server, "url": item["url"]})
                continue
            if self.cm.isValidUrl(link):
                urltab.append({"name": server, "url": strwithmeta(link, {"User-Agent": HTTP_HEADER["User-Agent"]})})
        return urltab

    def parserARCHIVEORG(self, linkUrl):
        # archive.org item: /details/<id>[/<file>], /embed/<id>, /download/<id>/<file>. The video files from the
        # metadata API: one group per video (the original + its derivatives), best format first; with <file> only
        # that video's group; more than 3 videos (a series in one item) -> the best format of each video.
        # The player sources of the item page as fallback.
        printDBG("parserARCHIVEORG linkUrl[%s]" % linkUrl)
        urltab = []
        m = re.search(r"archive\.org/(?:details|embed|download)/([^/?#]+)(?:/([^?#]+))?", linkUrl)
        sts, data = self.cm.getPage("https://archive.org/metadata/" + m.group(1)) if m else (False, "")
        try:
            files = json_loads(data).get("files", []) if sts else []
        except Exception:
            printExc()
            files = []
        videoExt = ("mp4", "m4v", "mkv", "webm", "avi", "ogv", "mpg", "mpeg", "mov", "flv", "wmv")
        groups, keyOf = {}, {}
        for f in files:
            name = ensure_str(f.get("name", ""))
            ext = name.rsplit(".", 1)[-1].lower()
            low = name.lower()
            if ext not in videoExt or f.get("private") or "_sample" in low or "trailer" in low:
                continue
            try:
                size, height = int(f.get("size", 0) or 0), int(f.get("height", 0) or 0)
            except Exception:
                size, height = 0, 0
            if size and size < 1048576:
                continue
            root = f.get("original", "") if f.get("source") == "derivative" else ""
            root = ensure_str((root[0] if isinstance(root, list) and root else root) or name)
            key = root.rsplit(".", 1)[0]
            keyOf[name] = key
            label = "%s%s%s" % (ext.upper(), (" %sp" % height) if height else "", (" [%d MB]" % (size // 1048576)) if size else "")
            groups.setdefault(key, {"title": "", "files": []})
            groups[key]["title"] = groups[key]["title"] or ensure_str(f.get("title", "") or "")
            groups[key]["files"].append((-height, videoExt.index(ext), -size, label, "https://archive.org/download/%s/%s" % (m.group(1), urllib_quote(name))))
        wanted = urllib_unquote(m.group(2) or "") if m else ""
        if wanted:
            wanted = keyOf.get(wanted, wanted.rsplit(".", 1)[0])
            groups = dict((k, v) for k, v in groups.items() if k == wanted) or groups
        keys = sorted(groups, key=lambda k: k.lower())
        for key in keys:
            groups[key]["files"].sort()
        if len(keys) > 3:
            for key in keys:
                best = groups[key]["files"][0]
                urltab.append({"name": "archive.org: %s - %s" % (groups[key]["title"] or key.split("/")[-1], best[3]), "url": best[4]})
        else:
            # best format first, the videos (parts of a film) in their order within one format
            for item in sorted([(f, key) for key in keys for f in groups[key]["files"]], key=lambda x: (x[0][0], x[0][1], keys.index(x[1]), x[0][2])):
                title = (" - " + (groups[item[1]]["title"] or item[1].split("/")[-1])) if len(keys) > 1 else ""
                urltab.append({"name": "archive.org: %s%s" % (item[0][3], title), "url": item[0][4]})
        if urltab:
            return urltab
        sts, data = self.cm.getPage(linkUrl)
        if sts:
            data = self.cm.ph.getSearchGroups(data, r'"sources":\[([^]]+?)]')[0]
            data = "[%s]" % data
            try:
                data = json_loads(data)
                for item in data:
                    if item["type"] == "mp4":
                        urltab.append({"name": "archive.org: " + item["label"], "url": "https://archive.org" + item["file"]})
            except Exception:
                printExc()
        return urltab

    def parserWEBCAMERAPL(self, baseUrl):  # Need test
        printDBG("parserWEBCAMERAPL baseUrl[%s]" % baseUrl)
        sts, data = self.cm.getPage(baseUrl)
        if not sts:
            return False
        tmp = self.cm.ph.getSearchGroups(data, """stream-player__video['"] data-src=['"]([^"^']+?)['"]""")[0]
        if tmp == "":
            tmp = self.cm.ph.getSearchGroups(data, """STREAM_PLAYER_CONFIG[^}]+?['"]video_src['"]:['"]([^"^']+?)['"]""")[0].replace(r"\/", "/")
        if tmp != "":
            tmp = codecs.decode(tmp, "rot13")
            links = getDirectM3U8Playlist(tmp, checkContent=True)
            if not links:
                # the site keeps cameras listed whose stream server answers 404 (camera switched off)
                SetIPTVPlayerLastHostError(_("The live stream is not available at the moment."))
            return links
        return False

    def parserTVP(self, baseUrl):
        printDBG("parserTVP baseUrl[%s]" % baseUrl)
        vidTab = []
        try:
            from Plugins.Extensions.IPTVPlayer.hosts.hosttvpvod import TvpVod

            vidTab = TvpVod().getLinksForVideo({"url": baseUrl})
        except Exception:
            printExc()
        return vidTab

    def parserBBC(self, baseUrl):  # update 251026 (a direct manifest of a bbc.co.uk host, e.g. rdmedia test cards)
        printDBG("parserBBC baseUrl[%r]" % baseUrl)
        path = baseUrl.split("?", 1)[0].lower()
        if path.endswith(".mpd"):
            return getMPDLinksWithMeta(baseUrl, False)
        if path.endswith(".m3u8"):
            return getDirectM3U8Playlist(baseUrl, False, checkContent=True)
        vpid = self.cm.ph.getSearchGroups(baseUrl, "/vpid/([^/]+?)/")[0]
        if vpid == "":
            data = self.getBBCIE()._real_extract(baseUrl)
        else:
            try:
                formats, subtitles = self.getBBCIE()._download_media_selector(vpid)
            except Exception as e:
                # geolocation / selectionunavailable: the extractor already set the message for the user
                printDBG("parserBBC %s" % e)
                return []
            data = {"formats": formats, "subtitles": subtitles}
        subtitlesTab = []
        for sub in data.get("subtitles", []):
            if self.cm.isValidUrl(sub.get("url", "")):
                subtitlesTab.append({"title": _(sub["lang"]), "url": sub["url"], "lang": sub["lang"], "format": sub["ext"]})
        videoUrls = []
        hlsLinks = []
        mpdLinks = []
        for vidItem in data.get("formats", []):
            if "url" in vidItem:
                url = self.getBBCIE().getFullUrl(vidItem["url"].replace("&amp;", "&"))
                if vidItem.get("ext", "") == "hls" and len(hlsLinks) == 0:
                    hlsLinks.extend(getDirectM3U8Playlist(url, False, checkContent=True))
                elif vidItem.get("ext", "") == "mpd" and len(mpdLinks) == 0:
                    mpdLinks.extend(getMPDLinksWithMeta(url, False))
        tmpTab = [hlsLinks, mpdLinks]
        if config.plugins.iptvplayer.bbc_prefered_format.value == "dash":
            tmpTab.reverse()
        max_bitrate = int(config.plugins.iptvplayer.bbc_default_quality.value)
        for item in tmpTab:

            def __getLinkQuality(itemLink):
                # the shorter side: a portrait clip (720x1280) is a 720p picture, not 1280p
                try:
                    sides = [int(itemLink.get(key) or 0) for key in ("width", "height")]
                    sides = [side for side in sides if side > 0]
                    return min(sides) if sides else 0
                except Exception:
                    return 0

            item = CSelOneLink(item, __getLinkQuality, max_bitrate).getSortedLinks()
            if not item:
                continue  # preferred format has no links - fall back to the other one
            if config.plugins.iptvplayer.bbc_use_default_quality.value:
                videoUrls.append(item[0])
            else:
                # the qualities of the preferred protocol only - the other one offers the same pictures again
                videoUrls.extend(item)
            break
        if subtitlesTab:
            for idx in range(len(videoUrls)):
                videoUrls[idx]["url"] = strwithmeta(videoUrls[idx]["url"], {"external_sub_tracks": subtitlesTab})
        return videoUrls

    def parserMEDIADELIVERY(self, baseUrl):  # add 131126 - Bunny Stream embed (iframe./player.mediadelivery.net/embed/<library>/<id>)
        printDBG("parserMEDIADELIVERY baseUrl[%s]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        # the embed answers 403 without the embedding site as referer; the HLS wants the embed host instead
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        if baseUrl.meta.get("Referer"):
            HTTP_HEADER["Referer"] = baseUrl.meta["Referer"]
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            if self.cm.meta.get("status_code") == 403:
                printDBG("parserMEDIADELIVERY 403 - the embed needs the site as Referer [%s]" % HTTP_HEADER.get("Referer", ""))
            return []
        hlsUrl = self.cm.ph.getSearchGroups(data, r"""(https?://[^"'\s<>]+/playlist\.m3u8[^"'\s<>]*)""")[0]
        if not hlsUrl:
            SetIPTVPlayerLastHostError(_("Content not available"))
            return []
        embedHost = self.cm.getBaseUrl(baseUrl.split("?", 1)[0])
        meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": embedHost, "Origin": embedHost.rstrip("/")}
        subTracks = []
        for track in re.findall(r"<track\b[^>]*>", data, re.I):
            if not re.search(r"""kind=['"]?(?:captions|subtitles)""", track, re.I):
                continue
            src = self.cm.getFullUrl(self.cm.ph.getSearchGroups(track, r"""src=['"]([^"']+)['"]""")[0].replace("&amp;", "&"), embedHost)
            if src:
                lang = self.cm.ph.getSearchGroups(track, r"""srclang=['"]([^"']+)['"]""")[0]
                label = self.cm.ph.getSearchGroups(track, r"""label=['"]([^"']+)['"]""")[0] or lang
                subTracks.append({"title": label, "url": strwithmeta(src, meta), "lang": lang, "format": "vtt"})
        if subTracks:
            meta["external_sub_tracks"] = subTracks
        return getDirectM3U8Playlist(strwithmeta(hlsUrl.replace("&amp;", "&"), meta), checkExt=False, checkContent=True, sortWithMaxBitrate=999999999)

    def parserONNETWORK(self, baseUrl):  # add 131126 - OnNetwork embed (video.onnetwork.tv/embed.php?sid=..., wpolscepl)
        # embed.php -> mid / player version -> frame<ver>.php -> playerVideos JSON: HLS (variants) + MP4 files (not for live)
        printDBG("parserONNETWORK baseUrl[%s]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        mainUrl = "https://video.onnetwork.tv/"
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        HTTP_HEADER["Referer"] = baseUrl.meta.get("Referer", mainUrl)
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            return []
        mid = self.cm.ph.getSearchGroups(data, r'"mid"\s*:\s*"([^"]+)"')[0]
        version = self.cm.ph.getSearchGroups(data, r'"version"\s*:\s*"(\d+)"')[0] or "86"
        if not mid:
            return []
        HTTP_HEADER["Referer"] = str(baseUrl)
        sts, data = self.cm.getPage(mainUrl + "frame%s.php?mid=%s" % (version, mid), {"header": HTTP_HEADER})
        if not sts:
            return []
        videos = self.cm.ph.getDataBeetwenMarkers(data, "var playerVideos = ", "}];", False)[1]
        try:
            videos = json_loads((videos + "}]") if videos else "[]")
        except Exception:
            printExc()
            return []
        urlTab = []
        for video in videos[:1]:
            hlsUrl = video.get("url", "")
            if self.cm.isValidUrl(hlsUrl) and ".m3u8" in hlsUrl:
                hls = getDirectM3U8Playlist(strwithmeta(hlsUrl, {"iptv_proto": "m3u8", "User-Agent": HTTP_HEADER["User-Agent"]}), checkExt=False, checkContent=True)
                urlTab.extend(sorted(hls, key=lambda x: int(x.get("bitrate", 0) or 0), reverse=True))
                if not hls:
                    urlTab.append({"name": "HLS", "url": strwithmeta(hlsUrl, {"iptv_proto": "m3u8"})})
            if not video.get("live"):
                for mp4 in video.get("urls") or []:
                    if self.cm.isValidUrl(mp4.get("url", "")):
                        urlTab.append({"name": "MP4 %s" % mp4.get("name", ""), "url": strwithmeta(mp4["url"], {"Referer": mainUrl})})
        return urlTab

    def _collapsParams(self, baseUrl):
        # requests of the Collaps player: the embedding site as referer, the host's proxy from the url meta
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        if baseUrl.meta.get("Referer"):
            HTTP_HEADER["Referer"] = baseUrl.meta["Referer"]
        params = {"header": HTTP_HEADER, "use_cookie": True, "load_cookie": True, "save_cookie": True, "cookiefile": GetCookieDir("collaps.cookie")}
        if baseUrl.meta.get("http_proxy"):
            params["http_proxy"] = baseUrl.meta["http_proxy"]
        return params

    def _collapsConfig(self, baseUrl, params):
        # the player config JSON of a Collaps iframe (var p2aCon / playerConfigs ... - the name changes): file
        # (~<token> of a film, /playlist/<id>.txt of a series), key, href
        sts, data = self.cm.getPage(baseUrl, params)
        match = re.search(r'=\s*(\{\s*"file"\s*:)', data) if sts else None
        if not match:
            return {}
        try:
            cfg = JSONDecoder().raw_decode(data, match.start(1))[0]
        except Exception:
            printExc()
            return {}
        return cfg if isinstance(cfg, dict) and cfg.get("file") and cfg.get("key") and cfg.get("href") else {}

    def _collapsPost(self, cfg, iframeUrl, params, path):
        # the player asks vid11.<href><path> with the page key as CSRF token: a stream url or a playlist JSON
        header = dict(params["header"], Referer=str(iframeUrl))
        header.update({"X-CSRF-TOKEN": cfg["key"], "Content-Type": "application/x-www-form-urlencoded"})
        sts, data = self.cm.getPage("https://vid11.%s%s" % (cfg["href"], path), dict(params, header=header), {"p": "1"})
        return data.strip() if sts else ""

    def _collapsSeasons(self, cfg, iframeUrl, params):
        # Playerjs playlist: season -> episode -> voice-over -> [{season, episodes: [{episode, collaps: [(voice, file)]}]}]
        try:
            playlist = json_loads(self._collapsPost(cfg, iframeUrl, params, cfg["file"]))
        except Exception:
            printExc()
            return []
        seasons = []
        for item in playlist if isinstance(playlist, list) else []:
            if not isinstance(item, dict) or not isinstance(item.get("folder"), list):
                continue
            season = self.cm.ph.getSearchGroups(str(item.get("id", "")) + " " + ph.clean_html(item.get("title", "")), r"(\d+)")[0]
            episodes = []
            for ep in item["folder"]:
                if not isinstance(ep, dict):
                    continue
                number = str(ep.get("episode", "") or self.cm.ph.getSearchGroups(ph.clean_html(ep.get("title", "")), r"(\d+)")[0])
                voices = [(ph.clean_html(v.get("title", "")), v["file"]) for v in (ep.get("folder") or []) if isinstance(v, dict) and v.get("file")]
                if number and voices:
                    episodes.append({"episode": number, "collaps": voices})
            if season and episodes:
                seasons.append({"season": int(season), "episodes": episodes})
        return seasons

    def collapsPlaylist(self, baseUrl):  # add 131126
        # for hosts that list Collaps series: {"film": True} for a film iframe, {"seasons": [...]} (see _collapsSeasons)
        # for a series, {} when the player does not answer
        baseUrl = strwithmeta(baseUrl)
        params = self._collapsParams(baseUrl)
        cfg = self._collapsConfig(baseUrl, params)
        if not cfg:
            return {}
        if "/serial/" not in baseUrl and str(cfg["file"]).startswith("~"):
            return {"film": True}
        return {"seasons": self._collapsSeasons(cfg, baseUrl, params)}

    def parserCOLLAPS(self, baseUrl):  # add 131126 - Collaps / HDVB player vid<n>.<domain>/(movie|serial)/<hash>/iframe (kinogo)
        # a ~token only works with the key of the same iframe load, so every resolve loads the iframe again. Series: url meta
        # collaps_season / collaps_episode (+ collaps_voice = position of the voice-over, else one entry per voice-over)
        printDBG("parserCOLLAPS baseUrl[%s]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        params = self._collapsParams(baseUrl)
        cfg = self._collapsConfig(baseUrl, params)
        if not cfg:
            return []
        if "/serial/" not in baseUrl and str(cfg["file"]).startswith("~"):
            voices = [("", cfg["file"])]
        else:
            voices = []
            season, episode = str(baseUrl.meta.get("collaps_season", "")), str(baseUrl.meta.get("collaps_episode", ""))
            for item in self._collapsSeasons(cfg, baseUrl, params):
                if str(item["season"]) != season:
                    continue
                for ep in item["episodes"]:
                    if ep["episode"] == episode:
                        voices = ep["collaps"]
            voice = str(baseUrl.meta.get("collaps_voice", ""))
            if voice.isdigit():
                voices = voices[int(voice):int(voice) + 1]
        meta = {"User-Agent": params["header"]["User-Agent"], "Referer": str(baseUrl)}
        urlTab = []
        for name, token in voices:
            # "~<token>" -> the HLS master (after the CDN's redirect, its variant urls are relative)
            url = self._collapsPost(cfg, baseUrl, params, "/playlist/%s.txt" % token.lstrip("~"))
            if not self.cm.isValidUrl(url):
                printDBG("parserCOLLAPS answer [%s]" % url[:100])
                continue
            sts, _data = self.cm.getPage(url, dict(params, header=dict(params["header"], Referer=str(baseUrl)), no_redirection=True))
            location = self.cm.meta.get("location", "") if sts else ""
            hls = location if self.cm.isValidUrl(location) else url
            links = getDirectM3U8Playlist(strwithmeta(hls, meta), checkContent=True, sortWithMaxBitrate=99999999)
            if not links:
                links = [{"name": "HLS", "url": strwithmeta(hls, dict(meta, iptv_proto="m3u8"))}]
            for item in links:
                item["url"] = strwithmeta(item["url"], meta)
                if name and len(voices) > 1:
                    item["name"] = "%s %s" % (name, item.get("name", ""))
                urlTab.append(item)
        return urlTab

    def _emmmmbedDecryptSalted(self, raw, key):
        # OpenSSL EVP_BytesToKey (md5) + AES-256-CBC; None unless the padding and the UTF-8 text are valid
        salt, derived, prev = raw[8:16], b"", b""
        while len(derived) < 48:
            prev = md5(prev + ensure_binary(key) + salt).digest()
            derived += prev
        try:
            if len(raw) >= 48:
                # the last block alone shows a wrong key (bad padding) without decrypting the whole text
                last = bytearray(pyaes.AESModeOfOperationCBC(derived[:32], raw[-32:-16]).decrypt(raw[-16:]))
                pad = last[-1]
                if not 0 < pad <= 16 or any(b != pad for b in last[-pad:]):
                    return None
            decrypter = pyaes.Decrypter(pyaes.AESModeOfOperationCBC(derived[:32], derived[32:48]))
            raw = decrypter.feed(raw[16:]) + decrypter.feed()
            raw.decode("utf-8")
        except Exception:
            return None
        plain = ensure_str(raw)
        if not plain.strip() or re.search(r"[\x00-\x08\x0e-\x1f]", plain):
            return None
        return plain

    def _emmmmbedCryptoJsSources(self, data):
        # the PlayerBx script is obfuscator.io code: CryptoJS[_0x..(0x2ba)]['decrypt'](a, b) with the "U2FsdGVkX1..."
        # (OpenSSL Salted__) cipher text in the string table and the passphrase as a literal argument. Every Salted blob
        # is tried with the short literals, call arguments first; only the right key gives valid padding and UTF-8 text
        blobs = []
        for blob in re.findall(r"""['"](U2FsdGVkX1[A-Za-z0-9+/=]{20,})['"]""", data):
            if blob not in blobs:
                blobs.append(blob)
        if not blobs:
            return []
        keys = re.findall(r""",\s*['"]([^'"\\\s]{8,64})['"]\s*\)""", data)
        keys += re.findall(r"""['"]([0-9A-Za-z_\-]{8,64})['"]""", data)
        plains = []
        for blob in blobs[:5]:
            try:
                raw = base64.b64decode(blob)
            except Exception:
                continue
            if raw[:8] != b"Salted__" or len(raw) < 32 or len(raw) % 16:
                continue
            tried = set()
            for key in keys:
                if key in tried:
                    continue
                tried.add(key)
                if len(tried) > 600:
                    break
                plain = self._emmmmbedDecryptSalted(raw, key)
                if plain:
                    printDBG("parserEMMMMBED CryptoJS key[%s] plain text [%d]: %s" % (key, len(plain), plain[:300]))
                    plains.append(plain)
                    break
        # a bare url as plain text: quoted, so the candidate patterns see it
        return ['"%s"' % p.strip() if re.match(r'(?:https?:)?//\S+$', p.strip()) else p for p in plains]

    def _emmmmbedCandidates(self, data, baseUrl):
        # iframes (any quote, src/data-src), server lists (data-link/data-url/onclick), JWPlayer file/sources, plain
        # m3u8/mp4, the same again inside packed JS and CryptoJS plain texts, urls in base64 strings and JWT payloads
        sources = [data]
        try:
            unpacked = get_packed_data(data)
            if unpacked:
                sources.append(unpacked)
        except Exception:
            printExc()
        sources.extend(self._emmmmbedCryptoJsSources(data))
        encoded = re.findall(r"""atob\(\s*['"]([A-Za-z0-9+/=_-]{16,})['"]""", data)
        encoded += re.findall(r'eyJ[A-Za-z0-9_-]{10,}\.([A-Za-z0-9_-]{10,})', data)
        for b64 in encoded:
            try:
                b64 = b64.replace("-", "+").replace("_", "/")
                sources.append(ensure_str(base64.b64decode(b64 + "=" * (-len(b64) % 4)), errors="ignore"))
            except Exception:
                pass
        patterns = (
            r"""<iframe[^>]+?(?:data-src|src)\s*=\s*['"]([^'"]+)['"]""",
            r"""data-(?:link|url|src|embed|player|video)\s*=\s*['"]((?:https?:)?//[^'"]+)['"]""",
            r"""(?:go_to_player|loadPlayer|playVideo|changeServer|setPlayer|window\.open|location\.href\s*=)\s*\(?\s*['"]((?:https?:)?//[^'"]+)['"]""",
            r"""["']?(?:file|src|link|url|embed_url|embedUrl)["']?\s*:\s*["']((?:https?:)?//[^"']+)["']""",
            r"""['"]((?:https?:)?//[^'"\s<>]+?\.(?:m3u8|mp4)(?:\?[^'"\s<>]*)?)['"]""",
        )
        candidates = []
        for source in sources:
            source = source.replace("\\/", "/")
            for pattern in patterns:
                for item in re.findall(pattern, source, re.I):
                    item = self.cm.getFullUrl(item.strip().replace("&amp;", "&"), baseUrl)
                    if not self.cm.isValidUrl(item) or item in candidates:
                        continue
                    if re.search(r'(?i)challenges\.cloudflare|googletagmanager|google-analytics|jsdelivr|cdnjs|fonts\.|\.(?:js|css|png|jpe?g|gif|svg|webp|ico|woff2?)(?:\?|$)', item):
                        continue
                    candidates.append(item)
        return candidates

    def _emmmmbedPlayer(self, data, url, params, depth):
        candidates = self._emmmmbedCandidates(data, url)
        printDBG("parserEMMMMBED depth[%d] candidates: %s" % (depth, candidates))
        up = urlparser()
        nested = []
        for item in candidates:
            if re.search(r'(?i)\.(?:m3u8|mp4)(?:\?|$)', item):
                stream = strwithmeta(item, {"Referer": url, "User-Agent": params["header"]["User-Agent"]})
                if ".m3u8" in item.lower():
                    linksTab = getDirectM3U8Playlist(stream, checkContent=True)
                    if linksTab:
                        return linksTab
                    continue
                return [{"name": up.getHostName(url), "url": stream}]
            if "emmmmbed." in item and item.rstrip("/") == url.rstrip("/"):
                continue
            if "emmmmbed." not in item and 1 == up.checkHostSupport(item):
                linksTab = up.getVideoLinkExt(strwithmeta(item, {"Referer": url}))
                if linksTab:
                    return linksTab
                continue
            nested.append(item)
        # an unknown or same-site player page: follow it once and search again
        if depth == 0:
            for item in nested[:3]:
                sts, page = self.cm.getPage(item, dict(params, header=dict(params["header"], Referer=url)))
                if not sts or not page:
                    continue
                linksTab = self._emmmmbedPlayer(page, item, params, 1)
                if linksTab:
                    return linksTab
                printDBG("parserEMMMMBED no stream on the nested player page [%s] size[%d]" % (item, len(page)))
        return []

    def parserEMMMMBED(self, baseUrl):  # add 131126 - emmmmbed.com/embed/<id> (moiflix): Cloudflare Turnstile gate + PlayerBx
        # the page is a Turnstile form that posts the token back to the same url; solved through the configured captcha
        # service (MyE2i / DeathByCaptcha). The player page after it has the MP4 url CryptoJS-encrypted in an inline script
        printDBG("parserEMMMMBED baseUrl[%s]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        url = str(baseUrl)
        hostName = urlparser().getHostName(url)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        referer = baseUrl.meta.get("Referer", "")
        if referer:
            HTTP_HEADER["Referer"] = referer
        params = {"header": HTTP_HEADER, "use_cookie": True, "load_cookie": True, "save_cookie": True, "cookiefile": GetCookieDir("emmmmbed.cookie")}
        sts, data = self.cm.getPage(url, params)
        if not sts:
            return []
        sitekey = self.cm.ph.getSearchGroups(data, r"""sitekey\s*:\s*['"]([^'"]+)['"]""")[0]
        if sitekey:
            # no captcha service set ("Auto"): MyE2i, else the user only gets a wiki hint
            bypass = config.plugins.iptvplayer.captcha_bypass.value or "mye2i"
            token = self.processCaptcha(sitekey, url, bypassCaptchaService=bypass, userAgent=HTTP_HEADER["User-Agent"], captchaType="cf_re")[0]
            if not token:
                SetIPTVPlayerLastHostError("%s: %s" % (hostName, _("Captcha was not entered.")))
                return []
            post = {"cf-turnstile-response": token, "original_referer": referer}
            sts, data = self.cm.getPage(url, dict(params, header=dict(HTTP_HEADER, Referer=url)), post)
            if not sts or "cf-turnstile" in data:
                SetIPTVPlayerLastHostError("%s: %s" % (hostName, _("%s could not solve the captcha.") % "E2iPlayer"))
                return []
        linksTab = self._emmmmbedPlayer(data, url, params, 0)
        if not linksTab:
            printDBG("parserEMMMMBED no stream found on the player page [%s] size[%d]" % (url, len(data)))
            SetIPTVPlayerLastHostError(_("Hosting \"%s\" not supported.") % hostName)
        return linksTab

    def _fsprotectTarget(self, data):
        # the hoster behind a passed fsprotect gate: redirect, player iframe, meta refresh or script redirect
        location = self.cm.meta.get("location", "")
        if location:
            return location
        for pattern in (r"""<iframe[^>]+src=["'](https?://[^"']+)""", r"""http-equiv=["']refresh["'][^>]+url=([^"'>\s]+)""",
                        r"""location(?:\.href)?\s*=\s*["'](https?://[^"']+)""", r"""location\.replace\(\s*["'](https?://[^"']+)"""):
            target = self.cm.ph.getSearchGroups(data or "", pattern, ignoreCase=True)[0]
            if target and "fsprotect." not in target and "challenges.cloudflare.com" not in target:
                return target.replace("&amp;", "&")
        return ""

    def parserFSPROTECT(self, baseUrl):  # add 111226 - fsprotect.link/protect/embed.php?t=<token> (french-stream players)
        # a Cloudflare Turnstile form in front of the hoster (uqload, dood, voe, filmoon); solved through the configured
        # captcha service (MyE2i / DeathByCaptcha) and posted back to the same url. The pass is a cookie of
        # fsprotect.link: the next links open without a check until it expires (11.12.2026)
        printDBG("parserFSPROTECT baseUrl[%s]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        url = str(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        # the site loads it as an iframe, uqload / dood with referrerpolicy "no-referrer"
        HTTP_HEADER.update({"Sec-Fetch-Dest": "iframe", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Site": "cross-site", "Upgrade-Insecure-Requests": "1"})
        params = {"header": HTTP_HEADER, "use_cookie": True, "load_cookie": True, "save_cookie": True, "cookiefile": GetCookieDir("fsprotect.cookie"),
                  "no_redirection": True}
        sts, data = self.cm.getPage(url, params)
        if not sts:
            if self.cm.meta.get("status_code") == 410:
                # the link token is short-lived: the host's link list is older than that
                SetIPTVPlayerLastHostError(_("The link has expired. Please open the video again."))
            return []
        target = self._fsprotectTarget(data)
        sitekey = self.cm.ph.getSearchGroups(data, r"""data-sitekey=["']([^"']+)["']""")[0]
        if not target and sitekey:
            bypass = config.plugins.iptvplayer.captcha_bypass.value or "mye2i"
            token = self.processCaptcha(sitekey, url, bypassCaptchaService=bypass, userAgent=HTTP_HEADER["User-Agent"], captchaType="cf_re")[0]
            if not token:
                SetIPTVPlayerLastHostError("fsprotect: %s" % _("Captcha was not entered."))
                return []
            postHeader = dict(HTTP_HEADER, Referer=url, Origin="https://fsprotect.link", **{"Sec-Fetch-Site": "same-origin"})
            sts, data = self.cm.getPage(url, dict(params, header=postHeader), {"cf-turnstile-response": token})
            target = self._fsprotectTarget(data) if sts else ""
            if not target and sts and "data-sitekey" in data:
                SetIPTVPlayerLastHostError("fsprotect: %s" % (_("%s could not solve the captcha.") % "E2iPlayer"))
                return []
        if not self.cm.isValidUrl(target):
            printDBG("parserFSPROTECT no hoster behind the gate [%s] size[%d]" % (url, len(data or "")))
            SetIPTVPlayerLastHostError(_("Video link not found."))
            return []
        printDBG("parserFSPROTECT hoster [%s]" % target)
        return urlparser().getVideoLinkExt(strwithmeta(target, {"Referer": baseUrl.meta.get("Referer", "")}))

    def parserMEDIAFIRECOM(self, baseUrl):  # Need test
        printDBG("parserMEDIAFIRECOM baseUrl[%s]" % baseUrl)
        HEADER = {"User-Agent": "Mozilla/5.0 (Windows NT 6.1; WOW64; rv:40.0) Gecko/20100101 Firefox/40.0", "Accept": "*/*", "Accept-Encoding": "gzip, deflate"}
        sts, data = self.cm.getPage(baseUrl, {"header": HEADER})
        if "/error.php?errno=" in self.cm.meta.get("url", "") or self.cm.meta.get("status_code") == 404:
            # add 041026: removed file -> 302 to error.php?errno=320 ("Invalid or Deleted File")
            SetIPTVPlayerLastHostError(_("The video has been removed."))
            return False
        if not sts:
            return False
        data = self.cm.ph.getDataBeetwenNodes(data, ("<div", ">", '"download_link"'), ("</div", ">"))[1]
        data = self.cm.ph.getDataBeetwenNodes(data, ("<script", ">"), ("</script", ">"), False)[1]
        jscode = """window=this;document={};document.write=function(){print(arguments[0]);}"""
        ret = js_execute(jscode + "\n" + data)
        if ret["sts"] and ret["code"] == 0:
            videoUrl = self.cm.ph.getSearchGroups(ret["data"], """href=['"]([^"^']+?)['"]""")[0]
            if self.cm.isValidUrl(videoUrl):
                return videoUrl
        return False

    def parserVIDLOADCO(self, baseUrl):  # Need test
        printDBG("parserVIDLOADCO baseUrl[%r]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        cUrl = baseUrl
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER["Referer"] = baseUrl.meta.get("Referer", baseUrl)
        urlParams = {"header": HTTP_HEADER}
        sts, data = self.cm.getPage(baseUrl, urlParams)
        if not sts:
            return False
        cUrl = self.cm.meta["url"]
        domain = self.cm.getBaseUrl(cUrl, True)
        urltab = []
        data = self.cm.ph.getAllItemsBeetwenMarkers(data, "sources", "]", False)
        for sourceData in data:
            sourceData = self.cm.ph.getAllItemsBeetwenMarkers(sourceData, "{", "}")
            for item in sourceData:
                marker = item.lower()
                if "video/mp4" not in marker and "video/x-flv" not in marker and "x-mpeg" not in marker:
                    continue
                item = item.replace("\\/", "/")
                url = self.cm.getFullUrl(self.cm.ph.getSearchGroups(item, r"""(?:src|file)['"]?\s*[=:]\s*['"]([^"^']+?)['"]""")[0], self.cm.getBaseUrl(cUrl))
                types = self.cm.ph.getSearchGroups(item, r"""type['"]?\s*[=:]\s*['"]([^"^']+?)['"]""")[0]
                label = self.cm.ph.getSearchGroups(item, r"""label['"]?\s*[=:]\s*['"]([^"^']+?)['"]""")[0]
                printDBG(url)
                if url == "":
                    continue
                url = strwithmeta(url, {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": cUrl})
                if "x-mpeg" in marker:
                    urltab.extend(getDirectM3U8Playlist(url, checkContent=True))
                else:
                    urltab.append({"name": "[%s] %s %s" % (types, domain, label), "url": url})
        return urltab

    # client_id of SoundCloud's web player for api-v2, kept for the session (_soundcloudClientId)
    SOUNDCLOUD_CLIENT_ID = []

    def _soundcloudClientId(self, force=False):
        # no fixed key: SoundCloud changes it now and then. Read like yt-dlp: client_id:"..." in the
        # a-v2.sndcdn.com/assets/*.js scripts of soundcloud.com (the last one has it); kept for the session and in
        # the cache dir, force = the api rejected it (401/403): a newer one in the file (written by
        # hostsoundcloud.py, which keeps a copy of this) or read it again. Never logged.
        cached = pageParser.SOUNDCLOUD_CLIENT_ID
        if not force and cached:
            return cached[0]
        rejected = cached[0] if cached else ""
        del cached[:]
        cacheFile = ""
        try:
            from Plugins.Extensions.IPTVPlayer.tools.iptvtools import GetCacheSubDir
            cacheFile = GetCacheSubDir("soundcloud", "client_id.txt")
            with open(cacheFile) as f:
                clientId = f.read().strip()
            if re.match(r"^[0-9A-Za-z]{32}$", clientId) and clientId != rejected:
                cached[:] = [clientId]
                return clientId
        except Exception:
            pass
        params = {"header": self.cm.getDefaultHeader(browser="chrome")}
        sts, data = self.cm.getPage("https://soundcloud.com/", params)
        clientId = ""
        if sts:
            for url in reversed(re.findall(r'<script[^>]+src="(https://a-v2\.sndcdn\.com/assets/[^"]+\.js)"', data)):
                sts, js = self.cm.getPage(url, params)
                clientId = self.cm.ph.getSearchGroups(js, r'client_id\s*:\s*"([0-9A-Za-z]{32})"')[0] if sts else ""
                if clientId:
                    break
        printDBG("parserSOUNDCLOUDCOM client_id: %s" % ("read" if clientId else "not found"))
        if clientId:
            cached[:] = [clientId]
        if clientId and cacheFile:
            # written to a temporary file and renamed: the host may read it at the same time
            try:
                with open(cacheFile + ".tmp", "w") as f:
                    f.write(clientId)
                getattr(os, "replace", os.rename)(cacheFile + ".tmp", cacheFile)
            except Exception:
                printExc()
        return clientId

    def _soundcloudApi(self, url):
        # json of an api-v2 url, None when it fails; a client_id the api rejects is read again once
        params = {"header": self.cm.getDefaultHeader(browser="chrome"), "with_metadata": True, "ignore_http_code_ranges": [(400, 499)]}
        for force in (False, True):
            clientId = self._soundcloudClientId(force)
            if not clientId:
                break
            sts, data = self.cm.getPage("%s%sclient_id=%s" % (url, "&" if "?" in url else "?", clientId), params)
            if not sts:
                return None
            code = getattr(data, "meta", {}).get("status_code", 200)
            if code in (401, 403) and not force:
                continue
            if code != 200:
                # a new client_id rejected as well: the track itself is refused, not the key
                printDBG("parserSOUNDCLOUDCOM HTTP %s [%s]" % (code, url))
                return None
            try:
                return json_loads(data)
            except Exception:
                printExc()
                return None
        SetIPTVPlayerLastHostError(_("The site's web player key could not be read - please try again later."))
        return None

    def parserSOUNDCLOUDCOM(self, baseUrl):
        # soundcloud.com/<user>/<track>[/s-<secret>], m.soundcloud.com, the w.soundcloud.com/player/?url=... widget and
        # api(-v2).soundcloud.com/tracks/<id> -> api-v2 track -> media.transcodings (progressive mp3 first, else HLS)
        printDBG("parserSOUNDCLOUDCOM baseUrl[%r]" % baseUrl)
        url = str(baseUrl).split("#")[0]
        if "//w.soundcloud.com/" in url:
            url = (parse_qs(urlparse(url).query).get("url") or [""])[0]
        url = urllib_unquote(url)
        api = "https://api-v2.soundcloud.com/"
        secret = self.cm.ph.getSearchGroups(url, r"(?:secret_token=|soundcloud\.com/[^/?]+/[^/?]+/)(s-[0-9A-Za-z]+)")[0]
        trackId = self.cm.ph.getSearchGroups(url, r"(?:soundcloud\.com/tracks/|soundcloud:tracks:)(\d+)")[0]
        if trackId:
            track = self._soundcloudApi(api + "tracks/" + trackId + ("?secret_token=" + secret if secret else ""))
        elif "soundcloud.com/" in url:
            page = re.sub(r"^https?://(?:www\.|m\.)?soundcloud\.com/", "https://soundcloud.com/", url.split("?")[0])
            track = self._soundcloudApi(api + "resolve?url=" + urllib_quote(page, safe=""))
        else:
            return False
        if not isinstance(track, dict) or track.get("kind") != "track":
            return False
        if track.get("policy") == "BLOCK":
            SetIPTVPlayerLastHostError(_("Not available in your country (geo-blocking)."))
            return False
        transcodings = [t for t in (track.get("media") or {}).get("transcodings") or [] if isinstance(t, dict) and t.get("url")]
        # "abr_*" (adaptive master playlist) answers 404 to the web player's client_id
        full = [t for t in transcodings if not t.get("snipped") and "/preview/" not in t["url"] and not (t.get("preset") or "").startswith("abr")
                and (t.get("format") or {}).get("protocol") in ("progressive", "hls")]
        if not full:
            if [t for t in transcodings if "encrypted" in str((t.get("format") or {}).get("protocol", ""))]:
                # major label tracks: only cbc-/ctr-encrypted-hls (Widevine / FairPlay)
                SetIPTVPlayerLastHostError(_("DRM protection detected."))
            elif track.get("policy") == "SNIP" or [t for t in transcodings if t.get("snipped")]:
                SetIPTVPlayerLastHostError("SoundCloud: only a 30 second preview of this track is free (SoundCloud Go+).")
            return False

        def order(t):
            # progressive mp3 > HLS mp3 > HLS AAC, the higher bitrate first ("aac_160k" before "aac_96k")
            fmt = t.get("format") or {}
            kbps = self.cm.ph.getSearchGroups(t.get("preset") or "", r"(\d+)k")[0]
            return (fmt.get("protocol") != "progressive", (fmt.get("mime_type") or "").split(";")[0] != "audio/mpeg", -int(kbps or 0))

        query = "track_authorization=" + (track.get("track_authorization") or "")
        secret = track.get("secret_token") or secret
        if secret:
            query += "&secret_token=" + secret
        userAgent = self.cm.getDefaultUserAgent("chrome")
        urls = []
        for t in sorted(full, key=order)[:3]:
            stream = self._soundcloudApi(t["url"] + "?" + query)
            streamUrl = stream.get("url", "") if isinstance(stream, dict) else ""
            if not self.cm.isValidUrl(streamUrl):
                continue
            protocol = t["format"]["protocol"]
            meta = {"User-Agent": userAgent}
            if protocol == "hls":
                meta["iptv_proto"] = "m3u8"
            urls.append({"name": "soundcloud.com %s %s" % (protocol, t.get("preset") or ""), "url": decorateUrl(streamUrl, meta)})
        return urls or False

    def parserFILEFACTORYCOM(self, baseUrl):  # Need test
        printDBG("parserFILEFACTORYCOM baseUrl[%r]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER["Referer"] = baseUrl.meta.get("Referer", baseUrl)
        urlParams = {"header": HTTP_HEADER}
        sts, data = self.cm.getPage(baseUrl, urlParams)
        if not sts:
            return False
        cUrl = self.cm.meta["url"]
        domain = urlparser.getDomain(cUrl)
        videoUrl = self.cm.getFullUrl(self.cm.ph.getSearchGroups(data, r"""data\-href=['"]([^'^"]+?)['"]""")[0], self.cm.meta["url"])
        if not videoUrl:
            return False
        sleep_time = self.cm.ph.getSearchGroups(data, r"""data\-delay=['"]([0-9]+?)['"]""")[0]
        try:
            GetIPTVSleep().Sleep(int(sleep_time))
        except Exception:
            printExc()
        sts, data = self.cm.getPage(videoUrl, {"max_data_size": 200 * 1024})
        if sts:
            if "text" not in self.cm.meta["content-type"]:
                return [{"name": domain, "url": videoUrl}]
            msg = clean_html(self.cm.ph.getDataBeetwenNodes(data, ("<div", ">", "box-message"), ("</div", ">"), False)[1])
            SetIPTVPlayerLastHostError(msg)
        return False

    def parserSENDVID(self, baseUrl):  # add 071026
        # add 071026: og:video / og:video:secure_url point to a decoy "sendvid.com/<id>.mp4" (no video data,
        # FF_ERROR in exteplayer3); the playable file is the signed videosN.sendvid.com url of <source src=...>
        printDBG("parserSENDVID baseUrl[%r]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER["Referer"] = baseUrl.meta.get("Referer", "https://sendvid.com/")
        videoId = self.cm.ph.getSearchGroups(baseUrl + "/", r"sendvid\.com/(?:embed/)?([0-9a-zA-Z]+)[/.?]")[0]
        if not videoId:
            return False
        pageUrl = "https://sendvid.com/embed/%s" % videoId
        sts, data = self.cm.getPage(pageUrl, {"header": HTTP_HEADER, "ignore_http_code_ranges": [(404, 404)]})
        if not sts:
            return False
        url = self.cm.ph.getSearchGroups(data, r"""<source[^>]+?src=['"](https?://[^'^"]+?)['"]""")[0]
        if not url:
            # newer embed pages: <source src="" id="video_source"> filled from var video_source = "..."
            url = self.cm.ph.getSearchGroups(data, r"""var\s+(?:video_)?source\s*=\s*['"](https?://[^'^"]+?)['"]""")[0]
        if not url:
            return []
        url = urlparser.decorateUrl(url.replace("&amp;", "&"), {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": "https://sendvid.com/"})
        return [{"name": "sendvid.com", "url": url}]

    def parserUPZUR(self, baseUrl):  # add 091026
        # add 091026: upzur.com (laroza) - the video.js <source> tag is written by a script whose html is a char
        # array of \xNN escapes, joined in reversed order: var a = ["\x3b", ...]; c[c][c][c](a.reverse().join(""))()
        printDBG("parserUPZUR baseUrl[%r]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER["Referer"] = baseUrl.meta.get("Referer", "https://upzur.com/")
        videoId = self.cm.ph.getSearchGroups(baseUrl + "/", r"upzur\.com/(?:embed-|e/|d/)?([0-9a-zA-Z]{12})[/.?]")[0]
        pageUrl = ("https://upzur.com/embed-%s.html" % videoId) if videoId else baseUrl
        sts, data = self.cm.getPage(pageUrl, {"header": HTTP_HEADER, "ignore_http_code_ranges": [(404, 404)]})
        if not sts:
            return False

        def _unescape(text):
            # only ascii is needed for the tag (chr() of py2 is limited to 0-255)
            return re.sub(r"\\(?:x([0-9a-fA-F]{2})|u([0-9a-fA-F]{4}))", lambda m: chr(int(m.group(1) or m.group(2), 16)) if int(m.group(1) or m.group(2), 16) < 128 else m.group(0), text)

        html = data
        for item in re.finditer(r"""var\s+([\w$]+)\s*=\s*\[((?:\s*(?:"[^"]*"|'[^']*')\s*,?)+)\]""", data):
            chars = [_unescape(c[1:-1]) for c in re.findall(r""""[^"]*"|'[^']*'""", item.group(2))]
            if re.search(r"%s\s*\.\s*reverse\s*\(\s*\)" % re.escape(item.group(1)), data):
                chars.reverse()
            html += "\n" + "".join(chars)
        url = self.cm.ph.getSearchGroups(html, r"""<source[^>]+?src=['"](https?://[^'"]+?)['"]""")[0]
        if not url:
            url = self.cm.ph.getSearchGroups(html, r"""['"]?(?:file|src)['"]?\s*:\s*['"](https?://[^'"]+?\.(?:mp4|m3u8)[^'"]*?)['"]""")[0]
        if not url:
            return []
        url = urlparser.decorateUrl(url.replace("&amp;", "&"), {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": "https://upzur.com/"})
        if ".m3u8" in url:
            return getDirectM3U8Playlist(url, checkContent=True, sortWithMaxBitrate=999999999)
        return [{"name": "upzur.com", "url": url}]

    def parserVIDMOLYME(self, baseUrl):  # fix 150126
        printDBG("parserVIDMOLYME baseUrl[%r]" % baseUrl)
        urltab = []
        HTTP_HEADER = self.cm.getDefaultHeader()
        baseUrl = strwithmeta(baseUrl)
        if "embed" not in baseUrl:
            video_id = self.cm.ph.getSearchGroups(baseUrl + "/", "/([A-Za-z0-9]{12})[/.]")[0]
            # fix 241026: keep the url meta (Referer retry below), getDomain(.., False) already ends with "/"
            baseUrl = strwithmeta("{}embed-{}.html".format(urlparser.getDomain(baseUrl, False), video_id), baseUrl.meta)
        # fix 241026: the player page (Cloudflare, also IPv6) binds the stream token to the client address, the
        # video CDN (*.vmpx.online) is IPv4 only - a page fetched over IPv6 gives segments the player gets refused
        # ("Invalid data found when processing input", box log); same as savefiles / streamruby in parserJWPLAYER
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER, "ipv4_only": True})
        # fix 241026: some embeds are only served to the embedding site ("Access Blocked" without / with a foreign
        # Referer, dizibox) - then once more with the Referer of the link meta
        if baseUrl.meta.get("Referer") and (not sts or ("sources" not in data and "<title>Please wait</title>" not in data)):
            sts, data = self.cm.getPage(baseUrl, {"header": dict(HTTP_HEADER, Referer=baseUrl.meta["Referer"]), "ipv4_only": True})
        # fix 071026: vidmoly.to is parked (JS redirect to a ww*.vidmoly.to lander, 495 bytes) and vidmoly.me
        # redirects embed pages to a broken "embed-embed-<id>" url (404); vidmoly.biz serves the same file ids
        if not sts or ("sources" not in data and "<title>Please wait</title>" not in data):
            video_id = self.cm.ph.getSearchGroups(baseUrl + "/", r"/(?:embed-|[ewv]/)?([A-Za-z0-9]{12})[/.]")[0]
            if not video_id or "//vidmoly.biz/" in baseUrl:
                return False
            printDBG("parserVIDMOLYME no player on %s -> vidmoly.biz" % urlparser.getDomain(baseUrl))
            baseUrl = strwithmeta("https://vidmoly.biz/embed-%s.html" % video_id, baseUrl.meta)
            header = dict(HTTP_HEADER, Referer=baseUrl.meta["Referer"]) if baseUrl.meta.get("Referer") else HTTP_HEADER
            sts, data = self.cm.getPage(baseUrl, {"header": header, "ignore_http_code_ranges": [(404, 404)], "ipv4_only": True})
            if not sts:
                return False
        if "<title>Please wait</title>" in data:
            url_id = self.cm.ph.getSearchGroups(data, r"\?g=([a-fA-F0-9]+)")[0]
            url = "{}?g={}".format(baseUrl, url_id)
            HTTP_HEADER.update({"Referer": baseUrl, "Upgrade-Insecure-Requests": "1"})
            sts, data = self.cm.getPage(url, {"header": HTTP_HEADER, "ipv4_only": True})
            if not sts:
                return False
        url = self.cm.ph.getSearchGroups(data, """sources[^'^"]*?['"]([^'^"]+?)['"]""")[0]
        if url:
            host = urlparser.getDomain(baseUrl, False)
            url = urlparser.decorateUrl(url, {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": host, "Origin": host[:-1]})
            urltab.extend(getDirectM3U8Playlist(url, sortWithMaxBitrate=999999999))
        return urltab

    def parserVIDEOPARK(self, baseUrl):  # add 191126
        # videopark.top (jetfilmizle "Vip"), five player pages:
        #   /vip/?id=<id>  - the ids in the page, the stream from the player's workers.dev API (hlsSource / mp4Sources)
        #   /you/v/<code>  - "const initial={...}" with sources + caption tracks; has_dub: the other language from api.php
        #   /titan/w/<id>  - "var _sd = {...}" with stream_url + subtitles
        #   /oplayer/?id=<id> - "VIDEO_DATA = {...}" like the /vip/ API answer (mp4Sources)
        #   /go/?id=<id>   - WORKER_BASE + VIDEO_ID: qualities from <worker>/v/<id>/info, MP4 per quality
        # playlists and segments want the Referer of the player domain
        printDBG("parserVIDEOPARK baseUrl[%r]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        if baseUrl.meta.get("Referer"):
            HTTP_HEADER["Referer"] = baseUrl.meta["Referer"]
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            return False
        origin = urlparser.getDomain(baseUrl, False)
        apiHeader = dict(HTTP_HEADER, Referer=baseUrl, Accept="application/json, */*")

        def inlineJson(marker):
            pos = data.find(marker)
            if pos < 0:
                return None
            try:
                obj = JSONDecoder().raw_decode(data[pos + len(marker):].lstrip())[0]
                return obj if isinstance(obj, dict) else None
            except Exception:
                printExc()
                return None

        def apiJson(url):
            sts, text = self.cm.getPage(url, {"header": apiHeader, "ignore_http_code_ranges": [(400, 599)]})
            if not sts:
                return None
            try:
                obj = json_loads(text)
                return obj if isinstance(obj, dict) else None
            except Exception:
                printDBG("parserVIDEOPARK no json from [%s]: %s" % (url, text[:200]))
                return None

        streams = []  # (label, url, is_hls)
        subTracks = []

        def addSub(label, url, lang=""):
            url = ensure_str(url or "")
            if url.startswith("/"):
                url = urljoin(origin, url)
            if self.cm.isValidUrl(url) and "thumbnails" not in url:
                subTracks.append({"title": ensure_str(label or lang or "sub"), "url": url, "lang": ensure_str(lang), "format": "vtt"})

        def addInfo(info):
            # the worker answer of /vip/ and VIDEO_DATA of /oplayer/: hlsSource / mp4Sources / tracks
            if (info.get("hlsSource") or {}).get("file"):
                streams.append(("", info["hlsSource"]["file"], True))
            for source in info.get("mp4Sources") or []:
                if isinstance(source, dict) and source.get("file"):
                    streams.append((source.get("label", ""), source["file"], False))
            for track in info.get("tracks") or info.get("subtitles") or []:
                if isinstance(track, dict):
                    addSub(track.get("label", ""), track.get("file", ""), track.get("lang", ""))

        sd = inlineJson("var _sd =")
        initial = inlineJson("const initial=")
        # add 211126: /oplayer/?id=<id> - "VIDEO_DATA = {...}" in the page, same fields as the /vip/ worker answer
        videoData = inlineJson("VIDEO_DATA =")
        # add 211126: /go/?id=<id> ("Gold") - WORKER_BASE + numeric VIDEO_ID; <worker>/v/<id>/info lists the
        # qualities, each one plays as <worker>/v/<id>?q=<q> (MP4), without a list just <worker>/v/<id>
        goWorker = self.cm.ph.getSearchGroups(data, r"""\bWORKER_BASE\s*=\s*['"]([^'"]+)['"]""")[0].replace("\\/", "/").rstrip("/")
        goId = self.cm.ph.getSearchGroups(data, r"""\bVIDEO_ID\s*=\s*['"]?(\d+)""")[0] if goWorker else ""
        if videoData is not None:
            addInfo(videoData)
        elif self.cm.isValidUrl(goWorker) and goId:
            info = apiJson("%s/v/%s/info" % (goWorker, goId)) or {}
            for quality in info.get("qualities") or []:
                streams.append(("%sp" % quality, "%s/v/%s?q=%s" % (goWorker, goId, quality), False))
            if not streams:
                streams.append(("", "%s/v/%s" % (goWorker, goId), False))
        elif sd is not None:
            if sd.get("stream_url"):
                streams.append(("", sd["stream_url"], True))
            for track in sd.get("subtitles") or []:
                if isinstance(track, dict) and track.get("kind", "captions") == "captions":
                    addSub(track.get("label", ""), track.get("file", ""))
        elif initial is not None:
            labels = {"dub": "TR Dublaj", "sub": "Orijinal"}
            variants = [initial]
            if initial.get("has_dub") and initial.get("code"):
                # the page holds one language, api.php the other one (the player's "TR Dublaj" / "Orijinal" switch)
                apiBase = self.cm.ph.getSearchGroups(data, r'<base[^>]+href="([^"]+)"')[0] or origin
                other = "sub" if initial.get("lang") == "dub" else "dub"
                extra = apiJson(urljoin(apiBase, "api.php?action=stream&v=%s&lang=%s" % (urllib_quote(ensure_str(initial["code"])), other)))
                if extra:
                    variants = [initial, extra] if initial.get("lang") == "dub" else [extra, initial]
            for variant in variants:
                for source in variant.get("sources") or []:
                    if isinstance(source, dict) and source.get("file"):
                        streams.append((labels.get(variant.get("lang"), ""), source["file"], source.get("type", "hls") == "hls"))
            for track in initial.get("tracks") or []:
                if isinstance(track, dict):
                    addSub(track.get("label", ""), track.get("file", ""), track.get("lang", ""))
        else:
            def jsVar(name):
                return self.cm.ph.getSearchGroups(data, r"""\b%s\s*=\s*['"]([^'"]*)['"]""" % name)[0]
            worker = jsVar("WORKER_URL").rstrip("/")
            videoId = jsVar("VIDEO_ID")
            pubId = jsVar("PUB_ID")
            if not self.cm.isValidUrl(worker) or not (videoId or pubId):
                printDBG("parserVIDEOPARK unknown player page")
                return False
            apiUrls = []
            if pubId:
                url = "%s/api/stream?pubId=%s&title=%s" % (worker, urllib_quote(pubId), urllib_quote(jsVar("VIDEO_TITLE") or videoId))
                if jsVar("PUBLISHER_ID"):
                    url += "&publisherId=%s" % urllib_quote(jsVar("PUBLISHER_ID"))
                apiUrls.append(url)
            if videoId:
                apiUrls.append("%s/api/video?id=%s" % (worker, urllib_quote(videoId)))
            for url in apiUrls:
                info = apiJson(url)
                if not info or info.get("error"):
                    printDBG("parserVIDEOPARK api [%s] -> %s" % (url, (info or {}).get("error", "no answer")))
                    continue
                addInfo(info)
                if streams:
                    break

        urltab = []
        for label, url, isHls in streams:
            url = ensure_str(url)
            if not self.cm.isValidUrl(url):
                continue
            meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": origin, "Origin": origin[:-1]}
            if subTracks:
                meta["external_sub_tracks"] = subTracks
            name = "videopark %s" % ensure_str(label) if label else "videopark"
            if isHls:
                meta["iptv_proto"] = "m3u8"
                # variantCheck=False: the variant playlists have no .m3u8 in their urls either
                for item in getDirectM3U8Playlist(urlparser.decorateUrl(url, meta), checkExt=False, variantCheck=False, checkContent=True, sortWithMaxBitrate=999999999):
                    item["name"] = "%s %s" % (name, item.get("name", ""))
                    urltab.append(item)
            else:
                urltab.append({"name": name, "url": urlparser.decorateUrl(url, meta)})
        if streams and not urltab:
            # 11.2026: the /you/ and /titan/ stream proxies (vsrc.top, workers.dev) answer 502 / 525 at times
            SetIPTVPlayerLastHostError(_("The stream server does not answer at the moment. Try another link or later."))
        # the workers.dev segments have no file extension (/p/<token>) - exteplayer3's ffmpeg refuses them
        return requireDownloaderForDisguisedHls(urltab)

    def parserSETPLAY(self, baseUrl):  # add 191126
        # setplay.skin/player/stfplay.php?t=... (setfilmizle "SetPlay", before setplay.sbs; the host also sends
        # host_name "setplay"): a bridge page whose SPG.cerceve("..", "<coded>", "<key>")
        # holds the fastplay player url: base64 XOR base64 key, "url|..."
        printDBG("parserSETPLAY baseUrl[%r]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        if baseUrl.meta.get("Referer"):
            HTTP_HEADER["Referer"] = baseUrl.meta["Referer"]
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            return False
        frame = re.search(r'SPG\.cerceve\(\s*"[^"]*"\s*,\s*"([^"]+)"\s*,\s*"([^"]+)"', data)
        embedUrl = ""
        if frame:
            try:
                coded = bytearray(base64.b64decode(frame.group(1).replace("\\/", "/")))
                key = bytearray(base64.b64decode(frame.group(2).replace("\\/", "/")))
                embedUrl = "".join(chr(coded[i] ^ key[i % len(key)]) for i in range(len(coded))).split("|")[0]
            except Exception:
                printExc()
        if not self.cm.isValidUrl(embedUrl):
            printDBG("parserSETPLAY no player in the bridge page")
            SetIPTVPlayerLastHostError(_("No streams are available for this title yet."))
            return False
        return self.parserFASTPLAY(strwithmeta(embedUrl, {"Referer": str(baseUrl)}))

    def parserFASTPLAY(self, baseUrl):  # add 191126
        # fastplay.mom player: HLS whose playlists answer only with a fresh "X-Sp" header per request (the player's guard
        # script: "<server time>.<random>.<fnv1a(sp|time|random)>", every value is accepted once). The playlists are
        # fetched here and written to the temp folder, hlsdl plays them from there (video + the separate audio track of
        # the chosen language; the segments are MPEG-TS named .png)
        printDBG("parserFASTPLAY baseUrl[%r]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        if baseUrl.meta.get("Referer"):
            HTTP_HEADER["Referer"] = baseUrl.meta["Referer"]
        COOKIE_FILE = GetCookieDir("fastplay.cookie")
        params = {"header": HTTP_HEADER, "use_cookie": True, "load_cookie": True, "save_cookie": True, "cookiefile": COOKIE_FILE}
        sts, data = self.cm.getPage(baseUrl, params)
        if not sts:
            return False
        started = time.time()
        bridge = data.split("STF_KOPRU", 1)[-1]
        src = self.cm.ph.getSearchGroups(bridge, r'src:\s*"([^"]+)"')[0]
        guard = re.search(r'"sp":"([^"]*)","spT":(\d+)', data)
        if not src:
            printDBG("parserFASTPLAY no playlist in the player page")
            SetIPTVPlayerLastHostError(_("No streams are available for this title yet."))
            return False
        masterUrl = urljoin(baseUrl, src.replace("\\/", "/"))
        origin = urlparser.getDomain(baseUrl, False)
        subTracks = []
        try:
            subStart = bridge.find("subtitles:")
            subs = JSONDecoder().raw_decode(bridge[subStart + 10:].lstrip())[0] if subStart >= 0 else []
            for sub in subs:
                if isinstance(sub, dict) and sub.get("kind", "captions") == "captions" and self.cm.isValidUrl(ensure_str(sub.get("file", ""))):
                    title = ensure_str(sub.get("label") or sub.get("lang", ""))
                    if sub.get("forced"):
                        # the forced track has the same label as the full one ("Türkçe" twice)
                        title = "%s (forced)" % title
                    subTracks.append({"title": title, "url": strwithmeta(ensure_str(sub["file"]), {"Referer": origin}),
                                      "lang": ensure_str(sub.get("lang", "")), "format": "vtt"})
        except Exception:
            printExc()

        def fnv1a(text):
            # 32 bit FNV-1a as hex, like the player's guard script
            value = 2166136261
            for char in text:
                value ^= ord(char)
                value = (value * 16777619) & 0xffffffff
            return "%x" % value

        def playlist(url):
            header = dict(HTTP_HEADER, Referer=str(baseUrl), Accept="*/*")  # an html Accept gets 404 for the playlists
            if guard:
                now = int(guard.group(2)) + int(time.time() - started)
                rnd = "%x" % randint(0, 2176782335)
                header["X-Sp"] = "%d.%s.%s" % (now, rnd, fnv1a("%s|%d|%s" % (guard.group(1), now, rnd)))
            sts, text = self.cm.getPage(url, dict(params, header=header))
            if not sts or "#EXTM3U" not in text:
                printDBG("parserFASTPLAY playlist failed [%s]" % url)
                return ""
            return text

        def writeTmp(name, text):
            # hlsdl reads a path without "://" from disk; no "m3u8" in the name, else the merge:// link goes to ffmpeg,
            # which refuses http segments behind a local playlist
            if not text:
                return ""
            path = GetTmpDir(FASTPLAY_TMP_PREFIX + name)
            try:
                with open(path, "wb") as fileObj:
                    fileObj.write(ensure_binary(text))
            except Exception:
                printExc()
                return ""
            return path

        master = playlist(masterUrl)
        if not master:
            SetIPTVPlayerLastHostError(_("No streams are available for this title yet."))
            return False
        audios = []  # (default, name, url)
        variants = []  # (height, url)
        lines = master.splitlines()
        for idx, line in enumerate(lines):
            if line.startswith("#EXT-X-MEDIA:") and "TYPE=AUDIO" in line:
                uri = self.cm.ph.getSearchGroups(line, r'URI="([^"]+)"')[0]
                if uri:
                    name = self.cm.ph.getSearchGroups(line, r'NAME="([^"]+)"')[0] or self.cm.ph.getSearchGroups(line, r'LANGUAGE="([^"]+)"')[0]
                    audios.append(("DEFAULT=YES" in line, name, urljoin(masterUrl, uri)))
            elif line.startswith("#EXT-X-STREAM-INF:"):
                uri = next((x.strip() for x in lines[idx + 1:] if x.strip() and not x.startswith("#")), "")
                height = self.cm.ph.getSearchGroups(line, r"RESOLUTION=\d+x(\d+)")[0]
                if uri:
                    variants.append((int(height or 0), urljoin(masterUrl, uri)))
        if not variants and "#EXTINF" in master:
            variants.append((0, masterUrl))
        variants.sort(reverse=True)
        audios.sort(key=lambda x: not x[0])
        # the local playlists of the title played before are not needed any more
        for name in os.listdir(GetTmpDir()):
            if name.startswith(FASTPLAY_TMP_PREFIX):
                rm(GetTmpDir(name))
        token = "%x" % int(time.time() * 1000)
        baseMeta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": origin, "Origin": origin.rstrip("/"), "iptv_proto": "m3u8", "iptv_buffering": "required"}
        if subTracks:
            baseMeta["external_sub_tracks"] = subTracks
        # exteplayer3 188 plays them over the local server without the buffer; else files for hlsdl
        direct = extePlayer3PlaysAnyHls()

        def localUrl(path):
            url = None
            if direct and path:
                with open(path, "rb") as fileObj:
                    url = localPlaylistUrl("fastplay/%s" % os.path.basename(path), ensure_str(fileObj.read()))
            if url:
                baseMeta["iptv_buffering_reason"] = "hlsseg1,hlsseg2"
            return url or path

        urltab = []
        # only the best variant: every playlist costs a request with a fresh guard value
        for height, variantUrl in variants[:1]:
            videoPath = localUrl(writeTmp("%s_v%d.txt" % (token, height), playlist(variantUrl)))
            if not videoPath:
                continue
            quality = "%dp" % height if height else ""
            for num, (default, name, audioUrl) in enumerate(audios):
                audioPath = localUrl(writeTmp("%s_a%d.txt" % (token, num), playlist(audioUrl)))
                if audioPath:
                    meta = dict(baseMeta, audio_url=audioPath, video_url=videoPath)
                    urltab.append({"name": " ".join(x for x in ("fastplay", "[%s]" % name, quality) if x), "url": strwithmeta("merge://audio_url|video_url", meta)})
            if not audios:
                urltab.append({"name": " ".join(x for x in ("fastplay", quality) if x), "url": strwithmeta(videoPath, baseMeta)})
        if not urltab:
            SetIPTVPlayerLastHostError(_("No streams are available for this title yet."))
        return urltab

    def parserVOESX(self, baseUrl):
        def voe_decode(ct, lut=None):
            txt = "".join(chr((ord(i) - 52) % 26 + 65) if 65 <= ord(i) <= 90 else chr((ord(i) - 84) % 26 + 97) if 97 <= ord(i) <= 122 else i for i in ct)
            if not lut:
                lut = [r"#&", r"%?", r"\*~", r"~@", r"\^\^", r"!!", r"@$"]
            for pattern in lut:
                txt = re.sub(pattern, "_", txt)
            txt = "".join(txt.split("_"))

            def fix_b64_padding(s):
                return s + "=" * (-len(s) % 4)

            try:
                step1 = base64.b64decode(fix_b64_padding(txt)).decode()
                step2 = "".join(chr(ord(c) - 3) for c in step1)
                final = base64.b64decode(fix_b64_padding(step2[::-1])).decode()
                return json_loads(final)
            except Exception as e:
                printDBG(e)
                return ""

        printDBG("parserVOESX baseUrl[%r]" % baseUrl)
        sts, data = self.cm.getPage(baseUrl)
        if sts and "<title>404" in data:
            # a deleted file answers 404 "404 - Not found" (hostererrors tells it): voe.sx would say the same
            return []
        if not sts or not any(marker in data for marker in ("const currentUrl", "application/json", '";function', "hls")):
            # add 061026: VOE drops its rotation domains quickly (gone, or parked with a "Redirecting..." page);
            # the file id still plays via voe.sx
            fileId = ph.search(baseUrl, r"//[^/]+/(?:e/)?([0-9A-Za-z]+)")[0]
            if not fileId or "//voe.sx/" in baseUrl:
                return False
            printDBG("parserVOESX %s gone or no VOE page -> voe.sx" % urlparser.getDomain(baseUrl))
            sts, data = self.cm.getPage("https://voe.sx/e/%s" % fileId)
            if not sts:
                return False
        pageUrl = self.cm.meta.get("url", baseUrl)
        # fix 061026: the redirect page can lead to another redirect page (after ResolveURL voesx.py)
        for _hop in range(5):
            if "const currentUrl" not in data:
                break
            nextUrl = ph.search(data, r"""window.location.href\s*=\s*['"]([^"^']+?)['"]""")[0]
            if not nextUrl:
                break
            pageUrl = nextUrl
            sts, data = self.cm.getPage(pageUrl)
            if not sts:
                return False
        if "altcha-widget" in data:
            # add 181026: Altcha captcha page in front of the player (after ResolveURL voesx.py, #1523) - the
            # challenge is solved on the box and posted back with the form's hidden fields (one cookie session)
            cookieParams = {"header": self.cm.getDefaultHeader(), "use_cookie": True, "load_cookie": True, "save_cookie": True, "cookiefile": GetCookieDir("voesx.cookie")}
            rm(cookieParams["cookiefile"])
            sts, data = self.cm.getPage(pageUrl, cookieParams)
            if not sts:
                return False
            pageUrl = self.cm.meta.get("url", pageUrl)
            challengeUrl = ph.search(data, r"""altcha-widget[^>]*?\schallenge(?:url)?=["']([^"']+)""")[0]
            challenge = None
            if challengeUrl:
                hdr = dict(cookieParams["header"], Referer=pageUrl, Accept="application/json")
                sts, challenge = self.cm.getPage(urljoin(pageUrl, challengeUrl.replace("&amp;", "&")), dict(cookieParams, header=hdr))
                try:
                    challenge = json_loads(challenge) if sts else None
                except Exception:
                    challenge = None
            payload = altchaPayload(challenge) if isinstance(challenge, dict) else ""
            printDBG("parserVOESX altcha challenge[%s] solved[%s]" % (challengeUrl, bool(payload)))
            if not payload:
                return []
            form = ph.search(data, r"""(?s)(<form[^>]*>(?:(?!</form>).)*?altcha-widget.*?</form>)""")[0] or data
            action = ph.search(form, r"""<form[^>]+action=["']([^"']*)""")[0]
            post = {}
            for tag in re.findall(r"<input[^>]+>", form):
                if re.search(r"""type=["']?hidden""", tag, re.I):
                    name = ph.search(tag, r"""name=["']([^"']+)""")[0]
                    if name:
                        post[name] = ph.search(tag, r"""value=["']([^"']*)""")[0]
            post["altcha"] = payload
            postUrl = urljoin(pageUrl, action.replace("&amp;", "&")) if action else pageUrl
            sts, data = self.cm.getPage(postUrl, dict(cookieParams, header=dict(cookieParams["header"], Referer=pageUrl)), post)
            if not sts:
                return False
            pageUrl = self.cm.meta.get("url", pageUrl)
        if "<title>404" in data:
            SetIPTVPlayerLastHostError(_("The video has been removed."))
            return []
        # add 061026: the junk strings of the decoder change with VOE's player script, which lists them
        # (['@$','^^',...]); the built-in list stays the fallback
        lut = None
        script = ph.search(data, r"""json">\["[^"]+"]</script>\s*<script\s*src="([^"]+)""")[0]
        if script:
            stsS, dataS = self.cm.getPage(urljoin(pageUrl, script))
            table = ph.search(dataS, r"""(\[(?:'\W{2}'[,\]]){1,9})""")[0] if stsS else ""
            if table:
                lut = [re.escape(x) for x in table[2:-2].split("','")]
                printDBG("parserVOESX junk table from the player script: %s" % table)
        r = re.search(r"""['"]?hls['"]?\s*?:\s*?['"]([^'^"]+?)['"]""", data)
        if r:
            hlsUrl = ensure_str(base64.b64decode(r.group(1)))
            if hlsUrl.startswith("//"):
                hlsUrl = "https:" + hlsUrl
            if self.cm.isValidUrl(hlsUrl):
                params = {"iptv_proto": "m3u8", "Referer": baseUrl, "Origin": urlparser.getDomain(baseUrl, False)}
                hlsUrl = urlparser.decorateUrl(hlsUrl, params)
                return getDirectM3U8Playlist(hlsUrl, checkExt=False, checkContent=True, sortWithMaxBitrate=999999999)
        else:
            r = re.search(r'\w+="([^"]+)";function', data)
            if not r:
                r = re.search(r"""application/json">[^>]"([^"]+)""", data)
            urltab = []
            if r:
                payload = ensure_str(r.group(1))
                r = voe_decode(payload, lut)
                if not r and lut:
                    r = voe_decode(payload)
                if r:
                    subtitles = [{"title": "", "lang": x.get("label"), "url": urljoin(pageUrl, x.get("file"))} for x in r.get("captions", []) if x.get("kind") == "captions"]
                    key_list = ["source", "file", "direct_access_url"]
                    for key in key_list:
                        if key in r:
                            url = r[key]
                            if ".m3u8" in url:
                                url = urlparser.decorateUrl(url, {"iptv_proto": "m3u8", "Referer": baseUrl, "Origin": urlparser.getDomain(baseUrl, False), "external_sub_tracks": subtitles})
                                urltab.extend(getDirectM3U8Playlist(url, checkExt=False, checkContent=True, sortWithMaxBitrate=999999999))
                            else:
                                if subtitles:
                                    url = urlparser.decorateUrl(url, {"external_sub_tracks": subtitles})
                                urltab.append({"name": "MP4", "url": url})
            if not urltab:
                # add 241026: a box got a player page (54 KB) without any of the known data blocks while the PC was
                # served the usual one - log what the page has, so the next such page can be analysed
                markers = [m for m in ("application/json", "loader.", "hls", "sources", "altcha", "captcha", "cloudflare", "jwplayer", "atob(", "eval(") if m in data]
                printDBG("parserVOESX no link in page[%s] size[%d] title[%s] markers%s scripts%s json[%s]" % (
                    pageUrl, len(data), ph.search(data, r"<title>([^<]*)")[0][:80], markers,
                    re.findall(r"""<script[^>]+src=["']([^"']+)""", data)[:6], ph.search(data, r"""(?s)application/json[^>]*>(.{0,160})""")[0]))
                SetIPTVPlayerLastHostError(_("Video link not found."))
            return urltab

    def parserVEEV(self, baseUrl):  # update 211225
        printDBG("parserVEEV baseUrl[%s]" % baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER.update({"Referer": baseUrl, "Origin": urlparser.getDomain(baseUrl, False), "Accept-Language": "en-US,en;q=0.5"})
        urlParams = {"header": HTTP_HEADER}

        def veev_decode(etext):
            result = []
            lut = {}
            n = 256
            c = etext[0]
            result.append(c)
            for char in etext[1:]:
                code = ord(char)
                nc = char if code < 256 else lut.get(code, c + c[0])
                result.append(nc)
                lut[n] = c + nc[0]
                n += 1
                c = nc
            return "".join(result)

        def js_int(x):
            return int(x) if x.isdigit() else 0

        def build_array(encoded_string):
            d = []
            c = list(encoded_string)
            count = js_int(c.pop(0))
            while count:
                current_array = []
                for _x in range(count):
                    current_array.insert(0, js_int(c.pop(0)))
                d.append(current_array)
                count = js_int(c.pop(0))
            return d

        def decode_url(etext, tarray):
            ds = etext
            for t in tarray:
                if t == 1:
                    ds = ds[::-1]
                ds = unhexlify(ds).decode("utf8")
                ds = ds.replace("dXRmOA==", "")
            return ds

        urltab = []
        sub_tracks = []
        sts, data = self.cm.getPage(baseUrl, urlParams)
        if not sts:
            return []
        url = self.cm.meta.get("url", "")
        if url != "":
            baseUrl = url
        items = re.findall(r"""[\.\s'](?:fc|_vvto\[[^\]]*)(?:['\]]+)?\s*[:=]\s*['"]([^'"]+)""", data)
        if items:
            for f in items[::-1]:
                ch = veev_decode(ensure_binary(f).decode("utf8"))
                if ch != f:
                    params = {"op": "player_api", "cmd": "gi", "file_code": baseUrl.split("/")[-1], "ch": ch, "ie": 1}
                    durl = self.cm.getFullUrl("/dl", baseUrl) + "?" + urllib_urlencode(params)
                    sts, jresp = self.cm.getPage(durl, urlParams)
                    if not sts:
                        return []
                    jresp = json_loads(jresp).get("file")
                    if jresp and jresp.get("file_status") == "OK":
                        sub_tracks = [{"title": sub.get("label"), "url": sub.get("src"), "lang": sub.get("language")} for sub in jresp.get("captions_list", [])]
                        url = decode_url(veev_decode(ensure_binary(jresp.get("dv")[0].get("s")).decode("utf8")), build_array(ch)[0])
                        if url:
                            url = strwithmeta(url, HTTP_HEADER)
                            urltab.append({"name": "MP4", "url": urlparser.decorateUrl(url, {"external_sub_tracks": sub_tracks})})
                    elif jresp and jresp.get("file_status") == "deleted":
                        # most seriale.vip links, the message comes from hostererrors
                        break
        return urltab

    def parserDOOD(self, baseUrl):  # update 240926
        urlsTab = []
        sub_tracks = []
        printDBG("parserDOOD baseUrl [%s]" % baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader()
        urlParams = {"header": HTTP_HEADER}
        urls = ["all3do.com", "d0000d.com", "d000d.com", "d0o0d.com", "d-s.io", "do0od.com", "dooodster.com", "doodstream.com", "doply.net", "dooood.com", "do7go.com", "ds2play.com", "ds2video.com", "dsvplay.com", "my3cloud.com", "dood.cx", "dood.la", "dood.li", "dood.pm", "dood.re", "dood.sh", "dood.so", "dood.stream", "dood.to", "dood.watch", "dood.work", "dood.wf", "dood.ws", "dood.yt", "doods.pro", "doodcdn.io", "vide0.net", "vidply.com", "vvide0.com", "playmogo.com"]
        baseUrl = baseUrl.replace("/w/", "/e/")  # watch page -> embed page
        # fix 041026: the /d/ download page now says "Video not found" while /e/<same id> still plays (ds2play/playmogo)
        baseUrl = re.sub(r"(https?://[^/]+)/d/", r"\1/e/", baseUrl)
        # the embed domain redirects to the current mirror (vide0.net -> playmogo.com);
        # dead mirrors (d-s.io: no DNS) fall back to that mirror, then dsvplay.com
        # (some providers block dsvplay.com with a connection reset)
        candidates = [baseUrl]
        for url in urls:
            if url in baseUrl:
                candidates.extend(baseUrl.replace(url, mirror) for mirror in ("playmogo.com", "dsvplay.com") if mirror != url)
                break
        sts, data = False, ""
        for baseUrl in candidates:
            sts, data = self.cm.getPage(baseUrl, urlParams)
            if sts:
                baseUrl = self.cm.meta.get("url", "") or baseUrl
                break
        if not sts:
            return []
        if "<title>Video not found" in data:
            return []
        host = "https://%s" % urlparser.getDomain(baseUrl, True)
        if "/d/" in baseUrl:
            # /d/ links were rewritten to /e/ above - this only happens when the mirror redirects back to a /d/ page
            url = self.cm.ph.getSearchGroups(data, 'iframe src="([^"]+)')[0]
            baseUrl = host + url
            sts, data = self.cm.getPage(baseUrl, urlParams)
            if not sts:
                return []
        sub = re.findall(r"""dsplayer\.addRemoteTextTrack\({src:'([^']+)',\s*label:'([^']*)',kind:'captions'""", data)
        if sub:
            sub_tracks = [{"title": "", "url": "https:" + src if src.startswith("//") else src, "lang": label} for src, label in sub if len(label) > 1]
        match = re.search(r"""dsplayer\.hotkeys[^']+'([^']+).+?function\s*makePlay.+?return[^?]+([^"]+)""", data, re.DOTALL)
        if match:
            token = match.group(2)
            sts, data = self.cm.getPage("%s%s" % (host, match.group(1)), urlParams)
            if sts and not data.strip().startswith("http"):
                # fix 211126: pass_md5 sometimes answers "RELOAD" instead of the CDN base - it became the start of a
                # relative "url" (survey: d000d.xyz); one more try after a moment, else no link
                printDBG("parserDOOD pass_md5 answer [%s] - retry" % data.strip()[:40])
                GetIPTVSleep().Sleep(1)
                sts, data = self.cm.getPage("%s%s" % (host, match.group(1)), urlParams)
            if not sts or not data.strip().startswith("http"):
                return []
            url = data.strip() if "cloudflarestorage." in data else random_seed(10, data) + token + str(int(time.time() * 1000))
            url = urlparser.decorateUrl(url, {"external_sub_tracks": sub_tracks, "User-Agent": urlParams["header"]["User-Agent"], "Referer": baseUrl, "iptv_format": "mp4"})
            urlsTab.append({"name": "mp4", "url": url})
        elif "op=enc_status" in data:
            # add 151126: a new upload is still encoded - the page has no player yet, only a status the site polls
            # ("Video encoding in queue #1"); say so instead of "Video link not found"
            fileId = ph.search(data, r"""encStatus\(['"]?(\d+)""")[0]
            status = ""
            if fileId:
                statusParams = dict(urlParams, header=dict(HTTP_HEADER, Referer=baseUrl))
                stsE, dataE = self.cm.getPage("%s/dood?op=enc_status&id=%s" % (host, fileId), statusParams)
                status = self.cm.ph.cleanHtmlStr(ph.search(dataE, r"""\.html\(['"](.+?)['"]\)""")[0]) if stsE else ""
            printDBG("parserDOOD still encoded id[%s] status[%s]" % (fileId, status))
            SetIPTVPlayerLastHostError(_("The hoster is still processing this video. Please try again later.") + ("\n" + status if status else ""))
        return urlsTab

    def parserSTREAMTAPE(self, baseUrl):  # check 150625
        printDBG("parserSTREAMTAPE baseUrl[%s]" % baseUrl)
        urltabs = []
        subTracks = []
        COOKIE_FILE = GetCookieDir("streamtape.cookie")
        httpParams = {"header": {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:139.0) Gecko/20100101 Firefox/139.0", "Accept": "*/*", "Accept-Encoding": "gzip", "Referer": baseUrl.meta.get("Referer", baseUrl)}, "use_cookie": True, "load_cookie": True, "save_cookie": True, "cookiefile": COOKIE_FILE}
        sts, data = self.cm.getPage(baseUrl, httpParams)
        code = self.cm.meta.get("status_code")
        if code == 404 and httpParams["header"]["Referer"] != baseUrl:
            # 041026: a domain-locked video answers 404 "not found" to any foreign Referer
            httpParams["header"]["Referer"] = baseUrl
            sts, data = self.cm.getPage(baseUrl, httpParams)
            code = self.cm.meta.get("status_code")
        if sts and code != 404:
            subTracksData = self.cm.ph.getAllItemsBeetwenMarkers(data, "<track ", ">", False, False)
            for track in subTracksData:
                if 'kind="captions"' not in track:
                    continue
                subUrl = self.cm.ph.getSearchGroups(track, 'src="([^"]+?)"')[0]
                if subUrl.startswith("/"):
                    subUrl = urlparser.getDomain(baseUrl, False) + subUrl
                if subUrl.startswith("http"):
                    subLang = self.cm.ph.getSearchGroups(track, 'srclang="([^"]+?)"')[0]
                    subLabel = self.cm.ph.getSearchGroups(track, 'label="([^"]+?)"')[0]
                    subTracks.append({"title": subLabel + "_" + subLang, "url": subUrl, "lang": subLang, "format": "srt"})
            t = self.cm.ph.getSearchGroups(data, """innerHTML = ([^;]+?);""")[0]
            if not t:
                # no player token in the page - streamtape now serves a
                # bot/geo wall (HTTP 200 with an interstitial) instead of the
                # real embed; bail out cleanly instead of eval()-ing garbage.
                printDBG("parserSTREAMTAPE no innerHTML token - page blocked?")
                return urltabs
            t = t + ";"
            printDBG("parserSTREAMTAPE t[%s]" % t)
            t = t.replace(".substring(", "[", 1).replace(").substring(", ":][").replace(");", ":]") + "[1:]"
            try:
                # parsed, not executed - the expression comes from the page
                t = safeEvalExpression(t)
            except Exception:
                printExc()
                return urltabs
            if t.startswith("/"):
                t = "https:/" + t
            if self.cm.isValidUrl(t):
                cookieHeader = self.cm.getCookieHeader(COOKIE_FILE, [], False)
                params = {"Cookie": cookieHeader, "Referer": httpParams["header"]["Referer"], "User-Agent": httpParams["header"]["User-Agent"]}
                params["external_sub_tracks"] = subTracks
                params["iptv_format"] = "mp4"  # /get_video?id=... redirects to the mp4
                t = urlparser.decorateUrl(t, params)
                params = {"name": "link", "url": t}
                urltabs.append(params)
        return urltabs

    def parserSST(self, url):  # update 020926
        printDBG("parserSST baseUrl[%s]" % url)
        HTTP_HEADER = self.cm.getDefaultHeader()
        sts, data = self.cm.getPage(url, {"header": HTTP_HEADER, "with_metadata": True})
        if not sts:
            return []
        host = urlparser.getDomain(getattr(data, "meta", {}).get("url", url), False)  # fsst.online -> incvideo1.online after redirect
        meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": host, "Origin": host[:-1]}
        urltab = []
        srcList = re.findall(r'<source[^>]*src="([^"]+)"[^>]*label="([^"]+)"', data)
        if srcList:
            for surl, q in srcList:
                urltab.append({"name": q, "url": urlparser.decorateUrl(surl, dict(meta))})
            return urltab
        m = re.search(r'file\s*:\s*"([^"]+)"', data)
        if not m:
            return []
        fileUrl = m.group(1)
        if "[" in fileUrl:  # Playerjs multi-quality: [360p]url,[720p]url
            for quality, qurl in re.findall(r"\[(\d+p)\](https?://[^\s,\]]+)", fileUrl):
                urltab.append({"name": quality, "url": urlparser.decorateUrl(qurl, dict(meta))})
        elif self.cm.isValidUrl(fileUrl):
            q = self.cm.ph.getSearchGroups(data, r'default_quality\s*:\s*"([^"]+)')[0] or "MP4"
            urltab.append({"name": q, "url": urlparser.decorateUrl(fileUrl, dict(meta))})
        return urltab

    def parserRPMSHARE(self, baseUrl):  # add 061126
        printDBG("parserRPMSHARE baseUrl[%s]" % baseUrl)
        # rpmshare.rpmstream.live/#<id> (hdmozi): the page asks api/public/resolve?file1=<id> for the player
        # url it then opens; {"ok": false, "error": "not found"} for a dead or not yet published file
        baseUrl = strwithmeta(baseUrl)
        # upd 201226: the page sends the whole hash ("<id>&folder=<x>", fenixsite.rpmvid.com) and its host name
        videoId = baseUrl.split("#", 1)[1].strip() if "#" in baseUrl else ""
        if not videoId:
            return []
        domain = urlparser.getDomain(baseUrl, False)
        host = urlparser.getDomain(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER.update({"Referer": domain, "Accept": "application/json", "X-Forwarded-Host": host})
        query = urllib_urlencode({"file1": videoId, "host": host})
        sts, data = self.cm.getPage(domain + "api/public/resolve?" + query, {"header": HTTP_HEADER, "ignore_http_code_ranges": [(400, 599)]})
        if not sts:
            return []
        url = self.cm.ph.getSearchGroups(data, r'"url"\s*:\s*"([^"]+)"')[0].replace("\\/", "/")
        if not self.cm.isValidUrl(url) or urlparser.getDomain(url) == urlparser.getDomain(baseUrl):
            printDBG("parserRPMSHARE answer [%s]" % data[:120])
            if '"not found"' in data:
                SetIPTVPlayerLastHostError(_("File Not Found."))
            return []
        return urlparser().getVideoLinkExt(strwithmeta(url, {"Referer": domain}))

    def parserCINEMAR(self, baseUrl):  # add 061126
        printDBG("parserCINEMAR baseUrl[%s]" % baseUrl)
        # cinemar.cc/embed/<id>/+<token> (kinogo): Cinemar({"file": "#2<dd><chunks>"}) - the playlist JSON is base64
        # in chunks separated by chr(<dd>), each chunk longer than 32 chars shuffled by its last digit e:
        # chunk[2e:2e+len-3e-1] + chunk[:e]; every item's "data" blob goes to POST api/playlist/load (a JSON
        # string) which answers {"file": <hls url>, "subtitle": ...}; a series answers folders (not handled here)
        baseUrl = strwithmeta(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER["Referer"] = baseUrl.meta.get("Referer", urlparser.getDomain(baseUrl, False))
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            return []
        encoded = self.cm.ph.getSearchGroups(data, r'"file"\s*:\s*"(#2[^"]+)"')[0]
        if not encoded:
            return []
        try:
            text = encoded[2:]
            separator = chr(int(text[:2]))
            parts = []
            for chunk in text[2:].split(separator):
                e = int(chunk[-1]) if chunk and chunk[-1].isdigit() else 0
                parts.append(chunk[2 * e:2 * e + len(chunk) - 3 * e - 1] + chunk[:e] if len(chunk) > 32 else chunk)
            raw = "".join(parts)
            raw += "=" * (-len(raw) % 4)
            playlist = json_loads(base64.b64decode(raw).decode("utf-8"))
        except Exception:
            printExc()
            return []
        items = [x for x in playlist if isinstance(x, dict) and x.get("data")] if isinstance(playlist, list) else []
        if not items:
            printDBG("parserCINEMAR: no playable item (a series playlist?)")
            return []
        domain = urlparser.getDomain(baseUrl, False)
        apiHeader = dict(HTTP_HEADER)
        apiHeader.update({"Referer": str(baseUrl), "Content-Type": "application/json", "Accept": "application/json"})
        urltab = []
        for item in items:
            sts, answer = self.cm.getPage(domain + "api/playlist/load", {"header": apiHeader, "raw_post_data": True}, json_dumps(item["data"]))
            if not sts:
                continue
            try:
                answer = json_loads(answer)
            except Exception:
                printExc()
                continue
            if isinstance(answer, dict) and isinstance(answer.get("data"), dict):
                answer = answer["data"]
            hls = answer.get("file", "") if isinstance(answer, dict) else ""
            if not self.cm.isValidUrl(hls):
                continue
            name = self.cm.ph.getSearchGroups(str(item.get("title", "")), r"\(([^)]+)\)")[0] or str(item.get("title", ""))
            meta = {"Referer": domain}
            subtitle = answer.get("subtitle", "") if isinstance(answer, dict) else ""
            if self.cm.isValidUrl(subtitle):
                meta["external_sub_tracks"] = [{"title": name or "sub", "url": subtitle, "lang": "", "format": subtitle.split("?")[0].split(".")[-1]}]
            variants = getDirectM3U8Playlist(strwithmeta(hls, {"Referer": domain}), checkContent=True, sortWithMaxBitrate=99999999)
            if not variants:
                variants = [{"name": "hls", "url": hls}]
            for variant in variants:
                urltab.append({"name": "%s %s" % (name, variant["name"]) if name else variant["name"], "url": urlparser.decorateUrl(variant["url"], dict(meta))})
        return urltab

    def parserSBS(self, baseUrl):  # update 031026
        printDBG("parserSBS baseUrl[%s]" % baseUrl)
        # strp2p / upn / rpmplay player family: <domain>/#<id> -> api/v1/video (hex, AES-128-CBC)
        # key/iv are still built in the player JS (kiemtienmua911ca / 1234567890oiuytr);
        # a deleted video answers 404 {"message": "Video not found or deleted"}
        baseUrl = strwithmeta(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader()
        referer = baseUrl.meta.get("Referer", "")
        url = urlparser.getDomain(baseUrl, False)
        HTTP_HEADER["Referer"] = url
        urlParams = {"header": HTTP_HEADER, "ignore_http_code_ranges": [(400, 599)]}
        apiUrl = baseUrl
        if "#" in baseUrl:
            videoId = baseUrl.split("#", 1)[1].split("&", 1)[0]
            host = referer.split("/")[2] if self.cm.isValidUrl(referer) else ""
            if host.startswith("www."):
                host = host[4:]
            apiUrl = "%sapi/v1/video?id=%s&w=1920&h=1080&r=%s" % (url, videoId, host)

        def _getVideo(addParams=""):
            sts, data = self.cm.getPage(apiUrl + addParams, urlParams)
            if not sts or not data:
                return None, _("Content not available")
            data = data.strip()
            if not re.match(r"^[0-9a-fA-F]+$", data):
                msg = ""
                try:
                    msg = json_loads(data).get("message", "")
                except Exception:
                    printDBG("parserSBS: no video data [%s]" % data[:100])  # HTML error page: no traceback
                return None, msg or _("Content not available")
            try:
                decrypter = pyaes.Decrypter(pyaes.AESModeOfOperationCBC(b"kiemtienmua911ca", b"1234567890oiuytr"))
                data = decrypter.feed(unhexlify(data))
                data += decrypter.feed()
                return json_loads(data.decode("utf-8")), ""
            except Exception:
                printExc()
            return None, _("Content not available")

        data, msg = _getVideo()
        if data and not data.get("source"):
            # in-house streaming saturated -> the player retries with a capacity token
            delivery = data.get("delivery") or {}
            if delivery.get("capacityToken") and delivery.get("capacityTokenExpire"):
                GetIPTVSleep().Sleep(min(15, max(2, int(delivery.get("retryAfter") or 3))))
                data, msg = _getVideo("&capacityToken=%s&capacityTokenExpire=%s" % (urllib_quote(str(delivery["capacityToken"])), urllib_quote(str(delivery["capacityTokenExpire"]))))
        if not data:
            SetIPTVPlayerLastHostError(msg)
            return []

        subTracks = []
        subtitle = data.get("subtitle") or {}
        if isinstance(subtitle, dict):
            for lang, src in subtitle.items():
                if src.startswith("/"):
                    src = url[:-1] + src.split("#")[0]
                subTracks.append({"title": lang, "url": src, "lang": lang})

        urltab = []
        hls = data.get("source")
        if hls:
            # source (in-house, fMP4 HLS) needs Referer + Origin of the player domain, 403 without
            hls = urlparser.decorateUrl(hls, {"iptv_proto": "m3u8", "User-Agent": HTTP_HEADER["User-Agent"], "Referer": url, "Origin": url[:-1], "external_sub_tracks": subTracks})
            urltab.extend(getDirectM3U8Playlist(hls, checkContent=True, sortWithMaxBitrate=999999999))
        if not urltab and data.get("cfNative"):
            hls = urlparser.decorateUrl(data["cfNative"], {"iptv_proto": "m3u8", "User-Agent": HTTP_HEADER["User-Agent"], "Referer": url, "Origin": url[:-1], "external_sub_tracks": subTracks})
            urltab.extend(getDirectM3U8Playlist(hls, checkContent=True, sortWithMaxBitrate=999999999))
        return urltab

    def parserCIMANOWTV(self, baseUrl):  # add 111026
        printDBG("parserCIMANOWTV baseUrl[%s]" % baseUrl)
        # CimaNow's own player (<x>.cimanowtv.com/e/<id>, <x>.worldcdn.online/e/<id>): Playerjs "file":
        # ["[720p] /uploads/....mp4", ...] - for hostcimanow and these links from other hosts or the favourites
        baseUrl = strwithmeta(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        HTTP_HEADER["Referer"] = baseUrl.meta.get("Referer", "https://cimanow.cc/")
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            return []
        base = re.sub(r"^(https?://[^/]+).*$", r"\1", str(baseUrl))
        files = data[data.find('"file"'):] if '"file"' in data else ""
        urltab = []
        for label, path in re.findall(r'"\[([^\]"]*)\]\s*([^"]+\.(?:mp4|m3u8)[^"]*)"', files):
            url = path.strip() if path.strip().startswith("http") else base + urllib_quote(path.strip(), safe="/%")
            meta = {"Referer": base + "/", "User-Agent": HTTP_HEADER["User-Agent"]}
            if ".m3u8" in url:
                meta["iptv_proto"] = "m3u8"
            urltab.append({"name": label or "mp4", "url": urlparser.decorateUrl(url, meta)})
        urltab.reverse()  # best quality first
        return urltab

    def parserVINOVO(self, baseUrl):  # fix 15.06.25, update 031026
        printDBG("parserVINOVO baseUrl[%s]" % baseUrl)
        COOKIE_FILE = self.COOKIE_PATH + "vinovo.cookie"
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        params = {"header": HTTP_HEADER, "use_cookie": True, "save_cookie": True, "load_cookie": False, "cookiefile": COOKIE_FILE}
        pageUrl = re.sub(r"/(?:d|v|f)/", "/e/", baseUrl.split("?")[0], count=1)
        # fix 061026: without a Referer (or with one off its allow list) the page comes without data-base (no player);
        # its own domain is always accepted
        HTTP_HEADER["Referer"] = urljoin(pageUrl, "/")
        sts, data = self.cm.getPage(pageUrl, params)
        if not sts:
            return []
        # vinovo.si redirects to vinovo.to - take the domain we really landed on
        finalUrl = self.cm.meta.get("url", "") or pageUrl
        if self.cm.isValidUrl(finalUrl):
            pageUrl = finalUrl
        token = re.search(r'name="token"\s*content="([^"]+)', data)
        videoBase = re.search(r'data-base="([^"]+)', data)
        fileCode = re.search(r'name="file_code"\s*content="([^"]+)', data) or re.search(r'file_code"\s*(?:content)?="([^"]+)', data)
        if not (token and videoBase and fileCode):
            printDBG("parserVINOVO: player data not found")
            return []
        rurl = urljoin(pageUrl, "/")
        apiUrl = "%sapi/file/url/%s" % (rurl, fileCode.group(1))
        apiHeader = dict(HTTP_HEADER)
        apiHeader.update({"Origin": rurl[:-1], "Referer": pageUrl, "X-Requested-With": "XMLHttpRequest", "Accept": "application/json, text/javascript, */*; q=0.01"})
        apiParams = {"header": apiHeader, "use_cookie": True, "save_cookie": True, "load_cookie": True, "cookiefile": COOKIE_FILE}

        # reCAPTCHA v3 (invisible) token; the player itself posts an empty one when grecaptcha fails, so retry with ""
        recaptcha = ""
        try:
            recaptcha = girc(data, rurl) or ""
        except Exception:
            printExc()
        streamToken = ""
        for rc in ([recaptcha, ""] if recaptcha else [""]):
            sts, resp = self.cm.getPage(apiUrl, apiParams, {"token": token.group(1), "recaptcha": rc})
            if not sts:
                continue
            try:
                resp = json_loads(resp)
            except Exception:
                printExc()
                continue
            printDBG("parserVINOVO api status[%s]" % resp.get("status"))
            if resp.get("status") == "ok" and resp.get("token"):
                streamToken = resp["token"]
                break
        if not streamToken:
            return []
        vidUrl = "%s/stream/%s" % (videoBase.group(1).rstrip("/"), streamToken)
        meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": pageUrl, "Origin": rurl[:-1], "iptv_format": "mp4"}
        return [{"name": "vinovo MP4", "url": urlparser.decorateUrl(vidUrl, meta)}]

    def parserSTREAMEMBED(self, baseUrl):  # fix 191025
        urltab = []
        printDBG("parserSTREAMEMBED baseUrl[%s]" % baseUrl)
        headers = self.cm.getDefaultHeader()
        host = urlparser.getDomain(baseUrl, False)
        COOKIE_FILE = self.COOKIE_PATH + "streamembed.cookie"
        sts, data = self.cm.getPage(baseUrl, {"header": headers, "use_cookie": True, "save_cookie": True, "load_cookie": False, "cookiefile": COOKIE_FILE})
        if not sts:
            return []
        data = re.search(r"var\s*video\s*=\s*(.*?);\s", data)
        if data:
            data = json_loads(data.group(1))
            url = "{}m3u8/{}/{}/master.txt?s=1&id={}&cache=1".format(host, data.get("uid"), data.get("md5"), data.get("id"))
            headers["Referer"] = host
            headers["Origin"] = host[:-1]
            headers["Accept"] = "*/*"
            urltab = getDirectM3U8Playlist(url, checkExt=False, variantCheck=False, checkContent=True, cookieParams={"header": headers, "cookiefile": COOKIE_FILE, "use_cookie": True, "save_cookie": True})
        return urltab

    def parserHEXLOAD(self, baseUrl):  # add 160625
        printDBG("parserHEXLOAD baseUrl[%s]" % baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader()
        urltab = []
        # fix 241026: embed urls (/embed-<id>.html) posted "embed-<id>.html" as the file id
        fileId = re.sub(r"(?:^embed-)|(?:\.html$)", "", urlparse(baseUrl).path.strip("/"))
        postdata = {"op": "download3", "id": fileId, "ajax": "1", "method_free": "1", "dataType": "json"}
        sts, data = self.cm.getPage("https://hexload.com/download", {"header": HTTP_HEADER}, postdata)
        if not sts:
            return []
        data = json_loads(data)
        url = data.get("result", {}).get("url")
        if url:
            urltab.append({"name": "mp4", "url": url})
        return urltab

    def parserHOST44(self, baseUrl):  # add 241026 - host44.top/embed/<id> (bajeczki.tv)
        printDBG("parserHOST44 baseUrl[%s]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader()
        if baseUrl.meta.get("Referer"):
            HTTP_HEADER["Referer"] = baseUrl.meta["Referer"]
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            return []
        src = ""
        isM3u8 = False
        playerConfig = {}
        # current player: (function (o) {...})({"i": id, "u": ".../index.m3u8", "m": 0 = HLS / 1 = direct file, ...});
        cfgJson = self.cm.ph.getSearchGroups(data, r"""\)\s*\(\s*(\{\s*"i"\s*:.*?\})\s*\)\s*;""")[0]
        if cfgJson:
            try:
                cfg = json_loads(cfgJson)
                if isinstance(cfg, dict):
                    src = cfg.get("u") or ""
                    isM3u8 = not cfg.get("m") or ".m3u8" in src
            except Exception:
                printExc()
        if not src:
            # older player: window.__PCr = base64 JSON {"src": ".../index.m3u8", "typ": ..., "subs": [{src, srclang, label}]}
            pcr = self.cm.ph.getSearchGroups(data, r"""__PCr\s*=\s*['"]([A-Za-z0-9+/=_-]+)['"]""")[0]
            if pcr:
                try:
                    cfg = json_loads(ensure_str(base64.b64decode(pcr + "=" * (-len(pcr) % 4))))
                    if isinstance(cfg, dict):
                        playerConfig = cfg
                        src = cfg.get("src") or ""
                        isM3u8 = "mpegurl" in (cfg.get("typ") or "").lower() or ".m3u8" in src
                except Exception:
                    printExc()
        if not src:
            return []
        src = urljoin(baseUrl, src)
        # the CDN (y3l1.lol) answers 404 without the player page as Referer
        parsed = urlparse(baseUrl)
        meta = {"Referer": str(baseUrl), "Origin": "%s://%s" % (parsed.scheme, parsed.netloc), "User-Agent": HTTP_HEADER["User-Agent"]}
        subTracks = []
        for sub in playerConfig.get("subs") or []:
            if not isinstance(sub, dict) or not sub.get("src"):
                continue
            subUrl = urljoin(baseUrl, sub["src"])
            if self.cm.isValidUrl(subUrl):
                lang = sub.get("srclang") or ""
                subTracks.append({"title": sub.get("label") or lang, "url": subUrl, "lang": lang, "format": "srt" if subUrl.split("?", 1)[0].endswith(".srt") else "vtt"})
        if subTracks:
            meta["external_sub_tracks"] = subTracks
        if isM3u8:
            meta["iptv_proto"] = "m3u8"
            return getDirectM3U8Playlist(urlparser.decorateUrl(src, meta), checkExt=False, checkContent=True, sortWithMaxBitrate=99999999)
        return [{"name": "host44 mp4", "url": urlparser.decorateUrl(src, meta)}]

    def parserBITCHUTE(self, baseUrl):  # add 241026
        printDBG("parserBITCHUTE baseUrl[%s]" % baseUrl)
        videoId = self.cm.ph.getSearchGroups(baseUrl, r"bitchute\.com/(?:video|embed)/([A-Za-z0-9_-]+)")[0]
        if not videoId:
            return []
        HTTP_HEADER = self.cm.getDefaultHeader()
        sts, data = self.cm.getPage("https://www.bitchute.com/embed/%s/" % videoId, {"header": HTTP_HEADER})
        if not sts:
            return []
        url = self.cm.ph.getSearchGroups(data, r"""media_url\s*=\s*['"](https?://[^'"]+)['"]""")[0]
        if not url:
            return []
        return [{"name": "bitchute mp4", "url": urlparser.decorateUrl(url, {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": "https://www.bitchute.com/"})}]

    def parserVIDEA(self, baseUrl):  # add 180625
        printDBG("parserVIDEA baseUrl[%s]" % baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader()
        STATIC_SECRET = "xHb0ZvME5q8CBcoQi6AngerDu3FGO9fkUlwPmLVY_RTzj2hJIS4NasXWKy1td7p"
        pageParams = {"header": HTTP_HEADER, "collect_all_headers": True}

        def grabSlCookie(prev):
            m = re.search(r"\bsl=([^;\s]+)", self.cm.meta.get("set-cookie", ""))
            if m and m.group(1) != "deleted":
                return "sl=" + m.group(1)
            return prev

        videaXml = ""
        slCookie = ""
        for _retry in range(3):
            sts, data = self.cm.getPage(baseUrl, dict(pageParams))
            if not sts:
                return []
            slCookie = grabSlCookie(slCookie)
            url = baseUrl if "/player" in baseUrl else urljoin(baseUrl, re.search(r'<iframe.*?src="(/player\?[^"]+)"', data).group(1))
            sts, nonce = self.cm.getPage(url, dict(pageParams))
            if not sts:
                return []
            slCookie = grabSlCookie(slCookie)
            nonce = re.search(r'_xt\s*=\s*"([^"]+)"', nonce).group(1)
            l, s = nonce[:32], nonce[32:]
            result = "".join(s[i - (STATIC_SECRET.index(l[i]) - 31)] for i in range(32))
            query = parse_qs(urlparse(url).query)
            _s = random_seed(8)
            _t = result[:16]
            _param = "f=%s" % query["f"][0] if "f" in query else "v=%s" % query["v"][0]
            hurl = "https://%s/player/xml?platform=desktop&%s&_s=%s&_t=%s" % (urlparser.getDomain(baseUrl), _param, _s, _t)
            sts, videaXml = self.cm.getPage(hurl, dict(pageParams))
            if not sts:
                return []
            slCookie = grabSlCookie(slCookie)
            if not videaXml.startswith("<?xml"):
                key = result[16:] + _s + self.cm.meta.get("x-videa-xs", "")
                videaXml = rc4(videaXml, key)
            noembed = re.search(r'<error.*?"noembed".*?>\s*(.*?)\s*</error>', videaXml)
            if not noembed:
                break
            newUrl = noembed.group(1).strip().replace("&amp;", "&")
            if newUrl.startswith("//"):
                newUrl = "https:" + newUrl
            elif newUrl.startswith("/"):
                newUrl = urljoin(baseUrl, newUrl)
            if not newUrl.lower().startswith("http"):
                break
            printDBG("parserVIDEA noembed redirect -> [%s]" % newUrl)
            baseUrl = newUrl
        else:
            return []

        if not re.search(r"<video_source\b|<master_playlist_url>|<audio_source\b", videaXml):
            # fix 101026: an <error> answer (e.g. a removed or blocked video) gave no links without a word
            printDBG("parserVIDEA no sources, xml[%s]" % videaXml[:300])
            err = re.search(r"<error[^>]*>\s*(.*?)\s*</error>", videaXml, re.S)
            if err:
                SetIPTVPlayerLastHostError(re.sub(r"<[^>]+>", "", err.group(1)).strip())
            return []

        subTracks = []
        for block in re.findall(r"<subtitle\b[^>]*>", videaXml):
            src = self.cm.ph.getSearchGroups(block, r'src="([^"]+)"')[0].replace("&amp;", "&")
            lang = self.cm.ph.getSearchGroups(block, r'(?:title|lang|language)="([^"]+)"')[0]
            if not src:
                continue
            src = "https:" + src if src.startswith("//") else src
            subTracks.append({"title": lang, "url": src, "lang": lang or "und"})

        urltab = []
        for block in re.findall(r"<video_source\b[^>]*>[^<]*</video_source>", videaXml):
            label = self.cm.ph.getSearchGroups(block, r'name="([^"]+)"')[0]
            exp = self.cm.ph.getSearchGroups(block, r'exp="([^"]*)"')[0]
            url = self.cm.ph.getDataBeetwenMarkers(block, ">", "</video_source>", False)[1].replace("&amp;", "&")
            if not url:
                continue
            url = "https:" + url if url.startswith("//") else url
            if "md5=" not in url:
                hsh = re.search(r"<hash_value_%s>([^<]+)<" % re.escape(label), videaXml)
                if not hsh:
                    continue
                if not exp:
                    exp = self.cm.ph.getSearchGroups(url, r"expires=([0-9]+)")[0]
                url = "%s?md5=%s&expires=%s" % (url, hsh.group(1), exp)
            # the CDN paths carry no file extension (.../1.29.12.3456789.1)
            fmt = self.cm.ph.getSearchGroups(block, r'mimetype="video/([a-z0-9]+)"')[0] or "mp4"
            urltab.append({"name": label, "url": strwithmeta(url, {"iptv_format": fmt})})
        urltab.reverse()
        if not urltab:
            mhls = re.search(r"<master_playlist_url>([^<]+)", videaXml)
            if mhls:
                hlsUrl = mhls.group(1).strip().replace("&amp;", "&")
                hlsUrl = "https:" + hlsUrl if hlsUrl.startswith("//") else hlsUrl
                urltab.append({"name": "HLS", "url": strwithmeta(hlsUrl, {"iptv_proto": "m3u8"})})
        if not urltab:
            for block in re.findall(r"<audio_source\b[^>]*>[^<]*</audio_source>", videaXml):
                url = self.cm.ph.getDataBeetwenMarkers(block, ">", "</audio_source>", False)[1].replace("&amp;", "&")
                if not url:
                    continue
                url = "https:" + url if url.startswith("//") else url
                urltab.append({"name": "Audio", "url": url})
        try:
            autoQuality = config.plugins.iptvplayer.videa_quality.value
        except Exception:
            autoQuality = False
        if autoQuality and urltab:
            best_source = None
            best_quality = 0
            for source in urltab:
                match = re.search(r"(\d{3,4})\s*[pP]", source.get("name", ""))
                if match and int(match.group(1)) > best_quality:
                    best_quality = int(match.group(1))
                    best_source = source
            if best_source:
                printDBG("Videa: Auto quality selected [%s] - %sp" % (best_source.get("name", ""), best_quality))
                urltab = [best_source]
        extraMeta = {}
        if slCookie:
            extraMeta["Cookie"] = slCookie
        if subTracks:
            extraMeta["external_sub_tracks"] = subTracks
        if extraMeta:
            for item in urltab:
                item["url"] = strwithmeta(item["url"], extraMeta)
        return urltab

    def parserVIDZY(self, baseUrl):  # add 061026
        # vidzy (.cc / .live / .lol / .org): JW player whose source is a function call on a base64 string - the plain
        # m3u8 urls in the page are decoys (".../troll/master.m3u8"). Decoding: base64 -> reversed -> byte i XOR
        # ((K + i * M + H + BC) & 255) with K, M from "var kk=(K+i*M+H+BC)&255" (H: sum of the hostname's chars,
        # BC: width of a CSS calc() box); H + BC is found by trying the 256 values for a printable http(s):// url
        printDBG("parserVIDZY baseUrl[%s]" % baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader()
        referer = baseUrl.meta.get("Referer", "") if hasattr(baseUrl, "meta") else ""
        # the mirrors serve the same file ids; one of them may give the wait page or be down while another has the player
        # upd 281226: vidzy.cc and vidzy.lol answer 522 after 20 seconds, vidzy.org and vidzy.live play - a link to one
        # of the two is asked last, and no page request waits longer than 12 seconds
        pageUrls = [str(baseUrl)]
        for mirror in ("vidzy.org", "vidzy.live", "vidzy.cc"):
            mirrorUrl = re.sub(r"^(https?://)[^/]+", lambda m: m.group(1) + mirror, str(baseUrl))
            if mirrorUrl not in pageUrls:
                pageUrls.append(mirrorUrl)
        if urlparser.getDomain(baseUrl) in ("vidzy.cc", "vidzy.lol"):
            pageUrls.append(pageUrls.pop(0))
        streamUrl = waitPage = ""
        for pageUrl in pageUrls:
            host = urlparser.getDomain(pageUrl, False)
            HTTP_HEADER["Referer"] = referer or host
            sts, data = self.cm.getPage(pageUrl, {"header": HTTP_HEADER, "timeout": 12})
            if not sts:
                continue
            # upd 281226: video.js page with the stream in a variable: var TOK="..",EXP="..",
            # SRC="https:\/\/uNN.vidzy.org\/hls\/<code>\/master.m3u8?s=<TOK>&e=<EXP>" (_vidzySignedHls)
            src = self.cm.ph.getSearchGroups(data, r"""\bSRC\s*=\s*["'](https?:[^"']+)["']""")[0].replace("\\/", "/")
            if src and "/troll/" not in src:
                streamUrl = src
                break
            # upd 261026: the player now lists the stream as plain videojs sources ({src: ".../master.m3u8"}), the
            # "/troll/" urls stay decoys; the kk decoding below is kept for pages that still use it
            for src in re.findall(r"sources\s*:\s*\[\s*\{\s*src\s*:\s*[\"'](https?://[^\"']+)[\"']", data):
                if "/troll/" not in src:
                    streamUrl = src.replace("\\/", "/")
                    break
            if streamUrl:
                break
            for block in re.finditer(r"kk\s*=\s*\(\s*(0x[0-9a-fA-F]+|\d+)\s*\+\s*i\s*\*\s*(\d+)\s*\+\s*H\s*\+\s*BC\s*\)\s*&\s*255.*?\}\)\(\s*[\"']([A-Za-z0-9+/=]+)[\"']\s*\)", data, re.S):
                base = block.group(1)
                base, step = int(base, 16) if base[:2].lower() == "0x" else int(base), int(block.group(2))
                try:
                    encoded = bytearray(base64.b64decode(block.group(3)))[::-1]
                except Exception:
                    printExc()
                    continue
                for offset in range(256):
                    decoded = bytearray((c ^ ((base + i * step + offset) & 255)) for i, c in enumerate(encoded))
                    if decoded.startswith((b"https://", b"http://")) and all(32 < c < 127 for c in decoded):  # NOSONAR - a prefix test of the decoded url, no request over http
                        streamUrl = ensure_str(bytes(decoded))
                        break
                if streamUrl:
                    break
            if streamUrl:
                break
            if "location.reload" in data and "totalDuration" in data:
                # a wait page ("Chargement vidéo", reloads itself after 3 minutes) instead of the player
                waitPage = pageUrl
        if not streamUrl:
            if waitPage:
                SetIPTVPlayerLastHostError(_("It looks like some kind of protection. Try again later."))
            return []
        streamUrl = urlparser.decorateUrl(streamUrl, {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": host, "Origin": host[:-1]})
        if ".m3u8" not in streamUrl:
            return [{"name": "MP4", "url": streamUrl}]
        urltab = self._vidzySignedHls(streamUrl)
        if urltab:
            return urltab
        # fix 071026: the CDN answers 403 to OpenSSL clients (Python, pycurl and exteplayer3/ffmpeg on the box,
        # box log 07.10.) for the playlists and every segment - only a browser TLS fingerprint gets through.
        # With curl-impersonate on the box E2iPlayer downloads the segments itself (ImpersonateHLSDownloader,
        # buffering forced) and the player plays the growing file. Tried first: plain links would go to hlsdl /
        # the player and only give 403.
        urltab = getImpersonateM3U8Playlist(streamUrl, sortWithMaxBitrate=99999999)
        if not urltab:
            urltab = getDirectM3U8Playlist(streamUrl, checkContent=True, sortWithMaxBitrate=99999999)
        if not urltab:
            if curlimpersonate.getImpersonateBinary():
                SetIPTVPlayerLastHostError(_("%s blocks the connection of the receiver (HTTP 403). Please choose another server.") % "Vidzy")
            else:
                SetIPTVPlayerLastHostError(_("%s blocks the connection of the receiver (HTTP 403). It only plays with curl-impersonate installed on the receiver - otherwise please choose another server.") % "Vidzy")
        return urltab

    def _vidzySignedHls(self, streamUrl):
        # add 281226: .../hls/<code>/master.m3u8?s=<token>&e=<expiry> (about 4 hours): every request below the master
        # (variant, audio and subtitle playlists, segments, sub.vtt) needs the same ?s=&e= - the links in the
        # playlists are relative and carry none (403), the site's player adds it to each request. So: local media
        # playlists with absolute, signed segment links (as parserVIDSRC), played through the buffering. Films have
        # their sound as separate audio renditions -> one merge:// link per language (as parserPEESTREAM); series
        # episodes are one stream with sound. Returns [] for every other kind of link
        masterUrl = str(streamUrl)
        sig = masterUrl.split("?", 1)[1] if "?" in masterUrl else ""
        if "/hls/" not in masterUrl or not re.search(r"(?:^|&)s=", sig):
            return []
        meta = dict((key, streamUrl.meta[key]) for key in ("User-Agent", "Referer", "Origin") if streamUrl.meta.get(key))
        params = {"header": dict(meta, Accept="*/*")}

        def signed(url):
            return url if re.search(r"[?&]s=", url) else url + ("&" if "?" in url else "?") + sig

        def attrs(line):
            return dict((key, value.strip('"')) for key, value in re.findall(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)', line))

        def entries(data):
            return [x.strip() for x in data.splitlines() if x.strip() and not x.strip().startswith("#")]

        sts, master = self.cm.getPage(masterUrl, params)
        if not sts or "#EXTM3U" not in master:
            return []
        variants, audios, subs = [], [], []
        lines = master.splitlines()
        for idx, line in enumerate(lines):
            line = line.strip()
            if line.startswith("#EXT-X-MEDIA:"):
                item = attrs(line)
                if item.get("URI") and item.get("TYPE") in ("AUDIO", "SUBTITLES"):
                    (audios if item["TYPE"] == "AUDIO" else subs).append(item)
            elif line.startswith("#EXT-X-STREAM-INF"):
                item = attrs(line)
                uri = (entries("\n".join(lines[idx + 1:idx + 4])) or [""])[0]
                height = re.search(r"x(\d+)", item.get("RESOLUTION", ""))
                variant = (int(height.group(1)) if height else 0, int(item["BANDWIDTH"]) if item.get("BANDWIDTH", "").isdigit() else 0, urljoin(masterUrl, uri))
                if uri and variant not in variants:
                    variants.append(variant)
        if not variants and "#EXTINF" in master:
            variants.append((0, 0, masterUrl))
        variants.sort(reverse=True)
        fileId = re.sub(r"[^0-9A-Za-z]", "", masterUrl.split("?")[0].split("/hls/", 1)[1].split("/")[0])[-16:] or "hls"

        def localPlaylist(url, name):
            # the media playlist with absolute, signed links as a local file; "" when there is none
            sts, data = self.cm.getPage(signed(url), params)
            if not sts or "#EXTINF" not in data:
                return ""
            out = []
            for line in data.splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    line = signed(urljoin(url, line))
                elif 'URI="' in line:
                    line = re.sub(r'URI="([^"]+)"', lambda m: 'URI="%s"' % signed(urljoin(url, m.group(1))), line)
                out.append(line)
            path = GetTmpDir("vidzy_%s_%s.m3u8" % (fileId, name))
            try:
                with open(path, "wb") as f:
                    f.write(ensure_binary("\n".join(out) + "\n"))
            except Exception:
                printExc()
                return ""
            return path

        _removeOldPlaylists("vidzy_")
        audioFiles = []
        for idx, item in enumerate(audios):
            path = localPlaylist(urljoin(masterUrl, item["URI"]), "a%d" % idx)
            if path:
                audioFiles.append((path, item.get("LANGUAGE", ""), item.get("NAME") or item.get("LANGUAGE") or "audio %d" % (idx + 1)))
        if audios and not audioFiles:
            return []  # the video segments of such a master have no sound
        # each subtitle rendition is a playlist with one sub.vtt
        subTracks = []
        for item in subs[:12]:
            subUrl = urljoin(masterUrl, item["URI"])
            sts, data = self.cm.getPage(signed(subUrl), params)
            files = entries(data) if sts else []
            if len(files) == 1:
                subTracks.append({"title": item.get("NAME") or item.get("LANGUAGE") or "HLS", "lang": item.get("LANGUAGE", ""),
                                  "url": strwithmeta(signed(urljoin(subUrl, files[0])), meta), "format": "vtt"})
        partMeta = dict(meta, iptv_proto="m3u8", iptv_buffering="required")
        links = []
        for num, (height, bitrate, variantUrl) in enumerate(variants):
            videoPath = localPlaylist(variantUrl, "v%d" % num)
            if not videoPath:
                continue
            linkMeta = dict(partMeta)
            if bitrate:
                linkMeta["iptv_bitrate"] = bitrate
            if subTracks:
                linkMeta["external_sub_tracks"] = subTracks
            name = "vidzy %sp" % height if height else "vidzy HLS"
            if not audioFiles:
                links.append({"name": name, "url": urlparser.decorateUrl(videoPath, linkMeta)})
                continue
            for audioPath, lang, label in audioFiles:
                mergeMeta = dict(linkMeta)
                mergeMeta.update({"audio_url": strwithmeta(audioPath, partMeta), "video_url": strwithmeta(videoPath, partMeta), "ff_out_container": "mpegts",
                                  "iptv_audio_lang": lang, "iptv_audio_label": label})
                # a download takes the other languages along as further tracks of the file (FFMPEGDownloader)
                others = [{"url": x[0], "lang": x[1], "title": x[2]} for x in audioFiles if x[0] != audioPath]
                if others:
                    mergeMeta["iptv_extra_audios"] = others
                links.append({"name": "[%s] %s" % (label, name), "url": urlparser.decorateUrl("merge://audio_url|video_url", mergeMeta)})
        return links

    def parserSTREAMUP(self, baseUrl):  # fix 300426
        printDBG("parserSTREAMUP baseUrl[%s]" % baseUrl)
        urltab = []
        subTracks = []
        host = urlparser.getDomain(baseUrl, False)
        filecode = self.cm.ph.getSearchGroups(baseUrl, r"https:\/\/[a-zA-Z0-9.]+\/(?:e\/|v\/)?([A-Za-z0-9]+)")
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER["Referer"] = baseUrl
        HTTP_HEADER["Origin"] = host[:-1]
        post = json_dumps({"filecode": filecode[0], "device": "web"})
        sts, data = self.cm.getPage(host + "api/stream", {"header": HTTP_HEADER, "raw_post_data": True}, post)
        if not sts:
            return []
        try:
            # a dead strmup mirror redirects /api/stream to a parked domain that
            # answers 200 with a few bytes of HTML - don't crash on that
            data = json_loads(data)
        except Exception:
            printDBG("parserSTREAMUP non-JSON response - host down/parked?")
            return []
        url = data.get("streaming_url")
        if not url:
            # "Video not found" stands for a deleted file and for one still waiting for the encoder: its page tells them apart
            sts, page = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
            if sts and "<title>In Queue</title>" in page:
                SetIPTVPlayerLastHostError(_("The hoster is still processing this video. Please try again later."))
            elif data.get("error"):
                SetIPTVPlayerLastHostError(str(data["error"]))
            return []
        if isinstance(data.get("subtitles"), list):
            subTracks = [{"title": "", "url": sub.get("file_path"), "lang": sub.get("language")} for sub in data.get("subtitles", []) if sub.get("file_path") and sub.get("language")]
        if url:
            url = url.replace("\r", "").replace("\n", "")
            url = urlparser.decorateUrl(url, {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": host, "Origin": host[:-1], "external_sub_tracks": subTracks})
            if ".m3u8" in url:
                # 041026: vidara's CDN (*.97bf1.com) now serves the segments as seg_*.js
                urltab.extend(requireDownloaderForDisguisedHls(getDirectM3U8Playlist(url)))
            else:
                urltab.append({"name": "MP4", "url": url})
        return urltab

    def parserCHUNKZER(self, baseUrl):  # add 010127 - chunkzer.com (fenixsite)
        printDBG("parserCHUNKZER baseUrl[%s]" % baseUrl)
        # the page carries the signed master playlist as base64 in its Next.js data (JSON inside a JS string)
        host = urlparser.getDomain(baseUrl, False)
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER["Referer"] = getattr(baseUrl, "meta", {}).get("Referer", host)
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            return []
        data = data.replace('\\"', '"')
        try:
            src = ph.search(data, r'"src":"(aHR0c[0-9A-Za-z+/=_-]+)"')[0]
            url = ensure_str(base64.b64decode(src + "=" * (-len(src) % 4))) if src else ""
        except Exception:
            printExc()
            url = ""
        if not self.cm.isValidUrl(url):
            SetIPTVPlayerLastHostError(_("Video link not found."))
            return []
        subTracks = []
        try:
            for track in json_loads(ph.search(data, r'"captions":(\[[^\]]*\])')[0] or "[]"):
                if track.get("src"):
                    subTracks.append({"title": track.get("label", ""), "url": track["src"], "lang": track.get("lang", "")})
        except Exception:
            printExc()
        url = urlparser.decorateUrl(url, {"iptv_proto": "m3u8", "User-Agent": HTTP_HEADER["User-Agent"], "Referer": host, "external_sub_tracks": subTracks})
        return getDirectM3U8Playlist(url, checkExt=False, sortWithMaxBitrate=99999999)

    def parserFIRESTREAM(self, baseUrl):  # add 020926 - firestream.to (filmpalast/kinoger "Firestream HD")
        printDBG("parserFIRESTREAM baseUrl[%s]" % baseUrl)
        urltab = []
        host = urlparser.getDomain(baseUrl, False)
        mid = self.cm.ph.getSearchGroups(baseUrl, r"/(?:e|v)/([0-9A-Za-z_-]+)")[0]
        if mid == "":
            return []
        HTTP_HEADER = self.cm.getDefaultHeader()
        embedUrl = "%se/%s" % (host, mid)
        HTTP_HEADER["Referer"] = embedUrl
        sts, data = self.cm.getPage(embedUrl, {"header": HTTP_HEADER})
        if not sts:
            return []
        if self.cm.ph.getSearchGroups(data, r'"transferStatus"\s*:\s*"([^"]+)"')[0] in ("pending", "transferring"):
            # "Waiting for transfer": the API already gives a link, its file answers 404
            SetIPTVPlayerLastHostError(_("The hoster is still processing this video. Please try again later."))
            return []
        blob = self.cm.ph.getSearchGroups(data, r'id="token-blob"[^>]*>([^<]+)')[0].strip()
        if blob == "":
            return []
        postHeader = dict(HTTP_HEADER)
        postHeader.update({"Referer": embedUrl, "Origin": host[:-1], "Content-Type": "application/json"})
        sts, data = self.cm.getPage("%sapi/videos/%s/resolve" % (host, mid), {"header": postHeader, "raw_post_data": True}, json_dumps({"blob": blob}))
        if not sts:
            return []
        try:
            data = json_loads(data)
        except Exception:
            printExc()
            return []
        for key, name in (("signedVideoUrl", "HD"), ("signedVideoSdUrl", "SD")):
            url = data.get(key)
            if not url:
                continue
            if not url.startswith("http"):
                # the API now also answers with a path relative to the player host
                url = urljoin(host, url)
            meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": host, "Origin": host[:-1]}
            if ".m3u8" in url:
                # the CDN sends the (100+ KB) playlist chunked; exteplayer3 (oe-alliance, HLS with
                # multiple_requests=1) then reads it cut off in a segment name and ffmpeg 9 stops with
                # "Invalid data found" - hlsdl fetches it with curl (exteplayer3 188 reads it whole, box test 28.11.)
                meta.update({"iptv_proto": "m3u8", "iptv_buffering": "required", "iptv_buffering_reason": "chunkedpl"})
            url = urlparser.decorateUrl(url, meta)
            if ".m3u8" in url:
                # the variants are /playback/<id>/resource/<token> without ".m3u8": without variantCheck=False they lost
                # iptv_proto m3u8 and a buffered playback fetched the playlist with wget (exit 8)
                urltab.extend(getDirectM3U8Playlist(url, variantCheck=False))
            else:
                urltab.append({"name": name, "url": url})
        return urltab

    def parserPLAYMATE(self, baseUrl):  # add 020926 - playmate.to (filmpalast "Playmate HD")
        printDBG("parserPLAYMATE baseUrl[%s]" % baseUrl)
        urltab = []
        subTracks = []
        host = urlparser.getDomain(baseUrl, False)
        mid = self.cm.ph.getSearchGroups(baseUrl, r"/(?:watch|embed|e|v)/([0-9A-Za-z]+)")[0]
        if mid == "":
            return []
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER.update({"Referer": "%sembed/%s" % (host, mid), "Origin": host[:-1], "Content-Type": "application/json"})
        sts, data = self.cm.getPage("%sapi/s" % host, {"header": HTTP_HEADER, "raw_post_data": True}, json_dumps({"c": mid, "d": "web"}))
        if not sts:
            return []
        try:
            data = json_loads(data)
        except Exception:
            printExc()
            return []
        for sub in (data.get("kx") or []):
            surl = sub.get("sf") or sub.get("file") or ""
            if surl:
                subTracks.append({"title": "", "url": "https:" + surl if surl.startswith("//") else surl, "lang": sub.get("sl") or sub.get("label") or ""})
        url = data.get("sx")
        if not url:
            return []
        meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": host, "Origin": host[:-1], "external_sub_tracks": subTracks}
        if ".m3u8" in url or "/hls/" in url or url.split("?")[0].endswith(".txt"):
            # playmate's HLS master/variant playlists use a .txt extension AND the
            # segments are disguised as .css/.js/.woff (anti-adblock). exteplayer3's
            # ffmpeg refuses that ("Invalid data found"); hlsdl handles it
            meta["iptv_proto"] = "m3u8"
            meta["iptv_buffering"] = "required"
            urltab.append({"name": "HLS", "url": urlparser.decorateUrl(url, meta)})
        else:
            urltab.append({"name": "MP4", "url": urlparser.decorateUrl(url, meta)})
        return urltab

    def parserSHAREVIDEO(self, url):  # add 160925
        printDBG("parserSHAREVIDEO baseUrl[%s]" % url)
        HTTP_HEADER = self.cm.getDefaultHeader()
        host = urlparser.getDomain(url, False)
        sts, data = self.cm.getPage("%sapi/v1/videos/%s" % (host, url.split("/")[-1]), {"header": HTTP_HEADER})
        if not sts:
            return []
        urltab = []
        url = self.cm.ph.getSearchGroups(data, 'playlistUrl":"([^"]+)')[0]
        if url:
            url = urlparser.decorateUrl(url, {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": host, "Origin": host[:-1]})
            urltab.extend(getDirectM3U8Playlist(url))
        return urltab

    def parserIIMAG(self, baseUrl):  # add 211126
        printDBG("parserIIMAG baseUrl[%s]" % baseUrl)
        # iimag.top/embed2/?id=<url-encoded hoster url> (stardima "Lulustream"): a frame around the hoster page
        baseUrl = strwithmeta(baseUrl)
        inner = urllib_unquote(ph.search(baseUrl, r"[?&]id=([^&#]+)")[0])
        if not self.cm.isValidUrl(inner) or "iimag.top" in inner:
            return []
        return urlparser().getVideoLinkExt(strwithmeta(inner, {"Referer": urlparser.getDomain(baseUrl, False)}))

    def parserTRAKX(self, baseUrl):  # add 211126
        printDBG("parserTRAKX baseUrl[%s]" % baseUrl)
        # trakx.lol/<doodz|moon2|...>/newPlayer.php?id=<uuid> (cpasmieux): a redirect to the real hoster page
        # (playmogo.com = Dood, bysebuho.com = BYSE ...), which goes back to urlparser
        baseUrl = strwithmeta(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        HTTP_HEADER["Referer"] = baseUrl.meta.get("Referer", "https://www.cpasmieux.is/")
        # voe3/newPlayer.php (french-stream, 12.2026) -> a VOE mirror that hops through ~18 domains before the page,
        # more than pycurl follows on the box: the same file on voe.sx answers at once
        self.cm.getPage(baseUrl, {"header": HTTP_HEADER, "no_redirection": True})
        location = self.cm.meta.get("location", "")
        fileId = ph.search(location, r"^https?://[^/]+/e/([0-9a-z]+)$")[0]
        if fileId and getattr(urlparser().getParser(location), "__name__", "") == "parserVOESX":
            printDBG("parserTRAKX VOE mirror [%s] -> voe.sx" % location)
            return urlparser().getVideoLinkExt(strwithmeta("https://voe.sx/e/" + fileId, {"Referer": urlparser.getDomain(baseUrl, False)}))
        sts, _data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        landed = self.cm.meta.get("url", "") if sts else ""
        if not self.cm.isValidUrl(landed) or "trakx." in urlparser.getDomain(landed):
            printDBG("parserTRAKX no redirect [%s]" % landed)
            return []
        return urlparser().getVideoLinkExt(strwithmeta(landed, {"Referer": urlparser.getDomain(baseUrl, False)}))

    def parser2EMBED(self, baseUrl):  # add 211126
        printDBG("parser2EMBED baseUrl[%s]" % baseUrl)
        # 2embed.cc/embed/<tmdb|imdb> (filma365): the page (or its /embed/tt... frame) lists servers as go('<url>');
        # "swish?id=<id>" is a StreamWish file (parserJWPLAYER finds the live mirror), the others when urlparser knows them
        baseUrl = strwithmeta(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        HTTP_HEADER["Referer"] = baseUrl.meta.get("Referer", "https://www.2embed.cc/")
        pageUrl = str(baseUrl)
        servers = []
        for _step in range(2):
            sts, data = self.cm.getPage(pageUrl, {"header": HTTP_HEADER})
            if not sts:
                return []
            servers = re.findall(r"""go\(['"](https?://[^'"]+)['"]\)""", data)
            frame = ph.search(data, r"""<iframe[^>]+src=['"](https?://(?:www\.)?2embed\.[a-z]+/embed/[^'"]+)""")[0]
            if servers or not frame or frame == pageUrl:
                break
            HTTP_HEADER["Referer"], pageUrl = pageUrl, frame
        urltab = []
        for server in servers:
            swish = ph.search(server, r"/swish\?id=([0-9a-zA-Z]+)")[0]
            target = "https://streamwish.to/e/%s" % swish if swish else server
            if urlparser().getParser(target) is None:
                continue
            links = urlparser().getVideoLinkExt(strwithmeta(target, {"Referer": pageUrl}))
            for item in links:
                item["name"] = "%s %s" % ("StreamWish" if swish else urlparser.getDomain(server), item.get("name", ""))
            urltab.extend(links)
            if urltab:
                break  # the first server that plays - each further one costs a full resolve
        return urltab

    def parserEMBEDORIGIN(self, baseUrl):  # add 211126
        printDBG("parserEMBEDORIGIN baseUrl[%s]" % baseUrl)
        # embedorigin.cc/e/<id> (moflixstream, after ResolveURL streamorigin.py): the page is an app, its player asks
        # /app/v1/play/<id>?embed=1 -> "hls" (master: the audio is a separate rendition) / "mp4"; 404 {"message": "No file"}
        baseUrl = strwithmeta(baseUrl)
        fileId = ph.search(baseUrl, r"/(?:e|v|d)/([0-9a-zA-Z]+)")[0]
        if not fileId:
            return []
        domain = urlparser.getDomain(baseUrl, False)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        HTTP_HEADER.update({"Referer": domain, "Accept": "application/json"})
        sts, data = self.cm.getPage("%sapp/v1/play/%s?embed=1" % (domain, fileId), {"header": HTTP_HEADER})
        try:
            js = json_loads(data) if sts else {}
        except Exception:
            printExc()
            js = {}
        meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": domain, "Origin": domain[:-1]}
        subTracks = []
        for sub in js.get("subtitles") or []:
            surl = (sub.get("file") or sub.get("url") or sub.get("src") or "") if isinstance(sub, dict) else ""
            if self.cm.isValidUrl(surl):
                subTracks.append({"title": "", "url": surl, "lang": sub.get("label") or sub.get("lang") or ""})
        if subTracks:
            meta["external_sub_tracks"] = subTracks
        if self.cm.isValidUrl(js.get("hls", "")):
            # the audio is a separate rendition: getDirectM3U8Playlist pairs it with the video (merge links)
            links = getDirectM3U8Playlist(strwithmeta(js["hls"], meta), checkExt=False, checkContent=True, sortWithMaxBitrate=99999999)
            return links or [{"name": "HLS", "url": strwithmeta(js["hls"], dict(meta, iptv_proto="m3u8"))}]
        if self.cm.isValidUrl(js.get("mp4", "")):
            return [{"name": "MP4", "url": strwithmeta(js["mp4"], meta)}]
        if js.get("message"):
            SetIPTVPlayerLastHostError(str(js["message"]))
        return []

    def parserCONTENTST(self, baseUrl):  # add 211126
        printDBG("parserCONTENTST baseUrl[%s]" % baseUrl)
        # content.st/e/<id> (moflixstream, after ResolveURL content_st.py): the page has src:null, the address comes from
        # POST /x/k/<id> {"bc": ""} (the result of the client's ad-block check, empty = none) -> {"ok": true, "src": m3u8}
        baseUrl = strwithmeta(baseUrl)
        fileId = ph.search(baseUrl, r"/(?:e|v)/([0-9a-zA-Z]+)")[0]
        if not fileId:
            return []
        domain = urlparser.getDomain(baseUrl, False)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        HTTP_HEADER.update({"Referer": "%se/%s" % (domain, fileId), "Origin": domain[:-1], "Content-Type": "application/json", "Accept": "application/json"})
        sts, data = self.cm.getPage("%sx/k/%s" % (domain, fileId), {"header": HTTP_HEADER, "raw_post_data": True}, json_dumps({"bc": ""}))
        try:
            js = json_loads(data) if sts else {}
        except Exception:
            printExc()
            js = {}
        src = js.get("src", "") if js.get("ok") else ""
        if not self.cm.isValidUrl(src):
            return []
        meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": domain}
        links = getDirectM3U8Playlist(strwithmeta(src, meta), checkExt=False, checkContent=True, sortWithMaxBitrate=99999999)
        return links or [{"name": "HLS", "url": strwithmeta(src, dict(meta, iptv_proto="m3u8"))}]

    def parserSEENST(self, baseUrl):  # add 201226 (fenixsite)
        printDBG("parserSEENST baseUrl[%s]" % baseUrl)
        # seen.st/e/<id>: <script type="application/json" id="pl-cfg"> with "src" (signed cdn.seen.st HLS, valid 1 h,
        # no headers needed) and "subs" [{lang, label, src}]; a set "check" (Turnstile sitekey) locks the source
        baseUrl = strwithmeta(baseUrl)
        fileId = ph.search(baseUrl, r"/(?:e|d|v)/([0-9a-zA-Z]+)")[0]
        if not fileId:
            return []
        domain = urlparser.getDomain(baseUrl, False)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        HTTP_HEADER["Referer"] = baseUrl.meta.get("Referer", domain)
        sts, data = self.cm.getPage("%se/%s" % (domain, fileId), {"header": HTTP_HEADER})
        if not sts:
            return []
        try:
            cfg = json_loads(self.cm.ph.getSearchGroups(data, r'(?s)<script[^>]+id="pl-cfg"[^>]*>(.*?)</script>')[0] or "{}")
        except Exception:
            printExc()
            cfg = {}
        src = cfg.get("src") or ""
        if not self.cm.isValidUrl(src):
            SetIPTVPlayerLastHostError(_("%s cannot solve this type of captcha.") % "E2iPlayer" if cfg.get("check") else _("Video link not found."))
            return []
        subTracks = []
        for sub in cfg.get("subs") or []:
            if isinstance(sub, dict) and self.cm.isValidUrl(sub.get("src", "")):
                lang = sub.get("lang") or langCode(sub.get("label", "")) or "und"
                subTracks.append({"title": sub.get("label") or lang, "url": sub["src"], "lang": lang, "format": "vtt"})
        meta = {"User-Agent": HTTP_HEADER["User-Agent"]}
        if subTracks:
            meta["external_sub_tracks"] = subTracks
        links = getDirectM3U8Playlist(strwithmeta(src, meta), checkExt=False, checkContent=True, sortWithMaxBitrate=99999999)
        return links or [{"name": "HLS", "url": strwithmeta(src, dict(meta, iptv_proto="m3u8"))}]

    FILESUNNY_KEY_CHARS = (0x1D54A, 0x1D53C, 0x1D56E, 0x1D681, 0x1D53C, 0x1D683, 0x1D4DA, 0x1D4D4, 0x1D4E8, 0x1D7D9, 0x1D7DA, 0x1D7DB)
    FILESUNNY_IV_CHARS = (0x1F510, 0x1F5DD, 0x1F511, 0x1F6AA, 0x1F6E1, 0x26A1)

    def parserFILESUNNY(self, baseUrl):  # add 201226 (fenixsite)
        printDBG("parserFILESUNNY baseUrl[%s]" % baseUrl)
        # filesunny-play.com/<slug> (player app /assets/index-*.js): AES-128-CBC with a fixed key (hex of the code points of
        # 12 characters, cut to 32 digits) and an iv from the hex code points of 6 characters + the hex of the host name;
        # GET /api/stream/tracking?c=<hex(AES(slug))>&transport=body -> x-tracking / {"tracking": <hex>}, decrypted: {"stream":
        # {"hls": master.txt (fMP4 with .woff segments), "tiktok"/"tiktok_alt": TS behind a BMP head, "direct"}}
        baseUrl = strwithmeta(baseUrl)
        host = urlparser.getDomain(baseUrl)
        slug = ph.search(baseUrl, r"https?://[^/]+/(?:e/|v/)?([0-9a-zA-Z]+)/?(?:[?#]|$)")[0]
        if not slug:
            return []
        key = unhexlify("".join("%x" % c for c in self.FILESUNNY_KEY_CHARS)[:32])
        iv = unhexlify(("".join("%x" % c for c in self.FILESUNNY_IV_CHARS) + ensure_str(hexlify(ensure_binary(host))))[:32].ljust(32, "0"))
        encrypter = pyaes.Encrypter(pyaes.AESModeOfOperationCBC(key, iv))
        token = ensure_str(hexlify(encrypter.feed(ensure_binary(slug)) + encrypter.feed()))
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        HTTP_HEADER.update({"Referer": "https://%s/%s" % (host, slug), "Accept": "application/json, text/plain, */*"})
        # the answer: 204 with the header x-tracking (20.12.), or a JSON body {"tracking": ...}
        params = {"header": HTTP_HEADER, "collect_all_headers": True, "ignore_http_code_ranges": [(204, 204)]}
        sts, data = self.cm.getPage("https://%s/api/stream/tracking?c=%s&transport=body" % (host, token), params)
        if not sts:
            return []
        try:
            decrypter = pyaes.Decrypter(pyaes.AESModeOfOperationCBC(key, iv))
            tracking = (getattr(data, "meta", None) or self.cm.meta or {}).get("x-tracking") or json_loads(data)["tracking"]
            tracking = unhexlify(tracking)
            stream = json_loads(ensure_str(decrypter.feed(tracking) + decrypter.feed())).get("stream") or {}
        except Exception:
            printExc()
            stream = {}
        meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": "https://%s/" % host}
        # the player's own order is tiktok first; "hls" has plain fMP4 data (only the names are disguised)
        for kind in ("hls", "tiktok", "tiktok_alt"):
            url = stream.get(kind) or ""
            if not self.cm.isValidUrl(url):
                continue
            links = requireDownloaderForDisguisedHls(getDirectM3U8Playlist(strwithmeta(url, meta), checkExt=False, checkContent=True, sortWithMaxBitrate=99999999))
            if links:
                return links
        direct = stream.get("direct")
        for url in direct if isinstance(direct, list) else [direct]:
            if isinstance(url, dict):
                url = url.get("url") or url.get("file") or ""
            if self.cm.isValidUrl(url or ""):
                return [{"name": "MP4", "url": strwithmeta(url, meta)}]
        SetIPTVPlayerLastHostError(_("Video link not found."))
        return []

    def parserWEXIOSTREAM(self, baseUrl):  # add 201226 (fenixsite)
        printDBG("parserWEXIOSTREAM baseUrl[%s]" % baseUrl)
        # wexiostream.com/e/<id> (Next.js player): the page (Referer = the embedding site) has "source": {"origin", "token"};
        # POST api/media/<id>/watch-sessions -> session_id, page_view_id, embed_context_token; POST .../<session>/playback-grant
        # (X-Embed-Context) -> hls_url. Its token runs out after 10 minutes (403 for every later segment, the web player
        # asks a new grant): buffered, the downloader fetches the whole video at full speed before that
        import uuid
        baseUrl = strwithmeta(baseUrl)
        mediaId = ph.search(baseUrl, r"/(?:e|v|embed)/([0-9a-zA-Z_-]+)")[0]
        if not mediaId:
            return []
        domain = urlparser.getDomain(baseUrl, False)
        embedUrl = "%se/%s" % (domain, mediaId)
        referer = baseUrl.meta.get("Referer", "")
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        if referer:
            HTTP_HEADER["Referer"] = referer
        sts, data = self.cm.getPage(embedUrl, {"header": HTTP_HEADER})
        if not sts:
            return []
        origin, token = ph.search(data, r'\\"source\\":\{\\"origin\\":\\"([^\\"]*)\\",\\"token\\":\\"([^\\"]+)\\"')[:2]
        if not origin:
            origin = referer.rstrip("/")
        apiHeader = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": embedUrl, "Origin": domain[:-1], "Accept": "application/json",
                     "Content-Type": "application/json", "Idempotency-Key": str(uuid.uuid4())}
        post = {"schema_version": 1, "page_view_id": str(uuid.uuid4()), "surface": "embed", "source_origin": origin,
                "source_kind": "entry_referrer" if token else "unknown", "entry_source_token": token}
        sts, data = self.cm.getPage("%sapi/media/%s/watch-sessions" % (domain, mediaId), {"header": apiHeader, "raw_post_data": True}, json_dumps(post))
        try:
            session = json_loads(data) if sts else {}
        except Exception:
            printExc()
            session = {}
        if not session.get("playback_grant_available") or not session.get("session_id"):
            printDBG("parserWEXIOSTREAM no grant: state[%s] reason[%s]" % (session.get("state"), session.get("reason_code")))
            SetIPTVPlayerLastHostError(_("Video link not found."))
            return []
        apiHeader.update({"X-Embed-Context": session.get("embed_context_token", ""), "Idempotency-Key": str(uuid.uuid4())})
        post = {"schema_version": 1, "page_view_id": session.get("page_view_id") or post["page_view_id"], "surface": "embed"}
        sts, data = self.cm.getPage("%sapi/media/%s/watch-sessions/%s/playback-grant" % (domain, mediaId, session["session_id"]), {"header": apiHeader, "raw_post_data": True}, json_dumps(post))
        try:
            hlsUrl = json_loads(data).get("hls_url", "") if sts else ""
        except Exception:
            printExc()
            hlsUrl = ""
        if not self.cm.isValidUrl(hlsUrl):
            SetIPTVPlayerLastHostError(_("Video link not found."))
            return []
        meta = {"User-Agent": HTTP_HEADER["User-Agent"]}
        links = getDirectM3U8Playlist(strwithmeta(hlsUrl, meta), checkExt=False, checkContent=True, sortWithMaxBitrate=99999999) or \
            [{"name": "HLS", "url": strwithmeta(hlsUrl, dict(meta, iptv_proto="m3u8"))}]
        # its H.264 says level 6.0 (720p50): the box decoders keep the last picture, the buffering copy by ffmpeg
        # (also without a second audio track) marks it 4.2
        for item in links:
            item["url"] = strwithmeta(item["url"], dict(getattr(item["url"], "meta", {}), iptv_buffering="required", iptv_use_ffmpeg=True, iptv_h264_level="4.2"))
        return links

    def parserANIME4UP(self, baseUrl):  # add 111226 (anime4up's own player, host_name "anime4up" - its domain changes)
        # <player>/Anime4up-S<n>/mal/<mal id>/<episode>/sub/ (Referer: the anime site): let streamUrl = "<HLS master>?token=..";
        # const tracks = [{"file": .vtt, "srclang": .., "label": ..}]
        printDBG("parserANIME4UP baseUrl[%s]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        HTTP_HEADER["Referer"] = baseUrl.meta.get("Referer", "")
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        stream = self.cm.ph.getSearchGroups(data, r'streamUrl\s*=\s*"(https?://[^"]+)"')[0] if sts else ""
        if not stream:
            SetIPTVPlayerLastHostError(_("Video link not found."))
            return []
        subTracks = []
        try:
            for track in json_loads(self.cm.ph.getSearchGroups(data, r"(?s)\btracks\s*=\s*(\[.*?\]);")[0] or "[]"):
                if isinstance(track, dict) and self.cm.isValidUrl(track.get("file", "")):
                    lang = track.get("srclang") or langCode(track.get("label", "")) or "ar"
                    subTracks.append({"title": track.get("label") or lang, "url": track["file"], "lang": lang, "format": "vtt"})
        except Exception:
            printExc()
        meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Accept": "application/vnd.apple.mpegurl, application/x-mpegURL, */*"}
        if subTracks:
            meta["external_sub_tracks"] = subTracks
        # the playlist has no .m3u8 name (/?token=..), its variants are tokens of their own
        links = getDirectM3U8Playlist(strwithmeta(stream, meta), checkExt=False, checkContent=True, sortWithMaxBitrate=99999999)
        if not links:
            links = [{"name": "HLS", "url": strwithmeta(stream, meta)}]
        for item in links:
            # the variants are /?token=.. too - without this they count as plain https files
            item["url"] = strwithmeta(item["url"], dict(getattr(item["url"], "meta", {}), iptv_proto="m3u8"))
        # so are the segments: exteplayer3's ffmpeg refuses them ("Invalid data found", box log) - via hlsdl
        return requireDownloaderForDisguisedHls(links)

    def parserANDROMEDANS(self, baseUrl):  # add 051226
        printDBG("parserANDROMEDANS baseUrl[%s]" % baseUrl)
        # iframe.andromedans.live/e/<id> (megakino): a Nuxt page, its payload holds the master.m3u8 of
        # stream.andromedans.live (plain HLS, TS segments, no header check)
        baseUrl = strwithmeta(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        HTTP_HEADER["Referer"] = baseUrl.meta.get("Referer", baseUrl)
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            return []
        master = ph.search(data.replace("\\u002F", "/"), r'''"(https?://[^"]+?/master\.m3u8[^"]*)"''')[0]
        if not master:
            return []
        domain = urlparser.getDomain(baseUrl, False)
        meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": domain, "Origin": domain[:-1], "iptv_proto": "m3u8"}
        links = getDirectM3U8Playlist(strwithmeta(master, meta), checkExt=False, checkContent=True, sortWithMaxBitrate=99999999)
        return links or [{"name": "HLS", "url": strwithmeta(master, meta)}]

    def parserVIDHLS(self, baseUrl):  # add 051226 (from hostmoviztime)
        printDBG("parserVIDHLS baseUrl[%s]" % baseUrl)
        # vidhls.com/player/index.php?data=<hash> (moviztime; embed.hamml.com answers with a 302 to it), a FirePlayer:
        # FirePlayer(vhash, {"hostList": {"17": ["cdn.host"]}, "videoServer": "17", "videoUrl": "/cdn/hls/<id>/master.txt"})
        # - the playlist is served under /cdn/down/; the data links expire soon after the site handed them out
        baseUrl = strwithmeta(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        if baseUrl.meta.get("Referer"):
            HTTP_HEADER["Referer"] = baseUrl.meta["Referer"]
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            return []
        raw = ph.search(data, r"FirePlayer\(\s*vhash\s*,\s*(\{.*?\})\s*,\s*(?:false|true)\s*\)")[0]
        try:
            config = json_loads(raw) if raw else {}
        except Exception:
            printExc()
            config = {}
        path = config.get("videoUrl", "")
        hosts = (config.get("hostList") or {}).get(str(config.get("videoServer", ""))) or []
        cdn = hosts[0].split(" ")[0].strip() if hosts else ""
        if not path or not cdn:
            return []
        hlsUrl = "https://%s%s" % (cdn, path.replace("/cdn/hls/", "/cdn/down/"))
        meta = {"iptv_proto": "m3u8", "User-Agent": HTTP_HEADER["User-Agent"], "Referer": "https://vidhls.com/", "Origin": "https://vidhls.com"}
        links = getDirectM3U8Playlist(strwithmeta(hlsUrl, meta), checkExt=False, checkContent=True, sortWithMaxBitrate=99999999)
        # the variant playlists end in .txt: without iptv_proto "m3u8" exteplayer3 takes them for a file and ends at once
        for item in links:
            item["url"] = strwithmeta(item["url"], dict(getattr(item["url"], "meta", {}), iptv_proto="m3u8"))
        # the segments are named *.jpg (TS inside) - exteplayer3's ffmpeg refuses them, hlsdl plays them
        return requireDownloaderForDisguisedHls(links)

    # add 211126: StreamWish's new player (vsembed.com/<id>, turboembed.com/<id>); its index-*.js "simpleCrypto":
    # AES-CBC, key = hex code points of these letters (cut to 32 hex digits, so the day number it appends never
    # counts), IV = hex code points of the emojis + the host name as hex, cut / padded to 32 hex digits
    VSEMBED_KEY_CHARS = (0x1D54A, 0x1D53C, 0x1D56E, 0x1D681, 0x1D53C, 0x1D683, 0x1D4DA, 0x1D4D4, 0x1D4E8, 0x1D7D9, 0x1D7DA, 0x1D7DB)
    VSEMBED_SALT_CHARS = (0x1F510, 0x1F5DD, 0x1F511, 0x1F6AA, 0x1F6E1, 0x26A1)
    VSEMBED_HOSTS = ("vsembed.com", "turboembed.com")

    def parserVSEMBED(self, baseUrl):  # add 211126
        printDBG("parserVSEMBED baseUrl[%s]" % baseUrl)
        # the page is an app; GET /api/stream/tracking?c=<id encrypted> answers 204 with the encrypted JSON in the
        # "x-tracking" header: {"stream": {"hls": master, "tiktok": master (segments as PNG on the TikTok CDN), ...}}
        baseUrl = strwithmeta(baseUrl)
        m = re.search(r"//(?:www\.)?([^/]+)/(?:e/)?([0-9a-zA-Z]+)(?:[/?#.]|$)", baseUrl)
        if not m:
            return []
        host, fileId = m.group(1).lower(), m.group(2)
        key = unhexlify(("".join("%x" % c for c in self.VSEMBED_KEY_CHARS))[:32].ljust(32, "0"))
        iv = unhexlify(("".join("%x" % c for c in self.VSEMBED_SALT_CHARS) + hexlify(ensure_binary(host)).decode())[:32].ljust(32, "0"))
        encrypter = pyaes.Encrypter(pyaes.AESModeOfOperationCBC(key, iv))
        token = hexlify(encrypter.feed(ensure_binary(fileId)) + encrypter.feed()).decode()
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        HTTP_HEADER["Referer"] = "https://%s/%s" % (host, fileId)
        trackingUrl = "https://%s/api/stream/tracking?c=%s&ld=1" % (host, token)
        self.cm.getPage(trackingUrl, {"header": HTTP_HEADER, "collect_all_headers": True})
        # fix 211126: the answer is a 204 without a body - pycurl on the box reports sts False for it (box log), the
        # header is in the metadata all the same; only taken when the metadata belong to this request
        tracking = self.cm.meta.get("x-tracking", "") if self.cm.meta.get("url", "").startswith("https://%s/api/stream/tracking" % host) else ""
        try:
            decrypter = pyaes.Decrypter(pyaes.AESModeOfOperationCBC(key, iv))
            js = json_loads((decrypter.feed(unhexlify(tracking)) + decrypter.feed()).decode("utf-8")) if tracking else {}
        except Exception:
            printExc()
            js = {}
        stream = js.get("stream") or {}
        meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": "https://%s/" % host, "Origin": "https://%s" % host}
        urltab = []
        # the segments are disguised (.woff2 fMP4 / PNG-wrapped TS) - like playmate they need the HLS buffering (hlsdl),
        # the .woff2 one not with exteplayer3 188 (see below)
        for key_, name in (("hls", "HLS"), ("tiktok", "HLS (TikTok CDN)"), ("direct", "MP4")):
            src = stream.get(key_, "")
            if not self.cm.isValidUrl(src):
                continue
            if key_ == "direct":
                urltab.append({"name": name, "url": strwithmeta(src, meta)})
                continue
            # the master itself: its playlists end in .txt (no m3u8 by extension) and the audio is a separate
            # rendition the player picks from the master
            # fix 211126: always buffered - exteplayer3 alone ends at once (code 10, box test); the master has no
            # segments for requireDownloaderForDisguisedHls() to look at. The "hls" one (fMP4 named .woff2) plays directly
            # with exteplayer3 188 ("hlsseg" & 1, box test 28.11., the same engine as the xtapes vp player); the TikTok
            # one stays buffered (TS inside PNG pictures)
            itemMeta = dict(meta, iptv_proto="m3u8", iptv_buffering="required")
            if key_ == "hls":
                itemMeta["iptv_buffering_reason"] = "hlsseg1"
            urltab.append({"name": name, "url": strwithmeta(src, itemMeta)})
        if not urltab:
            printDBG("parserVSEMBED no stream (tracking %d chars)" % len(tracking))
            if "/e/" in baseUrl and not baseUrl.meta.get("vsembed_from_mirror"):
                # older turboembed.com/e/<id> links: a plain StreamWish JW page
                return self.parserJWPLAYER(baseUrl)
        return urltab

    def parserRUTUBE(self, baseUrl):  # add 201126
        printDBG("parserRUTUBE baseUrl[%s]" % baseUrl)
        # rutube.ru/video/<id>/, /play/embed/<id>, /shorts/<id>, /video/private/<id>/?p=<key> (ritsatv, geoarabic):
        # the player options API gives the HLS master (video_balancer) or, for a live channel, live_streams
        baseUrl = strwithmeta(baseUrl)
        videoId = ph.search(baseUrl, r"rutube\.ru/(?:play/embed|video(?:/private)?|shorts)/([0-9a-zA-Z]+)")[0]
        if not videoId:
            return []
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER["Referer"] = baseUrl.meta.get("Referer", "https://rutube.ru/")
        apiUrl = "https://rutube.ru/api/play/options/%s/?format=json&no_404=true" % videoId
        key = ph.search(baseUrl, r"[?&]p=([^&#]+)")[0]
        if key:
            apiUrl += "&p=" + key
        sts, data = self.cm.getPage(apiUrl, {"header": HTTP_HEADER})
        try:
            js = json_loads(data) if sts else {}
        except Exception:
            printExc()
            js = {}
        hls = (js.get("video_balancer") or {}).get("m3u8", "")
        if not hls:
            for item in (js.get("live_streams") or {}).get("hls") or []:
                hls = item.get("url", "")
                if hls:
                    break
        if not self.cm.isValidUrl(hls):
            # e.g. {"detail": {"languages": [{"lang": "eng", "title": "Incorrect link"}, ...]}}
            detail = js.get("detail")
            msg = [lang.get("title", "") for lang in detail.get("languages") or [] if lang.get("lang") == "eng"] if isinstance(detail, dict) else []
            SetIPTVPlayerLastHostError(msg[0] if msg and msg[0] else _("No stream available"))
            return []
        meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": "https://rutube.ru/", "Origin": "https://rutube.ru"}
        return getDirectM3U8Playlist(urlparser.decorateUrl(hls, meta), checkContent=True, sortWithMaxBitrate=99999999)

    BYSE_ROBOT_CLIP = "tcwq6wwwoibh"  # the 30 s clip Byse sends instead of every video when it takes us for a bot
    BYSE_ACCESS = {}  # parserBYSE: player domain -> (valid until, fingerprint, captcha token)

    def parserBYSE(self, baseUrl):  # fix 240826 - captcha/proof-of-work challenge support
        UA = "Mozilla/5.0 (Linux; Android 10; TX6s) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/137.0.0.0 Mobile Safari/537.36"

        def fp(x, y, z):  # thx Gujal00
            v_id = hexlify(urandom(x)).decode()
            d_id = hexlify(urandom(x)).decode()
            ctime = int(time.time())
            t_data = {"viewer_id": v_id, "device_id": d_id, "confidence": round(uniform(y, z), 2), "iat": ctime, "exp": ctime + 600}
            t_bdata = b64urlEncode(json_dumps(t_data), strip=True)
            t_sig = b64urlEncode(sha256(t_bdata.encode()).digest(), strip=True)
            token = "{0}.{1}".format(t_bdata, t_sig)
            t_data.update({"token": token})
            t_data.pop("iat")
            t_data.pop("exp")
            return {"fingerprint": t_data}

        def ft(e):
            t = e.replace("-", "+").replace("_", "/")
            r = 0 if len(t) % 4 == 0 else 4 - len(t) % 4
            n = t + "=" * r
            return base64.b64decode(n)

        def xn(e, v):
            if v:
                v = int(v)
                if 0 < v <= len(e):
                    e = [e[v - 1], e[len(e) - v]]
            t = list(map(ft, e))
            return b"".join(t)

        def fh(v):
            return b64urlEncode(sha256(str(v).encode("ascii")).digest(), strip=True)

        def wn(challenge):
            sk = ECDSA_SigningKey.generate(curve=ECDSA_NIST256p, hashfunc=sha256)
            vk = sk.verifying_key.to_string()
            nonce = str(challenge.get("nonce") or "")
            signature = sk.sign(nonce.encode(), hashfunc=sha256)
            pub = {"crv": "P-256", "ext": True, "key_ops": ["verify"], "kty": "EC", "x": b64urlEncode(vk[:32], strip=True), "y": b64urlEncode(vk[32:], strip=True)}
            r = uniform(0, 1)
            return {
                # fix 010127: without "purpose" and client.environment (assets/pow-*.js: Xr/pr) the api no longer
                # answers 403 but hands out a 30 second decoy clip instead of the video - the same one for every
                # id (.../hls2/04/12930/tcwq6wwwoibh_x/, f=64652277), so the player looked like it worked. Only
                # client.environment decides it; the player's "watch" extras rl/Fe and rs/dr(nonce) are not
                # checked (tested 01.01.2027) and are left out on purpose: rl is a build constant of the player
                # release, and a stale one is worse than none should byse start verifying it.
                # environment is what a clean browser reports: wd = navigator.webdriver, gl / pt = number of
                # automation traces in window/document and of patched prototype getters (0 when untouched),
                # pf = navigator.platform, ow / oh = outer window size, av = can play avc1, sc = secure context,
                # wk = user agent and platform as seen inside a web worker (must match the ones above).
                "purpose": "watch",
                "viewer_id": "", "device_id": "", "challenge_id": challenge.get("challenge_id", ""), "nonce": nonce,
                "signature": b64urlEncode(signature, strip=True), "public_key": pub,
                "client": {
                    "user_agent": UA, "architecture": "arm", "bitness": "32", "platform": "Android", "platform_version": "10.0.0",
                    "model": "TX6s", "ua_full_version": "137.0.7337.0",
                    "brand_full_versions": [{"brand": "Chromium", "version": "137.0.7337.0"}],
                    "pixel_ratio": 1, "screen_width": 1280, "screen_height": 720, "color_depth": 24,
                    "languages": ["en-US"], "timezone": "America/New_York", "hardware_concurrency": 4, "device_memory": 2,
                    "touch_points": 1, "webgl_vendor": "Google Inc. (ARM)", "webgl_renderer": "ANGLE (ARM, Mali-G31 MP2, OpenGL ES 3.2)",
                    "canvas_hash": fh(r), "audio_hash": fh(r + 1), "webgl_params_hash": fh(r + 2), "fonts_hash": fh(r + 3), "codecs_hash": fh(r + 4),
                    "media_devices": "ai1ao1vi4", "pointer_type": "coarse",
                    "extra": {"vendor": "Google Inc.", "appVersion": UA[len("Mozilla/"):]},
                    "environment": {"wd": "false", "gl": 0, "pt": 0, "pf": "Linux armv8l", "ow": 1280, "oh": 720,
                                    "av": True, "sc": True, "wk": {"ua": UA, "pf": "Linux armv8l"}},
                },
                "storage": {}, "attributes": {"entropy": "high"},
            }

        # Proof of work of the player (assets/pow-*.js: gr/wr/Er): find a counter s so that the custom
        # (in-process fallback of scripts/bysepow.py: keep powBytes/grAbsorb/gr identical, tests/test_bysepow.py)
        # 512-word ChaCha-style hash of "<pow_nonce>:<s>" starts with pow_difficulty zero bits. Pure Python
        # is ~100x slower than the browser, so the solver is written flat: the ChaCha quarter round (ye) is
        # inlined on local variables (no function calls or list writes per round), the constant
        # "<pow_nonce>:" prefix is absorbed only once, and gr() stops at the first non-zero output word.
        def powBytes(s):
            # like the player's yr(): one byte per char code (& 255); a list behaves the same on py2 and py3
            return [ord(ch) & 255 for ch in s]

        def grAbsorb(data, state=(1779033703, 3144134277, 1013904242, 2773480762)):
            M = 0xFFFFFFFF
            a, b, c, d = state
            for i in data:
                a = (a + i) & M
                a = ((a << 7) | (a >> 25)) & M
                a = (a + b) & M
                d ^= a
                d = ((d << 16) | (d >> 16)) & M
                c = (c + d) & M
                b ^= c
                b = ((b << 12) | (b >> 20)) & M
                a = (a + b) & M
                d ^= a
                d = ((d << 8) | (d >> 24)) & M
                c = (c + d) & M
                b ^= c
                b = ((b << 7) | (b >> 25)) & M
            return a, b, c, d

        def gr(state, tail):
            # number of leading zero bits of the player's gr() hash of (absorbed prefix + tail), same as
            # wr(gr()) in the player JS; the eight output words are only computed until one is non-zero
            M = 0xFFFFFFFF
            a, b, c, d = grAbsorb(tail, state)
            for _i in range(8):
                a = (a + b) & M
                d ^= a
                d = ((d << 16) | (d >> 16)) & M
                c = (c + d) & M
                b ^= c
                b = ((b << 12) | (b >> 20)) & M
                a = (a + b) & M
                d ^= a
                d = ((d << 8) | (d >> 24)) & M
                c = (c + d) & M
                b ^= c
                b = ((b << 7) | (b >> 25)) & M
            r = [0] * 512
            for i in range(512):
                a = (a + b) & M
                d ^= a
                d = ((d << 16) | (d >> 16)) & M
                c = (c + d) & M
                b ^= c
                b = ((b << 12) | (b >> 20)) & M
                a = (a + b) & M
                d ^= a
                d = ((d << 8) | (d >> 24)) & M
                c = (c + d) & M
                b ^= c
                b = ((b << 7) | (b >> 25)) & M
                r[i] = a ^ c
            for _i in range(2):
                for s in range(512):
                    x = r[s]
                    x = (x + r[x & 511]) & M
                    x = ((x << 13) | (x >> 19)) & M
                    x ^= (r[(s + 1) & 511] * 2654435761) & M
                    r[s] = x
                    a ^= x
                    a = (a + b) & M
                    d ^= a
                    d = ((d << 16) | (d >> 16)) & M
                    c = (c + d) & M
                    b ^= c
                    b = ((b << 12) | (b >> 20)) & M
                    a = (a + b) & M
                    d ^= a
                    d = ((d << 8) | (d >> 24)) & M
                    c = (c + d) & M
                    b ^= c
                    b = ((b << 7) | (b >> 25)) & M
            zeros = 0
            for i in range(0, 512, 64):
                a = (a + b) & M
                d ^= a
                d = ((d << 16) | (d >> 16)) & M
                c = (c + d) & M
                b ^= c
                b = ((b << 12) | (b >> 20)) & M
                a = (a + b) & M
                d ^= a
                d = ((d << 8) | (d >> 24)) & M
                c = (c + d) & M
                b ^= c
                b = ((b << 7) | (b >> 25)) & M
                s = a
                for x in r[i:i + 64]:
                    s = (s + x) & M
                    s = ((s << 5) | (s >> 27)) & M
                    s ^= (x * 2246822519) & M
                s ^= c
                if s:
                    return zeros + 32 - s.bit_length()
                zeros += 32
            return zeros

        def er(t, e, timeout, progress=None):
            # returns (solution or None, hashes tried); the time limit is checked every 16 hashes
            # (a few seconds at most even on a slow ARM box); progress(seconds) about once a second
            if e <= 0:
                return "0", 0
            state = grAbsorb(powBytes(t + ":"))
            start = shown = time.time()
            s = 0
            while True:
                for _i in range(16):
                    if gr(state, powBytes(str(s))) >= e:
                        return str(s), s + 1
                    s += 1
                now = time.time()
                if now - start > timeout:
                    return None, s
                if progress and now - shown >= 1.0:
                    shown = now
                    progress(int(now - start))

        def powProgress(seconds):
            # add 101026: the loading line tells why the start takes so long (up to a few minutes on a box);
            # a framework without the status line (zadmario) just waits
            notify = GetIPTVNotify()
            if hasattr(notify, "setStatus"):
                notify.setStatus("%s\n%s" % (_("Loading"), _("%s: decrypting the stream, this can take a while (%d s)") % ("Byse", seconds)))

        def statusCode(data, sts):
            try:
                code = getattr(data, "meta", {}).get("status_code")
                if code:
                    return code
            except Exception:
                pass
            return 200 if sts else 0

        def tryJson(data):
            try:
                return json_loads(data)
            except Exception:
                return None

        def cpuCores():
            try:
                with open("/proc/cpuinfo") as f:
                    return len(re.findall(r"(?m)^processor\s*:", f.read()))
            except Exception:
                return 1

        def erParallel(t, e, timeout, progress=None):
            # add 241026: the same search in one scripts/bysepow.py process per core (Python threads would
            # share one core because of the GIL), worker k tries k, k+n, k+2n, ...; returns (solution or
            # None, workers) - workers 0: not started or all failed, the caller solves in-process then
            cores = min(4, cpuCores())
            # add 251026: "e2ipow byse" of e2iplayer-deps (same arguments and output) is about 100x faster,
            # worth it on one core too
            command = [Which("e2ipow"), "byse"]
            if not command[0]:
                script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "bysepow.py")
                if not os.path.isfile(script):
                    script += "c"
                python = ""
                for name in ("python", "python2") if isPY2() else ("python3", "python"):
                    python = Which(name)
                    if python:
                        break
                if cores < 2 or not python or not os.path.isfile(script):
                    return None, 0
                command = [python, script]
            printDBG("parserBYSE proof of work: %s, %d workers" % (" ".join(command), cores))
            procs = []
            failed = 0
            try:
                for k in range(cores):
                    procs.append(subprocess.Popen(command + [t, str(e), str(k), str(cores), "%d" % timeout], stdout=subprocess.PIPE, stderr=subprocess.PIPE))
                start = shown = time.time()
                while procs:
                    for p in procs[:]:
                        if p.poll() is None:
                            continue
                        procs.remove(p)
                        out, err = p.communicate()
                        solution = (tryJson(ensure_str(out)) or {}).get("solution") if p.returncode == 0 else None
                        if solution is not None:
                            return str(solution), cores
                        if p.returncode != 3:
                            printDBG("parserBYSE bysepow worker failed: %s [%s]" % (p.returncode, ensure_str(err)))
                            failed += 1
                    now = time.time()
                    if now - start > timeout + 10:
                        break
                    if progress and now - shown >= 1.0:
                        shown = now
                        progress(int(now - start))
                    time.sleep(0.2)
            except Exception:
                printExc()
                failed = cores
            finally:
                for p in procs:
                    try:
                        p.kill()
                        p.wait()
                    except Exception:
                        pass
            return None, (0 if failed >= cores else cores)

        def accessFile():
            return GetTmpDir("byse_access.json")

        def loadAccess():
            # add 241026: solved captchas are kept in the temp dir too, so after a GUI restart the next
            # byse video within expires_in needs no new proof of work
            if self.BYSE_ACCESS:
                return
            try:
                with open(accessFile()) as f:
                    stored = json_loads(f.read())
                now = time.time()
                for key, value in stored.items():
                    if isinstance(value, list) and len(value) == 3 and value[0] > now:
                        self.BYSE_ACCESS[ensure_str(key)] = tuple(value)
            except Exception:
                pass

        def saveAccess():
            try:
                now = time.time()
                with open(accessFile(), "w") as f:
                    f.write(json_dumps(dict((key, list(value)) for key, value in self.BYSE_ACCESS.items() if value[0] > now)))
            except Exception:
                printExc()

        def jsonPost():
            # params for the API POST endpoints (challenge/attest/captcha/
            # verify/playback). Send a real JSON Content-Type (pycurl otherwise
            # defaults to application/x-www-form-urlencoded) and disable the
            # automatic "Expect: 100-continue" handshake, matching the site's
            # own frontend and upstream ResolveURL (jdata=True).
            hdr = dict(HTTP_HEADER)
            hdr["Content-Type"] = "application/json"
            hdr["Expect"] = ""
            return {"header": hdr, "raw_post_data": True, "timeout": 40}

        # embedding site of a domain-locked video (e.g. serijebalkan.com): its Referer comes in the link meta
        parent = getattr(baseUrl, "meta", {}).get("Referer", "")
        baseUrl = baseUrl.replace("/d/", "/e/")
        printDBG("parserBYSE baseUrl[%s]" % baseUrl)
        urltab = []
        for redirectDomain in ["boosteradx.online", "byse.sx", "streamlyplayer.online"]:
            baseUrl = baseUrl.replace(redirectDomain, "streamlyplayero.online")
        ref = urlparser.getDomain(baseUrl, False)
        if "streamlyplayero.online" in ref:
            # fix 101026: streamlyplayero.online only frames the player of the current byse domain (bysekoze.com),
            # its api answers with that html page - follow the frame
            sts, page = self.cm.getPage(baseUrl, {"header": {"User-Agent": UA, "Referer": parent or ref}})
            frame = re.search(r"""<iframe[^>]+src=["'](https?://[^/"']+/)(?:e|d)/""", page) if sts else None
            if frame and frame.group(1) != ref:
                baseUrl = baseUrl.replace(ref, frame.group(1), 1)
                ref = frame.group(1)
        midMatch = re.search(r"/(?:e|d|download)/([0-9a-zA-Z]+)", baseUrl)
        if not midMatch:
            return []
        mid = midMatch.group(1)
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER["User-Agent"] = UA
        # fix 251226: the api answers 403 to a page Accept header or a missing Accept-Language
        HTTP_HEADER["Accept"] = "*/*"
        HTTP_HEADER["Accept-Language"] = "en-US,en;q=0.9"
        HTTP_HEADER["Referer"] = ref
        HTTP_HEADER["Origin"] = ref[:-1]

        embed = ""
        detailsUrl = "%sapi/videos/%s/details" % (ref, mid)
        # with_metadata=True is required for statusCode() below to see the
        # real HTTP status: getPageWithPyCurl() treats a 404 as sts=True by
        # default (ignore_http_code_ranges), and only attaches .meta when
        # asked to - without it, statusCode() always fell through to its
        # sts-based 200/0 guess and this 404 retry never actually fired,
        # even though the site returns a valid JSON body on 404s.
        sts, data = self.cm.getPage(detailsUrl, {"header": dict(HTTP_HEADER), "with_metadata": True})
        details = tryJson(data) if sts else None
        if details is None or statusCode(data, sts) == 404:
            embed = "embed/"
            detailsUrl = "%sapi/videos/%s/%sdetails" % (ref, mid, embed)
            hdr = dict(HTTP_HEADER)
            if parent:  # add 041026: domain-locked videos check Referer/Origin of the embedding site
                hdr["Referer"] = urlparser.getDomain(parent, False)
                hdr["Origin"] = hdr["Referer"][:-1]
            # 404 {"error": "video record missing: video not found"}, 403 {"error": "embedding from this domain is not allowed ..."}
            sts, data = self.cm.getPage(detailsUrl, {"header": hdr, "ignore_http_code_ranges": [(403, 404)]})
            if not sts:
                return []
            details = tryJson(data)
            if not isinstance(details, dict):
                return []
            if details.get("error") and not details.get("embed_frame_url"):
                printDBG("parserBYSE details error [%s]" % details["error"])
                SetIPTVPlayerLastHostError(_("The video has been removed.") if "not found" in details["error"] else _("Content not available"))
                return []

        embedUrl = details.get("embed_frame_url")
        if embedUrl:
            ref = urlparser.getDomain(embedUrl, False)
            # percent-encode like the browser's location.href: non-ASCII slugs (filmoton "raskršće") are no valid header value
            HTTP_HEADER["X-Embed-Parent"] = urllib_quote(baseUrl, safe=":/?&=#%+@;,~")
            HTTP_HEADER["Referer"] = ref
            HTTP_HEADER["Origin"] = ref[:-1]
            if parent:  # the player sends the embedding site as embedParentHost / Referrer
                HTTP_HEADER["X-Embed-Origin"] = urlparser.getDomain(parent).replace("www.", "", 1)
                HTTP_HEADER["X-Embed-Referer"] = urlparser.getDomain(parent, False)

        settingsUrl = "%sapi/videos/%s/%ssettings" % (ref, mid, embed)
        sts, data = self.cm.getPage(settingsUrl, {"header": dict(HTTP_HEADER)})
        settings = tryJson(data) if sts else None
        if settings is None:
            settings = {}

        playbackUrl = "%sapi/videos/%s/%splayback" % (ref, mid, embed)
        needCaptcha = settings.get("captcha_required")
        if not needCaptcha:
            # fix 071026: when the settings call fails (settings = {}) the plain playback answers
            # HTTP 428 {"error":"captcha_required"}: fall back to the captcha flow instead of returning nothing
            params = jsonPost()
            params["ignore_http_code_ranges"] = [(428, 428)]
            sts, data = self.cm.getPage(playbackUrl, params, json_dumps(fp(16, 0.83, 0.94)))
            if sts and (tryJson(data) or {}).get("error") == "captcha_required":
                printDBG("parserBYSE playback needs a captcha although settings said no")
                needCaptcha = True
        if needCaptcha:
            # a solved captcha stays valid for the player domain for a while (verify expires_in, 1800 s):
            # reuse it for the next video instead of solving the proof of work again (minutes on a slow box)
            sts = False
            loadAccess()
            access = self.BYSE_ACCESS.get(ref)
            if access and access[0] > time.time():
                HTTP_HEADER["X-Captcha-Token"] = access[2]
                sts, data = self.cm.getPage(playbackUrl, jsonPost(), json_dumps({"fingerprint": access[1]}))
                printDBG("parserBYSE reused captcha token: %s" % sts)
                if not sts or tryJson(data) is None:
                    sts = False
                    self.BYSE_ACCESS.pop(ref, None)
                    saveAccess()
            if not sts:
                challengeUrl = "%sapi/videos/access/challenge" % ref
                sts, data = self.cm.getPage(challengeUrl, jsonPost(), "")
                challenge = tryJson(data) if sts else None
                if challenge is None:
                    return []

                attestUrl = "%sapi/videos/access/attest" % ref
                sts, data = self.cm.getPage(attestUrl, jsonPost(), json_dumps(wn(challenge)))
                attest = tryJson(data) if sts else None
                if not attest or not attest.get("token"):  # fix 071026: fingerprint rejected - tell the user
                    printDBG("parserBYSE attest failed [%s]" % data)
                    SetIPTVPlayerLastHostError(_("%s could not solve the captcha.") % "Byse")
                    return []
                fingerprint = {"token": attest.get("token"), "viewer_id": attest.get("viewer_id"), "device_id": attest.get("device_id"), "confidence": attest.get("confidence")}

                captchaUrl = "%sapi/videos/%s/%scaptcha" % (ref, mid, embed)
                sts, data = self.cm.getPage(captchaUrl, jsonPost(), json_dumps({"fingerprint": fingerprint}))
                captcha = tryJson(data) if sts else None
                if not captcha or not captcha.get("pow_token"):  # fix 071026
                    printDBG("parserBYSE captcha request failed [%s]" % data)
                    SetIPTVPlayerLastHostError(_("%s could not solve the captcha.") % "Byse")
                    return []
                # mobile fingerprints get difficulty 12 (~4096 hashes, ~1 min on an ARM box), desktop ones 16;
                # the pow_token is valid for expires_in (1800 s), so the box may take longer than the
                # browser's 20 s
                difficulty = int(captcha.get("pow_difficulty") or 0)
                timeLimit = min(180.0, max(20.0, float(captcha.get("expires_in") or 300) - 60.0))
                powStart = time.time()
                powProgress(0)
                solution, workers = erParallel(captcha.get("pow_nonce") or "", difficulty, timeLimit, powProgress)
                if workers:
                    printDBG("parserBYSE proof of work difficulty %d: %s with %d processes in %.1fs" % (difficulty, solution, workers, time.time() - powStart))
                else:
                    solution, hashes = er(captcha.get("pow_nonce") or "", difficulty, timeLimit, powProgress)
                    printDBG("parserBYSE proof of work difficulty %d: %s after %d hashes in %.1fs" % (difficulty, solution, hashes, time.time() - powStart))
                if solution is None:
                    SetIPTVPlayerLastHostError(_("%s could not solve the captcha.") % "Byse")
                    return []

                verifyUrl = "%sapi/videos/%s/%scaptcha/verify" % (ref, mid, embed)
                verifyPost = {"pow_token": captcha.get("pow_token"), "solution": solution, "fingerprint": fingerprint}
                sts, data = self.cm.getPage(verifyUrl, jsonPost(), json_dumps(verifyPost))
                verify = tryJson(data) if sts else None
                if not verify or not verify.get("token"):
                    printDBG("parserBYSE captcha verify failed [%s]" % data)
                    SetIPTVPlayerLastHostError(_("%s could not solve the captcha.") % "Byse")
                    return []
                HTTP_HEADER["X-Captcha-Token"] = verify["token"]
                lifetime = min(float(verify.get("expires_in") or 0), 1800.0) - 60.0
                if lifetime > 0:
                    self.BYSE_ACCESS[ref] = (time.time() + lifetime, fingerprint, verify["token"])
                    saveAccess()

                sts, data = self.cm.getPage(playbackUrl, jsonPost(), json_dumps({"fingerprint": fingerprint}))
                if sts and not any(k in (tryJson(data) or {}) for k in ("sources", "playback", "error")):
                    # fix 241026: right after a fresh verify the box once got a 50 byte answer without a stream
                    # (box log); the same saved token played the next videos - one more try after 2 s
                    printDBG("parserBYSE playback answer without a stream, retry [%s]" % data[:200])
                    GetIPTVSleep().Sleep(2)
                    sts, data = self.cm.getPage(playbackUrl, jsonPost(), json_dumps({"fingerprint": fingerprint}))
        if not sts:
            return []

        html = tryJson(data)
        if html is None:
            printDBG("parserBYSE playback answer is no JSON [%s]" % data[:200])
            return []
        if not any(k in html for k in ("sources", "playback", "error")):
            # add 241026: log what Byse answered instead of a stream (it ended silently before)
            printDBG("parserBYSE playback answer without a stream [%s]" % data[:200])
            SetIPTVPlayerLastHostError(_("Content not available"))
            return []
        if html.get("error") and not html.get("sources") and not html.get("playback"):  # fix 071026: surface API errors
            printDBG("parserBYSE playback error [%s]" % html["error"])
            SetIPTVPlayerLastHostError(_("%s could not solve the captcha.") % "Byse" if "captcha" in html["error"] else _("Content not available"))
            return []
        sources = html.get("sources")
        if not sources:
            pd = html.get("playback")
            if pd:
                iv = ft(pd.get("iv"))
                key = xn(pd.get("key_parts"), pd.get("version"))
                pl = ft(pd.get("payload"))
                cipher = python_aesgcm.new(key)
                ct = cipher.open(iv, pl)
                html = json_loads(ct.decode("latin-1"))
                sources = html.get("sources")
        if sources:
            seen = set()
            for x in sources:
                if not x.get("url") or x["url"] in seen:
                    continue  # fix 101026: the playback data names the same master playlist up to three times
                seen.add(x["url"])
                if self.BYSE_ROBOT_CLIP in x["url"]:  # add 010127: no film - it also marked episodes as watched
                    printDBG("parserBYSE bot detection clip instead of the video")
                    SetIPTVPlayerLastHostError(_("%s takes E2iPlayer for a bot and does not send the video. Please choose another server.") % "Byse")
                    return []
                url = urlparser.decorateUrl(x.get("url"), {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": ref, "Origin": ref[:-1]})
                if ".m3u8" in url:
                    urltab.extend(getDirectM3U8Playlist(url, sortWithMaxBitrate=99999999))
                else:
                    urltab.append({"name": x.get("label", ""), "url": url})
        return urltab

    def parserDRAKKAR(self, baseUrl):  # add 250826
        def xd(enc, key):
            r = []
            for i in range(len(enc)):
                if isinstance(enc[i], int):
                    r.append(chr(enc[i] ^ key[i % len(key)]))
                else:
                    r.append(format(int(enc[i], 16) ^ int(key[i % len(key)], 16), "x"))
            return "".join(r)

        def wc(seed, ch):
            return sha256((seed + ch).encode("utf-8")).hexdigest()[:16]

        def stdB64Decode(s):
            s = s + "=" * (-len(s) % 4)
            return base64.b64decode(s)

        def aesCbcDecrypt(cipherBytes, ivHex, key):
            try:
                decrypter = pyaes.Decrypter(pyaes.AESModeOfOperationCBC(key, unhexlify(ivHex)))
                decrypted = decrypter.feed(cipherBytes)
                decrypted += decrypter.feed()
                return decrypted.decode()
            except Exception:
                return None

        printDBG("parserDRAKKAR baseUrl[%s]" % baseUrl)
        urltab = []
        HTTP_HEADER = self.cm.getDefaultHeader()
        sts, html = self.cm.getPage(baseUrl, {"header": dict(HTTP_HEADER)})
        if not sts:
            return []
        m = re.search(r"\(function\(\){\s*(var.+?)\s*var\s*_cr.+?_ept\s*=\s*'([^']+).+?_ws\s*=\s*'([^']+)", html, re.DOTALL)
        if not m:
            return []
        varsBlock, ept, ws = m.group(1), m.group(2), m.group(3)
        if "fromCharCode" in varsBlock:
            s = re.findall(r"=\s*(\[[^;]+)", varsBlock)
            if not s:
                return []
            if len(s) == 2:
                cr = xd(literal_eval(s[0]), literal_eval(s[1]))
            else:
                t = int(varsBlock[:-2].split("]")[-1])
                cr = "".join([chr(i + t) for i in literal_eval(s[0])])
        else:
            s = re.findall(r"=((?:atob\()?'[^']+)", varsBlock)
            if len(s) < 2:
                return []
            if "atob(" in s[0]:
                cr = stdB64Decode(s[0].split("'")[-1]).decode("latin-1") + stdB64Decode(s[1].split("'")[-1]).decode("latin-1")
            else:
                cr = s[0].split("'")[-1][::-1] + s[1].split("'")[-1][::-1]

        ts = int(time.time() * 1000)
        time.sleep(1.5)
        ref = urlparser.getDomain(baseUrl, False)
        postData = {
            "cr": cr,
            "pt": xd(ept, cr),
            "wc": wc(ws, cr),
            "_ts2": int(time.time() * 1000) - randint(100, 500),
            "bs": {"ts": ts, "sw": 1280, "sh": 720, "plt": "", "tz": 240, "lang": "en-US", "pl": "", "ct": 4, "dm": 24, "td": 0, "cv": 1, "wg": 1},
        }
        HTTP_HEADER["Referer"] = ref
        HTTP_HEADER["Origin"] = ref[:-1]
        streamUrl = baseUrl.split("?")[0].rstrip("/") + "/stream"
        sts, data = self.cm.getPage(streamUrl, {"header": HTTP_HEADER, "raw_post_data": True}, json_dumps(postData))
        if not sts:
            return []
        try:
            res = json_loads(data)
        except Exception:
            return []
        if not (res.get("s") and res.get("d") and res.get("x")):
            return []
        key = sha256((str(res.get("p1", "")) + str(res.get("p2", "")) + str(res.get("p3", "")) + str(res.get("p4", "")) + cr + str(res.get("x", ""))).encode()).digest()
        payload = aesCbcDecrypt(stdB64Decode(res.get("d", "")), res.get("v", ""), key)
        if not payload:
            return []
        try:
            pdata = json_loads(payload)
        except Exception:
            return []
        playerHtml = ""
        epd = pdata.get("encrypted_player_data")
        if epd and epd.get("ct"):
            simpleKey = unhexlify(str(epd.get("k1", "")) + str(epd.get("k2", "")) + str(epd.get("k3", "")) + str(epd.get("k4", "")))
            if len(simpleKey) in [16, 24, 32]:
                playerHtml = aesCbcDecrypt(stdB64Decode(epd.get("ct", "")), epd.get("iv", ""), simpleKey) or ""
        elif pdata.get("processed_template"):
            playerHtml = pdata.get("processed_template")
        if not playerHtml:
            return []
        videoSrc = re.search(r"videoSrc:\s*'([^']+)", playerHtml)
        if not videoSrc:
            return []
        urlMeta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": ref, "Origin": ref[:-1]}
        subTracks = []
        subBlock = re.search(r"subtitles:\s*(\[.+?\])\s*,", playerHtml, re.DOTALL)
        if subBlock:
            try:
                for sub in json_loads(subBlock.group(1)):
                    src = sub.get("src") or sub.get("file") or sub.get("url")
                    if src:
                        subTracks.append({"title": "", "url": src, "lang": sub.get("lang") or sub.get("label") or ""})
            except Exception:
                pass
        if subTracks:
            urlMeta["external_sub_tracks"] = subTracks
        url = urlparser.decorateUrl(videoSrc.group(1), urlMeta)
        urltab.append({"name": "Drakkar", "url": url})
        return urltab

    def parserCOUDMAILRU(self, baseUrl):  # Fix 221125
        printDBG("parserCOUDMAILRU baseUrl[%s]" % baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader()
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            return []
        urltab = []
        host = urlparser.getDomain(baseUrl, False)
        m = re.search(r'"weblink"\s*:\s*"([^"]+?)"', data)
        r = re.search(r'1","url":"([^"]+)"[^>],"view', data)
        if r and m:
            b = base64.b64encode(m.group(1).encode("utf-8")).decode("utf-8")
            url = "%s/0p/%s.m3u8?double_encode=1" % (r.group(1), b)
            url = urlparser.decorateUrl(url, {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": host, "Origin": host[:-1]})
            urltab.extend(getDirectM3U8Playlist(url))
        return urltab

    def parserMIXDROP(self, baseUrl):  # add 041026 - like ResolveURL mixdrop.py
        printDBG("parserMIXDROP baseUrl[%s]" % baseUrl)
        mediaId = re.search(r"/[fe]/(\w+)", baseUrl)
        if not mediaId:
            return []
        # ids are the same on every mixdrop domain; old ones are parked (.co, .vc, ...), mixdrop.ag redirects to the live one
        url = "https://mixdrop.ag/e/%s" % mediaId.group(1)
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER.update({"Referer": "https://mixdrop.ag/", "Origin": "https://mixdrop.ag"})
        urlParams = {"header": HTTP_HEADER}
        sts, data = self.cm.getPage(url, urlParams)
        if not sts:
            return []
        url = self.cm.meta.get("url", "") or url
        redirect = re.search(r"""location\s*=\s*["'](/[^'"]+)""", data)
        if redirect:
            url = urljoin(url, redirect.group(1))
            sts, data = self.cm.getPage(url, urlParams)
            if not sts:
                return []
        if "(p,a,c,k,e,d)" in data:
            data = get_packed_data(data) or data
        src = re.search(r'(?:vsr|wurl|surl)[^=]*=\s*"([^"]+)', data)
        if not src:
            if re.search(r"can(?:'|&#0?39;)t find the (?:video|file)", data):
                # download-only uploads (e.g. .ts recordings) and deleted files have no embed
                SetIPTVPlayerLastHostError(_("MixDrop: this file is not available as a video stream (deleted or download only)."))
            return []
        src = src.group(1)
        if src.startswith("//"):
            src = "https:" + src
        return [{"name": "MP4", "url": urlparser.decorateUrl(src, {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": url})}]

    def parserLOADVID(self, baseUrl):  # add 071026
        # cdn.loadvid.com/videos/play/<hash>: a protected video (isProtected) gets its HLS playlist only as the answer to
        # POST /videos/resolve-token {token, hash} - there is no URL for it. It is saved as a local file: hlsdl reads a
        # playlist path without "://" from disk (the segments are absolute URLs). The segments are TS named *.png:
        # exteplayer3 188 plays them over the local server, others need the buffer
        printDBG("parserLOADVID baseUrl[%s]" % baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        HTTP_HEADER["Referer"] = baseUrl.meta.get("Referer", "https://cdn.loadvid.com/")
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            return []
        meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": "https://cdn.loadvid.com/"}
        videoUrl = ph.search(data, r"""videoUrl\s*:\s*['"]([^'"]*)['"]""")[0].replace("\\/", "/")
        if videoUrl.startswith("http"):
            # an unprotected video names its file directly
            return [{"name": "MP4" if ".mp4" in videoUrl else "HLS", "url": urlparser.decorateUrl(videoUrl, meta)}]
        videoHash = ph.search(data, r"""videoHash\s*:\s*['"]([^'"]+)['"]""")[0]
        token = ph.search(data, r"""videoToken\s*:\s*['"]([^'"]+)['"]""")[0]
        if not videoHash or not token:
            if "videoHash" not in data:
                SetIPTVPlayerLastHostError(_("The video has been removed."))
            return []
        header = dict(HTTP_HEADER)
        header.update({"Content-Type": "application/json", "Accept": "application/vnd.apple.mpegurl,*/*", "Origin": "https://cdn.loadvid.com", "Referer": str(baseUrl)})
        csrf = ph.search(data, r"""name=["']csrf-token["']\s+content=["']([^"']+)["']""")[0]
        if csrf:
            header["X-CSRF-TOKEN"] = csrf
        sts, playlist = self.cm.getPage("https://cdn.loadvid.com/videos/resolve-token", {"header": header, "raw_post_data": True}, json_dumps({"token": token, "hash": videoHash}))
        if not sts or "#EXTM3U" not in playlist:
            if self.cm.meta.get("status_code") == 503:
                # {"error":"Stream unavailable"}: the video's storage server is down, the site's own player fails too
                SetIPTVPlayerLastHostError(_("The stream server does not answer at the moment. Try another link or later."))
            return []
        _removeOldPlaylists("loadvid_")
        path = GetTmpDir("loadvid_%s.m3u8" % re.sub(r"[^0-9A-Za-z]", "", videoHash))
        try:
            with open(path, "w") as f:
                f.write(playlist)
        except Exception:
            printExc()
            return []
        meta.update({"iptv_proto": "m3u8", "iptv_buffering": "required"})
        url = localPlaylistUrl("loadvid/%s" % videoHash, playlist)
        if url:
            meta["iptv_buffering_reason"] = "hlsseg1"
        return [{"name": "HLS", "url": urlparser.decorateUrl(url or path, meta)}]

    def parserUPLOAD18(self, baseUrl):  # add 071026
        # upload18.org/play/index/<id>: the page names the HLS playlist in window.PLAYER_CONFIG ("m3u8", a helvid.com
        # link without extension, signed for the client IP); the playlist is a media playlist with TS segments
        printDBG("parserUPLOAD18 baseUrl[%s]" % baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        HTTP_HEADER["Referer"] = baseUrl.meta.get("Referer", "https://upload18.org/")
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            return []
        if "<title>Video not found" in data or "File was deleted" in data:
            SetIPTVPlayerLastHostError(_("The video has been removed."))
            return []
        playlist = ph.search(data, re.compile(r"""window\.PLAYER_CONFIG\s*=\s*\{.*?["']m3u8["']\s*:\s*["']([^"']+)["']""", re.S))[0]
        if not playlist:
            return []
        playlist = playlist.replace("\\/", "/").replace("\\u0026", "&")
        # the segments have no file extension (helvid.com/s/<hex>?...): exteplayer3's ffmpeg refuses them ("Invalid data
        # found when processing input", box log 10.2026), hlsdl fetches them -> buffer (exteplayer3 188 plays them,
        # iptv_buffering_reason)
        meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": "https://upload18.org/", "iptv_proto": "m3u8", "iptv_buffering": "required", "iptv_buffering_reason": "hlsseg1"}
        return [{"name": "HLS", "url": urlparser.decorateUrl(playlist, meta)}]

    def parserFILEHOST(self, baseUrl):  # add 281226
        # pornbusy.com. The player only hands out the video key in a real browser, so the page opens in the user's own
        # one (MyE2i NAV job with "media", extension 1.26): the user starts the video there, the playlist and key of the
        # running player come back and the box plays them itself. The segments (*.overhost.lol, no cookies) are bound to
        # that browser's User-Agent and were still valid 50 minutes after the tab was closed
        printDBG("parserFILEHOST baseUrl[%s]" % baseUrl)
        mediaId = ph.search(baseUrl, r"/(?:e|v|d)/([0-9A-Za-z_-]+)")[0]
        if not mediaId:
            return []
        playlistPath = GetTmpDir("filehost_%s.m3u8" % mediaId)
        keyPath = GetTmpDir("filehost_%s.key" % mediaId)
        agentPath = GetTmpDir("filehost_%s.ua" % mediaId)

        def link():
            with open(agentPath, "rb") as f:
                userAgent = ensure_str(f.read())
            meta = {"User-Agent": userAgent, "Referer": "https://filehost.net/", "Origin": "https://filehost.net", "iptv_proto": "m3u8", "iptv_buffering": "required"}
            with open(playlistPath, "rb") as f:
                playlist = ensure_str(f.read())
            with open(keyPath, "rb") as f:
                url = localPlaylistUrl("filehost/%s" % mediaId, playlist, keyPath, f.read())
            if url:
                # segments with foreign extensions (.png, .json): exteplayer3 188 plays them without the buffer
                meta["iptv_buffering_reason"] = "hlsseg1"
            return [{"name": "FileHost HLS", "url": urlparser.decorateUrl(url or playlistPath, meta)}]

        try:
            _removeOldPlaylists("filehost_")
            # started again within 45 minutes: without the browser
            if all(os.path.isfile(path) for path in (playlistPath, keyPath, agentPath)) and 0 <= time.time() - os.path.getmtime(agentPath) < 45 * 60:
                return link()
            from Plugins.Extensions.IPTVPlayer.libs.recaptcha_mye2i import UnCaptchaReCaptcha
            job = {"media": {"object": "__VE_SECURE_PLAYER_DEBUG", "playlist": "preparedManifestUrl", "key": "preparedKeyUrl",
                             "part": "preparedStartupSegmentUrl", "partUrl": "startupSegmentUrl", "addresses": "segmentAddresses"}}
            answer = UnCaptchaReCaptcha().processCaptcha(int(time.time()), "https://filehost.net/e/%s" % mediaId, captchaType="NAV",
                                                         captchaData=json_dumps(job), hint=_("Open the page and click the video player there"))
            result = json_loads(ensure_str(base64.b64decode(answer))) if answer else {}
            media = result.get("media") or {}
            key = unhexlify(ensure_binary(media.get("key") or ""))
            playlist = ensure_str(media.get("playlist") or "")
            if len(key) != 16 or "#EXTINF" not in playlist or "blob:" in re.sub(r'URI="blob:[^"]*"', "", playlist):
                printDBG("parserFILEHOST no playlist and key from the browser")
                return []
            # since 29.12.2026 only the first 10 segments are in the playlist, the others are placeholders
            # (https://segment.invalid/0/11): the extension fills in their addresses from "segmentAddresses". Some left
            # (an older extension, the page changed): the box would stop after a minute
            missing = len(re.findall(r"(?m)^https?://[^/\s]+\.invalid/", playlist))
            if missing:
                printDBG("parserFILEHOST %d of %d segments are placeholders" % (missing, playlist.count("#EXTINF")))
                SetIPTVPlayerLastHostError(_("It looks like some kind of protection. Try again later."))
                return []
            playlist = re.sub(r'(#EXT-X-KEY:[^\r\n]*URI=")[^"]*"', lambda m: m.group(1) + keyPath + '"', playlist)
            for path, content in ((keyPath, key), (playlistPath, playlist), (agentPath, result.get("user_agent") or "")):
                with open(path, "wb") as f:
                    f.write(ensure_binary(content))
            return link()
        except Exception:
            printExc()
        return []

    def parserJWPLAYER(self, baseUrl):  # update 170126
        def jw_hidden(html, url):
            domain = urlparser.getDomain(url, False)[:-1]
            # fix 061026: rstrip(".html") also ate trailing h/t/m/l of the id (upbolt.to/e/b98x2uiz506t -> b98x2uiz506)
            mediaid = re.sub(r"\.html?$", "", url).split("/")[-1].split("-")[-1]
            forms = {}
            for form in re.finditer(r"<form[^>]*>(.*?)</form>", html, re.DOTALL | re.I):
                purl = re.search(r'action\s*=\s*[\'"]([^\'"]+)', form.group(0))
                for field in re.finditer(r'type=[\'"]?(hidden|submit)[\'"]?[^>]*>', form.group(1)):
                    name = re.search(r'name\s*=\s*[\'"]([^\'"]+)', field.group(0))
                    value = re.search(r'value\s*=\s*[\'"]([^\'"]*)', field.group(0))
                    if name and value:
                        name = name.group(1)
                        value = value.group(1)
                        if name == "file_code" and value == "":
                            value = mediaid
                        forms[name] = value
                if purl:
                    purl = purl.group(1)
                    if purl.startswith("/"):
                        purl = domain + purl
                    if purl and forms:
                        GetIPTVSleep().Sleep(6)
                        sts, data = self.cm.getPage(purl, urlParams, forms)
                        if sts:
                            return data
            return ""

        printDBG("parserJWPLAYER baseUrl[%s]" % baseUrl)
        urltab = []
        COOKIE_FILE = GetCookieDir("%s.cookie" % urlparser.getDomain(baseUrl))
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER["Referer"] = baseUrl.meta.get("Referer", urlparser.getDomain(baseUrl, False))
        urlParams = {"header": HTTP_HEADER, "use_cookie": True, "load_cookie": True, "save_cookie": True, "cookiefile": COOKIE_FILE}
        hostOnly = re.sub(r"^www\.", "", urlparse(baseUrl).netloc.lower())
        mirrorData = None
        if hostOnly in STREAMWISH_DOMAINS:
            # add 061026 (after ResolveURL streamwish.py): the file plays as /e/<id> on the current mirrors;
            # the first one with a player wins, the original link stays the last resort.
            # hglamioz answers 404 to /e/<id>/<file name> (hgcloud.to/e/upbzgcmz0a1o/Ali-kara.S01E03.mp4), so only the id is kept
            # the mirrors are equivalent and a removed file answers 200 without a player on all of them,
            # so only 3 are tried (2 of the own group, 1 of the other) to keep a dead link from taking 8 requests
            fileId = ph.search(baseUrl, r"//[^/]+/(?:e/|f/|d/|v/)?([0-9a-zA-Z]+)(?:[/?#.]|$)")[0]
            if hostOnly in STREAMWISH_HG_DOMAINS:
                mirrors = STREAMWISH_MIRRORS_HG[:2] + STREAMWISH_MIRRORS[:1]
            else:
                mirrors = STREAMWISH_MIRRORS[:2] + STREAMWISH_MIRRORS_HG[:1]
            deletedData = None
            for mirror in mirrors if fileId else ():
                mirrorUrl = "https://%s/e/%s" % (mirror, fileId)
                stsM, dataM = self.cm.getPage(mirrorUrl, urlParams)
                # add 211126: files moved to StreamWish's new player - the mirrors redirect to vsembed.com/<short id>
                landed = self.cm.meta.get("url", "") if stsM else ""
                if landed and urlparser.getDomain(landed).replace("www.", "") in self.VSEMBED_HOSTS:
                    printDBG("parserJWPLAYER StreamWish %s -> %s" % (hostOnly, landed))
                    return self.parserVSEMBED(strwithmeta(landed, dict(baseUrl.meta, vsembed_from_mirror=True)))
                # fix 241026: a country block ("Video error: RC2DERC") is the same on every mirror - keep that page
                # for the message below instead of falling back to the original link (hglink.to: a JS loader page)
                if stsM and ("p,a,c,k,e" in dataM or "Video error: RC2" in dataM or "Countries are not allowed" in dataM):
                    printDBG("parserJWPLAYER StreamWish %s -> %s" % (hostOnly, mirror))
                    baseUrl = strwithmeta(mirrorUrl, baseUrl.meta)
                    mirrorData = dataM
                    break
                if stsM and "File is no longer available" in dataM:
                    deletedData = dataM
            if mirrorData is None and deletedData:
                # fix 271026: the file is deleted on the mirrors ("File is no longer available as it expired or has been
                # deleted") - keep that page for the message below; the original link (hglink.to: a JS loader page)
                # gave 0 links without any message
                printDBG("parserJWPLAYER StreamWish %s: file deleted on the mirrors" % hostOnly)
                mirrorData = deletedData
        elif hostOnly in FILELIONS_DEAD_DOMAINS:
            # add 061026 (after ResolveURL filelions.py): dead FileLions / VidHide domains, same path on the live host
            baseUrl = strwithmeta(baseUrl.replace(urlparse(baseUrl).netloc, FILELIONS_LIVE_HOST, 1), baseUrl.meta)
            if hostOnly == "earnvids.xyz" and urlparser.getDomain(HTTP_HEADER["Referer"]) in ("", "earnvids.xyz"):
                # fix 211126: the EarnVids files (TopCinema uploads, also listed by egybest with earnvids.xyz itself
                # as Referer) only play embedded on the uploader's site - any other Referer, or none, gets
                # "Video embed restricted for this domain"; a real site Referer (topcinema) is kept
                HTTP_HEADER["Referer"] = EARNVIDS_REFERER
        elif hostOnly in LULU_DEAD_DOMAINS:
            # add 211126: dead LuluStream domains (aflamfree, aflamtop, goojara, movizhome, xalaflix, mlblive), same path
            # on lulustream.com
            baseUrl = strwithmeta(baseUrl.replace(urlparse(baseUrl).netloc, LULU_LIVE_HOST, 1), baseUrl.meta)
            COOKIE_FILE = GetCookieDir("%s.cookie" % LULU_LIVE_HOST)
            urlParams["cookiefile"] = COOKIE_FILE
            if not baseUrl.meta.get("Referer"):
                HTTP_HEADER["Referer"] = "https://%s/" % LULU_LIVE_HOST
        if "savefiles.com/" in baseUrl or "streamhls.to/" in baseUrl:
            # fix 141226: streamhls.to is savefiles too - the watch page /<id> no longer carries the player and /v/<id>
            # answers 404, so every link (/<id>, /v/, /e/, download /d/<id>_n) goes to /e/<id>, the click-to-play
            # form that is posted below (op=embed -> /dl gives the jwplayer)
            baseUrl = strwithmeta(re.sub(r"^(https?://[^/]+)/(?:[evd]/)?([0-9a-zA-Z]+).*", r"\1/e/\2", baseUrl, count=1), baseUrl.meta)
        if "savefiles.com/" in baseUrl or "streamhls.to/" in baseUrl or "abstream.to/" in baseUrl:
            # add 041026: these pages bind the stream token to the client IP and their CDNs (s*.savefiles.com,
            # *.streambucket.xyz) are IPv4 only - a page fetched over IPv6 gives a playlist that answers 403
            urlParams["ipv4_only"] = True
        if "1vid.xyz/" in baseUrl:
            # add 041026: same IP binding (i=<IPv6 /64> instead of i=<IPv4 /16>), *.1vid.online is IPv4 only -> 404
            urlParams["ipv4_only"] = True
        if "rubyvidhub.com" in baseUrl or "rubystm.com" in baseUrl or "streamruby" in baseUrl or "stmruby.com" in baseUrl or "nuvorel.top" in baseUrl:
            HTTP_HEADER.pop("Referer", None)  # embed is refused ("restricted for this domain") whenever a Referer is sent
            # fix 201026: the token is bound to the client address (i=<IPv4 /16> or <IPv6 /64>) and the CDN
            # (*.streamruby.net) is IPv4 only - a page fetched over IPv6 gives a playlist that answers 403 (box log)
            urlParams["ipv4_only"] = True
            # fix 211126: /e/<id> is only a click-to-play form (its POST gives no player), embed-<id>.html carries it
            baseUrl = re.sub(r"(https?://[^/]+)/e/([0-9a-zA-Z]+).*", r"\1/embed-\2.html", baseUrl)
        if "supervideo." in baseUrl or "superplayer.ws" in baseUrl:
            # fix 211126: same token binding to the client address as StreamRuby, the CDN (srv1.supercdn.ws) is IPv4
            # only - a page fetched over IPv6 gives a playlist that answers 403
            urlParams["ipv4_only"] = True
        if "dropload." in baseUrl:
            baseUrl = re.sub(r"dropload\.co/embed-([^./]+)\.html", r"dr0pstream.com/e/\1", baseUrl)
            baseUrl = baseUrl.replace("dropload.tv", "dr0pstream.com").replace("dropload.io", "dr0pstream.com")
        if "uqload." in baseUrl and "/e/" in baseUrl:
            # add 031026: uqload /e/<id> is only a click-to-play form (its POST answers with the site's demo clip)
            baseUrl = re.sub(r"(uqload\.[a-z]+)/e/([0-9a-zA-Z]+).*", r"\1/embed-\2.html", baseUrl)
        if re.match(r"https?://(?:www\.)?uqload\.(?!vc/)[a-z]+/embed-", baseUrl):
            # fix 101026: uqload.bz redirects to the uqload.vc home page without the id (whose demo clip
            # static/hero.mp4 was played) - uqload.vc serves every mirror's embed
            baseUrl = re.sub(r"^https?://(?:www\.)?uqload\.[a-z]+/", "https://uqload.vc/", baseUrl)
        if mirrorData:
            sts, data = True, mirrorData  # StreamWish mirror page fetched above
        else:
            sts, data = self.cm.getPage(baseUrl, urlParams)
        if sts and "embed restricted for this domain" in data and HTTP_HEADER.pop("Referer", None):
            # 041026: domain-locked embed (luluvdo ...) - the embedding site is not on the allow list,
            # but a request without any Referer is accepted
            sts, data = self.cm.getPage(baseUrl, urlParams)
        if sts and ("embed restricted for this domain" in data or "Embeds disabled" in data):
            # XFileSharing embed-<code>.html locked for every Referer (vidtube): the file page carries the same player
            fileUrl = re.sub(r"/embed-([0-9a-zA-Z]+)[^/]*\.html.*", r"/\1.html", baseUrl)
            if fileUrl != baseUrl:
                sts, data = self.cm.getPage(fileUrl, urlParams)
        if sts and "/d/" in baseUrl and "p,a,c,k,e" not in data:
            # fix 041026: VidHide /d/<id> (vidhideplus -> callistanise) is a download page without the player,
            # /v/<id> carries it (/e/<id> answers 522)
            stsV, dataV = self.cm.getPage(baseUrl.replace("/d/", "/v/"), urlParams)
            if stsV and "p,a,c,k,e" in dataV:
                data = dataV
        if not sts:
            return []
        if "File is no longer available" in data or data.strip() == "File was deleted" or ("uqload." in baseUrl and "/static/hero.mp4" in data and ".m3u8" not in data):
            # (uqload: its home page with the demo clip instead of the video; mp4upload: a bare "File was deleted",
            # fix 241026)
            SetIPTVPlayerLastHostError(_("The video has been removed."))
            return []
        if "Countries are not allowed" in data or "Video error: RC2" in data:
            # add 241026: StreamWish / VidHide (EarnVids) block whole countries ("Countries are not allowed: RC2DERC")
            SetIPTVPlayerLastHostError(_("This content is not available in your region."))
            return []
        if 'name="op" value="embed"' in data and "p,a,c,k,e" not in data and "<form" in data:
            # add 061026: XFileSharing click-to-play embed (upbolt.to /e/<id>): the player only comes with the posted
            # form, and the POST is refused ("Video embed restricted for this domain") for a Referer that is not on
            # the allow list (the hoster's root url included) - the browser posts it with the embed page as Referer
            HTTP_HEADER["Referer"] = str(baseUrl)
            data = jw_hidden(data, baseUrl)
        if "p,a,c,k,e" not in data and "mp4" not in data and "m3u8" not in data:
            src = re.search(r'(?:data-embed|iframe\s+src)="([^"]+)"', data)
            if src:
                sts, data = self.cm.getPage(self.cm.getFullUrl(src.group(1), self.cm.meta.get("url", baseUrl)), urlParams)
                if not sts:
                    return []
            elif "<form" in data:
                data = jw_hidden(data, baseUrl)
        # fix 091026: a page with its jwplayer sources in plain text and an unrelated packed script (voembed.net)
        # lost the sources by unpacking
        if "function(p,a,c,k,e" in data and not re.search(r"""sources\s*:\s*\[\s*\{\s*file\s*:""", data):
            data = get_packed_data(data)
            if not data:
                return []
        host = urlparser.getDomain(baseUrl, False)
        url = re.search(r"""["']((?:https?:)?//[^'^"]+?\.(?:mp4|m3u8|mkv)(?:\?[^"^']+?)?)["']""", data)
        if not url:
            url = re.search(r"""file":"([^"]+)""", data)
        subTracks = []
        sub = re.findall(r"""{\s*file:\s*["']([^"']+)["'],\s*label:\s*["']([^"']+)["'],\s*kind:\s*["'](?:captions|subtitles)["']""", data)
        if not sub:
            sub = re.findall(r"""file_path":"([^"]+)","language":"([^"]+)""", data)
        if not sub:
            # add 131126: tracks without a kind ({file:"...vtt",label:"Arabic"}, film77 / hd-vk / hdupNN)
            sub = re.findall(r"""file\s*:\s*["']([^"']+\.(?:vtt|srt)[^"']*)["'][^}]*?label\s*:\s*["']([^"']*)["']""", data)
        if sub:
            for src, label in sub:
                src = src.replace(r"\/", "/")
                # fix 131126: XFileSharing's "Upload captions" placeholder (/srt/empty.srt) and thumbnail tracks are no subtitles
                if "/empty.srt" in src or "thumbnails" in src:
                    continue
                subTracks.append({"title": "", "url": "https:" + src if src.startswith("//") else urljoin(host, src), "lang": label})
        # fix 201026: StreamWish / StreamHG players list their sources as links = {"hls4": "/stream/...", "hls3": ...,
        # "hls2": ...} and play links.hls4 || links.hls3 || links.hls2 - the same order here, the next one when a
        # playlist does not load (hls2 alone sat on a dead CDN node, box log 20.10.: premilkyway.com)
        hlsLinks = dict(re.findall(r"""["'](hls\d)["']\s*:\s*["']([^"']+)["']""", data))
        candidates = [urljoin(host, hlsLinks[key].replace("\\/", "/")) for key in ("hls4", "hls3", "hls2") if hlsLinks.get(key)]

        def jwUrl(src):
            src = "https:" + src if src.startswith("//") else src
            src = urlparser.decorateUrl(src, {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": host, "Origin": host[:-1], "external_sub_tracks": subTracks})
            # fix 041026: StreamHG HLS and the same CDN family (*.acek-cdn.com, *.premilkyway.com, *.cdn-centaurus.com:
            # "/hls2/...&i=0.4&sp=500", also behind fastvid.cam, hlswish.com and vidhideplus.com): exteplayer3 fails on
            # it on the box ("Invalid data found when processing input" or no picture) while gstplayer and hlsdl play
            # it; the playlist and the TS segments are clean, ffmpeg 8.1 (schannel) on a PC plays it too
            # (sp=500: at most 500 KB/s per connection). exteplayer3 189 without the buffer: no picture after 48 s and no
            # error (box log 29.12.2026), so no iptv_buffering_reason here
            if ".m3u8" in src and ("hglamioz.com" in host or ("/hls2/" in src and re.search(r"[?&]sp=500(?:&|$)", src))):
                src.meta["iptv_buffering"] = "required"
            return src

        if candidates:
            links = []
            for candidate in candidates:
                # hls4 segments are MPEG-TS behind a PNG header (".image" names) - hlsdl cuts it off
                # fix 211026: variantCheck=False - fastvid.cam (earnvids) names its playlists master.txt / index-v1-a1.txt;
                # a variant not ending in .m3u8 lost iptv_proto and was buffered with wget as a plain file (box log: FF_ERROR)
                links = requireDownloaderForDisguisedHls(getDirectM3U8Playlist(jwUrl(candidate), checkExt=False, variantCheck=False, checkContent=True, sortWithMaxBitrate=99999999))
                if links:
                    break
                printDBG("parserJWPLAYER no playlist from [%s]" % candidate)
            urltab.extend(links)
        elif url:
            url = jwUrl(url.group(1).replace("&amp;", "&"))  # fix 071026: <source src="...?md5=..&amp;expires=.."> (luvstream.cc)
            if ".m3u8" in url and "serversicuro." in url:
                # fix 081026: the supervideo CDN (*.serversicuro.cc) answers part of the playlist requests with an
                # ad redirect (.../zokvisitor/...), a "Loading..." JS page or 429 instead of the playlist - handed on
                # unchecked, exteplayer3 fails with "Invalid data" and hlsdl with code 1; a few tries mostly get it
                for _try in range(3):
                    links = getDirectM3U8Playlist(url, checkContent=True, sortWithMaxBitrate=99999999)
                    if links:
                        urltab.extend(links)
                        break
                    GetIPTVSleep().Sleep(2)
                else:
                    SetIPTVPlayerLastHostError(_("The hoster sends an advert redirect instead of the video at the moment. Try another hoster."))
            elif ".m3u8" in url:
                urltab.extend(getDirectM3U8Playlist(url, sortWithMaxBitrate=99999999))
            elif ".mpd" in url:
                urltab.extend(getMPDLinksWithMeta(url))
            else:
                urltab.append({"name": "MP4", "url": url})
        return urltab

    def parserMAXSTREAM(self, baseUrl):  # add 091026
        # maxstream.video sits behind a Cloudflare check (MyE2i). The /uprots/<one-time token>/<id> links of the
        # uprot.net link protector (cb01) redirect to the player page, a video.js player with
        # sources: [{src: ".../master.m3u8"}] (packed on some pages); a used or expired token answers
        # "Error (131) File id error"
        printDBG("parserMAXSTREAM baseUrl[%s]" % baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER["Referer"] = baseUrl.meta.get("Referer", "https://maxstream.video/") if isinstance(baseUrl, strwithmeta) else "https://maxstream.video/"
        params = {"header": HTTP_HEADER, "use_cookie": True, "load_cookie": True, "save_cookie": True, "cookiefile": GetCookieDir("maxstream.video.cookie")}
        sts, data = self.getPageCF(str(baseUrl), params)
        if not sts:
            return []
        # the User-Agent that passed the Cloudflare check: the stream is fetched with the same one
        userAgent = (getattr(data, "meta", None) or {}).get("cf_user") or HTTP_HEADER["User-Agent"]
        if "File id error" in data:
            SetIPTVPlayerLastHostError(_("The link has expired. Please open the video again."))
            return []
        if "File is no longer available" in data or "File Not Found" in data:
            SetIPTVPlayerLastHostError(_("The video has been removed."))
            return []
        if "function(p,a,c,k,e" in data:
            data += get_packed_data(data)
        url = ph.search(data, r"""sources\s*:\s*\[\s*\{\s*src\s*:\s*["']([^"']+)""")[0] or \
            ph.search(data, r"""["']((?:https?:)?//[^"']+?\.(?:m3u8|mp4)(?:\?[^"']*)?)["']""")[0]
        if not url:
            return []
        url = "https:" + url if url.startswith("//") else url
        url = urlparser.decorateUrl(url, {"User-Agent": userAgent, "Referer": "https://maxstream.video/"})
        if ".m3u8" in url:
            return getDirectM3U8Playlist(url, checkContent=True, sortWithMaxBitrate=99999999)
        return [{"name": "MP4", "url": url}]

    def parserVIDSP(self, baseUrl):  # add 091026
        # vidsp.net (3seq): the embed page sits behind Cloudflare (passes with Chrome's TLS fingerprint, else MyE2i)
        # and posts {op: "playerddl", file_code, hash} to /dl; the JSON answer [{"file", "seed"}] decrypts locally
        # (vidspDecrypt) to a master.m3u8 on sNN.cdn-vids.xyz. That CDN answers 403 to OpenSSL clients (Python,
        # pycurl, hlsdl, ffmpeg) like vidzy's -> through curl-impersonate (ImpersonateHLSDownloader) first
        printDBG("parserVIDSP baseUrl[%s]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        url = str(baseUrl)
        playerHost = "https://v.vidsp.net/"
        userAgent = ""
        if urlparser.getDomain(url).endswith("cdn-vids.xyz"):
            # an already resolved stream url of the CDN
            if ".m3u8" not in url:
                return []
            streamUrl = url
            userAgent = baseUrl.meta.get("User-Agent", "")
        else:
            code = ph.search(url, r"/(?:embed-|e/|d/)?([0-9a-zA-Z]{12})(?:\.html)?(?:[/?#]|$)")[0]
            if not code:
                return []
            playerHost = urlparser.getDomain(url, False)
            embedUrl = "%sembed-%s.html" % (playerHost, code)
            HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
            HTTP_HEADER["Referer"] = baseUrl.meta.get("Referer") or playerHost
            params = {"header": HTTP_HEADER, "use_cookie": True, "load_cookie": True, "save_cookie": True, "cookiefile": GetCookieDir("vidsp.net.cookie")}
            sts, data = self.getPageCF(embedUrl, params)
            if not sts or not data:
                return []
            if "File is no longer available" in data or "File Not Found" in data:
                SetIPTVPlayerLastHostError(_("The video has been removed."))
                return []
            match = re.search(r"""op\s*:\s*["']playerddl["']\s*,\s*file_code\s*:\s*["']([^"']+)["']\s*,\s*hash\s*:\s*["']([^"']+)["']""", data)
            if not match:
                SetIPTVPlayerLastHostError(_("Video link not found."))
                return []
            # the User-Agent that passed the Cloudflare check: /dl and the stream go with the same one
            userAgent = (getattr(data, "meta", None) or {}).get("cf_user") or HTTP_HEADER["User-Agent"]
            params["header"] = dict(HTTP_HEADER, **{"User-Agent": userAgent, "Referer": embedUrl, "Origin": playerHost[:-1], "X-Requested-With": "XMLHttpRequest",
                                                    "Accept": "application/json, text/javascript, */*; q=0.01", "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"})
            sts, data = self.getPageCF(playerHost + "dl", params, {"op": "playerddl", "file_code": match.group(1), "hash": match.group(2)})
            streamUrl = ""
            try:
                items = json_loads(data) if sts and data else []
                item = items[0] if isinstance(items, list) and items and isinstance(items[0], dict) else {}
                if item.get("file") and item.get("seed"):
                    streamUrl = vidspDecrypt(item["file"], item["seed"])
            except Exception:
                printExc()
            if not streamUrl.startswith("http"):
                printDBG("parserVIDSP: no stream url in the /dl answer [%s]" % str(data)[:200])
                SetIPTVPlayerLastHostError(_("Video link not found."))
                return []
        meta = {"Referer": playerHost, "Origin": playerHost[:-1]}
        if userAgent:
            meta["User-Agent"] = userAgent
        streamUrl = urlparser.decorateUrl(streamUrl, meta)
        urltab = getImpersonateM3U8Playlist(streamUrl, sortWithMaxBitrate=99999999)
        if not urltab:
            urltab = getDirectM3U8Playlist(streamUrl, checkContent=True, sortWithMaxBitrate=99999999)
        if not urltab:
            if curlimpersonate.getImpersonateBinary():
                SetIPTVPlayerLastHostError(_("%s blocks the connection of the receiver (HTTP 403). Please choose another server.") % "Vidsp")
            else:
                SetIPTVPlayerLastHostError(_("%s blocks the connection of the receiver (HTTP 403). It only plays with curl-impersonate installed on the receiver - otherwise please choose another server.") % "Vidsp")
        return urltab

    def parserOKRU(self, baseUrl):  # Fix 061225
        printDBG("parserOKRU baseUrl[%s]" % baseUrl)
        host = urlparser.getDomain(baseUrl, False)
        HTTP_HEADER = self.cm.getDefaultHeader()
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            return []
        urltab = []
        match = re.search(r'data-options="([^"]+)', data)
        if match:
            match = match.group(1).replace("&quot;", '"').replace("&amp;", "&")
            js = json_loads(match).get("flashvars", {}).get("metadata")
            if isinstance(js, str):
                js = json_loads(js) if js else {}
            if not isinstance(js, dict):
                js = {}
            url = js.get("hlsManifestUrl") or js.get("ondemandHls") or js.get("hlsMasterPlaylistUrl")
            if url:
                url = urlparser.decorateUrl(url, {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": host, "Origin": host[:-1]})
                urltab.extend(getDirectM3U8Playlist(url, sortWithMaxBitrate=99999999))
        elif "vp_video_stub_txt" in data:
            # player stub instead of the player: blocked (copyright), deleted or private video
            SetIPTVPlayerLastHostError(_("Content not available"))
        return urltab

    def parserVIDSRC(self, baseUrl):  # update 201126 (tokenized /pl/ HLS via local playlists), 131126 (generate.php api_token, rotating player host) - vsembed/vidsrc -> player host -> data.vidsrc.sh (ChaCha20 wasm)
        printDBG("parserVIDSRC baseUrl[%s]" % baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        referer = baseUrl.meta.get("Referer", "") if isinstance(baseUrl, strwithmeta) else ""
        baseUrl = str(baseUrl)
        if baseUrl.startswith("//"):
            baseUrl = "https:" + baseUrl

        def leb(b, p, signed=False):
            r = s = 0
            while True:
                x = b[p]
                p += 1
                r |= (x & 0x7F) << s
                s += 7
                if not x & 0x80:
                    break
            if signed and (x & 0x40):
                r -= 1 << s
            return r, p

        def wasmDecrypt(wasm, encB64):
            # vsdec wasm = ChaCha20(key = mem32[a_i] ^ mem32[b_i], nonce = enc[:12], counter from 0)
            wasm = bytearray(wasm)
            if wasm[:4] != bytearray(b"\x00asm"):
                return ""
            secs = {}
            p = 8
            while p < len(wasm):
                sid = wasm[p]
                sz, p = leb(wasm, p + 1)
                secs.setdefault(sid, []).append(wasm[p:p + sz])
                p += sz
            if 10 not in secs or 11 not in secs:
                return ""
            mem = bytearray(65536)
            data = secs[11][0]
            n, p = leb(data, 0)
            for _seg in range(n):
                flag, p = leb(data, p)
                if flag != 0 or data[p] != 0x41:
                    return ""
                off, p = leb(data, p + 1, True)
                sz, p = leb(data, p + 1)
                mem[off:off + sz] = data[p:p + sz]
                p += sz
            code = secs[10][0]
            n, p = leb(code, 0)
            body = bytearray()
            for _fn in range(n):
                sz, p = leb(code, p)
                if sz > len(body):
                    body = code[p:p + sz]  # the ChaCha block function is by far the largest body
                p += sz
            body = bytes(body)
            # i32.const A ; i32.load ; i32.const B ; i32.load ; i32.xor
            pairs = re.findall(b"\\x41([\\x00-\\x7f]|[\\x80-\\xff]+[\\x00-\\x7f])\\x28\\x02\\x00\\x41([\\x00-\\x7f]|[\\x80-\\xff]+[\\x00-\\x7f])\\x28\\x02\\x00\\x73", body)
            if len(pairs) < 8:
                return ""
            key = []
            for a, b in pairs[:8]:
                a = leb(bytearray(a), 0, True)[0]
                b = leb(bytearray(b), 0, True)[0]
                key.append(struct.unpack("<I", bytes(mem[a:a + 4]))[0] ^ struct.unpack("<I", bytes(mem[b:b + 4]))[0])
            rounds = body.count(b"\x77") // 16  # 4 quarter rounds x 4 i32.rotl per round
            if rounds not in (8, 12, 20):
                rounds = 20
            enc = bytearray(base64.b64decode(encB64))
            if len(enc) < 13:
                return ""
            nonce = list(struct.unpack("<3I", bytes(enc[:12])))
            enc = enc[12:]
            M = 0xFFFFFFFF

            def qr(x, a, b, c, d):
                x[a] = (x[a] + x[b]) & M
                v = x[d] ^ x[a]
                x[d] = ((v << 16) & M) | (v >> 16)
                x[c] = (x[c] + x[d]) & M
                v = x[b] ^ x[c]
                x[b] = ((v << 12) & M) | (v >> 20)
                x[a] = (x[a] + x[b]) & M
                v = x[d] ^ x[a]
                x[d] = ((v << 8) & M) | (v >> 24)
                x[c] = (x[c] + x[d]) & M
                v = x[b] ^ x[c]
                x[b] = ((v << 7) & M) | (v >> 25)

            out = bytearray()
            for ctr, i in enumerate(range(0, len(enc), 64)):
                st = [0x61707865, 0x3320646E, 0x79622D32, 0x6B206574] + key + [ctr] + nonce
                x = list(st)
                for _round in range(rounds // 2):
                    qr(x, 0, 4, 8, 12)
                    qr(x, 1, 5, 9, 13)
                    qr(x, 2, 6, 10, 14)
                    qr(x, 3, 7, 11, 15)
                    qr(x, 0, 5, 10, 15)
                    qr(x, 1, 6, 11, 12)
                    qr(x, 2, 7, 8, 13)
                    qr(x, 3, 4, 9, 14)
                ks = bytearray(struct.pack("<16I", *[(x[k] + st[k]) & M for k in range(16)]))
                blk = enc[i:i + 64]
                out.extend(bytearray([blk[k] ^ ks[k] for k in range(len(blk))]))
            return out.decode("utf-8", "ignore")

        def getJson(url, hdr):
            sts, data = self.cm.getPage(url, {"header": hdr})
            if not sts:
                return {}
            try:
                data = json_loads(data)
            except Exception:
                return {}
            return data if isinstance(data, dict) else {}

        # 1-4: embed page -> vs_src.php -> player host embed (cloudorchestranova, stellarconductornexus, ...) -> player page -> CONFIG.api
        api = ""
        apiToken = ""
        playerOrigin = "https://cloudorchestranova.com"
        url = baseUrl
        ref = referer
        for _hop in range(6):
            hdr = dict(HTTP_HEADER)
            if ref:
                hdr["Referer"] = ref
            sts, data = self.cm.getPage(url, {"header": hdr})
            if not sts:
                break
            url = self.cm.meta.get("url", url)
            m = re.search(r"window\.CONFIG\s*=\s*(\{.+?\});", data)
            if m:
                try:
                    cfg = json_loads(m.group(1))
                except Exception:
                    cfg = {}
                origin = re.match(r"(https?://[^/]+)", url)
                if origin:
                    playerOrigin = origin.group(1)  # the player host rotates - API / CDN check Referer + Origin against it
                api = cfg.get("api", "")
                apiToken = cfg.get("apiToken") or ""
                if not api and cfg.get("streamBase"):
                    api = "%s&season=%s&episode=%s&stream_urls" % (cfg["streamBase"], cfg.get("season") or 1, cfg.get("episode") or 1)
                if api and apiToken and "stream_urls" in api and "api_token=" not in api:
                    # fix 101026: single-use token minted with the player page - without it the API answers 403
                    api += "&api_token=" + urllib_quote(apiToken)
                break
            nextUrl = ""
            m = re.search(r"window\.CFG\s*=\s*(\{.+?\});", data)
            if m:
                try:
                    nextUrl = json_loads(m.group(1)).get("playerUrl", "")
                except Exception:
                    nextUrl = ""
            if not nextUrl:
                m = re.search(r"""data-api=['"]([^'"]+)""", data)
                if m:
                    jhdr = dict(HTTP_HEADER)
                    jhdr.update({"Referer": url, "Accept": "application/json"})
                    nextUrl = getJson(urljoin(url, m.group(1).replace("&amp;", "&")), jhdr).get("src", "")
            if not nextUrl:
                m = re.search(r"""<iframe[^>]+?src=['"]([^'"]+/embed/[^'"]+)""", data)
                if m:
                    nextUrl = m.group(1)
            if not nextUrl:
                break
            ref = url
            url = urljoin(url, nextUrl.replace("&amp;", "&"))
            printDBG("parserVIDSRC next[%s]" % url)

        if not api and re.search(r"/embed/(?:movie|tv|tt\d+|\d+)", baseUrl) and not re.match(r"https?://(?:www\.)?vsembed\.ru/", baseUrl):
            # a mirror of the network that leads to no player (13.11.2026: netembed.xyz is parked, "/lander") -> the
            # same embed path on vsembed.ru, the network's live embed domain; that call also does the API fallback
            # below with the same id, so its answer is final
            mirrorUrl = re.sub(r"^https?://[^/]+", "https://vsembed.ru", baseUrl)
            printDBG("parserVIDSRC no player on [%s] -> [%s]" % (baseUrl, mirrorUrl))
            return self.parserVIDSRC(strwithmeta(mirrorUrl, {"Referer": referer}) if referer else mirrorUrl)

        if not api:
            # fallback: build the API URL from the id in the embed URL
            m = re.search(r"/(?:embed/)?(?:player/)?(movie|tv)?/?(tt\d+|\d+)(?:[/-](\d+)[/-](\d+))?", baseUrl.split("?")[0])
            q = re.search(r"[?&](imdb|tmdb)=([^&]+)", baseUrl)
            if q:
                mid = q.group(2)
                kind = "tv" if "/tv" in baseUrl else "movie"
                season = re.search(r"[?&]season=(\d+)", baseUrl)
                episode = re.search(r"[?&]episode=(\d+)", baseUrl)
                season = season.group(1) if season else ""
                episode = episode.group(1) if episode else ""
            elif m:
                mid = m.group(2)
                season, episode = m.group(3) or "", m.group(4) or ""
                kind = m.group(1) or ("tv" if season else "movie")
            else:
                return []
            api = "https://data.vidsrc.sh/api.php?type=%s&%s=%s" % (kind, "imdb" if mid.startswith("tt") else "tmdb", mid)
            if kind == "tv":
                api += "&season=%s&episode=%s" % (season or 1, episode or 1)
            api += "&stream_urls"
        printDBG("parserVIDSRC api[%s]" % api)

        # 5: stream data (+ decryption of the stream_urls envelope)
        jhdr = dict(HTTP_HEADER)
        jhdr.update({"Referer": playerOrigin + "/", "Origin": playerOrigin, "Accept": "application/json"})
        js = getJson(api, jhdr)
        jdata = js.get("data") or {}
        if not isinstance(jdata, dict):
            return []
        streams = jdata.get("stream_urls") or []
        if not isinstance(streams, list):
            vs = js.get("vs") or {}
            text = ""
            try:
                if vs.get("wasm_url"):
                    # binary body -> raw response object (getPage would utf-8 decode it)
                    whdr = {"User-Agent": HTTP_HEADER["User-Agent"], "Accept": "*/*", "Referer": playerOrigin + "/", "Origin": playerOrigin}
                    sts, resp = self.cm.getPage(vs["wasm_url"], {"header": whdr, "return_data": False})
                    wasm = b""
                    if sts and resp is not None:
                        try:
                            wasm = resp.read()
                        finally:
                            resp.close()
                    if wasm[:2] == b"\x1f\x8b":
                        wasm = zlib.decompress(wasm, 16 + zlib.MAX_WBITS)
                elif vs.get("wasm"):
                    wasm = base64.b64decode(vs["wasm"])
                else:
                    wasm = b""
                if wasm:
                    text = wasmDecrypt(wasm, streams)
            except Exception:
                printExc()
            streams = [x.strip() for x in text.split("\n") if x.strip().startswith("http")]
        printDBG("parserVIDSRC streams %s" % streams)
        if not streams:
            return []

        subTracks = []
        for sub in (js.get("default_subs") or jdata.get("default_subs") or []):
            if isinstance(sub, dict) and sub.get("url"):
                lang = sub.get("code") or sub.get("lang") or sub.get("label") or "und"
                subTracks.append({"title": sub.get("label") or sub.get("lang") or lang, "url": sub["url"], "lang": lang[:3].lower(), "format": "vtt" if ".vtt" in sub["url"] else "srt"})

        # 6: playback token. <cdn>/generate.php -> JWT bound to the client IP (/64), valid 4 h, accepted by every CDN host
        #    of this network; generate.php is rate limited per host (429) -> cache it and try the other hosts.
        def tokenClaims(tk):
            # JWT payload: {"exp": ..., "ip_cidr": "<client IPv4>/24" or "<client IPv6>/64"}
            try:
                pl = tk.split(".")[1]
                claims = json_loads(base64.urlsafe_b64decode(pl + "=" * (-len(pl) % 4)))
                return claims if isinstance(claims, dict) else {}
            except Exception:
                return {}

        def tokenExp(tk):
            try:
                return int(tokenClaims(tk).get("exp", 0))
            except Exception:
                return 0

        origins = []
        for surl in streams:
            origin = re.match(r"(https?://[^/]+)", surl)
            if origin and origin.group(1) not in origins:
                origins.append(origin.group(1))

        # token + playlist check over IPv6 first: the players (exteplayer3 / ffmpeg) prefer IPv6 when the box has
        # it and the CDN checks the token's ip_cidr against the requesting address. Without IPv6 (or when it fails)
        # the request is repeated normally; no answer at all over IPv6 (no route / no AAAA) -> skip it from then on.
        # ipv6_only only acts on the pycurl / curl-impersonate paths, urllib ignores it (= the normal request).
        useIPv6 = [True]

        def getPage6(url, params, request):
            if useIPv6[0]:
                p = dict(params)
                p["ipv6_only"] = True
                sts, data = request(url, p)
                if sts:
                    return sts, data
                if request == self.cm.getPage and not self.cm.meta.get("status_code"):
                    useIPv6[0] = False  # getDirectM3U8Playlist uses its own cm - only judged on our requests
                printDBG("parserVIDSRC IPv6 request failed[%s] -> normal request" % url)
            return request(url, params)

        def getM3U8(url, params):
            links = getDirectM3U8Playlist(url, checkContent=True, sortWithMaxBitrate=99999999, cookieParams=params)
            return bool(links), links

        def withToken(url, tk):
            return url if not tk or re.search(r"[?&]token=", url) else url + ("&" if "?" in url else "?") + "token=" + tk

        def getTokenHLS(url, params):
            # update 221226: /plp/<id> is the same playlist, its segments have a JPEG of 35-300 KB in front of the TS
            # data, cut off by hlsdl 0.44
            # fix 201126: <cdn>/pl/<id>?token= (no .m3u8) is an HLS master playlist whose variant playlists and
            # segments (/content/.../page-N.html, TS) are relative links without the token; the CDN answers every
            # request without ?token= or without the player host's Referer / Origin with a Cloudflare 403 page
            # ("Invalid data found when processing input" in exteplayer3). The browser player appends the token to
            # each request -> local media playlists with absolute, tokenized segment links, played via hlsdl
            # (buffering; the .html segments are refused by exteplayer3's ffmpeg anyway)
            tk = params["token"]
            meta = params["meta"]
            hdr = dict(HTTP_HEADER)
            hdr.update({"Referer": meta["Referer"], "Origin": meta["Origin"], "Accept": "*/*"})
            masterUrl = str(url)
            gparams = {"header": hdr, "ipv6_only": params.get("ipv6_only", False)}
            sts, data = self.cm.getPage(masterUrl, gparams)
            if not sts or "#EXTM3U" not in data:
                return False, []
            # the variants carry video + audio (no #EXT-X-MEDIA audio renditions in these masters)
            variants = []
            if "#EXT-X-STREAM-INF" in data:
                lines = data.splitlines()
                for idx, line in enumerate(lines):
                    if line.startswith("#EXT-X-STREAM-INF"):
                        uri = next((x.strip() for x in lines[idx + 1:] if x.strip() and not x.startswith("#")), "")
                        height = re.search(r"RESOLUTION=\d+x(\d+)", line)
                        bitrate = re.search(r"BANDWIDTH=(\d+)", line)
                        variant = (int(height.group(1)) if height else 0, int(bitrate.group(1)) if bitrate else 0, urljoin(masterUrl, uri))
                        if uri and variant not in variants:
                            variants.append(variant)
            elif "#EXTINF" in data:
                variants.append((0, 0, masterUrl))
            variants.sort(reverse=True)
            _removeOldPlaylists("vidsrc_")
            fileId = re.sub(r"[^0-9A-Za-z]", "", masterUrl.split("?")[0])[-16:]
            links = []
            for num, (height, bitrate, variantUrl) in enumerate(variants):
                if variantUrl == masterUrl:
                    playlist = data
                else:
                    sts, playlist = self.cm.getPage(withToken(variantUrl, tk), gparams)
                    if not sts or "#EXTINF" not in playlist:
                        continue
                    variantUrl = withToken(variantUrl, tk)
                out = []
                for line in playlist.splitlines():
                    line = line.strip()
                    if line and not line.startswith("#"):
                        line = withToken(urljoin(variantUrl, line), tk)
                    elif 'URI="' in line:
                        line = re.sub(r'URI="([^"]+)"', lambda m: 'URI="%s"' % withToken(urljoin(variantUrl, m.group(1)), tk), line)
                    out.append(line)
                # the index keeps two variants of the same height (other bitrate) in their own files
                path = GetTmpDir("vidsrc_%s_%d_%d.m3u8" % (fileId, height, num))
                try:
                    with open(path, "wb") as f:
                        f.write(ensure_binary("\n".join(out) + "\n"))
                except Exception:
                    printExc()
                    continue
                lmeta = dict(meta)
                lmeta.update({"iptv_proto": "m3u8", "iptv_buffering": "required"})
                # no iptv_buffering_reason: a whole photo (JPEG, 125-235 KB) in front of the TS data of every segment, too
                # deep for exteplayer3 189 ("Invalid data found", box log 29.12.2026); hlsdl cuts it off
                if bitrate:
                    lmeta["iptv_bitrate"] = bitrate
                links.append({"name": "vidsrc %sp" % height if height else "vidsrc HLS", "url": urlparser.decorateUrl(path, lmeta)})
            return bool(links), links

        def getToken():
            # fix 131126: generate.php wants the player page's apiToken too (signature + IP range check, not
            # single-use) - without it every host answers 403
            query = "?api_token=" + urllib_quote(apiToken) if apiToken else ""
            thdr = dict(HTTP_HEADER)
            thdr.update({"Referer": playerOrigin + "/", "Origin": playerOrigin})
            for attempt in range(3):  # ~1 request / 20 s / host is allowed
                if attempt:
                    GetIPTVSleep().Sleep(6 * attempt)
                for origin in origins:
                    sts, data = getPage6(origin + "/generate.php" + query, {"header": thdr}, self.cm.getPage)
                    data = data.strip() if sts else ""
                    if data[:1] in ("{", "["):
                        try:
                            tj = json_loads(data)
                            data = tj if not isinstance(tj, dict) else (tj.get("token") or tj.get("data") or tj.get("string") or tj.get("result") or "")
                        except Exception:
                            data = ""
                    if data and re.match(r"^[\w\-]+\.[\w\-]+\.[\w\-]+$", data):
                        self.__class__._vidsrcToken = (data, tokenExp(data) or time.time() + 3600)
                        return data
            return ""

        cached = getattr(self.__class__, "_vidsrcToken", None)
        tk = cached[0] if cached and cached[1] > time.time() + 600 else ""
        fromCache = bool(tk)
        urltab = []
        freshTokens = 0
        for _attempt in range(3):
            if not tk:
                tk = getToken()
                freshTokens += 1
            printDBG("parserVIDSRC token[%s] cached[%s] ip_cidr[%s]" % (tk[:16], fromCache, tokenClaims(tk).get("ip_cidr", "")))
            for surl in streams:
                if tk:
                    surl = surl.replace("__TOKEN__", tk) if "__TOKEN__" in surl else surl + ("&" if "?" in surl else "?") + "token=" + tk
                meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": playerOrigin + "/", "Origin": playerOrigin}
                if subTracks:
                    meta["external_sub_tracks"] = subTracks
                surl = urlparser.decorateUrl(surl, meta)
                if ".m3u8" in surl:
                    sts, links = getPage6(surl, {}, getM3U8)
                    if sts:
                        urltab.extend(links)
                        break  # the urls are mirrors of the same file; one working master is enough
                elif re.search(r"https?://[^/]+/plp?/", surl):
                    sts, links = getPage6(surl, {"token": tk, "meta": meta}, getTokenHLS)
                    if sts:
                        urltab.extend(links)
                        break
                else:
                    urltab.append({"name": "vidsrc mp4", "url": surl})
            if urltab or not tk or freshTokens >= 2:
                break
            # token rejected ("ip ... not in range"): a cached one after an IP change, or one issued for the other IP
            # family - every request (token, playlists, segments) is checked against the client's IPv4 /24 or
            # IPv6 /64 and a dual-stack connection can pick either family -> fetch a fresh one (twice at most)
            self.__class__._vidsrcToken = None
            tk = ""
            fromCache = False
        return urltab

    def parserMEINECLOUD(self, baseUrl):  # add 270926
        # meinecloud.click / devideosrc.co ("DeVideoSRC") player page -> its hoster embeds (libs/meinecloud.py) -> each resolved
        printDBG("parserMEINECLOUD baseUrl[%s]" % baseUrl)
        from Plugins.Extensions.IPTVPlayer.libs.meinecloud import MeineCloud, MAIN_URL as MC_URL
        referer = strwithmeta(baseUrl).meta.get("Referer", MC_URL)
        mc = MeineCloud(self.cm, {"header": self.cm.getDefaultHeader(browser="chrome")}, referer)
        imdb = MeineCloud.imdbFromUrl(baseUrl)
        episode = re.search(r"/(?:serial|tv)/tt\d+/(\d+)/(\d+)", baseUrl)
        if episode:
            embeds = mc.episodeLinks(imdb, episode.group(1), episode.group(2))
        else:
            embeds = mc.movieLinks(imdb)
        if not embeds:
            # fix 211126: {"ok": false, "error": "source_not_found"} for titles the site has no source for yet (new
            # films) - it ended with 0 links and no word
            SetIPTVPlayerLastHostError(_("No stream available"))
            return []
        up = urlparser()
        urltab = []
        start = time.time()
        for embed in embeds:
            if up.checkHostSupport(embed) != 1:
                continue
            if _resolveTimeIsUp(start, urltab):
                break
            hoster = up.getHostName(embed, True)
            for item in up.getVideoLinkExt(strwithmeta(embed, {"Referer": MC_URL})):
                item["name"] = "%s %s" % (hoster, item.get("name", ""))
                urltab.append(item)
        return urltab

    def parserEMBED69(self, baseUrl):  # add 241026
        # embed69.org Latino player by IMDb id (/f/tt<id>, episodes /f/tt<id>-<season>x<episode 2 digits>): hoster
        # mirrors per language (Latino / Castellano / Subtitulado), each resolved through urlparser, the language
        # and hoster go into the link name
        printDBG("parserEMBED69 baseUrl[%s]" % baseUrl)
        up = urlparser()
        urltab = []
        tried = 0
        working = 0
        start = time.time()
        # fast hosters of every language first, the slow vidhide mirrors only when nothing else worked
        for mirror in sorted(self.embed69Mirrors(baseUrl), key=lambda m: m["cost"]):
            if tried >= 12 or working >= 4:
                break
            if urltab and time.time() - start > 8:
                break  # mirrors resolve one after another - do not keep the user waiting for more
            tried += 1
            links = up.getVideoLinkExt(mirror["url"])
            if links:
                working += 1
            for item in links:
                item["name"] = ("%s %s" % (mirror["name"], ensure_str(item.get("name") or ""))).strip()
                urltab.append(item)
        return urltab

    def embed69Mirrors(self, baseUrl):  # add 241026
        # the hoster mirrors of an embed69.org page as [{'name': '<language> <hoster>', 'url': <embed>, 'lang': 'LAT',
        # 'cost': 0 fast .. 2 slow}], NOT resolved - hosts list every mirror as its own server. The links are encrypted: AES-256-CBC (IV = first
        # 16 bytes) with the key sha256(challenge + nonce + salt) of a sha256 proof of work (POW_CHALLENGE /
        # POW_DIFFICULTY / POW_SALT); older pages: GibberishAES (OpenSSL "Salted__") or a raw key ("const bytes" /
        # "safeServer"), or a JWT-like token with the link in its base64 payload (".eyJs...")
        baseUrl = strwithmeta(baseUrl)
        url = str(baseUrl).replace("/player.pelisserieshoy.com/", "/embed69.org/")
        if url.startswith("//"):
            url = "https:" + url
        origin = urlparser.getDomain(url, False)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        HTTP_HEADER["Referer"] = baseUrl.meta.get("Referer", origin)
        sts, data = self.cm.getPage(url, {"header": HTTP_HEADER})
        if not sts:
            return []
        try:
            files = re.search(r"dataLink\s*=\s*(\[.+?\])\s*;", data, re.S)
            files = json_loads(files.group(1)) if files else []
        except Exception:
            printExc()
            files = []
        if not files:
            SetIPTVPlayerLastHostError(_("Content not available"))
            return []

        def aesCbc(raw, key, iv):
            decrypter = pyaes.Decrypter(pyaes.AESModeOfOperationCBC(key, iv))
            return ensure_str(decrypter.feed(raw) + decrypter.feed())

        def b64(value):
            value = ensure_str(value).strip()
            return base64.b64decode(value + "=" * (-len(value) % 4))

        powKey = [None]

        def getPowKey():
            if powKey[0] is None:
                powKey[0] = b""
                challenge = re.search(r"POW_CHALLENGE\s*=\s*['\"]([^'\"]+)['\"].+?POW_DIFFICULTY\s*=\s*(\d+).+?POW_SALT\s*=\s*['\"]([^'\"]+)['\"]", data, re.S)
                if challenge:
                    challenge, prefix, salt = challenge.group(1), "0" * int(challenge.group(2)), challenge.group(3)
                    nonce = 0
                    while nonce < 5000000:  # difficulty 3 = 4096 hashes on average
                        if sha256(ensure_binary("%s%d" % (challenge, nonce))).hexdigest().startswith(prefix):
                            powKey[0] = sha256(ensure_binary("%s%d%s" % (challenge, nonce, salt))).digest()
                            break
                        nonce += 1
            return powKey[0]

        secret = self.cm.ph.getSearchGroups(data, r"""const\s+(?:bytes|safeServer)\s*=[^'"]*['"]([^'"]+)['"]""")[0]

        def decryptLink(link):
            link = ensure_str(link).replace("\\/", "/").strip()
            if link.startswith("http"):
                return link
            token = re.search(r"\.(eyJ[A-Za-z0-9_\-]+)\.", link)
            if token:
                try:
                    payload = json_loads(ensure_str(base64.urlsafe_b64decode(ensure_binary(token.group(1) + "=" * (-len(token.group(1)) % 4)))))
                    return ensure_str(payload.get("link") or "")
                except Exception:
                    printExc()
                    return ""
            plain = ""
            try:
                raw = b64(link)
            except Exception:
                return ""
            key = getPowKey()
            if key:
                try:
                    plain = aesCbc(raw[16:], key[:32], raw[:16])
                except Exception:
                    plain = ""
            if not plain.startswith("http") and secret:
                if raw[:8] == b"Salted__":
                    # GibberishAES / CryptoJS passphrase: OpenSSL EVP_BytesToKey (MD5) -> key 32 + IV 16
                    password, material, prev = ensure_binary(secret), b"", b""
                    while len(material) < 48:
                        prev = md5(prev + password + raw[8:16]).digest()
                        material += prev
                    try:
                        plain = aesCbc(raw[16:], material[:32], material[32:48])
                    except Exception:
                        plain = ""
                else:
                    key = ensure_binary(secret)
                    if len(key) not in (16, 24, 32):
                        key = (key + b"\x00" * 32)[:32]
                    try:
                        plain = aesCbc(raw[16:], key, raw[:16])
                    except Exception:
                        plain = ""
            plain = plain.replace("\\/", "/").strip()
            return plain if plain.startswith("http") else ""

        names = {"LAT": "Latino", "ESP": "Castellano", "SUB": "Subtitulado", "JAP": "Japonés"}
        up = urlparser()
        mirrors = []
        seen = set()
        for item in files:
            if not isinstance(item, dict):
                continue
            lang = ensure_str(item.get("video_language") or "").upper()
            embeds = [e for e in item.get("sortedEmbeds") or [] if isinstance(e, dict)] or [e for e in item.get("downloadEmbeds") or [] if isinstance(e, dict)]
            # vidhide (morencius.com) answers only after ~20 s, and like streamwish (hglink.to) it is geo-blocked
            # in some countries ("Countries are not allowed"): the other hosters of a language first
            for embed in embeds:
                embed["cost"] = {"vidhide": 2, "streamwish": 1}.get(ensure_str(embed.get("servername") or "").strip().lower(), 0)
            embeds.sort(key=lambda e: e["cost"])
            for embed in embeds:
                link = decryptLink(embed.get("link") or "")
                if link.startswith("//"):
                    link = "https:" + link
                if not self.cm.isValidUrl(link) or link in seen:
                    continue
                if up.checkHostSupport(link) != 1 or up.getParser(link) == up.pp.parserEMBED69:
                    printDBG("parserEMBED69 skip unsupported [%s]" % link)
                    continue
                seen.add(link)
                # ensure_str: py2 json gives unicode, "%s %s" with the utf-8 str "Japonés" would fail
                server = ensure_str(embed.get("servername") or "").strip() or up.getHostName(link, True)
                mirrors.append({"name": ("%s %s" % (names.get(lang, lang), server)).strip(), "url": strwithmeta(link, {"Referer": origin}), "lang": lang, "cost": embed["cost"]})
        if not mirrors:
            SetIPTVPlayerLastHostError(_("Video link not found."))
        return mirrors

    def parserMEGAMAX(self, baseUrl):  # add 031026
        # Megamax mirror page (megamax.me / share4max.com/.org / megatuktuk.store, Laravel + Inertia.js): the page JSON
        # gives the Inertia version, a partial Inertia request for the "streams" prop gives the hoster mirrors per
        # quality -> each mirror resolved through urlparser, the mirror name goes into the link name.
        # "Leech" player pages (/e/<id>, component files/leech/video) send the stream list CryptoJS-AES encrypted;
        # the passphrase is a constant of the player chunk (read again from the page's scripts when it changed)
        printDBG("parserMEGAMAX baseUrl[%s]" % baseUrl)
        ret = self._megamaxStreams(baseUrl)
        if not ret:
            return []
        url, origin, page, component, streams, urlParams = ret
        if streams.get("status", "success") != "success":
            if component == "files/leech/video" and "/e/" in url:
                # the leech backend often answers "something went wrong" - the mirror page of the same id
                # lists the hosters the file was uploaded to
                links = self.parserMEGAMAX(strwithmeta(url.replace("/e/", "/iframe/"), strwithmeta(baseUrl).meta))
                if links:
                    return links
            SetIPTVPlayerLastHostError(streams.get("msg", "") or _("Content not available"))
            return []
        if component == "files/leech/video":
            return self._megamaxLeechLinks(page, streams.get("data"), origin, urlParams)
        up = urlparser()
        urltab = []
        tried = 0
        working = 0
        start = time.time()
        for name, link in self._megamaxMirrorList(streams, up):
            if tried >= 12 or working >= 3:
                # every mirror costs requests: three working hosters are plenty (their HLS masters carry the
                # qualities); on a box each resolve takes seconds and the user gives up on a long wait
                break
            if urltab and time.time() - start > 8:
                break  # links resolve one after another - do not keep the user waiting for more mirrors
            tried += 1
            links = up.getVideoLinkExt(strwithmeta(link, {"Referer": origin}))
            if links:
                working += 1
            for item in links:
                item["name"] = ("%s %s" % (name, item.get("name", ""))).strip()
                urltab.append(item)
        return urltab

    def megamaxMirrors(self, baseUrl):  # add 211026
        # the hoster mirrors of a Megamax mirror page as [{'name': '<quality> <hoster>', 'url': <embed>}], NOT
        # resolved - for hosts that list every mirror as its own server (only the picked one is resolved);
        # [] for a leech player page / an error (the caller keeps the Megamax link itself)
        ret = self._megamaxStreams(baseUrl)
        if not ret:
            return []
        url, origin, page, component, streams, urlParams = ret
        if component == "files/leech/video" or streams.get("status", "success") != "success":
            return []
        return [{"name": name, "url": strwithmeta(link, {"Referer": origin})} for name, link in self._megamaxMirrorList(streams, urlparser())]

    def _megamaxMirrorList(self, streams, up):
        # [(name, link)] of the mirrors urlparser can resolve, slow hosters last
        def mirrorCost(mirror):
            # morencius.com (VidHide) answers every request only after ~20 s: try it after the other hosters
            return 1 if "morencius." in str(mirror.get("link") or "") else 0

        mirrors = []
        for quality in streams.get("data") or []:
            if not isinstance(quality, dict):
                continue
            label = str(quality.get("label") or quality.get("resolution") or "").replace(" (source)", "").strip()
            mirrors.extend((label, mirror) for mirror in sorted([m for m in quality.get("mirrors") or [] if isinstance(m, dict)], key=mirrorCost))
        result = []
        for label, mirror in mirrors:
            link = str(mirror.get("link") or "").strip()
            if link.startswith("//"):
                link = "https:" + link
            if not self.cm.isValidUrl(link) or up.checkHostSupport(link) != 1 or up.getParser(link) == up.pp.parserMEGAMAX:
                continue
            driver = str(mirror.get("driver") or "").strip() or up.getHostName(link, True)
            result.append((("%s %s" % (label, driver)).strip(), link))
        return result

    def _megamaxStreams(self, baseUrl):
        # (url, origin, page, component, streams, urlParams) of a Megamax page or None
        baseUrl = strwithmeta(baseUrl)
        referer = baseUrl.meta.get("Referer", "")
        # download pages: /download/<id> -> mirror page /iframe/<id>, "leech" download /d/<id> -> player /e/<id>
        url = str(baseUrl).replace("/download/", "/iframe/").replace("/d/", "/e/")
        if url.startswith("//"):
            url = "https:" + url
        # lodynet links http://megamax.me:8000/iframe/<id>: the port is closed (connect timeout ~2 min each), the
        # same page is served on https without a port
        url = re.sub(r"^https?://(megamax\.me|share4max\.(?:com|org)|megatuktuk\.store):\d+/", r"https://\1/", url)
        origin = urlparser.getDomain(url, False)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        urlParams = {"header": dict(HTTP_HEADER), "use_cookie": True, "load_cookie": True, "save_cookie": True, "cookiefile": GetCookieDir("megamax.cookie")}
        sts, data = False, ""
        if referer:
            # a Referer outside the video's allow_domain list is answered with 403, none at all always passes
            urlParams["header"]["Referer"] = referer
            sts, data = self.cm.getPage(url, urlParams)
        if not sts and not (referer and self.cm.meta.get("pycurl_error")):
            # without a Referer only after an HTTP answer (403) - not again after a connection error
            urlParams["header"] = dict(HTTP_HEADER)
            sts, data = self.cm.getPage(url, urlParams)
        path = re.sub(r"^https?://[^/]+", "", url)
        if not sts and not data and path.startswith("/"):
            # the throw-away domains (q7v3k8m2p1.top, ...) do not resolve on every network: the same id on the
            # fixed Megamax domains
            for domain in ("megamax.me", "share4max.com", "megatuktuk.store"):
                if "://%s/" % domain in url:
                    continue
                printDBG("parserMEGAMAX %s not reachable -> %s" % (origin, domain))
                sts, data = self.cm.getPage("https://%s%s" % (domain, path), urlParams)
                if sts and data:
                    url = "https://%s%s" % (domain, path)
                    origin = urlparser.getDomain(url, False)
                    break
        if not sts or not data:
            return None
        page = data.replace("&quot;", '"').replace("\\/", "/")
        version = self.cm.ph.getSearchGroups(page, r'"version"\s*:\s*"([^"]+)"')[0]
        component = self.cm.ph.getSearchGroups(page, r'"component"\s*:\s*"([^"]+)"')[0] or "files/mirror/video"
        header = dict(HTTP_HEADER)
        header.update({"Referer": url, "Accept": "text/html, application/xhtml+xml", "X-Requested-With": "XMLHttpRequest", "X-Inertia": "true",
                       "X-Inertia-Partial-Component": component, "X-Inertia-Partial-Data": "streams"})
        if version:
            header["X-Inertia-Version"] = version
        sts, data = self.cm.getPage(url, dict(urlParams, header=header))
        if not sts or not data:
            return None
        try:
            streams = json_loads(data).get("props", {}).get("streams") or {}
        except Exception:
            printExc()
            return None
        if not isinstance(streams, dict):
            return None
        return url, origin, page, component, streams, urlParams

    def _megamaxLeechLinks(self, page, encrypted, origin, urlParams):  # add 031026
        # "data": JSON string {ct, iv, s} -> {"file": <HLS master / MP4>, "type", "label"} (or a list of them)
        try:
            encrypted = json_loads(encrypted) if isinstance(encrypted, basestring) else encrypted
        except Exception:
            encrypted = None
        if not isinstance(encrypted, dict):
            return []
        plain = cryptoJSAesDecrypt(encrypted, "k7v2m4x9bqwpnj6t")
        if plain is None:
            # passphrase changed: CryptoJS.AES.decrypt(e, `<passphrase>`, ...) in one of the page's module scripts
            for script in re.findall(r'<script[^>]+type="module"[^>]+src="([^"]+)"', page)[:4]:
                sts, js = self.cm.getPage(urljoin(origin, script), dict(urlParams, header=self.cm.getDefaultHeader(browser="chrome")))
                passphrase = self.cm.ph.getSearchGroups(js, r"""AES\.decrypt\(\w+,\s*[`'"]([^`'"]+)[`'"]""")[0] if sts else ""
                if passphrase:
                    plain = cryptoJSAesDecrypt(encrypted, passphrase)
                    break
        if plain is None:
            SetIPTVPlayerLastHostError(_("Encrypted stream list - not supported"))
            return []
        try:
            sources = json_loads(plain)
        except Exception:
            printExc()
            return []
        urltab = []
        meta = {"User-Agent": self.cm.getDefaultHeader(browser="chrome")["User-Agent"], "Referer": origin, "Origin": origin.rstrip("/")}
        for source in sources if isinstance(sources, list) else [sources]:
            fileUrl = str((source or {}).get("file") or "")
            if not self.cm.isValidUrl(fileUrl):
                continue
            if "mpegurl" in str(source.get("type", "")).lower() or ".m3u8" in fileUrl:
                urltab.extend(getDirectM3U8Playlist(strwithmeta(fileUrl, meta), checkExt=False, checkContent=True, sortWithMaxBitrate=99999999))
            else:
                urltab.append({"name": str(source.get("label") or "mp4"), "url": strwithmeta(fileUrl, meta)})
        return urltab

    def parserVIDEOPLAYS(self, baseUrl):  # add 111226
        # videoplays.cfd/player.html?video=<id> (dizipalorjinal): /api/videos/<id>/token?embed_referrer=<embedding
        # site> -> {"playlist_url": HLS master on storage<n>.storagedomain.cfd}; the site must be on the player's
        # allowed domains, the subtitles come from /api/videos/<id>
        printDBG("parserVIDEOPLAYS baseUrl[%r]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        videoId = self.cm.ph.getSearchGroups(baseUrl, r"[?&]video=(\d+)")[0]
        player = urlparser.getDomain(baseUrl, False).rstrip("/")
        if not videoId:
            return []
        referer = baseUrl.meta.get("Referer", "")
        embedReferrer = urlparser.getDomain(referer, False) if referer else ""
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        HTTP_HEADER.update({"Referer": "%s/player.html?video=%s" % (player, videoId), "Accept": "application/json"})
        query = "?embed_referrer=" + urllib_quote(embedReferrer, safe="") if embedReferrer else ""
        sts, data = self.cm.getPage("%s/api/videos/%s/token%s" % (player, videoId, query), {"header": HTTP_HEADER})
        try:
            token = json_loads(data) if sts else {}
        except Exception:
            printExc()
            token = {}
        hlsUrl = token.get("playlist_url", "") if isinstance(token, dict) else ""
        if not self.cm.isValidUrl(hlsUrl):
            printDBG("parserVIDEOPLAYS no playlist [%s]" % (data[:200] if sts else self.cm.meta.get("status_code")))
            return []
        subTracks = []
        sts, data = self.cm.getPage("%s/api/videos/%s" % (player, videoId), {"header": HTTP_HEADER})
        try:
            for track in (json_loads(data).get("subtitles") or []) if sts else []:
                if isinstance(track, dict) and self.cm.isValidUrl(track.get("url", "")):
                    # "Turkish" / "English", on newer uploads "Türkçe" / "İngilizce"
                    name = ensure_str(track.get("lang") or "")
                    lang = {"turkce": "tr", "ingilizce": "en"}.get(normalizeTitle(name)) or langCode(name) or name[:2].lower()
                    title = name or lang
                    if track.get("forced"):
                        # the forced track has the same label as the full one ("Turkish" twice)
                        title = "%s (forced)" % title
                    subTracks.append({"title": title, "url": track["url"], "lang": lang, "format": "vtt"})
        except Exception:
            printExc()
        meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": player + "/", "Origin": player, "iptv_proto": "m3u8"}
        if subTracks:
            meta["external_sub_tracks"] = subTracks
        return getDirectM3U8Playlist(urlparser.decorateUrl(hlsUrl, meta), checkExt=False, checkContent=True, sortWithMaxBitrate=99999999)

    def parserSTREAMCORECDN(self, baseUrl):  # add 111226
        # streamcorecdn.com/dizi/<tmdb>/<season>/<episode> (dizipalorjinal): the page config names the HLS master
        # (src: "/play.m3u8?id=..&m=master&token=..") - 403 without the player page as Referer - and the subtitles
        # (tracksData, relative to hlsStorageDomain + hlsBasePath)
        printDBG("parserSTREAMCORECDN baseUrl[%r]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        if baseUrl.meta.get("Referer"):
            HTTP_HEADER["Referer"] = baseUrl.meta["Referer"]
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            return []
        src = self.cm.ph.getSearchGroups(data, r'\bsrc:\s*"([^"]+\.m3u8[^"]*)"')[0].replace("\\/", "/")
        if not src:
            printDBG("parserSTREAMCORECDN no master in the page")
            return []
        player = urlparser.getDomain(baseUrl, False).rstrip("/")
        hlsUrl = urljoin(baseUrl, src)
        storage = self.cm.ph.getSearchGroups(data, r'hlsStorageDomain:\s*"([^"]+)"')[0].replace("\\/", "/")
        basePath = self.cm.ph.getSearchGroups(data, r'hlsBasePath:\s*"([^"]+)"')[0].replace("\\/", "/")
        subTracks = []
        try:
            # tracksData: {"audio": [..], "subtitles": [{"name": "Türkçe", "lang": "tur", "url": "tracks/sub_1/subtitles.vtt"}]}
            tracksStart = data.find("tracksData:")
            tracks = JSONDecoder().raw_decode(data[tracksStart + 11:].lstrip())[0] if tracksStart >= 0 else {}
            for track in (tracks.get("subtitles") or []) if isinstance(tracks, dict) else []:
                url = ensure_str(track.get("url") or "") if isinstance(track, dict) else ""
                if url and not self.cm.isValidUrl(url) and storage:
                    url = storage.rstrip("/") + "/" + basePath.strip("/") + "/" + url.lstrip("/")
                if self.cm.isValidUrl(url):
                    code = ensure_str(track.get("lang") or "")
                    lang = langCode(code) or code[:2]
                    title = ensure_str(track.get("name") or "") or lang
                    if track.get("forced"):
                        title = "%s (forced)" % title
                    subTracks.append({"title": title, "url": url, "lang": lang, "format": "vtt"})
        except Exception:
            printExc()
        meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": str(baseUrl), "Origin": player, "iptv_proto": "m3u8"}
        if subTracks:
            meta["external_sub_tracks"] = subTracks
        return getDirectM3U8Playlist(urlparser.decorateUrl(hlsUrl, meta), checkExt=False, checkContent=True, sortWithMaxBitrate=99999999)

    def parserR2EMBED(self, baseUrl):  # add 031026
        # 71stream.one (/embed/<id>, /download/<id>: Inertia page prop "url") and ult4vid.one (/embed/<id>,
        # /en/<id>/watch: <video data-link>): one signed MP4 on Cloudflare R2
        printDBG("parserR2EMBED baseUrl[%s]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        url = str(baseUrl).replace("/download/", "/embed/")
        if url.startswith("//"):
            url = "https:" + url
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        HTTP_HEADER["Referer"] = baseUrl.meta.get("Referer", urlparser.getDomain(url, False))
        sts, data = self.cm.getPage(url, {"header": HTTP_HEADER})
        if not sts or not data:
            return []
        videoUrl = self.cm.ph.getSearchGroups(data, r'&quot;url&quot;:&quot;(https?:[^&]+?(?:&amp;[^&]+?)*)&quot;')[0]
        if not videoUrl:
            videoUrl = self.cm.ph.getSearchGroups(data, r'data-link="([^"]+)"')[0]
        videoUrl = videoUrl.replace("\\/", "/").replace("&amp;", "&")
        if not self.cm.isValidUrl(videoUrl):
            return []
        meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": urlparser.getDomain(url, False)}
        return [{"name": urlparser.getDomain(url), "url": strwithmeta(videoUrl, meta)}]

    def parserGOVID(self, baseUrl):  # add 031026
        # govid.live: /play/<token> is a gate page with the player in an iframe (govid.live/e/<id>/ or a foreign
        # hoster: voe, uqload, vinovo, vidara ...); /e/<id>/ keeps the HLS url hex-encoded in a JS constant
        printDBG("parserGOVID baseUrl[%s]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        # /d/<id>/ is the Turnstile-gated download page of the same video -> its player page /e/<id>/
        baseUrl = strwithmeta(re.sub(r"(govid\.[a-z]+)/d/(\d+)", r"\1/e/\2", baseUrl), baseUrl.meta)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        if baseUrl.meta.get("Referer"):
            HTTP_HEADER["Referer"] = baseUrl.meta["Referer"]
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts or not data:
            return []
        if "/play/" in baseUrl:
            frame = ""
            for src in re.findall(r"""<iframe[^>]+src=["']([^"']+)["']""", data):
                src = "https:" + src if src.startswith("//") else src
                if self.cm.isValidUrl(src) and ("/e/" in src or "embed" in src):
                    frame = src
                    break
            if not frame:
                return []
            if "govid." not in urlparser.getDomain(frame):
                return urlparser().getVideoLinkExt(strwithmeta(frame, {"Referer": urlparser.getDomain(baseUrl, False)}))
            HTTP_HEADER["Referer"] = str(baseUrl)
            baseUrl = strwithmeta(frame, baseUrl.meta)
            sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
            if not sts or not data:
                return []
        url = ""
        for hexUrl in re.findall(r"""["']((?:[0-9a-fA-F]{2}){20,})["']""", data):
            try:
                txt = ensure_str(unhexlify(hexUrl))
            except Exception:
                continue
            if txt.startswith("http"):
                url = txt
                break
        if not url:
            url = self.cm.ph.getSearchGroups(data, r"""["']((?:https?:)?//[^"']+?\.(?:m3u8|mp4)(?:\?[^"']*)?)["']""")[0]
            url = "https:" + url if url.startswith("//") else url
        if not self.cm.isValidUrl(url):
            return []
        host = urlparser.getDomain(baseUrl, False)
        # playlist and segments answer 404 without the player's Referer
        url = urlparser.decorateUrl(url, {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": host, "Origin": host[:-1]})
        if ".m3u8" not in url:
            return [{"name": "MP4", "url": url}]
        url.meta["iptv_proto"] = "m3u8"
        return getDirectM3U8Playlist(url, checkExt=False, sortWithMaxBitrate=99999999) or [{"name": "HLS", "url": url}]

    def parserALBAPLAYER(self, baseUrl):  # add 031026
        # AlbaPlayer server picker (w.anaplayer.online/albaplayer/<slug>/): every "?serv=N" tab carries one hoster
        # iframe (cdnplus, mp4plus, anafast, vidoba, vidspeed, ok.ru ...) -> the first working ones through urlparser
        printDBG("parserALBAPLAYER baseUrl[%s]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        if baseUrl.meta.get("Referer"):
            HTTP_HEADER["Referer"] = baseUrl.meta["Referer"]
        pageUrl = str(baseUrl).split("?", 1)[0]
        sts, data = self.cm.getPage(pageUrl, {"header": HTTP_HEADER})
        if not sts or not data:
            return []
        tabs = []
        for tab, name in re.findall(r"""<a[^>]+href=["']([^"']*?\?serv=\d+)["'][^>]*>([^<]*)</a>""", data):
            tabs.append((urljoin(pageUrl, tab.replace("&amp;", "&")), name.strip()))
        if not tabs:
            tabs = [(pageUrl, "")]
        up = urlparser()
        urltab = []
        found = 0
        for tab, name in tabs:
            if found >= 3:
                break
            if tab != pageUrl:
                sts, data = self.cm.getPage(tab, {"header": HTTP_HEADER})
                if not sts or not data:
                    continue
            frame = self.cm.ph.getSearchGroups(data, r"""<iframe[^>]+src=["']([^"']+)["']""")[0].replace("&amp;", "&")
            frame = "https:" + frame if frame.startswith("//") else frame
            if not self.cm.isValidUrl(frame) or up.checkHostSupport(frame) != 1 or up.getParser(frame) == up.pp.parserALBAPLAYER:
                continue
            links = up.getVideoLinkExt(strwithmeta(frame, {"Referer": urlparser.getDomain(pageUrl, False)}))
            if links:
                found += 1
            for item in links:
                item["name"] = ("%s %s" % (name or up.getHostName(frame, True), item.get("name", ""))).strip()
                urltab.append(item)
        return urltab

    def parserGUPLOAD(self, baseUrl):
        printDBG("parserGUPLOAD baseUrl[%s]" % baseUrl)
        host = urlparser.getDomain(baseUrl, False)
        HTTP_HEADER = self.cm.getDefaultHeader()
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            return []
        urltab = []
        cfg = {}
        match = re.search(r"""decodePayload.*?['\"]([A-Za-z0-9+/=]+)['\"]""", data)
        if match:
            try:
                cfg = json_loads(ensure_str(base64.b64decode(match.group(1))).split("|", 1)[1])
            except Exception:
                printExc()
        else:
            # fix 071026: decodePayload is gone - the player config is now _dp('<id>~<base64>'), the bytes XORed with a key
            # that the page assembles as _p=['G7#k','P!2q',...];return _p[0]+_p[1]+... ; videoUrl = .../hls/<id>/720p.m3u8
            # whose MPEG-TS segments are disguised as .jpg (image/jpeg) -> hlsdl buffering via requireDownloaderForDisguisedHls
            keyMatch = re.search(r"""_p\s*=\s*\[([^\]]+)\]\s*;\s*return\s+_p\[0\]""", data)
            key = "".join(re.findall(r"""['"]([^'"]*)['"]""", keyMatch.group(1))) if keyMatch else "G7#kP!2qZxV9mRwL"
            match = re.search(r"""_dp\(\s*['"][0-9a-f]*~([A-Za-z0-9+/=\\]+)['"]\s*\)""", data)
            if match and key:
                try:
                    raw = bytearray(base64.b64decode(match.group(1).replace("\\/", "/")))
                    keyBytes = bytearray(ensure_binary(key))
                    cfg = json_loads(ensure_str(bytes(bytearray(c ^ keyBytes[i % len(keyBytes)] for i, c in enumerate(raw)))))
                except Exception:
                    printExc()
        url = (cfg.get("videoUrl") or "") if isinstance(cfg, dict) else ""
        if not url:
            if "File removed" in data or "File not found" in data or "Video not found" in data:
                SetIPTVPlayerLastHostError(_("The video has been removed."))
            else:
                SetIPTVPlayerLastHostError(_("Video link not found."))
            return []
        url = urlparser.decorateUrl(urljoin(host, url), {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": host, "Origin": host[:-1]})
        urltab.extend(requireDownloaderForDisguisedHls(getDirectM3U8Playlist(url, checkContent=True, sortWithMaxBitrate=99999999)))
        return urltab

    def parserSTREAMCASH(self, baseUrl):  # add 031026 - streamcash.to /watch/<id> (fenixsite), goodstream.vip/embed/<id> (bajeczki): same player
        printDBG("parserSTREAMCASH baseUrl[%s]" % baseUrl)
        urltab = []
        subTracks = []
        host = urlparser.getDomain(baseUrl, False)
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER["Referer"] = strwithmeta(baseUrl).meta.get("Referer", host)
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            return []
        # window.__PCr = base64 JSON {"src": ".../index.m3u8", "subs": [{"src", "srclang", "label", "default"}], ...}
        match = re.search(r"""window\.__PCr\s*=\s*['"]([A-Za-z0-9+/=]+)['"]""", data)
        if not match:
            return []
        try:
            cfg = match.group(1)
            cfg = json_loads(ensure_str(base64.b64decode(cfg + "=" * (-len(cfg) % 4))))
        except Exception:
            printExc()
            return []
        url = (cfg.get("src") or "") if isinstance(cfg, dict) else ""
        if not url:
            return []
        url = urljoin(host, url)
        # Serbian/Croatian/Bosnian first, then the default track (sometimes a mislabelled Serbian one)
        for sub in sorted(cfg.get("subs", []) or [], key=lambda s: 0 if s.get("srclang", "") in ("rs", "sr", "hr", "bs") else (1 if s.get("default") else 2)):
            src = sub.get("src", "")
            if not src:
                continue
            lang = sub.get("srclang", "") or "und"
            subTracks.append({"title": lang.upper() if lang != "und" else sub.get("label", ""), "url": urljoin(host, src), "lang": lang, "format": "vtt"})
        isHls = ".m3u8" in url
        url = urlparser.decorateUrl(url, {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": host, "Origin": host[:-1], "external_sub_tracks": subTracks})
        if isHls:
            urltab.extend(getDirectM3U8Playlist(url, checkContent=True, sortWithMaxBitrate=99999999))
        else:
            urltab.append({"name": urlparser.getDomain(baseUrl), "url": url})
        return urltab

    VIDSONIC_MIRROR = "https://vixeo.io/e/%s"

    def parserVIDSONIC(self, baseUrl, mirrorTried=False):  # update 201126 - vidsonic.net / vsonic.click / vixeo.io: one platform, shared file ids
        # the stream url is "|"-separated hex, hex-decoded and reversed: vixeo.io has it in data-config (base64 json,
        # "source"), vidsonic.net / vsonic.click in "const _0x1". vidsonic.net gives only a relative /uploads/<id>.mp4
        # there (404, 11.2026) - the same id plays on vixeo.io, so that mirror is the fallback
        printDBG("parserVIDSONIC baseUrl[%s]" % baseUrl)
        urltab = []
        subTracks = []
        host = urlparser.getDomain(baseUrl, False)
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER["Referer"] = baseUrl
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            data = ""
        src = ""
        m = re.search(r'data-config=(["\'])([A-Za-z0-9+/=_-]+)\1', data)
        if m:
            blob = m.group(2).replace("-", "+").replace("_", "/").rstrip("=")
            try:
                cfg = json_loads(base64.b64decode(blob + "=" * (-len(blob) % 4)).decode())
            except Exception:
                printExc()
                cfg = {}
            src = str(cfg.get("source", "") or "")
            for sub in (cfg.get("subtitles") or []):
                surl = sub.get("url") or sub.get("src") or sub.get("file") or ""
                if surl:
                    subTracks.append({"title": "", "url": "https:" + surl if surl.startswith("//") else surl, "lang": sub.get("label") or sub.get("lang") or ""})
        else:
            src = ph.search(data, r"""const\s+_0x1\s*=\s*'([^']+)';""")[0]
            sub = re.search(r'data-subtitles\s*=\s*(["\'])(?P<content>.*?)\1', data)
            if sub:
                for label, surl in re.findall(r'"lang":"([^"]+)","path":"([^"]+)', sub.group("content").replace("&quot;", '"')):
                    subTracks.append({"title": "", "url": "https:" + surl if surl.startswith("//") else surl, "lang": label})
        src = src.replace("|", "")
        url = ""
        try:
            url = "".join(chr(int(src[i:i + 2], 16)) for i in range(0, len(src), 2))[::-1]
        except ValueError:
            printExc()
        if not self.cm.isValidUrl(url):
            fileId = ph.search(baseUrl, r"/(?:e|d|v|embed)/([0-9a-zA-Z]+)")[0]
            if not mirrorTried and fileId and "vixeo.io" not in host:
                printDBG("parserVIDSONIC no stream url [%s] -> vixeo.io mirror" % url[:80])
                return self.parserVIDSONIC(strwithmeta(self.VIDSONIC_MIRROR % fileId, getattr(baseUrl, "meta", {})), True)
            return []
        url = urlparser.decorateUrl(url, {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": host, "Origin": host[:-1], "external_sub_tracks": subTracks})
        if ".m3u8" in url:
            urltab.extend(getDirectM3U8Playlist(url))
        else:
            urltab.append({"name": "MP4", "url": url})
        return urltab

    def parserVIDCLOUD(self, baseUrl):  # add 280126
        printDBG("parserVIDCLOUD baseUrl[%s]" % baseUrl)
        host = urlparser.getDomain(baseUrl, False)
        HTTP_HEADER = self.cm.getDefaultHeader()
        url = baseUrl.split("?")[0].rsplit("/", 1)
        sts, data = self.cm.getPage("%s/getSources?id=%s" % (url[0], url[1]), {"header": HTTP_HEADER})
        if not sts:
            return []
        urltab = []
        subTracks = []
        js = json_loads(data)
        if not js.get("encrypted"):
            for s in js.get("tracks"):
                if s.get("file") and s.get("label"):
                    subTracks.append({"title": "", "url": s.get("file"), "lang": s.get("label")})
            for x in js.get("sources"):
                url = urlparser.decorateUrl(x.get("file"), {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": host, "Origin": host[:-1], "external_sub_tracks": subTracks})
                urltab.extend(getDirectM3U8Playlist(url))
        return urltab

    def parserCOVERAPI(self, baseUrl):  # update 241026 - base64 data-tabs: iframe (vidsrc network) + inline DLE player
        # coverapi.store/embed/tt<imdb>/ (filmatic, tainio-mania, tenies-online). Series: url meta "Season" + "Episode".
        printDBG("parserCOVERAPI baseUrl[%s]" % baseUrl)
        meta = baseUrl.meta if isinstance(baseUrl, strwithmeta) else {}
        baseUrl = str(baseUrl)
        host = urlparser.getDomain(baseUrl, False)
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER["Accept-Language"] = "el,en-US;q=0.9,en;q=0.8"
        if meta.get("Referer"):
            HTTP_HEADER["Referer"] = meta["Referer"]
        # fix 241026: coverapi.store answers IPv6 clients with 403 (the hosts load it IPv4-only as well)
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER, "ipv4_only": True})
        if self.cm.meta.get("status_code") == 404:  # title not (yet) in the coverapi library
            SetIPTVPlayerLastHostError(_("No stream available"))
            return []
        if not sts:
            return []

        def num(v):
            # ensure_str: py2 str() of a unicode Greek label ("Σεζόν 2") raises UnicodeEncodeError
            v = re.search(r"\d+", str(v) if isinstance(v, int) else ensure_str(v or ""))
            return int(v.group(0)) if v else 0

        season, episode = num(meta.get("Season")), num(meta.get("Episode"))
        players = []
        m = re.search(r"""data-tabs='([^']+)'""", data)
        if m:
            try:
                tabs = json_loads(m.group(1).replace("&quot;", '"'))
            except Exception:
                tabs = []
            for tab in tabs if isinstance(tabs, list) else []:
                try:
                    players.append((ensure_str(tab.get("name") or ""), tab.get("type", ""), ensure_str(base64.b64decode(tab.get("data", "")))))
                except Exception:
                    printExc()
        else:
            players.append(("", "inline", data))  # older page: player script in the page itself

        urltab = []
        for name, kind, content in players:
            links = []
            if kind == "inline":
                news_id = re.search(r"""news_id['"]?\s*:\s*['"](\d+)""", content)
                if not news_id:
                    continue
                hdr = dict(HTTP_HEADER)
                hdr.update({"Referer": baseUrl, "X-Requested-With": "XMLHttpRequest"})
                # fix 211126: "player3" is also in the div id "player3_film" of the "players" player - try both mods
                js = {}
                for mod in ("players3", "players") if "player3" in content else ("players",):
                    sts, answer = self.cm.getPage("%sengine/ajax/controller.php" % host, {"header": hdr, "ipv4_only": True}, {"mod": mod, "news_id": news_id.group(1)})
                    try:
                        js = json_loads(answer) if sts else {}
                    except Exception:
                        js = {}
                    if isinstance(js, dict) and (js.get("file") or js.get("html5")):
                        break
                if isinstance(js, dict) and not js.get("file") and js.get("html5"):
                    # fix 211126: {"html5": "<script>new Playerjs({file: "#2<base64>"})"} - the base64 carries filler
                    # blocks "//<base64 text>=" (one can sit inside another); take the innermost out until none is left
                    encoded = ph.search(js["html5"], r"""file\s*:\s*["'](#2[^"']+)""")[0][2:]
                    while True:
                        clean = re.sub(r"//(?:(?!//)[A-Za-z0-9+/])+?={1,2}", "", encoded, count=1)
                        if clean == encoded:
                            break
                        encoded = clean
                    try:
                        js = {"file": ensure_str(base64.b64decode(encoded + "=" * (-len(encoded) % 4)))} if encoded else {}
                    except Exception:
                        printExc()
                        js = {}
                    printDBG("parserCOVERAPI Playerjs file [%s]" % js.get("file", "")[:120])
                url = (js.get("file") or "").split(" or ")[0].strip() if isinstance(js, dict) else ""
                if url and (js.get("type") == "serial" or "/playlist" in url):
                    # serial: JSON playlist [{comment: "Season N", playlist: [{comment: "Episode M", file}]}]
                    sts, pl = self.cm.getPage(url, {"header": hdr, "ipv4_only": True})
                    try:
                        pl = json_loads(pl).get("playlist", []) if sts else []
                    except Exception:
                        pl = []
                    url = ""
                    if pl and isinstance(pl, list) and isinstance(pl[0], dict) and "playlist" not in pl[0]:
                        pl = [{"comment": "Season 1", "playlist": pl}]  # one season without a season level
                    # a comment without a number counts by its position, like the hosts number them
                    for sIdx, sItem in enumerate(pl):
                        if not isinstance(sItem, dict) or not isinstance(sItem.get("playlist"), list):
                            continue
                        if season and (num(sItem.get("comment")) or sIdx + 1) != season:
                            continue
                        for eIdx, p in enumerate(sItem["playlist"]):
                            if episode and isinstance(p, dict) and (num(p.get("comment")) or eIdx + 1) == episode:
                                url = ensure_str(p.get("file") or "").split(" or ")[0].strip()
                                break
                        if url or not season:
                            break
                if not url.startswith("http"):
                    continue
                url = urlparser.decorateUrl(url, {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": host, "Origin": host[:-1]})
                if ".m3u8" in url:
                    links = getDirectM3U8Playlist(url, checkExt=False, checkContent=True, sortWithMaxBitrate=99999999)
                else:
                    links = [{"name": "mp4", "url": url}]
            elif kind == "iframe":
                src = content.strip()
                if not src.startswith("http") or "youtube" in src or "trailer" in name.lower():
                    continue
                if "/embed/tv" in src:
                    if not (season and episode):
                        continue
                    if "season=" not in src:
                        src += "%sseason=%d&episode=%d" % ("&" if "?" in src else "?", season, episode)
                src = strwithmeta(src, {"Referer": baseUrl})
                if re.search(r"/embed/(?:movie|tv)\b", src):
                    links = self.parserVIDSRC(src)  # rotating vidsrc-network domains (e.g. avitdsrecamelru.fun) -> data.vidsrc.sh
                else:
                    links = urlparser().getVideoLinkExt(src)
            for item in links or []:
                if isinstance(item, dict) and item.get("url"):
                    item["name"] = ("%s %s" % (name, ensure_str(item.get("name") or ""))).strip()
                    urltab.append(item)
        return urltab

    def parserHDFILMCEHENNEMI(self, baseUrl):  # add 241026
        # hdfilmcehennemi.mobi/video/embed/<id>/ ("Close") and <site>/rplayer/<id>/ ("Rapidrame"): jwplayer with
        # sources: [{file: <var>}] with <var> = <fn>(parts), or file: (function () {...; return <fn>(parts); })(), of
        # an obfuscated decoder (new names on every request, the rplayer one inside p,a,c,k,e,d; decoy calls next to
        # it). Two decoder types: the "splice" one takes its step and seed keys out of the parts (seed + page host
        # name + an attribute of a page element + "DIV"), the other has them as string literals. Steps run
        # backwards (atob / reverse / Caesar shift), then a seeded shuffle and an XOR stream. Without a Referer of
        # the film site both pages are empty; the .mobi HLS hides its MPEG-TS segments as .jpg
        printDBG("parserHDFILMCEHENNEMI baseUrl[%s]" % baseUrl)

        def jsMod(a, b):
            return a - b * int(float(a) / b)

        def atob(codes):
            text = re.sub(r"\s", "", "".join(chr(c) for c in codes))
            return list(bytearray(base64.b64decode(text + "=" * (-len(text) % 4))))

        def domAttr(pageData, sel, attr):
            # value of attr on the element a selector names ("#id" or "[attr]") in the page HTML
            if sel.startswith("#"):
                elem = re.search(r"""<[^<>]*\sid\s*=\s*["']%s["'][^<>]*>""" % re.escape(sel[1:]), pageData)
            else:
                name = sel.strip("[]").split("=")[0].strip()
                elem = re.search(r"""<[^<>]*\s%s(?=[\s/>=])[^<>]*>""" % re.escape(name), pageData)
            if not elem:
                return ""
            value = re.search(r"""\s%s\s*=\s*["']([^"']*)["']""" % re.escape(attr), elem.group(0))
            return value.group(1) if value else ""

        def domRefs(code):
            # (selector key, attribute) of every element attribute the decoders read: .getAttribute('a'),
            # .getAttributeNode('a').value, .attributes['a'].value, .attributes.a.value, .dataset.camelCase
            code = re.sub(r"""(['"])\s*\+\s*\1""", "", code)
            refs = []
            for kind, sel, rest in re.findall(r"""(getElementById|querySelectorAll|querySelector)\(\s*['"]([^'"]+)['"]\s*\)(?:\[0\])?\s*(\.\s*(?:getAttribute(?:Node)?\(\s*['"][^'"]+['"]|attributes\s*(?:\[\s*['"][^'"]+['"]|\.[\w$]+)|dataset\s*(?:\[\s*['"][^'"]+['"]|\.[\w$]+)))""", code):
                name = re.search(r"""['"]([^'"]+)['"]|\.([\w$]+)$""", rest)
                attr = name.group(1) or name.group(2)
                if "dataset" in rest:
                    attr = "data-" + re.sub(r"([A-Z])", lambda m: "-" + m.group(1).lower(), attr)
                refs.append(("#" + sel if kind == "getElementById" else sel, attr))
            return refs

        def findCall(code):
            # (fn, arg) of the source call: sources: [{file: <var>}] + <var> = fn(...), or (since 11.2026)
            # sources: [{file: (function () {...; return fn([...]); })()}]
            var = self.cm.ph.getSearchGroups(code, r"""sources\s*:\s*\[\s*\{\s*file\s*:\s*(\w+)\s*[,}]""")[0]
            if var:
                match = re.search(r"""\b%s\s*=\s*(\w+)\(\s*(\[[^\]]*\]|"[^"]*"\.split\("[^"]*"\))\s*\)""" % re.escape(var), code)
                if match:
                    return match.group(1), match.group(2), var
            match = re.search(r"""sources\s*:\s*\[\s*\{\s*file\s*:\s*\(\s*function\s*\(\s*\)\s*\{.*?return\s+(\w+)\(\s*(\[[^\]]*\]|"[^"]*"\.split\("[^"]*"\))\s*\)""", code, re.S)
            if match:
                return match.group(1), match.group(2), ""
            return "", "", var

        def decodeCall(code, fn, arg, pageData, hostName):
            if arg.startswith("["):
                parts = [ensure_str(x) for x in json_loads(arg)]
            else:
                text, sep = re.match(r"""^"([^"]*)"\.split\("([^"]*)"\)""", arg).groups()
                parts = ensure_str(json_loads('"%s"' % text)).split(ensure_str(json_loads('"%s"' % sep)))
            start = re.search(r"(?:function\s+%s\s*\(|\b%s\s*=\s*function\s*\()" % (fn, fn), code)
            if not start:
                return ""
            full = code[start.start():start.start() + 8000]
            body = full[:full.find("return ")]

            def num(pattern, defaults):
                # the decoder's constants (they differ between decoder builds), else the known ones
                match = re.search(pattern, full)
                return tuple(int(x) for x in match.groups() if x.isdigit()) if match else defaults

            xorMul = 0
            if ".splice(" in body:
                n = len(parts) - 2
                steps = parts.pop(8 + n % 5)
                seed = parts.pop(n % 7)
                # the seed grows by the page host name, an attribute of a page element and a tag name, in the
                # order of the decoder's "+=" lines
                for line in re.findall(r"\w+\s*\+=\s*([^;]+);", body):
                    ref = domRefs(line)
                    if "location" in line:
                        seed += hostName
                    elif ref:
                        seed += domAttr(pageData, ref[0][0], ref[0][1])
                    elif "tagName" in line:
                        seed += "DIV"
                # h = (h * hMul + c) % hMod; s = (s + ((c << shl) ^ i)) & 255
                hMul, hMod = num(r"([\w$]+)\s*=\s*\(\s*\1\s*\*\s*(\d+)\s*\+\s*[a-zA-Z_$][\w$]*\s*\)\s*%\s*(\d+)", (37, 241))
                shl, = num(r"\(\s*[\w$]+\s*<<\s*(\d+)\s*\)\s*\^", (1,))
                h = s = 0
                for i, c in enumerate(bytearray(ensure_binary(seed))):
                    h = (h * hMul + c) % hMod
                    s = (s + ((c << shl) ^ i)) & 255
                keyMul, = num(r"=\s*\(\s*[\w$]+\s*\*\s*(\d+)\s*\+\s*[\w$]+\s*\)\s*%\s*256\s*,", (3,))
                incMod, incAdd = num(r"\(\s*[\w$]+\s*%\s*(\d+)\s*\)\s*\+\s*(\d+)\s*,", (11, 5))
                prngMul, prngMod = num(r"\(\s*\(\s*[\w$]+\s*\*\s*(\d+)\s*\+\s*[\w$]+\s*\)\s*%\s*(\d+)\s*\)\s*\+\s*1", (251, 65519))
                key, inc, prng = (h * keyMul + s) % 256, (s % incMod) + incAdd, ((s * prngMul + h) % prngMod) + 1
                mul, add, mod = num(r"([\w$]+)\s*=\s*\(\s*\1\s*\*\s*(\d+)\s*\+\s*(\d+)\s*\)\s*%\s*(\d+)", (97, 41, 65519))
                xorMul, = num(r"([\w$]+)\s*=\s*\(\s*\1\s*\*\s*(\d+)\s*\+\s*[a-zA-Z_$][\w$]*\s*\)\s*%\s*256", (5,))
                atobStep = self.cm.ph.getSearchGroups(full, r"""===\s*['"](.)['"]\s*\)\s*\{\s*[\w$]+\s*=\s*atob\(""")[0] or "7"
                reverseStep = self.cm.ph.getSearchGroups(full, r"""===\s*['"](.)['"]\s*\)\s*\{\s*[\w$]+\s*=\s*[\w$]+\.split\(\s*['"]{2}\s*\)\.reverse""")[0] or "3"
                base, = num(r"charCodeAt\(\s*0\s*\)\s*-\s*(\d+)\s*\)\s*%\s*26", (96,))
            else:
                keys = re.findall(r"""var\s+\w+\s*=\s*"([^"]*)"\s*;""", body)
                if len(keys) < 2:
                    return ""
                seed, steps = keys[:2]
                h = s = 0
                for i, c in enumerate(bytearray(ensure_binary(seed))):
                    h = (h * 31 + c) % 251
                    s = (s ^ (c + i)) & 255
                key, inc, prng = (h + s) % 256, (h % 13) + 3, ((h * 256 + s) % 65521) + 1
                atobStep, reverseStep, base, mul, add, mod = "b", "v", 64, 75, 74, 65537
            data = list(bytearray(ensure_binary("".join(parts))))
            for step in reversed(steps):
                if step == atobStep:
                    data = atob(data)
                elif step == reverseStep:
                    data.reverse()
                else:
                    shift = jsMod(26 - jsMod(ord(step) - base, 26), 26)
                    data = [(c - (65 if c <= 90 else 97) + shift) % 26 + (65 if c <= 90 else 97) if (65 <= c <= 90 or 97 <= c <= 122) else c for c in data]
            swaps = [0] * len(data)
            for i in range(len(data) - 1, 0, -1):
                prng = (prng * mul + add) % mod
                swaps[i] = prng % (i + 1)
            for i in range(1, len(data)):
                j = swaps[i]
                data[i], data[j] = data[j], data[i]
            out = bytearray()
            for c in data:
                key = (key * xorMul + inc) % 256 if xorMul else (key + inc) % 256
                out.append(c ^ key)
                key = (key + c) % 256
            return ensure_str(bytes(out).decode("latin-1"))

        def jsDecodeCall(code, fn, arg, var, pageData, hostName):
            # the decoder changed: let the JS engine run it (atob/btoa for duktape, the page host for location,
            # a minimal DOM that answers getAttribute() from the page HTML)
            if var:
                match = re.search(r"""\b%s\s*=\s*\w+\([^;]*\);""" % re.escape(var), code)
                if not match:
                    return ""
                end, tail = match.end(), "print(%s);" % var
            elif fn:
                # the call sits in the player config (jwplayer(...).setup({...}) or var configs = {...} inside
                # an (() => {...})() block): run the script block that defines the decoder (the rplayer one: the
                # unpacked p,a,c,k,e,d code at the end), cut before the config statement when that is in the same
                # block, then the call itself
                start = re.search(r"(?:function\s+%s\s*\(|\b%s\s*=\s*function\s*\()" % (fn, fn), code)
                if not start:
                    return ""
                stop = code.find("</script>", start.start())
                end = stop if stop >= 0 else len(code)
                match = re.search(r"""sources\s*:\s*\[\s*\{\s*file\s*:\s*\(\s*function""", code[start.start():end])
                if match:
                    starts = [m.start() for m in re.finditer(r"""\b(?:var|let|const)\s+[\w$]+\s*=\s*(?:jwplayer\b|\{)|\bjwplayer\s*\(""", code[start.start():start.start() + match.start()])]
                    end = start.start() + (starts[-1] if starts else match.start())
                tail = "print(%s(%s));" % (fn, arg)
            else:
                return ""
            # the script block of the call, from its start (the unpacked code follows a "<script>" line too)
            tag = code.rfind("<script", 0, end)
            begin = code.find(">", tag) + 1 if tag >= 0 else 0
            attrs = dict(("%s|%s" % (sel, attr), domAttr(pageData, sel, attr)) for sel, attr in domRefs(code))
            jscode = ['var window = {location: {hostname: "%s"}}; var self = window; var document = window; var location = window.location;' % hostName,
                      'var __A = %s; function __el(k) { var at = {}, ds = {}, p, a;' % json_dumps(attrs),
                      'for (p in __A) { if (p.substring(0, p.indexOf("|")) !== k) { continue; } a = p.substring(p.indexOf("|") + 1); at[a] = {name: a, value: __A[p]};',
                      'if (a.indexOf("data-") === 0) { ds[a.substring(5).replace(/-([a-z])/g, function (m, c) { return c.toUpperCase(); })] = __A[p]; } }',
                      'return {id: k, tagName: "DIV", attributes: at, dataset: ds, getAttribute: function (n) { return at[n] ? at[n].value : null; },',
                      'getAttributeNode: function (n) { return at[n] || null; }}; }',
                      'window.getElementById = function (i) { return __el("#" + i); }; window.querySelector = function (s) { return __el(s); };',
                      'window.querySelectorAll = function (s) { return [__el(s)]; }; window.createElement = function (t) { return {tagName: String(t).toUpperCase()}; };',
                      'if (typeof atob === "undefined") { var B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";',
                      'atob = function (s) { s = String(s).replace(/[^A-Za-z0-9+\\/]/g, ""); var o = "", b = 0, n = 0;',
                      'for (var i = 0; i < s.length; i++) { b = (b << 6) | B64.indexOf(s.charAt(i)); n += 6;',
                      'if (n >= 8) { n -= 8; o += String.fromCharCode((b >> n) & 255); } } return o; };',
                      'btoa = function (s) { return s; }; }',
                      code[begin:end], tail]
            ret = js_execute("\n".join(jscode))
            return ensure_str(ret.get("data", "")).strip() if ret.get("sts") and ret.get("code", 0) == 0 else ""

        HTTP_HEADER = self.cm.getDefaultHeader()
        # the film site or the player's own host (both pages accept that one too)
        HTTP_HEADER["Referer"] = getattr(baseUrl, "meta", {}).get("Referer", "") or urlparser.getDomain(baseUrl, False)
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts or "jwplayer" not in data:
            SetIPTVPlayerLastHostError(_("Video link not found."))
            return []
        pageUrl = self.cm.meta.get("url", baseUrl)
        hostName = urlparser.getDomain(pageUrl)
        host = "https://%s/" % hostName
        code = data + "\n<script>\n" + get_packed_data(data)
        fn, arg, var = findCall(code)
        videoUrl = ""
        if fn:
            try:
                videoUrl = decodeCall(code, fn, arg, data, hostName)
            except Exception:
                printExc()
        if not self.cm.isValidUrl(videoUrl) and (fn or var):
            videoUrl = jsDecodeCall(code, fn, arg, var, data, hostName)
        if not self.cm.isValidUrl(videoUrl):
            SetIPTVPlayerLastHostError(_("Video link not found."))
            return []
        subTracks = []
        tracks = self.cm.ph.getSearchGroups(code, r"""tracks\s*:\s*(\[\s*\{.*?\}\s*\])""")[0]
        try:
            tracks = json_loads(tracks) if tracks else []
        except Exception:
            printExc()
            tracks = []
        for track in tracks if isinstance(tracks, list) else []:
            if not isinstance(track, dict) or track.get("kind", "captions") != "captions" or not track.get("file"):
                continue
            label = ensure_str(track.get("label") or "").strip()
            lang = ensure_str(track.get("language") or "").strip()
            if not lang:
                # .mobi labels are English names ("Turkish", "English"), rplayer has "language" too
                lang = {"turkish": "tr", "english": "en", "french": "fr", "german": "de", "spanish": "es", "portuguese": "pt", "arabic": "ar"}.get(label.lower(), label.lower()[:2])
            subTracks.append({"title": label or lang, "url": self.cm.getFullUrl(ensure_str(track["file"]), pageUrl), "lang": lang, "format": "vtt"})
        meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": host, "Origin": host[:-1]}
        if subTracks:
            meta["external_sub_tracks"] = subTracks
        if ".mp4" in videoUrl.split("?")[0].lower() and "/hls" not in videoUrl:
            return [{"name": "mp4", "url": urlparser.decorateUrl(videoUrl, meta)}]
        url = urlparser.decorateUrl(videoUrl, dict(meta, iptv_proto="m3u8"))
        # .mobi dual-audio titles: variant and audio playlists are .txt (video-only variant + Turkish / original
        # audio renditions), variantCheck=False keeps them HLS so the audio gets merged in; Turkish audio first
        urltab = getDirectM3U8Playlist(url, checkExt=False, variantCheck=False, checkContent=True, sortWithMaxBitrate=99999999)
        urltab.sort(key=lambda item: 0 if re.match(r"\[(?:Turkish|Türkçe)[\] ]", item.get("name", "")) else 1)
        return requireDownloaderForDisguisedHls(urltab)

    def parserDIZIPAL(self, baseUrl):  # add 141126 (dizipal's own player, host_name "dizipal" - its domain changes)
        # <player>/embed-<id>.html (Referer: the film site) -> fetch('/dl?op=get_stream...') = {"url": master.m3u8};
        # the JSON answers {"error":"unauthorized"} without Sec-Fetch-Site. HLS + segments want the player as Referer;
        # the audio languages come as alternative renditions (one merged link each), subtitles in the Playerjs setup
        printDBG("parserDIZIPAL baseUrl[%s]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        HTTP_HEADER["Referer"] = baseUrl.meta.get("Referer", "")
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            return []
        streamPath = self.cm.ph.getSearchGroups(data, r"""fetch\(\s*['"]([^'"]*op=get_stream[^'"]*)['"]""")[0]
        if not streamPath:
            SetIPTVPlayerLastHostError(_("Video link not found."))
            return []
        origin = self.cm.ph.getSearchGroups(baseUrl, r"^(https?://[^/]+)")[0]
        apiHeader = dict(HTTP_HEADER, Referer=str(baseUrl), Accept="*/*")
        apiHeader["Sec-Fetch-Site"] = "same-origin"
        sts, js = self.cm.getPage(origin + streamPath if streamPath.startswith("/") else streamPath, {"header": apiHeader})
        if not sts:
            return []
        try:
            js = json_loads(js)
        except Exception:
            printExc()
            return []
        hlsUrl = ensure_str(js.get("url", "")) if isinstance(js, dict) else ""
        if not self.cm.isValidUrl(hlsUrl):
            printDBG("parserDIZIPAL get_stream: %s" % js)
            SetIPTVPlayerLastHostError(_("Video link not found."))
            return []
        meta = {"Referer": origin + "/", "Origin": origin, "User-Agent": HTTP_HEADER["User-Agent"]}
        subTracks = []
        subSetup = self.cm.ph.getSearchGroups(data, r'"subtitle"\s*:\s*"([^"]+)"')[0]
        for label, path in re.findall(r'\[([^\]]+)\]([^,"\s]+\.(?:vtt|srt))', subSetup):
            label = label.strip()
            lang = {"turkce": "tr", "türkçe": "tr", "english": "en", "ingilizce": "en"}.get(label.lower(), label[:2].lower())
            subUrl = path if path.startswith("http") else origin + "/" + path.lstrip("/")
            subTracks.append({"title": label, "url": subUrl, "lang": lang, "format": "vtt" if subUrl.endswith(".vtt") else "srt"})
        if subTracks:
            meta["external_sub_tracks"] = subTracks
        urltab = getDirectM3U8Playlist(urlparser.decorateUrl(hlsUrl, meta), checkContent=True, sortWithMaxBitrate=99999999)
        return urltab or [{"name": "HLS", "url": urlparser.decorateUrl(hlsUrl, dict(meta, iptv_proto="m3u8"))}]

    def parserMEGAFILES(self, baseUrl):  # update 270226
        printDBG("parserMEGAFILES baseUrl[%s]" % baseUrl)
        host = urlparser.getDomain(baseUrl, False)
        HTTP_HEADER = self.cm.getDefaultHeader()
        urltab = []
        subTracks = []
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            return []
        var = re.findall(r'var\s+(\w+)\s*=\s*"([^"]*)"', data)
        if var:
            ids = dict(var)
            mid = ids.get("movieId")
            user_id = "zh&72ciO39tgH5" + "_" + ids.get("userId")
            vrf = generate_vrf(mid, user_id)
            url = "%sapi/%s/servers?id=%s&type=%s&v=%s&vrf=%s&imdbId=%s" % (host, mid, mid, ids.get("movieType"), ids.get("v"), vrf, ids.get("imdbId", "null"))
            var = re.findall(r"var\s+(\w+)\s*=\s*(\d+);", data)
            if var:
                tv = dict(var)
                url += "&season=%s&episode=%s" % (tv.get("season"), tv.get("episode"))
            sts, data = self.cm.getPage(url, {"header": HTTP_HEADER})
            if not sts:
                return []
            js = json_loads(data).get("data")
            url = "%sapi/source/%s" % (host, js[0].get("hash"))
            sts, data = self.cm.getPage(url, {"header": HTTP_HEADER})
            if not sts:
                return []
            js = json_loads(data).get("data")
            if isinstance(js.get("subtitles"), list):
                subTracks = [{"title": "", "url": sub.get("file"), "lang": sub.get("label")} for sub in js.get("subtitles", []) if sub.get("file") and sub.get("label")]
            url = urlparser.decorateUrl(js.get("source"), {"User-Agent": HTTP_HEADER["User-Agent"], "Accept": "*/*", "Referer": host, "Origin": host[:-1], "external_sub_tracks": subTracks})
            urltab.extend(getDirectM3U8Playlist(url))
        return urltab

    def parserVIXSRC(self, baseUrl):  # fix 300526, update 291026 - vixcloud.cc embed urls (StreamingCommunity)
        printDBG("parserVIXSRC baseUrl[%s]" % baseUrl)
        urltab = []
        baseUrl = strwithmeta(baseUrl)
        host = urlparser.getDomain(baseUrl, False)
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER["Referer"] = baseUrl.meta.get("Referer", host)
        if "/embed/" in baseUrl:
            # a ready embed url with its token (vixcloud.cc of StreamingCommunity's iframe)
            src = str(baseUrl).replace("&amp;", "&")
        else:
            sts, data = self.cm.getPage(baseUrl.replace(host, host + "api/"), {"header": HTTP_HEADER})
            if not sts:
                return []
            try:
                src = json_loads(data).get("src", "")
            except Exception:
                printDBG("parserVIXSRC: no JSON from the api (title not on vixsrc?)")
                return []
        if src.startswith("/"):
            src = host[:-1] + src
        HTTP_HEADER["Referer"] = host
        HTTP_HEADER["Upgrade-Insecure-Requests"] = "1"
        sts, data = self.cm.getPage(src, {"header": HTTP_HEADER})
        if not sts:
            return []
        tok = re.search(r"token':\s*'([^']+)", data)
        exp = re.search(r"expires':\s*'([^']+)", data)
        hurl = re.search(r"url:\s*'([^']+)", data)
        if not all([tok, exp, hurl]):
            return []
        url = "%s%s&token=%s&expires=%s" % (hurl.group(1), "&" if "?" in hurl.group(1) else "?", tok.group(1), exp.group(1))
        # h=1 (full HD) only where the player allows it: vixcloud answers 403 with canPlayFHD = false
        if not re.search(r"canPlayFHD\s*=\s*false", data):
            url += "&h=1"
        if "lang=it" in baseUrl:
            url += "&lang=it"
        if url.startswith("/"):
            url = host + url
        url = strwithmeta(url, {"iptv_proto": "m3u8", "User-Agent": HTTP_HEADER["User-Agent"], "Referer": src, "Accept": "*/*"})
        urltab.extend(getDirectM3U8Playlist(url, checkExt=False, variantCheck=False, sortWithMaxBitrate=99999999))
        return urltab

    def parserVIDXGO(self, baseUrl):  # add 291026
        # the token of /t/<id> runs out after ~180 s, also for the segments: the playlist is served by the local
        # relay of vidxgorelay, which asks for a new token while the film plays
        printDBG("parserVIDXGO baseUrl[%s]" % baseUrl)
        from Plugins.Extensions.IPTVPlayer.libs import vidxgorelay
        local = vidxgorelay.localUrl(baseUrl)
        if not local:
            SetIPTVPlayerLastHostError(_("No streams are available for this title yet."))
            return []
        return [{"name": "vidxgo", "url": strwithmeta(local, {"iptv_proto": "m3u8"})}]

    def parserFLYFILE(self, baseUrl):  # add 030626, update 031026 - flyf.lat is the same player, its API is on flyfile.app; fallback for files without master.m3u8
        printDBG("parserFLYFILE baseUrl[%s]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        mid = baseUrl.split("?")[0].rstrip("/").split("/")[-1]
        if "flyf.lat/" in baseUrl:
            baseUrl = strwithmeta("https://flyfile.app/embed/%s" % mid, baseUrl.meta)
        origin = urlparser.getDomain(baseUrl, False).rstrip("/")
        api = "https://api.%s/api/" % urlparser.getDomain(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER.update({"Referer": baseUrl, "Origin": origin, "Accept": "application/json, text/plain, */*",
                            "X-FlyFile-View": "embed", "x-flyfile-host": urlparser.getDomain(baseUrl),
                            "X-Embed-Referrer": baseUrl.meta.get("Referer", "")})

        assignHeader = dict(HTTP_HEADER)
        assignHeader["X-Adblock-Detected"] = "0"
        sts, data = self.cm.getPage(api + "streaming/assign/%s" % mid, {"header": assignHeader})
        if not sts:
            return []
        try:
            data = json_loads(data)
        except Exception:
            printExc()
            return []
        if not data.get("url") or not data.get("token"):
            return []
        hlsBase = "%s/hls/%s/" % (data["url"].rstrip("/"), data["token"])
        streamHeader = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": origin + "/", "Origin": origin}
        urltab = getDirectM3U8Playlist(urlparser.decorateUrl(hlsBase + "master.m3u8", streamHeader), checkContent=True, sortWithMaxBitrate=999999999)
        if urltab:
            return urltab

        # some files have no master.m3u8 on the node (404), but <quality>/index.m3u8 and audio_<lang>_<n>/index.m3u8 exist;
        # the file info lists the qualities and audio tracks
        info = {}
        sts, data = self.cm.getPage(api + "public/file/%s" % mid, {"header": HTTP_HEADER})
        if sts:
            try:
                info = json_loads(data)
            except Exception:
                printExc()
        asset = (info.get("videoAsset") if isinstance(info, dict) else None) or {}
        qualities = asset.get("qualities") or []
        if not isinstance(qualities, list):
            try:
                qualities = json_loads(qualities)
            except Exception:
                qualities = []
        audioTracks = asset.get("audioTracks") or []
        if not isinstance(audioTracks, list):
            try:
                audioTracks = json_loads(audioTracks)
            except Exception:
                audioTracks = []
        audioUrl = ""
        for idx, track in enumerate(audioTracks if isinstance(audioTracks, list) and audioTracks else [{}]):
            lang = track.get("lang") if isinstance(track, dict) else ""
            url = "%saudio_%s_%d/index.m3u8" % (hlsBase, lang or "und", idx)
            sts, data = self.cm.getPage(url, {"header": streamHeader})
            if sts and "#EXTINF" in data:
                audioUrl = url
                break
        for q in qualities:
            q = q.get("quality", "") if isinstance(q, dict) else str(q)
            if not q:
                continue
            videoUrl = urlparser.decorateUrl(hlsBase + q + "/index.m3u8", streamHeader)
            if audioUrl:
                meta = dict(videoUrl.meta)
                meta.update({"audio_url": urlparser.decorateUrl(audioUrl, streamHeader), "video_url": videoUrl, "ff_out_container": "mpegts"})
                urltab.append({"name": "FlyFile %s" % q, "url": urlparser.decorateUrl("merge://audio_url|video_url", meta)})
            else:
                urltab.append({"name": "FlyFile %s" % q, "url": videoUrl})
        return urltab

    def parserABYSS(self, baseUrl):  # add 031026 - Abyss/SoTrym player (abyssplayer.com, abysscdn.com, btg549.filmoviplex.com)
        printDBG("parserABYSS baseUrl[%s]" % baseUrl)
        import json  # stdlib on purpose: py2 e2ijson (utf8=True) would byte-encode the binary "media" string

        def ctr(data, seed):
            key = ensure_binary(md5(seed).hexdigest())
            counter = pyaes.Counter(initial_value=int(hexlify(key[:16]), 16))
            return pyaes.AESModeOfOperationCTR(key, counter=counter).encrypt(data)

        def numSeed(value):  # md5 input the player uses for numbers: every digit as its byte value
            return bytes(bytearray(int(c) if c.isdigit() else ord(c) & 0xFF for c in str(value)))

        baseUrl = strwithmeta(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader("chrome")
        HTTP_HEADER["Referer"] = baseUrl.meta.get("Referer", urljoin(baseUrl, "/"))
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            return []
        playerOrigin = urljoin(self.cm.meta.get("url", baseUrl), "/")
        m = re.search(r'''(?:const|var|let)\s+datas\s*=\s*["']([^"']+)["']''', data)
        if not m:
            printDBG("parserABYSS: no datas blob")
            return []
        try:
            # atob() gives one char per byte, JSON.parse then resolves the \uXXXX escapes inside "media"
            datas = json.loads(base64.b64decode(m.group(1)).decode("latin-1"))
        except Exception:
            printExc()
            return []
        slug, md5Id, userId = datas.get("slug"), datas.get("md5_id"), datas.get("user_id")
        media = datas.get("media")
        if not isinstance(media, dict):
            if not (media and slug and md5Id and userId):
                return []
            enc = bytes(bytearray(ord(c) & 0xFF for c in media))
            seed = "%s:%s:%s" % (userId, slug, md5Id)
            media = None
            for s in (ensure_binary(seed), numSeed(seed)):
                try:
                    media = json.loads(ctr(enc, s).decode("utf-8"))
                    break
                except Exception:
                    media = None
            if not isinstance(media, dict):
                printDBG("parserABYSS: media decrypt failed")
                return []

        cdnHeader = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": playerOrigin}
        subTracks = []
        for sub in ((datas.get("config") or {}).get("subtitles") or []):
            if isinstance(sub, dict) and sub.get("slug"):
                lang = urllib_unquote(sub.get("lang") or "")
                subTracks.append({"title": lang, "url": "https://cdn.iamcdn.net/subtitle/%s/%s.%s" % (md5Id, sub["slug"], sub.get("type") or "srt"), "lang": lang, "format": sub.get("type") or "srt"})
        if subTracks:
            cdnHeader["external_sub_tracks"] = subTracks

        urltab = []
        mp4 = media.get("mp4") or {}
        domains = [d for d in (mp4.get("domains") or []) if d]
        sources = [s for s in (mp4.get("sources") or []) if isinstance(s, dict) and s.get("status") is not False]
        sources.sort(key=lambda s: int(s.get("size") or 0), reverse=True)
        for src in sources:
            label = "%s" % (src.get("label") or src.get("res_id") or "mp4")
            if src.get("file"):  # older payloads carry a plain link
                urltab.append({"name": "abyss %s" % label, "url": urlparser.decorateUrl(src["file"].replace("\\/", "/"), cdnHeader)})
                continue
            size, resId, sub = src.get("size"), src.get("res_id"), src.get("sub") or ""
            if not (size and resId and domains):
                continue
            domain = ([d for d in domains if sub and sub in d] or [domains[int(size) % len(domains)]])[0]
            path = "/mp4/%s/%s/%s?v=%s" % (md5Id, resId, size, slug)
            token = base64.b64encode(ctr(ensure_binary(path), numSeed(size))).replace(b"=", b"")
            token = ensure_str(base64.b64encode(token).replace(b"=", b""))
            url = "%s/sora/%s/%s" % (domain if domain.startswith("http") else "https://" + domain, size, token)
            urltab.append({"name": "abyss %s" % label, "url": urlparser.decorateUrl(url, dict(cdnHeader, iptv_format="mp4"))})

        hls = media.get("hls") or {}
        for key in ("file", "url", "master", "src", "source"):
            if isinstance(hls.get(key), basestring) and hls[key]:
                urltab.extend(getDirectM3U8Playlist(urlparser.decorateUrl(hls[key].replace("\\/", "/"), cdnHeader), checkContent=True))
                break
        return urltab

    def parserHQQ(self, baseUrl):  # add 031026 - netu/hqq/waaw (netu.filmoviplex.com, hqq.to, waaw.to)
        printDBG("parserHQQ baseUrl[%s]" % baseUrl)

        def clickPoint(png):
            # centre of the opaque pixels of the 8-bit, non-interlaced PNG the player shows (palette+tRNS seen;
            # RGBA/GA/RGB/grey handled too)
            try:
                if png[:8] != b"\x89PNG\r\n\x1a\n":
                    return None
                pos, idat, trns, ihdr = 8, b"", b"", None
                while pos + 8 <= len(png):
                    ln, typ = struct.unpack(">I4s", png[pos:pos + 8])
                    chunk = png[pos + 8:pos + 8 + ln]
                    if typ == b"IHDR":
                        ihdr = struct.unpack(">IIBBBBB", chunk)
                    elif typ == b"tRNS":
                        trns = bytearray(chunk)
                    elif typ == b"IDAT":
                        idat += chunk
                    elif typ == b"IEND":
                        break
                    pos += 12 + ln
                w, h, depth, ctype, _compr, _filt, interlace = ihdr
                bpp = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(ctype)
                if depth != 8 or interlace or not bpp:
                    return None
                raw = bytearray(zlib.decompress(idat))
                stride = w * bpp
                prev = bytearray(stride)
                xs = ys = n = 0
                bg = None
                for y in range(h):
                    f = raw[y * (stride + 1)]
                    line = raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)]
                    for i in range(stride):
                        a = line[i - bpp] if i >= bpp else 0
                        if f == 1:
                            line[i] = (line[i] + a) & 0xFF
                        elif f == 2:
                            line[i] = (line[i] + prev[i]) & 0xFF
                        elif f == 3:
                            line[i] = (line[i] + ((a + prev[i]) >> 1)) & 0xFF
                        elif f == 4:
                            b, c = prev[i], prev[i - bpp] if i >= bpp else 0
                            p = a + b - c
                            pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                            line[i] = (line[i] + (a if pa <= pb and pa <= pc else (b if pb <= pc else c))) & 0xFF
                    prev = line
                    for x in range(w):
                        px = line[x * bpp:(x + 1) * bpp]
                        if ctype == 3:
                            ink = (trns[px[0]] if px[0] < len(trns) else 255) >= 30
                        elif ctype in (4, 6):
                            ink = px[-1] >= 30
                        else:  # no alpha: anything that differs from the top-left background pixel
                            if bg is None:
                                bg = px
                            ink = sum(abs(px[k] - bg[k]) for k in range(bpp)) > 40
                        if ink:
                            xs += x
                            ys += y
                            n += 1
                if not n:
                    return None
                return xs // n, ys // n
            except Exception:
                printExc()
                return None

        baseUrl = strwithmeta(baseUrl)
        m = re.search(r'''/(?:[efv]/|watch_video\.php\?v=|embed_player\.php\?vid=)([A-Za-z0-9=+/_-]+)''', baseUrl) or \
            re.search(r'''[?&](?:v|vid)=([^&#]+)''', baseUrl)
        if not m:
            return []
        origin = urljoin(baseUrl, "/")[:-1]
        embedUrl = "%s/e/%s" % (origin, m.group(1))
        HTTP_HEADER = self.cm.getDefaultHeader("chrome")
        if baseUrl.meta.get("Referer"):
            HTTP_HEADER["Referer"] = baseUrl.meta["Referer"]
        COOKIE_FILE = GetCookieDir("hqq.cookie")
        params = {"header": HTTP_HEADER, "ipv4_only": True, "use_cookie": True, "save_cookie": True, "load_cookie": False, "cookiefile": COOKIE_FILE}
        sts, data = self.cm.getPage(embedUrl, params)
        if not sts:
            return []
        videoId = self.cm.ph.getSearchGroups(data, r"""['"]videoid['"]\s*:\s*['"]([^'"]+)""")[0]
        videoKey = self.cm.ph.getSearchGroups(data, r"""['"]videokey['"]\s*:\s*['"]([^'"]+)""")[0]
        adbn = self.cm.ph.getSearchGroups(data, r"""adbn\s*=\s*['"]([^'"]*)""")[0]
        keyOrig = self.cm.ph.getSearchGroups(data, r"""videokeyorig\s*=\s*['"]([^'"]+)""")[0] or m.group(1)
        if not videoId or not videoKey:
            printDBG("parserHQQ: no videoid/videokey (removed video?)")
            return []
        subTracks = []
        for subUrl, subLabel in re.findall(r'''file2sub\(\s*["']([^"']+)["']\s*,\s*["'][^"']*["']\s*,\s*["']([^"']*)["']''', data):
            if subUrl.startswith("//"):
                subUrl = "https:" + subUrl
            subTracks.append({"title": subLabel, "url": subUrl, "lang": subLabel, "format": subUrl.rsplit(".", 1)[-1].lower() if "." in subUrl[-5:] else "srt"})

        ajaxParams = dict(params)
        ajaxParams["load_cookie"] = True
        ajaxParams["raw_post_data"] = True
        ajaxParams["header"] = dict(HTTP_HEADER)
        ajaxParams["header"].update({"Referer": embedUrl, "Origin": origin, "X-Requested-With": "XMLHttpRequest",
                                     "Content-Type": "application/json", "Accept": "application/json, text/javascript, */*; q=0.01"})
        link = ""
        for attempt in range(3):
            sts, data = self.cm.getPage(origin + "/player/get_player_image.php", ajaxParams,
                                        json_dumps({"videoid": videoId, "videokey": videoKey, "width": 400, "height": 400}))
            if not sts or "Video not found" in data:
                return []
            try:
                img = json_loads(data)
            except Exception:
                printExc()
                return []
            if img.get("try_again") == "1" or not img.get("image"):
                GetIPTVSleep().Sleep(min(10, int(img.get("isec") or 5)))
                continue
            point = clickPoint(base64.b64decode(re.sub(r"^data:image/[a-z]+;base64,", "", img["image"])))
            printDBG("parserHQQ: click point %s" % (point,))
            x, y = point or (200, 200)
            GetIPTVSleep().Sleep(3)  # faster "clicks" are answered with try_again=1
            post = {"htoken": "", "sh": "".join(random_choice("0123456789abcdef") for _i in range(40)), "ver": "4", "secure": "0",
                    "adb": adbn, "v": urllib_quote(keyOrig, safe=""), "token": "", "gt": "", "embed_from": "0", "wasmcheck": 1,
                    "adscore": "", "click_hash": urllib_quote(img.get("hash_image", ""), safe=""), "clickx": x, "clicky": y}
            sts, data = self.cm.getPage(origin + "/player/get_md5.php", ajaxParams, json_dumps(post))
            if not sts:
                return []
            try:
                ret = json_loads(data)
            except Exception:
                printExc()
                return []
            obf = (ret.get("obf_link") or "#")[1:]
            if ret.get("try_again") == "1" or not obf:
                printDBG("parserHQQ: get_md5 try_again (attempt %d)" % attempt)
                continue
            link = "".join(chr(int(obf[i:i + 3], 16)) for i in range(0, len(obf) - 2, 3))
            break
        if not link:
            SetIPTVPlayerLastHostError(_("netu/hqq: the player check failed, try again later."))
            return []
        url = ("https:" + link) if link.startswith("//") else link
        if ".m3u8" not in url:
            url += ".mp4.m3u8"
        meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": embedUrl, "Origin": origin}
        if subTracks:
            meta["external_sub_tracks"] = subTracks
        url = urlparser.decorateUrl(url, meta)
        # the CDN (*.cfglobalcdn.com) is unreachable from some networks: without a connect timeout the request
        # hangs for minutes (TCP retries) before failing
        urltab = getDirectM3U8Playlist(url, checkExt=False, cookieParams={"timeout": 15}, checkContent=True, sortWithMaxBitrate=999999999)
        if not urltab:
            sts, data = self.cm.getPage(url, {"header": dict((k, meta[k]) for k in ("User-Agent", "Referer", "Origin")), "timeout": 15})
            if not sts and not (getattr(data, "meta", None) or self.cm.meta or {}).get("status_code"):
                SetIPTVPlayerLastHostError(_('Failed to connect to server "%s".') % self.cm.getBaseUrl(url, True))
                return []
            urltab = [{"name": "netu/hqq", "url": urlparser.decorateUrl(url, {"iptv_proto": "m3u8"})}]
        return urltab

    def parserANONMP4(self, baseUrl):  # fix 050626
        printDBG("parserANONMP4 baseUrl[%s]" % baseUrl)
        urltab = []
        host = urlparser.getDomain(baseUrl, False)
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER['Referer'] = baseUrl  # FIX: Added
        HTTP_HEADER['Origin'] = host[:-1] if host.endswith('/') else host  # FIX: Added
        # fix 071026: the embed page now posts a one-time ticket (PLAY_SEED/PLAY_SIG) to /video-api; the ticket is bound to
        # the PHPSESSID session cookie of the embed page request, so both requests must share a cookie jar
        COOKIE_FILE = GetCookieDir("anonmp4.cookie")
        params = {"header": HTTP_HEADER, "use_cookie": True, "load_cookie": False, "save_cookie": True, "cookiefile": COOKIE_FILE}
        sts, data = self.cm.getPage(baseUrl, params)
        if not sts:
            return []
        seed = self.cm.ph.getSearchGroups(data, r"PLAY_SEED\s*=\s*['\"]([^'\"]+)")[0]
        sig = self.cm.ph.getSearchGroups(data, r"PLAY_SIG\s*=\s*['\"]([^'\"]+)")[0]
        if seed and sig:
            hdr = dict(HTTP_HEADER)
            hdr.update({"Content-Type": "application/json", "X-Requested-With": "XMLHttpRequest", "Accept": "*/*"})
            params = {"header": hdr, "raw_post_data": True, "use_cookie": True, "load_cookie": True, "save_cookie": True, "cookiefile": COOKIE_FILE}
            sts, data = self.cm.getPage(host + "video-api", params, json_dumps({"ticket": seed, "sig": sig}))
            if not sts:
                return []
            try:
                js = json_loads(data)
            except Exception:
                return []
            meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": host, "Origin": host[:-1]}
            tracks = js.get("tracks") or [{"hls": js.get("hls"), "mp4": js.get("orignalmp4") or js.get("mp4") or js.get("stream_url")}]
            for x in tracks:
                name = "[%s] " % x["track_name"] if x.get("track_name") else ""
                if x.get("track_url") and not x.get("hls"):
                    sts, tdata = self.cm.getPage(x["track_url"], {"header": HTTP_HEADER})
                    try:
                        x = json_loads(tdata) if sts else {}
                    except Exception:
                        x = {}
                if x.get("hls"):
                    for p in getDirectM3U8Playlist(urlparser.decorateUrl(x["hls"], meta), sortWithMaxBitrate=99999999):
                        p["name"] = name + p.get("name", "")
                        urltab.append(p)
                elif x.get("mp4"):
                    urltab.append({"name": name + "mp4", "url": urlparser.decorateUrl(x["mp4"], meta)})
            return urltab
        url = re.search(r"fetch\('(https://cryoapi\.shadowapi\.skin/load/[^']+)'\)", data)  # FIX: Changed from SINGLE_API_URL
        if url:
            HTTP_HEADER.update({"Referer": host, "Origin": host[:-1]})
            sts, data = self.cm.getPage(url.group(1), {"header": HTTP_HEADER})
            if not sts:
                return []
            js = json_loads(data)
            if "tracks" in js:
                for x in js.get("tracks", []):
                    name = "[%s] " % x.get("track_name", "unk")
                    sts, data = self.cm.getPage(x.get("track_url"), {"header": HTTP_HEADER})
                    if not sts:
                        continue
                    js = json_loads(data)
                    url = urlparser.decorateUrl(js.get("hls"), {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": host, "Origin": host[:-1]})
                    for p in getDirectM3U8Playlist(url, sortWithMaxBitrate=99999999):  # Add language
                        p["name"] = name + p.get("name", "")
                        urltab.append(p)
            else:
                url = urlparser.decorateUrl(js.get("hls"), {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": host, "Origin": host[:-1]})
                urltab.extend(getDirectM3U8Playlist(url, sortWithMaxBitrate=99999999))
        return urltab

    def parserFILEMOONORG(self, baseUrl):  # add 181026 - filemoon.org (after ResolveURL filemoon.py, #1520)
        # the embed page (/<x>/<id>/embed) carries the playlist in data-hls-url; the playlist needs the page's cookies
        printDBG("parserFILEMOONORG baseUrl[%s]" % baseUrl)
        m = re.search(r"filemoon\.org/(\w{1,2}/[0-9a-zA-Z]+)", str(baseUrl))
        if not m:
            return []
        url = "https://filemoon.org/%s/embed" % m.group(1)
        cookieFile = GetCookieDir("filemoonorg.cookie")
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        HTTP_HEADER["Referer"] = "https://filemoon.org/"
        sts, data = self.cm.getPage(url, {"header": HTTP_HEADER, "use_cookie": True, "load_cookie": False, "save_cookie": True, "cookiefile": cookieFile})
        if not sts:
            return []
        src = ph.search(data, r"""data-hls-url=["']([^"']+)""")[0].replace("&amp;", "&")
        if not src:
            printDBG("parserFILEMOONORG no data-hls-url (removed file?)")
            return []
        meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": HTTP_HEADER["Referer"], "iptv_proto": "m3u8"}
        cookie = self.cm.getCookieHeader(cookieFile, [], False)
        if cookie:
            meta["Cookie"] = cookie
        src = urlparser.decorateUrl(urljoin(url, src), meta)
        # a removed file redirects the playlist to an html page -> no playlist content, no links
        return requireDownloaderForDisguisedHls(getDirectM3U8Playlist(src, checkExt=False, variantCheck=False, checkContent=True, sortWithMaxBitrate=99999999))

    def parserMOVIESAPI(self, baseUrl):  # add 181026 - moviesapi.to (sflix "Filemoon") and its fallback player cdn.vidspark.to
        # moviesapi.to asks its Vidora API first (/api/vidora/v1/movie/<id>, header x-player-key from the page's script);
        # without a Vidora link it opens cdn.vidspark.to, which asks the same API per server (?source=scrapify, oreon ...).
        # The keys and the server list are read from the players' scripts (cached for 6 h).
        printDBG("parserMOVIESAPI baseUrl[%s]" % baseUrl)
        baseUrl = str(baseUrl)
        if baseUrl.startswith("//"):
            baseUrl = "https:" + baseUrl
        site = re.match(r"https?://[^/?#]+", baseUrl)
        m = re.search(r"/(movie|tv)/(tt\d+|\d+)(?:[/-](\d+)[/-](\d+))?", baseUrl.split("?")[0])
        if not site or not m or (m.group(1) == "tv" and not m.group(3)):
            return []
        site = site.group(0)
        path = "/v1/tv/%s/%s/%s" % m.group(2, 3, 4) if m.group(1) == "tv" else "/v1/movie/%s" % m.group(2)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")

        def playerConfig(origin, pageUrl):
            # (x-player-key, [(server key, label)], VidSpark url) from the player's module script
            cache = getattr(self.__class__, "_moviesapiCfg", None) or {}
            if origin in cache and cache[origin][3] > time.time():
                return cache[origin][:3]
            hdr = dict(HTTP_HEADER, Referer=origin + "/")
            sts, data = self.cm.getPage(pageUrl, {"header": hdr})
            # the app script (index-* / main-*) first; vidspark loads vidstack-* and preload-helper-* before it
            scripts = re.findall(r"""<script[^>]+src=["']([^"']*/assets/[^"']+\.js)""", data) if sts else []
            scripts.sort(key=lambda s: not re.search(r"/(?:index|main)-", s))
            key = ""
            for script in scripts:
                sts, data = self.cm.getPage(urljoin(pageUrl, script), {"header": hdr})
                var = re.search(r'"x-player-key":([\w$]+)', data) if sts else None
                if var:
                    km = re.search(r"(?<![\w$])%s=`([0-9a-f]{32,})`" % re.escape(var.group(1)), data)
                    key = km.group(1) if km else ""
                    break
            if not key:
                return "", [], ""
            spark = re.search(r"`(https://[\w.-]*vidspark\.[a-z]+)`", data)
            cfg = (key, re.findall(r"\{key:`(\w+)`,label:`([^`]+)`", data), spark.group(1) if spark else "")
            printDBG("parserMOVIESAPI %s key[%s] servers%s spark[%s]" % (origin, key[:8], [s[0] for s in cfg[1]], cfg[2]))
            if key:
                cache[origin] = cfg + (time.time() + 6 * 3600,)
                self.__class__._moviesapiCfg = cache
            return cfg

        def vidora(origin, key, query, label):
            hdr = dict(HTTP_HEADER, Referer=origin + "/", Accept="application/json")
            hdr["x-player-key"] = key
            sts, data = self.cm.getPage("%s/api/vidora%s%s" % (origin, path, query), {"header": hdr})
            try:
                js = json_loads(data) if sts else {}
            except Exception:
                js = {}
            if not isinstance(js, dict) or not js.get("result"):
                return []
            links = []
            for src in js.get("sources") or []:
                if not isinstance(src, dict) or not src.get("url"):
                    continue
                meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": origin + "/", "Origin": origin}
                subs = []
                for track in src.get("tracks") or []:
                    if isinstance(track, dict) and track.get("file"):
                        lang = track.get("label") or "und"
                        subs.append({"title": lang, "url": urljoin(origin + "/", track["file"]), "lang": lang[:3].lower(), "format": "vtt" if ".vtt" in track["file"] else "srt"})
                if subs:
                    meta["external_sub_tracks"] = subs
                # oreon: one mp4 per quality; the others: one HLS master (or media playlist)
                quals = sorted((q for q in src.get("qualities") or [] if isinstance(q, dict) and q.get("url") and q.get("height")), key=lambda q: -int(q["height"]))
                for url, quality in [(q["url"], "%sp" % q["height"]) for q in quals] or [(src["url"], "")]:
                    url = urlparser.decorateUrl(urljoin(origin + "/", url), meta)
                    if ".m3u8" in url.lower():
                        # scrapify: a relay url (/p1/proxy?url=...m3u8), segments disguised as .html / .png -> hlsdl buffering
                        hls = requireDownloaderForDisguisedHls(getDirectM3U8Playlist(url, checkExt=False, variantCheck=False, checkContent=True, sortWithMaxBitrate=99999999))
                        for item in hls:
                            item["name"] = "%s %s" % (label, item.get("name", ""))
                        links.extend(hls)
                    elif "/dash-mpd?" in url or url.split("?")[0].lower().endswith(".mpd"):
                        # fix 211126: Vertex answers a DASH manifest (/dash-mpd?blob=..., no .mpd extension)
                        dash = getMPDLinksWithMeta(url, False)
                        for item in dash:
                            item["name"] = "%s %s" % (label, item.get("name", ""))
                        links.extend(dash)
                    else:
                        links.append({"name": " ".join(x for x in (label, quality, "mp4") if x), "url": url})
            return links

        sparkUrl = ""
        # fix 211126: vidspark.to itself is a front player like moviesapi.to now (its own Vidora API without a
        # server, then cdn.vidspark.to) - only the cdn.* player has the per-server API
        isSpark = "//cdn.vidspark." in site
        if not isSpark:
            key, _servers, sparkUrl = playerConfig(site, baseUrl)
            urltab = vidora(site, key, "", "Vidora") if key else []
            if urltab:
                return urltab
        spark = site if isSpark else sparkUrl or "https://cdn.vidspark.to"
        key, servers, _spark = playerConfig(spark, spark + path[3:])
        urltab = []
        if key:
            start = time.time()
            for server, label in servers:
                if _resolveTimeIsUp(start, urltab):
                    break
                urltab.extend(vidora(spark, key, "?source=" + server, "VidSpark " + label))
        return urltab

    def parserVIDROCK(self, baseUrl):  # add 030926 - vidrock.net (7reels "AdRock"); per-server AES-256-GCM blobs from a plain JSON API
        # upd 181026: vidstorm.to (vidstorm.ru redirects there, sflix) is the same player - same API and key
        printDBG("parserVIDROCK baseUrl[%s]" % baseUrl)
        m = re.search(r"(vidrock\.net|vidstorm\.(?:to|ru))/(?:api/)?(movie/\d+|tv/\d+/\d+/\d+)", baseUrl)
        if not m:
            return []
        site = "https://vidrock.net" if m.group(1) == "vidrock.net" else "https://vidstorm.to"
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER["Referer"] = site + "/"
        sts, data = self.cm.getPage("%s/api/%s" % (site, m.group(2)), {"header": HTTP_HEADER})
        if not sts:
            return []
        try:
            servers = json_loads(data)
        except Exception:
            printExc()
            return []
        cipher = python_aesgcm.new(unhexlify("7f3e9c2a8b5d1f4e6a9c3b7d2e5f8a1c4b6d9e2f5a8c1b4d7e9f2a5c8b1d4e7f"))
        urltab = []
        for name, info in servers.items():
            enc = (info or {}).get("url")
            if not enc:
                continue
            try:
                blob = base64.b64decode(enc.replace("-", "+").replace("_", "/") + "=" * (-len(enc) % 4))
                plain = cipher.open(blob[:12], blob[12:])
            except Exception:
                printExc()
                continue
            if not plain:
                continue
            if isinstance(plain, (bytes, bytearray)):
                url = plain.decode("utf-8", "ignore").strip()
            else:
                url = str(plain).strip()
            if not url.startswith("http"):
                continue
            url = urlparser.decorateUrl(url, {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": site + "/", "Origin": site})
            if info.get("type") == "hls" or ".m3u8" in url:
                # fix 021126: playlists and segments without an extension (Nova: TS behind a PNG head, Luna: plain TS),
                # exteplayer3's ffmpeg refuses them ("Invalid data found") -> hlsdl buffering
                for item in requireDownloaderForDisguisedHls(getDirectM3U8Playlist(url, checkExt=False, variantCheck=False, checkContent=True, sortWithMaxBitrate=99999999)):
                    item["name"] = "%s %s" % (name, item.get("name", ""))
                    urltab.append(item)
            else:
                urltab.append({"name": name, "url": url})
        return urltab

    def parserVIDNEO(self, baseUrl):  # fix 060726
        printDBG("parserVIDNEO baseUrl[%s]" % baseUrl)
        host = urlparser.getDomain(baseUrl, False)
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER['Referer'] = baseUrl
        HTTP_HEADER['Origin'] = host[:-1] if host.endswith('/') else host

        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            return []

        urltab = []
        r = re.search(r'({\\"src.+})]}]', data)
        if r:
            try:
                json_str = r.group(1).replace('\\', '')
                jd = json_loads(json_str)
                src = jd.get('src')

                if src:
                    if src.startswith('/'):
                        src = "https://%s%s" % (urlparser.getDomain(baseUrl), src)

                    # fix 281226: the CDN answers 403 without a playback ticket; the player fetches it from
                    # /playback-ticket ({"ticket", "exp"}, about 12 hours) and sets it as ?pt= on the master - the
                    # server then writes it into every variant and segment link itself
                    if not re.search(r"[?&]pt=", src):
                        ticketHeader = dict(HTTP_HEADER)
                        ticketHeader['Accept'] = 'application/json, text/plain, */*'
                        ticketUrl = "%splayback-ticket?src=%s" % (host if host.endswith('/') else host + '/', urllib_quote(src, safe=""))
                        sts, ticket = self.cm.getPage(ticketUrl, {"header": ticketHeader})
                        ticket = json_loads(ticket).get('ticket', '') if sts and ticket.strip().startswith('{') else ''
                        if ticket:
                            src += ("&" if "?" in src else "?") + "pt=" + urllib_quote(str(ticket), safe="")
                        else:
                            printDBG("parserVIDNEO no playback ticket")

                    url = urlparser.decorateUrl(src, {
                        "User-Agent": HTTP_HEADER["User-Agent"],
                        "Referer": baseUrl,
                        "Origin": host[:-1] if host.endswith('/') else host
                    })

                    if '.m3u8' in url.lower():
                        # fix 101026: best quality first (the master lists 720p before 1080p)
                        urltab.extend(getDirectM3U8Playlist(url, sortWithMaxBitrate=99999999))
                    else:
                        urltab.append({'name': 'VidNeo Direct', 'url': url, 'need_resolve': 0})
            except Exception:
                printExc()
                return []

        return urltab

    def parserVIDNEST(self, baseUrl):  # add 250826
        # upd 021126: every request needs a random _n, the answer {"v":2,"d","n"} is AES-256-GCM (key: sha256 of
        # "<n>|<static key>" from the player chunk); server list as in the player
        def vidnestDecrypt(resp):
            d = resp["d"].replace("-", "+").replace("_", "/")
            blob = base64.b64decode(d + "=" * (-len(d) % 4))
            key = sha256(("%s|%s" % (resp["n"], "K3p8vQ2mX9rL5wZ0fN7bG1sH4tJ6dC9_y8S3wM1nQ5pL2")).encode("utf-8")).digest()
            plain = python_aesgcm.new(key).open(blob[:12], blob[12:])
            return json_loads(plain.decode("utf-8", "ignore") if isinstance(plain, (bytes, bytearray)) else plain)

        def extractLinks(root):
            # upd 091026: the servers now answer {"streams":[{"url","quality","language","type","headers":{"Referer"}}]}
            # (moviebox, purstream, hollymoviehd, onehd) or a top-level {"url": ..., "type": "hls"} (flixhq);
            # older shapes ("sources" with file/link/label, data.stream.playlist) are still read
            links = []
            try:
                if not isinstance(root, dict):
                    return links
                stream = root.get("data")
                stream = stream.get("stream") if isinstance(stream, dict) else None
                if isinstance(stream, dict) and stream.get("playlist"):
                    links.append((stream["playlist"], "", {}, True))
                items = root.get("streams") or root.get("sources") or root.get("url") or []
                if isinstance(items, (str, type(u""))):
                    # flixhq / rogflix: HLS unless the answer says mp4 (rogflix has no type, its playlist is a master.txt)
                    items = [dict(root, url=items, type=root.get("type") or "hls")]
                elif isinstance(items, dict):
                    items = [items]
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    link = item.get("url") or item.get("file") or item.get("link") or ""
                    if not isinstance(link, (str, type(u""))) or not link:
                        continue
                    label = []
                    for key in ("language", "quality", "resolution", "label"):
                        val = item.get(key)
                        if val and isinstance(val, (str, type(u""))) and val.lower() != "auto" and val not in label:
                            label.append(val)
                    headers = item.get("headers")
                    headers = headers if isinstance(headers, dict) else {}
                    isHls = str(item.get("type", "")).lower() == "hls" or ".m3u8" in link.lower()
                    links.append((link, " ".join(label), headers, isHls))
            except Exception:
                printExc()
            return links

        printDBG("parserVIDNEST baseUrl[%s]" % baseUrl)
        urltab = []
        m = re.search(r"/(movie|tv)/(\d+)(?:/(\d+)/(\d+))?", baseUrl)
        if not m:
            return []
        mediaType, tmdbId, season, episode = m.group(1), m.group(2), m.group(3), m.group(4)
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER["Referer"] = "https://vidnest.fun/"
        HTTP_HEADER["Origin"] = "https://vidnest.fun"
        servers = ["yflix", "rogflix", "vidzee", "ophim", "flixhq", "onehd", "rpmvid", "nextgencloudfabric", "klikxxi", "hollymoviehd", "vidlink", "allmovies"]
        for server in servers:
            if mediaType == "tv" and season and episode:
                apiUrl = "https://new.vidnest.fun/%s/tv/%s/%s/%s" % (server, tmdbId, season, episode)
            else:
                apiUrl = "https://new.vidnest.fun/%s/movie/%s" % (server, tmdbId)
            apiUrl += "?_n=" + ensure_str(base64.urlsafe_b64encode(os.urandom(16))).rstrip("=")
            sts, data = self.cm.getPage(apiUrl, {"header": dict(HTTP_HEADER), "timeout": 10})
            if not sts:
                # one API host for all servers: no HTTP answer at all -> the others would run into the timeout too
                if not self.cm.meta.get("status_code"):
                    printDBG("parserVIDNEST %s: API host does not answer - other servers skipped" % server)
                    break
                continue
            try:
                root = json_loads(data)
                if root.get("v") == 2 and root.get("d"):
                    root = vidnestDecrypt(root)
            except Exception:
                printExc()
                continue
            for url, label, headers, isHls in extractLinks(root):
                if url.startswith("//"):
                    url = "https:" + url
                elif url.startswith("/"):
                    # onehd: a path on the player's relay workers
                    url = "https://long-night-d802.streamed-5.workers.dev" + url
                if not url.startswith("http"):
                    printDBG("parserVIDNEST %s: skip relative url [%s]" % (server, url))
                    continue
                path = urlparse(url).path.lower()
                if "/embed" in path or path.endswith((".php", ".html")):
                    printDBG("parserVIDNEST %s: skip player page [%s]" % (server, url))
                    continue
                params = {"User-Agent": headers.get("User-Agent") or HTTP_HEADER["User-Agent"], "Referer": headers.get("Referer") or "https://vidnest.fun/"}
                if headers.get("Origin"):
                    params["Origin"] = headers["Origin"].rstrip("/")
                if isHls:
                    params["iptv_proto"] = "m3u8"
                decoUrl = urlparser.decorateUrl(url, params)
                name = "VidNest %s" % server.capitalize()
                if label:
                    name += " %s" % label
                if isHls:
                    # most servers have playlists / segments without a usable extension -> hlsdl buffering
                    for item in requireDownloaderForDisguisedHls(getDirectM3U8Playlist(decoUrl, checkExt=False, variantCheck=False, checkContent=True, sortWithMaxBitrate=99999999)):
                        item["name"] = ("%s %s" % (name, item.get("name", ""))).strip()
                        urltab.append(item)
                else:
                    urltab.append({"name": name, "url": decoUrl})
        return urltab

    def _externalResolveAllowed(self, who):
        # upd 291026: only parserVIDCORE (vidcore / vidup / vidfast) still knows the third-party
        # enc-dec.app service, as fallback for its QuickJS run; VidLink / Peachify / Videasy
        # decrypt on the box. Opt-in (off by default), the settings screen makes the user
        # confirm twice - see iptvconfigmenu.
        try:
            from Plugins.Extensions.IPTVPlayer.components.iptvconfigmenu import IsExternalResolveAllowed
            if not IsExternalResolveAllowed():
                printDBG("%s: external link-decryption (enc-dec.app) disabled in config" % who)
                return False
        except Exception:
            printExc()
            return False
        return True

    def parserPEACHIFY(self, baseUrl):  # add 250826 / upd 091026 - decrypted on the box (no enc-dec.app any more)
        # x.eat-peach.sbs/<server>/... answers {"isEncrypted": true, "data": "<iv>.<ct>.<tag>"} (base64url parts):
        # AES-256-GCM with the static key from peachify's player chunk (the one enc-dec.app's dec-peachify used)
        printDBG("parserPEACHIFY baseUrl[%s]" % baseUrl)
        urltab = []
        m = re.search(r"/(movie|tv)/(\d+)(?:/(\d+)/(\d+))?", baseUrl)
        if not m:
            return []
        mediaType, tmdbId, season, episode = m.group(1), m.group(2), m.group(3), m.group(4)
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER["Referer"] = "https://peachify.top/"
        HTTP_HEADER["Origin"] = "https://peachify.top"
        apiBase = "https://x.eat-peach.sbs"
        cipher = python_aesgcm.new(unhexlify("d8f2a1b5e9c470814f6b2c3a5d8e7f901a2b3c4d5e3f7a8b9c0d1e2f3a4d5c6d"))

        def _b64u(s):
            s = str(s)
            return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))

        servers = ["moviebox", "air", "holly", "hr", "multi"]
        for server in servers:
            if mediaType == "tv" and season and episode:
                apiUrl = "%s/%s/tv/%s/%s/%s" % (apiBase, server, tmdbId, season, episode)
            else:
                apiUrl = "%s/%s/movie/%s" % (apiBase, server, tmdbId)
            sts, data = self.cm.getPage(apiUrl, {"header": dict(HTTP_HEADER), "timeout": 10})
            if not sts:
                # fix 091026: all servers sit on the same API host - when it gives no HTTP answer at all (curl 28
                # timeout in the box log 09.10., also DNS / connect errors on the urllib path) the other servers
                # would hang too, 10 s each; an HTTP error status (e.g. 404 for one server) still tries the next
                if not self.cm.meta.get("status_code"):
                    printDBG("parserPEACHIFY %s: API host does not answer - other servers skipped" % server)
                    break
                continue
            try:
                res = json_loads(data)
                if res.get("isEncrypted") or isinstance(res.get("data"), basestring):
                    iv, ct, tag = res["data"].split(".")
                    # libs/aesgcm checks the tag only when associated data is given, so a rotated key
                    # shows up as undecodable plain text instead of None
                    plain = cipher.open(_b64u(iv), _b64u(ct) + _b64u(tag))
                    try:
                        res = json_loads(bytes(plain).decode("utf-8"))
                    except Exception:
                        printDBG("parserPEACHIFY %s: answer cannot be decrypted (key rotated?)" % server)
                        continue
                sources = res.get("sources", [])
            except Exception:
                printExc()
                continue
            for src in sources or []:
                url = src.get("url") or src.get("file")
                if not url:
                    continue
                name = "Peachify %s" % server.capitalize()
                if src.get("dub"):
                    name += " %s" % src["dub"]
                if src.get("quality"):
                    name += " %sp" % src["quality"]
                hdr = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": "https://peachify.top/", "Origin": "https://peachify.top"}
                for key, value in (src.get("headers") or {}).items():
                    if key.lower() in ("referer", "origin", "user-agent"):
                        hdr["-".join(p.capitalize() for p in key.split("-"))] = value
                decoUrl = urlparser.decorateUrl(url, hdr)
                if ".m3u8" in url.lower():
                    for item in getDirectM3U8Playlist(decoUrl, sortWithMaxBitrate=99999999):
                        item["name"] = ("%s %s" % (name, item.get("name", ""))).strip()
                        urltab.append(item)
                else:
                    urltab.append({"name": name, "url": decoUrl})
        return urltab

    def _videasyDecrypt(self, text, seed, mediaId):  # add 091026
        # enc=2 answer of api.speedracelight.com: base64url text, XOR with an arithmetic keystream
        # (FNV-1a + murmur3 fmix32, sparse 61-slot table) keyed by (seed, tmdb id); the plain text is
        # b"mvm1" + JSON {sources, subtitles}. Port of the player bundle (via github.com/Trixjustbetter/videasy-nuvio).
        # Returns None when the magic does not match (wrong seed or the algorithm changed).
        m32 = 0xffffffff
        gold = 2654435769

        def imul(a, b):
            return (a * b) & m32

        def fmix(e):
            e &= m32
            e ^= e >> 16
            e = imul(e, 2246822507)
            e ^= e >> 13
            e = imul(e, 3266489909)
            return (e ^ (e >> 16)) & m32

        def rotl(e, t):
            e &= m32
            t &= 31
            return e if t == 0 else ((e << t) | (e >> (32 - t))) & m32

        t = 2166136261
        for ch in ensure_str(seed):
            t = imul(t ^ ord(ch), 16777619)
        s = ensure_str(text).strip().replace("-", "+").replace("_", "/").rstrip("=")
        data = bytearray(base64.b64decode(s + "=" * (-len(s) % 4)))
        table = {}
        a = fmix(fmix(t) ^ fmix((int(mediaId) & m32) ^ gold))
        for i in range(8):
            idx = a % 61
            a = rotl((a + gold) & m32, 7 + (7 & i))
            table[idx] = (a ^ fmix(a)) & m32
            a = fmix((a + idx) & m32)
        acc = fmix(2779096485 ^ a)
        stream = bytearray()
        counter = 0
        while len(stream) < len(data):
            n = acc % 61
            x = (table.get(n, 0) ^ imul(gold, counter + 1)) & m32
            v = (acc ^ x) | ((acc & x) if n in table else 0)
            v = (rotl((v + acc) & m32, 31 & n) ^ rotl(acc, 31 & imul(n, 7))) & m32
            acc = fmix((v + gold) & m32)
            table[n] = acc
            counter += 1
            stream.extend(bytearray((acc & 255, (acc >> 8) & 255, (acc >> 16) & 255, (acc >> 24) & 255)))
        plain = bytes(bytearray(b ^ k for b, k in zip(data, stream)))
        if plain[:4] != b"mvm1":
            return None
        return json_loads(ensure_str(plain[4:]))

    def parserVIDEASY(self, baseUrl):  # updated 040926 - site moved its backend from api.videasy.net to api.speedracelight.com and now requires a /seed step plus a (double URL-encoded) title for sources-with-title
        # upd 091026: the enc=2 answer is decrypted on the box (_videasyDecrypt), no enc-dec.app any more
        printDBG("parserVIDEASY baseUrl[%s]" % baseUrl)
        urltab = []
        m = re.search(r"/(movie|tv)/(\d+)(?:/(\d+)/(\d+))?", baseUrl)
        if not m:
            return []
        mediaType, tmdbId, season, episode = m.group(1), m.group(2), m.group(3), m.group(4)

        # title/year travel as plain query params on the candidate URL itself
        # (decorateParamsFromUrl only whitelists header-ish keys into .meta, so
        # we read them back out of the raw url text here instead).
        titleMatch = re.search(r"[?&]title=([^&]+)", baseUrl)
        yearMatch = re.search(r"[?&]year=([^&]+)", baseUrl)
        title = urllib_unquote(titleMatch.group(1)) if titleMatch else ""
        year = urllib_unquote(yearMatch.group(1)) if yearMatch else ""
        encTitle = urllib_quote(urllib_quote(title, safe=""), safe="")

        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER["Referer"] = "https://player.videasy.to/"
        HTTP_HEADER["Origin"] = "https://player.videasy.to"

        sts0, seedData = self.cm.getPage("https://api.speedracelight.com/seed?mediaId=%s" % tmdbId, {"header": dict(HTTP_HEADER), "timeout": 10})
        if not sts0:
            return []
        try:
            seed = json_loads(seedData).get("seed")
        except Exception:
            seed = None
        if not seed:
            return []

        # server list per smy778/EncDecEndpoints samples/videasy.py
        # ("vsrc" / "meine" endpoints 404 on the live API, left out)
        servers = ["cdn", "hdmovie", "m4uhd", "lamovie", "superflix"]
        for name in servers:
            apiUrl = ("https://api.speedracelight.com/%s/sources-with-title"
                      "?title=%s&mediaType=%s&year=%s&tmdbId=%s&imdbId=&episodeId=%s&seasonId=%s&enc=2&seed=%s"
                      % (name, encTitle, mediaType, year, tmdbId, episode or "1", season or "1", urllib_quote(ensure_str(seed), safe="")))
            sts, data = self.cm.getPage(apiUrl, {"header": dict(HTTP_HEADER), "timeout": 10})
            if not sts:
                continue
            blob = data.strip()
            if not blob or len(blob) < 10:
                continue
            try:
                result = self._videasyDecrypt(blob, seed, tmdbId)
            except Exception:
                printExc()
                continue
            if result is None:
                printDBG("parserVIDEASY %s: bad magic after decryption (algorithm changed?)" % name)
                continue

            sources = result.get("sources") if isinstance(result, dict) else None
            found = []
            if sources:
                for src in sources:
                    u = src.get("url")
                    if u:
                        found.append((u, src.get("quality")))
            else:
                # schema-agnostic fallback: walk the whole result for any
                # http(s) link ending up as a playable stream
                stack = [result]
                while stack:
                    node = stack.pop()
                    if isinstance(node, dict):
                        stack.extend(node.values())
                    elif isinstance(node, list):
                        stack.extend(node)
                    elif isinstance(node, basestring) and node.startswith("http") and (".m3u8" in node or ".mp4" in node):
                        found.append((node, None))

            for url, quality in found:
                itemName = "Videasy %s" % name.capitalize()
                decoUrl = urlparser.decorateUrl(url, {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": "https://player.videasy.to/", "Origin": "https://player.videasy.to", "iptv_use_ffmpeg": True})
                qm = re.search(r"(\d{3,4})p", url)
                if quality or qm:
                    # this link already names its own single quality (either the
                    # API told us, or it's baked into the URL, e.g. .../s1080p-.../
                    # ...m3u8) - no need to probe the playlist to discover it.
                    itemName += " %s" % (quality or ("%sp" % qm.group(1)))
                    urltab.append({"name": itemName, "url": decoUrl})
                elif ".m3u8" in url.lower():
                    # genuine multi-variant master playlist - let the helper
                    # discover the actual qualities inside it.
                    for item in getDirectM3U8Playlist(decoUrl, sortWithMaxBitrate=99999999):
                        item["name"] = ("%s %s" % (itemName, item.get("name", ""))).strip()
                        urltab.append(item)
                else:
                    urltab.append({"name": itemName, "url": decoUrl})
            if urltab:
                return urltab
        return urltab

    def parserANTHRA(self, baseUrl):  # add 121226 - player.anthra.to/movie/<tmdb> + /tv/<tmdb>/<s>/<e>
        # the page carries a signed viewing grant (about 4 h); /api/playback with it as Bearer answers the
        # stream urls. stage=bulk has every source (febbox 4K/1080p, moviebox mp4, xpass ...), stage=fast only
        # the quick ones - asked for when bulk has nothing
        printDBG("parserANTHRA baseUrl[%s]" % baseUrl)
        m = re.search(r"/(movie|tv)/(\d+)(?:/(\d+)/(\d+))?", baseUrl)
        if not m:
            return []
        mediaType, tmdbId, season, episode = m.group(1), m.group(2), m.group(3), m.group(4)
        origin = "https://player.anthra.to"
        query = [("kind", mediaType), ("tmdbId", tmdbId)]
        if mediaType == "tv":
            if not season or not episode:
                return []
            pageUrl = "%s/tv/%s/%s/%s" % (origin, tmdbId, season, episode)
            query += [("season", season), ("episode", episode)]
        else:
            pageUrl = "%s/movie/%s" % (origin, tmdbId)
        HTTP_HEADER = self.cm.getDefaultHeader()
        sts, data = self.cm.getPage(pageUrl, {"header": HTTP_HEADER})
        if not sts:
            return []
        grant = self.cm.ph.getSearchGroups(data, r'\\"grant\\":\\"([^\\"]+)')[0]
        if not grant:
            printDBG("parserANTHRA: no grant on the page")
            return []
        apiHdr = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": pageUrl, "Accept": "application/json", "Authorization": "Bearer %s" % grant}
        servers, subTracks = [], []
        for stage in ("bulk", "fast"):
            sts, data = self.cm.getPage("%s/api/playback?%s" % (origin, urllib_urlencode(query + [("stage", stage)])), {"header": apiHdr, "ignore_http_code_ranges": [(400, 499)]})
            try:
                res = json_loads(data) if sts else {}
            except Exception:
                res = {}
            if not isinstance(res, dict) or not res.get("ok"):
                printDBG("parserANTHRA: stage %s -> %s %s" % (stage, res.get("code") if isinstance(res, dict) else "", res.get("message") if isinstance(res, dict) else ""))
                continue
            playback = res.get("playback") or {}
            servers = [s for s in playback.get("servers") or [] if isinstance(s, dict) and (s.get("url") or "").startswith("http")]
            # the tracks of this stage only (bulk without servers can still list them, fast lists them again)
            subTracks = []
            for t in playback.get("textTracks") or []:
                if isinstance(t, dict) and (t.get("url") or t.get("file")):
                    subTracks.append({"title": t.get("label", ""), "url": t.get("url") or t.get("file"), "lang": t.get("language", t.get("label", ""))})
            if servers:
                break
        urltab, sources = [], set()
        # many sources are dead at any time (502 / 503 / no answer): each playlist is tried with a short
        # timeout first, a dead one is left out; after 15 s the remaining ones are listed unchecked
        deadline = time.time() + 15
        for s in servers:
            # febbox comes as "AUTO" (the master with every quality and audio track) plus one entry per
            # quality of the same source: the first one is enough
            source = s.get("sourceIdentity")
            if source:
                if source in sources:
                    continue
                sources.add(source)
            # "febbox · 4K · en": without the separator dots (bytes on py2, so no unicode literal here)
            label = ("AnThra %s" % re.sub(r"\s+[^\w\s/.-]+\s+", " ", ensure_str(s.get("label", "")))).strip()
            deco = {"User-Agent": HTTP_HEADER["User-Agent"]}
            if subTracks:
                deco["external_sub_tracks"] = subTracks
            decoUrl = urlparser.decorateUrl(s["url"], deco)
            if s.get("kind") == "hls" and time.time() < deadline:
                sts, data = self.cm.getPage(s["url"], {"header": {"User-Agent": HTTP_HEADER["User-Agent"]}, "timeout": 5})
                if not sts or "#EXTM3U" not in data[:512]:
                    printDBG("parserANTHRA: %s is dead" % label)
                    continue
                for item in getDirectM3U8Playlist(decoUrl, checkExt=False, sortWithMaxBitrate=99999999):
                    item["name"] = ("%s %s" % (label, item.get("name", ""))).strip()
                    urltab.append(item)
            else:
                urltab.append({"name": label, "url": decoUrl})
        return urltab

    def parserVIDLINK(self, baseUrl):  # add 060926 - vidlink.pro; /api/b returns the sources json directly (no 2nd decrypt)
        # upd 091026: the request token is built on the box (no enc-dec.app any more): the site's fu.wasm
        # (main.generateToken) does libsodium crypto_secretbox_easy(tmdbId + uint64_be(unix time), nonce = 24 zero
        # bytes, static key) -> base64url(nonce + mac + ciphertext). The server wants a time "now or later", so
        # now + 300 s (also covers boxes whose clock runs a few minutes slow).
        printDBG("parserVIDLINK baseUrl[%s]" % baseUrl)
        urltab = []
        m = re.search(r"/(movie|tv)/(\d+)(?:/(\d+)/(\d+))?", baseUrl)
        if not m:
            return []
        mediaType, tmdbId, season, episode = m.group(1), m.group(2), m.group(3), m.group(4)
        HTTP_HEADER = self.cm.getDefaultHeader()
        try:
            nonce = b"\x00" * 24
            key = unhexlify("c75136c5668bbfe65a7ecad431a745db68b5f381555b38d8f6c699449cf11fcd")
            box = nacl_secretbox(ensure_binary(tmdbId) + struct.pack(">Q", int(time.time()) + 300), nonce, key)
            enc = ensure_str(base64.urlsafe_b64encode(nonce + box)).rstrip("=")
        except Exception:
            printExc()
            return []
        if mediaType == "tv":
            apiUrl = "https://vidlink.pro/api/b/tv/%s/%s/%s" % (enc, season or "1", episode or "1")
        else:
            apiUrl = "https://vidlink.pro/api/b/movie/%s" % enc
        provHdr = {"User-Agent": HTTP_HEADER["User-Agent"], "Origin": "https://vidlink.pro", "Referer": "https://vidlink.pro/"}
        sts, data = self.cm.getPage(apiUrl, {"header": provHdr})
        if not sts:
            return []
        try:
            res = json_loads(data)
        except Exception:
            printExc()
            return []
        if not isinstance(res, dict):
            return []
        subTracks = []
        try:
            for c in (((res.get("stream") or {}) if isinstance(res.get("stream"), dict) else {}).get("captions") or res.get("captions") or []):
                cu = c.get("url") or c.get("file")
                if cu:
                    subTracks.append({"title": c.get("label", ""), "url": cu, "lang": c.get("language", c.get("label", ""))})
        except Exception:
            printExc()
        found = []
        stack = [res]
        seen = set()
        while stack:
            node = stack.pop()
            if isinstance(node, dict):
                stack.extend(node.values())
            elif isinstance(node, list):
                stack.extend(node)
            elif isinstance(node, basestring) and node.startswith("http") and node not in seen and (".m3u8" in node or ".mp4" in node):
                seen.add(node)
                found.append(node)
        # upd 091026: "type": "file" answers list one mp4 per quality in stream.qualities ({"1080": {"url": ...}})
        qualities = {}
        try:
            for q, item in ((res.get("stream") or {}).get("qualities") or {}).items():
                if isinstance(item, dict) and item.get("url"):
                    qualities[item["url"]] = int(q) if str(q).isdigit() else 0
        except Exception:
            printExc()
        found.sort(key=lambda u: -qualities.get(u, 0))
        for url in found:
            deco = {"User-Agent": provHdr["User-Agent"], "Referer": "https://vidlink.pro/", "Origin": "https://vidlink.pro", "iptv_use_ffmpeg": True}
            if subTracks:
                deco["external_sub_tracks"] = subTracks
            decoUrl = urlparser.decorateUrl(url, deco)
            if ".m3u8" in url.lower():
                for item in getDirectM3U8Playlist(decoUrl, sortWithMaxBitrate=99999999):
                    item["name"] = ("Vidlink %s" % item.get("name", "")).strip()
                    urltab.append(item)
            else:
                urltab.append({"name": ("Vidlink %sp" % qualities[url]) if qualities.get(url) else "Vidlink", "url": decoUrl})
        return urltab

    VIDCORE_CACHE_TTL = 1800
    VIDCORE_MAX_RUN = 120
    _vidcoreCache = {}  # page url -> (time, streams), shared by all pageParser objects

    def parserVIDCORE(self, baseUrl):  # add 030926 / upd 060926 / fix 091026 / upd 291026 - vidcore.net/.io + vidup.to + vidfast.pro/.vc (shared codebase)
        # upd 291026: resolved on the box - QuickJS runs the site's own player chunk (its bytecode VMs build the
        # requests and decrypt the answers, jsscripts/vidcore_*.js); enc-dec.app only without qjs or when that fails
        printDBG("parserVIDCORE baseUrl[%s]" % baseUrl)
        t0 = time.time()
        m = re.search(r"/(movie|tv)/([A-Za-z0-9]+)(?:/(\d+)/(\d+))?", baseUrl)
        if not m:
            return []
        mediaType, mid, season, episode = m.group(1), m.group(2), m.group(3), m.group(4)
        lowUrl = baseUrl.lower()
        if "vidfast" in lowUrl:
            host, name = "vidfast.vc", "vidfast"  # vidfast.pro redirects there
        elif "vidup" in lowUrl:
            host, name = "vidup.to", "vidup"
        else:
            host, name = "vidcore.io", "vidcore"
        ref = "https://%s/" % host
        if mediaType == "tv" and season and episode:
            pageUrl = "%stv/%s/%s/%s" % (ref, mid, season, episode)
        else:
            pageUrl = "%smovie/%s" % (ref, mid)
        # no "Chrome" in the agent: with one the player adds a devtools timing check before it starts
        userAgent = "Mozilla/5.0 (X11; Linux armv7l) AppleWebKit/537.36 (KHTML, like Gecko) Safari/537.36"
        # upd 311026: a box needs about 40 s for the player, so the answer is kept for a while. Only the streams are
        # kept: their playlists are read again below, a dead one means a new run instead of an empty list
        now = time.time()
        for key, item in list(self._vidcoreCache.items()):
            if now - item[0] > self.VIDCORE_CACHE_TTL:
                self._vidcoreCache.pop(key, None)
        cached = self._vidcoreCache.get(pageUrl)
        urltab = self._vidcoreLinks(cached[1], name, ref, userAgent) if cached else []
        if urltab:
            printDBG("parserVIDCORE: %d link(s) from the cache after %.1fs" % (len(urltab), time.time() - t0))
            return urltab
        self._vidcoreCache.pop(pageUrl, None)
        streams = None
        # vidcore_no_local: a caller whose time limit is far below the run time on a box (StreamDB: 25 s)
        if getattr(baseUrl, "meta", {}).get("vidcore_no_local"):
            printDBG("parserVIDCORE: only the external service was asked for")
        elif quickjs_available():
            streams = self._vidcoreLocal(name.capitalize(), pageUrl, userAgent)
        else:
            printDBG("parserVIDCORE: no /usr/bin/qjs (package quickjs) - only the external service is left")
        if not streams and self._externalResolveAllowed("parserVIDCORE"):
            streams = self._vidcoreEncDec(name, ref, pageUrl)
        urltab = self._vidcoreLinks(streams, name, ref, userAgent)
        if urltab:
            self._vidcoreCache[pageUrl] = (time.time(), streams)
        printDBG("parserVIDCORE: %d link(s) after %.1fs" % (len(urltab), time.time() - t0))
        return urltab

    def _vidcoreLocal(self, label, pageUrl, userAgent, maxServers=5):
        # one second tick while the player runs: the loading line tells why it takes so long and counts the seconds
        # (like parserBYSE; a framework without the status line, zadmario, just waits). qjs is stopped when the user
        # cancels (the blocked readline would keep this thread alive) and when a stuck player runs too long
        job = {"proc": None}
        notify = GetIPTVNotify()
        hasStatus = hasattr(notify, "setStatus")
        ext = getattr(threading.current_thread(), "_iptvplayer_ext", None)
        stop = threading.Event()
        start = time.time()

        def ticker():
            while not stop.is_set():
                seconds = time.time() - start
                terminated = ext is not None and ext.get("terminated")
                if terminated or seconds > self.VIDCORE_MAX_RUN:
                    proc = job["proc"]
                    if proc is not None:
                        proc.kill()
                elif hasStatus:
                    notify.setStatus("%s\n%s" % (_("Loading"), _("%s: decrypting the stream, this can take a while (%d s)") % (label, int(seconds))))
                stop.wait(1.0)

        thread = threading.Thread(target=ticker)
        thread.daemon = True
        thread.start()
        try:
            return self._vidcoreRun(job, pageUrl, userAgent, maxServers)
        finally:
            stop.set()
            if hasStatus:
                notify.setStatus(None)

    def _vidcoreLinks(self, streams, name, ref, userAgent):
        urltab = []
        for res in streams or []:
            streamUrl = res.get("url", "")
            label = ("%s %s" % (name.capitalize(), res.get("server", ""))).strip()
            # the CDN (moon.goldenkite.top / stormhive.top ...) checks the player's Referer; the
            # stream answer flags the few servers that must be fetched without one
            deco = {"User-Agent": userAgent, "iptv_use_ffmpeg": True}
            if not res.get("noReferrer"):
                deco.update({"Referer": ref, "Origin": ref[:-1]})
            subTracks = []
            for track in res.get("tracks") or []:
                if isinstance(track, dict) and track.get("file") and track.get("kind", "captions") in ("captions", "subtitles"):
                    subTracks.append({"title": track.get("label", ""), "url": track["file"], "lang": track.get("label", "")})
            if subTracks:
                deco["external_sub_tracks"] = subTracks
            decoUrl = urlparser.decorateUrl(streamUrl, deco)
            if ".m3u8" in streamUrl:
                # checkContent: a dead server answers an html error page instead of a playlist
                for item in getDirectM3U8Playlist(decoUrl, checkContent=True, sortWithMaxBitrate=99999999):
                    item["name"] = ("%s %s" % (label, item.get("name", ""))).strip()
                    urltab.append(item)
            else:
                urltab.append({"name": label, "url": decoUrl})
        # the "Euro" server has repeatedly been observed serving short ad clips
        # instead of the real movie/episode - push it to the back so it isn't
        # the first thing the user tries, without dropping it as a fallback.
        urltab.sort(key=lambda item: 1 if "euro" in item.get("name", "").lower() else 0)
        return urltab

    def _vidcoreRun(self, job, pageUrl, userAgent, maxServers):
        # add 291026: page -> "en" token + the site's webpack chunks (cached by their content-hash names) ->
        # qjs renders the player component with fake React hooks; its fetch() calls come here line by line
        # ("@@F {json}" -> one json answer line), "@@S" servers, "@@R" one stream per server, "@@D" done
        t0 = time.time()
        sts, data = self.cm.getPage(pageUrl, {"header": {"User-Agent": userAgent}})
        if not sts:
            return None
        pageUrl = self.cm.meta.get("url", pageUrl)
        token = self.cm.ph.getSearchGroups(data, r'\\"en\\":\\"([^\\"]+)')[0]
        chunks = [c for c in sorted(set(re.findall(r'(/_next/static/chunks/[^"\'\s]+?\.js)', data))) if not re.search(r"/(webpack|polyfills)-", c)]
        if not token or not chunks:
            printDBG("_vidcoreLocal: no player token[%s] / chunks[%d] on the page" % (bool(token), len(chunks)))
            return None
        # the player's page props (vidfast since 12.12.2026: "material" = the key of its bytecode string tables)
        props = {}
        flight = ""
        for part in re.findall(r'self\.__next_f\.push\((\[1,"(?:[^"\\]|\\.)*"\])\)', data):
            try:
                flight += json_loads(part)[1]
            except Exception:
                pass
        for m in re.finditer(r'\["\$","\$L\w+",null,\{', flight):
            try:
                obj = JSONDecoder().raw_decode(flight, m.end() - 1)[0]
            except Exception:
                continue
            if isinstance(obj, dict) and "en" in obj:
                props = dict((k, v) for k, v in obj.items() if v != "$undefined")
                break
        printDBG("_vidcoreLocal: page props %s" % ", ".join(sorted(props)))
        origin = "https://%s" % urlparser.getDomain(pageUrl)
        files = []
        for chunk in chunks:
            path = GetJSCacheDir("vidcore_" + re.sub(r"[^A-Za-z0-9._-]", "_", chunk.rsplit("/", 1)[-1]))
            if not os.path.isfile(path):
                sts, js = self.cm.getPage(origin + chunk, {"header": {"User-Agent": userAgent, "Referer": pageUrl}})
                if not sts or "webpackChunk" not in js:
                    printDBG("_vidcoreLocal: chunk %s not loaded" % chunk)
                    return None
                part = "%s.%s.part" % (path, threading.current_thread().ident)
                with open(part, "wb") as f:
                    f.write(ensure_binary(js))
                os.rename(part, path)
            files.append(path)
        # chunks of older builds: drop after a week
        try:
            cacheDir = GetJSCacheDir()
            for fn in os.listdir(cacheDir):
                full = os.path.join(cacheDir, fn)
                if fn.startswith("vidcore_") and full not in files and time.time() - os.path.getmtime(full) > 7 * 86400:
                    rm(full)
        except Exception:
            printExc()
        mm = re.search(r"/(?:movie|tv)/([A-Za-z0-9]+)(?:/(\d+)/(\d+))?", pageUrl)
        mid, season, episode = (mm.group(1), mm.group(2) or "", mm.group(3) or "") if mm else ("", "", "")
        params = os.path.join(GetTmpDir(), "vidcore_params_%s.js" % threading.current_thread().ident)
        with open(params, "wb") as f:
            f.write(ensure_binary("var G=globalThis;G.__UA=%s;G.__PAGE=%s;G.__EN=%s;G.__TMDB=%s;G.__SEASON=%s;G.__EPISODE=%s;G.__MAXSRV=%d;G.__PROPS=%s;\n" % (
                json_dumps(userAgent), json_dumps(pageUrl), json_dumps(token), json_dumps(mid), json_dumps(season), json_dumps(episode), maxServers, json_dumps(props))))
        cmd = [QJS_PATH, "--std", "-C", "--memory-limit", "96m", "-I", params, "-I", GetJSScriptFile("vidcore_env.js")]
        for path in files:
            cmd += ["-I", path]
        cmd.append(GetJSScriptFile("vidcore_run.js"))
        streams = []
        try:
            # os.devnull, not subprocess.DEVNULL: Python 2 has no DEVNULL (AttributeError, VidFast/VidUp gave no
            # link on Python 2 boxes); the child keeps its own copy of the handle
            with open(os.devnull, "wb") as devnull:
                proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=devnull)
        except Exception:
            printExc()
            rm(params)
            return None
        job["proc"] = proc
        try:
            while True:
                line = proc.stdout.readline()
                if not line:
                    break
                line = ensure_str(line, errors="replace").strip()
                if line.startswith("@@F "):
                    # every server carries the whole quality ladder: two are enough, and servers
                    # without the title can take the full timeout to answer their 404
                    if len(streams) >= 2:
                        break
                    try:
                        req = json_loads(line[4:])
                    except Exception:
                        req = {}
                    reqUrl = req.get("url", "")
                    b64 = None
                    # code of a website: no local files or other machines through our request function
                    if reqUrl.startswith(origin + "/"):
                        hdr = {"User-Agent": userAgent, "Referer": pageUrl, "Origin": origin, "Accept": "*/*"}
                        hdr.update(req.get("headers") or {})
                        params2 = {"header": hdr, "timeout": 10, "ignore_http_code_ranges": [(300, 599)]}
                        if req.get("method") != "POST" and "/_protection/" in reqUrl:
                            # the player's binary runtime sections (.vfm/.vfs): unchanged bytes, as base64
                            binPath = params + ".bin"
                            ret = self.cm.saveWebFile(binPath, reqUrl, params2)
                            body, status = "", 0
                            if ret.get("sts"):
                                try:
                                    with open(binPath, "rb") as f:
                                        b64 = ensure_str(base64.b64encode(f.read()))
                                    status = 200
                                except Exception:
                                    printExc()
                            rm(binPath)
                        else:
                            if req.get("method") == "POST":
                                params2["raw_post_data"] = True
                                sts, body = self.cm.getPage(reqUrl, params2, req.get("body") or "")
                            else:
                                sts, body = self.cm.getPage(reqUrl, params2)
                            status = (self.cm.meta.get("status_code") or 200) if sts else 0
                    else:
                        status, body = 0, ""
                    printDBG("_vidcoreLocal: %s %s -> %s (%d) after %.1fs" % (req.get("method"), reqUrl[:90], status, len(b64 or body or ""), time.time() - t0))
                    answer = {"status": status, "body": ensure_str(body or "")}
                    if b64 is not None:
                        answer["b64"] = b64
                    proc.stdin.write(ensure_binary(json_dumps(answer) + "\n"))
                    proc.stdin.flush()
                elif line.startswith("@@S "):
                    printDBG("_vidcoreLocal: servers %s" % line[4:])
                elif line.startswith("@@R "):
                    try:
                        streams.append(json_loads(line[4:]))
                    except Exception:
                        printExc()
                    # slow box: every further server costs at least 2 s + about 1 s per KB of its answer
                    if streams and time.time() - t0 > 30:
                        break
                elif line.startswith("@@E "):
                    printDBG("_vidcoreLocal: %s" % line[4:])
                    if streams:
                        break
                elif line.startswith("@@D"):
                    break
        except Exception:
            printExc()
        finally:
            # also on the SystemExit of a cancelled thread
            job["proc"] = None
            try:
                proc.kill()
                proc.stdin.close()
                proc.stdout.close()
                proc.wait()
            except Exception:
                pass
            rm(params)
        printDBG("_vidcoreLocal: %d stream(s) in %.1fs" % (len(streams), time.time() - t0))
        return streams

    def _vidcoreEncDec(self, name, ref, pageUrl):
        # the third-party enc-dec.app chain (opt-in): returns [{"server", "url", "noReferrer", "tracks"}]
        streams = []
        api = "https://enc-dec.app/api"
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER["Referer"] = ref
        sts, data = self.cm.getPage(pageUrl, {"header": HTTP_HEADER})
        if not sts:
            return []
        # the page carries the real request token as \"en\":\"...\"; a Firebase
        # service-worker registration on the same page also has a \"token\":\"APA91...\"
        # - prefer "en", and never hand a Firebase FCM token to the API
        token = None
        for pat in (r'\\"en\\":\\"([^\\"]+)', r'\\"token\\":\\"([^\\"]+)'):
            for cand in re.findall(pat, data):
                if cand.startswith("APA91") or len(cand) > 400:
                    continue
                token = cand
                break
            if token:
                break
        if not token:
            return []
        # fix 091026: enc-dec.app now works in two stages (a call without "stage" answers 400
        # "Expected query: text, stage"): stage=1 gives a url (+ csrf token) to POST on the provider,
        # its answer goes into stage=2, which gives the servers / stream urls and the token for them
        apiHdr = {"User-Agent": HTTP_HEADER["User-Agent"]}
        sts, data = self.cm.getPage("%s/enc-%s?%s" % (api, name, urllib_urlencode({"text": token, "stage": "1"})), {"header": apiHdr})
        if not sts:
            return []
        try:
            parts = json_loads(data)["result"]
            stage1Url, csrf = parts["stage1"], parts["token"]
        except Exception:
            printExc()
            return []
        provHdr = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": ref, "X-Requested-With": "XMLHttpRequest", "X-CSRF-Token": csrf}
        sts, stage1 = self.cm.getPage(stage1Url, {"header": provHdr, "raw_post_data": True}, "")
        if not sts or not stage1:
            return []
        sts, data = self.cm.getPage("%s/enc-%s?%s" % (api, name, urllib_urlencode({"text": stage1.strip(), "stage": "2"})), {"header": apiHdr})
        if not sts:
            return []
        try:
            parts = json_loads(data)["result"]
            serversUrl, streamBase, csrf = parts["servers"], parts["stream"], parts["token"]
        except Exception:
            printExc()
            return []
        provHdr["X-CSRF-Token"] = csrf
        sts, serversEnc = self.cm.getPage(serversUrl, {"header": provHdr, "raw_post_data": True}, "")
        if not sts:
            return []
        sts, data = self.cm.getPage("%s/dec-%s" % (api, name), {"header": {"Content-Type": "application/json"}, "raw_post_data": True}, json_dumps({"text": serversEnc}))
        if not sts:
            return []
        try:
            serverList = json_loads(data).get("result") or []
        except Exception:
            printExc()
            return []
        for srv in serverList[:5]:
            srvData = srv.get("data")
            if not srvData:
                continue
            sts, streamEnc = self.cm.getPage("%s/%s" % (streamBase, srvData), {"header": provHdr, "raw_post_data": True}, "")
            if not sts or not (streamEnc or "").strip():
                continue
            sts, data = self.cm.getPage("%s/dec-%s" % (api, name), {"header": {"Content-Type": "application/json"}, "raw_post_data": True}, json_dumps({"text": streamEnc}))
            if not sts:
                continue
            try:
                res = json_loads(data)
                if res.get("status") != 200:
                    continue
                res = res.get("result") or {}
                streamUrl = res.get("url")
            except Exception:
                continue
            if not streamUrl:
                continue
            streams.append({"server": srv.get("name", ""), "url": streamUrl, "noReferrer": res.get("noReferrer"), "tracks": res.get("tracks") or []})
        return streams

    def parserVIDSST(self, baseUrl):  # add 050926 - vids.st (premiumsmart.eu "VidsST" mirror), bespoke ArtPlayer host
        printDBG("parserVIDSST baseUrl[%s]" % baseUrl)
        urltab = []
        host = urlparser.getDomain(baseUrl, False)
        HTTP_HEADER = self.cm.getDefaultHeader()
        HTTP_HEADER["Referer"] = baseUrl
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            return []
        # the /e/<id> embed page carries the media url in a plain JS const: an HLS master, a plain MP4
        # (add 041026) or the uploaded file as it is (fix 161126: .mkv/.webm - it had no links)
        url = ""
        for item in re.findall(r'''const\s+url\s*=\s*["'](https?:[^"']+)["']''', data):
            if re.search(r"\.(?:m3u8|mp4|mkv|webm|avi|mov)(?:$|\?)|/storage/", item, re.I):
                url = item
                break
        if not url:
            url = self.cm.ph.getSearchGroups(data, r'''["'](https?:(?:\\?/){2}[^"']+?/master\.m3u8[^"']*)["']''')[0]
        if not url:
            return []
        url = url.replace("\\/", "/")
        isHls = ".m3u8" in url.lower()
        subTracks = []
        # fix 161126: "subtitleTracks" [{url, label}] holds all tracks, "subtitleUrl" only the default one
        tm = re.search(r'"subtitleTracks"\s*:\s*(\[[^\]]*\])', data)
        try:
            tracks = json_loads(tm.group(1)) if tm else []
        except Exception:
            tracks = []
        for track in tracks:
            if isinstance(track, dict) and track.get("url"):
                label = ensure_str(track.get("label") or "")
                subTracks.append({"title": label, "url": ensure_str(track["url"]), "lang": label})
        sm = re.search(r'"subtitleUrl"\s*:\s*"([^"]+)"', data)
        if sm and not subTracks:
            lm = re.search(r'"subtitleLabel"\s*:\s*"([^"]*)"', data)
            label = lm.group(1) if lm else ""
            subTracks.append({"title": label, "url": sm.group(1).replace("\\/", "/"), "lang": label})
        url = urlparser.decorateUrl(url, {
            "User-Agent": HTTP_HEADER["User-Agent"],
            "Referer": baseUrl,
            "Origin": host[:-1] if host.endswith("/") else host,
            "external_sub_tracks": subTracks,
        })
        if isHls:
            urltab.extend(getDirectM3U8Playlist(url, checkExt=False, checkContent=True))
        if not urltab:
            urltab.append({"name": "vids.st", "url": url, "need_resolve": 0})
        return urltab

    def _peestreamKeyExchange(self, page, msgId, userAgent):
        # the AES key of the PeeStream player (add 201226): POST {m, k: KART, p: our P-256 public key} to /kx (peestream.com,
        # then the player's own domain), the answer {s: server key, i: iv, c: wrapped key}; ECDH -> HKDF-SHA256 (salt =
        # NONCE, info "pp-kx-v1|<msg>") -> AES-256-GCM, which unwraps the 16 byte AES-128 key. Pure Python: one
        # point multiplication, no "cryptography" needed
        import hmac
        from Plugins.Extensions.IPTVPlayer.libs.ecdsa.ecdh import ECDH
        card = self.cm.ph.getSearchGroups(page, r'''KART\s*=\s*["']([^"']+)["']''')[0]
        nonce = self.cm.ph.getSearchGroups(page, r'''NONCE\s*=\s*["']([0-9a-fA-F]+)["']''')[0]
        if not card or not nonce:
            printDBG("parserPEESTREAM no key exchange card on the page")
            return b""
        try:
            ecdh = ECDH(curve=ECDSA_NIST256p)
            ecdh.generate_private_key()
            pub = base64.b64encode(ecdh.get_public_key().to_string("uncompressed"))
        except Exception:
            printExc()
            return b""
        info = ensure_binary("pp-kx-v1|%s" % msgId)
        header = {"User-Agent": userAgent, "Accept": "*/*", "Content-Type": "text/plain", "Origin": "https://peeplayer.com", "Referer": "https://peeplayer.com/"}
        for host in ("https://peestream.com", "https://peeplayer.com"):
            sts, data = self.cm.getPage(host + "/kx", {"header": header, "raw_post_data": True}, json_dumps({"m": str(msgId), "k": card, "p": ensure_str(pub)}))
            if not sts:
                continue
            try:
                ret = json_loads(data)
                ecdh.load_received_public_key_bytes(base64.b64decode(ret["s"]))
                secret = ecdh.generate_sharedsecret_bytes()
                prk = hmac.new(unhexlify(nonce), secret, sha256).digest()
                wrapKey = hmac.new(prk, info + b"\x01", sha256).digest()
                key = python_aesgcm.new(wrapKey).open(base64.b64decode(ret["i"]), base64.b64decode(ret["c"]), info)
            except Exception:
                printExc()
                continue
            if key and len(key) == 16:
                printDBG("parserPEESTREAM key by key exchange [%s]" % host)
                return bytes(key)
            printDBG("parserPEESTREAM key exchange [%s]: no key" % host)
        return b""

    def parserPEESTREAM(self, baseUrl):  # add 161126 - peeplayer.com / peestream.com (premiumsmart.eu "PeeStream" mirror)
        printDBG("parserPEESTREAM baseUrl[%s]" % baseUrl)
        # fix 281126: the Chromecast master (/m/<MSG_ID>/master.m3u8) answers "forbidden" for every client. The
        # browser player builds its playlists itself from the page's values: segment durations (VID_DURS, the
        # audio tracks' "durs" in AUDS), video segments <BASE_URL>/<MSG_ID>/segNNNNN.ts, audio segments under
        # <BASE_URL>/<MSG_ID>/<id> ("tg" tracks) or <STRIM_BASE>/aud/<MSG_ID>[/<id>], AES-128 with the key of
        # /k/<MSG_ID>?t=<STOK> (a browser user agent is enough) and the segment number as IV. The same playlists
        # are written here as local files, the key too (ffmpeg's user agent gets 403 for it). Video (6 s
        # segments) and audio (64 s segments) are joined by ffmpeg (merge://): hlsdl pairs one audio segment
        # with each video segment, the sound ran minutes ahead of the picture.
        mainUrl = "https://peeplayer.com"
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        HTTP_HEADER["Referer"] = mainUrl + "/"
        mediaId = self.cm.ph.getSearchGroups(baseUrl, r"(?://|\.)(?:peestream|peeplayer)\.com/(?:v|e)/([0-9a-zA-Z]+)")[0]
        listId = self.cm.ph.getSearchGroups(baseUrl, r"(?://|\.)(?:peestream|peeplayer)\.com/ef/([0-9a-zA-Z]+)")[0]
        if not mediaId and listId:
            # fix 201226: /ef/<list> (fenixsite) redirects to the first video, /e/<id>?list=<list>
            sts, data = self.cm.getPage("%s/ef/%s" % (mainUrl, listId), {"header": HTTP_HEADER, "max_data_size": 0})
            mediaId = self.cm.ph.getSearchGroups(self.cm.meta.get("url", ""), r"/(?:v|e)/([0-9a-zA-Z]+)")[0]
        if not mediaId:
            return []
        sts, data = self.cm.getPage("%s/e/%s" % (mainUrl, mediaId), {"header": HTTP_HEADER})
        if not sts:
            return []
        msgId = self.cm.ph.getSearchGroups(data, r"var\s+MSG_ID\s*=\s*(\d+)")[0]
        token = self.cm.ph.getSearchGroups(data, r'''var\s+STOK\s*=\s*["']([^"']+)["']''')[0]
        if not msgId or not token:
            return []

        def pageVar(name):
            return self.cm.ph.getSearchGroups(data, r'''var\s+%s\s*=\s*([^\n;]+)''' % name)[0].strip()

        def pageBase(value):
            # "location.origin + "/b"" or a quoted absolute / relative url
            if "location.origin" in value:
                return mainUrl + self.cm.ph.getSearchGroups(value, r'''\+\s*["']([^"']*)["']''')[0]
            value = value.strip("\"'")
            return mainUrl + value if value.startswith("/") else value

        def jsonVar(name, default):
            try:
                # the arrays inside the audio tracks end in "]," - the list itself in "];" (a comment may follow)
                value = json_loads(self.cm.ph.getSearchGroups(data, r"var\s+%s\s*=\s*(\[.*?\])\s*;" % name)[0])
                return value if isinstance(value, type(default)) else default
            except Exception:
                return default

        vidDurs = jsonVar("VID_DURS", [])
        if not vidDurs:
            printDBG("parserPEESTREAM no segment durations (video not ready?)")
            return []
        baseSegUrl = pageBase(pageVar("BASE_URL")) or mainUrl + "/b"
        strimBase = pageBase(pageVar("STRIM_BASE")) or mainUrl
        keyHeader = {"User-Agent": HTTP_HEADER["User-Agent"], "Accept": "*/*", "Referer": "%s/e/%s" % (mainUrl, mediaId),
                     "Origin": mainUrl, "X-XS-P": "1", "X-Strim-Token": token}
        # fix 201226: the plain key (/k/) answers 403 now, the player takes it by ECDH from /kx; /k/ is its fallback
        key = self._peestreamKeyExchange(data, msgId, HTTP_HEADER["User-Agent"])
        if not key:
            sts, resp = self.cm.getPage("%s/k/%s?t=%s" % (mainUrl, msgId, urllib_quote(token, safe="")), {"header": keyHeader, "return_data": False})
            if sts and hasattr(resp, "read"):
                try:
                    key = resp.read()
                finally:
                    resp.close()
            elif sts and isinstance(resp, bytes):
                key = resp
        if len(key) != 16:
            printDBG("parserPEESTREAM no AES key (%d bytes)" % len(key))
            return []

        def writeFile(name, content):
            path = GetTmpDir("peestream_%s_%s" % (msgId, name))
            try:
                with open(path, "wb") as f:
                    f.write(ensure_binary(content))
                return path
            except Exception:
                printExc()
                return ""

        _removeOldPlaylists("peestream_")
        keyPath = writeFile("key", key)
        if not keyPath:
            return []

        def mediaPlaylist(durs, targetDuration, segBase):
            lines = ["#EXTM3U", "#EXT-X-VERSION:3", "#EXT-X-TARGETDURATION:%s" % targetDuration, "#EXT-X-MEDIA-SEQUENCE:0", "#EXT-X-PLAYLIST-TYPE:VOD"]
            for idx, duration in enumerate(durs):
                lines.append('#EXT-X-KEY:METHOD=AES-128,URI="%s",IV=0x%032x' % (keyPath, idx))
                lines.append("#EXTINF:%s," % duration)
                lines.append("%s/seg%05d.ts" % (segBase, idx))
            lines.append("#EXT-X-ENDLIST")
            return "\n".join(lines) + "\n"

        def writePlaylist(name, playlist):
            # over the local server for exteplayer3 188 (no buffer), else the file
            path = writeFile(name, playlist)
            url = localPlaylistUrl("peestream/%s/%s" % (msgId, name), playlist, keyPath, key) if path and direct else None
            return url or path

        direct = extePlayer3PlaysAnyHls()
        videoPath = writePlaylist("v.m3u8", mediaPlaylist(vidDurs, pageVar("VID_TD") or "7", "%s/%s" % (baseSegUrl, msgId)))
        if not videoPath:
            return []
        meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": "%s/e/%s" % (mainUrl, mediaId), "Origin": mainUrl,
                "iptv_proto": "m3u8", "iptv_buffering": "required"}
        if videoPath.startswith("http"):
            meta["iptv_buffering_reason"] = "hlsseg1,hlsseg2"
        audTd = pageVar("AUD_TD") or "8"
        links = []
        for idx, track in enumerate(jsonVar("AUDS", [])):
            if not isinstance(track, dict):
                continue
            audioId = track.get("id", "")
            label = ensure_str(track.get("label") or track.get("lang") or audioId)
            if audioId == "":
                # the main track lies in the video segments themselves
                links.append({"name": "[%s] PeeStream HLS" % label, "url": urlparser.decorateUrl(videoPath, meta)})
                continue
            if not track.get("durs"):
                continue
            if track.get("tg") and baseSegUrl.endswith("/b"):
                segBase = "%s/%s/%s" % (baseSegUrl, msgId, audioId)
            else:
                segBase = "%s/aud/%s%s" % (strimBase, msgId, "" if audioId == "eng" else "/" + audioId)
            audioPath = writePlaylist("a%d.m3u8" % idx, mediaPlaylist(track["durs"], track.get("td") or audTd, segBase))
            if not audioPath:
                continue
            mergeMeta = dict(meta)
            mergeMeta.update({"audio_url": strwithmeta(audioPath, meta), "video_url": strwithmeta(videoPath, meta), "ff_out_container": "mpegts"})
            links.append({"name": "[%s] PeeStream HLS" % label, "url": urlparser.decorateUrl("merge://audio_url|video_url", mergeMeta)})
        if not links:
            # no audio list: the sound is in the video segments
            links.append({"name": "PeeStream HLS", "url": urlparser.decorateUrl(videoPath, meta)})
        return links

    def parserYANDEXDISK(self, baseUrl):  # add 031026 - yadi.sk / disk.yandex.* / disk.360.yandex.ru public links, official public API
        printDBG("parserYANDEXDISK baseUrl[%s]" % baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader()
        api = "https://cloud-api.yandex.net/v1/disk/public/resources"
        publicKey = urllib_quote(baseUrl.split("?")[0].split("#")[0], safe="")
        sts, data = self.cm.getPage("%s?public_key=%s&limit=200" % (api, publicKey), {"header": HTTP_HEADER})
        if not sts:
            return []
        try:
            data = json_loads(data)
        except Exception:
            printExc()
            return []
        # a shared file, or a shared folder: then every video file in it
        files = [("", data)] if data.get("type") == "file" else \
            [(item.get("path", ""), item) for item in (data.get("_embedded") or {}).get("items", []) if item.get("type") == "file"]
        urltab = []
        for path, item in files:
            if not (item.get("mime_type") or "").startswith(("video/", "audio/")):
                continue
            url = "%s/download?public_key=%s" % (api, publicKey)
            if path:
                url += "&path=" + urllib_quote(path, safe="")
            sts, link = self.cm.getPage(url, {"header": HTTP_HEADER})
            if not sts:
                continue
            try:
                href = json_loads(link).get("href", "")
            except Exception:
                printExc()
                continue
            if href:
                urltab.append({"name": "Yandex Disk %s" % item.get("name", ""), "url": urlparser.decorateUrl(href, {"User-Agent": HTTP_HEADER["User-Agent"]})})
        return urltab

    def parserSTREAMABLE(self, baseUrl):  # add 031026 - streamable.com, public video API (the page's videoObject json is gone)
        printDBG("parserSTREAMABLE baseUrl[%s]" % baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader()
        videoId = ph.search(baseUrl, r"streamable\.com/(?:[eos]/)?([A-Za-z0-9]+)")[0]
        if not videoId:
            return []
        sts, data = self.cm.getPage("https://api.streamable.com/videos/%s" % videoId, {"header": HTTP_HEADER})
        if not sts:
            return []
        try:
            data = json_loads(data)
        except Exception:
            printExc()
            return []
        urltab = []
        for key, stream in (data.get("files") or {}).items():
            url = (stream or {}).get("url") or ""
            # the API sometimes answers "https:https://..." or a scheme-less "//..."
            url = re.sub(r"^(?:https?:)+(?=//)", "", url)
            if url.startswith("//"):
                url = "https:" + url
            if url.startswith("http"):
                height = stream.get("height") or 0
                urltab.append((height, {"name": "%sp %s" % (height, key) if height else key, "url": urlparser.decorateUrl(url, {"User-Agent": HTTP_HEADER["User-Agent"]})}))
        urltab.sort(key=lambda x: x[0], reverse=True)
        return [x[1] for x in urltab]

    def parserSTREAMTHEWORLD(self, baseUrl):  # add 061226 - StreamTheWorld (Triton) radio streams
        printDBG("parserSTREAMTHEWORLD baseUrl[%s]" % baseUrl)
        url = strwithmeta(baseUrl)
        meta = dict(url.meta)
        mount = ph.search(url, r"^https?://\d+\.live\.streamtheworld\.com(?::\d+)?/(\w+)/?$")[0]
        if mount:
            # the numbered servers in playlists change and stop resolving / answer 403; the official redirect picks a live one
            url = "https://playerservices.streamtheworld.com/api/livestream-redirect/" + mount
        # a player User-Agent as radio apps send it (playlists reported 403 for browser ones on some servers)
        meta.setdefault("User-Agent", "VLC/3.0.20 LibVLC/3.0.20")
        meta["iptv_livestream"] = True
        if ".m3u8" in str(url).split("?", 1)[0].lower():
            # livestream-redirect/<MOUNT>.m3u8 answers with an HLS playlist
            meta["iptv_proto"] = "m3u8"
            return getDirectM3U8Playlist(strwithmeta(str(url), meta), checkExt=False, checkContent=True, sortWithMaxBitrate=99999999)
        return [{"name": "StreamTheWorld", "url": urlparser.decorateUrl(str(url), meta)}]

    def parserSTREAMUSK(self, baseUrl):  # add 131126 - streamusk.com clip: API status + CloudFront HLS (clips expire after about a day)
        printDBG("parserSTREAMUSK baseUrl[%s]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        videoId = baseUrl.split("?")[0].rstrip("/").split("/")[-1]
        sts, data = self.cm.getPage("https://api.streamusk.com/videos/%s" % videoId, {"header": HTTP_HEADER})
        if sts:
            try:
                data = json_loads(data)
            except Exception:
                data = None
            if isinstance(data, dict) and data.get("status") in ("EXPIRED", "FAILED", "ERROR"):
                # the CDN answers 403 for an expired clip
                SetIPTVPlayerLastHostError(_("Content not available"))
                return []
        origin = self.cm.getBaseUrl(baseUrl)
        meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": origin, "Origin": origin.rstrip("/")}
        return getDirectM3U8Playlist(strwithmeta("https://d3ctycp5ce1kgh.cloudfront.net/videos/%s/video.m3u8" % videoId, meta), checkExt=False)

    def parserSTREAMFF(self, baseUrl):  # add 131126 - streamff.com clip: share API -> mp4
        printDBG("parserSTREAMFF baseUrl[%s]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        videoId = baseUrl.split("?")[0].rstrip("/").split("/")[-1]
        sts, data = self.cm.getPage("https://ffedge.streamff.com/share/" + videoId, {"header": HTTP_HEADER})
        item = {}
        if sts:
            try:
                data = json_loads(data)
                if isinstance(data, list) and data and isinstance(data[0], dict):
                    item = data[0]
            except Exception:
                printExc()
        link = item.get("external_url") or ("https://ffedge.streamff.com/uploads/%s.mp4" % item["path"] if item.get("path") else "")
        if not link:
            SetIPTVPlayerLastHostError(_("Content not available"))
            return []
        return [{"name": "MP4", "url": urlparser.decorateUrl(link, {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": "https://streamff.com/"})}]

    def parserSTREAMAIN(self, baseUrl):  # add 131126 - streamain.com / streama.in clip: watch page -> player iframe -> mp4 / m3u8
        printDBG("parserSTREAMAIN baseUrl[%s]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        if baseUrl.meta.get("Referer"):
            HTTP_HEADER["Referer"] = baseUrl.meta["Referer"]
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            return []
        # the watch page lists other clips as well - the player is in the <iframe>
        frame = self.cm.ph.getSearchGroups(data, r'iframe\s*src="([^"]+)')[0]
        if frame:
            sts, data = self.cm.getPage(self.cm.getFullUrl(frame, self.cm.meta.get("url") or baseUrl), {"header": HTTP_HEADER})
            if not sts:
                return []
        url = self.cm.ph.getSearchGroups(data, r"""["']((?:https?:)?//[^'^"]+?\.(?:mp4|m3u8|mkv)(?:\?[^"^']+?)?)["']""")[0]
        if not url:
            SetIPTVPlayerLastHostError(_("Content not available"))
            return []
        origin = self.cm.getBaseUrl(baseUrl)
        url = urlparser.decorateUrl(self.cm.getFullUrl(url.replace("amp;", ""), origin), {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": origin, "Origin": origin.rstrip("/")})
        if ".m3u8" in url:
            return getDirectM3U8Playlist(url, sortWithMaxBitrate=99999999)
        return [{"name": "MP4", "url": url}]

    def parserTWITTER(self, baseUrl):  # add 131126 - twitter.com / x.com status url: the embed widget's syndication JSON (mp4 variants + HLS)
        printDBG("parserTWITTER baseUrl[%s]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        tweetId = self.cm.ph.getSearchGroups(baseUrl, r"/status(?:es)?/(\d+)")[0]
        if not tweetId:
            return []
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        if baseUrl.meta.get("Referer"):
            HTTP_HEADER["Referer"] = baseUrl.meta["Referer"]
        sts, data = self.cm.getPage("https://cdn.syndication.twimg.com/tweet-result?id=%s&lang=en&token=4ufmaqlvqaj" % tweetId, {"header": HTTP_HEADER})
        if not sts:
            return []
        try:
            data = json_loads(data) or {}
        except Exception:
            printExc()
            return []
        meta = {"User-Agent": HTTP_HEADER["User-Agent"]}
        mp4, hls, seen = [], [], set()
        for media in data.get("mediaDetails") or []:
            if media.get("type") not in ("video", "animated_gif"):
                continue
            for var in (media.get("video_info") or {}).get("variants") or []:
                vurl = var.get("url") or ""
                if not vurl or vurl in seen:
                    continue
                seen.add(vurl)
                if "mpegURL" in (var.get("content_type") or "") or ".m3u8" in vurl:
                    hls.append({"name": "Twitter HLS", "url": strwithmeta(vurl, meta)})
                else:
                    height = self.cm.ph.getSearchGroups(vurl, r"/\d+x(\d+)/")[0]
                    bitrate = var.get("bitrate") or 0
                    mp4.append((bitrate, {"name": ("Twitter %sp" % height) if height else ("Twitter %dk" % (bitrate // 1000)), "url": strwithmeta(vurl, meta)}))
        if not mp4 and not hls:
            SetIPTVPlayerLastHostError(_("Content not available"))
            return []
        mp4.sort(key=lambda x: x[0], reverse=True)
        # region-locked media (beIN, FIFA ...) answers 403 outside the rights region - one look at the small HLS playlist tells it
        if hls:
            sts, _data = self.cm.getPage(hls[0]["url"], {"header": HTTP_HEADER})
            if not sts:
                SetIPTVPlayerLastHostError(_("This content is not available in your region."))
                return []
        return [x[1] for x in mp4] + hls

    def parserVORTEXVISION(self, baseUrl):  # add 131126 - vortexvisionworks.com /embed/ or /player/ page: HLS sources in the player script
        printDBG("parserVORTEXVISION baseUrl[%s]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        # "/player/blockedvideos/<id>" shows "Video Removed" while the same video's "/embed/<id>" often still plays
        blocked = "/player/blockedvideos/" in baseUrl
        embed = baseUrl.replace("/player/blockedvideos/", "/embed/")
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        if baseUrl.meta.get("Referer"):
            HTTP_HEADER["Referer"] = baseUrl.meta["Referer"]
        sts, data = self.cm.getPage(embed, {"header": HTTP_HEADER})
        if not sts:
            return []
        origin = self.cm.getBaseUrl(embed).rstrip("/")
        meta = {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": embed, "Origin": origin}
        urltab = []
        for src in re.findall(r"""["']((?:https?:)?//[^"']+\.m3u8[^"']*)["']""", data):
            src = src if src.startswith("http") else "https:" + src
            if re.match(r"https?://(?:localhost|127\.)", src) or src in [str(x["url"]) for x in urltab]:
                # the player's commented-out debug source points to localhost
                continue
            urltab.append({"name": "Vortex HLS" if not urltab else "Vortex HLS %d" % (len(urltab) + 1), "url": strwithmeta(src, meta)})
        if not urltab:
            SetIPTVPlayerLastHostError(_("This video has been deleted.") if blocked else _("No stream available"))
        return urltab

    def parserKRAKENFILES(self, baseUrl):  # add 131126 - krakenfiles.com embed-audio page (m4a / mp3 in the player setup); a /view/ page links its embed
        printDBG("parserKRAKENFILES baseUrl[%s]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        if baseUrl.meta.get("Referer"):
            HTTP_HEADER["Referer"] = baseUrl.meta["Referer"]
        pageUrl = baseUrl
        data = ""
        for _step in range(2):
            sts, data = self.cm.getPage(pageUrl, {"header": HTTP_HEADER})
            if not sts:
                return []
            urltab = []
            for key in ("m4a", "mp3"):
                url = self.cm.ph.getSearchGroups(data, r"""%s\s*:\s*['"]([^'^"]+?)['"]""" % key)[0]
                if url:
                    urltab.append({"name": key, "url": strwithmeta(self.cm.getFullUrl(url, pageUrl), {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": pageUrl})})
            # add 291226: a video file has its source in the /view/ and the /embed-video/ page
            url = self.cm.ph.getSearchGroups(data, r"""<source[^>]+src=["'](https?://[^"']+/play/video/[^"']+)["']""")[0]
            if url:
                url = strwithmeta(url, {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": "https://krakenfiles.com/"})
                # the storage servers are down at times (all of them on 29.12.2026): a message instead of a waiting player
                sts, _data = self.cm.getPage(url, {"header": dict(url.meta, Range="bytes=0-1"), "timeout": 10, "max_data_size": 2})
                if not sts and not self.cm.meta.get("status_code"):
                    SetIPTVPlayerLastHostError(_("The stream server does not answer at the moment. Try another link or later."))
                    return []
                urltab.append({"name": "MP4", "url": url})
            if urltab:
                return urltab
            embed = self.cm.ph.getSearchGroups(data, r"""property=["']og:video["']\s+content=["']([^"']+/embed-[^"']+)["']""")[0]
            if not embed or embed == pageUrl:
                break
            pageUrl = embed
        if len(data) < 500:
            SetIPTVPlayerLastHostError(clean_html(data)[:200])
        return []

    def parserSOUNDFILES(self, baseUrl):  # add 131126 - soundfiles.eu <id>/file page (sfaudio = mp3 url)
        printDBG("parserSOUNDFILES baseUrl[%s]" % baseUrl)
        baseUrl = strwithmeta(baseUrl)
        HTTP_HEADER = self.cm.getDefaultHeader(browser="chrome")
        if baseUrl.meta.get("Referer"):
            HTTP_HEADER["Referer"] = baseUrl.meta["Referer"]
        sts, data = self.cm.getPage(baseUrl, {"header": HTTP_HEADER})
        if not sts:
            return []
        url = self.cm.ph.getSearchGroups(data, r"""sfaudio\s*=\s*['"]([^'^"]+?)['"]""")[0].replace("\\/", "/")
        if not self.cm.isValidUrl(url):
            if len(data) < 500 and self.cm.meta.get("status_code") != 404:
                SetIPTVPlayerLastHostError(clean_html(data)[:200])
            return []
        return [{"name": "mp3", "url": strwithmeta(url, {"User-Agent": HTTP_HEADER["User-Agent"], "Referer": baseUrl})}]

    def parserTORRSERVER(self, baseUrl):  # magnet / .torrent links, played through the local TorrServer (libs/torrserver.py)
        printDBG("parserTORRSERVER baseUrl[%s]" % baseUrl)
        if not config.plugins.iptvplayer.torrserver_enabled.value:
            SetIPTVPlayerLastHostError(_('Torrent links are played with TorrServer.\nSwitch on "Play torrents with TorrServer" in the E2iPlayer settings (Torrent configuration).'))
            return []
        server = torrserver.TorrServer()
        error = server.start()
        if error == "binary":
            SetIPTVPlayerLastHostError(torrserver.installHint())
            return []
        if error:
            SetIPTVPlayerLastHostError(_("TorrServer could not be started (%s).") % error)
            return []
        meta = strwithmeta(baseUrl).meta
        infoHash, files = server.getFiles(str(baseUrl), meta.get("title", ""), meta.get("icon", ""))
        if not infoHash or not files:
            SetIPTVPlayerLastHostError(_("TorrServer got no file list for this torrent (no peers or a dead link?)."))
            return []

        def _ext(item):
            return torrserver.fileExt(item.get("path", ""))

        files = sorted(files, key=lambda item: torrserver.naturalKey(item.get("path", "")))
        media = [item for item in files if _ext(item) in torrserver.VIDEO_EXTS] or [item for item in files if _ext(item) in torrserver.AUDIO_EXTS] or files
        # release "sample" clips only when there is nothing else
        media = [item for item in media if not torrserver.isSample(item.get("path", ""))] or media
        subs = [item for item in files if _ext(item) in torrserver.SUB_EXTS]
        urltab = []
        for item in media:
            # fix 091026: ensure_str - py2 json gives unicode file names (non-ASCII in Arabic / French torrents)
            fileName = ensure_str(item.get("path", "")).split("/")[-1]
            stem = fileName.rsplit(".", 1)[0].lower()
            # subtitles named like the video file, or all of them when there is only one video
            subTracks = []
            for sub in subs:
                subName = ensure_str(sub.get("path", "")).split("/")[-1]
                if len(media) == 1 or subName.lower().startswith(stem):
                    lang = ph.search(subName, r"[._-]([a-zA-Z]{2,3})\.[A-Za-z]{2,3}$")[0].lower()
                    subTracks.append({"title": subName, "url": server.streamUrl(infoHash, sub), "lang": lang, "format": _ext(sub)})
            urlMeta = {"external_sub_tracks": subTracks} if subTracks else {}
            size = torrserver.formatSize(item.get("length", 0))
            urltab.append({"name": "%s (%s)" % (fileName, size) if size else fileName, "url": urlparser.decorateUrl(server.streamUrl(infoHash, item), urlMeta)})
        return urltab
