# -*- coding: utf-8 -*-
"""Static guard against catastrophic-backtracking regexes in hosts and parsers.

Python's re keeps the GIL while it matches, so a regex that backtracks for minutes freezes the whole
enigma2 process (GUI, OpenWebif, every thread); no timeout can stop it. The shape that does it:
a DOTALL regex with several unbounded wildcards (".*?", ".*", "[\\s\\S]*?") in a row before a required
anchor - when the page lacks the anchor, every wildcard retries every end position of the ones before it
(hostkinoger listItems: 80 items without "footercontrol" = minutes on a box).

The test scans string literals passed to re calls together with re.DOTALL / re.S, and literals with an
inline "(?s)". Three or more unbounded wildcards is a hit. Reviewed or pre-existing hits are in ALLOWLIST
with a reason; a NEW hit fails the test. Fix it by splitting the page into blocks first (split/find,
getAllItemsBeetwenMarkers) and reading each block with flat searches, or bound the wildcards
(".{0,2000}?").
"""
import ast
import os
import re

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "IPTVPlayer")
HOSTS_DIR = os.path.join(ROOT, "hosts")
EXTRA_FILES = [os.path.join(ROOT, "libs", "urlparser.py"), os.path.join(ROOT, "libs", "xxxparser.py")]

WILDCARD_RE = re.compile(r"(?:\.|\[\\s\\S\]|\[\\S\\s\]|\[\\w\\W\]|\[\\d\\D\])[*+]\??")
DOTALL_NAMES = ("DOTALL", "S")
MIN_WILDCARDS = 3

# (file name, regex literal) -> reason. Keyed on the literal, not the line, so edits elsewhere do not break it.
# Timings: py2.7 on a PC, synthetic page of n items that lack the final anchor (box ARM ~10x slower).
ALLOWLIST = {
    ("hostbotolat.py",
     '(?s)<a href="(/team/\\d+/[^"]+)" class="importantTeam">.*?<img[^>]+src="([^"]+)".*?<h3>(.*?)</h3>'):
        "reviewed: only slow with <h3> present but </h3> missing (80 items 4.9 s); no <h3> at all = 0.2 s",
    ("hostbrstej.py",
     '(?s)<li class="sub_ca"[^>]*>\\s*<a href="([^"]+)"[^>]*>\\s*<b>(.*?)</b>.*?</a>(.*?)(?=<li class="sub_ca"[^>]*>\\s*<a href="[^"]+"[^>]*>\\s*<b>|$)'):
        "reviewed: the end anchor is a lookahead with |$, always found; 80 items 0.2 s",
    ("hostgreekmovies.py",
     "(?s)<a class='thumbnail' href='([^']+)'>.*?<img src='([^']*)'.*?<h4[^>]*>(.*?)</h4>"):
        "reviewed: missing <h4> = 80 items 0.2 s; only <h4> without </h4> would be slow",
    ("hostkirmalk.py",
     '(?s)<article class="kr-episode">\\s*<a href="([^"]*watch\\.php\\?vid=[^"]+)".*?<img[^>]+src="([^"]*)".*?<h4>(.*?)</h4>'):
        "reviewed: missing <h4> = 80 items 0.2 s; only <h4> without </h4> would be slow",
    ("hostnoxx.py",
     'data-season="(\\d+)" role="tab".*?<span class="season-tab__name">(.*?)</span>\\s*<span class="season-tab__count">(.*?)</span>'):
        "reviewed: missing count span = 80 tabs 0.2 s",
    ("hostxxx.py",
     '(?s)<item>.*?<title>(.*?)</title>.*?<link>(.*?)</link>'):
        "reviewed, medium: RSS items without <link> = 80 items 3.6 s; RSS always has <link>",
    ("urlparser.py",
     "\\(function\\(\\){\\s*(var.+?)\\s*var\\s*_cr.+?_ept\\s*=\\s*'([^']+).+?_ws\\s*=\\s*'([^']+)"):
        "reviewed: one obfuscated script per embed page; slow only with dozens of repeated blocks",
    ("xxxparser.py",
     "params\\s\\+=\\s\\'h=(.*?)\\'.*?params\\s\\+=\\s\\'%26t=(.*?)\\'.*?params\\s\\+=\\s\\'%26vkey=\\'\\s\\+\\s\\'(.*?)\\'"):
        "reviewed: one params block per drtuber page; slow only with dozens of repeated blocks",
}


def _isDotallFlag(node):
    for sub in ast.walk(node):
        if isinstance(sub, ast.Attribute) and sub.attr in DOTALL_NAMES:
            return True
        if isinstance(sub, ast.Name) and sub.id in DOTALL_NAMES:
            return True
    return False


def _strings(node):
    for sub in ast.walk(node):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            yield sub


def _topLevelAlternatives(pattern):
    """Split on "|" outside groups and character classes (escapes skipped)."""
    parts, depth, inClass, start, i = [], 0, False, 0, 0
    while i < len(pattern):
        c = pattern[i]
        if c == "\\":
            i += 2
            continue
        if inClass:
            inClass = c != "]"
        elif c == "[":
            inClass = True
        elif c == "(":
            depth += 1
        elif c == ")":
            depth = max(depth - 1, 0)
        elif c == "|" and depth == 0:
            parts.append(pattern[start:i])
            start = i + 1
        i += 1
    parts.append(pattern[start:])
    return parts


def countWildcards(pattern):
    # alternatives are tried one after the other, their wildcards do not multiply
    return max(len(WILDCARD_RE.findall(alt)) for alt in _topLevelAlternatives(pattern))


def scanSource(source, fileName):
    """Return [(fileName, line, pattern)] for risky regex literals."""
    tree = ast.parse(source)
    hits = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            args = list(node.args) + [kw.value for kw in node.keywords]
            if not any(_isDotallFlag(a) for a in args):
                continue
            for arg in args:
                for const in _strings(arg):
                    if countWildcards(const.value) >= MIN_WILDCARDS:
                        hits[(const.lineno, const.value)] = True
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if "(?s" in node.value and countWildcards(node.value) >= MIN_WILDCARDS:
                hits[(node.lineno, node.value)] = True
    return sorted((fileName, line, pattern) for line, pattern in hits)


def scanFiles():
    files = [os.path.join(HOSTS_DIR, f) for f in sorted(os.listdir(HOSTS_DIR)) if f.endswith(".py")]
    files += [f for f in EXTRA_FILES if os.path.exists(f)]
    hits = []
    for path in files:
        with open(path, "rb") as f:
            source = f.read().decode("utf-8", "replace")
        hits.extend(scanSource(source, os.path.basename(path)))
    return hits


def test_detector_flags_the_kinoger_shape():
    src = "import re\nre.compile('class=\"title\".*?href=\"([^\"]+)\">([^<]+).*?src=\"([^\"]+)(.*?)\"footercontrol\">', re.DOTALL).findall(data)\n"
    assert len(scanSource(src, "x.py")) == 1


def test_detector_ignores_flat_and_non_dotall_patterns():
    src = (
        "import re\n"
        "re.compile('<a href=\"([^\"]+)\">(.*?)</a>', re.DOTALL)\n"
        "re.findall('a.*?b.*?c.*?d', data)\n"
        "re.search(r'(?s)x.{0,200}?y.{0,200}?z.{0,200}?w', data)\n"
    )
    assert scanSource(src, "x.py") == []


def test_detector_sees_inline_dotall_and_flag_variants():
    src = (
        "import re\n"
        "from re import S\n"
        "re.search(r'(?s)a.*?b.*?c.*?d', data)\n"
        "re.findall(r'a[\\s\\S]*?b[\\s\\S]*?c.*d', data, re.S)\n"
        "re.compile('a.+?b.*?c.*?d', re.I | S)\n"
    )
    assert len(scanSource(src, "x.py")) == 3


def test_no_new_backtracking_regex_in_hosts():
    hits = scanFiles()
    new = ["%s:%d %s" % (f, line, p) for f, line, p in hits if (f, p) not in ALLOWLIST]
    assert not new, "regex with %d+ unbounded wildcards and DOTALL - can freeze the box on a page without the anchor, " \
        "split the page into blocks or bound the wildcards (see module doc):\n  " % MIN_WILDCARDS + "\n  ".join(new)


def test_allowlist_has_no_stale_entries():
    found = set((f, p) for f, _line, p in scanFiles())
    stale = [k for k in ALLOWLIST if k not in found]
    assert not stale, "ALLOWLIST entries no longer found, remove them: %r" % stale
