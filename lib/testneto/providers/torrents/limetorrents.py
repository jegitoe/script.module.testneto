"""
	Fenomscrapers Project
"""

import re
from urllib.parse import quote, quote_plus, unquote_plus
from testneto.modules import cache
from testneto.modules import client
from testneto.modules import source_utils
from testneto.modules import workers


class source:
	priority = 7
	pack_capable = False
	hasMovies = True
	hasEpisodes = True
	def __init__(self):
		self.language = ['en']
		self.domains = ['limetorrents.fun', 'limetorrents.lol', 'limetorrents.asia',
								'limetorrents.zone', 'limetorrents.info', 'limetorrents.co']
		self._base_link = None
		self.search_link = '/search/all/%s/seeds/1/'
		self.min_seeders = 1

	@property
	def base_link(self):
		if not self._base_link:
			self._base_link = cache.get(self.__get_base_url, 120, 'https://www.%s' % self.domains[0])
		return self._base_link

	def __get_base_url(self, fallback):
		for domain in self.domains:
			try:
				url = 'https://www.%s' % domain
				result = client.request(url, limit=1, timeout=5)
				if result and 'LimeTorrents' in result: return url
			except:
				source_utils.scraper_error('LIMETORRENTS')
		return fallback

	def sources(self, data, hostDict):
		self.sources = []
		if not data: return self.sources
		self.sources_append = self.sources.append
		self.items = []
		self.items_append = self.items.append
		try:
			self.aliases = data['aliases']
			self.year = data['year']
			if 'tvshowtitle' in data:
				self.title = data['tvshowtitle'].replace('&', 'and').replace('Special Victims Unit', 'SVU').replace('/', ' ').replace('$', 's')
				self.episode_title = data['title']
				self.hdlr = 'S%02dE%02d' % (int(data['season']), int(data['episode']))
			else:
				self.title = data['title'].replace('&', 'and').replace('/', ' ').replace('$', 's')
				self.episode_title = None
				self.hdlr = self.year
			self.undesirables = source_utils.get_undesirables()
			self.check_foreign_audio = source_utils.check_foreign_audio()

			query = '%s %s' % (re.sub(r'[^A-Za-z0-9\s\.-]+', '', self.title), self.hdlr)
			url = '%s%s' % (self.base_link, self.search_link % quote_plus(query))
			# log_utils.log('url = %s' % url)

			results = client.request(url, timeout=7)
			if not results: return self.sources
			rows = client.parseDOM(results, 'tr')
			if not rows: return self.sources

			for row in rows:
				try:
					if 'class="coll-1' not in row and '/torrent/' not in row: continue
					columns = re.findall(r'<td.*?>(.+?)</td>', row, re.DOTALL)
					if len(columns) < 4: continue

					link_match = re.search(r'href\s*=\s*["\'](/[^"\']*?-t\d+\.html)["\']', row, re.I)
					if not link_match:
						link_match = re.search(r'href\s*=\s*["\'](/[^"\']*torrent[^"\']*)["\']', row, re.I)
					if not link_match: continue

					# the listing href can carry literal spaces / non-ASCII (e.g. Japanese titles); urllib
					# rejects those as InvalidURL ("can't contain control characters"), so percent-quote the path
					link = '%s%s' % (self.base_link, quote(link_match.group(1), safe="/:@-._~!$&'()*+,;=%[]"))
					name_match = re.findall(r'<a[^>]*>([^<]+)</a>', row, re.I)
					name = ''
					for n in name_match:
						n = n.strip()
						if n and len(n) > len(name) and 'limetorrents' not in n.lower():
							name = n
					if not name: continue
					name = source_utils.clean_name(name)

					if not source_utils.check_title(self.title, self.aliases, name, self.hdlr, self.year): continue
					name_info = source_utils.info_from_name(name, self.title, self.year, self.hdlr, self.episode_title)
					if source_utils.remove_lang(name_info, self.check_foreign_audio): continue
					if self.undesirables and source_utils.remove_undesirables(name_info, self.undesirables): continue

					if not self.episode_title:
						ep_strings = [r'[.-]s\d{2}e\d{2}([.-]?)', r'[.-]s\d{2}([.-]?)', r'[.-]season[.-]?\d{1,2}[.-]?']
						name_lower = name.lower()
						if any(re.search(item, name_lower) for item in ep_strings): continue

					try:
						seeders = int(re.search(r'(\d[\d,]*)', columns[-2]).group(1).replace(',', ''))
						if self.min_seeders > seeders: continue
					except: seeders = 0

					try:
						dsize, isize = source_utils._size(re.search(r'([\d.,]+\s*(?:GB|MB|KB))', row, re.I).group(1))
					except: isize = '0' ; dsize = 0
					self.items_append((name, name_info, link, isize, dsize, seeders))
				except:
					source_utils.scraper_error('LIMETORRENTS')

			self.items = source_utils.cap_detail_items(self.items, seeder_index=5) # cap two-pass FlareSolverr fan-out
			threads = []
			append = threads.append
			for i in self.items:
				append(workers.Thread(self.get_sources, i))
			[i.start() for i in threads]
			[i.join() for i in threads]
			return self.sources
		except:
			source_utils.scraper_error('LIMETORRENTS')
			return self.sources

	def get_sources(self, item):
		try:
			quality, info = source_utils.get_release_quality(item[1], item[2])
			if item[3] != '0': info.insert(0, item[3])
			info = ' | '.join(info)
			data = client.request(item[2], timeout=7)
			if not data or 'magnet:' not in data: return
			url = re.search(r'href\s*=\s*["\'](magnet:.+?)["\']', data, re.I).group(1)
			url = unquote_plus(url).replace('&amp;', '&').split('&tr')[0].replace(' ', '.')
			hash = re.search(r'btih:(.*?)&', url, re.I).group(1)
			self.sources_append({'provider': 'limetorrents', 'source': 'torrent', 'seeders': item[5], 'hash': hash, 'name': item[0], 'name_info': item[1],
												'quality': quality, 'language': 'en', 'url': url, 'info': info, 'direct': False, 'debridonly': True, 'size': item[4]})
		except:
			source_utils.scraper_error('LIMETORRENTS')
