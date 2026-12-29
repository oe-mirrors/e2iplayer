# -*- coding: utf-8 -*-
# Offline test for the search inside a YouTube channel (libs/youtubeparser.py): the hits stand in the expandableTabRenderer
# of the page, one itemSectionRenderer per hit, the next pages bring itemSectionRenderers too. Only the list functions
# are taken out of the class, the rest of the module needs Enigma2.
import ast
import os

SOURCE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "IPTVPlayer", "libs", "youtubeparser.py")
WANTED = ("_extractEntriesFromBrowse", "_parseListEntries")


def _load():
    with open(SOURCE, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    parser = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "YouTubeParser"][0]
    parser.body = [node for node in parser.body if isinstance(node, ast.FunctionDef) and node.name in WANTED]
    assert len(parser.body) == len(WANTED)

    def printExc(*args):
        raise AssertionError("exception in the parser")
    scope = {"printExc": printExc}
    exec(compile(ast.Module(body=[parser], type_ignores=[]), SOURCE, "exec"), scope)
    cls = scope["YouTubeParser"]
    cls._getListItemData = lambda self, content: {"title": content["videoRenderer"]} if "videoRenderer" in content else {}
    return cls()


def _hit(title):
    return {"itemSectionRenderer": {"contents": [{"videoRenderer": title}]}}


NEXT = {"continuationItemRenderer": {"token": "x"}}


def _page(tabName, contents):
    return {"contents": {"twoColumnBrowseResultsRenderer": {"tabs": [{"tabRenderer": {"title": "Home"}}, {tabName: {"content": {"sectionListRenderer": {"contents": contents}}}}]}}}


def test_first_page():
    parser, rows = _load(), []
    nextPage = parser._parseListEntries(parser._extractEntriesFromBrowse(_page("expandableTabRenderer", [_hit("a"), _hit("b"), NEXT])), rows)
    assert [row["title"] for row in rows] == ["a", "b"]
    assert nextPage == NEXT


def test_next_page():
    parser, rows = _load(), []
    assert parser._parseListEntries([_hit("c"), _hit("d"), NEXT], rows) == NEXT
    assert [row["title"] for row in rows] == ["c", "d"]


def test_other_tabs_keep_their_own_next_page():
    # behind the sections of a playlist page follow recommendations, not the next page of the list
    parser, rows = _load(), []
    assert parser._parseListEntries(parser._extractEntriesFromBrowse(_page("tabRenderer", [_hit("a"), NEXT])), rows) is None
    assert [row["title"] for row in rows] == ["a"]
