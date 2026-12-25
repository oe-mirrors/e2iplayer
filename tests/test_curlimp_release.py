# Offline test of curlImpersonateRelease (components/iptvplayerinfoview.py): the curl-impersonate release of the
# System page. The release builds since 2.3.0 say "curl-impersonate/local" and all bring curl 8.23.0, so the release
# comes from the package version or the libraries of the version line and the chrome154 / firefox160 probes. The version lines are
# the ones of real binaries (2.2.3 / 2.3.3 of the feed builds, 2.3.0 of a VTi box). The module needs Enigma2, so the
# functions are taken from the source.
import ast
import os
import re

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "IPTVPlayer")
NAMES = ("_CURLIMP_LIB_RELEASES", "_CURLIMP_NEWEST", "_verTuple", "curlImpersonateRelease")


def _release():
    src = open(os.path.join(ROOT, "components", "iptvplayerinfoview.py"), encoding="utf-8").read()
    nodes = []
    for node in ast.parse(src).body:
        if isinstance(node, ast.FunctionDef) and node.name in NAMES:
            nodes.append(node)
        elif isinstance(node, ast.Assign) and any(getattr(t, "id", "") in NAMES for t in node.targets):
            nodes.append(node)
    ns = {"re": re}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "iptvplayerinfoview.py", "exec"), ns)
    return ns["curlImpersonateRelease"]


LINE = "curl 8.23.0-IMPERSONATE (Linux) libcurl/8.23.0-IMPERSONATE BoringSSL zlib/%s brotli/%s zstd/%s c-ares/%s libidn2/2.3.7 nghttp2/1.63.0 ngtcp2/1.20.0 nghttp3/1.15.0 curl-impersonate/local"
V223 = "curl 8.22.0-IMPERSONATE (Linux) libcurl/8.22.0-IMPERSONATE BoringSSL zlib/1.3.1 brotli/1.2.0 zstd/1.5.7 c-ares/1.34.8 libidn2/2.3.7 nghttp2/1.63.0 ngtcp2/1.20.0 nghttp3/1.15.0 curl-impersonate/2.2.3"


def test_releases_by_their_libraries():
    rel = _release()
    assert rel(V223) == "2.2.3"
    assert rel(LINE % ("1.3.1", "1.2.0", "1.5.7", "1.34.8")) == "2.3.0"  # Kamikaze24's VTi box
    assert rel(LINE % ("1.3.1", "1.2.1", "1.5.7", "1.34.9")) == "2.3.1"
    assert rel(LINE % ("1.3.2", "1.2.1", "1.5.7", "1.34.9")) == "2.3.2"
    assert rel(LINE % ("1.4", "1.2.1", "1.6.0", "1.34.9"), "", False) == "2.3.3"
    assert rel(LINE % ("1.4", "1.2.1", "1.6.0", "1.34.9")) == "2.3.3"  # chrome154 not probed


def test_chrome154_tells_2_4_and_package_version_wins():
    rel = _release()
    line = LINE % ("1.4", "1.2.1", "1.6.0", "1.34.9")
    assert rel(line, "", True) == "2.4.0 / 2.4.1"
    assert rel(line, "", True, False) == "2.4.0 / 2.4.1"
    assert rel(line, "", True, True) == "2.4.2 / 2.5.0"
    assert rel(line, "curl-impersonate - 2.5.0-r0", True, True) == "2.5.0"
    assert rel(line, "curl-impersonate - 2.4.1-r0", True) == "2.4.1"
    assert rel(line.replace("curl-impersonate/local", "curl-impersonate/2.4.1")) == "2.4.1"


def test_newer_libraries_or_curl_are_no_wrong_number():
    rel = _release()
    assert rel(LINE % ("1.4.1", "1.2.1", "1.6.0", "1.34.9"), "", True) == "> 2.5.0"
    assert rel((LINE % ("1.4", "1.2.1", "1.6.0", "1.34.9")).replace("8.23.0", "8.24.0"), "", False) == "> 2.5.0"
    assert rel("curl 7.88.1 (arm-linux) libcurl/7.88.1 OpenSSL/3.0") == ""
    assert rel("") == ""
