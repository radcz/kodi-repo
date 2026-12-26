# -*- coding: utf-8 -*-
"""Zaškrtávání videí ke stažení: označená videa (i z více stránek) a naposledy načtená stránka."""
import json
import os
import time

PAGE_TTL = 1800  # po zaškrtnutí se výpis jen překreslí, web se znovu nenačítá


class Marks:
    def __init__(self, profile):
        self.profile = profile
        self.file = os.path.join(profile, 'marks.json')
        self.page_file = os.path.join(profile, 'marks_page.json')

    def _read(self, path, default):
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return data if isinstance(data, type(default)) else default
        except (OSError, ValueError):
            return default

    def _write(self, path, data):
        os.makedirs(self.profile, exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False)

    def items(self):
        """Označená videa v pořadí, jak se zaškrtávala: [{'url', 'title', 'site'}]."""
        return [i for i in self._read(self.file, []) if isinstance(i, dict) and i.get('url')]

    def urls(self):
        return {i['url'] for i in self.items()}

    def toggle(self, item):
        items = self.items()
        rest = [i for i in items if i['url'] != item['url']]
        self._write(self.file, rest if len(rest) < len(items) else items + [item])

    def toggle_all(self, page_items):
        """Označí celou stránku; když už je označená celá, označení z ní zruší."""
        items, have = self.items(), self.urls()
        new = [i for i in page_items if i['url'] not in have]
        if new:
            self._write(self.file, items + new)
        else:
            page = {i['url'] for i in page_items}
            self._write(self.file, [i for i in items if i['url'] not in page])

    def clear(self):
        self._write(self.file, [])

    def page(self, url, ttl=PAGE_TTL):
        """Uložená stránka {'videos', 'next', 'pages'} nebo None."""
        data = self._read(self.page_file, {})
        if data.get('url') == url and time.time() - data.get('time', 0) < ttl:
            return data
        return None

    def save_page(self, url, videos, next_url, pages=0):
        data = {'url': url, 'time': time.time(), 'videos': videos, 'next': next_url, 'pages': pages}
        self._write(self.page_file, data)
        return data
