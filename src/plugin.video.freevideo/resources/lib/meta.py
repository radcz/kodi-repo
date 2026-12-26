# -*- coding: utf-8 -*-
"""Skutečné rozlišení videí, barvy podle kvality a náhledy, které weby ve výpisu neuvádějí.

Co se jednou zjistí z detailu videa, uloží se do paměti (meta.json), aby se web nenačítal znovu."""
import json
import os
import re
import threading
import time

from resources.lib import common

THUMB_TTL = 3 * 86400  # adresy náhledů časem přestávají platit
FAIL_TTL = 3600        # nezjištěné video se hodinu znovu nezkouší
MAX_ITEMS = 6000
WORKERS = 4

# (nejmenší výška, barva); 1080p filmy bývají i širokoúhlé, proto rezerva
COLORS = [(2000, 'gold'), (1300, 'violet'), (1000, 'lime'), (700, 'deepskyblue'), (400, 'orange'), (1, 'red')]


def quality_name(height, label=''):
    if height >= 2000:
        return '4K'
    if height:
        return '%dp' % height
    return 'HD' if (label or '').strip().upper() == 'HD' else ''


def rank(height, label=''):
    """Pořadí pro seskupení podle kvality (samotné „HD“ patří k 720p)."""
    return height or (720 if quality_name(0, label) else 0)


def paint(text, height, label=''):
    """Obarví text podle kvality; bez známé kvality ho nechá být."""
    value = rank(height, label)
    for low, color in COLORS:
        if value >= low:
            return '[COLOR %s]%s[/COLOR]' % (color, text)
    return text


def height_in_name(name):
    """Výška z názvu staženého souboru „Video [1080p].mp4“."""
    m = re.search(r'\[(\d{3,4})p\]\.\w+$', name or '')
    return int(m.group(1)) if m else 0


class Meta:
    def __init__(self, profile):
        self.profile = profile
        self.file = os.path.join(profile, 'meta.json')
        self.data = self._read()

    def _read(self):
        try:
            with open(self.file, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def save(self, new):
        """Přidá nové údaje k tomu, co mezitím mohlo uložit jiné okno doplňku."""
        if not new:
            return
        self.data = dict(self._read(), **new)
        if len(self.data) > MAX_ITEMS:
            newest = sorted(self.data.items(), key=lambda kv: kv[1].get('t', 0))[-MAX_ITEMS:]
            self.data = dict(newest)
        tmp = '%s.%d.tmp' % (self.file, threading.get_ident())
        try:
            os.makedirs(self.profile, exist_ok=True)
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(self.data, f, ensure_ascii=False)
            os.replace(tmp, self.file)
        except OSError:
            pass  # paměť je jen pro zrychlení

    def height(self, video):
        """Výška videa: přesný údaj z výpisu, jinak dříve zjištěná; 0 = neznámá."""
        return common.height_of(video.get('quality')) or self.data.get(video.get('url'), {}).get('h', 0)

    def thumb(self, url):
        entry = self.data.get(url, {})
        return entry.get('i', '') if time.time() - entry.get('t', 0) < THUMB_TTL else ''

    def tried(self, url):
        """Zjišťovalo se to před chvílí (bez ohledu na výsledek)?"""
        return time.time() - self.data.get(url, {}).get('t', 0) < FAIL_TTL

    def resolve(self, jobs, alive, budget=10):
        """Na pozadí zjistí údaje; jobs = [(url, funkce vracející (výška, náhled))].

        Skončí po vyčerpání času nebo když alive() vrátí False. Vrací počet úspěšně zjištěných."""
        todo, new, stop, lock = list(jobs), {}, threading.Event(), threading.Lock()

        def work():
            while not stop.is_set():
                with lock:
                    if not todo:
                        return
                    url, fn = todo.pop(0)
                try:
                    height, thumb = fn()
                except common.ScraperError as exc:
                    height, thumb = 0, ''
                    if 'HTTP 429' in str(exc):  # web hlásí příliš mnoho dotazů
                        stop.set()
                except Exception:  # nečekaná podoba stránky nesmí shodit výpis
                    height, thumb = 0, ''
                with lock:
                    new[url] = {'h': height, 'i': thumb, 't': int(time.time())}

        threads = [threading.Thread(target=work, daemon=True) for _ in range(min(WORKERS, len(todo)))]
        for t in threads:
            t.start()
        end = time.time() + budget
        while any(t.is_alive() for t in threads) and time.time() < end and alive():
            time.sleep(0.1)
        stop.set()
        for t in threads:
            t.join(3)
        with lock:
            found = dict(new)
        self.save(found)
        return len([1 for v in found.values() if v['h'] or v['i']])


def video_job(site, url):
    """Údaje z detailu videa."""
    def fn():
        streams, info = site.get_streams(url)
        return max([s['height'] for s in streams] or [0]), info.get('thumb') or ''
    return url, fn


def listing_job(site, url):
    """Náhled výpisu nebo kategorie = náhled jejího prvního videa."""
    def fn():
        videos = site.get_videos(url)[0]
        return 0, next((v['thumb'] for v in videos if v.get('thumb')), '')
    return url, fn
