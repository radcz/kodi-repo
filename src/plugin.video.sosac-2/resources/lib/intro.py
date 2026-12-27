# -*- coding: utf-8 -*-
"""Přeskočení úvodu (znělky) seriálu.

Uživatel jednou označí začátek a konec úvodu tlačítkem v ovládání přehrávače.
Čas platí pro celou řadu seriálu a u dalších dílů se v té době nabídne tlačítko
"Přeskočit úvod". Nic se nepřeskakuje samo.
"""
import json, os, re, time
import xbmc, xbmcaddon, xbmcgui, xbmcvfs

ADDON_ID = 'plugin.video.sosac-2'
HOME = 10000
NOW = "sosac_now"            # co Sosac právě přehrává: [[adresa, název], ...]
AVAILABLE = "sosac_intro"    # "1" = přehrává se díl seriálu (tlačítko v ovládání přehrávače)
LABEL = "sosac_intro_label"  # popisek tlačítka
COMMAND = "sosac_intro_cmd"  # tlačítko nastaví "1", služba si to vyzvedne

MIN_LENGTH = 5
MAX_LENGTH = 300
OFFER_REPEAT = 3             # když nabídku zavře jiné okno, zkusí se znovu nejvýš třikrát


# --- čistá logika -----------------------------------------------------------

def series_key(title):
    """'One Tree Hill -- Díl - 05x01' -> 'one tree hill|5'; film -> None"""
    m = re.match(r'^(.+) - (\d+)x(\d+)$', (title or "").strip())
    if not m :
        return None
    name = re.sub(r'\s+', ' ', m.group(1).split(" -- ")[0]).strip().lower()
    return "%s|%d" % (name, int(m.group(2))) if name else None


def find_key(items, playing) :
    for url, title in items or [] :
        if url and playing and url.split("|")[0] == playing.split("|")[0] :
            return series_key(title)
    return None


def clock(sec) :
    sec = int(sec)
    h, m, s = sec // 3600, sec % 3600 // 60, sec % 60
    return "%d:%02d:%02d" % (h, m, s) if h else "%d:%02d" % (m, s)


def should_offer(marker, pos) :
    return bool(marker) and marker[0] <= pos < marker[1] - 2


def mark_position(pos, osd) :
    """Čas, ve kterém uživatel otevřel ovládání (než dojede na tlačítko, video běží dál).
    osd = (pozice, čas otevření) nebo None; po přetočení platí aktuální pozice."""
    if osd :
        elapsed = time.time() - osd[1]
        if -1 <= pos - osd[0] <= elapsed + 2 and elapsed < 20 :
            return osd[0]
    return pos


def load(path) :
    try :
        with open(path, "r", encoding="utf-8") as f :
            data = json.load(f)
        return {k : [int(v[0]), int(v[1])] for k, v in data.items() if int(v[1]) > int(v[0]) >= 0}
    except Exception :
        return {}


def save(path, data) :
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f :
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


# --- volají přehrávače ------------------------------------------------------

def announce(url, title, append=False) :
    try :
        window = xbmcgui.Window(HOME)
        items = []
        if append :
            try : items = json.loads(window.getProperty(NOW))
            except ValueError : items = []
        items.append([url, title])
        window.setProperty(NOW, json.dumps(items[-40:]))
    except Exception as e :
        xbmc.log("Sosac intro: %s" % e, xbmc.LOGWARNING)


# --- tlačítko přes video ----------------------------------------------------

class SkipDialog(xbmcgui.WindowDialog) :
    def __init__(self, label, media) :
        super().__init__()
        self.done = False
        self.skip = False
        # souřadnice 1280x720, nad lištou přehrávače
        self.button = xbmcgui.ControlButton(960, 500, 290, 60, label,
            focusTexture=os.path.join(media, "skip_button.png"),
            noFocusTexture=os.path.join(media, "skip_button.png"),
            alignment=6, textColor="FFFFFFFF", focusedColor="FFFFFFFF")
        self.addControl(self.button)
        self.setFocus(self.button)

    def finish(self, skip) :
        if not self.done :
            self.skip = skip
            self.done = True
            self.close()

    def onControl(self, control) :
        if control.getId() == self.button.getId() :
            self.finish(True)

    def onAction(self, action) :
        num = action.getId()
        if num in (7, 100) :                      # OK / klik řeší onControl
            return
        if num in (107, 0) :                      # pohyb myší
            return
        if num == 12 :
            xbmc.executebuiltin("PlayerControl(Play)")
            return
        self.finish(False)                        # cokoli jiného nabídku zavře
        if num == 13 :
            xbmc.executebuiltin("PlayerControl(Stop)")
        elif num in (1, 2, 3, 4) :                # šipky: rovnou ovládání přehrávače
            xbmc.executebuiltin("ActivateWindow(videoosd)")


# --- služba -----------------------------------------------------------------

class Watcher :
    def __init__(self) :
        self.addon = xbmcaddon.Addon(ADDON_ID)
        profile = xbmcvfs.translatePath(self.addon.getAddonInfo("profile"))
        self.path = os.path.join(profile, "intro.json")
        self.media = os.path.join(xbmcvfs.translatePath(self.addon.getAddonInfo("path")), "resources", "images")
        self.window = xbmcgui.Window(HOME)
        self.player = xbmc.Player()
        self.dialog = None
        self.reset()

    def tr(self, num, *args) :
        text = self.addon.getLocalizedString(num)
        return text % args if args else text

    def notify(self, text, ms=6000) :
        xbmcgui.Dialog().notification("Sosac", text, os.path.join(self.media, "icon.png"), ms, False)

    def close_dialog(self) :
        dialog, self.dialog = self.dialog, None
        if dialog and not dialog.done :
            dialog.done = True
            dialog.close()

    def reset(self) :
        self.close_dialog()
        self.file = None
        self.key = None
        self.marker = None
        self.start = None      # rozdělané značení
        self.offers = 0
        self.osd = None
        for name in (AVAILABLE, LABEL, COMMAND) :
            self.window.clearProperty(name)

    def label(self) :
        if self.start is not None : text = self.tr(30476)
        elif self.marker : text = self.tr(30477, "%s - %s" % (clock(self.marker[0]), clock(self.marker[1])))
        else : text = self.tr(30475)
        self.window.setProperty(LABEL, text)

    def store(self, marker) :
        data = load(self.path)
        data.pop(self.key, None)
        if marker :
            data[self.key] = marker
        save(self.path, data)
        self.marker = marker
        self.start = None

    def pressed(self, pos) :
        if self.marker and self.start is None :
            choice = xbmcgui.Dialog().select(self.tr(30477, "%s - %s" % (clock(self.marker[0]), clock(self.marker[1]))),
                                             [self.tr(30478), self.tr(30479), self.tr(30480)])
            if choice == 0 :
                self.offers = OFFER_REPEAT
                self.player.seekTime(float(self.marker[1]))
            elif choice == 1 :
                self.store(None)
                self.notify(self.tr(30475))
            elif choice == 2 :
                self.store(None)
                self.notify(self.tr(30484))
            return
        if self.start is None or pos < self.start + MIN_LENGTH :
            self.start = pos
            self.notify(self.tr(30481, clock(pos)))
        elif pos > self.start + MAX_LENGTH :
            self.start = pos
            self.notify(self.tr(30483, clock(pos)))
        else :
            self.store([int(self.start), int(pos)])
            self.offers = OFFER_REPEAT           # tenhle díl už úvod má za sebou
            self.notify(self.tr(30482, "%s - %s" % (clock(self.marker[0]), clock(self.marker[1]))))

    def tick(self) :
        """Vrací, za kolik sekund se má zavolat znovu."""
        try :
            if not self.player.isPlayingVideo() :
                if self.file : self.reset()
                return 1
            playing = self.player.getPlayingFile()
            pos = self.player.getTime()
        except RuntimeError :                    # video zrovna končí nebo začíná
            return 1
        if playing != self.file :
            try : items = json.loads(self.window.getProperty(NOW))
            except ValueError : items = []
            self.reset()
            self.file = playing
            self.key = find_key(items, playing)
            if self.key :
                self.marker = load(self.path).get(self.key)
                self.window.setProperty(AVAILABLE, "1")
                self.label()
        if not self.key :
            return 1

        if xbmc.getCondVisibility("Window.IsVisible(videoosd)") :
            if not self.osd : self.osd = (pos, time.time())
        elif not self.window.getProperty(COMMAND) :
            self.osd = None
        if self.window.getProperty(COMMAND) :
            self.window.clearProperty(COMMAND)
            xbmc.executebuiltin("Dialog.Close(videoosd,true)")
            self.pressed(mark_position(pos, self.osd))
            self.osd = None
            self.label()
            return 0.2

        if self.dialog :
            if self.dialog.done :
                skip = self.dialog.skip
                self.dialog = None
                self.offers = OFFER_REPEAT
                if skip :
                    self.player.seekTime(float(self.marker[1]))
            elif not should_offer(self.marker, pos) :
                self.close_dialog()
        elif self.offers < OFFER_REPEAT and self.start is None and should_offer(self.marker, pos) :
            # jen nad celoobrazovkovým videem, ne přes jiné okno
            if xbmc.getCondVisibility("Window.IsActive(fullscreenvideo) + !System.HasActiveModalDialog") :
                self.offers += 1
                self.dialog = SkipDialog(self.tr(30485), self.media)
                self.dialog.show()
        return 0.2
