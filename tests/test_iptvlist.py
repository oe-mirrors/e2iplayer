# Offline test of the lists (components/iptvlist.py): the boxes of a row follow the row height of the skin, the icons
# of the option popups. Enigma2 is stubbed.
import importlib.util
import os
import sys
import types

import pytest

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "IPTVPlayer")
BASE = "Plugins.Extensions.IPTVPlayer"


class _Size(object):
    def __init__(self, w, h):
        self.w, self.h = w, h

    def width(self):
        return self.w

    def height(self):
        return self.h


class _Content(object):
    TYPE_TEXT = 0

    def __init__(self):
        self.itemHeight = 0

    def setBuildFunc(self, fnc):
        pass

    def setFont(self, idx, font):
        pass

    def setItemHeight(self, height):
        self.itemHeight = height

    def getItemSize(self):
        return _Size(1000, self.itemHeight)


class _GUIComponent(object):
    skinAttributes = None
    instance = None

    def applySkin(self, desktop, parent):
        for attrib, value in self.skinAttributes or []:
            if attrib == 'itemHeight':
                self.l.setItemHeight(int(value))
        return True


@pytest.fixture
def lists():
    saved = dict(sys.modules)

    def stub(name, **attrs):
        module = types.ModuleType(name)
        module.__dict__.update(attrs)
        sys.modules[name] = module
        return module
    for name in ('Plugins', 'Plugins.Extensions', BASE, BASE + '.tools', 'Components', 'Tools'):
        stub(name)
    stub(BASE + '.tools.iptvtools', printDBG=lambda *a: None, printExc=lambda *a: None, GetIconDir=lambda name: name, eConnectCallback=None)

    class ItemType(type):
        def __getattr__(cls, name):
            return name
    stub(BASE + '.components.ihost', CDisplayListItem=ItemType('CDisplayListItem', (), {}))
    chrome = types.SimpleNamespace(listFont=lambda width=0: ("Regular", 28, 40, 0), listFontScale=lambda: 1.0)
    stub(BASE + '.components', skinchrome=chrome)
    stub(BASE + '.tools.iptvdownloaded', STATE_ACTIVE='active', STATE_DONE='done')
    stub(BASE + '.tools.listselection', isMarked=lambda item: False)
    stub('Components.GUIComponent', GUIComponent=_GUIComponent)
    stub('Components.MultiContent', MultiContentEntryPixmapAlphaBlend=lambda **kwargs: kwargs['png'])
    stub('enigma', eListboxPythonMultiContent=_Content, eListbox=object, eSize=_Size, gFont=lambda *a: a, RT_HALIGN_LEFT=1, RT_VALIGN_CENTER=2,
         getDesktop=lambda idx: types.SimpleNamespace(size=lambda: _Size(1920, 1080)), BT_SCALE=4)
    stub('Tools.LoadPixmap', LoadPixmap=lambda path, cached: path)
    stub('skin', parseColor=None)
    spec = importlib.util.spec_from_file_location('iptvlist_under_test', os.path.join(ROOT, 'components', 'iptvlist.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    yield module
    sys.modules.clear()
    sys.modules.update(saved)


def test_icon_box_follows_the_row_of_the_skin(lists):
    widget = lists.IPTVMainNavigatorList()
    widget.skinAttributes = [('itemHeight', '48')]
    widget.applySkin(None, None)
    boxes = (widget.l.itemHeight, widget.ICON_W, widget.ICON_Y)
    assert boxes == (48, 44, 2)
    widget.applyListFont()   # the settings were opened and closed
    assert (widget.l.itemHeight, widget.ICON_W, widget.ICON_Y) == boxes


@pytest.mark.parametrize("height, rowHeight", [(680, None), (848, 44), (1130, 73), (350, 32), (384, 32), (853, 59)])
@pytest.mark.parametrize("factor", [0.85, 1.0, 1.4])
def test_whole_rows_only(lists, height, rowHeight, factor):
    # the main list: no half row at the bottom, the list hardly gets lower and the rows hardly change
    class Instance:
        def __init__(self):
            self.value = _Size(1000, height)

        def size(self):
            return self.value

        def resize(self, size):
            self.value = size

    lists.skinchrome.listFontScale = lambda: factor
    lists.skinchrome.listFont = lambda width=0: ("Regular", 28, int(round(40 * factor)), 0)
    plain = lists.IPTVMainNavigatorList()
    main = type('Main', (lists.IPTVMainNavigatorList,), {'WHOLE_ROWS': True})()
    for widget in (plain, main):
        widget.instance = Instance()
        widget.skinAttributes = [('itemHeight', str(rowHeight))] if rowHeight else []
        widget.applySkin(None, None)
    row, listHeight = main.l.itemHeight, main.instance.size().height()
    assert listHeight % row == 0 and height - row < listHeight <= height
    wanted = (rowHeight or 40) * factor
    assert abs(row - wanted) <= wanted / (2 * (height // wanted)) + 1
    main.applyListFont()   # the settings were opened and closed: nothing shrinks further
    assert (main.l.itemHeight, main.instance.size().height()) == (row, listHeight)
    assert plain.instance.size().height() == height


@pytest.mark.parametrize("name, privateData, icon", [
    ('IPTVActionChoiceBoxList', {'e2i_menu_action': 'ADD_FAV'}, 'BookmarkPlusItem.png'),
    ('IPTVActionChoiceBoxList', {'action': 'rename_file'}, 'RenameItem.png'),
    ('IPTVActionChoiceBoxList', {'action': 'something of a host'}, None),
    ('IPTVActionChoiceBoxList', None, None),
    ('IPTVDMActionChoiceBoxList', ('play', 'exteplayer'), 'PlayItem.png'),
    ('IPTVDMActionChoiceBoxList', (), None),
    ('IPTVPlayerSelectOptionChoiceBoxList', 'HELP', 'HelpItem.png'),
    ('IPTVPlayerSelectOptionChoiceBoxList', 'HostAction:3', 'CustomItem.png'),
    ('IPTVPlayerSelectOptionChoiceBoxList', 7, None),
    ('IPTVPlayerSelectorContextMenuChoiceBoxList', 'CHANGE_REORDERING_MODE:OFF', 'ReorderModeOffItem.png'),
    ('IPTVPlayerSelectorContextMenuChoiceBoxList', 'unknown', None),
])
def test_popup_icons(lists, name, privateData, icon):
    widget = getattr(lists, name)()
    widget.onCreate()
    entry = widget.buildEntry(types.SimpleNamespace(name='Text', privateData=privateData))
    assert entry[2:] == ([icon] if icon else [])
    assert entry[1][1] == (widget.ICON_X + widget.ICON_W + 5 if icon else 5)
    widget.onDestroy()
