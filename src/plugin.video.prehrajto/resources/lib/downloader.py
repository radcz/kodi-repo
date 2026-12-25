# -*- coding: utf-8 -*-
"""Stahování na pozadí s frontou (převzato z doplňku Video FREE).

Jeden stahovací proces najednou; další videa se řadí do fronty. Průběh je
v nenápadném okně vpravo nahoře, Kodi jde mezitím normálně používat.
"""
import json
import os
import re
import tempfile
import time

import requests
import xbmc
import xbmcgui
import xbmcvfs

CHUNK = 1024 * 1024
TIMEOUT = 20
WINDOW = xbmcgui.Window(10000)
PROP_RUNNING = 'plugin.video.prehrajto.dl_running'
PROP_CANCEL = 'plugin.video.prehrajto.dl_cancel'
PROP_PAUSE = 'plugin.video.prehrajto.dl_pause'
PROP_NOW = 'plugin.video.prehrajto.dl_now'
PROP_DONE = 'plugin.video.prehrajto.dl_done'


def download_state():
    """'running', 'paused' nebo '' (nic neběží)."""
    if WINDOW.getProperty(PROP_RUNNING) != '1':
        return ''
    return 'paused' if WINDOW.getProperty(PROP_PAUSE) == '1' else 'running'


class Progress:
    """Lišta v rohu Kodi; stav zároveň ukládá pro přehled stahování a otevřený přehled obnovuje."""

    def __init__(self, heading, text):
        self.bar = xbmcgui.DialogProgressBG()
        self.bar.create(heading, text)
        self.last = time.time()

    def update(self, pct=0, heading='', text=''):
        self.bar.update(pct, heading, text)
        WINDOW.setProperty(PROP_NOW, json.dumps({'pct': pct, 'text': text}))
        if time.time() - self.last > 5:
            self.last = time.time()
            refresh_overview()

    def close(self):
        self.bar.close()
        WINDOW.clearProperty(PROP_NOW)


def refresh_overview():
    """Překreslí přehled stahování, pokud ho má uživatel právě otevřený."""
    if xbmc.getInfoLabel('Container.FolderPath').endswith('action=downloads') and \
            not xbmc.getCondVisibility('System.HasActiveModalDialog'):
        xbmc.executebuiltin('Container.Refresh')


class SkipVideo(Exception):
    """Video nesplňuje požadovanou kvalitu - přeskočí se (není to chyba)."""


class FolderError(Exception):
    """Do složky pro stahování nejde zapisovat - fronta se zastaví, ale zůstane uložená."""


def folder_ready(path):
    """Složku případně vytvoří a ověří, že do ní jde zapisovat. Vrací '' nebo popis chyby."""
    if '://' in path:  # síťová složka (smb://, nfs://...)
        path = path.rstrip('/') + '/'
        if xbmcvfs.exists(path) or xbmcvfs.mkdirs(path):
            return ''
        return 'síťová složka není dostupná'
    try:
        os.makedirs(path, exist_ok=True)
        with tempfile.TemporaryFile(dir=path):
            pass
        return ''
    except OSError as exc:
        return str(exc)


class Downloader:
    """resolver(item) -> {'url', 'headers', 'cookies', 'ext', 'subtitle'}"""

    def __init__(self, addon, profile, log, notify, resolver, setting_id='download'):
        self.addon = addon
        self.profile = profile
        self.queue_file = os.path.join(profile, 'download_queue.json')
        self.failed_file = os.path.join(profile, 'download_failed.json')
        self.log = log
        self.notify = notify
        self.resolver = resolver
        self.setting_id = setting_id

    def folder(self, ask=True):
        path = self.addon.getSetting(self.setting_id)
        if not path and ask:
            path = self._ask_folder('Kam ukládat stažená videa?')
        return path

    def _ask_folder(self, heading):
        path = xbmcgui.Dialog().browse(3, heading, 'files')
        if path:
            self.addon.setSetting(self.setting_id, path)
        return path

    def choose_folder(self):
        """Před stahováním nabídne poslední složku nebo výběr jiné. '' = uživatel to zrušil."""
        path = self.folder(ask=False)
        if path and self.addon.getSetting('download_ask') != 'false':
            choice = xbmcgui.Dialog().select('Kam uložit?', ['Uložit do: %s' % path, 'Vybrat jinou složku...'])
            if choice < 0:
                return ''
            if choice == 1:
                path = self._ask_folder('Kam ukládat stažená videa?')
                if not path:
                    return ''
        return self.ready_folder(path)

    def change_folder(self):
        """Změna složky z hlavního menu (platí pro další stahování)."""
        path = self._ask_folder('Kam ukládat stažená videa?')
        if path and self.ready_folder(path):
            self.notify('Složka pro stahování: %s' % self.folder(ask=False), xbmcgui.NOTIFICATION_INFO)

    def _ready_queue(self):
        """Před navázáním fronty ověří složku prvního videa; nedostupnou nechá nahradit jinou."""
        old = self._load()[0].get('folder', '')
        path = self.ready_folder(old)
        if not path:
            return False
        if path != old:
            self._save([dict(i, folder=path) if i.get('folder', '') == old else i for i in self._load()])
        return True

    def ready_folder(self, path=''):
        """Složka připravená k zápisu; když uložená nejde použít, zeptá se na jinou. '' = nic."""
        path = path or self.folder()
        if not path:
            self.notify('Není nastavena složka pro stahování.', xbmcgui.NOTIFICATION_ERROR)
            return ''
        error = folder_ready(path)
        if error:
            self.log('Složku %s nelze použít: %s' % (path, error), xbmc.LOGWARNING)
            path = self._ask_folder('Složka %s není dostupná, vyberte jinou' % path)
            if not path:
                self.notify('Složka pro stahování není dostupná.', xbmcgui.NOTIFICATION_ERROR)
                return ''
            error = folder_ready(path)
            if error:
                self.log('Složku %s nelze použít: %s' % (path, error), xbmc.LOGWARNING)
                self.notify('Do složky nejde zapisovat: %s' % path, xbmcgui.NOTIFICATION_ERROR)
                return ''
        return path

    # --- fronta ---

    def _load(self):
        try:
            with open(self.queue_file, 'r', encoding='utf-8') as f:
                return [i for i in json.load(f) if isinstance(i, dict) and i.get('url')]
        except (OSError, ValueError):
            return []

    def _save(self, items):
        os.makedirs(self.profile, exist_ok=True)
        with open(self.queue_file, 'w', encoding='utf-8') as f:
            json.dump(items, f, ensure_ascii=False)

    # --- přehled stahování ---

    def finished(self):
        """Stažená videa od spuštění Kodi (po jeho zavření seznam sám zmizí, soubory zůstávají)."""
        try:
            return json.loads(WINDOW.getProperty(PROP_DONE) or '[]')
        except ValueError:
            return []

    def _add_finished(self, item):
        rest = [i for i in self.finished() if i['url'] != item['url']]
        WINDOW.setProperty(PROP_DONE, json.dumps(rest + [item]))

    def failed(self):
        """Nestažená videa s důvodem ('error'); zůstávají uložená i po zavření Kodi."""
        try:
            with open(self.failed_file, 'r', encoding='utf-8') as f:
                return [i for i in json.load(f) if isinstance(i, dict) and i.get('url')]
        except (OSError, ValueError):
            return []

    def _save_failed(self, items):
        os.makedirs(self.profile, exist_ok=True)
        with open(self.failed_file, 'w', encoding='utf-8') as f:
            json.dump(items, f, ensure_ascii=False)

    def _add_failed(self, item, error, skipped=False):
        rest = [i for i in self.failed() if i['url'] != item['url']]
        self._save_failed(rest + [dict(item, error=error, skipped=skipped)])

    def waiting(self):
        return self._load()

    def now(self):
        """Průběh právě stahovaného videa {'pct', 'text'}."""
        try:
            return json.loads(WINDOW.getProperty(PROP_NOW) or '{}')
        except ValueError:
            return {}

    def remaining(self):
        """Kolik videí stáhne tlačítko Pokračovat (čekající + neúspěšná, bez přeskočených kvůli kvalitě)."""
        return len(self._load()) + len([i for i in self.failed() if not i.get('skipped')])

    def _requeue(self, chosen):
        """Vrátí nestažená videa zpátky na konec fronty."""
        urls = {i['url'] for i in chosen}
        queue = self._load()
        have = {i['url'] for i in queue}
        for i in chosen:
            if i['url'] not in have:
                # přeskočené kvůli kvalitě a znovu vyžádané: vezme se nejlepší dostupná kvalita
                item = {k: v for k, v in i.items() if k not in ('error', 'skipped')}
                queue.append(dict(item, any_quality=True) if i.get('skipped') else item)
        self._save(queue)
        self._save_failed([i for i in self.failed() if i['url'] not in urls])

    def retry(self, url):
        self._requeue([i for i in self.failed() if i['url'] == url])
        self.resume()

    def remove(self, url):
        """Odebere video z přehledu (čekající i nestažené); právě stahované se ruší přes Zrušit."""
        queue = self._load()
        if WINDOW.getProperty(PROP_RUNNING) == '1' and queue and queue[0]['url'] == url:
            self.notify('Toto video se právě stahuje.', xbmcgui.NOTIFICATION_INFO)
            return
        self._cleanup_parts([i for i in queue if i['url'] == url])
        self._save([i for i in self._load() if i['url'] != url])
        self._save_failed([i for i in self.failed() if i['url'] != url])

    def clear_lists(self):
        """Vyčistí hotová a nestažená; frontu ani soubory nemaže."""
        WINDOW.clearProperty(PROP_DONE)
        self._save_failed([])

    def enqueue(self, items, on_added=None):
        folder = self.choose_folder()
        if not folder:
            return
        queue = self._load()
        known = {i['url'] for i in queue}
        added = [dict(i, folder=folder) for i in items if i['url'] not in known]
        self._save(queue + added)
        urls = {i['url'] for i in items}
        self._save_failed([i for i in self.failed() if i['url'] not in urls])
        if on_added:
            on_added()
        if WINDOW.getProperty(PROP_RUNNING) == '1':
            self.notify('Přidáno do fronty stahování: %d' % len(added))
            return
        self.run()

    def queued(self):
        return len(self._load())

    def cancel(self):
        WINDOW.clearProperty(PROP_PAUSE)
        if WINDOW.getProperty(PROP_RUNNING) == '1':
            WINDOW.setProperty(PROP_CANCEL, '1')
            self._save([])
            self.notify('Stahování se ruší...')
        elif self._load():
            self._cleanup_parts()
            self._save([])
            self.notify('Fronta stahování zrušena.')
        else:
            self.notify('Nic se nestahuje.')

    def pause(self):
        if WINDOW.getProperty(PROP_RUNNING) != '1':
            self.notify('Nic se nestahuje.')
            return
        WINDOW.setProperty(PROP_PAUSE, '1')
        self.notify('Stahování pozastaveno.')

    def resume(self):
        WINDOW.clearProperty(PROP_PAUSE)
        self._requeue([i for i in self.failed() if not i.get('skipped')])
        if WINDOW.getProperty(PROP_RUNNING) == '1':
            self.notify('Stahování pokračuje.')
        elif self._load():
            if self._ready_queue():
                self.run()  # např. po restartu Kodi: fronta zůstala, rozstažené soubory navážou
        else:
            self.notify('Fronta stahování je prázdná.')

    def _cleanup_parts(self, items=None):
        """Smaže rozstažené soubory videí z fronty (cizích .part souborů ve složce si nevšímá)."""
        for item in self._load() if items is None else items:
            folder = item.get('folder') or self.folder(ask=False)
            if not item.get('title') or not folder or '://' in folder or not os.path.isdir(folder):
                continue
            own = re.compile(re.escape(safe_filename(item['title'])) + r'( \[[^\]]*\])?\.\w+\.part(\.idx)?$')
            for name in os.listdir(folder):
                if own.match(name):
                    try:
                        os.remove(os.path.join(folder, name))
                    except OSError:
                        pass

    def _wait_if_paused(self, monitor, progress, heading, text, pct=0):
        """Čeká, dokud je stahování pozastavené. Vrací False, když se mezitím zrušilo."""
        while WINDOW.getProperty(PROP_PAUSE) == '1':
            if self._cancelled(monitor):
                return False
            progress.update(pct, heading + ' – POZASTAVENO', text)
            if monitor.waitForAbort(1):
                return False
        return not self._cancelled(monitor)

    def run(self):
        WINDOW.setProperty(PROP_RUNNING, '1')
        WINDOW.clearProperty(PROP_CANCEL)
        WINDOW.clearProperty(PROP_PAUSE)
        monitor = xbmc.Monitor()
        progress = Progress('Prehraj.to', 'Připravuji stahování...')
        done = failed = skipped = 0
        folder_error = ''
        try:
            while not monitor.abortRequested() and WINDOW.getProperty(PROP_CANCEL) != '1':
                queue = self._load()
                if not queue:
                    break
                item = queue[0]
                heading = 'Stahuji %d/%d' % (done + failed + skipped + 1, done + failed + skipped + len(queue))
                if not self._wait_if_paused(monitor, progress, heading, item.get('title', '')):
                    break
                try:
                    ok = self._download(item, progress, heading, monitor)
                    if monitor.abortRequested():
                        break  # Kodi se vypíná: položka zůstane ve frontě a po restartu se naváže
                    if ok:
                        done += 1
                        self._add_finished(dict(item, path=ok))
                    else:
                        failed += 1
                except FolderError as exc:
                    folder_error = str(exc)
                    self.log('Stahování zastaveno, fronta zůstává: %s' % exc, xbmc.LOGWARNING)
                    break
                except SkipVideo as exc:
                    skipped += 1
                    self._add_failed(item, str(exc), skipped=True)
                    self.log('Přeskakuji %s: %s' % (item.get('url'), exc))
                except Exception as exc:  # chyba jednoho videa nesmí zastavit frontu
                    failed += 1
                    self._add_failed(item, str(exc))
                    self.log('Stahování selhalo (%s): %s' % (item.get('url'), exc), xbmc.LOGWARNING)
                    self.notify('Nepodařilo se stáhnout: %s' % item.get('title', ''), xbmcgui.NOTIFICATION_ERROR)
                self._save([i for i in self._load() if i['url'] != item['url']])
                refresh_overview()
        finally:
            progress.close()
            WINDOW.clearProperty(PROP_RUNNING)
            WINDOW.clearProperty(PROP_PAUSE)
            cancelled = WINDOW.getProperty(PROP_CANCEL) == '1'
            WINDOW.clearProperty(PROP_CANCEL)
        if cancelled:
            self.notify('Stahování zrušeno. Staženo: %d' % done)
        elif folder_error:
            self.notify('Složka pro stahování není dostupná. Fronta zůstala uložená.', xbmcgui.NOTIFICATION_ERROR)
        elif done or failed or skipped:
            self.notify('Stahování dokončeno: %d OK%s%s' % (
                done, ', %d chyb' % failed if failed else '',
                ', %d přeskočeno (menší než 2K)' % skipped if skipped else ''))

    def _cancelled(self, monitor):
        return monitor.abortRequested() or WINDOW.getProperty(PROP_CANCEL) == '1'

    def _download(self, item, progress, heading, monitor):
        folder = item.get('folder') or self.folder(ask=False)
        if not folder:
            raise IOError('není nastavena složka pro stahování')
        error = folder_ready(folder)
        if error:
            raise FolderError('%s: %s' % (folder, error))
        progress.update(0, heading, item.get('title', ''))
        src = self.resolver(item)
        if not src or not src.get('url'):
            raise IOError('nenalezen odkaz ke stažení')
        title = item.get('title') or 'video'
        base = safe_filename(title) + (' [%s]' % src['label'] if src.get('label') else '')
        target = join_path(folder, base + '.' + (src.get('ext') or 'mp4'))
        if xbmcvfs.exists(target):
            self.log('Už staženo: %s' % target)
            return target
        if src.get('subtitle'):
            try:
                sub = requests.get(src['subtitle'], timeout=TIMEOUT, headers=src.get('headers'))
                sub.raise_for_status()
                f = xbmcvfs.File(join_path(folder, base + '.srt'), 'wb')
                f.write(bytearray(sub.content))
                f.close()
            except Exception as exc:
                self.log('Titulky se nepodařilo stáhnout: %s' % exc, xbmc.LOGWARNING)
        part = target + '.part'
        self.log('Stahuji %s -> %s' % (src['url'][:100], target))
        local = '://' not in part
        got = os.path.getsize(part) if local and os.path.exists(part) else 0
        if got:
            self.log('Navazuji na rozstažený soubor (%d B)' % got)
        f = open(part, 'ab' if got else 'wb') if local else xbmcvfs.File(part, 'wb')
        ok = False
        resp = None
        try:
            resp, got, size = self._open_range(src, f, got, local)
            last, start = 0, time.time()  # průběh ukázat hned po prvním bloku dat
            start_got = got
            while True:
                paused = False
                for chunk in resp.iter_content(CHUNK):
                    if self._cancelled(monitor):
                        return False
                    if WINDOW.getProperty(PROP_PAUSE) == '1':
                        paused = True
                        break
                    if not chunk:
                        continue
                    if local:
                        f.write(chunk)
                    elif not f.write(bytearray(chunk)):
                        raise IOError('nelze zapisovat do %s' % part)
                    got += len(chunk)
                    if time.time() - last > 1:
                        last = time.time()
                        pct = int(got * 100 / size) if size else 0
                        speed = (got - start_got) / max(time.time() - start, 0.1) / 1048576
                        progress.update(pct, heading, '%s  (%s / %s, %.1f MB/s)' % (
                            title, fmt_size(got), fmt_size(size) if size else '?', speed))
                if not paused:
                    break
                # pozastaveno: zavřít spojení, počkat, pak získat čerstvý odkaz a navázat
                resp.close()
                pct = int(got * 100 / size) if size else 0
                if not self._wait_if_paused(monitor, progress, heading, '%s  (%s / %s)' % (
                        title, fmt_size(got), fmt_size(size) if size else '?'), pct):
                    return False
                src = self.resolver(item) or src
                resp, got, size = self._open_range(src, f, got, local)
                start, start_got = time.time(), got
            if size and got < size:
                raise IOError('stahování přerušeno (%d z %d B)' % (got, size))
            ok = True
        finally:
            f.close()
            if resp is not None:
                resp.close()
            if not ok and not monitor.abortRequested():
                xbmcvfs.delete(part)
        if not xbmcvfs.rename(part, target):
            raise IOError('nelze přejmenovat %s' % part)
        return target

    def _open_range(self, src, f, got, local):
        """Otevře soubor od bajtu got; když server Range neumí, začne znovu od nuly."""
        headers = dict(src.get('headers') or {})
        if got:
            headers['Range'] = 'bytes=%d-' % got
        resp = requests.get(src['url'], stream=True, timeout=TIMEOUT, headers=headers, cookies=src.get('cookies'))
        resp.raise_for_status()
        if got and resp.status_code != 206:
            self.log('Server neumí navázat stahování, začínám znovu')
            if local:
                f.seek(0)
                f.truncate()
            got = 0
        length = int(resp.headers.get('Content-Length') or 0)
        return resp, got, (got + length if length else 0)


def fmt_size(n):
    for unit in ('B', 'KB', 'MB', 'GB'):
        if n < 1024 or unit == 'GB':
            return ('%.0f %s' if unit in ('B', 'KB') else '%.1f %s') % (n, unit)
        n /= 1024.0


def safe_filename(title):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '', title).strip(' .')
    return re.sub(r'\s+', ' ', name)[:150] or 'video'


def join_path(folder, name):
    sep = '\\' if ('\\' in folder and '/' not in folder) else '/'
    return folder.rstrip('/\\') + sep + name
