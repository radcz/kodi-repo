# -*- coding: utf-8 -*-
"""VikiPorn, 3Movs, PornGo, AnySex, WhoresHub, Xozilla a TNAFlix - weby se stránkami /2/, /3/ ... a přímým MP4."""
import re
from urllib.parse import quote, quote_plus, urlsplit

from resources.lib import common
from resources.lib.sites.kvs import KVSSite


class PagedSite(KVSSite):
    """Společný parser: výpis, stránkování podle čísla v adrese, streamy z video_url i <source>."""
    LESBIAN_MENU = [('Lesbičky', '/categories/lesbian/')]
    MENU = [('Nejnovější', '/latest-updates/'), ('Nejsledovanější', '/most-popular/'),
            ('Nejlépe hodnocené', '/top-rated/')]
    CAT_BLOCK_RE = r'<a[^>]+href="([^"]*/categories/[^"/?]+/)"[^>]*>(.*?)</a>'
    CATS_WITH_THUMB_ONLY = True  # odkazy bez obrázku jsou jen menu / štítky
    HAS_DURATION = True
    TRUST_QUALITY = True

    def _next_url(self, url, page):
        parts = urlsplit(self.absolute(url))
        if 'function=get_block' not in parts.query:
            m = re.search(r'/(\d+)/?$', parts.path)
            path, cur = (parts.path[:m.start()], int(m.group(1))) if m else (parts.path.rstrip('/'), 1)
            for href in re.findall(r'href="([^"#]+)"', page):
                full = urlsplit(self.absolute(href))
                if full.netloc == parts.netloc and re.fullmatch(re.escape(path) + r'(?:/[a-z\-]+)?/%d/?' % (cur + 1),
                                                               full.path):
                    return self.absolute(href)
        return super()._next_url(url, page)

    def get_videos(self, url):
        page = re.sub(r'\ssrc="data:[^"]*"', '', self.fetch(url))
        starts, seen = [], set()
        for m in re.finditer(self.VIDEO_RE, page):
            vurl = self.absolute(m.group(1))
            if vurl not in seen:
                seen.add(vurl)
                starts.append((m.start(), vurl))
        videos = []
        for i, (pos, vurl) in enumerate(starts):
            end = starts[i + 1][0] if i + 1 < len(starts) else len(page)
            block = page[pos:min(end, pos + 6000)]
            thumb = re.search(r'(?:data-original|data-src|src|content)="((?:https?:)?//[^"]+\.(?:jpg|jpeg|webp|png)[^"]*)"',
                              block)
            if not thumb:
                continue  # textový odkaz, ne video ve výpisu
            videos.append({
                'url': vurl,
                'title': common.pick_title(block) or vurl.rstrip('/').rsplit('/', 1)[-1].replace('-', ' '),
                'thumb': self.absolute(thumb.group(1)).replace(' ', '%20'),
                'duration': self._duration(block) if self.HAS_DURATION else 0,
                'quality': self._quality(block) if self.TRUST_QUALITY else '',
            })
        return videos, self._next_url(url, page), 0

    @staticmethod
    def _duration(block):
        m = re.search(r'content="PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?"', block)
        if m:
            h, mi, s = (int(x or 0) for x in m.groups())
            return h * 3600 + mi * 60 + s
        m = re.search(r'class="[^"]*(?:duration|time)[^"]*"[^>]*>\s*([\d:]{4,8})\s*<', block)
        return common.duration_seconds(m.group(1)) if m else 0

    @staticmethod
    def _quality(block):
        m = re.search(r'>\s*(\d{3,4}p|4k|HD)\s*<', re.sub(r'<!--.*?-->', '', block, flags=re.S), re.I)
        return m.group(1) if m else ''

    def get_categories(self, url):
        page = re.sub(r'\ssrc="data:[^"]*"', '', self.fetch(url))
        cats = {}
        for href, body in re.findall(self.CAT_BLOCK_RE, page, re.S):
            u = self.absolute(href)
            img = re.search(r'(?:data-original|data-src|src)="([^"]+\.(?:jpg|jpeg|webp|png)[^"]*)"', body)
            if u in cats or (self.CATS_WITH_THUMB_ONLY and not img):
                continue
            slug = u.rstrip('/').rsplit('/', 1)[-1]
            cats[u] = {'url': u, 'title': self._cat_title(slug), 'count': '',
                       'thumb': self.absolute(img.group(1)).replace(' ', '%20') if img else ''}
        return sorted(cats.values(), key=lambda c: c['title'].lower())

    @staticmethod
    def _cat_title(slug):
        return slug.replace('-', ' ').title()

    def get_streams(self, url):
        page = self.fetch(url)
        headers = self.play_headers(url)
        streams = []
        for key, num in re.findall(r"\b(video_(?:alt_)?url(\d?))\s*:\s*'http", page):
            src = re.search(r"\b%s\s*:\s*'([^']+)'" % key, page).group(1)
            lab = re.search(r"\b%s_text\s*:\s*'([^']*)'" % key, page)
            streams.append({'height': self._height(lab.group(1) if lab else '', src), 'url': src, 'type': 'mp4',
                            'headers': headers})
        for attrs in re.findall(r'<source\b([^>]+)>', page):
            src = re.search(r'\bsrc=["\']([^"\']+)["\']', attrs)
            if not src or '.mp4' not in src.group(1):
                continue
            lab = re.search(r'\b(?:title|size|label)=["\']([^"\']+)["\']', attrs)
            src = self.absolute(src.group(1))
            streams.append({'height': self._height(lab.group(1) if lab else '', src), 'url': src, 'type': 'mp4',
                            'headers': headers})
        info = {}
        t = re.search(r'<meta property="og:title" content="([^"]+)"', page) or re.search(r'<title>([^<]+)</title>', page)
        if t:
            info['title'] = common.clean(t.group(1))
        th = re.search(r'<meta property="og:image" content="([^"]+)"', page) or \
            re.search(r"\bposter=[\"']([^\"']+)[\"']", page)
        if th:
            info['thumb'] = self.absolute(th.group(1))
        return common.sort_streams(streams), info

    @staticmethod
    def _height(label, src):
        h = common.height_of(label)
        if not h:
            m = re.search(r'[_\-](\d{3,4})[pm]?\.mp4', src)
            h = int(m.group(1)) if m else 480
        return h


class VikiPorn(PagedSite):
    ID = 'vikiporn'
    NAME = 'VikiPorn'
    BASE_URL = 'https://www.vikiporn.com/'
    # štítek 720p ve výpisu je i u videí v 1080p, skutečné rozlišení se bere z detailu
    TRUST_QUALITY = False
    VIDEO_RE = r'href="(https://www\.vikiporn\.com/videos/\d+/[^"]+)"'
    MENU = [('Nejnovější', '/latest-updates/')]

    def search_url(self, query):
        return self.absolute('/search/?q=' + quote_plus(query))


class ThreeMovs(PagedSite):
    ID = '3movs'
    NAME = '3Movs'
    BASE_URL = 'https://www.3movs.com/'
    VIDEO_RE = r'href="(https://www\.3movs\.com/videos/\d+/[^"]+)"'
    MENU = [('Nejnovější', '/latest-updates/')]

    def _next_url(self, url, page):
        parts = urlsplit(url)
        if '/categories/' not in parts.path:
            return super()._next_url(url, page)
        # odkazy /categories/x/2/ na webu vracejí 404, stránkuje se přes blok výpisu
        m = re.search(r'\bfrom=(\d+)', parts.query)
        nxt = (int(m.group(1)) if m else 1) + 1
        if not re.search(r'Page 0*%d"' % nxt, page):
            return None
        return url.split('?', 1)[0] + \
            '?mode=async&function=get_block&block_id=list_videos_common_videos_list&from=%d' % nxt

    def search_url(self, query):
        return self.absolute('/search_videos/?q=' + quote_plus(query))


class PornGo(PagedSite):
    ID = 'porngo'
    NAME = 'PornGo'
    BASE_URL = 'https://www.porngo.com/'
    VIDEO_RE = r'href="(https://www\.porngo\.com/videos/\d+/[^"]+)"'

    def get_categories(self, url):
        # stránka má přes 11 000 štítků; hlavní kategorie jsou první abecední řada na začátku
        cats, last = [], ''
        for href, name in re.findall(r'href="(https://www\.porngo\.com/categories/[^"]+/)" class="letter-block__link">'
                                     r'\s*<span>([^<]+)<', self.fetch(url)):
            name = common.clean(name)
            if name.lower() < last:
                break
            last = name.lower()
            cats.append({'url': href, 'title': name, 'thumb': '', 'count': ''})
        return cats


class AnySex(PagedSite):
    ID = 'anysex'
    NAME = 'AnySex'
    BASE_URL = 'https://anysex.com/'
    LESBIAN_MENU = [('Lesbičky', '/videos/categories/lesbian/')]
    VIDEO_RE = r'href="(https://anysex\.com/video/\d+/[^"]+)"'
    MENU = [('Nejnovější', '/videos/new/')]

    def search_url(self, query):
        return self.absolute('/search/?q=' + quote_plus(query))


class WhoresHub(PagedSite):
    ID = 'whoreshub'
    NAME = 'WhoresHub'
    BASE_URL = 'https://www.whoreshub.com/'
    LESBIAN_CATS = [('Lesbian', '/categories/lesbian/')]
    VIDEO_RE = r'href="(https://www\.whoreshub\.com/videos/\d+/[^"]+)"'


class Xozilla(PagedSite):
    ID = 'xozilla'
    NAME = 'Xozilla'
    BASE_URL = 'https://www.xozilla.com/'
    VIDEO_RE = r'href="(https://www\.xozilla\.com/videos/\d+/[^"]+)"'
    CATS_WITH_THUMB_ONLY = False  # web má jen textový seznam kategorií
    HAS_DURATION = False  # ve výpisu je u všech videí stejná výplň „15m:00s“


class TNAFlix(PagedSite):
    ID = 'tnaflix'
    NAME = 'TNAFlix'
    BASE_URL = 'https://www.tnaflix.com/'
    LESBIAN_MENU = [('Lesbičky', '/lesbian-porn')]
    VIDEO_RE = r'href="(https://www\.tnaflix\.com/[^"]+/video\d+)"'
    MENU = [('Nejnovější', '/new')]
    CATEGORIES = '/categories'
    CAT_BLOCK_RE = r'<a class="thumb[^"]*" href="(https://www\.tnaflix\.com/[a-z0-9\-]+-porn)">(.*?)</a>'

    @staticmethod
    def _cat_title(slug):
        return slug[:-5].replace('-', ' ').title()

    def search_url(self, query):
        return self.absolute('/search?what=' + quote(query))


vikiporn = VikiPorn()
threemovs = ThreeMovs()
porngo = PornGo()
anysex = AnySex()
whoreshub = WhoresHub()
xozilla = Xozilla()
tnaflix = TNAFlix()
