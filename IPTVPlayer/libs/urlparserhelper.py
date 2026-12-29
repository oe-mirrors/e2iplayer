# -*- coding: utf-8 -*-
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc, CSelOneLink
from Plugins.Extensions.IPTVPlayer.tools.iptvtypes import strwithmeta
from Plugins.Extensions.IPTVPlayer.libs.pCommon import CParsingHelper, common
from Plugins.Extensions.IPTVPlayer.libs import m3u8
from Plugins.Extensions.IPTVPlayer.libs import curlimpersonate  # add 071026
from Plugins.Extensions.IPTVPlayer.libs import dashmpd  # add 251026
import ast
import re
import time
import string
import six
from urllib.parse import unquote, urljoin, urlparse
from http.client import responses as HTTP_REASONS

import base64
import hashlib
import json
import struct
from binascii import hexlify, unhexlify
from hashlib import md5


def hex_md5(e):
    return md5(six.ensure_binary(e)).hexdigest()


def int2base(x, base):
    digs = string.digits + string.ascii_lowercase
    if x < 0:
        sign = -1
    elif x == 0:
        return '0'
    else:
        sign = 1
    x *= sign
    digits = []
    while x:
        digits.append(digs[int(x) % base])
        x = x // base  # // pushes PY3 to use int arithmetic
    if sign < 0:
        digits.append('-')
    digits.reverse()
    return ''.join(digits)


def JS_toString(x, base):
    return int2base(x, base)


def TEAMCASTPL_decryptPlayerParams(p, a, c, k, e=None, d=None):
    def e1(c):
        if c < a:
            ret = ''
        else:
            ret = e(c // a)
        c = c % a
        if c > 35:
            ret += chr(c + 29)
        else:
            ret += JS_toString(c, 36)
        return ret

    e = e1
    while c != 0:
        c -= 1
        if k[c]:
            reg = '\\b' + e(c) + '\\b'
            p = re.sub(reg, k[c], p)
    return p


def getParamsTouple(code, type=1, r1=False, r2=False):
    mark1Tab = ["}(", "}\r\n(", "}\n(", "}\r("]
    mark2 = "))"

    for mark1 in mark1Tab:
        if r1:
            idx1 = code.rfind(mark1)
        else:
            idx1 = code.find(mark1)
        if idx1 > -1:
            break
    if -1 == idx1:
        return ''
    idx1 += len(mark1)
    if r2:
        idx2 = code.rfind(mark2, idx1)
    else:
        idx2 = code.find(mark2, idx1)
    if -1 == idx2:
        return ''
    idx2 += type
    return code[idx1:idx2]


def _astConstant(node):
    # constant node -> (True, value); Python 3.8+ uses ast.Constant, older versions Str/Num/NameConstant
    for name, attr in (('Constant', 'value'), ('Str', 's'), ('Num', 'n'), ('NameConstant', 'value')):
        cls = getattr(ast, name, None)
        if cls is not None and isinstance(node, cls):
            value = getattr(node, attr)
            if value is None or isinstance(value, (str, int, float, bool)):
                return True, value
    return False, None


def safeEvalExpression(expr, functions=None, maxLen=1048576):
    """Value of a small expression taken from a web page, WITHOUT running it as code.
    Allowed: string/number constants, tuples/lists/dicts of them, + - * / on numbers,
    + on strings, [index] and [a:b] slices, 'text'.split(sep) and the plain functions
    passed in `functions` (name -> callable). Anything else raises ValueError."""
    functions = functions or {}

    def ev(node):
        isConst, value = _astConstant(node)
        if isConst:
            return value
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, (ast.Tuple, ast.List)):
            values = [ev(item) for item in node.elts]
            return tuple(values) if isinstance(node, ast.Tuple) else values
        if isinstance(node, ast.Dict):
            if None in node.keys:
                raise ValueError('dict unpacking not allowed')
            return dict((ev(k), ev(v)) for k, v in zip(node.keys, node.values))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            value = ev(node.operand)
            if not isinstance(value, (int, float)):
                raise ValueError('unary operator on non-number')
            return -value if isinstance(node.op, ast.USub) else value
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            left, right = ev(node.left), ev(node.right)
            numbers = isinstance(left, (int, float)) and isinstance(right, (int, float))
            if isinstance(node.op, ast.Add) and isinstance(left, str) and isinstance(right, str):
                if len(left) + len(right) > maxLen:
                    raise ValueError('string too long')
                return left + right
            if not numbers:
                raise ValueError('operator only allowed on numbers')
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            return left / right
        if isinstance(node, ast.Subscript):
            value = ev(node.value)
            if not isinstance(value, (str, list, tuple)):
                raise ValueError('subscript only on strings/lists')
            sliceNode = node.slice
            if hasattr(ast, 'Index') and isinstance(sliceNode, getattr(ast, 'Index')):  # Python < 3.9
                sliceNode = sliceNode.value
            if isinstance(sliceNode, ast.Slice):
                parts = [None if item is None else ev(item) for item in (sliceNode.lower, sliceNode.upper, sliceNode.step)]
                for item in parts:
                    if item is not None and not isinstance(item, int):
                        raise ValueError('slice bounds must be integers')
                return value[parts[0]:parts[1]:parts[2]]
            index = ev(sliceNode)
            if not isinstance(index, int):
                raise ValueError('index must be an integer')
            return value[index]
        if isinstance(node, ast.Call) and not node.keywords and not getattr(node, 'starargs', None) and not getattr(node, 'kwargs', None):
            args = [ev(item) for item in node.args]
            if isinstance(node.func, ast.Attribute) and node.func.attr == 'split':
                target = ev(node.func.value)
                if isinstance(target, str) and len(args) <= 1 and all(isinstance(item, str) for item in args):
                    return target.split(*args)
            elif isinstance(node.func, ast.Name) and node.func.id in functions:
                return functions[node.func.id](*args)
        raise ValueError('unsupported expression element: %s' % type(node).__name__)

    return ev(ast.parse(expr.strip(), mode='eval'))


def unpackJSPlayerParams(code, decryptionFun, type=1, r1=False, r2=False):
    printDBG('unpackJSPlayerParams')
    code = getParamsTouple(code, type, r1, r2)
    data = unpackJS(code, decryptionFun)
    if data == '' and code.endswith('))'):
        data = unpackJS(code[:-1], decryptionFun)
    return data


def unpackJS(data, decryptionFun, addCode=''):
    # the parameter list of a packed player script ('p',36,12,'k|e|y'.split('|'),0,{}) - parsed,
    # never executed: it comes straight from the web page
    if addCode:
        printDBG('unpackJS: addCode is not supported')
        return ''
    try:
        paramsTouple = safeEvalExpression('(' + data + ')', {'decodeURIComponent': unquote, 'unescape': unquote})
        if not isinstance(paramsTouple, tuple):
            paramsTouple = (paramsTouple,)
    except Exception:
        printExc('unpackJS parse EXCEPTION')
        return ''
    try:
        return decryptionFun(*paramsTouple)
    except Exception:
        printExc('decryptPlayerParams EXCEPTION')
    return ''


def VIDUPME_decryptPlayerParams(p=None, a=None, c=None, k=None, e=None, d=None):
    while c > 0:
        c -= 1
        if k[c]:
            p = re.sub('\\b' + int2base(c, a) + '\\b', k[c], p)
    return p


class captchaParser:
    def __init__(self):
        pass

    def reCaptcha(self, data):
        pass


def decorateUrl(url, metaParams={}):
    retUrl = strwithmeta(url)
    retUrl.meta.update(metaParams)
    urlLower = url.lower()
    if 'iptv_proto' not in retUrl.meta:
        protocols = {
            'merge://': 'merge',
            '.m3u8': 'm3u8',
            '.f4m': 'f4m',
            'protocol=hls': 'm3u8',
            '.mpd': 'mpd',
            'rtmp': 'rtmp',
            'https': 'https',
            'http': 'http',
            'file': 'file',
            'rtsp': 'rtsp',
            'mms': 'mms',
            'mmsh': 'mmsh'
        }

        for key, value in protocols.items():
            if urlLower.startswith(key) or urlLower.split('?')[0].endswith(key):
                retUrl.meta['iptv_proto'] = value
                break
    return retUrl


# CODECS base names of audio formats - a variant that lists only these and no RESOLUTION is audio only
HLS_AUDIO_CODECS = frozenset(('mp4a', 'ac-3', 'ec-3', 'ac-4', 'opus', 'flac', 'alac', 'mp3', 'mhm1', 'mha1', 'dtsc', 'dtse', 'dtsx'))
# ... and of video formats set-top boxes cannot decode (AV1, Dolby Vision) - like hlsdl -b (0.37+)
HLS_UNDECODABLE_CODECS = frozenset(('av01', 'dvh1', 'dvhe', 'dva1', 'dvav'))


def _hlsUndecodable(item):
    # a getDirectM3U8Playlist() link with an AV1 / Dolby Vision video (CODECS, or "DV" from SUPPLEMENTAL-CODECS)
    codecs = set(('%s' % (item.get('codecs') or '')).lower().split(','))
    return bool(codecs & HLS_UNDECODABLE_CODECS) or 'DV' in ('%s' % item.get('name', '')).split()


def _hlsChannelsLabel(channels):
    # CHANNELS = count[/coding identifiers[/spatial]], e.g. "2", "6", "16/JOC" (Dolby Atmos -
    # the count is not a speaker layout then) or "2/-/BINAURAL" (HLS 2nd edition)
    params = str(channels or '').split('/')
    if len(params) > 1 and 'JOC' in params[1].upper().split(','):
        return 'Atmos'
    try:
        n = int(params[0].strip())
    except Exception:
        return ''
    return {6: '5.1', 8: '7.1'}.get(n, '%dch' % n if n > 2 else '')


def _hlsCharacteristicsLabel(characteristics, forSubtitles=False):
    c = (characteristics or '').lower()
    tags = []
    if 'public.accessibility.describes-video' in c:
        tags.append('AD')
    if forSubtitles and ('transcribes-spoken-dialog' in c or 'describes-music-and-sound' in c):
        tags.append('SDH')
    return ' '.join(tags)


def _appendLabelTag(base, tag):
    # skip a tag the stream name already spells out (e.g. NAME="Deutsch AD")
    if tag and tag.lower() not in base.lower().split():
        return (base + ' ' + tag).strip()
    return base


def _hlsAudioLabel(audioStream):
    label = audioStream.name or getattr(audioStream, 'language', '') or 'audio'
    label = _appendLabelTag(label, _hlsChannelsLabel(getattr(audioStream, 'channels', None)))
    for tag in _hlsCharacteristicsLabel(getattr(audioStream, 'characteristics', None)).split():
        label = _appendLabelTag(label, tag)
    return label


def getDirectM3U8Playlist(M3U8Url, checkExt=True, variantCheck=True, cookieParams={}, checkContent=False, sortWithMaxBitrate=-1, mergeAltAudio=True):
    if checkExt and not M3U8Url.split('?', 1)[0].endswith('.m3u8'):
        return []
    cm = common()
    meta = strwithmeta(M3U8Url).meta
    params, postData = cm.getParamsFromUrlWithMeta(M3U8Url)
    params.update(cookieParams)
    retPlaylists = []
    try:
        finallM3U8Url = meta.get('iptv_m3u8_custom_base_link', '')
        if '' == finallM3U8Url:
            params['with_metadata'] = True
            sts, data = cm.getPage(M3U8Url, params, postData)
            if not sts:
                # HTTP error (e.g. 403 for a token bound to another IP): no traceback
                printDBG("getDirectM3U8Playlist playlist request failed [%s]" % M3U8Url)
                return []
            finallM3U8Url = data.meta['url']
        else:
            sts, data = cm.getPage(M3U8Url, params, postData)
            if not sts:
                printDBG("getDirectM3U8Playlist playlist request failed [%s]" % M3U8Url)
                return []
            data = data.strip()
        m3u8Obj = m3u8.inits(data, finallM3U8Url)
        if m3u8Obj.is_variant:
            # Merge SUBTITLES renditions declared in the master playlist into
            # external_sub_tracks (kept alongside any the caller already
            # passed). The player exposes them as "Download suggested".
            # The url is the subtitle media playlist ('hls': True) - its
            # .vtt segments are fetched only where the track is used
            # (downloaderhelpers.hlsSubtitleSegmentUrls), not here.
            hlsSubTracks = []
            seenSubUrls = set()
            subMeta = dict((k, v) for k, v in meta.items() if k not in ('external_sub_tracks', 'iptv_proto', 'iptv_bitrate', 'iptv_m3u8_custom_base_link'))
            for playlist in m3u8Obj.playlists:
                for subStream in getattr(playlist, 'subtitle_streams', []):
                    try:
                        subUrl = subStream.absolute_uri
                    except Exception:
                        subUrl = ''
                    if not subUrl or subUrl in seenSubUrls:
                        continue
                    seenSubUrls.add(subUrl)
                    subTitle = subStream.name or subStream.language or 'HLS'
                    subTags = []
                    if getattr(subStream, 'forced', False) and 'forced' not in subTitle.lower():
                        subTags.append('forced')
                    for tag in _hlsCharacteristicsLabel(getattr(subStream, 'characteristics', None), forSubtitles=True).split():
                        if tag.lower() not in subTitle.lower():
                            subTags.append(tag)
                    if subTags:
                        subTitle = '%s (%s)' % (subTitle, ' '.join(subTags))
                    hlsSubTracks.append({'title': subTitle,
                                         'lang': subStream.language or '',
                                         'url': strwithmeta(subUrl, subMeta),
                                         'format': 'vtt',
                                         'hls': True})
            if hlsSubTracks:
                meta['external_sub_tracks'] = list(meta.get('external_sub_tracks', [])) + hlsSubTracks
            for playlist in m3u8Obj.playlists:
                item = {}
                # set for every variant - a non-.m3u8 one used to carry the bitrate of the variant before it
                meta['iptv_bitrate'] = playlist.stream_info.bandwidth
                if not variantCheck or playlist.absolute_uri.split('?', 1)[0].endswith('.m3u8'):
                    meta['iptv_proto'] = 'm3u8'
                    item['url'] = strwithmeta(playlist.absolute_uri, meta)
                else:
                    meta.pop('iptv_proto', None)
                    item['url'] = decorateUrl(playlist.absolute_uri, meta)

                item['bitrate'] = playlist.stream_info.bandwidth
                if None is not playlist.stream_info.resolution:
                    item['with'] = playlist.stream_info.resolution[0]
                    item['heigth'] = playlist.stream_info.resolution[1]
                else:
                    item['with'] = 0
                    item['heigth'] = 0

                item['width'] = item['with']
                item['height'] = item['heigth']
                try:
                    tmpCodecs = playlist.stream_info.codecs.split(',')
                    codecs = []
                    for c in tmpCodecs[::-1]:
                        codecs.append(c.split('.')[0].strip())
                        item['codecs'] = ','.join(codecs)
                except Exception:
                    item['codecs'] = ''
                codecNames = set(item['codecs'].lower().split(',')) - set([''])
                if not item['height'] and codecNames and codecNames <= HLS_AUDIO_CODECS:
                    # an audio-only variant (CODECS lists only audio, no RESOLUTION)
                    item['name'] = "bitrate: %s audio only" % item['bitrate']
                else:
                    item['name'] = "bitrate: %s res: %dx%d" % (item['bitrate'], item['width'], item['height'])
                if item['codecs']:
                    item['name'] += ' ' + item['codecs']
                try:
                    videoRange = playlist.stream_info.video_range
                    if videoRange and videoRange.upper() not in ('SDR', ''):
                        item['name'] += ' ' + videoRange
                    # Dolby Vision: in CODECS itself or as SUPPLEMENTAL-CODECS ("dvh1.08.07/db4h", HLS 2nd edition)
                    allCodecs = '%s,%s' % (playlist.stream_info.codecs or '', playlist.stream_info.supplemental_codecs or '')
                    if re.search(r'(?:^|[,/\s])(?:dvh1|dvhe|dva1|dvav)\.', allCodecs, re.I):
                        item['name'] += ' DV'
                    if playlist.stream_info.frame_rate:
                        item['name'] += ' %gfps' % float(playlist.stream_info.frame_rate)
                except Exception:
                    pass
                if mergeAltAudio and playlist.alt_audio_streams and item['url'].meta.get('iptv_proto') == 'm3u8':
                    # the audio muxed into the variant itself (EXT-X-MEDIA without URI, usually the original
                    # language): the variant as it is, no merge needed - it was missing from the list before
                    for audio_stream in playlist.muxed_audio_streams:
                        muxedItem = dict(item)
                        muxedItem['name'] = '[%s] %s' % (_hlsAudioLabel(audio_stream), muxedItem['name'])
                        retPlaylists.append(muxedItem)
                    altItems = []
                    for audio_stream in playlist.alt_audio_streams:
                        audioUrl = strwithmeta(audio_stream.absolute_uri, item['url'].meta)
                        altItem = dict(item)
                        altItem['name'] = '[%s] %s' % (_hlsAudioLabel(audio_stream), altItem['name'])
                        metaItem = dict(item['url'].meta)
                        # language + name of the rendition: the tags of its track when a download muxes several audio
                        # renditions into one file (iptv_extra_audios)
                        metaItem.update({'audio_url': audioUrl, 'video_url': altItem['url'], 'ff_out_container': 'mpegts',
                                         'iptv_audio_lang': getattr(audio_stream, 'language', '') or '', 'iptv_audio_label': _hlsAudioLabel(audio_stream),
                                         # the player's fallback when the merge would need ffmpeg buffering but there is no ffmpeg
                                         'iptv_hls_master': str(M3U8Url)})
                        altItem['url'] = decorateUrl("merge://audio_url|video_url", metaItem)
                        retPlaylists.append(altItem)
                        altItems.append(altItem)
                    # a download in the download manager takes the variant's OTHER audio renditions along as further
                    # tracks of the file (FFMPEGDownloader); buffered playback uses the link's own audio only
                    # (altMeta, not meta: that is the master's meta every later variant is built from)
                    for altItem in altItems:
                        altMeta = altItem['url'].meta
                        others = [other['url'].meta for other in altItems if str(other['url'].meta['audio_url']) != str(altMeta['audio_url'])]
                        if others:
                            altMeta['iptv_extra_audios'] = [{'url': str(other['audio_url']), 'lang': other['iptv_audio_lang'], 'title': other['iptv_audio_label']} for other in others]
                else:
                    item['alt_audio_streams'] = playlist.alt_audio_streams
                    retPlaylists.append(item)
            # redundant variants (the same quality once more as a fallback, e.g. ZDF live) would show up twice
            # with the same name - the first one is kept
            seenNames = set()
            uniquePlaylists = []
            for item in retPlaylists:
                if item['name'] not in seenNames:
                    seenNames.add(item['name'])
                    uniquePlaylists.append(item)
            retPlaylists = uniquePlaylists
            if sortWithMaxBitrate > -1:
                def __getLinkQuality(itemLink):
                    try:
                        # a variant without BANDWIDTH (None) counts as 0 without a traceback per link
                        return int(itemLink['bitrate'] or 0)
                    except Exception:
                        printExc()
                        return 0

                retPlaylists = CSelOneLink(retPlaylists, __getLinkQuality, sortWithMaxBitrate).getSortedLinks()
                # AV1 / Dolby Vision to the end: set-top boxes do not decode them, so the automatic pick (the
                # first link) must not land on them - they stay in the list to be chosen by hand
                retPlaylists = [i for i in retPlaylists if not _hlsUndecodable(i)] + [i for i in retPlaylists if _hlsUndecodable(i)]
        else:
            if checkContent and 0 == len(m3u8Obj.segments):
                return []
            # a media playlist that really has segments is HLS even when
            # its URL doesn't end in .m3u8 (e.g. .../master.txt, .../playlist?token=)
            # - without iptv_proto it would be buffered with wget as a plain file
            if len(m3u8Obj.segments) and meta.get('iptv_proto') not in ('m3u8', 'em3u8'):
                M3U8Url = strwithmeta(M3U8Url, dict(meta, iptv_proto='m3u8'))
            item = {'name': 'm3u8', 'url': M3U8Url, 'codec': 'unknown', 'with': 0, 'heigth': 0, 'width': 0, 'height': 0, 'bitrate': 'unknown'}
            retPlaylists.append(item)
    except Exception:
        printExc()
    return retPlaylists


def getImpersonateM3U8Playlist(M3U8Url, sortWithMaxBitrate=-1):
    # add 071026: for CDNs that answer 403 to every OpenSSL client (Python, pycurl, hlsdl, the players' ffmpeg),
    # e.g. vidzy.cc. The master is read through curl-impersonate and every link gets the meta that makes
    # iptvdownloadercreator pick ImpersonateHLSDownloader (segments through curl-impersonate as well) and forces
    # buffering. [] when the binary is missing or the request fails. nginx-vod masters with separate audio
    # renditions (index-a2.m3u8 ...) get one link per language: index-v1-a2.m3u8 is video 1 muxed with audio 2.
    if not curlimpersonate.getImpersonateBinary():
        return []
    cm = common()
    meta = dict(strwithmeta(M3U8Url).meta)
    params, postData = cm.getParamsFromUrlWithMeta(M3U8Url)
    params['with_metadata'] = True
    retPlaylists = []
    try:
        # getPageImpersonate without params['impersonate']: the CDN is not registered as an impersonate domain,
        # so getDirectM3U8Playlist keeps failing for it (its links would go to hlsdl and get 403 again)
        result = cm.getPageImpersonate(M3U8Url, params, postData)
        if not result:
            return []
        sts, data = result
        if not sts or '#EXTM3U' not in data:
            printDBG("getImpersonateM3U8Playlist playlist request failed [%s]" % M3U8Url)
            return []
        finalUrl = getattr(data, 'meta', {}).get('url', '') or M3U8Url
        meta.update({'iptv_proto': 'm3u8', 'iptv_impersonate_hls': True, 'iptv_buffering': 'required', 'iptv_format': 'ts'})
        meta.pop('iptv_m3u8_custom_base_link', None)
        m3u8Obj = m3u8.inits(data, finalUrl)
        if not m3u8Obj.is_variant:
            if len(m3u8Obj.segments):
                retPlaylists.append({'name': 'm3u8', 'url': strwithmeta(M3U8Url, meta), 'bitrate': 0, 'width': 0, 'height': 0})
            return retPlaylists
        for playlist in m3u8Obj.playlists:
            uri = playlist.absolute_uri
            bitrate = playlist.stream_info.bandwidth or 0
            width, height = playlist.stream_info.resolution or (0, 0)
            name = 'bitrate: %s res: %dx%d' % (bitrate, width, height)  # like getDirectM3U8Playlist
            item = {'bitrate': bitrate, 'width': width, 'height': height, 'with': width, 'heigth': height}
            muxed = re.search(r'-v\d+-a(\d+)\.m3u8', uri)
            audios = []
            for audio in playlist.alt_audio_streams:
                match = re.search(r'-a(\d+)\.m3u8', audio.absolute_uri or '')
                if match:
                    audios.append((match.group(1), audio))
            if muxed and len(audios) > 1:
                for number, audio in audios:
                    audioItem = dict(item)
                    audioItem['name'] = '[%s] %s' % (_hlsAudioLabel(audio), name)
                    audioItem['url'] = strwithmeta(uri[:muxed.start(1)] + number + uri[muxed.end(1):], dict(meta, iptv_bitrate=bitrate))
                    retPlaylists.append(audioItem)
            else:
                item['name'] = name
                item['url'] = strwithmeta(uri, dict(meta, iptv_bitrate=bitrate))
                retPlaylists.append(item)
        if sortWithMaxBitrate > -1:
            # best bitrate up to the maximum first; stable, so the languages keep the master's order (default first)
            retPlaylists.sort(key=lambda item: (int(item['bitrate']) > sortWithMaxBitrate, -int(item['bitrate'])))
    except Exception:
        printExc()
    return retPlaylists


# ffmpeg >= 7.1.1 (exteplayer3) opens an HLS stream only when every segment url has one of these extensions
# (hls demuxer option allowed_segment_extensions, "Invalid data found when processing input" otherwise)
FFMPEG_HLS_SEGMENT_EXTS = ('3gp', 'aac', 'avi', 'ac3', 'eac3', 'flac', 'mkv', 'm3u8', 'm4a', 'm4s', 'm4v', 'mpg', 'mov', 'mp2',
                           'mp3', 'mp4', 'mpeg', 'mpegts', 'ogg', 'ogv', 'oga', 'ts', 'vob', 'vtt', 'wav', 'webvtt', 'cmfv', 'cmfa', 'ec3', 'fmp4')


def requireDownloaderForDisguisedHls(links):
    # streams that disguise their segments (.js/.css/.png/no extension, anti-adblock) are refused by
    # exteplayer3's ffmpeg; hlsdl does not care -> force buffering for them. Costs one media playlist request.
    if not links:
        return links
    url = links[0]['url']
    meta = getattr(url, 'meta', {})
    if meta.get('iptv_proto') != 'm3u8' or meta.get('iptv_buffering'):
        return links
    if str(url).startswith('merge://'):
        # separate video / audio playlists (vidara): their segments, not the merge:// link itself
        url = meta.get('video_url') or meta.get('audio_url') or ''
        if not str(url).lower().startswith(('http://', 'https://')):
            return links
        url = strwithmeta(url, meta)
    cm = common()
    params, postData = cm.getParamsFromUrlWithMeta(url)
    sts, data = cm.getPage(url, params, postData)
    if not sts or '#EXTM3U' not in data:
        return links
    try:
        segments = m3u8.inits(data, url).segments
        segUrl = segments[0].absolute_uri if len(segments) else ''
    except Exception:
        printExc()
        return links
    path = segUrl.split('?', 1)[0].split('#', 1)[0].rsplit('/', 1)[-1]
    ext = path.rsplit('.', 1)[-1].lower() if '.' in path else ''
    if segUrl and ext not in FFMPEG_HLS_SEGMENT_EXTS:
        # fix 071026: a real image header in front of the MPEG-TS data (timstreams/grandemx: WEBP segments on an
        # image CDN, box log 07.10. #4) - hlsdl before 0.34 writes it into the buffer file and no player opens
        # it; the curl-impersonate helper cuts it off (VOD and live). hlsdl 0.34+ cuts it off itself.
        hlsdlCuts = _hlsdlCutsImageHeads()
        impersonate = not hlsdlCuts and bool(curlimpersonate.getImpersonateBinary())
        # exteplayer3 with "hlsseg" in EPLAYER3_EXTENDED plays such segments directly (iptv_buffering_reason, the
        # player screen drops the buffering then): what is in front of the data decides which bit it needs
        extePlayer3 = _extePlayer3HlsSeg()
        # encrypted (a key other than METHOD=NONE, also with key rotation): the head cannot be seen before decryption,
        # only an exteplayer3 that also skips an image - the segment is only fetched for the impersonate helper then
        encrypted = bool(re.search(r'#EXT-X-KEY:[^\n]*METHOD=(?!NONE)', data))
        kind = _segmentHeadKind(cm, segUrl, params) if (impersonate or (extePlayer3 and not encrypted)) else ''
        if encrypted:
            reason = 'hlsseg1,hlsseg2'
        else:
            # '' (TS hidden in the pixels of a large image, unknown data): always buffered
            reason = {'plain': 'hlsseg1', 'image': 'hlsseg1,hlsseg2'}.get(kind, '')
        imageHead = impersonate and 'image' == kind
        printDBG("requireDownloaderForDisguisedHls segment [%s] head[%s] hlsdl cuts image heads[%s] impersonate[%s] reason[%s] -> iptv_buffering required" % (path, kind, hlsdlCuts, imageHead, reason))
        for item in links:
            itemMeta = dict(getattr(item['url'], 'meta', {}))
            itemMeta['iptv_buffering'] = 'required'
            if reason:
                itemMeta['iptv_buffering_reason'] = reason
            if imageHead:
                itemMeta['iptv_impersonate_hls'] = True
            item['url'] = strwithmeta(item['url'], itemMeta)
    return links


def localPlaylistUrl(name, playlist, keyPath="", key=b""):
    # a playlist that has no address of its own, over the local server (None when it cannot be started): players do not open
    # the http segments of a playlist that is a file. keyPath: the key's URI in the playlist, served as well. The time
    # in the names: every answer is a new address
    try:
        name = "%s/%s" % (name, time.time())
        if keyPath:
            keyUrl = dashmpd.localTextUrl(name + "/key", lambda: key, "key", "application/octet-stream")
            if not keyUrl:
                return None
            playlist = playlist.replace('URI="%s"' % keyPath, 'URI="%s"' % keyUrl)
        return dashmpd.localTextUrl(name, lambda: playlist, "m3u8", "application/vnd.apple.mpegurl")
    except Exception:
        printExc()
    return None


def extePlayer3PlaysAnyHls():
    # exteplayer3 188 and newer: HLS segments with any name or an image in front of the data
    return 3 == _extePlayer3HlsSeg() & 3


def _extePlayer3Cap(name):
    # a capability of the installed exteplayer3 (EPLAYER3_EXTENDED), 0 without one. Imported here, not at the top: a
    # tools module without it (the zadmario port, the offline tests' stub) leaves this helper working
    try:
        from Plugins.Extensions.IPTVPlayer.tools.iptvtools import ExtePlayer3Cap
        return ExtePlayer3Cap(name)
    except Exception:
        printExc()
        return 0


def _extePlayer3HlsSeg():
    # the "hlsseg" bits on their own: what requireDownloaderForDisguisedHls asks (and the tests replace)
    return _extePlayer3Cap('hlsseg')


def _hlsdlCutsImageHeads():
    try:
        from Plugins.Extensions.IPTVPlayer.iptvdm.iptvdh import DMHelper
        return DMHelper.hlsdlCutsImageHeads()
    except Exception:
        printExc()
        return False


def _isTsAt(head, offset):
    return head[offset:offset + 1] == b'\x47' and head[offset + 188:offset + 189] == b'\x47' and head[offset + 376:offset + 377] == b'\x47'


def _segmentHeadKind(cm, segUrl, params):
    # the first 2 KB of the segment: 'plain' MPEG-TS / fMP4 / ADTS / ID3 at the start, 'image' an image signature
    # and three TS sync bytes 188 apart behind it, '' anything else (TS deep inside a large image, unknown data)
    params = dict(params)
    params['header'] = dict(params.get('header', {}), Range='bytes=0-2047')
    params['return_data'] = False
    response = None
    try:
        # an HTTP error comes as (False, the still open HTTPError): closed below as well
        sts, response = cm.getPage(segUrl, params)
        if not sts:
            return ''
        head = response.read(2048)
    except Exception:
        printExc()
        return ''
    finally:
        try:
            if hasattr(response, 'close'):
                response.close()
        except Exception:
            printExc()
    return _classifySegmentHead(head)


def _classifySegmentHead(head):
    if not isinstance(head, bytes) or len(head) < 8:
        return ''
    if _isTsAt(head, 0) or head[:3] == b'ID3' or head[4:8] in (b'ftyp', b'styp', b'moof', b'sidx', b'moov') \
            or (head[:1] == b'\xff' and (ord(head[1:2]) & 0xf6) == 0xf0):
        return 'plain'
    if not (head[:4] == b'RIFF' or head[:8] == b'\x89PNG\r\n\x1a\n' or head[:3] == b'\xff\xd8\xff' or head[:4] == b'GIF8'):
        return ''
    for offset in range(1, len(head) - 376):
        if _isTsAt(head, offset):
            return 'image'
    return ''


def getF4MLinksWithMeta(manifestUrl, checkExt=True, cookieParams={}, sortWithMaxBitrate=-1):
    if checkExt and not manifestUrl.split('?')[0].endswith('.f4m'):
        return []
    cm = common()
    headerParams, postData = cm.getParamsFromUrlWithMeta(manifestUrl)
    headerParams.update(cookieParams)
    retPlaylists = []
    sts, data = cm.getPage(manifestUrl, headerParams, postData)
    if sts:
        liveStreamDetected = False
        if 'live' == CParsingHelper.getDataBeetwenMarkers(data, '<streamType>', '</streamType>', False)[1].strip():
            liveStreamDetected = True
        tmp = cm.ph.getDataBeetwenMarkers(data, '<manifest', '</manifest>')[1]
        baseUrl = cm.ph.getDataBeetwenReMarkers(tmp, re.compile('<baseURL[^>]*?>'), re.compile('</baseURL>'), False)[1].strip()
        printDBG("|||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||||| " + baseUrl)
        if baseUrl == '':
            baseUrl = manifestUrl
        tmp = cm.ph.getAllItemsBeetwenMarkers(tmp, '<media', '>')
        for item in tmp:
            link = cm.ph.getSearchGroups(item, '''href=['"]([^'^"]+)['"]''')[0]
            if link != '':
                link = urljoin(baseUrl, link)
            if cm.isValidUrl(link):
                try:
                    bitrate = int(cm.ph.getSearchGroups(item, '''bitrate=['"]([^'^"]+)['"]''')[0])
                except Exception:
                    bitrate = 0
                retPlaylists.append({'name': '[f4m/hds] bitrate[%s]' % bitrate, 'bitrate': bitrate, 'url': link})
        if 0 == len(retPlaylists):
            bitrates = re.compile('bitrate="([0-9]+?)"').findall(data)
            for item in bitrates:
                link = strwithmeta(manifestUrl, {'iptv_proto': 'f4m', 'iptv_bitrate': item})
                if liveStreamDetected:
                    link.meta['iptv_livestream'] = True
                try:
                    bitrate = int(item)
                except Exception:
                    bitrate = 0
                retPlaylists.append({'name': '[f4m/hds] bitrate[%s]' % item, 'bitrate': bitrate, 'url': link})
        if 0 == len(retPlaylists):
            link = strwithmeta(manifestUrl, {'iptv_proto': 'f4m'})
            if liveStreamDetected:
                link.meta['iptv_livestream'] = True
            retPlaylists.append({'name': '[f4m/hds]', 'bitrate': 0, 'url': link})
        if sortWithMaxBitrate > -1:
            def __getLinkQuality(itemLink):
                try:
                    return int(itemLink['bitrate'])
                except Exception:
                    printExc()
                    return 0

            retPlaylists = CSelOneLink(retPlaylists, __getLinkQuality, sortWithMaxBitrate).getSortedLinks()
    return retPlaylists


def _toStatus(value):
    try:
        return int(value)
    except Exception:
        return 0


def _setLastHostError(makeText):
    # the message shown when a link list stays empty; makeText gets the translation function
    try:
        from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import SetIPTVPlayerLastHostError, TranslateTXT as _
        SetIPTVPlayerLastHostError(makeText(_).strip())
    except Exception:
        printExc()


def getMPDLinksWithMeta(manifestUrl, checkExt=True, cookieParams={}, sortWithMaxBandwidth=-1):
    # update 251026: real XML reading (libs/dashmpd.py) - one link per video x audio track of the period that
    # plays, subtitle files of the MPD as external_sub_tracks (segmented ones of a VOD as a local .vtt joined by
    # dashmpd, update 261026), DRM representations left out; the players and the
    # downloader get the MPD cut down to the chosen representations (iptv_dash_sel, dashmpd.localManifestUrl)
    if checkExt and not manifestUrl.split('?')[0].endswith('.mpd'):
        return []
    cm = common()
    headerParams, postData = cm.getParamsFromUrlWithMeta(manifestUrl)
    headerParams.update(cookieParams)
    headerParams['with_metadata'] = True
    sts, data = cm.getPage(manifestUrl, headerParams, postData)
    if not sts:
        printDBG("getMPDLinksWithMeta manifest request failed [%s]" % manifestUrl)
        # an empty link list said nothing (e.g. HTTP 429 of a site that limits requests): the status as message
        status = _toStatus(getattr(data, 'meta', {}).get('status_code') or getattr(cm, 'meta', {}).get('status_code'))
        if status:
            reason = ' (%s)' % HTTP_REASONS[status] if status in HTTP_REASONS else ''
            site = urlparse(manifestUrl).netloc
            _setLastHostError(lambda _: '%s HTTP %d%s' % (_('Loading %s failed due to following error:') % site, status, reason))
        return []
    finalUrl = getattr(data, 'meta', {}).get('url') or manifestUrl
    # CENC keys of the host (iptv_drm_keys) and an exteplayer3 that takes --key: the DRM tracks are played
    keys = getattr(manifestUrl, 'meta', {}).get('iptv_drm_keys', '')
    allowDrm = bool(keys) and bool(_extePlayer3Cap('drmkey') & 1)
    if allowDrm:
        # keys of other KIDs (rotated, a list of the site that is out of date) play nothing: DRM as without keys
        mpdKids = {kid.replace('-', '').lower() for kid in re.findall(r'default_KID\s*=\s*"([0-9a-fA-F-]{32,36})"', str(data))}
        keyKids = {pair.split(':', 1)[0].strip().replace('-', '').lower() for pair in keys.split(',') if ':' in pair}
        if mpdKids and not mpdKids & keyKids:
            printDBG("getMPDLinksWithMeta: no key for the KIDs %s of the MPD (keys for %s)" % (sorted(mpdKids), sorted(keyKids)))
            allowDrm = False
    try:
        mpd = dashmpd.parseMpd(data, finalUrl, allowDrm=allowDrm)
    except Exception:
        printExc()
        return []
    if mpd['drm_only']:
        _setLastHostError(lambda _: _('Video with DRM protection.'))
        return []
    dashmpd.rememberManifest(manifestUrl, finalUrl, str(data), mpd['dynamic'])
    retPlaylists = dashmpd.buildLinks(mpd, manifestUrl)
    if mpd.get('drm'):
        # only exteplayer3 decrypts: neither the downloaders (buffering) nor gstplayer
        for item in retPlaylists:
            item['url'] = strwithmeta(item['url'], {'iptv_buffering': 'forbidden'})
    if sortWithMaxBandwidth > -1:
        def __getLinkQuality(itemLink):
            try:
                return int(itemLink['bandwidth'])
            except Exception:
                printExc()
                return 0

        retPlaylists = CSelOneLink(retPlaylists, __getLinkQuality, sortWithMaxBandwidth).getSortedLinks()
    # VP9 / AV1 / Dolby Vision to the end, like the HLS list: the automatic pick must not land on them - also for a
    # caller without sorting (the URL list: angel-one had VP9 from row 6 on, between the audio tracks)
    return [i for i in retPlaylists if not i.get('undecodable')] + [i for i in retPlaylists if i.get('undecodable')]


# add 181026: Altcha proof of work (VOE's captcha page, after ResolveURL captcha_lib.AltchaSolver, which credits
# github.com/opastorello/altcha-solver): SHA-256/384/512 (legacy "challenge" = hash of salt + number, or a hex
# prefix of hash(nonce + counter)) and PBKDF2/SHA-256/384/512 (prefix of the derived key)
ALTCHA_MAX_ITERATIONS = 20000
# the number of a legacy challenge lies in 0 .. "maxnumber" (Altcha's own default); a smaller limit misses it
ALTCHA_MAX_NUMBER = 1000000
ALTCHA_KEY_LENGTHS = {'sha256': 32, 'sha384': 48, 'sha512': 64}


def _altchaBytes(value):
    try:
        return unhexlify(value)
    except Exception:
        return six.ensure_binary(value)


def altchaSolve(challenge):
    # the solution dict ({"counter", "hash" / "derivedKey", "time"}) or None
    params = challenge.get('parameters', challenge) if isinstance(challenge, dict) else {}
    algorithm = str(params.get('algorithm', 'SHA-256')).upper()
    hashName = 'sha512' if '512' in algorithm else 'sha384' if '384' in algorithm else 'sha256'
    start = time.time()
    try:
        if 'PBKDF2' in algorithm:
            nonce, salt = unhexlify(params['nonce']), unhexlify(params['salt'])
            cost, prefix = int(params['cost']), params['keyPrefix']
            keyLength = int(params.get('keyLength') or ALTCHA_KEY_LENGTHS[hashName])
            for counter in range(ALTCHA_MAX_ITERATIONS):
                key = hexlify(hashlib.pbkdf2_hmac(hashName, nonce + struct.pack('>I', counter), salt, cost, keyLength)).decode('ascii')
                if key.startswith(prefix):
                    return {'counter': counter, 'derivedKey': key, 'time': round((time.time() - start) * 1000, 1)}
        elif 'challenge' in params:
            salt, target = str(params['salt']), params['challenge']
            for counter in range(min(int(params.get('maxnumber') or ALTCHA_MAX_NUMBER), ALTCHA_MAX_NUMBER) + 1):
                digest = hashlib.new(hashName, six.ensure_binary('%s%d' % (salt, counter))).hexdigest()
                if digest == target:
                    return {'counter': counter, 'hash': digest, 'time': round((time.time() - start) * 1000, 1)}
        else:
            nonce, prefix = _altchaBytes(params.get('nonce', params.get('salt', ''))), params.get('keyPrefix', '00')
            for counter in range(ALTCHA_MAX_ITERATIONS):
                digest = hashlib.new(hashName, nonce + struct.pack('>I', counter)).hexdigest()
                if digest.startswith(prefix):
                    return {'counter': counter, 'derivedKey': digest, 'time': round((time.time() - start) * 1000, 1)}
    except Exception:
        printExc()
        return None
    printDBG("altchaSolve %s: no solution after %.1f s" % (algorithm, time.time() - start))
    return None


def altchaPayload(challenge):
    # the value of the form's "altcha" field: base64 of {"challenge": <as served>, "solution": ...}; "" when unsolved
    solution = altchaSolve(challenge)
    if not solution:
        return ''
    return six.ensure_str(base64.b64encode(six.ensure_binary(json.dumps({'challenge': challenge, 'solution': solution}, separators=(',', ':')))))
