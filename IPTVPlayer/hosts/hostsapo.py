# -*- coding: utf-8 -*-
LAST_MODIFIED = "06.12.2026"
# 06.12.2026 - new host for sapo.pt: Portuguese news (sections, partners, RSS, newspaper covers, auto news, tag search)
###################################################
# LOCAL import
###################################################
from Plugins.Extensions.IPTVPlayer.components.ihost import CBaseHostClass, CHostBase, CDisplayListItem
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _, SetIPTVPlayerLastHostError
from Plugins.Extensions.IPTVPlayer.libs.e2ijson import loads as json_loads
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc
from Plugins.Extensions.IPTVPlayer.tools.iptvpaging import addPagingItems, isJumpItem, jumpTarget
###################################################
# FOREIGN import
###################################################
import re
import unicodedata
###################################################

MAIN_URL = 'https://sapo.pt/'
AUTO_URL = 'https://auto.sapo.pt/'
STRING_TYPES = (type(''), type(u''))
# no article picture: logos of the partners (40x40), avatars, tracking pixels
NO_PICTURE = ('logo', 'icon', 'avatar', 'pixel', 'sprite', 'banner', 'H=40&')

# sections of the site: (name on the site, path); each has a paged list "<group>/<path>/ultimas?pagina=N" (max. 10 pages)
SECTIONS = {
    'noticias': [('Nacional', 'nacional'), ('Internacional', 'internacional'), ('Local', 'local'), ('Economia', 'economia'),
                 ('Tecnologia', 'tecnologia'), ('Opinião', 'opiniao')],
    'desporto': [('SAPO Score', 'sapo-score'), ('Motores', 'motores'), ('Outras Modalidades', 'outras-modalidades')],
    'cultura-lifestyle': [('Viagens', 'viagens'), ('Música', 'musica'), ('Filmes, Séries e TV', 'filmes-series-tv'), ('Fama', 'fama'),
                          ('Signos', 'signos'), ('Bem-estar', 'bem-estar'), ('Moda e Beleza', 'moda-beleza'), ('À Mesa', 'a-mesa'),
                          ('Passatempos e Quizzes', 'passatempos-quizzes')],
}
# sections whose "ultimas" list has only a few rows and no pages: their own page instead
NO_LATEST_LIST = ('sapo-score',)


def gettytul():
    return 'https://sapo.pt/'


class Sapo(CBaseHostClass):
    FAV_FIELDS = ('name', 'type', 'category', 'url', 'url_tpl', 'group', 'partner')

    def __init__(self):
        CBaseHostClass.__init__(self, {'history': 'sapo.pt', 'cookie': 'sapo.pt.cookie'})
        self.MAIN_URL = MAIN_URL
        self.HEADER = self.cm.getDefaultHeader(browser='chrome')
        self.HEADER['Accept-Language'] = 'pt-PT,pt;q=0.9'
        self.defaultParams = {'header': self.HEADER, 'use_cookie': True, 'load_cookie': True, 'save_cookie': True, 'cookiefile': self.COOKIE_FILE}
        self.MENU = [
            {'category': 'list_cards', 'good_for_fav': True, 'title': _('Home'), 'url': MAIN_URL},
            {'category': 'list_rss', 'good_for_fav': True, 'title': _('Latest') + ' (RSS)', 'url': MAIN_URL + 'rss/ultimas'},
            {'category': 'list_rss', 'good_for_fav': True, 'title': _('Highlights') + ' (RSS)', 'url': MAIN_URL + 'rss/destaques'},
            {'category': 'list_section', 'good_for_fav': True, 'title': 'Notícias', 'group': 'noticias'},
            {'category': 'list_section', 'good_for_fav': True, 'title': 'Desporto', 'group': 'desporto'},
            {'category': 'list_section', 'good_for_fav': True, 'title': 'Cultura e Lifestyle', 'group': 'cultura-lifestyle'},
            {'category': 'list_cover_sections', 'good_for_fav': True, 'title': 'Newspaper covers', 'url': MAIN_URL + 'noticias/jornais/nacional'},
            {'category': 'list_partners', 'good_for_fav': True, 'title': 'Partners', 'url_tpl': MAIN_URL + 'parceiros?pagina={page}'},
            {'category': 'list_cards', 'good_for_fav': True, 'title': 'SAPO Auto', 'url_tpl': AUTO_URL + 'noticias?p={page}'},
        ] + self.searchItems()

    ###################################################
    # helpers
    ###################################################
    def _url(self, url, base=None):
        url = (url or '').replace('&amp;', '&').strip()
        if url == '' or url.startswith('data:'):
            return ''
        return self.getFullUrl(url, base or MAIN_URL)

    def _picture(self, url, base=None):
        # thumbs.web.sapo.io sends JPEG instead of WebP with png=0 (saves the WebP conversion on the box)
        url = self._url(url, base)
        if 'thumbs.web.sapo.io' in url:
            url = re.sub(r'([?&])webp=1', r'\1png=0', url)
        return url

    def _rowPicture(self, block, base):
        # the first real picture of a card (not the logo of the partner)
        for src in re.findall(r'''<img[^>]+?(?:data-src|src)=['"]([^'"]+)['"]''', block):
            if src.startswith('data:') or any(x in src for x in NO_PICTURE):
                continue
            return self._picture(src, base)
        return ''

    def _clean(self, txt):
        # "|" is a line break in the INFO view
        return self.cleanHtmlStr(re.sub(r'<!\[CDATA\[|\]\]>', '', txt or '')).replace('|', '/').strip()

    def _tagSlug(self, text):
        # "José Mourinho" -> "jose-mourinho" (url of the site's tag page)
        try:
            if not isinstance(text, type(u'')):
                text = text.decode('utf-8', 'ignore')
            text = u''.join([c for c in unicodedata.normalize('NFKD', text) if not unicodedata.combining(c)])
        except Exception:
            printExc()
        return str(re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-'))

    ###################################################
    # menus
    ###################################################
    def listSection(self, cItem):
        group = cItem.get('group', '')
        self.addDir({'name': 'category', 'category': 'list_cards', 'good_for_fav': True, 'title': '%s - %s' % (cItem.get('title', ''), _('All')),
                     'url_tpl': '%s%s/ultimas?pagina={page}' % (MAIN_URL, group)})
        for title, slug in SECTIONS.get(group, []):
            params = {'name': 'category', 'category': 'list_cards', 'good_for_fav': True, 'title': title}
            if slug in NO_LATEST_LIST:
                params['url'] = '%s%s/%s' % (MAIN_URL, group, slug)
            else:
                params['url_tpl'] = '%s%s/%s/ultimas?pagina={page}' % (MAIN_URL, group, slug)
            self.addDir(params)

    def listPartners(self, cItem):
        # <li class="partner" id="doc-..."> <picture> ... <img src="https://thumbs.web.sapo.io/?H=80&W=80&...&png=1" alt="21 TV">
        #   <h2 class="section-title mb-2"><a href="https://sapo.pt/parceiros/21-tv">21 TV</a></h2> <a href="https://21tv.sapo.pt/">21tv.sapo.pt/</a></li>
        #   18 per page, <a href="?pagina=2" class="next-button">
        page = int(cItem.get('page', 1) or 1)
        sts, data = self.getPage(cItem['url_tpl'].format(page=page))
        if not sts:
            return
        found = False
        for item in self.cm.ph.getAllItemsBeetwenMarkers(data, ('<li', '>', 'partner'), '</li>'):
            href, title = self.cm.ph.getSearchGroups(item, r'''<h2[^>]*>\s*<a[^>]+href=['"]([^'"]*/parceiros/[^'"]+)['"][^>]*>([^<]+)<''', 2)
            title = self._clean(title)
            if href == '' or title == '':
                continue
            found = True
            site = self._clean(self.cm.ph.getSearchGroups(item, r'''</h2>\s*<a[^>]+>([^<]+)</a>''')[0])
            icon = self._picture(self.cm.ph.getSearchGroups(item, r'''<img[^>]+src=['"]([^'"]+)['"]''')[0]).replace('H=80&W=80', 'H=160&W=160')
            self.addDir({'name': 'category', 'category': 'list_cards', 'good_for_fav': True, 'title': title, 'desc': site,
                         'url_tpl': self._url(href) + '?pagina={page}', 'icon': icon})
        if found:
            addPagingItems(self, cItem, page, 'class="next-button"' in data, 0, cItem.get('url_tpl', ''))

    ###################################################
    # lists
    ###################################################
    def listCards(self, cItem):
        # sapo.pt: <article class="article-default" data-partner="ECO" ...><a class="picture" href="/artigo/..."><img src="...">
        #   ... <small class="date">há 20 minutos</small> <h3 class="heading-default"><a href="/artigo/...">Title</a></h3>
        #   <a class="button-tag" href="/tags/atualidade">Atualidade</a></article>
        #   paged lists: <nav class="pagination"> ... <a href="?pagina=2" class="next-button">
        # auto.sapo.pt: <article class="news-card"> ... <h4><a href="/noticias/...">Title</a></h4> <div class="meta">AutoGear</div>
        #   <div class="meta">05 dezembro 2026</div></article> ... <a class="page-link" href="?p=832" aria-label="Última página">
        printDBG('Sapo.listCards [%s]' % cItem)
        page = int(cItem.get('page', 1) or 1)
        url = cItem['url_tpl'].format(page=page) if cItem.get('url_tpl') else cItem.get('url', '')
        sts, data = self.getPage(url)
        if not sts or self.cm.meta.get('status_code') == 404:
            # unknown tag (search) or page after the last one: the 404 page shows other articles
            return
        seen = set()
        for item in self.cm.ph.getAllItemsBeetwenMarkers(data, '<article', '</article>'):
            if 'article-newspaper' in item[:100]:
                continue
            title = ''
            for tag in ('h2', 'h3', 'h4'):
                title = self._clean(self.cm.ph.getDataBeetwenNodes(item, ('<%s' % tag, '>'), ('</%s' % tag, '>'), False)[1])
                if title:
                    break
            if title == '':
                title = self._clean(self.cm.ph.getSearchGroups(item, r'''alt=['"]([^'"]+)['"]''')[0])
            itemUrl = ''
            for href in re.findall(r'''<a[^>]+href=['"]([^'"#][^'"]*)['"]''', item):
                if '/parceiros/' not in href and '/tags/' not in href:
                    itemUrl = self._url(href, url)
                    break
            if title == '' or itemUrl == '' or itemUrl in seen:
                continue
            seen.add(itemUrl)
            partner = self._clean(self.cm.ph.getSearchGroups(item, r'''data-partner=['"]([^'"]+)['"]''')[0])
            date = self._clean(self.cm.ph.getDataBeetwenNodes(item, ('<small', '>', 'date'), ('</small', '>'), False)[1])
            tag = self._clean(self.cm.ph.getDataBeetwenNodes(item, ('<a', '>', 'button-tag'), ('</a', '>'), False)[1])
            meta = [self._clean(x) for x in re.findall(r'<div class="meta">([^<]+)</div>', item)]
            lead = self._clean(self.cm.ph.getDataBeetwenNodes(item, ('<p', '>', 'lead'), ('</p', '>'), False)[1])
            info = ' - '.join([x for x in [partner, date, tag] + meta if x])
            self.addArticle({'name': 'category', 'good_for_fav': True, 'title': title, 'url': itemUrl, 'partner': partner,
                             'icon': self._rowPicture(item, url), 'desc': '[/br]'.join([x for x in (info, lead) if x])})

        if cItem.get('url_tpl') and seen:
            hasNext = 'class="next-button"' in data
            lastPage = 0
            last = self.cm.ph.getSearchGroups(data, r'''href=['"]\?p=(\d+)['"][^>]*aria-label=['"][^'"]*ltima''')[0]
            if last:
                lastPage = int(last)
                hasNext = page < lastPage
            addPagingItems(self, cItem, page, hasNext, lastPage, cItem.get('url_tpl', ''))

    def listRss(self, cItem):
        # <item><title>..</title><link>..</link><description>..</description><pubDate>Sun, 06 Dec 2026 08:16:08 +0000</pubDate>
        #   <author>Bola na Rede</author><category>Futebol</category><enclosure url="https://thumbs.web.sapo.io/?H=720&amp;W=1280&amp;..."></item>
        printDBG('Sapo.listRss [%s]' % cItem.get('url', ''))
        sts, data = self.getPage(cItem['url'])
        if not sts:
            return

        def tag(item, name):
            return self._clean(self.cm.ph.getDataBeetwenNodes(item, ('<%s' % name, '>'), ('</%s' % name, '>'), False)[1])
        for item in self.cm.ph.getAllItemsBeetwenMarkers(data, '<item>', '</item>'):
            title, url = tag(item, 'title'), tag(item, 'link').replace('&amp;', '&')
            if title == '' or not url.startswith('http'):
                continue
            icon = self.cm.ph.getSearchGroups(item, r'''<enclosure[^>]+url=['"]([^'"]+)['"]''')[0] or \
                self.cm.ph.getSearchGroups(item, r'''<media:content[^>]+url=['"]([^'"]+)['"]''')[0]
            # list icon 720x405 instead of 1280x720
            icon = self._picture(icon).replace('H=720&W=1280', 'H=405&W=720')
            date = self.cm.ph.getSearchGroups(tag(item, 'pubDate'), r'(\d+ \w+ \d{4} \d+:\d+)')[0]
            info = ' - '.join([x for x in (date, tag(item, 'author'), tag(item, 'category')) if x])
            self.addArticle({'name': 'category', 'good_for_fav': True, 'title': title, 'url': url, 'icon': icon,
                             'desc': '[/br]'.join([x for x in (info, tag(item, 'description')) if x])})

    def listCoverSections(self, cItem):
        # <div class="pills ..."> <a class="active" href="/noticias/jornais/nacional">Nacional</a> ... </div> <div class="content">
        sts, data = self.getPage(cItem['url'])
        if not sts:
            return
        pills = self.cm.ph.getDataBeetwenNodes(data, ('<div', '>', 'pills'), ('<div', '>', 'content'), False)[1]
        for href, title in re.findall(r'''<a[^>]+href=['"](/noticias/jornais/[^'"]+)['"][^>]*>([^<]+)</a>''', pills):
            self.addDir({'name': 'category', 'category': 'list_covers', 'good_for_fav': True, 'title': self._clean(title), 'url': self._url(href)})
        if not self.currList:
            self.listCovers(cItem, data)

    def listCovers(self, cItem, data=None):
        # <article class="article-newspaper" id="doc-..."> <a class="trigger" href="https://thumbs.web.sapo.io/?pic=...&W=1000&H=1500&webp=1"
        #   ... data-title="Público" data-date="06/12/2026" ...> <picture> ... <img src="https://thumbs.web.sapo.io/?H=335&W=272&...">
        printDBG('Sapo.listCovers [%s]' % cItem.get('url', ''))
        if data is None:
            sts, data = self.getPage(cItem['url'])
            if not sts:
                return
        seen = set()
        for item in self.cm.ph.getAllItemsBeetwenMarkers(data, ('<article', '>', 'article-newspaper'), '</article>'):
            trigger = self.cm.ph.getSearchGroups(item, r'''(<a[^>]+class=['"]trigger['"][^>]*>)''')[0]
            url = self._picture(self.cm.ph.getSearchGroups(trigger, r'''href=['"]([^'"]+)['"]''')[0])
            if url == '' or url in seen:
                continue
            seen.add(url)
            title = self._clean(self.cm.ph.getSearchGroups(trigger, r'''data-title=['"]([^'"]+)['"]''')[0]) or \
                self._clean(self.cm.ph.getSearchGroups(trigger, r'''aria-label=['"]([^'"]+)['"]''')[0])
            date = self.cm.ph.getSearchGroups(trigger, r'''data-date=['"]([^'"]+)['"]''')[0]
            self.addPicture({'name': 'category', 'title': title, 'url': url, 'icon': self._rowPicture(item, MAIN_URL) or url,
                             'desc': ' - '.join([x for x in (cItem.get('title', ''), date) if x]), 'cover_date': date})

    def listSearchResult(self, cItem, searchPattern, searchType):
        # the site's own search is a Google custom search (JavaScript only) - its tag pages list the articles of a topic
        printDBG('Sapo.listSearchResult [%s]' % searchPattern)
        slug = self._tagSlug(searchPattern)
        if slug:
            self.listCards({'name': 'category', 'category': 'list_cards', 'url_tpl': '%stags/%s?pagina={page}' % (MAIN_URL, slug)})
        if not self.currList:
            SetIPTVPlayerLastHostError(_('No results found for: %s') % searchPattern)

    ###################################################
    # links / INFO / favourites
    ###################################################
    def getLinksForVideo(self, cItem):
        # newspaper covers (pictures): the picture itself
        url = cItem.get('url', '')
        if cItem.get('type') != 'picture' or not self.cm.isValidUrl(url):
            return []
        return [{'name': cItem.get('title', '') or 'jpg', 'url': url, 'need_resolve': 0}]

    def getFavouriteData(self, cItem):
        return self.getFavouriteFieldsData(cItem)

    def _ldArticles(self, obj, out):
        if isinstance(obj, list):
            for o in obj:
                self._ldArticles(o, out)
        elif isinstance(obj, dict):
            if 'articleBody' in obj or 'Article' in str(obj.get('@type', '')):
                out.append(obj)
            if '@graph' in obj:
                self._ldArticles(obj['@graph'], out)

    def _ldImages(self, img):
        if isinstance(img, list):
            res = []
            for i in img:
                res.extend(self._ldImages(i))
            return res
        if isinstance(img, dict):
            img = img.get('url') or img.get('contentUrl') or ''
        return [img] if isinstance(img, STRING_TYPES) and img else []

    def _articleRegion(self, data):
        # sapo.pt itself: <div class="detail-content" id="DetailContent"> <h2>..</h2><p>..</p> ... </div><div class="my-16">
        #   ... <div class="detail-content-footer">
        region = self.cm.ph.getDataBeetwenNodes(data, ('<div', '>', 'DetailContent'), ('<div', '>', 'detail-content-footer'), False)[1]
        if region:
            return region, True
        # the partner sites: <article>, else the content div up to the footer, else <main>
        region = self.cm.ph.getDataBeetwenNodes(data, ('<article', '>'), ('</article', '>'), False)[1]
        if region == '':
            for marker in ('entry-content', 'article-body', 'article-content', 'post-content'):
                region = self.cm.ph.getDataBeetwenNodes(data, ('<div', '>', marker), ('<footer', '>'), False)[1]
                if region:
                    break
        if region == '':
            region = self.cm.ph.getDataBeetwenNodes(data, ('<main', '>'), ('</main', '>'), False)[1]
        return region, False

    def getArticleContent(self, cItem):
        printDBG('Sapo.getArticleContent [%s]' % cItem.get('url', ''))
        title = cItem.get('title', '')
        url = cItem.get('url', '')
        text = cItem.get('desc', '').replace('[/br]', '\n')
        otherInfo = {}
        if cItem.get('partner'):
            otherInfo['source'] = cItem['partner']
        if cItem.get('type') == 'picture':
            if cItem.get('cover_date'):
                otherInfo['released'] = cItem['cover_date']
            return [{'title': title, 'text': text, 'images': [{'title': title, 'url': url}], 'other_info': otherInfo}]

        images = []
        base = url
        sts, data = self.getPage(url)
        if sts:
            # sapo.pt/artigo/... redirects to the partner site: JSON-LD first, then the paragraphs of the article
            meta = getattr(self.cm, 'meta', None)
            if isinstance(meta, dict) and meta.get('url'):
                base = meta['url']
            body = ''
            for block in re.findall(r'''<script[^>]+application/ld\+json[^>]*>(.*?)</script>''', data, re.S):
                try:
                    found = []
                    self._ldArticles(json_loads(block.strip()), found)
                except Exception:
                    continue
                for art in found:
                    lines = [self._clean(x) for x in (art.get('articleBody') or '').replace('\\n', '\n').split('\n')]
                    lines = '\n\n'.join([x for x in lines if x])
                    if len(lines) > len(body):
                        body = lines
                    title = self._clean(art.get('headline') or '') or title
                    images.extend(self._ldImages(art.get('image')))
                    author = art.get('author')
                    if isinstance(author, list) and author:
                        author = author[0]
                    if isinstance(author, dict) and author.get('name'):
                        otherInfo['writer'] = self._clean(author['name'])
                    if art.get('datePublished'):
                        otherInfo['released'] = str(art['datePublished'])[:16].replace('T', ' ')
            region, own = self._articleRegion(data)
            if len(body) < 200:
                if own:
                    # the whole text of the sapo.pt article, with its sub-headings
                    paras = [self._clean(x[1]) for x in re.findall(r'<(p|h2|h3|li)(?:\s[^>]*)?>(.*?)</\1>', region, re.S)]
                    paras = '\n\n'.join([x for x in paras if x])
                else:
                    # partner sites: only real paragraphs (no menus, captions, buttons)
                    paras = [self._clean(x) for x in re.findall(r'<p(?:\s[^>]*)?>(.*?)</p>', region or data, re.S)]
                    paras = '\n\n'.join([x for x in paras if len(x) > 40])
                if len(paras) > len(body):
                    body = paras
            if body:
                text = body
            elif not text:
                text = self._clean(self.cm.ph.getSearchGroups(data, r'''property=['"]og:description['"]\s+content=['"]([^'"]*)['"]''')[0])
            og = self.cm.ph.getSearchGroups(data, r'''property=['"]og:image['"]\s+content=['"]([^'"]+)['"]''')[0] or \
                self.cm.ph.getSearchGroups(data, r'''content=['"]([^'"]+)['"]\s+property=['"]og:image['"]''')[0]
            if og:
                images.insert(0, og)
            for src in re.findall(r'''<img[^>]+?(?:data-src|src)=['"]([^'"]+)['"]''', region):
                if not any(x in src for x in NO_PICTURE):
                    images.append(src)
        if cItem.get('icon'):
            images.append(cItem['icon'])

        imgs, seen = [], set()
        for img in images:
            img = self._picture(img, base)
            key = img if 'thumbs.web.sapo.io' in img else img.split('?')[0]
            if img.startswith('http') and key not in seen:
                seen.add(key)
                imgs.append({'title': title, 'url': img})
            if len(imgs) >= 8:
                break
        return [{'title': title, 'text': text, 'images': imgs, 'other_info': otherInfo}]

    ###################################################
    def handleService(self, index, refresh=0, searchPattern='', searchType=''):
        printDBG('Sapo.handleService start')
        CBaseHostClass.handleService(self, index, refresh, searchPattern, searchType)
        if isJumpItem(self.currItem):
            self.currItem = jumpTarget(self, self.currItem)
        name = self.currItem.get('name', '')
        category = self.currItem.get('category', '')
        printDBG('handleService: name[%s], category[%s]' % (name, category))
        self.currList = []

        if name is None:
            self.listsTab(self.MENU, {'name': 'category'})
        elif category == 'list_section':
            self.listSection(self.currItem)
        elif category == 'list_cards':
            self.listCards(self.currItem)
        elif category == 'list_rss':
            self.listRss(self.currItem)
        elif category == 'list_cover_sections':
            self.listCoverSections(self.currItem)
        elif category == 'list_covers':
            self.listCovers(self.currItem)
        elif category == 'list_partners':
            self.listPartners(self.currItem)
        elif category in ('search', 'search_next_page'):
            cItem = dict(self.currItem)
            cItem.update({'search_item': False, 'name': 'category'})
            self.listSearchResult(cItem, searchPattern, searchType)
        elif category == 'search_history':
            self.listsHistory({'name': 'history', 'category': 'search'}, 'desc')
        else:
            printExc()

        CBaseHostClass.endHandleService(self, index, refresh)


class IPTVHost(CHostBase):

    def __init__(self):
        CHostBase.__init__(self, Sapo(), True, [CDisplayListItem.TYPE_ARTICLE])

    def withArticleContent(self, cItem):
        # articles: text + pictures of the article, covers: the cover with its date
        return cItem.get('type', '') in ('article', 'picture')
