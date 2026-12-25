# Offline test of the list font (components/skinchrome.py listFont / listRowHeight): the tier default, the
# Enigma2 skin's "iptvlistitem" alias and the "List font size" option. Enigma2 is stubbed.
import ast
import importlib.util
import os
import sys
import types

import pytest

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "IPTVPlayer")


def _stubModule(name, **attrs):
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    sys.modules[name] = mod
    return mod


@pytest.fixture
def chrome():
    saved = dict(sys.modules)
    size = types.SimpleNamespace(width=lambda: 1920, height=lambda: 1080)
    _stubModule("enigma", getDesktop=lambda n: types.SimpleNamespace(size=lambda: size))
    skin = _stubModule("skin", fonts={})
    option = types.SimpleNamespace(list_font_size=types.SimpleNamespace(value='normal'))
    _stubModule("Components")
    _stubModule("Components.config", config=types.SimpleNamespace(plugins=types.SimpleNamespace(iptvplayer=option)))
    spec = importlib.util.spec_from_file_location("skinchrome_under_test", os.path.join(ROOT, "components", "skinchrome.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module._option = option
    module._skin = skin
    yield module
    sys.modules.clear()
    sys.modules.update(saved)


def test_tier_defaults(chrome):
    assert chrome.listFont(1280) == ("Regular", 18, 35, 0)
    assert chrome.listFont(1920) == ("Regular", 28, 40, 0)
    assert chrome.listFont(2560) == ("Regular", 45, 55, 0)
    # no width given: the desktop (1920 here)
    assert chrome.listFont() == ("Regular", 28, 40, 0)


def test_option_scales_font_and_row(chrome):
    chrome._option.list_font_size.value = 'large'
    assert chrome.listFont(1920) == ("Regular", 34, 48, 0)
    assert chrome.listFont(1280) == ("Regular", 22, 42, 0)
    chrome._option.list_font_size.value = 'xlarge'
    assert chrome.listFont(1920) == ("Regular", 39, 56, 0)
    assert chrome.listFont(2560) == ("Regular", 63, 77, 0)


def test_skin_alias_is_scaled_too(chrome):
    chrome._skin.fonts["iptvlistitem"] = ("Bold", 30, 50, 0)
    assert chrome.listFont(1920) == ("Bold", 30, 50, 0)
    chrome._option.list_font_size.value = 'large'
    assert chrome.listFont(1920) == ("Bold", 36, 60, 0)


def test_unknown_value_and_missing_option(chrome):
    chrome._option.list_font_size.value = 'huge'
    assert chrome.listFont(1920) == ("Regular", 28, 40, 0)
    del chrome._option.list_font_size
    assert chrome.listFont(1920) == ("Regular", 28, 40, 0)


def test_scale_factor(chrome):
    # the factor a skin's own row height (itemHeight) is multiplied with (IPTVMainNavigatorList.applySkin)
    assert chrome.listFontScale() == 1.0
    chrome._option.list_font_size.value = 'large'
    assert chrome.listFontScale() == 1.2
    chrome._option.list_font_size.value = 'xlarge'
    assert chrome.listFontScale() == 1.4
    del chrome._option.list_font_size
    assert chrome.listFontScale() == 1.0


def test_settings_rows(chrome):
    # ConfigBaseWidget: 32 px / font 20 unchanged at Normal, scaled rows fill the list height with whole rows
    assert chrome.configListRow(530) == (32, 20)
    chrome._option.list_font_size.value = 'large'
    rowH, font = chrome.configListRow(530)
    assert font == 24 and 530 % rowH < 530 // rowH and abs(rowH - 38) <= 2
    chrome._option.list_font_size.value = 'xlarge'
    rowH, font = chrome.configListRow(590)
    assert font == 28 and abs(rowH - 45) <= 3
    assert 590 - (590 // rowH) * rowH < 590 // (590 // rowH)


def test_popup_rows_follow_the_option(chrome):
    assert chrome.listRowHeight(1920) == (40, 1.5)
    normal = chrome.choiceBoxHeight(5)
    chrome._option.list_font_size.value = 'xlarge'
    assert chrome.listRowHeight(1920) == (56, 1.5)
    assert chrome.choiceBoxHeight(5) == int(5 * 56 / 1.5) + 176 > normal
    # a long list is still capped
    assert chrome.choiceBoxHeight(40) == 660


def test_small_shrinks_font_and_rows(chrome):
    chrome._option.list_font_size.value = 'small'
    assert chrome.listFontScale() == 0.85
    assert chrome.listFont(1280) == ("Regular", 15, 30, 0)
    assert chrome.listFont(1920) == ("Regular", 24, 34, 0)
    assert chrome.listFont(2560) == ("Regular", 38, 47, 0)
    # settings rows: smaller font, still whole rows in the list height
    rowH, font = chrome.configListRow(530)
    assert font == 17 and rowH < 32 and 530 % rowH < 530 // rowH
    # pickers get lower with the smaller rows
    assert chrome.choiceBoxHeight(5) == int(5 * 34 / 1.5) + 176


@pytest.mark.parametrize("attribute", ["domScreens", "dom_screens"])
def test_display_skin_with_an_own_screen(chrome, attribute):
    # iptvlcd.skinHasScreen: Enigma2 keeps the screens of the skins under one of two names
    source = os.path.join(ROOT, "components", "iptvlcd.py")
    with open(source, encoding="utf-8") as f:
        nodes = [n for n in ast.parse(f.read()).body if isinstance(n, ast.FunctionDef) and n.name == "skinHasScreen"]
    scope = {}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), source, "exec"), scope)
    for name in ("Plugins", "Plugins.Extensions", "Plugins.Extensions.IPTVPlayer", "Plugins.Extensions.IPTVPlayer.components"):
        _stubModule(name)
    sys.modules["Plugins.Extensions.IPTVPlayer.components.skinchrome"] = chrome
    setattr(chrome._skin, attribute, {"IPTVPlayerLCDScreen": object()})
    assert scope["skinHasScreen"]("IPTVPlayerLCDScreen") is True
    assert scope["skinHasScreen"]("IPTVPlayerInfoLCDScreen") is False
