# -*- coding: utf-8 -*-
"""Hledání filmu nebo dílu v doplňku Hlemist.kino, když v Sosacu není nebo nejde přehrát."""
from urllib.parse import urlencode
import xbmc

HLEMIST = 'plugin.video.hlemistkino'


def installed() :
    return bool(xbmc.getCondVisibility('System.AddonIsEnabled(%s)' % HLEMIST))


def first(names) :
    """Název z API: text, nebo seznam názvů."""
    if isinstance(names, (list, tuple)) :
        names = names[0] if names else ""
    return str(names or "").strip()


def _url(**args) :
    return "plugin://%s/?%s" % (HLEMIST, urlencode(args))


def movie_url(title, year="") :
    year = str(year or "")
    if len(year) == 4 and year.isdigit() :
        # název + rok: Hlemist najde přesný film v TMDb a rovnou ukáže zdroje
        return _url(action="movie_search", section="movies", q=title, from_tv="1", tv_year=year)
    return _url(action="movie_search", section="movies", q=title)


def series_url(title) :
    return _url(action="series_search", section="series", q=title)


def episode_url(title, season, episode) :
    code = "S%02dE%02d" % (int(season), int(episode))
    return _url(action="search", section="series", q="%s %s" % (title, code), name="%s %s" % (title, code),
                show_name=title, season=int(season), episode=int(episode))


def item_url(item) :
    """Adresa hledání pro film nebo díl z API Sosacu."""
    title = first(item["n"]["cs"])
    if item.get("ep") and item.get("s") :
        return episode_url(title, item["s"], item["ep"])
    return movie_url(title, item.get("y"))


def go(url) :
    return 'Container.Update("%s")' % url
