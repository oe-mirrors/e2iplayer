# -*- coding: utf-8 -*-
LAST_MODIFIED = "25.12.2026"
# 06.12.2026 - new host for m3upt.com: Portuguese live TV, radio and programmes of its M3U list, now/next from its XMLTV EPG
###################################################
# LOCAL import
###################################################
from Plugins.Extensions.IPTVPlayer.components.ihost import CBaseHostClass, CHostBase
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _, SetIPTVPlayerLastHostError, GetIPTVPlayerLastHostError
from Plugins.Extensions.IPTVPlayer.components.iptvconfigmenu import IsSidecarEnabled
from Plugins.Extensions.IPTVPlayer.libs.e2ijson import loads as json_loads, dumps as json_dumps
from Plugins.Extensions.IPTVPlayer.libs.m3uparser import GetM3uAttribs, SplitExtInf
from Plugins.Extensions.IPTVPlayer.libs.urlmetahelper import buildSidecarFromItem, applySidecarToLinks, sidecarFromUrlMeta, decorateResolvedLinkItems
from Plugins.Extensions.IPTVPlayer.libs.urlparserhelper import getDirectM3U8Playlist, getMPDLinksWithMeta
from Plugins.Extensions.IPTVPlayer.p2p3.manipulateStrings import ensure_str, ensure_str_deep
from Plugins.Extensions.IPTVPlayer.tools.iptvpaging import addPagingItems, isJumpItem, jumpTarget
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc, GetCacheSubDir, GetTmpDir, rm
from Plugins.Extensions.IPTVPlayer.tools.iptvtypes import strwithmeta
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedhelper import IPTVWatchedHelper
from Plugins.Extensions.IPTVPlayer.tools.iptvwatchedfoldermixin import GenericFolderWatchedScraperMixin, GenericFolderWatchedHostMixin
###################################################
# FOREIGN import
###################################################
import base64
import calendar
import os
import re
import time
import zlib
###################################################

PAGE_SIZE = 100
LIST_TTL = 3600  # the list changes about once a day and has no tokenised addresses
EPG_TTL = 6 * 3600
EPG_HORIZON = 24 * 3600  # programmes kept from the 8-day XMLTV (3 MB gzip, 37 MB XML)
PROBE_TIMEOUT = 4
VLC_UA = 'VLC/3.0.20 LibVLC/3.0.20'

PROG_RE = re.compile(r'<programme start="(\d{14})(?: ([+-]\d{4}))?" stop="(\d{14})(?: ([+-]\d{4}))?" channel="([^"]+)"')
TITLE_RE = re.compile(r'<title[^>]*>([^<]*)</title>')
DESC_RE = re.compile(r'<desc[^>]*>([^<]*)</desc>')
HEX_RE = re.compile(r'^[0-9a-fA-F]{32}$')


def GetConfigList():
    return []


def gettytul():
    return 'https://m3upt.com/'


def _domain(url):
    m = re.match(r'^https?://(?:www\.)?([^/:?#]+)', url or '')
    return m.group(1).lower() if m else ''


def _xmltvTime(stamp, zone):
    # "20261206003000" + "+0000" -> unix time
    t = calendar.timegm((int(stamp[0:4]), int(stamp[4:6]), int(stamp[6:8]), int(stamp[8:10]), int(stamp[10:12]), int(stamp[12:14]), 0, 0, 0))
    if zone:
        offset = int(zone[1:3]) * 3600 + int(zone[3:5]) * 60
        t -= offset if zone[0] == '+' else -offset
    return t


def _keyHex(value):
    # a KID / key as 32 hex digits or base64(url) of 16 bytes -> lower hex, '' otherwise
    value = value.strip()
    if HEX_RE.match(value):
        return value.lower()
    try:
        raw = base64.b64decode(value.replace('-', '+').replace('_', '/') + '=' * (-len(value) % 4))
    except Exception:
        return ''
    return ensure_str(base64.b16encode(raw)).lower() if len(raw) == 16 else ''


def _clearKeys(pairs):
    # [(kid, key)] -> "kidhex:keyhex,..." (iptv_drm_keys), '' when one of them is not a ClearKey pair
    out = []
    for kid, key in pairs:
        kid, key = _keyHex(kid), _keyHex(key)
        if not kid or not key:
            return ''
        out.append('%s:%s' % (kid, key))
    return ','.join(out)


def _keyPairs(text):
    # "kid:key,kid:key" -> [(kid, key)]
    pairs = []
    for pair in text.split(','):
        kid, sep, key = pair.strip().partition(':')
        if not sep:
            return []
        pairs.append((kid, key))
    return pairs


def _drmPlayable():
    # exteplayer3 with "drmkey" & 1 in EPLAYER3_EXTENDED decrypts ClearKey (CENC) with --key
    try:
        from Plugins.Extensions.IPTVPlayer.tools.iptvtools import ExtePlayer3Cap
        return bool(ExtePlayer3Cap('drmkey') & 1)
    except Exception:
        return False


def _kodiProp(line, entry):
    # #KODIPROP lines of inputstream.adaptive: ClearKey keys (drm_legacy / drm / license_key), stream headers;
    # Widevine or a licence server -> DRM without keys (not playable)
    key, _sep, value = line[len('#KODIPROP:'):].partition('=')
    key, value = key.strip().lower(), value.strip()
    if key.endswith('stream_headers') or key.endswith('manifest_headers'):
        _headersFromQuery(value, entry['hdrs'])
        return
    if key.endswith('.drm_legacy'):
        system, _sep, keys = value.partition('|')
        entry['drm'] = True
        if 'clearkey' in system.lower() and not keys.startswith('http'):
            entry['drm_keys'] = _clearKeys(_keyPairs(keys))
    elif key.endswith('.drm'):
        entry['drm'] = True
        try:
            systems = json_loads(value)
            for system, conf in systems.items():
                keyids = (conf.get('license') or {}).get('keyids') if 'clearkey' in system.lower() and isinstance(conf, dict) else None
                if isinstance(keyids, dict) and keyids:
                    entry['drm_keys'] = _clearKeys([(ensure_str(k), ensure_str(v)) for k, v in keyids.items()])
                    break
        except Exception:
            printExc()
    elif key.endswith('.license_type'):
        entry['drm'] = True
        entry['lic_type'] = value.lower()
    elif key.endswith('.license_key'):
        entry['drm'] = True
        if 'clearkey' in entry.get('lic_type', 'clearkey') and not value.startswith('http'):
            if value.startswith('{'):
                try:
                    entry['drm_keys'] = _clearKeys([(ensure_str(k), ensure_str(v)) for k, v in json_loads(value).items()])
                except Exception:
                    printExc()
            else:
                entry['drm_keys'] = _clearKeys(_keyPairs(value))


def _headersFromQuery(text, headers):
    # "User-Agent=...&Referer=..." (Kodi url|headers, stream_headers)
    for pair in text.split('&'):
        name, sep, value = pair.partition('=')
        name = name.strip().lower()
        if not sep:
            continue
        if name == 'user-agent':
            headers['User-Agent'] = value.strip()
        elif name in ('referer', 'referrer'):
            headers['Referer'] = value.strip()
        elif name == 'origin':
            headers['Origin'] = value.strip()


class M3UPT(GenericFolderWatchedScraperMixin, CBaseHostClass):
    # a channel / programme is opened again from the list (fresh address and keys); the stored headers and keys
    # are only the fallback when the list no longer has it
    FAV_FIELDS = ('name', 'type', 'category', 'group', 'media_group', 'pattern', 'url', 'title', 'icon', 'ch_name', 'ch_id',
                  'hdrs', 'drm_keys', 'media', 'radio', 'live')

    def __init__(self):
        CBaseHostClass.__init__(self, {'history': 'm3upt', 'cookie': 'm3upt.cookie'})
        self.MAIN_URL = gettytul()
        self.M3U_URL = self.MAIN_URL + 'iptv'
        self.EPG_URL = self.MAIN_URL + 'epg'
        self.HEADER = self.cm.getDefaultHeader(browser='chrome')
        self.defaultParams = {'header': self.HEADER}
        self.channels = []
        self.groups = []
        self.mediaGroups = set()
        self.listTs = 0
        self.epg = None
        self.epgTs = 0
        self.watchedHelper = IPTVWatchedHelper('m3upt')
        self.wfInitFolderCache()

    ###################################################
    # watched flag and favourites
    ###################################################
    def _getWatchedKeyForItem(self, cItem):
        # programmes (media="true" rows) and their groups; live channels and radio have none
        try:
            if not isinstance(cItem, dict):
                return ''
            if cItem.get('type', '') == 'video' and cItem.get('media') and cItem.get('url'):
                return 'video:%s' % cItem['url']
            if cItem.get('category', '') == 'list_channels' and cItem.get('media_group') and cItem.get('group'):
                return 'folder:%s' % cItem['group']
        except Exception:
            printExc()
        return ''

    def getFavouriteData(self, cItem):
        return self.getFavouriteFieldsData(cItem)

    ###################################################
    # M3U list
    ###################################################
    def loadPlaylist(self, force=False):
        if self.channels and not force and time.time() - self.listTs < LIST_TTL:
            return True
        sts, data = self.getPage(self.M3U_URL)
        if not sts or '#EXTINF' not in data:
            printDBG('M3UPT.loadPlaylist: no list')
            return bool(self.channels)
        channels, groups, mediaGroups = [], [], set()
        entry = None
        for line in data.replace('\r', '').split('\n'):
            line = line.strip()
            if line.startswith('#EXTINF:'):
                attribs, title = SplitExtInf(line[8:])
                attrs = GetM3uAttribs(attribs, True)
                entry = {'name': title.strip() or attrs.get('tvg-name', ''), 'icon': attrs.get('tvg-logo', ''),
                         'group': attrs.get('group-title', '') or _('Other'), 'id': attrs.get('tvg-id', ''),
                         'radio': attrs.get('radio', '') == 'true', 'media': attrs.get('media', '') == 'true',
                         'hdrs': {}, 'drm': False, 'drm_keys': ''}
            elif entry is None:
                continue
            elif line.startswith('#EXTVLCOPT:'):
                # the whole rest is the value: a User-Agent holds commas, the list puts it in quotes
                key, _sep, value = line[11:].partition('=')
                key, value = key.strip().lower(), value.strip().strip('"').strip("'")
                if key == 'http-user-agent':
                    entry['hdrs']['User-Agent'] = value
                elif key in ('http-referrer', 'http-referer'):
                    entry['hdrs']['Referer'] = value
                elif key == 'http-origin':
                    entry['hdrs']['Origin'] = value
            elif line.startswith('#KODIPROP:'):
                _kodiProp(line, entry)
            elif line and not line.startswith('#'):
                url, _sep, extra = line.partition('|')
                if extra:
                    _headersFromQuery(extra, entry['hdrs'])
                entry['url'] = url.strip()
                entry.pop('lic_type', None)
                if entry['name'] and entry['url'].startswith('http'):
                    channels.append(entry)
                    if entry['group'] not in groups:
                        groups.append(entry['group'])
                    if entry['media']:
                        mediaGroups.add(entry['group'])
                entry = None
        printDBG('M3UPT.loadPlaylist: %d entries, %d groups' % (len(channels), len(groups)))
        self.channels, self.groups, self.mediaGroups, self.listTs = channels, groups, mediaGroups, time.time()
        return True

    ###################################################
    # EPG (XMLTV)
    ###################################################
    def _epgCacheFile(self):
        return GetCacheSubDir('m3upt', 'epg.json')

    def getEpg(self, download=False):
        # now/next data: memory, then the trimmed cache file (24 h of programmes, refreshed after 6 h); the XMLTV
        # itself only when download is set (INFO) - the lists never wait for it
        now = time.time()
        if self.epg is not None and now - self.epgTs < EPG_TTL:
            return self.epg
        try:
            path = self._epgCacheFile()
            if os.path.isfile(path) and now - os.path.getmtime(path) < EPG_TTL:
                with open(path, 'r') as f:
                    self.epg = ensure_str_deep(json_loads(f.read()))
                self.epgTs = os.path.getmtime(path)
                return self.epg
        except Exception:
            printExc()
        if not download:
            return self.epg or {}
        epg = self._downloadEpg()
        if epg is not None:
            self.epg, self.epgTs = epg, now
            try:
                with open(self._epgCacheFile(), 'w') as f:
                    f.write(json_dumps(epg))
            except Exception:
                printExc()
        return self.epg or {}

    def _downloadEpg(self):
        start = time.time()
        gzFile = GetTmpDir('m3upt_epg.xml.gz')
        ret = self.cm.saveWebFile(gzFile, self.EPG_URL, {'header': self.HEADER, 'timeout': 20})
        if not ret.get('sts'):
            printDBG('M3UPT: EPG download failed (%s)' % ret.get('reason', ''))
            rm(gzFile)
            return None
        wanted = set(ch['id'] for ch in self.channels if ch['id'])
        try:
            epg = self._parseEpg(gzFile, wanted, time.time())
        except Exception:
            printExc()
            epg = None
        rm(gzFile)
        if epg is not None:
            printDBG('M3UPT: EPG %d bytes, %d channels in %.1f s' % (ret.get('fsize', 0), len(epg), time.time() - start))
        return epg

    def _parseEpg(self, path, wanted, now):
        # streamed: gzip in 256 kB chunks, only the <programme> tags of the list's channels inside now .. now + 24 h
        # are read further (title, desc); the 37 MB XML is never in memory as a whole
        horizon = now + EPG_HORIZON
        decomp = zlib.decompressobj(16 + zlib.MAX_WBITS)
        epg = {}
        tail = b''
        with open(path, 'rb') as f:
            while True:
                raw = f.read(262144)
                buf = tail + (decomp.decompress(raw) if raw else decomp.flush())
                cut = buf.rfind(b'</programme>')
                if raw and cut < 0:
                    tail = buf
                    continue
                cut = cut + 12 if cut >= 0 else len(buf)
                tail = buf[cut:]
                text = ensure_str(buf[:cut], errors='replace')
                for m in PROG_RE.finditer(text):
                    channel = m.group(5)
                    if channel not in wanted:
                        continue
                    stop = _xmltvTime(m.group(3), m.group(4))
                    if stop <= now:
                        continue
                    begin = _xmltvTime(m.group(1), m.group(2))
                    if begin > horizon:
                        continue
                    body = text[m.end():text.find('</programme>', m.end())]
                    title = TITLE_RE.search(body)
                    desc = DESC_RE.search(body)
                    epg.setdefault(channel, []).append([begin, stop, self.cleanHtmlStr(title.group(1)) if title else '',
                                                        self.cleanHtmlStr(desc.group(1)) if desc else ''])
                if not raw:
                    break
        for progs in epg.values():
            progs.sort()
        return epg

    def nowNext(self, epg, chId):
        # [(label, [start, stop, title, desc])]: the running programme and the one after it
        now = time.time()
        progs = [p for p in epg.get(chId, []) if p[1] > now]
        if progs and progs[0][0] <= now:
            return list(zip((_('Now'), _('Next')), progs[:2]))
        return [(_('Next'), p) for p in progs[:1]]

    def epgShort(self, epg, chId):
        lines = []
        for label, prog in self.nowNext(epg, chId):
            lines.append('%s: %s %s' % (label, time.strftime('%H:%M', time.localtime(prog[0])), prog[2]))
        return '[/br]'.join(lines)

    ###################################################
    # lists
    ###################################################
    def listMainMenu(self, cItem):
        self.loadPlaylist()
        if self.channels:
            self.addDir({'name': 'category', 'category': 'list_channels', 'good_for_fav': True, 'title': _('All'), 'group': ''})
        for group in self.groups:
            self.addDir({'name': 'category', 'category': 'list_channels', 'good_for_fav': True, 'title': group, 'group': group,
                         'media_group': group in self.mediaGroups})
        self.listsTab(self.searchItems(), {'name': 'category'})

    def listChannels(self, cItem):
        self.loadPlaylist()
        group = cItem.get('group', '')
        pattern = cItem.get('pattern', '').lower()
        page = max(1, int(cItem.get('page', 1) or 1))
        drmPlayable = _drmPlayable()
        entries, drmHidden = [], 0
        for ch in self.channels:
            if group and ch['group'] != group:
                continue
            if pattern and pattern not in ch['name'].lower() and pattern not in ch['group'].lower():
                continue
            if ch['drm'] and not (drmPlayable and ch['drm_keys']):
                # Widevine / licence server, or no exteplayer3 that decrypts ClearKey
                drmHidden += 1
                continue
            entries.append(ch)
        printDBG('M3UPT.listChannels [%s|%s]: %d listed, %d with DRM left out' % (group, pattern, len(entries), drmHidden))
        if not entries and drmHidden:
            self.addMarker({'title': _('Video with DRM protection.'), 'desc': ''})
            return
        epg = self.getEpg()
        for ch in entries[(page - 1) * PAGE_SIZE:page * PAGE_SIZE]:
            self.addChannel(ch, epg)
        lastPage = (len(entries) + PAGE_SIZE - 1) // PAGE_SIZE
        if lastPage > 1:
            # local paging over the loaded list; the template only switches the Jump row on
            addPagingItems(self, dict(cItem), page, page < lastPage, lastPage, self.M3U_URL + '#page={page}')

    def addChannel(self, ch, epg):
        desc = [ch['group']]
        if ch['id']:
            now = self.epgShort(epg, ch['id'])
            if now:
                desc.append(now)
        params = {'name': 'category', 'category': 'channel', 'good_for_fav': True, 'title': ch['name'], 'url': ch['url'],
                  'icon': ch['icon'], 'desc': '[/br]'.join(desc), 'group': ch['group'], 'ch_name': ch['name'], 'ch_id': ch['id'],
                  'hdrs': dict(ch['hdrs']), 'drm_keys': ch['drm_keys'], 'media': ch['media'], 'radio': ch['radio']}
        if not ch['media']:
            params['live'] = True
        if ch['radio']:
            self.addAudio(params)
        else:
            self.addVideo(params)

    def listSearchResult(self, cItem, searchPattern, searchType):
        pattern = (searchPattern or '').strip()
        if pattern:
            # an ordinary channel list (paging and favourites as there)
            self.listChannels({'name': 'category', 'category': 'list_channels', 'group': '', 'pattern': pattern})
        if not self.currList:
            SetIPTVPlayerLastHostError(_('No results found for: %s') % pattern)

    ###################################################
    # links
    ###################################################
    def _freshEntry(self, cItem):
        # the row's channel in the current list (address and keys may change); None when it is gone
        self.loadPlaylist()
        url = cItem.get('url', '')
        for ch in self.channels:
            if ch['url'] == url:
                return ch
        for ch in self.channels:
            if ch['name'] == cItem.get('ch_name') and ch['group'] == cItem.get('group'):
                return ch
        return None

    def getLinksForVideo(self, cItem):
        printDBG('M3UPT.getLinksForVideo [%s]' % cItem.get('url', ''))
        ch = self._freshEntry(cItem)
        if ch is None:
            ch = {'url': cItem.get('url', ''), 'hdrs': cItem.get('hdrs') or {}, 'drm_keys': cItem.get('drm_keys', ''),
                  'drm': bool(cItem.get('drm_keys')), 'media': cItem.get('media', False)}
        url = ch['url']
        if not url:
            return []
        # StreamTheWorld (numbered servers -> official redirect) is resolved by urlparser in getVideoLinks
        meta = dict(ch['hdrs'])
        if ch['drm']:
            if not (ch['drm_keys'] and _drmPlayable()):
                SetIPTVPlayerLastHostError(_('Video with DRM protection.'))
                return []
            meta['iptv_drm_keys'] = ch['drm_keys']
        if not ch['media']:
            meta['iptv_livestream'] = True
        links = [{'name': _domain(url), 'url': strwithmeta(url, meta), 'need_resolve': 1}]
        if ch['media']:
            return applySidecarToLinks(links, buildSidecarFromItem(cItem, IsSidecarEnabled(), ''))
        return links

    def _probeAgent(self, url, meta):
        # direct radio streams without a User-Agent in the list: some servers refuse one or the other (06.12.:
        # centova.radio.com.pt/proxy/558 browser 404 / VLC 200, centova.radio.com.pt:9434 VLC 401 / browser 200);
        # the browser UA is only tried after an HTTP refusal - a dead server costs one timeout, not two; an HTML page
        # (Shoutcast status page for browsers) is no stream. None: the server cannot be reached at all (no name, refused,
        # no connection within PROBE_TIMEOUT) - the player would only wait another ~20 s for the same timeout
        for agent in (VLC_UA, self.HEADER.get('User-Agent')):
            header = dict((key, meta[key]) for key in ('Referer', 'Origin') if meta.get(key))
            header['User-Agent'] = agent
            sts, data = self.cm.getPage(url, {'header': header, 'max_data_size': 2048, 'timeout': PROBE_TIMEOUT})
            code = self.cm.meta.get('status_code', 0) or 0
            printDBG('M3UPT probe [%s] -> %s' % (agent, code))
            if code in (200, 206) and not (sts and str(data).lstrip()[:1] == '<'):
                return agent
            if not code:
                # a Shoutcast v1 "ICY 200 OK" answer also comes without an HTTP code - only connection failures count
                error = (getattr(data, 'meta', None) or {}).get('pycurl_error') or self.cm.meta.get('pycurl_error') or ()
                if error and (error[0] in (6, 7) or (error[0] == 28 and 'Connection timed out' in str(error[1]))):
                    return None
                break
        return VLC_UA

    def getVideoLinks(self, videoUrl):
        printDBG('M3UPT.getVideoLinks [%s]' % videoUrl)
        if not self.cm.isValidUrl(videoUrl):
            return []
        sidecar = sidecarFromUrlMeta(videoUrl, IsSidecarEnabled())
        meta = dict(getattr(videoUrl, 'meta', {}))
        url = str(videoUrl)
        path = url.split('?', 1)[0].lower()
        if self.up.checkHostSupport(url) == 1:
            links = self.up.getVideoLinkExt(videoUrl)
        elif '.m3u8' in path:
            meta.setdefault('User-Agent', self.HEADER.get('User-Agent'))
            meta['iptv_proto'] = 'm3u8'
            links = getDirectM3U8Playlist(strwithmeta(url, meta), checkExt=False, checkContent=True, sortWithMaxBitrate=99999999)
        elif '.mpd' in path:
            meta.setdefault('User-Agent', self.HEADER.get('User-Agent'))
            SetIPTVPlayerLastHostError('')
            links = getMPDLinksWithMeta(strwithmeta(url, meta), False, sortWithMaxBandwidth=99999999)
            if not links and GetIPTVPlayerLastHostError(False):
                # getMPDLinksWithMeta told why (HTTP 403 outside Portugal, DRM)
                return []
        else:
            links = []
            if not meta.get('User-Agent'):
                meta['User-Agent'] = self._probeAgent(url, meta)
            if meta['User-Agent']:
                links = [{'name': _domain(url), 'url': strwithmeta(url, meta)}]
        if not links:
            SetIPTVPlayerLastHostError(_('No stream available'))
            return []
        return decorateResolvedLinkItems(links, sidecar)

    ###################################################
    # INFO key
    ###################################################
    def getArticleContent(self, cItem):
        lines, info = [], {'genre': cItem.get('group', '')}
        if not cItem.get('media'):
            if cItem.get('ch_id'):
                epg = self.getEpg(download=True)
                for label, prog in self.nowNext(epg, cItem['ch_id']):
                    span = '%s - %s' % (time.strftime('%H:%M', time.localtime(prog[0])), time.strftime('%H:%M', time.localtime(prog[1])))
                    lines.append('%s: %s  %s' % (label, span, prog[2]))
                    if prog[3]:
                        lines.append(prog[3])
                    lines.append('')
            if not lines:
                lines.append(_('No programme guide for this channel.'))
        info['station'] = _domain(cItem.get('url', ''))
        info = dict((k, v) for k, v in info.items() if v)
        icon = cItem.get('icon', '')
        return [{'title': cItem.get('title', ''), 'text': '[/br]'.join(lines).strip() or cItem.get('desc', ''),
                 'images': [{'title': '', 'url': icon}] if icon else [], 'other_info': info}]

    ###################################################
    def handleService(self, index, refresh=0, searchPattern='', searchType=''):
        CBaseHostClass.handleService(self, index, refresh, searchPattern, searchType)
        if isJumpItem(self.currItem):
            self.currItem = jumpTarget(self, self.currItem)
        name = self.currItem.get('name', '')
        category = self.currItem.get('category', '')
        printDBG('M3UPT.handleService name[%s] category[%s]' % (name, category))
        self.currList = []
        if refresh == 1:
            self.listTs = 0  # a refresh reads the list again
        if name is None:
            self.listMainMenu({'name': 'category'})
        elif category == 'list_channels':
            self.listChannels(self.currItem)
        elif category in ('search', 'search_next_page'):
            cItem = dict(self.currItem)
            cItem.update({'search_item': False, 'name': 'category'})
            self.listSearchResult(cItem, searchPattern, searchType)
        elif category == 'search_history':
            self.listsHistory({'name': 'history', 'category': 'search'}, 'desc')
        else:
            printExc()
        CBaseHostClass.endHandleService(self, index, refresh)


class IPTVHost(GenericFolderWatchedHostMixin, CHostBase):

    def __init__(self):
        CHostBase.__init__(self, M3UPT(), True, [])
        self.cachedRet = None
        self.refreshAfterWatchedFlagChange = False
        self.watchedHelper = IPTVWatchedHelper('m3upt')

    def withArticleContent(self, cItem):
        return cItem.get('type', '') in ('video', 'audio') and bool(cItem.get('url'))
