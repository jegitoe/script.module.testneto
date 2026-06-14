"""
	Fenomscrapers Project
"""

import re
from urllib.parse import quote_plus, unquote_plus
from testneto.modules import cache
from testneto.modules import client
from testneto.modules import source_utils


class source:
	priority = 8
	pack_capable = False
	hasMovies = True
	hasEpisodes = True
	def __init__(self):
		self.language = ['en']
		self.domains = ['glodls.to', 'gtorrents.site', 'gtdb.to']
		self._base_link = None
		self.search_link = '/search_results.php?search=%s&cat=0&incldead=0&inclexternal=0&lang=0&sort=seeders&order=desc'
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
				if result and 'GloTorrents' in result: return url
			except:
				source_utils.scraper_error('GLOTORRENTS')
		return fallback

	def sources(self, data, hostDict):
		sources = []
		if not data: return sources
		append = sources.append
		try:
			aliases = data['aliases']
			year = data['year']
			if 'tvshowtitle' in data:
				title = data['tvshowtitle'].replace('&', 'and').replace('Special Victims Unit', 'SVU').replace('/', ' ').replace('$', 's')
				episode_title = data['title']
				hdlr = 'S%02dE%02d' % (int(data['season']), int(data['episode']))
			else:
				title = data['title'].replace('&', 'and').replace('/', ' ').replace('$', 's')
				episode_title = None
				hdlr = year

			query = '%s %s' % (re.sub(r'[^A-Za-z0-9\s\.-]+', '', title), hdlr)
			url = '%s%s' % (self.base_link, self.search_link % quote_plus(query))
			# log_utils.log('url = %s' % url)
			results = client.request(url, timeout=7)
			if not results or 'magnet:' not in results: return sources
			results = re.sub(r'[\n\t]', '', results)
			rows = client.parseDOM(results, 'tr')
			if not rows: return sources
			undesirables = source_utils.get_undesirables()
			check_foreign_audio = source_utils.check_foreign_audio()
		except:
			source_utils.scraper_error('GLOTORRENTS')
			return sources

		for row in rows:
			try:
				if 'magnet:' not in row: continue
				try:
					magnet = re.search(r'href\s*=\s*["\'](magnet:[^"\']+)["\']', row, re.I).group(1)
				except: continue

				url = unquote_plus(magnet).replace('&amp;', '&').split('&tr')[0].replace(' ', '.')
				hash = re.search(r'btih:(.*?)&', url, re.I).group(1)

				# Extract name from first bold link or magnet dn parameter
				name_match = re.search(r'<a[^>]*>\s*<b>(.+?)</b>\s*</a>', row, re.I | re.DOTALL)
				if name_match:
					name = re.sub(r'<[^>]+>', '', name_match.group(1))
					name = source_utils.clean_name(name.strip())
				else:
					try: name = source_utils.clean_name(url.split('&dn=')[1])
					except: continue

				if not source_utils.check_title(title, aliases, name, hdlr, year): continue
				name_info = source_utils.info_from_name(name, title, year, hdlr, episode_title)
				if source_utils.remove_lang(name_info, check_foreign_audio): continue
				if undesirables and source_utils.remove_undesirables(name_info, undesirables): continue

				if not episode_title:
					ep_strings = [r'[.-]s\d{2}e\d{2}([.-]?)', r'[.-]s\d{2}([.-]?)', r'[.-]season[.-]?\d{1,2}[.-]?']
					name_lower = name.lower()
					if any(re.search(item, name_lower) for item in ep_strings): continue

				# Seeders is in column 4 (after category, toggle, name+links, size)
				try:
					columns = re.findall(r'<td[^>]*>(.+?)</td>', row, re.DOTALL)
					seeders = int(re.search(r'(\d[\d,]*)', columns[4]).group(1).replace(',', ''))
					if self.min_seeders > seeders: continue
				except: seeders = 0

				quality, info = source_utils.get_release_quality(name_info, url)
				try:
					size = re.search(r'((?:\d+\,\d+\.\d+|\d+\.\d+|\d+\,\d+|\d+)\s*(?:GB|GiB|Gb|MB|MiB|Mb))', row).group(0)
					dsize, isize = source_utils._size(size)
					info.insert(0, isize)
				except: dsize = 0
				info = ' | '.join(info)

				append({'provider': 'glotorrents', 'source': 'torrent', 'seeders': seeders, 'hash': hash, 'name': name, 'name_info': name_info,
								'quality': quality, 'language': 'en', 'url': url, 'info': info, 'direct': False, 'debridonly': True, 'size': dsize})
			except:
				source_utils.scraper_error('GLOTORRENTS')
		return sources
