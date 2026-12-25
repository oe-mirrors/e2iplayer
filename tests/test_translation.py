# Offline test of the plugin's _() (IPTVPlayer/__init__.py) with real gettext files: which catalogue a text comes from,
# a change of the language while Enigma2 runs, and that the language folders are not searched for every text.
import gettext
import importlib.util
import os
import struct
import sys
import types

import pytest

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "IPTVPlayer")


def _writeMo(path, texts):
    texts = dict(texts)
    texts[''] = 'Content-Type: text/plain; charset=UTF-8\n'
    items = sorted((key.encode('utf-8'), value.encode('utf-8')) for key, value in texts.items())
    keys = values = b''
    table = []
    for key, value in items:
        table.append((len(key), len(keys), len(value), len(values)))
        keys += key + b'\0'
        values += value + b'\0'
    start = 28 + 16 * len(items)
    data = struct.pack('<7I', 0x950412de, 0, len(items), 28, 28 + 8 * len(items), 0, start)
    data += b''.join(struct.pack('<2I', keyLen, start + keyPos) for keyLen, keyPos, _len, _pos in table)
    data += b''.join(struct.pack('<2I', valueLen, start + len(keys) + valuePos) for _len, _pos, valueLen, valuePos in table)
    path.parent.mkdir(parents=True)
    path.write_bytes(data + keys + values)


@pytest.fixture
def plugin(tmp_path, monkeypatch):
    locale = tmp_path / 'Extensions' / 'IPTVPlayer' / 'locale'
    _writeMo(locale / 'de' / 'LC_MESSAGES' / 'IPTVPlayer.mo', {'Download': 'Herunterladen', 'Action': 'Action'})
    _writeMo(locale / 'pl' / 'LC_MESSAGES' / 'IPTVPlayer.mo', {'Download': 'Pobierz'})
    for name in ('Components', 'Tools'):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setitem(sys.modules, 'Components.Language', types.ModuleType('Components.Language'))
    sys.modules['Components.Language'].language = types.SimpleNamespace(addCallback=lambda fnc: None)
    directories = types.ModuleType('Tools.Directories')
    directories.SCOPE_PLUGINS, directories.SCOPE_CONFIG = 'plugins', 'config'
    directories.resolveFilename = lambda scope, name='': os.path.join(str(tmp_path), name)
    monkeypatch.setitem(sys.modules, 'Tools.Directories', directories)
    monkeypatch.setitem(sys.modules, 'enigma', types.ModuleType('enigma'))
    for name in ('LC_ALL', 'LC_MESSAGES', 'LANG'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('LANGUAGE', 'de')
    spec = importlib.util.spec_from_file_location('iptvplayer_init_under_test', os.path.join(ROOT, '__init__.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.gettext = {'Action': 'Aktion', 'Yes': 'Ja'}.get
    return module


def test_own_catalogue_first(plugin):
    assert plugin._('Download') == 'Herunterladen'
    assert plugin._('Action') == 'Action'   # the same as in English on purpose, not Enigma2's "Aktion"
    assert plugin._('Yes') == 'Ja'


def test_language_change(plugin, monkeypatch):
    assert plugin._('Download') == 'Herunterladen'
    monkeypatch.setenv('LANGUAGE', 'pl')
    assert plugin._('Download') == 'Pobierz' and plugin._('Action') == 'Aktion'
    monkeypatch.setenv('LANGUAGE', 'en')
    plugin.gettext = lambda text: text
    assert plugin._('Download') == 'Download'


def test_language_folders_are_searched_once(plugin, monkeypatch):
    searches = []
    find = gettext.find
    monkeypatch.setattr(gettext, 'find', lambda *args, **kwargs: searches.append(1) or find(*args, **kwargs))
    monkeypatch.setenv('LANGUAGE', 'en')
    plugin.gettext = lambda text: text
    for _round in range(20):
        plugin._('Download')
    assert len(searches) == 1
