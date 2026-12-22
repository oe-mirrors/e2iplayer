# -*- coding: utf-8 -*-
# Offline test for libs/youtubeparser.getInitialData (issue #938): the ytInitialData object of a YouTube page is read up
# to its real end, also when a title or the search words contain "}", "{" or "};". Only the function and its pattern are
# taken out of the module, the rest of it needs Enigma2.
import ast
import json
import os
import re

import pytest

SOURCE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "IPTVPlayer", "libs", "youtubeparser.py")


def _load():
    with open(SOURCE, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    wanted = [node for node in tree.body
              if (isinstance(node, ast.FunctionDef) and node.name == "getInitialData")
              or (isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "_YT_INITIAL_DATA_RE")]
    assert len(wanted) == 2
    scope = {"re": re, "json": json, "printDBG": lambda *a: None}
    exec(compile(ast.Module(body=wanted, type_ignores=[]), SOURCE, "exec"), scope)
    return scope["getInitialData"]


getInitialData = _load()


@pytest.mark.parametrize("title", ["News", "smile :}", "{ live", "a }; b", "}}}", "{{{", 'quote \\" }; "x"', "</b> {};"])
@pytest.mark.parametrize("prefix", ["var ytInitialData = ", 'window["ytInitialData"] = ', "var ytInitialData="])
def test_braces_in_a_title(prefix, title):
    expected = {"contents": {"items": [{"title": title}, {"title": "next"}]}, "end": {"a": {}}}
    page = '<script>var other = {"a": 1};</script><script>%s%s;</script><script>var x = {"b": 2};</script>' % (prefix, json.dumps(expected))
    assert getInitialData(page) == expected


def test_page_without_initial_data():
    assert getInitialData("") is None
    assert getInitialData("<html>if (window.ytInitialData) { run(); }</html>") is None


def test_truncated_page_raises():
    with pytest.raises(ValueError):
        getInitialData('var ytInitialData = {"contents": {"items": [')
