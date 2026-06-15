# created by Venom for Fenomscrapers
"""
	Fenomscrapers Project
"""

import re
from urllib.parse import quote_plus, unquote_plus
from testneto.modules import client
from testneto.modules import source_utils
from testneto.modules import workers
SERVER_ERROR = ('something went wrong', 'Connection timed out', '521: Web server is down', '503 Service Unavailable')


class source:
	priority = 4
	pack_capable = True
	hasMovies = True
	hasEpisodes = True
	def __init__(self):
		self.language = ['en']
		self.base_link = "https://torrentz2.nz"
		self.search_link = '/search?q=%s'
		self.min_seeders = 0

	# torrentz2.nz was redesigned: the search listing is a set of <dl> rows that carry the title,
	# size and seeders but NO magnet — the magnet now lives on each /torrent/<id> detail page.
	# So this is a two-pass scraper: filter on the listing title first (cheap), then fetch the
	# detail page only for the survivors and pull the magnet there. torrentz2.nz is not Cloudflare
	# gated, so the detail fetches are fast direct requests (no FlareSolverr fan-out concern).
	def _detail_magnet(self, detail_html):
		try:
			m = re.search(r'href\s*=\s*["\'](magnet:\?xt[^"\']+)["\']', detail_html, re.I)
			if not m: return None, None
			url = unquote_plus(m.group(1)).replace('&amp;', '&').replace('&#x3D;', '=').replace('&#x3d;', '=')
			url = re.sub(r'(&tr=.+)&dn=', '&dn=', url).replace(' ', '.')
			hash = re.search(r'btih:(.*?)&', url, re.I).group(1)
			return url, hash
		except: return None, None

	def _listing_items(self, rows):
		# Returns [(detail_path, name, size, seeders), ...] extracted from the <dl> listing rows.
		items = []
		for row in rows:
			try:
				link = re.search(r'href\s*=\s*["\'](/torrent/[0-9a-zA-Z]+)["\']', row, re.I)
				if not link: continue
				detail_path = link.group(1)
				_n = re.search(r'<a[^>]+href\s*=\s*["\']/torrent/[^"\']+["\'][^>]*>(.*?)</a>', row, re.DOTALL | re.I)
				if not _n: continue
				name = source_utils.clean_name(re.sub(r'<.*?>', '', _n.group(1)).strip())
				try: size = re.search(r'<span class="s">\s*(.*?)\s*</span>', row, re.DOTALL | re.I).group(1)
				except: size = None
				try: seeders = int(re.search(r'<span class="u">\s*(.*?)\s*</span>', row, re.DOTALL | re.I).group(1).replace(',', ''))
				except: seeders = 0
				items.append((detail_path, name, size, seeders))
			except: pass
		return items

	def sources(self, data, hostDict):
		sources = []
		if not data: return sources
		self.sources_append = sources.append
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

			query = '%s %s' % (re.sub(r'[^A-Za-z0-9\s\.-]+', '', self.title), self.hdlr)
			url = '%s%s' % (self.base_link, self.search_link % quote_plus(query))
			# log_utils.log('url = %s' % url)

			results = client.request(url, timeout=10)
			if not results or any(value in results for value in SERVER_ERROR): return sources
			rows = client.parseDOM(results, 'dl')
			self.undesirables = source_utils.get_undesirables()
			self.check_foreign_audio = source_utils.check_foreign_audio()
		except:
			source_utils.scraper_error('TORRENTZ2')
			return sources

		# PASS 1 — filter on the listing title before paying for any detail fetch
		detail_items = []
		for detail_path, name, size, seeders in self._listing_items(rows):
			try:
				if not source_utils.check_title(self.title, self.aliases, name, self.hdlr, self.year): continue
				name_info = source_utils.info_from_name(name, self.title, self.year, self.hdlr, self.episode_title)
				if source_utils.remove_lang(name_info, self.check_foreign_audio): continue
				if self.undesirables and source_utils.remove_undesirables(name_info, self.undesirables): continue

				if not self.episode_title: #filter for eps returned in movie query (rare but movie and show exists for Run in 2020)
					ep_strings = [r'[.-]s\d{2}e\d{2}([.-]?)', r'[.-]s\d{2}([.-]?)', r'[.-]season[.-]?\d{1,2}[.-]?']
					name_lower = name.lower()
					if any(re.search(item, name_lower) for item in ep_strings): continue

				if self.min_seeders > seeders: continue
				detail_items.append((detail_path, name, name_info, size, seeders))
			except:
				source_utils.scraper_error('TORRENTZ2')

		# PASS 2 — fetch the detail page (capped, threaded) for the magnet
		detail_items = source_utils.cap_detail_items(detail_items, seeder_index=4)
		threads = [workers.Thread(self._get_source, item) for item in detail_items]
		[i.start() for i in threads]
		[i.join() for i in threads]
		return sources

	def _get_source(self, item):
		detail_path, name, name_info, size, seeders = item
		try:
			detail = client.request('%s%s' % (self.base_link, detail_path), timeout=10)
			if not detail: return
			url, hash = self._detail_magnet(detail)
			if not url or not hash: return

			quality, info = source_utils.get_release_quality(name_info, url)
			try:
				dsize, isize = source_utils._size(size)
				info.insert(0, isize)
			except: dsize = 0
			info = ' | '.join(info)

			self.sources_append({'provider': 'torrentz2', 'source': 'torrent', 'seeders': seeders, 'hash': hash, 'name': name, 'name_info': name_info,
								'quality': quality, 'language': 'en', 'url': url, 'info': info, 'direct': False, 'debridonly': True, 'size': dsize})
		except:
			source_utils.scraper_error('TORRENTZ2')

	def sources_packs(self, data, hostDict, search_series=False, total_seasons=None, bypass_filter=False):
		self.sources = []
		if not data: return self.sources
		self.sources_append = self.sources.append
		try:
			self.search_series = search_series
			self.total_seasons = total_seasons
			self.bypass_filter = bypass_filter

			self.title = data['tvshowtitle'].replace('&', 'and').replace('Special Victims Unit', 'SVU').replace('/', ' ').replace('$', 's')
			self.aliases = data['aliases']
			self.imdb = data['imdb']
			self.year = data['year']
			self.season_x = data['season']
			self.season_xx = self.season_x.zfill(2)
			self.undesirables = source_utils.get_undesirables()
			self.check_foreign_audio = source_utils.check_foreign_audio()

			query = re.sub(r'[^A-Za-z0-9\s\.-]+', '', self.title)
			if search_series:
				queries = [
						self.search_link % quote_plus(query + ' Season'),
						self.search_link % quote_plus(query + ' Complete')]
			else:
				queries = [
						self.search_link % quote_plus(query + ' S%s' % self.season_xx),
						self.search_link % quote_plus(query + ' Season %s' % self.season_x)]
			threads = []
			append = threads.append
			for url in queries:
				link = '%s%s' % (self.base_link, url)
				append(workers.Thread(self.get_sources_packs, link))
			[i.start() for i in threads]
			[i.join() for i in threads]
			return self.sources
		except:
			source_utils.scraper_error('TORRENTZ2')
			return self.sources

	def get_sources_packs(self, link):
		try:
			results = client.request(link, timeout=10)
			if not results or any(value in results for value in SERVER_ERROR): return
			rows = client.parseDOM(results, 'dl')
		except:
			source_utils.scraper_error('TORRENTZ2')
			return

		# PASS 1 — filter packs on the listing title before any detail fetch
		detail_items = []
		for detail_path, name, size, seeders in self._listing_items(rows):
			try:
				episode_start, episode_end = 0, 0
				if not self.search_series:
					if not self.bypass_filter:
						valid, episode_start, episode_end = source_utils.filter_season_pack(self.title, self.aliases, self.year, self.season_x, name)
						if not valid: continue
					package = 'season'
				elif self.search_series:
					if not self.bypass_filter:
						valid, last_season = source_utils.filter_show_pack(self.title, self.aliases, self.imdb, self.year, self.season_x, name, self.total_seasons)
						if not valid: continue
					else: last_season = self.total_seasons
					package = 'show'

				name_info = source_utils.info_from_name(name, self.title, self.year, season=self.season_x, pack=package)
				if source_utils.remove_lang(name_info, self.check_foreign_audio): continue
				if self.undesirables and source_utils.remove_undesirables(name_info, self.undesirables): continue
				if self.min_seeders > seeders: continue

				meta = {'name': name, 'name_info': name_info, 'size': size, 'seeders': seeders, 'package': package, 'episode_start': episode_start, 'episode_end': episode_end}
				if self.search_series: meta['last_season'] = last_season
				detail_items.append((detail_path, meta))
			except:
				source_utils.scraper_error('TORRENTZ2')

		detail_items = source_utils.cap_detail_items(detail_items)
		threads = [workers.Thread(self._get_source_packs, item) for item in detail_items]
		[i.start() for i in threads]
		[i.join() for i in threads]

	def _get_source_packs(self, item):
		detail_path, meta = item
		try:
			detail = client.request('%s%s' % (self.base_link, detail_path), timeout=10)
			if not detail: return
			url, hash = self._detail_magnet(detail)
			if not url or not hash: return

			quality, info = source_utils.get_release_quality(meta['name_info'], url)
			try:
				dsize, isize = source_utils._size(meta['size'])
				info.insert(0, isize)
			except: dsize = 0
			info = ' | '.join(info)

			result = {'provider': 'torrentz2', 'source': 'torrent', 'seeders': meta['seeders'], 'hash': hash, 'name': meta['name'], 'name_info': meta['name_info'], 'quality': quality,
						'language': 'en', 'url': url, 'info': info, 'direct': False, 'debridonly': True, 'size': dsize, 'package': meta['package']}
			if self.search_series: result.update({'last_season': meta['last_season']})
			elif meta['episode_start']: result.update({'episode_start': meta['episode_start'], 'episode_end': meta['episode_end']}) # for partial season packs
			self.sources_append(result)
		except:
			source_utils.scraper_error('TORRENTZ2')
