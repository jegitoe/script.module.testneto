"""
	Fenomscrapers Project
"""

import re
from urllib.parse import quote_plus, unquote_plus
from testneto.modules import client
from testneto.modules import source_utils


class source:
	priority = 5
	pack_capable = False
	hasMovies = True
	hasEpisodes = True
	def __init__(self):
		self.language = ['en']
		self.base_link = "https://www.tokyotosho.info"
		self.search_link = '/search.php?terms=%s&type=1&size_min=&size_max=&username='
		self.min_seeders = 0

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
			source_utils.scraper_error('TOKYOTOSHO')
			return sources

		for url in urls:
			try:
				results = client.request(url, timeout=7)
				if not results or 'magnet:' not in results: continue

				# TokyoTosho uses two tr rows per result:
				# Row 1: td(category, rowspan=2) | td.desc-top(magnet + name links) | td.web(details)
				# Row 2: td.desc-bot(size/date text) | td.stats(S: N L: N)
				desc_tops = client.parseDOM(results, 'td', attrs={'class': 'desc-top'})
				desc_bots = client.parseDOM(results, 'td', attrs={'class': 'desc-bot'})
				stats_cells = client.parseDOM(results, 'td', attrs={'class': 'stats'})

				for i in range(min(len(desc_tops), len(desc_bots), len(stats_cells))):
					try:
						top = desc_tops[i]
						bot = desc_bots[i]
						stat = stats_cells[i]

						# Extract magnet link from desc-top
						magnet_match = re.search(r'href\s*=\s*["\'](magnet:[^"\']+)["\']', top, re.I)
						if not magnet_match: continue
						magnet = client.replaceHTMLCodes(magnet_match.group(1))

						url = unquote_plus(magnet).split('&tr')[0].replace(' ', '.')
						hash = re.search(r'btih:(.*?)(?:&|$)', url, re.I).group(1)
						if len(hash) != 40: # TokyoTosho often uses base32 encoded hashes
							hash = source_utils.base32_to_hex(hash, 'TOKYOTOSHO')
							url = re.sub(re.search(r'btih:(.*?)(?:&|$)', url).group(1), hash, url)

						# Extract name from second <a> tag in desc-top (first is the magnet icon link)
						name_links = re.findall(r'<a[^>]*>(.+?)</a>', top, re.DOTALL)
						if len(name_links) < 2: continue
						name = name_links[1]
						name = re.sub(r'<span[^>]*>\s*</span>', '', name) # remove spacer spans
						name = re.sub(r'<[^>]+>', '', name) # strip remaining HTML
						name = source_utils.clean_name(name.strip())

						if hdlr not in name and hdlr2 not in name: continue
						if source_utils.remove_lang(name, check_foreign_audio): continue

						# Extract seeders from stats cell: "S: <span...>N</span>"
						try:
							seeders = int(re.search(r'S:\s*(?:<[^>]*>)?(\d+)', stat, re.I).group(1))
							if self.min_seeders > seeders: continue
						except: seeders = 0

						quality, info = source_utils.get_release_quality(name, url)
						# Extract size from desc-bot: "Size: 1.83GB" or "Size: 350MB"
						try:
							size = re.search(r'Size:\s*([\d.,]+\s*(?:GB|GiB|MB|MiB|KB))', bot, re.I).group(1)
							dsize, isize = source_utils._size(size)
							info.insert(0, isize)
						except: dsize = 0
						info = ' | '.join(info)

						append({'provider': 'tokyotosho', 'source': 'torrent', 'seeders': seeders, 'hash': hash, 'name': name, 'quality': quality,
										'language': 'en', 'url': url, 'info': info, 'direct': False, 'debridonly': True, 'size': dsize})
					except:
						source_utils.scraper_error('TOKYOTOSHO')
			except:
				source_utils.scraper_error('TOKYOTOSHO')
		return sources
