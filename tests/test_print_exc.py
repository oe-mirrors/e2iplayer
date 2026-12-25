# printExc() of IPTVPlayer/tools/iptvtools.py: the text shown to the user as the last exception
import ast
import os
import sys
import threading
import traceback

PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "IPTVPlayer", "tools", "iptvtools.py")


def _tools():
    with open(PATH, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    tree.body = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ("printExc", "getExcMSG")]
    ns = {"traceback": traceback, "sys": sys, "printDBG": lambda text: None, "LASTExcMSG": "", "_BACKGROUND_EXC": threading.local()}
    exec(compile(tree, PATH, "exec"), ns)
    return ns


def test_message_of_an_exception():
    ns = _tools()
    try:
        raise ValueError("no link")
    except ValueError:
        assert ns["printExc"]() == "ValueError: no link"
    ns["printExc"]()  # none active: keeps the last one
    assert ns["getExcMSG"]() == "ValueError: no link"


def test_no_message_without_an_exception():
    ns = _tools()
    assert ns["printExc"]("wrong type") == ""
    assert ns["getExcMSG"]() == ""
