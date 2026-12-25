# Offline tests of "Set watched" / "Unset watched" in the favourites (hosts/hostfavourites.py) for the lists of the
# host behind a favourite: the folder rows of a host without own season / series setters, the folders above a marked
# row, and a folder marked from the menu that is opened afterwards. The watched helper and the folder mix-in are the
# real ones, Enigma2 is stubbed.
import ast
import importlib.util
import os
import sys
import types

import pytest

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "IPTVPlayer")
PKG = "Plugins.Extensions.IPTVPlayer"
METHODS = ("_getRawGuestHost", "_getGuestParentState", "_syncGuestParentFavoriteState", "_propagateItemWatchedState",
           "_setGuestFolderWatchedState", "performCustomAction", "_createViewedFile")


class RetHost(object):
    OK, ERROR, NOT_IMPLEMENTED = "OK", "ERROR", "NOT_IMPLEMENTED"

    def __init__(self, status, value=None):
        self.status, self.value = status, value


class Row(object):
    def __init__(self):
        self.isWatched = self.isStarted = False


class CBaseHostClass(object):
    def _add(self, params, kind):
        params["type"] = kind
        self.currList.append(params)

    def addDir(self, params):
        self._add(params, "category")

    def addVideo(self, params):
        self._add(params, "video")


class CHostBase(object):
    def performCustomAction(self, _privateData):
        return RetHost(RetHost.NOT_IMPLEMENTED, [])


def _mkdirs(path):
    os.makedirs(path, exist_ok=True)
    return True


def _rm(path):
    try:
        os.remove(path)
        return True
    except OSError:
        return False


def _write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return True


@pytest.fixture
def env(tmp_path):
    saved = dict(sys.modules)

    def stub(name, **attrs):
        mod = types.ModuleType(name)
        mod.__dict__.update(attrs)
        sys.modules[name] = mod

    def watchedDir(name=""):
        return str(tmp_path).replace(os.sep, "/") + "/" + name

    def load(name):
        spec = importlib.util.spec_from_file_location("%s.tools.%s" % (PKG, name), os.path.join(ROOT, "tools", name + ".py"))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        return mod

    for name in ("Plugins", "Plugins.Extensions", PKG, PKG + ".tools", PKG + ".components", PKG + ".p2p3", "Tools", "Components"):
        stub(name)
    option = types.SimpleNamespace(value=True)
    stub("Components.config", config=types.SimpleNamespace(plugins=types.SimpleNamespace(iptvplayer=types.SimpleNamespace(favourites_use_watched_flag=option))))
    stub("Tools.Directories", fileExists=os.path.isfile)

    def printExc(*_args):
        raise  # noqa: PLE0704 - an error the plugin would only log fails the test

    stub(PKG + ".tools.iptvtools", printDBG=lambda *a: None, printExc=printExc, GetWatchedDir=watchedDir, mkdirs=_mkdirs, rm=_rm, AtomicWriteText=_write)
    stub(PKG + ".components.iptvplayerinit", TranslateTXT=lambda t: t)
    stub(PKG + ".components.iptvchoicebox", IPTVChoiceBoxItem=object)
    stub(PKG + ".components.ihost", RetHost=RetHost, CDisplayListItem=object, CBaseHostClass=CBaseHostClass, CHostBase=CHostBase)
    stub(PKG + ".p2p3.manipulateStrings", ensure_binary=lambda t: t.encode("utf-8") if isinstance(t, str) else t)
    helper = load("iptvwatchedhelper")
    load("iptvwatchedhostmixin")
    mixin = load("iptvwatchedfoldermixin")

    with open(os.path.join(ROOT, "hosts", "hostfavourites.py"), encoding="utf-8") as f:
        cls = [n for n in ast.parse(f.read()).body if isinstance(n, ast.ClassDef) and n.name == "IPTVHost"][0]
    cls.body = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in METHODS]
    cls.bases = []
    ns = {"RetHost": RetHost, "printExc": printExc, "printDBG": lambda *a: None, "rm": _rm, "mkdirs": _mkdirs, "GetWatchedDir": watchedDir}
    exec(compile(ast.Module(body=[cls], type_ignores=[]), "hostfavourites.py", "exec"), ns)

    class Site(mixin.GenericFolderWatchedScraperMixin, CBaseHostClass):
        # series -> seasons -> episodes
        def __init__(self):
            self.watchedHelper = helper.IPTVWatchedHelper("site")
            self.wfInitFolderCache()
            self.currItem, self.currList = {}, []

        def _getWatchedKeyForItem(self, cItem):
            return cItem.get("url", "")

        def show(self, currItem, rows):
            self.currItem, self.currList = currItem, []
            for row in rows:
                (self.addVideo if row["category"] == "video" else self.addDir)(dict(row))

    class PlainGuest(CHostBase):
        # a host wrapper with the watched helper, without own setters and without the folder mix-in's menu action
        def __init__(self, site):
            self.host, self.watchedHelper, self.listOfprevList = site, site.watchedHelper, []

        def getCurrentList(self):
            return RetHost(RetHost.OK, [Row() for _row in self.host.currList])

    class MixinGuest(mixin.GenericFolderWatchedHostMixin, PlainGuest):
        getCurrentList = PlainGuest.getCurrentList

    def favourites(guestClass):
        fav = ns["IPTVHost"]()
        guest = guestClass(Site())
        fav.host = types.SimpleNamespace(isQuestMode=lambda: True, getCurrentGuestHost=lambda: guest)
        fav.useWatchedFlag, fav.refreshAfterWatchedFlagChange, fav.cachedRet = True, False, None
        return fav, guest

    yield types.SimpleNamespace(favourites=favourites, guests={"plain": PlainGuest, "mixin": MixinGuest}, hashOf=lambda key: ("site", helper.IPTVWatchedHelper("site")._hashString(key)))
    for name in set(sys.modules) - set(saved):
        del sys.modules[name]
    sys.modules.update(saved)


SERIES = {"category": "list_seasons", "url": "series"}
SEASONS = [{"category": "list_episodes", "url": "season1"}, {"category": "list_episodes", "url": "season2"}]
EPISODES = [{"category": "video", "url": "e1"}, {"category": "video", "url": "e2"}]


def _open(fav, guest, currItem, rows):
    guest.host.show(currItem, rows)
    ret = guest.getCurrentList()
    guest.watchedHelper._lastRet = ret
    fav.cachedRet = fav._syncGuestParentFavoriteState(ret)


def _toggleFolder(fav, guest, index, action):
    row = guest.host.currList[index]
    return fav.performCustomAction({"action": action, "guest_parent_category": row["category"], "guest_item_index": index, "guest_item": row,
                                    "watched_key": row["url"]})


@pytest.mark.parametrize("kind", ("plain", "mixin"))
def test_folder_of_a_host_without_setters_can_be_marked(env, kind):
    fav, guest = env.favourites(env.guests[kind])
    state = guest.watchedHelper.getWatchedState
    _open(fav, guest, SERIES, SEASONS)
    ret = _toggleFolder(fav, guest, 0, "set_watched_flag")
    assert (ret.status, ret.value) == (RetHost.OK, ["refresh"])
    assert (state("season1"), state("season2"), state("series")) == ("watched", "none", "started")
    assert fav.cachedRet.value[0].isWatched and not fav.cachedRet.value[1].isWatched
    assert _toggleFolder(fav, guest, 1, "set_watched_flag").status == RetHost.OK
    assert state("series") == "watched"
    assert _toggleFolder(fav, guest, 0, "unset_watched_flag").status == RetHost.OK
    assert (state("season1"), state("series")) == ("none", "started")
    assert not fav.cachedRet.value[0].isWatched


def test_marked_episode_updates_its_season_and_series(env):
    fav, guest = env.favourites(env.guests["plain"])
    state = guest.watchedHelper.getWatchedState
    _open(fav, guest, SERIES, SEASONS[:1])
    _open(fav, guest, SEASONS[0], EPISODES)
    for index, key in enumerate(("e1", "e2")):
        assert fav.performCustomAction({"action": "set_watched_flag", "item_index": index, "hash_data": env.hashOf(key)}).status == RetHost.OK
    assert (state("e1"), state("season1"), state("series")) == ("watched", "watched", "watched")
    assert fav.performCustomAction({"action": "unset_watched_flag", "item_index": 1, "hash_data": env.hashOf("e2")}).status == RetHost.OK
    assert (state("season1"), state("series")) == ("started", "started")


def test_opening_a_marked_folder_keeps_its_mark(env):
    fav, guest = env.favourites(env.guests["plain"])
    state = guest.watchedHelper.getWatchedState
    guest.watchedHelper.markItemWatched({}, "season1")
    _open(fav, guest, SEASONS[0], EPISODES)
    assert state("season1") == "watched"
    # an episode marked in the host itself still counts when the season is opened from the favourites
    guest.watchedHelper.unmarkItemWatched({}, "season1")
    guest.watchedHelper.markItemWatched({}, "e1")
    _open(fav, guest, SEASONS[0], EPISODES)
    assert state("season1") == "started"
