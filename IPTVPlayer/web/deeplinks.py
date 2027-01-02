# -*- coding: utf-8 -*-

from twisted.internet import reactor
from twisted.web import resource
from twisted.web.server import NOT_DONE_YET
try:
	from urllib.parse import urlencode
except ImportError:
	from urllib import urlencode

from . import webHost
from .webThreads import WebWorker
from .webTools import cleanText, getHostTitle, hostDisplayTitle, htmlEscape, isHostUsableFromWeb, isThreadRunning
from Plugins.Extensions.IPTVplayerPublic.tools.iptvtools import GetHostsList, SortHostsList, getDebugMode
from Plugins.Extensions.IPTVplayerPublic.components.iptvplayerinit import TranslateTXT as _
import sys


class DeepLinkError(Exception):
	pass


def _sameName(left, right):
	return cleanText(left, False).strip().lower() == cleanText(right, False).strip().lower()


def _usableUrl(link):
	url = str(getattr(link, 'url', '') or '').strip()
	if url.startswith('merge://'):
		videoUrl = str(getattr(link.url, 'meta', {}).get('video_url', '') or '').strip()
		if videoUrl:
			url = videoUrl
	if not url.startswith(('http://', 'https://')) or '\r' in url or '\n' in url:
		return ''
	try:
		needsResolve = int(getattr(link, 'urlNeedsResolve', 0) or 0)
	except (TypeError, ValueError):
		needsResolve = 1
	return '' if needsResolve else url


def _openHost(hostName):
	# Debug mode also discards the cached host module so host development does not require a GUI restart.
	if getDebugMode():
		sys.modules.pop('Plugins.Extensions.IPTVplayerPublic.hosts.host%s' % hostName, None)
	webHost._open(hostName)


def _resolveItems(hostName, names):
	_openHost(hostName)
	visited = [hostName]

	for position, name in enumerate(names, 1):
		items = webHost._currentList()
		matches = [index for index, item in enumerate(items) if _sameName(item.name, name)]
		if not matches:
			available = ', '.join('"%s"' % cleanText(item.name) for item in items[:12])
			message = _('Item "%s" was not found (step %d). Current path: %s.') % (name, position, ' > '.join(visited))
			if available:
				message += ' ' + _('Available items: %s.') % available
			raise DeepLinkError(message)
		if len(matches) > 1:
			raise DeepLinkError(_('Item name "%s" is ambiguous (step %d).') % (name, position))
		webHost._selectItem(matches[0])
		visited.append(name)

	view = webHost._view()
	links = list(view.get('links', []))
	if view.get('view') != 'links' or not links:
		raise DeepLinkError(_('Item "%s" did not return a list of media links.') % ' > '.join(visited))

	failures = []
	for index, link in enumerate(links):
		view['links'] = list(links)
		label = cleanText(getattr(link, 'name', '') or ('link %d' % (index + 1)))
		try:
			needsResolve = int(getattr(link, 'urlNeedsResolve', 0) or 0)
		except (TypeError, ValueError):
			needsResolve = 1
		if needsResolve:
			try:
				webHost._resolve(index)
			except Exception as e:
				failures.append('%s: %s' % (label, str(e)))
				continue
		resolved = view.get('links', [])
		for candidate in (resolved if needsResolve else [link]):
			url = _usableUrl(candidate)
			if url:
				return url
		failures.append(_('%s: the host did not return a usable URL') % label)

	message = _('No link for "%s" could be resolved.') % ' > '.join(visited)
	if failures:
		message += ' ' + '; '.join(failures)
	raise DeepLinkError(message)


class DeepLinkResource(resource.Resource):
	isLeaf = True

	def render_GET(self, req):
		hostValues = req.args.get(b'host', [])
		itemValues = req.args.get(b'item', [])
		infoValues = req.args.get(b'info', [])
		info = infoValues[0].decode('ascii', 'ignore').strip().lower() if infoValues else ''
		if info == 'hosts' and not hostValues and not itemValues:
			return self._hosts(req)
		if info == 'items' and hostValues:
			hostName = hostValues[0].decode('utf-8', 'replace').strip()
			names = [value.decode('utf-8', 'replace').strip() for value in itemValues if value.strip()]
			return self._items(req, hostName, names)
		if not hostValues and not itemValues:
			return self._errorPage(req, 400, _('Required parameters: host and at least one item.'), '/iptvplayer/deeplink?info=hosts')
		hostName = hostValues[0].decode('utf-8', 'replace').strip() if hostValues else ''
		names = [value.decode('utf-8', 'replace').strip() for value in itemValues if value.strip()]
		if not hostName or not names:
			link = '/iptvplayer/deeplink?' + urlencode({'info': 'items', 'host': hostName})
			return self._errorPage(req, 400, _('At least one item is required.'), link)
		if isThreadRunning(webHost.WORKER):
			return self._error(req, 409, _('Another host operation is in progress. Try again after it finishes.'))

		result = {}
		req.setHeader(b'Cache-Control', b'no-store')

		def run():
			result['url'] = _resolveItems(hostName, names)

		def done(error, notices):
			reactor.callFromThread(self._answer, req, result.get('url', ''), error)

		WebWorker(webHost.WORKER, run, (), done).start()
		return NOT_DONE_YET

	@staticmethod
	def _hosts(req):
		req.setHeader(b'Content-Type', b'text/html; charset=utf-8')
		req.setHeader(b'Cache-Control', b'no-store')
		hosts = []
		for hostName in SortHostsList(GetHostsList(fromList=False, fromHostFolder=True)):
			if hostName in ('localmedia', 'urllist') or not isHostUsableFromWeb(hostName):
				continue
			title = getHostTitle(hostName)
			if title is not None:
				hosts.append((hostName, hostDisplayTitle(title)))
		rows = ''.join('<li><a href="/iptvplayer/deeplink?%s"><code>%s</code></a> - %s</li>'
						% (htmlEscape(urlencode({'info': 'items', 'host': name})), htmlEscape(name), htmlEscape(title))
						for name, title in hosts)
		template = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>%s</title></head><body>
<h1>%s</h1>
<p>%s</p>
<pre>/iptvplayer/deeplink?host=HOST&amp;item=ITEM_1&amp;item=ITEM_2</pre>
<p>%s</p>
<h2>%s</h2><ul>%s</ul>
</body></html>"""
		data = template % (
			htmlEscape(_('E2iPlayer deeplinks')),
			htmlEscape(_('E2iPlayer deeplinks')),
			htmlEscape(_('Provide the host name and the media path as repeated item parameters.')),
			htmlEscape(_('The endpoint follows items by their displayed names and redirects to the first usable resolved stream URL.')),
			htmlEscape(_('Available hosts')),
			rows,
		)
		return data.encode('utf-8')

	@staticmethod
	def _items(req, hostName, names):
		if not hostName or not isHostUsableFromWeb(hostName):
			return DeepLinkResource._errorPage(
				req, 404, _('Host "%s" is unavailable for web use.') % hostName, '/iptvplayer/deeplink?info=hosts')
		if isThreadRunning(webHost.WORKER):
			return DeepLinkResource._errorPage(
				req, 409, _('Another host operation is in progress. Try again after it finishes.'),
				'/iptvplayer/deeplink?' + urlencode({'info': 'items', 'host': hostName}))
		result = {'items': []}

		def run():
			_openHost(hostName)
			for position, name in enumerate(names, 1):
				items = webHost._currentList()
				matches = [index for index, item in enumerate(items) if _sameName(item.name, name)]
				if not matches:
					raise DeepLinkError(_('Item "%s" was not found (step %d).') % (name, position))
				if len(matches) > 1:
					raise DeepLinkError(_('Item name "%s" is ambiguous (step %d).') % (name, position))
				webHost._selectItem(matches[0])
			if webHost._view().get('view') == 'links':
				result['items'] = []
				result['resolved'] = True
			else:
				result['items'] = [cleanText(item.name) for item in webHost._currentList()]

		def done(error, notices):
			reactor.callFromThread(
				DeepLinkResource._finishItems, req, hostName, names, result['items'], result.get('resolved', False), error)

		WebWorker(webHost.WORKER, run, (), done).start()
		return NOT_DONE_YET

	@staticmethod
	def _finishItems(req, hostName, names, items, resolved, error):
		try:
			if error:
				params = [('info', 'items'), ('host', hostName)] + [('item', value) for value in names]
				retry = '/iptvplayer/deeplink?' + urlencode(params)
				req.write(DeepLinkResource._errorPage(
					req, 422, _('Failed to open host "%s": %s') % (hostName, error), retry))
			else:
				req.setHeader(b'Content-Type', b'text/html; charset=utf-8')
				req.setHeader(b'Cache-Control', b'no-store')
				rows = []
				for name in items:
					params = [('info', 'items'), ('host', hostName)] + [('item', value) for value in names + [name]]
					href = '/iptvplayer/deeplink?' + urlencode(params)
					rows.append('<li><a href="%s"><code>%s</code></a></li>' % (htmlEscape(href), htmlEscape(name)))
				if resolved:
					params = [('host', hostName)] + [('item', value) for value in names]
					deeplink = '/iptvplayer/deeplink?' + urlencode(params)
					host = (req.getHeader(b'host') or b'').decode('latin-1')
					absolute = 'http://%s%s' % (host, deeplink)
					rows.append('<li><a href="%s">%s</a></li><li><label>%s</label>'
								'<input id="deeplink" type="text" readonly style="width:100%%" value="%s">'
								'<button type="button" onclick="var n=document.getElementById(\'deeplink\');'
								'n.select();document.execCommand(\'copy\');">%s</button></li>' % (
									htmlEscape(deeplink),
									htmlEscape(_('Open resolved stream')),
									htmlEscape(_('Deeplink URL')),
									htmlEscape(absolute),
									htmlEscape(_('Copy link')),
								))
				req.write(('<!DOCTYPE html><html><head><meta charset="utf-8"><title>%s</title></head><body>'
							'<h1>%s</h1><ul>%s</ul><p><a href="/iptvplayer/deeplink?info=hosts">%s</a></p>'
							'</body></html>' % (
								htmlEscape(_('Host items')),
								htmlEscape(_('Items for host "%s"') % hostName),
								''.join(rows),
								htmlEscape(_('All hosts')),
							)).encode('utf-8'))
			req.finish()
		except Exception:
			pass

	@staticmethod
	def _errorPage(req, code, message, moreInfo):
		req.setResponseCode(code)
		req.setHeader(b'Content-Type', b'text/html; charset=utf-8')
		req.setHeader(b'Cache-Control', b'no-store')
		return ('<!DOCTYPE html><html><head><meta charset="utf-8"><title>%s</title></head><body>'
				'<h1>%s</h1><p>%s</p><p><a href="%s">%s</a> | '
				'<a href="/iptvplayer/deeplink?info=hosts">%s</a></p>'
				'<pre>/iptvplayer/deeplink?host=HOST&amp;item=ITEM_1&amp;item=ITEM_2</pre>'
				'</body></html>' % (
					htmlEscape(_('E2iPlayer deeplink error')),
					htmlEscape(_('E2iPlayer deeplink error')),
					htmlEscape(message),
					htmlEscape(moreInfo),
					htmlEscape(_('More info')),
					htmlEscape(_('All hosts')),
				)).encode('utf-8')

	@staticmethod
	def _answer(req, url, error):
		try:
			if error:
				req.write(DeepLinkResource._error(req, 422, error))
			else:
				req.setResponseCode(307)
				req.setHeader(b'Location', url.encode('utf-8'))
				req.write(b'')
			req.finish()
		except Exception:
			pass

	@staticmethod
	def _error(req, code, message):
		req.setResponseCode(code)
		req.setHeader(b'Cache-Control', b'no-store')
		req.setHeader(b'Content-Type', b'text/plain; charset=utf-8')
		return message.encode('utf-8')
