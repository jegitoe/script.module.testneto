"""
	Fenomscrapers Module
"""

import gzip
from random import choice, randrange
import re
from sys import version_info
from time import sleep
from testneto.modules import cache
from testneto.modules import dom_parser
from http import cookiejar
from html import unescape
from io import BytesIO
import urllib.request as urllib2
from urllib.parse import quote_plus, urlencode, parse_qs, urlparse, urljoin
from urllib.response import addinfourl
from urllib.error import HTTPError


# Markers that identify a Cloudflare/DDoS-Guard/sucuri interstitial rather than real page content.
# Needed because a blocked site can return a *non-empty* challenge page (HTTP 200), which a bare
# `if not result` would treat as success and so never fall through to FlareSolverr.
_CF_CHALLENGE_MARKERS = ('cf-browser-verification', 'challenge-platform', '__cf_chl', 'cf_chl_opt',
					'Just a moment', 'Checking your browser', 'Enable JavaScript and cookies',
					'Attention Required! | Cloudflare', 'DDoS-Guard', 'ddos-guard', 'sucuri_cloudproxy', 'Blazingfast.io')

def _looks_like_challenge(result):
	try:
		if not result or not isinstance(result, str): return False
		return any(m in result[:8000] for m in _CF_CHALLENGE_MARKERS)
	except: return False

def _unwrap_json_viewer(html):
	# FlareSolverr runs headless Chromium, which renders a raw JSON/XML/text API body inside its JSON
	# viewer: <html><head><meta name="color-scheme" ...></head><body><pre>...real body...</pre>...
	# Providers that fetch an API then jsloads()/parse it would choke on that HTML, so unwrap it back.
	try:
		if html and html.startswith('<html><head><meta name="color-scheme"') and '<pre' in html:
			m = re.search(r'<pre[^>]*>(.*?)</pre>', html, re.DOTALL)
			if m: return unescape(m.group(1))
	except: pass
	return html

_DUMP_RESPONSES = False # DIAGNOSTIC: dump every client.request result to profile/response_dump.txt (set False to disable)
def _debug_dump(url, result):
	if not _DUMP_RESPONSES: return
	try:
		if not result or not isinstance(result, str): return
		from testneto.modules.control import dataPath, joinPath
		with open(joinPath(dataPath, 'response_dump.txt'), 'a', encoding='utf-8') as f:
			f.write('\n\n===== %s (len=%s) =====\n%s' % (url, len(result), result[:250000]))
	except: pass

def request(url, close=True, redirect=True, error=False, proxy=None, post=None, headers=None, mobile=False, XHR=False, limit=None,
					referer=None, cookie=None, compression=True, output='', timeout='30', verifySsl=True, flare=True, ignoreErrors=None, as_bytes=False):
	result = _request_impl(url, close=close, redirect=redirect, error=error, proxy=proxy, post=post, headers=headers, mobile=mobile, XHR=XHR, limit=limit,
					referer=referer, cookie=cookie, compression=compression, output=output, timeout=timeout, verifySsl=verifySsl, flare=flare, ignoreErrors=ignoreErrors, as_bytes=as_bytes)
	if post is None and output == '' and not as_bytes and flare and url and url.startswith('https://') \
			and not any(x in url for x in ('localhost', '127.0.0.1', '.json', '.xml')):
		challenge = _looks_like_challenge(result)
		if not result or challenge:
			from testneto.modules import log_utils
			log_utils.log('FlareSolverr fallback for %s (empty=%s, challenge=%s)' % (url, not result, challenge))
			fs = _flaresolverr_request(url)
			if fs:
				result = fs
				log_utils.log('FlareSolverr returned %s bytes for %s' % (len(fs), url))
	_debug_dump(url, result)
	return result

from threading import Semaphore
_fs_semaphore = Semaphore(2) # concurrent FlareSolverr requests. 1 = serial: slow but a single laptop
# solves each challenge reliably (3 saturated it -> "challenge solve timeout" 500s). Raise for a faster
# multi-core FlareSolverr; keep low for one underpowered box. TODO: expose as a setting.

def _flaresolverr_request(url):
	try:
		from testneto.modules.control import setting
		flaresolverr_url = setting('flaresolverr.url')
		if not flaresolverr_url: return None
		# Tolerate a schemeless address (e.g. "192.168.1.54:8191"). Without http://,
		# urllib treats the host as the URL scheme and fails with "unknown url type".
		flaresolverr_url = flaresolverr_url.strip()
		if not flaresolverr_url.startswith(('http://', 'https://')):
			flaresolverr_url = 'http://' + flaresolverr_url
		# Wait for a serial FlareSolverr slot. With Semaphore(1) and ~6 CF providers in a health run,
		# a 30s wait starved late providers (apibay/glotorrents returned None). 120s lets them queue
		# through; in FenLight the addon's own scrape timeout bounds the wait, so this is harmless there.
		if not _fs_semaphore.acquire(timeout=120): return None
		try:
			from json import dumps as jsdumps, loads as jsloads
			from testneto.modules import log_utils
			endpoint = '%s/v1' % flaresolverr_url.rstrip('/')
			payload = jsdumps({"cmd": "request.get", "url": url, "maxTimeout": 60000}).encode('utf-8')
			# Single attempt on purpose. FlareSolverr failures here are dominated by "challenge solve
			# timeout" (HTTP 500 after 60s) and server-saturation read timeouts — retrying just doubles
			# the wait (2x65s) per doomed request, which is what makes two-pass scrapers (1337x) hang.
			try:
				req = urllib2.Request(endpoint, data=payload, headers={'Content-Type': 'application/json'})
				resp = urllib2.urlopen(req, timeout=65)
				result = jsloads(resp.read())
				if result.get('status') == 'ok':
					return _unwrap_json_viewer(result['solution']['response'])
				log_utils.log('FlareSolverr did not solve %s via %s: %s' % (url, endpoint, result.get('message')))
			except HTTPError as e:
				try: body = e.read()
				except: body = ''
				log_utils.log('FlareSolverr HTTP %s from %s: %s' % (getattr(e, 'code', '?'), endpoint, body))
			except Exception as e:
				# A misconfigured flaresolverr.url (e.g. missing http:// scheme) lands here as URLError;
				# without this log it fails completely silently and looks like "scraping just doesn't work".
				log_utils.log('FlareSolverr request to %s failed: %s' % (endpoint, e))
		finally:
			_fs_semaphore.release()
	except:
		pass
	return None

def _request_impl(url, close=True, redirect=True, error=False, proxy=None, post=None, headers=None, mobile=False, XHR=False, limit=None,
					referer=None, cookie=None, compression=True, output='', timeout='30', verifySsl=True, flare=True, ignoreErrors=None, as_bytes=False):
	try:
		if not url: return None
		if url.startswith('//'): url = 'http:' + url

		if isinstance(post, dict):
			post = bytes(urlencode(post), encoding='utf-8')
		elif isinstance(post, str):
			post = bytes(post, encoding='utf-8')

		handlers = []
		if proxy is not None:
			handlers += [urllib2.ProxyHandler({'http':'%s' % (proxy)}), urllib2.HTTPHandler]
			opener = urllib2.build_opener(*handlers)
			urllib2.install_opener(opener)

		if output == 'cookie' or output == 'extended' or close is not True:
			cookies = cookiejar.LWPCookieJar()
			handlers += [urllib2.HTTPHandler(), urllib2.HTTPSHandler(), urllib2.HTTPCookieProcessor(cookies)]
			opener = urllib2.build_opener(*handlers)
			urllib2.install_opener(opener)

		if not verifySsl and version_info >= (2, 7, 12):
			try:
				import ssl
				ssl_context = ssl._create_unverified_context()
				handlers += [urllib2.HTTPSHandler(context=ssl_context)]
				opener = urllib2.build_opener(*handlers)
				urllib2.install_opener(opener)
			except:
				from testneto.modules import log_utils
				log_utils.error()

		if verifySsl and ((2, 7, 8) < version_info < (2, 7, 12)):
			try:
				import ssl
				try:
					import _ssl
					CERT_NONE = _ssl.CERT_NONE
				except Exception:
					CERT_NONE = ssl.CERT_NONE
				ssl_context = ssl.create_default_context()
				ssl_context.check_hostname = False
				ssl_context.verify_mode = CERT_NONE
				handlers += [urllib2.HTTPSHandler(context=ssl_context)]
				opener = urllib2.build_opener(*handlers)
				urllib2.install_opener(opener)
			except:
				from testneto.modules import log_utils
				log_utils.error()

		try: headers.update(headers)
		except: headers = {}
		if 'User-Agent' in headers: pass
		elif mobile is not True: headers['User-Agent'] = cache.get(randomagent, 12)
		else: headers['User-Agent'] = 'Apple-iPhone/701.341'
		if 'Referer' in headers: pass
		elif referer is not None: headers['Referer'] = referer
		if 'Accept-Language' not in headers:
			headers['Accept-Language'] = 'en-US'
		if 'X-Requested-With' in headers: pass
		elif XHR: headers['X-Requested-With'] = 'XMLHttpRequest'
		if 'Cookie' in headers: pass
		elif cookie: headers['Cookie'] = cookie
		if 'Accept-Encoding' in headers: pass
		elif compression and limit is None: headers['Accept-Encoding'] = 'gzip'

		if redirect is False:
			class NoRedirectHandler(urllib2.HTTPRedirectHandler):
				def http_error_302(self, reqst, fp, code, msg, head):
					infourl = addinfourl(fp, head, reqst.get_full_url())
					infourl.status = code
					infourl.code = code
					return infourl
				http_error_300 = http_error_302
				http_error_301 = http_error_302
				http_error_303 = http_error_302
				http_error_307 = http_error_302
			opener = urllib2.build_opener(NoRedirectHandler())
			urllib2.install_opener(opener)
			try: del headers['Referer']
			except: pass

		req = urllib2.Request(url, data=post)
		_add_request_header(req, headers)
		try:
			response = urllib2.urlopen(req, timeout=int(timeout))
		except HTTPError as error_response:# if HTTPError, using "as response" will be reset after entire Exception code runs and throws error around line 247 as "local variable 'response' referenced before assignment", re-assign it
			response = error_response
			try: ignore = ignoreErrors and (int(response.code) == ignoreErrors or int(response.code) in ignoreErrors)
			except: ignore = False

			if not ignore:
				if response.code in (301, 307, 308, 503, 403): # 403:Forbidden added 3/3/21 for cloudflare, fails on bad User-Agent
					# Blocked (Cloudflare 403/503 etc.) -> return None so the request() wrapper retries this
					# URL through FlareSolverr. Legacy Cloudflare cookie-solver bypass path removed.
					if error is False:
						from testneto.modules import log_utils
						log_utils.error('Request-Error url=(%s)' % url)
					return None
				else:
					if error is False:
						from testneto.modules import log_utils
						log_utils.error('Request-Error url=(%s)' % url)
						return None
					elif error is True and response.code in (401, 404, 405): # no point in continuing after this exception runs with these response.code's
						try: response_headers = dict([(item[0].title(), item[1]) for item in list(response.info().items())]) # behaves differently 18 to 19. 18 I had 3 "Set-Cookie:" it combined all 3 values into 1 key. In 19 only the last keys value was present.
						except:
							from testneto.modules import log_utils
							log_utils.error()
							response_headers = response.headers
						return (str(response), str(response.code), response_headers)

		if output == 'cookie':
			try: result = '; '.join(['%s=%s' % (i.name, i.value) for i in cookies])
			except: pass
			try: result = cf
			except: pass
			if close is True: response.close()
			return result
		elif output == 'geturl':
			result = response.geturl()
			if close is True: response.close()
			return result
		elif output == 'headers':
			result = response.headers
			if close is True: response.close()
			return result
		elif output == 'chunk':
			try: content = int(response.headers['Content-Length'])
			except: content = (2049 * 1024)
			if content < (2048 * 1024): return
			try: result = response.read(16 * 1024)
			except: result = response # testing
			if close is True: response.close()
			return result
		elif output == 'file_size':
			try: content = int(response.headers['Content-Length'])
			except: content = '0'
			if close is True: response.close()
			return content
		if flare != 'cloudflare':
			if limit == '0': result = response.read(224 * 1024)
			elif limit is not None: result = response.read(int(limit) * 1024)
			else: result = response.read(5242880)

		try: encoding = response.headers["Content-Encoding"]
		except: encoding = None

		if encoding == 'gzip': result = gzip.GzipFile(fileobj=BytesIO(result)).read()
		if not as_bytes:
			# result = result.decode('utf-8') # UnicodeDecodeError -> 'utf-8' codec can't decode byte 0xe5
			result = result.decode(encoding='utf-8', errors='ignore')

		if output == 'extended':
			try:
				response_headers = dict([(item[0].title(), item[1]) for item in list(response.info().items())]) # behaves differently 18 to 19. 18 I had 3 "Set-Cookie:" it combined all 3 values into 1 key. In 19 only the last keys value was present.
			except:
				from testneto.modules import log_utils
				log_utils.error()
				response_headers = response.headers
			try: response_code = str(response.code)
			except: response_code = str(response.status_code) # object from CFScrape Requests object.
			try: cookie = '; '.join(['%s=%s' % (i.name, i.value) for i in cookies])
			except: pass
			try: cookie = cf
			except: pass
			if close is True: response.close()
			return (result, response_code, response_headers, headers, cookie)
		else:
			if close is True: response.close()
			return result
	except:
		from testneto.modules import log_utils
		log_utils.error('Request-Error url=(%s)' % url)
		return None

def _basic_request(url, headers=None, post=None, method='GET', timeout='30', limit=None, ret_code=None):
	try:
		try: headers.update(headers)
		except: headers = {}
		req = urllib2.Request(url, data=post, method=method)
		_add_request_header(req, headers)
		response = urllib2.urlopen(req, timeout=int(timeout))
		return _get_result(response, limit, ret_code)
	except:
		from testneto.modules import log_utils
		log_utils.error()

def _add_request_header(_request, headers):
	try:
		if not headers: headers = {}
		scheme = _request.type
		host = _request.host
		referer = headers.get('Referer') if 'Referer' in headers else '%s://%s/' % (scheme, host)
		_request.add_unredirected_header('Host', host)
		_request.add_unredirected_header('Referer', referer)
		for key in headers:
			_request.add_header(key, headers[key])
	except:
		from testneto.modules import log_utils
		log_utils.error()

def _get_result(response, limit=None, ret_code=None):
	try:
		if ret_code: return response.code
		if limit == '0': result = response.read(224 * 1024)
		elif limit: result = response.read(int(limit) * 1024)
		else: result = response.read(5242880)
		try: encoding = response.headers["Content-Encoding"]
		except: encoding = None
		if encoding == 'gzip': result = gzip.GzipFile(fileobj=BytesIO(result)).read()
		return result
	except:
		from testneto.modules import log_utils
		log_utils.error()

def parseDOM(html, name='', attrs=None, ret=False):
	try:
		if attrs:
			attrs = dict((key, re.compile(value + ('$' if value else ''))) for key, value in iter(attrs.items()))
		results = dom_parser.parse_dom(html, name, attrs, ret)
		if ret: results = [result.attrs[ret.lower()] for result in results]
		else: results = [result.content for result in results]
		return results
	except:
		from testneto.modules import log_utils
		log_utils.error()

def replaceHTMLCodes(txt):
	# Some HTML entities are encoded twice. Decode double.
	return _replaceHTMLCodes(_replaceHTMLCodes(txt))

def _replaceHTMLCodes(txt):
	try:
		if not txt: return ''
		txt = re.sub(r"(&#[0-9]+)([^;^0-9]+)", "\\1;\\2", txt) # fix html codes with missing semicolon
		txt = unescape(txt)
		txt = txt.replace("&quot;", "\"")
		txt = txt.replace("&amp;", "&")
		txt = txt.replace("&lt;", "<")
		txt = txt.replace("&gt;", ">")
		txt = txt.replace("&apos;", "'")
		txt = txt.replace("&nbsp;", "")
		txt = txt.replace("&#38;", "&")
		txt = txt.replace("&#8230;", "...")
		txt = txt.replace("&#8217;", "'")
		txt = txt.replace("&#8211;", "-")
		txt = txt.strip()
		return txt
	except:
		from testneto.modules import log_utils
		log_utils.error()
		return txt

def cleanHTML(txt):
	txt = re.sub(r'<.+?>|</.+?>|\n', '', txt)
	return _replaceHTMLCodes(_replaceHTMLCodes(txt))

def randomagent():
	BR_VERS = [
		['%s.0' % i for i in range(95, 100)],
		['97.0.4692.71', '97.0.4692.99', '98.0.4758.82', '98.0.4758.102', '99.0.4844.151', '100.0.4896.75', '100.0.4896.88 ', '101.0.4951.41', '101.0.4951.64', '102.0.5005.63'],
		['11.0']]
	WIN_VERS = ['Windows NT 11.0', 'Windows NT 10.0', 'Windows NT 8.1', 'Windows NT 8.0', 'Windows NT 7.0']
	FEATURES = ['; WOW64', '; Win64; IA64', '; Win64; x64', '']
	RAND_UAS = [
				'Mozilla/5.0 ({win_ver}{feature}; rv:{br_ver}) Gecko/20100101 Firefox/{br_ver}',
				'Mozilla/5.0 ({win_ver}{feature}) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{br_ver} Safari/537.36',
				'Mozilla/5.0 ({win_ver}{feature}; Trident/7.0; rv:{br_ver}) like Gecko'] # (compatible, MSIE) removed, dead browser may no longer be compatible and it fails for glodls with "HTTP Error 403: Forbidden"
	index = randrange(len(RAND_UAS))
	return RAND_UAS[index].format(
		win_ver=choice(WIN_VERS),
		feature=choice(FEATURES),
		br_ver=choice(BR_VERS[index]))

def agent():
	return 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.123 Safari/537.36' # works on glodls
