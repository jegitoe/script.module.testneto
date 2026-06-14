"""
	Fenomscrapers Project
"""

import re
from urllib.parse import quote_plus, unquote_plus
from testneto.modules import cache
from testneto.modules import client
from testneto.modules import source_utils


class source:
	priority = 5
	pack_capable = False
	hasMovies = True
	hasEpisodes = True
	def __init__(self):
		self.language = ['en']
		self.domains = ['anidex.info', 'anidex.moe']
		self._base_link = None
		self.search_link = '/?q=%s&s=seeders&o=desc'
		self.min_seeders = 1

	@property
	def base_link(self):
		if not self._base_link:
			self._base_link = cache.get(self.__get_base_url, 120, 'https://%s' % self.domains[0])
		return self._base_link

	def __get_base_url(self, fallback):
		for domain in self.domains:
			try:
				url = 'https://%s' % domain
				result = client.request(url, limit=1, timeout=5)
				if result and 'AniDex' in result: return url
			except:
				source_utils.scraper_error('ANIDEX')
		return fallback

	def sources(self, data, hostDict):
		sources = []
		if not data: return sources
		append = sources.append
		try:
			title = data['tvshowtitle'] if 'tvshowtitle' in data else data['title']
			title = title.replace('&', 'and').replace('Special Victims Unit', 'SVU').replace('/', ' ').replace('$', 's')
			aliases = data['aliases']
			year = data['year']
			hdlr = 'S%02dE%02d' % (int(data['season']), int(data['episode'])) if 'tvshowtitle' in data else year
			hdlr2 = 'S%d - %d' % (int(data['season']), int(data['episode'])) if 'tvshowtitle' in data else year

			query = '%s %s' % (re.sub(r'[^A-Za-z0-9\s\.-]+', '', title), hdlr)
			urls = []
			url = '%s%s' % (self.base_link, self.search_link % quote_plus(query))
			urls.append(url)
			query2 = '%s %s' % (re.sub(r'[^A-Za-z0-9\s\.-]+', '', title), hdlr2)
			url2 = '%s%s' % (self.base_link, self.search_link % quote_plus(query2))
			urls.append(url2)
			# log_utils.log('urls = %s' % urls)
			undesirables = source_utils.get_undesirables()
			check_foreign_audio = source_utils.check_foreign_audio()
		except:
			source_utils.scraper_error('ANIDEX')
			return sources

		for url in urls:
			try:
				results = client.request(url, timeout=7)
				if not results or 'magnet:' not in results: continue
				results = re.sub(r'[\n\t]', '', results)
				tbody = client.parseDOM(results, 'tbody')
				if not tbody: continue
				rows = client.parseDOM(tbody[0], 'tr')

				for row in rows:
					try:
						if 'magnet:' not in row: continue
						magnet = re.search(r'href\s*=\s*["\'](magnet:[^"\']+)["\']', row, re.I).group(1)
						url = unquote_plus(client.replaceHTMLCodes(magnet)).split('&tr')[0].replace(' ', '.')
						url = source_utils.strip_non_ascii_and_unprintable(url)
						hash = re.search(r'btih:(.*?)(?:&|$)', url, re.I).group(1)
						if len(hash) != 40:
							hash = source_utils.base32_to_hex(hash, 'ANIDEX')
							url = re.sub(re.search(r'btih:(.*?)(?:&|$)', url).group(1), hash, url)

						# Name from link text or magnet dn
						name_match = re.findall(r'<a[^>]*>([^<]+)</a>', row)
						name = ''
						for n in name_match:
							n = n.strip()
							if n and len(n) > len(name) and 'magnet' not in n.lower() and 'torrent' not in n.lower():
								name = n
						if not name:
							try: name = url.split('&dn=')[1]
							except: continue
						name = source_utils.clean_name(name)

						if hdlr not in name and hdlr2 not in name: continue
						if source_utils.remove_lang(name, check_foreign_audio): continue

						try:
							columns = re.findall(r'<td[^>]*>(.+?)</td>', row, re.DOTALL)
							seeders = int(re.search(r'(\d+)', columns[-3]).group(1))
							if self.min_seeders > seeders: continue
						except: seeders = 0

						quality, info = source_utils.get_release_quality(name, url)
						try:
							size = re.search(r'((?:\d+\,\d+\.\d+|\d+\.\d+|\d+\,\d+|\d+)\s*(?:GB|GiB|Gb|MB|MiB|Mb))', row).group(0)
							dsize, isize = source_utils._size(size)
							info.insert(0, isize)
						except: dsize = 0
						info = ' | '.join(info)

						append({'provider': 'anidex', 'source': 'torrent', 'seeders': seeders, 'hash': hash, 'name': name, 'quality': quality,
										'language': 'en', 'url': url, 'info': info, 'direct': False, 'debridonly': True, 'size': dsize})
					except:
						source_utils.scraper_error('ANIDEX')
			except:
				source_utils.scraper_error('ANIDEX')
		return sources
