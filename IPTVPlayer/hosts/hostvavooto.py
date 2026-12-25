# -*- coding: utf-8 -*-
LAST_MODIFIED = "25.12.2026"
# VAVOO.TO: IPTV live channels per country (logic of the Kodi "vavoo" addon).
# - signature: POST www.vavoo.tv/api/app/ping (anonymous app ping) -> addonSig, valid ~15 min
# - channel lists: POST kool.to/mediahubmx-catalog.json (filter group = country, paged by cursor)
# - play: POST kool.to/mediahubmx-resolve.json with the channel url -> HLS url
# The same channel comes in several variants (".b", ".c", ".s" sources, HD/HD+/backup): one row per channel,
# the variants are its links. Live TV only: no watched flag, no movie metadata.
# 08.10.2026 - local paging (100 channels per page) for long letter lists and the search (no cut at 300),
#   countries over 100 channels split by letter, letter folders reopen from favourites, sidecar
# 09.10.2026 - vavoo.to reset the box's TLS connection: one more try as Chrome (curl-impersonate)
# 13.11.2026 - API on kool.to (vavoo.to times out), vavoo.to kept as fallback
###################################################
# LOCAL import
###################################################
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _, SetIPTVPlayerLastHostError
from Plugins.Extensions.IPTVPlayer.components.ihost import CHostBase, CBaseHostClass
from Plugins.Extensions.IPTVPlayer.components.iptvconfigmenu import IsSidecarEnabled
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc, b64Decode
from Plugins.Extensions.IPTVPlayer.tools.iptvtypes import strwithmeta
from Plugins.Extensions.IPTVPlayer.libs.e2ijson import loads as json_loads, dumps as json_dumps
from Plugins.Extensions.IPTVPlayer.libs.urlmetahelper import buildSidecarFromItem, applySidecarToLinks, sidecarFromUrlMeta, decorateResolvedLinkItems
from Plugins.Extensions.IPTVPlayer.tools.iptvpaging import addPagingItems, isJumpItem, jumpTarget
from Plugins.Extensions.IPTVPlayer.p2p3.manipulateStrings import ensure_str
###################################################
# FOREIGN import
###################################################
from datetime import datetime
import random
import re
import time
###################################################


def GetConfigList():
    return []


def gettytul():
    return 'https://vavoo.to/'


class VavooTo(CBaseHostClass):

    PING_URLS = ['https://www.vavoo.tv/api/app/ping', 'https://www.lokke.app/api/app/ping', 'https://www.vypn.net/api/app/ping']
    # 13.11.2026: vavoo.to no longer answers (connect timeout); kool.to serves the same API with the same
    # signature and also resolves the old vavoo.to channel urls of favourites. The first answering domain is kept.
    API_DOMAINS = ['kool.to', 'vavoo.to']
    CATALOG_URL = 'https://kool.to/mediahubmx-catalog.json'
    API_UA = 'okhttp/4.11.0'
    STREAM_UA = 'VAVOO/2.6'
    CLIENT_VERSION = '3.0.2'
    CACHE_TIME = 600
    LETTER_LIMIT = 100  # a country with more channels is split by first letter
    PAGE_SIZE = 100  # local paging of a long letter list / search result
    FALLBACK_GROUPS = ['Albania', 'Arabia', 'Balkans', 'Bulgaria', 'Croatia', 'France', 'Germany', 'Italy', 'Netherlands',
                       'Poland', 'Portugal', 'Romania', 'Russia', 'Spain', 'Turkey', 'United Kingdom']
    # variant markers that do not make a different channel
    VARIANT_RE = re.compile(r'\s*(\(BACK ?UP[^)]*\)|\bF?HD\+?|\bUHD\b|\bRAW\b|\bHEVC\b|\b(?:1080|720)P?\b|\[[^\]]*\])', re.I)
    SOURCE_RE = re.compile(r'\s+\.([a-z0-9])$', re.I)
    FAV_FIELDS = ('name', 'category', 'type', 'title', 'group', 'letter', 'search_pattern', 'links', 'icon', 'url')

    def __init__(self):
        printDBG("VavooTo.__init__")
        CBaseHostClass.__init__(self, {'history': 'VavooTo', 'cookie': 'vavooto.cookie'})
        self.MAIN_URL = 'https://vavoo.to/'
        self.DEFAULT_ICON_URL = 'https://www.vavoo.tv/assets/wt1/img/logo-text-vavoo.png'
        self.sig = ''
        self.sigValidUntil = 0
        self.groups = []
        self.cache = {}
        self.deviceId = '%016x' % random.getrandbits(64)
        self.apiDomains = list(self.API_DOMAINS)
        self.lastTransportError = False

    ###################################################
    # API
    ###################################################
    def _apiPost(self, action, body):
        # mediahubmx-<action>.json on the first domain that answers; that domain moves to the front
        for domain in list(self.apiDomains):
            data = self._post('https://%s/mediahubmx-%s.json' % (domain, action), body)
            if data is not None:
                if domain != self.apiDomains[0]:
                    printDBG('VavooTo._apiPost: %s answers, used first from now on' % domain)
                    self.apiDomains.remove(domain)
                    self.apiDomains.insert(0, domain)
                return data
            if not self.lastTransportError:
                # the domain answered (an offline source, HTTP 500, no JSON) - the next domain would say the same
                break
            printDBG('VavooTo._apiPost: no answer from %s' % domain)
        return None

    def _post(self, url, body, withSig=True):
        data = self._postOnce(url, body, withSig)
        if data is None and withSig and not self.lastTransportError:
            # a new signature only helps when the domain answered; one that is unreachable stays unreachable
            printDBG('VavooTo._post: no answer, new signature and one retry')
            self.sig = ''
            self.sigValidUntil = 0
            data = self._postOnce(url, body, withSig, True)
        return data

    def _postOnce(self, url, body, withSig=True, forceSig=False):
        header = {'User-Agent': self.API_UA, 'Accept': 'application/json', 'Content-Type': 'application/json; charset=utf-8'}
        # True only when the domain could not be reached at all (then the next API domain is worth a try)
        self.lastTransportError = False
        if withSig:
            sig = self._getSignature(forceSig)
            if not sig:
                return None
            header['mediahubmx-signature'] = sig
        # with_metadata: the meta (pycurl_error) is only on the answer with it; timeout: an unreachable domain
        # (vavoo.to since 13.11.2026) must not hold the list for the system's connect timeout
        params = {'header': header, 'raw_post_data': True, 'with_metadata': True, 'timeout': 15}
        sts, data = self.cm.getPage(url, params, json_dumps(body))
        # also without an answer at all (the urllib path has no pycurl_error)
        if not sts and (data is None or (getattr(data, 'meta', None) or {}).get('pycurl_error')):
            # box log 09.10.2026: vavoo.to reset the box's TLS connection ("Connection reset by peer") while the
            # PC got the list - once more as Chrome (curl-impersonate: Chrome's TLS fingerprint and User-Agent, the
            # other headers incl. the signature stay; the catalog answers any User-Agent)
            printDBG('VavooTo._postOnce: %s - retrying with curl-impersonate' % str((getattr(data, 'meta', None) or {}).get('pycurl_error', 'no answer')))
            sts, data = self.cm.getPage(url, dict(params, impersonate=True), json_dumps(body))
            self.lastTransportError = not sts and (data is None or bool((getattr(data, 'meta', None) or {}).get('pycurl_error')))
        if not sts or not data:
            return None
        try:
            return json_loads(data)
        except Exception:
            printDBG('VavooTo._post: no JSON from %s' % url)
        return None

    def _pingBodies(self):
        # 07.11.2026: the catalog answers HTTP 500 to the old Android ping (tv.vavoo.app 3.1.20 with buildId/engine/
        # signatures); the desktop app and the VYPN app identities are accepted
        ts = int(time.time() * 1000)
        electron = {
            'reason': 'app-focus', 'locale': 'de', 'theme': 'dark',
            'metadata': {
                'device': {'type': 'desktop', 'uniqueId': self.deviceId},
                'os': {'name': 'win32', 'version': 'Windows 10 Pro', 'abis': ['x64'], 'host': 'Lenovo'},
                'app': {'platform': 'electron'},
                'version': {'package': 'tv.vavoo.app', 'binary': '3.1.8', 'js': '3.1.8'},
            },
            'appFocusTime': 0, 'playerActive': False, 'playDuration': 0, 'devMode': False, 'hasAddon': True, 'castConnected': False,
            'package': 'tv.vavoo.app', 'version': '3.1.8', 'process': 'app', 'firstAppStart': ts, 'lastAppStart': ts,
            'ipLocation': None, 'adblockEnabled': True,
            'proxy': {'supported': ['ss'], 'engine': 'Mu', 'enabled': False, 'autoServer': True},
            'iap': {'supported': False},
        }
        vypn = {
            'token': '', 'reason': 'app-focus', 'locale': 'en', 'theme': 'dark',
            'metadata': {
                'device': {'type': 'phone', 'uniqueId': self.deviceId},
                'os': {'name': 'android', 'version': '14', 'abis': ['arm64-v8a'], 'host': 'android'},
                'app': {'platform': 'android'},
                'version': {'package': 'net.vypn.app', 'binary': '1.4.1', 'js': '1.4.1'},
            },
            'appFocusTime': 0, 'playerActive': False, 'playDuration': 0, 'devMode': False, 'hasAddon': True, 'castConnected': False,
            'package': 'net.vypn.app', 'version': '1.4.1', 'process': 'app', 'firstAppStart': ts - 86400000,
            'lastAppStart': ts, 'ipLocation': None, 'adblockEnabled': True, 'migrationApplied': False,
            'migrationTargetInstalled': False,
            'proxy': {'supported': ['ss'], 'engine': 'Mu', 'ssVersion': '2022', 'enabled': False, 'autoServer': True, 'id': ''},
            'iap': {'supported': False, 'error': ''},
        }
        return [electron, vypn]

    def _getSignature(self, force=False):
        now = time.time()
        if not force and self.sig and now < self.sigValidUntil - 30:
            return self.sig
        sig = ''
        for body in self._pingBodies():
            for url in self.PING_URLS:
                data = self._post(url, body, withSig=False)
                sig = (data or {}).get('addonSig') if isinstance(data, dict) else ''
                if sig:
                    printDBG('VavooTo._getSignature: signature from %s (%s)' % (url, body['metadata']['app'].get('platform')))
                    break
            if sig:
                break
        if not sig:
            printDBG('VavooTo._getSignature: no addonSig')
            SetIPTVPlayerLastHostError(_('VAVOO did not hand out a session signature. Try again later.'))
            return ''
        validUntil = now + 600
        try:
            # addonSig = base64(JSON {"data": "<JSON with validUntil in ms>", "signature": ...})
            info = json_loads(json_loads(b64Decode(sig))['data'])
            if info.get('validUntil'):
                validUntil = min(validUntil + 1800, float(info['validUntil']) / 1000.0)
        except Exception:
            printDBG('VavooTo._getSignature: validUntil not readable')
        self.sig = sig
        self.sigValidUntil = validUntil
        return sig

    def _catalogBody(self, group, search='', cursor=0):
        return {'language': 'de', 'region': 'AT', 'catalogId': 'iptv', 'id': 'iptv', 'adult': False, 'search': search,
                'sort': 'name', 'filter': {'group': group}, 'cursor': cursor, 'clientVersion': self.CLIENT_VERSION}

    def _fetchGroup(self, group, search=''):
        key = (group, search)
        hit = self.cache.get(key)
        if hit and time.time() - hit[0] < self.CACHE_TIME:
            return hit[1]
        items = []
        cursor = 0
        complete = True
        for _i in range(20):
            data = self._apiPost('catalog', self._catalogBody(group, search, cursor))
            if not isinstance(data, dict):
                complete = False
                break
            if not self.groups:
                try:
                    for flt in ((data.get('features') or {}).get('filter') or []):
                        if flt.get('id') == 'group':
                            self.groups = [g for g in (flt.get('values') or []) if g]
                except Exception:
                    printExc()
            items.extend([it for it in (data.get('items') or []) if isinstance(it, dict) and it.get('url')])
            cursor = data.get('nextCursor')
            if cursor in (None, '', 0):
                break
        channels = self._groupChannels(items)
        if items and complete:
            now = time.time()
            self.cache = dict((k, v) for k, v in self.cache.items() if now - v[0] < self.CACHE_TIME)
            self.cache[key] = (now, channels)
        return channels

    def _channelKey(self, name):
        key = self.SOURCE_RE.sub('', name)
        key = self.VARIANT_RE.sub(' ', key)
        return re.sub(r'\s+', ' ', key).strip(' -|').upper()

    def _groupChannels(self, items):
        order = []
        byKey = {}
        for it in items:
            name = ensure_str(it.get('name') or '').strip()
            if not name:
                continue
            title = self._channelKey(name) or name.upper()
            # the search runs over all countries: the same name in two countries stays two channels
            key = (it.get('group') or '', title)
            ch = byKey.get(key)
            if ch is None:
                ch = {'title': title, 'group': it.get('group') or '', 'icon': '', 'links': [], 'epg': []}
                byKey[key] = ch
                order.append(key)
            m = self.SOURCE_RE.search(name)
            label = self.SOURCE_RE.sub('', name).strip()
            if m:
                label += ' (%s)' % m.group(1)
            ch['links'].append({'name': label, 'url': it['url']})
            # the catalog's channel logos (logo.huhu.to) are broken (TLS alert on https, empty body on http):
            # no icon instead of 200+ failing downloads per list
            if not ch['epg'] and it.get('epg'):
                ch['epg'] = it['epg']
        return [byKey[k] for k in order]

    def _epgDesc(self, epg):
        now = time.time()
        lines = []
        try:
            for e in epg:
                start, stop = float(e.get('start') or 0), float(e.get('stop') or 0)
                if stop and stop < now:
                    continue
                label = _('Now') if start <= now else _('Next')
                lines.append('%s %s - %s: %s' % (label, datetime.fromtimestamp(start).strftime('%H:%M'),
                                                  datetime.fromtimestamp(stop).strftime('%H:%M'), self.cleanHtmlStr(e.get('name') or '')))
                if len(lines) >= 2:
                    break
        except Exception:
            printExc()
        return '[/br]'.join(lines)

    def _addChannel(self, cItem, ch):
        desc = self._epgDesc(ch.get('epg') or [])
        info = '%s | %d %s' % (ch['group'], len(ch['links']), _('sources'))
        params = {'name': 'category', 'category': 'play', 'title': ch['title'], 'group': ch['group'],
                  'links': ch['links'], 'icon': ch['icon'], 'live': True, 'good_for_fav': True,
                  'url': ch['links'][0]['url'], 'desc': info + ('[/br]' + desc if desc else '')}
        self.addVideo(params)

    ###################################################
    # lists
    ###################################################
    def listGroups(self, cItem):
        if not self.groups:
            self._fetchGroup('Germany')
        groups = self.groups or list(self.FALLBACK_GROUPS)
        # the default country first, the rest alphabetical
        groups = sorted(groups, key=lambda g: (g != 'Germany', g))
        for g in groups:
            params = dict(cItem)
            params.update({'category': 'list_group', 'title': g, 'group': g, 'good_for_fav': True})
            self.addDir(params)

    def _addChannelPage(self, cItem, channels):
        # local paging: the API hands out the whole country / search at once
        try:
            page = max(1, int(cItem.get('page', 1) or 1))
        except (TypeError, ValueError):
            page = 1
        lastPage = max(1, (len(channels) + self.PAGE_SIZE - 1) // self.PAGE_SIZE)
        page = min(page, lastPage)
        for ch in channels[(page - 1) * self.PAGE_SIZE:page * self.PAGE_SIZE]:
            self._addChannel(cItem, ch)
        if lastPage > 1:
            # the page lives in 'page' only; the template (without "{page}") just enables "Jump"
            addPagingItems(self, cItem, page, page < lastPage, lastPage, self.CATALOG_URL)

    def listGroup(self, cItem):
        channels = self._fetchGroup(cItem['group'])
        if not channels:
            if not self.currList:
                SetIPTVPlayerLastHostError(_('No matching entries found.'))
            return
        if len(channels) <= self.LETTER_LIMIT or cItem.get('letter'):
            letter = cItem.get('letter', '')
            self._addChannelPage(cItem, [ch for ch in channels if not letter or self._letterOf(ch['title']) == letter])
            return
        counts = {}
        for ch in channels:
            lt = self._letterOf(ch['title'])
            counts[lt] = counts.get(lt, 0) + 1
        for lt in sorted(counts, key=lambda x: (x == '#', x)):
            params = dict(cItem)
            params.update({'category': 'list_letter', 'title': '%s (%d)' % (lt, counts[lt]), 'letter': lt, 'good_for_fav': True})
            self.addDir(params)

    @staticmethod
    def _letterOf(title):
        c = title[:1].upper()
        if 'A' <= c <= 'Z':
            return c
        return '#'

    def listSearch(self, cItem):
        pattern = cItem.get('search_pattern', '').strip()
        if not pattern:
            return
        # an empty group filter searches all countries in one (cursor paged) list; Germany first
        channels = sorted(self._fetchGroup('', pattern), key=lambda ch: (ch['group'] != 'Germany', ch['group']))
        rows = []
        for ch in channels:
            row = dict(ch)
            if ch['group'] != 'Germany':
                row['title'] = '%s [%s]' % (ch['title'], ch['group'])
            rows.append(row)
        self._addChannelPage(cItem, rows)
        if not channels:
            SetIPTVPlayerLastHostError(_('No matching entries found.'))

    ###################################################
    # links
    ###################################################
    def getLinksForVideo(self, cItem):
        printDBG("VavooTo.getLinksForVideo [%s]" % cItem.get('title', ''))
        links = cItem.get('links') or []
        if not links and cItem.get('url'):
            links = [{'name': cItem.get('title', 'VAVOO'), 'url': cItem['url']}]
        urlTab = []
        for idx, lk in enumerate(links):
            if not lk.get('url'):
                continue
            urlTab.append({'name': '%d. %s' % (idx + 1, lk.get('name') or 'VAVOO'), 'url': lk['url'], 'need_resolve': 1})
        return applySidecarToLinks(urlTab, buildSidecarFromItem(cItem, IsSidecarEnabled()))

    def getVideoLinks(self, url):
        printDBG("VavooTo.getVideoLinks [%s]" % url)
        sidecar = sidecarFromUrlMeta(url, IsSidecarEnabled())
        data = self._apiPost('resolve', {'language': 'de', 'region': 'AT', 'url': str(url), 'clientVersion': self.CLIENT_VERSION})
        urlTab = []
        for it in (data if isinstance(data, list) else []):
            u = (it or {}).get('url') if isinstance(it, dict) else ''
            if not u or not self.cm.isValidUrl(u):
                continue
            meta = {'User-Agent': self.STREAM_UA, 'iptv_livestream': True}
            if '.m3u8' in u or '/hls/' in u:
                meta['iptv_proto'] = 'm3u8'
            urlTab.append({'name': 'VAVOO', 'url': strwithmeta(u, meta), 'need_resolve': 0})
        if not urlTab:
            SetIPTVPlayerLastHostError(_('This source is offline at the moment. Try another source of the channel.'))
        return decorateResolvedLinkItems(urlTab, sidecar)

    def getArticleContent(self, cItem):
        # country, number of sources and the EPG lines (now / next) of the catalog
        other = {}
        if cItem.get('group'):
            other['country'] = cItem['group']
        if cItem.get('links'):
            other['source'] = '%d %s' % (len(cItem['links']), _('sources'))
        desc = cItem.get('desc', '')
        # EPG lines when the catalog has them, otherwise the "country | n sources" line
        text = desc.split('[/br]', 1)[1] if '[/br]' in desc else (desc or cItem.get('title', ''))
        return [{'title': cItem.get('title', ''), 'text': text, 'images': [], 'other_info': other}]

    def getFavouriteData(self, cItem):
        if cItem.get('links') or cItem.get('group'):
            return self.getFavouriteFieldsData(cItem)
        return CBaseHostClass.getFavouriteData(self, cItem)

    ###################################################
    def handleService(self, index, refresh=0, searchPattern='', searchType=''):
        printDBG('VavooTo.handleService start')
        CBaseHostClass.handleService(self, index, refresh, searchPattern, searchType)
        if isJumpItem(self.currItem):
            self.currItem = jumpTarget(self, self.currItem)
        name = self.currItem.get("name", None)
        category = self.currItem.get("category", '')
        printDBG("VavooTo.handleService: name[%s] category[%s]" % (name, category))
        self.currList = []

        if name is None:
            # main menu = the countries, then search
            self.listGroups({'name': 'category'})
            self.listsTab(self.searchItems(), {'name': 'category'})
        elif category in ('list_group', 'list_letter'):
            self.listGroup(self.currItem)
        elif category == 'list_search':
            self.listSearch(self.currItem)
        elif category in ("search", "search_next_page"):
            self.listSearch({'name': 'category', 'category': 'list_search', 'search_pattern': searchPattern})
        elif category == "search_history":
            self.listsHistory({'name': 'history', 'category': 'search'}, 'desc', _("Type: "))
        else:
            printExc()
        CBaseHostClass.endHandleService(self, index, refresh)


class IPTVHost(CHostBase):

    def __init__(self):
        CHostBase.__init__(self, VavooTo(), True, [])

    def withArticleContent(self, cItem):
        return cItem.get('type') == 'video'
