# -*- coding: utf-8 -*-
"""Video FREE - doplněk pro Kodi 21 (FreeVideo.cz, YourLesbians, xHamster, Pornhub, xVideos, XNXX,
Eporner, YouPorn, RedTube, Tube8 a další). Lesbické výpisy a kategorie jsou vždy nahoře."""
import json
import os
import re
import sys
from urllib.parse import parse_qsl, urlencode, quote

import xbmc
import xbmcaddon
import xbmcgui
import xbmcplugin
import xbmcvfs

from resources.lib import common, meta, sites
from resources.lib.downloader import Downloader, download_state, join_path
from resources.lib.marks import Marks
from resources.lib.favorites import Favorites, stars_label

ADDON = xbmcaddon.Addon()
ADDON_ID = ADDON.getAddonInfo('id')
ADDON_NAME = ADDON.getAddonInfo('name')
ADDON_PATH = xbmcvfs.translatePath(ADDON.getAddonInfo('path'))
ICON = ADDON.getAddonInfo('icon')
FANART = ADDON.getAddonInfo('fanart')
PROFILE = xbmcvfs.translatePath(ADDON.getAddonInfo('profile'))
HISTORY_FILE = os.path.join(PROFILE, 'search_history.json')

BASE = sys.argv[0]
HANDLE = int(sys.argv[1]) if len(sys.argv) > 1 else -1

QUALITY_VALUES = [0, 2160, 1080, 720, 540]  # index nastavení -> max. výška (0 = nejvyšší)
LES = '[COLOR hotpink]%s[/COLOR]'


def log(msg, level=xbmc.LOGINFO):
    xbmc.log('[%s] %s' % (ADDON_ID, msg), level)


def build_url(**query):
    return BASE + '?' + urlencode(query)


def notify(msg, icon=xbmcgui.NOTIFICATION_ERROR):
    xbmcgui.Dialog().notification(ADDON_NAME, msg, icon, 5000)


def site_icon(site):
    path = os.path.join(ADDON_PATH, 'resources', 'media', site.ID + '.png')
    return path if os.path.exists(path) else ICON


def add_dir(label, query, thumb=None, plot=''):
    li = xbmcgui.ListItem(label)
    li.setArt({'icon': thumb or ICON, 'thumb': thumb or ICON, 'fanart': FANART})
    if plot:
        li.getVideoInfoTag().setPlot(plot)
    xbmcplugin.addDirectoryItem(HANDLE, build_url(**query), li, isFolder=True)


def add_action(label, query, thumb=None):
    """Položka, která po kliknutí jen spustí akci (nic nepřehrává, neotevírá složku)."""
    li = xbmcgui.ListItem(label)
    li.setArt({'icon': thumb or ICON, 'thumb': thumb or ICON, 'fanart': FANART})
    xbmcplugin.addDirectoryItem(HANDLE, build_url(**query), li, isFolder=False)


def end_dir(cache=True, sorts=()):
    xbmcplugin.setContent(HANDLE, 'videos')  # mřížku s náhledy skin nabízí jen u videí
    for method in (xbmcplugin.SORT_METHOD_UNSORTED,) + tuple(sorts):  # výchozí je pořadí z doplňku
        xbmcplugin.addSortMethod(HANDLE, method)
    xbmcplugin.endOfDirectory(HANDLE, cacheToDisc=cache)


def fail_dir(msg):
    log(msg, xbmc.LOGWARNING)
    notify(msg)
    xbmcplugin.endOfDirectory(HANDLE, succeeded=False)


def downloader():
    return Downloader(ADDON, PROFILE, log, notify)


def favorites():
    return Favorites(PROFILE)


def info_cache():
    return meta.Meta(PROFILE)


def tagged(title, video, known):
    """'1080p  Název' celé v barvě kvality; bez známé kvality jen název."""
    height, label = known.height(video), video.get('quality')
    name = meta.quality_name(height, label)
    return meta.paint(('[B]%s[/B]  ' % name if name else '') + title, height, label)


def missing_info(known, videos, site=None):
    """Úlohy pro videa, u kterých výpis neuvádí přesné rozlišení nebo náhled."""
    return [meta.video_job(site or sites.get(v.get('site')), v['url']) for v in videos
            if not known.tried(v['url']) and (not known.height(v) or not (v.get('thumb') or known.thumb(v['url'])))]


# --- obrazovky ---

def main_menu():
    total = sum(favorites().counts().values())
    add_dir('[COLOR gold][B]★ Oblíbené[/B][/COLOR]  [COLOR gray](%d)[/COLOR]' % total, {'action': 'fav_menu'}, thumb=ICON)
    add_dir(LES % '[B]Lesbičky – všechny weby[/B]', {'action': 'lesbian_all'}, thumb=ICON)
    for site in sites.SITES:
        add_dir(site.NAME, {'action': 'site', 'site': site.ID}, thumb=site_icon(site))
    folder = downloader().folder(ask=False)
    if folder:
        add_dir('Stažená videa', {'action': 'library'})
    add_action('Složka pro stahování: [COLOR gray]%s[/COLOR]' % (folder or 'nevybrána'), {'action': 'download_folder'})
    add_download_controls()
    end_dir(cache=False)
    show_grid()


def add_download_controls():
    """Pozastavit / Pokračovat / Zrušit podle stavu stahování."""
    state = download_state()
    queued = downloader().remaining()
    add_dir('[B]Přehled stahování[/B]  [COLOR gray](zbývá %d, staženo %d)[/COLOR]' % (
        queued, len(downloader().finished())), {'action': 'downloads'}, thumb=ICON)
    if state == 'running':
        add_action('[COLOR yellow]Pozastavit stahování[/COLOR]  [COLOR gray](%d ve frontě)[/COLOR]' % queued,
                   {'action': 'download_pause'})
    elif state == 'paused':
        add_action('[COLOR lime]Pokračovat ve stahování[/COLOR]  [COLOR gray](pozastaveno, %d ve frontě)[/COLOR]'
                   % queued, {'action': 'download_resume'})
    elif queued:
        add_action('[COLOR lime]Pokračovat ve stahování[/COLOR]  [COLOR gray](%d ve frontě)[/COLOR]' % queued,
                   {'action': 'download_resume'})
    add_action('[COLOR gray]Zrušit stahování[/COLOR]', {'action': 'download_cancel'})


def lesbian_all():
    """Lesbické výpisy všech webů na jednom místě."""
    known, jobs = info_cache(), []
    for site in sites.SITES:
        entries = site.lesbian_menu()
        if not entries:
            continue
        label, action, params = entries[0]
        add_dir(LES % site.NAME + '  [COLOR gray]%s[/COLOR]' % label, dict(params, action=action, site=site.ID),
                thumb=preview(known, jobs, site, params.get('url')) or site_icon(site))
    end_dir(cache=False)
    finish(jobs)


def preview(known, jobs, site, url):
    """Náhled výpisu; když ho ještě neznáme, přidá úlohu na jeho zjištění."""
    thumb = known.thumb(url)
    if not thumb and not known.tried(url):
        jobs.append(meta.listing_job(site, url))
    return thumb


def site_menu(site, sub=None):
    icon = site_icon(site)
    known, jobs = info_cache(), []

    def thumb(action, params):
        return (preview(known, jobs, site, params['url']) if action == 'list' else '') or icon

    if sub is None:
        for label, action, params in site.lesbian_menu():
            add_dir(LES % label, dict(params, action=action, site=site.ID), thumb=thumb(action, params))
    for label, action, params in site.menu(sub):
        if action == 'search':
            add_dir(label, {'action': 'search_menu', 'site': site.ID}, thumb=icon)
        elif action == 'menu':
            add_dir(label, dict(params, action='site', site=site.ID), thumb=icon)
        else:
            add_dir(label, dict(params, action=action, site=site.ID), thumb=thumb(action, params))
    end_dir(cache=False)
    finish(jobs)


def list_videos(site, url, page_no=1):
    page = marks().page(url, ttl=90)  # překreslení po doplnění kvality nenačítá web znovu
    try:
        videos, next_url, pages = (page['videos'], page['next'], page['pages']) if page else site.get_videos(url)
    except common.ScraperError as exc:
        return fail_dir(str(exc))
    known = info_cache()
    log('Výpis %s: %d videí, další strana: %s' % (url, len(videos), bool(next_url)))
    if not videos:
        notify('Nic nenalezeno.', xbmcgui.NOTIFICATION_INFO)
    select_q = {'action': 'select', 'site': site.ID, 'url': url, 'page': page_no}
    page_q = {'action': 'download_page', 'site': site.ID, 'url': url}
    if videos:
        add_action('[COLOR deepskyblue]Stáhnout celou stránku (%d videí)[/COLOR]' % len(videos), page_q)
        if not page:
            marks().save_page(url, videos, next_url, pages)
        add_dir('[COLOR deepskyblue]Zaškrtnout videa ke stažení[/COLOR]', select_q)
        add_group_switch()
    fav = favorites().stars_map()
    for v in by_quality(videos, known):
        add_video_item(site.ID, v, known, fav.get(v['url'], 0), [
            ('Zaškrtnout videa ke stažení', 'Container.Update(%s)' % build_url(**select_q)),
            ('Stáhnout celou stránku', 'RunPlugin(%s)' % build_url(**page_q)),
        ])
    if next_url:
        nxt = page_no + 1
        label = '[B]Další >>[/B]  (strana %d%s)' % (nxt, ' z %d' % pages if pages else '')
        add_dir(label, {'action': 'list', 'site': site.ID, 'url': next_url, 'page': nxt})
    end_dir(cache=False, sorts=(xbmcplugin.SORT_METHOD_DURATION,))
    finish(missing_info(known, videos, site))


def grouped():
    return ADDON.getSetting('group_quality') == 'true'


def by_quality(videos, known):
    """Při zapnutém seskupení videa od nejvyšší kvality (uvnitř skupiny v pořadí webu)."""
    if not grouped():
        return videos
    return sorted(videos, key=lambda v: -meta.rank(known.height(v), v.get('quality')))


def add_group_switch():
    add_action('[COLOR deepskyblue]Seskupit podle kvality: %s[/COLOR]' % ('zapnuto' if grouped() else 'vypnuto'),
               {'action': 'group_toggle'})


def add_video_item(site_id, v, known, stars=0, extra_ctx=None, show_site=False):
    """Jedno video ve výpisu (běžný výpis i oblíbené)."""
    label = tagged(v['title'], v, known)
    if stars:
        label = stars_label(stars) + '  ' + label
    tags = ['CZ'] if v.get('cz') else []
    if show_site:
        tags.insert(0, sites.get(site_id).NAME)
    if tags:
        label += '  [COLOR gray][%s][/COLOR]' % ', '.join(tags)
    li = xbmcgui.ListItem(label)
    thumb = v.get('thumb') or known.thumb(v['url'])
    li.setArt({'thumb': thumb or ICON, 'icon': thumb or ICON, 'poster': thumb or ICON, 'fanart': thumb or FANART})
    tag = li.getVideoInfoTag()
    tag.setTitle(label)  # skin ve výpisu ukazuje titul, ne popisek
    tag.setMediaType('video')
    if v.get('duration'):
        tag.setDuration(int(v['duration']))
    if stars:
        tag.setUserRating(int(stars))
    li.setProperty('IsPlayable', 'true')
    fav_q = {'action': 'fav_set', 'site': site_id, 'url': v['url'], 'title': v['title'], 'thumb': thumb,
             'duration': v.get('duration') or 0, 'quality': v.get('quality') or ''}
    li.addContextMenuItems([
        ('[COLOR gold]Oblíbené – hvězdičky...[/COLOR]', 'RunPlugin(%s)' % build_url(**fav_q)),
        ('Přehrát ve vybrané kvalitě', 'PlayMedia(%s)' % build_url(action='play', site=site_id, url=v['url'], ask='1')),
        ('Stáhnout', 'RunPlugin(%s)' % build_url(action='download', site=site_id, url=v['url'], title=v['title'],
                                                   thumb=thumb)),
    ] + (extra_ctx or []) + [
        ('Pozastavit / pokračovat ve stahování', 'RunPlugin(%s)' % build_url(action='download_toggle')),
        ('Zrušit stahování', 'RunPlugin(%s)' % build_url(action='download_cancel')),
    ])
    xbmcplugin.addDirectoryItem(HANDLE, build_url(action='play', site=site_id, url=v['url']), li, isFolder=False)


# --- oblíbené ---

def fav_menu():
    counts = favorites().counts()
    total = sum(counts.values())
    add_dir('[B]Všechny oblíbené[/B]  [COLOR gray](%d, nejlepší nahoře)[/COLOR]' % total,
            {'action': 'fav_list', 'stars': 0}, thumb=ICON)
    for n in (3, 2, 1):
        add_dir('%s  [COLOR gray](%d)[/COLOR]' % (stars_label(n), counts[n]), {'action': 'fav_list', 'stars': n},
                thumb=ICON)
    end_dir()
    show_grid()


def fav_list(stars=0):
    items = favorites().all(int(stars) or None)
    if not items:
        notify('Zatím tu nic není. Video přidáte v kontextovém menu: Oblíbené – hvězdičky...',
               xbmcgui.NOTIFICATION_INFO)
    else:
        add_action('[COLOR deepskyblue]Stáhnout všechna tato videa (%d)[/COLOR]' % len(items),
                   {'action': 'fav_download', 'stars': stars})
        add_group_switch()
    known = info_cache()
    for v in by_quality(items, known):
        add_video_item(v.get('site') or 'freevideo', v, known, v.get('stars', 0), show_site=True)
    end_dir(cache=False, sorts=(xbmcplugin.SORT_METHOD_VIDEO_USER_RATING, xbmcplugin.SORT_METHOD_DURATION))
    finish(missing_info(known, items))


def fav_set(params):
    fav = favorites()
    current = fav.stars_of(params['url'])
    options = ['%s  1 hvězdička' % stars_label(1), '%s  2 hvězdičky' % stars_label(2),
               '%s  3 hvězdičky' % stars_label(3)]
    if current:
        options.append('[COLOR red]Odebrat z oblíbených[/COLOR]')
    sel = xbmcgui.Dialog().select('Oblíbené: %s' % params.get('title', ''), options,
                                  preselect=current - 1 if current else -1)
    if sel < 0:
        return
    stars = 0 if sel == 3 else sel + 1
    video = {'site': params.get('site'), 'url': params['url'], 'title': params.get('title', ''),
             'thumb': params.get('thumb', ''), 'quality': params.get('quality', '')}
    try:
        video['duration'] = int(float(params.get('duration') or 0))
    except ValueError:
        pass
    fav.set(video, stars)
    notify(('Oblíbené: %s' % ('★' * stars)) if stars else 'Odebráno z oblíbených', xbmcgui.NOTIFICATION_INFO)
    xbmc.executebuiltin('Container.Refresh')


def fav_download(stars=0):
    items = favorites().all(int(stars) or None)
    if not items:
        return
    if not xbmcgui.Dialog().yesno(ADDON_NAME, 'Stáhnout všech %d oblíbených videí?' % len(items)):
        return
    downloader().enqueue([{'site': v.get('site') or 'freevideo', 'url': v['url'], 'title': v['title'],
                           'thumb': v.get('thumb', '')} for v in items])


def list_categories(site, url):
    try:
        lesbian, others = site.categories_with_lesbian_first(url)
    except common.ScraperError as exc:
        return fail_dir(str(exc))
    known, jobs = info_cache(), []
    # lesbické kategorie vždy nahoře a zvýrazněné, ostatní pod nimi
    for c, les in [(c, True) for c in lesbian] + [(c, False) for c in others]:
        label = (LES % c['title'] if les else c['title']) + \
            ('  [COLOR gray](%s)[/COLOR]' % c['count'] if c['count'] else '')
        add_dir(label, {'action': 'list', 'site': site.ID, 'url': c['url']}, thumb=c['thumb'] or preview(known, jobs, site, c['url']) or site_icon(site))
    end_dir(cache=False)
    finish(jobs)


# --- hledání ---

def load_history():
    try:
        with open(HISTORY_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return [q for q in data if isinstance(q, str)]
    except (OSError, ValueError):
        return []


def save_history(items):
    try:
        os.makedirs(PROFILE, exist_ok=True)
        with open(HISTORY_FILE, 'w', encoding='utf-8') as f:
            json.dump(items[:20], f, ensure_ascii=False)
    except OSError as exc:
        log('Nelze uložit historii hledání: %s' % exc, xbmc.LOGWARNING)


def search_menu(site):
    if site.LESBIAN_MENU and site.ID not in ('yourlesbians', 'lesbian8'):
        add_dir(LES % '[B]Hledat jen lesbické na %s...[/B]' % site.NAME, {'action': 'search', 'site': site.ID, 'les': '1'})
    add_dir('[B]Nové hledání na %s...[/B]' % site.NAME, {'action': 'search', 'site': site.ID})
    for q in load_history():
        li = xbmcgui.ListItem(q)
        li.setArt({'icon': ICON, 'thumb': ICON, 'fanart': FANART})
        li.addContextMenuItems([
            ('Smazat z historie', 'RunPlugin(%s)' % build_url(action='history_del', q=q)),
        ])
        xbmcplugin.addDirectoryItem(HANDLE, build_url(action='search', site=site.ID, q=q), li, isFolder=True)
    end_dir(cache=False)
    show_grid()


def search(site, query=None, lesbian=False):
    if not query:
        heading = ('Hledat lesbická videa na %s' if lesbian else 'Hledat na %s') % site.NAME
        query = xbmcgui.Dialog().input(heading, type=xbmcgui.INPUT_ALPHANUM).strip()
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
        if query:
            # výsledky pod vlastní URL s dotazem, aby se při návratu znovu neptal
            xbmc.executebuiltin('Container.Update(%s)' % build_url(action='search', site=site.ID, q=query,
                                                                    les='1' if lesbian else ''))
        return
    history = [q for q in load_history() if q.lower() != query.lower()]
    save_history([query] + history)
    if lesbian and not common.is_lesbian(query):
        query = '%s %s' % (query, site.LESBIAN_SEARCH)
    list_videos(site, site.search_url(query))


def history_delete(query):
    save_history([q for q in load_history() if q != query])
    xbmc.executebuiltin('Container.Refresh')


# --- stahování ---

def download_page(site, url):
    """Všechna videa ze stránky do fronty stahování (po jednom potvrzení)."""
    try:
        videos, _, _ = site.get_videos(url)
    except common.ScraperError as exc:
        notify(str(exc))
        return
    if not videos:
        notify('Na stránce nejsou žádná videa.', xbmcgui.NOTIFICATION_INFO)
        return
    rule = ''
    if downloader().quality_mode() == Downloader.EXACT_1080:
        rule = '\nStahují se jen videa v 1080p, ostatní se přeskočí.'
    if not xbmcgui.Dialog().yesno(ADDON_NAME, 'Stáhnout všech %d videí z této stránky?%s' % (len(videos), rule)):
        return
    downloader().enqueue([{'site': site.ID, 'url': v['url'], 'title': v['title'], 'thumb': v.get('thumb', '')}
                          for v in videos])


def marks():
    return Marks(PROFILE)


def downloads_menu():
    """Přehled stahování: co se stahuje, čeká, nepovedlo se a je hotové."""
    dl = downloader()
    state, now = download_state(), dl.now()
    waiting, failed, finished = dl.waiting(), dl.failed(), dl.finished()
    known = info_cache()

    def add(label, query=None, path='', item=None, ctx=()):
        thumb = (item.get('thumb') or known.thumb(item['url'])) if item else ''
        li = xbmcgui.ListItem(label)
        li.setArt({'icon': thumb or ICON, 'thumb': thumb or ICON, 'poster': thumb or ICON, 'fanart': thumb or FANART})
        tag = li.getVideoInfoTag()
        tag.setTitle(label)
        tag.setMediaType('video')
        li.addContextMenuItems([(name, 'RunPlugin(%s)' % build_url(**q)) for name, q in ctx])
        xbmcplugin.addDirectoryItem(HANDLE, path or build_url(**query), li, isFolder=False)

    if state == 'running':
        add('[COLOR yellow][B]Pozastavit stahování[/B][/COLOR]', {'action': 'download_pause'})
    elif dl.remaining():
        add('[COLOR lime][B]Pokračovat ve stahování (%d)[/B][/COLOR]' % dl.remaining(), {'action': 'download_resume'})
    if waiting:
        add('Zrušit stahování a vyprázdnit frontu', {'action': 'download_cancel'})
    if finished or failed:
        add('Vyčistit hotová a nestažená ze seznamu [COLOR gray](soubory zůstanou)[/COLOR]', {'action': 'downloads_clear'})
    if not (waiting or failed or finished):
        add('Nic se nestahuje a nic nečeká.', {'action': 'downloads_refresh'})
    for n, i in enumerate(waiting):
        title, ctx = i.get('title') or i['url'], [('Odebrat ze seznamu', {'action': 'download_remove', 'url': i['url']})]
        if n == 0 and state:
            word = 'STAHUJE SE' if state == 'running' else 'POZASTAVENO'
            label = '[COLOR yellow]%s %d %%[/COLOR]  %s' % (word, now.get('pct', 0), now.get('text') or title)
            add(label, {'action': 'download_toggle'}, item=i)
        else:
            add('[COLOR gray]ČEKÁ[/COLOR]  %s' % tagged(title, i, known), {'action': 'downloads_refresh'}, item=i, ctx=ctx)
    for i in failed:
        word = '[COLOR orange]PŘESKOČENO[/COLOR]' if i.get('skipped') else '[COLOR red]NESTAŽENO[/COLOR]'
        add('%s  %s  [COLOR gray](%s – kliknutím stáhnout%s)[/COLOR]' % (
            word, tagged(i.get('title') or i['url'], i, known), i.get('error', '')[:80],
            ' v dostupné kvalitě' if i.get('skipped') else ' znovu'),
            {'action': 'download_retry', 'url': i['url']}, item=i,
            ctx=[('Odebrat ze seznamu', {'action': 'download_remove', 'url': i['url']})])
    for i in reversed(finished):
        add('[COLOR lime]STAŽENO[/COLOR]  %s' % saved_label(i.get('title') or i['url'], i['path']), path=i['path'], item=i)
    end_dir(cache=False)
    finish(missing_info(known, waiting + failed))


def saved_label(title, path):
    height = meta.height_in_name(path)
    return tagged(title, {'url': path, 'quality': '%dp' % height if height else ''}, info_cache())


VIDEO_EXT = ('.mp4', '.ts', '.mkv', '.avi', '.m4v', '.webm', '.mov')


def library():
    """Stažená videa ze složky; náhled si Kodi vytvoří přímo ze souboru."""
    folder = downloader().folder(ask=False)
    names = [n for n in (xbmcvfs.listdir(folder)[1] if folder else []) if n.lower().endswith(VIDEO_EXT)]
    if not names:
        notify('Ve složce zatím nejsou žádná videa.', xbmcgui.NOTIFICATION_INFO)
    for name in sorted(names, key=str.lower):
        path = join_path(folder, name)
        label = saved_label(re.sub(r'( \[\d+p\])?\.\w+$', '', name), path)
        li = xbmcgui.ListItem(label)
        thumb = 'image://video@%s/' % quote(path, safe='')
        li.setArt({'icon': thumb, 'thumb': thumb, 'poster': thumb, 'fanart': FANART})
        tag = li.getVideoInfoTag()
        tag.setTitle(label)
        tag.setMediaType('video')
        li.setProperty('IsPlayable', 'true')
        xbmcplugin.addDirectoryItem(HANDLE, path, li, isFolder=False)
    if folder:
        add_dir('Otevřít složku', {'action': 'library_folder'})
    end_dir(cache=False)
    show_grid()


def on_screen():
    """Je pořád otevřený tento výpis?"""
    return xbmc.getInfoLabel('Container.FolderPath') == sys.argv[0] + sys.argv[2]


def show_grid():
    """Přepne výpis na mřížku s velkými náhledy (skiny odvozené od Estuary; jde vypnout v nastavení)."""
    if ADDON.getSetting('grid_view') == 'false':
        return
    monitor = xbmc.Monitor()
    tries = 0
    for _ in range(40):  # počkat, až Kodi výpis opravdu zobrazí, jinak by se přepnulo předchozí menu
        if monitor.waitForAbort(0.2):
            return
        if not on_screen() or xbmc.getCondVisibility('Container.IsUpdating'):
            if tries:
                return  # uživatel mezitím odešel jinam
            continue
        # první přepnutí se při otevírání okna může ztratit, proto se ověřuje a zopakuje
        if xbmc.getCondVisibility('Control.IsVisible(500)') or tries >= 4:
            return
        xbmc.executebuiltin('Container.SetViewMode(500)')
        tries += 1


def finish(jobs):
    """Po zobrazení výpisu přepne mřížku a na pozadí doplní chybějící kvalitu a náhledy."""
    show_grid()
    if not jobs or ADDON.getSetting('detect_quality') == 'false':
        return
    monitor = xbmc.Monitor()
    if not info_cache().resolve(jobs, lambda: on_screen() and not monitor.abortRequested()):
        return
    while xbmc.getCondVisibility('System.HasActiveModalDialog'):  # nerušit otevřenou nabídku
        if monitor.waitForAbort(0.5):
            return
    if on_screen():
        xbmc.executebuiltin('Container.Refresh')  # další spuštění případně doplní zbytek


def mark_label(marked, title):
    return ('[COLOR lime]■[/COLOR]  ' if marked else '□  ') + title


def select_page(site, url):
    """Stránka výpisu pro zaškrtávání (z paměti, nebo znovu z webu)."""
    page = marks().page(url)
    if page is None:
        page = marks().save_page(url, *site.get_videos(url))
    return page


def select_videos(site, url, page_no=1):
    """Výpis s náhledy, kde kliknutí video zaškrtne / odškrtne."""
    try:
        page = select_page(site, url)
    except common.ScraperError as exc:
        return fail_dir(str(exc))
    marked, known = marks().urls(), info_cache()
    add_action('[COLOR lime][B]Stáhnout označené (%d)[/B][/COLOR]' % len(marked), {'action': 'mark_download'})
    add_action('Označit / odznačit celou stránku', {'action': 'mark_page', 'site': site.ID, 'url': url})
    add_action('Zrušit všechna označení', {'action': 'mark_clear'})
    add_group_switch()
    for v in by_quality(page['videos'], known):
        label = mark_label(v['url'] in marked, tagged(v['title'], v, known))
        li = xbmcgui.ListItem(label)
        thumb = v.get('thumb') or known.thumb(v['url']) or ICON
        li.setArt({'thumb': thumb, 'icon': thumb, 'poster': thumb, 'fanart': thumb})
        tag = li.getVideoInfoTag()
        tag.setTitle(label)
        tag.setMediaType('video')
        if v.get('duration'):
            tag.setDuration(int(v['duration']))
        li.addContextMenuItems([('Přehrát ukázku', 'PlayMedia(%s)' % build_url(action='play', site=site.ID, url=v['url']))])
        xbmcplugin.addDirectoryItem(HANDLE, build_url(action='mark', site=site.ID, url=v['url'], title=v['title'],
                                                      thumb=v.get('thumb') or ''), li,
                                    isFolder=False)
    if page['next']:
        add_dir('[B]Další >>[/B]  (strana %d)' % (page_no + 1),
                {'action': 'select', 'site': site.ID, 'url': page['next'], 'page': page_no + 1})
    end_dir(cache=False)
    finish(missing_info(known, page['videos'], site))


def mark_download():
    items = marks().items()
    if not items:
        notify('Nejdřív zaškrtněte nějaká videa.', xbmcgui.NOTIFICATION_INFO)
        return
    downloader().enqueue(items, on_added=mark_clear)


def mark_clear():
    marks().clear()
    xbmc.executebuiltin('Container.Refresh')


# --- přehrávání ---

def kodi_path(stream):
    headers = stream.get('headers') or {}
    if not headers:
        return stream['url']
    return stream['url'] + '|' + '&'.join('%s=%s' % (k, quote(v, safe='')) for k, v in headers.items())


def play(site, url, ask=False):
    try:
        streams, info = site.get_streams(url)
    except common.ScraperError as exc:
        notify(str(exc))
        xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
        return
    if not streams:
        notify('Video nemá dostupný stream (možná bylo smazáno).')
        xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
        return
    try:
        q_index = int(ADDON.getSetting('quality') or 0)
    except ValueError:
        q_index = 0
    if ask or q_index >= len(QUALITY_VALUES):
        labels = ['%s  [COLOR gray]%s[/COLOR]' % ('%dp' % s['height'] if s['height'] else 'neznámá',
                                                  s['type'].upper()) for s in streams]
        sel = xbmcgui.Dialog().select('Vyber kvalitu', labels)
        if sel < 0:
            xbmcplugin.setResolvedUrl(HANDLE, False, xbmcgui.ListItem())
            return
        stream = streams[sel]
    else:
        stream = common.pick_stream(streams, QUALITY_VALUES[q_index])
    log('Přehrávám %s (%dp, %s)' % (stream['url'], stream['height'], stream['type']))
    li = xbmcgui.ListItem(info.get('title', ''), path=kodi_path(stream))
    li.setMimeType('application/vnd.apple.mpegurl' if stream['type'] == 'hls' else 'video/mp4')
    li.setContentLookup(False)
    tag = li.getVideoInfoTag()
    tag.setTitle(info.get('title', ''))
    tag.setPlot(info.get('plot', ''))
    tag.setMediaType('video')
    if info.get('thumb'):
        li.setArt({'thumb': info['thumb'], 'fanart': info['thumb']})
    xbmcplugin.setResolvedUrl(HANDLE, True, li)


def router(paramstring):
    params = dict(parse_qsl(paramstring))
    action = params.get('action')
    site = sites.get(params.get('site'))  # starší odkazy bez 'site' patří FreeVideo.cz
    log('Akce: %s' % (params or 'hlavní menu'), xbmc.LOGDEBUG)
    if action is None:
        main_menu()
    elif action == 'site':
        site_menu(site, params.get('sub'))
    elif action == 'sections':  # zpětná kompatibilita 1.x
        site_menu(sites.get('freevideo'), 'sections')
    elif action == 'section':
        site_menu(sites.get('freevideo'), params.get('path'))
    elif action == 'list':
        list_videos(site, params['url'], int(params.get('page', 1)))
    elif action == 'categories':
        list_categories(site, params['url'])
    elif action == 'search_menu':
        search_menu(site)
    elif action == 'search':
        search(site, params.get('q'), params.get('les') == '1')
    elif action == 'fav_menu':
        fav_menu()
    elif action == 'fav_list':
        fav_list(params.get('stars', 0))
    elif action == 'fav_set':
        fav_set(params)
    elif action == 'fav_download':
        fav_download(params.get('stars', 0))
    elif action == 'lesbian_all':
        lesbian_all()
    elif action == 'history_del':
        history_delete(params.get('q', ''))
    elif action == 'download':
        downloader().enqueue([{'site': site.ID, 'url': params['url'], 'title': params.get('title', ''),
                               'thumb': params.get('thumb', '')}])
    elif action == 'select':
        select_videos(site, params['url'], int(params.get('page', 1)))
    elif action == 'mark':
        marks().toggle({'site': site.ID, 'url': params['url'], 'title': params.get('title', ''),
                        'thumb': params.get('thumb', '')})
        xbmc.executebuiltin('Container.Refresh')
    elif action == 'mark_page':
        marks().toggle_all([{'site': site.ID, 'url': v['url'], 'title': v['title'], 'thumb': v.get('thumb', '')}
                            for v in select_page(site, params['url'])['videos']])
        xbmc.executebuiltin('Container.Refresh')
    elif action == 'mark_clear':
        mark_clear()
    elif action == 'mark_download':
        mark_download()
    elif action == 'download_page':
        download_page(site, params['url'])
    elif action == 'download_cancel':
        count = downloader().queued()
        if count and not xbmcgui.Dialog().yesno('Video FREE', 'Zrušit stahování a vyprázdnit frontu (%d videí)?' % count):
            return
        downloader().cancel()
        xbmc.executebuiltin('Container.Refresh')
    elif action == 'group_toggle':
        ADDON.setSetting('group_quality', 'false' if grouped() else 'true')
        xbmc.executebuiltin('Container.Refresh')
    elif action == 'library':
        library()
    elif action == 'library_folder':
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
        xbmc.executebuiltin('Container.Update(%s)' % downloader().folder(ask=False))
    elif action == 'downloads':
        downloads_menu()
    elif action == 'downloads_refresh':
        xbmc.executebuiltin('Container.Refresh')
    elif action == 'downloads_clear':
        downloader().clear_lists()
        xbmc.executebuiltin('Container.Refresh')
    elif action == 'download_remove':
        downloader().remove(params['url'])
        xbmc.executebuiltin('Container.Refresh')
    elif action == 'download_retry':
        downloader().retry(params['url'])
        xbmc.executebuiltin('Container.Refresh')
    elif action == 'download_folder':
        downloader().change_folder()
        xbmc.executebuiltin('Container.Refresh')
    elif action == 'download_pause':
        downloader().pause()
        xbmc.executebuiltin('Container.Refresh')
    elif action == 'download_resume':
        xbmc.executebuiltin('Container.Refresh')
        downloader().resume()
    elif action == 'download_toggle':
        if download_state() == 'running':
            downloader().pause()
            xbmc.executebuiltin('Container.Refresh')
        else:
            xbmc.executebuiltin('Container.Refresh')
            downloader().resume()
    elif action == 'play':
        play(site, params['url'], params.get('ask') == '1')
    else:
        log('Neznámá akce: %s' % action, xbmc.LOGWARNING)
        main_menu()


if __name__ == '__main__':
    try:
        router(sys.argv[2][1:] if len(sys.argv) > 2 else '')
    except Exception as exc:  # poslední záchrana, ať Kodi nezamrzne na výpisu
        import traceback
        log('Neočekávaná chyba: %s\n%s' % (exc, traceback.format_exc()), xbmc.LOGERROR)
        notify('Neočekávaná chyba: %s' % exc)
