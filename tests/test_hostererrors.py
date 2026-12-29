# -*- coding: utf-8 -*-
# libs/hostererrors.py: the reason why a hoster gave no link. The real urlparser and pCommon.getPage(), only the
# transfer below it (common._getPage) is scripted. The page texts are what the hosters really sent (29.12.2026).
import errno
import json
import socket
import ssl
import sys
import threading
import urllib.error

import pytest

from test_impersonate import PKG, pc  # noqa: F401
from test_libs_answers import load  # noqa: F401

LINK = "https://hoster.example/e/abc"
REMOVED = "The video has been removed."
REGION = "This content is not available in your region."
PROCESSING = "The hoster is still processing this video. Please try again later."
PREMIUM = "This video is Premium-only content."
EXPIRED = "The link has expired. Please open the video again."
GENERAL = "No stream available"


def page(text, more=""):
    return "<html><head><title>x</title>%s</head><body><h1>%s</h1></body></html>" % (more, text)


@pytest.fixture
def run(load, pc, monkeypatch):  # noqa: F811
    """run(answers, ...): getVideoLinkExt() with a parser that requests every answer and finds no link.
    answer: (status, text), a dict = the metadata of a failed request"""
    module = load("libs.urlparser")
    init = sys.modules[PKG + ".components.iptvplayerinit"]
    script = []

    def _getPage(self, url, addParams={}, post_data=None):
        answer = script.pop(0)
        if isinstance(answer, dict):
            self.meta = dict(answer)
            return False, None
        status, text = answer
        self.meta = {"url": url, "status_code": status}
        return status in (200, 302, 404, 500), text
    monkeypatch.setattr(pc.common, "_getPage", _getPage)
    monkeypatch.setattr(module, "common", pc.common)

    def _run(answers, parser=None, before="", link=LINK, urls=()):
        script[:] = answers
        init.SetIPTVPlayerLastHostError(before)
        up = module.urlparser()

        def ask(url):
            for number in range(len(answers)):
                up.pp.cm.getPage(urls[number] if urls else url)
            return []
        parser = parser or ask
        if parser != "real":
            monkeypatch.setattr(module.urlparser, "getParser", lambda self, url, host=None: parser.pick(url) if hasattr(parser, "pick") else parser)
        _run.links = up.getVideoLinkExt(link)
        return init.GetIPTVPlayerLastHostError()
    _run.module, _run.init, _run.script = module, init, script
    return _run


# ---- the last request: connection and HTTP status

@pytest.mark.parametrize("meta, text", [
    ({"pycurl_error": (6, "x")}, "Could not resolve host."),
    ({"pycurl_error": (7, "x")}, "Failed to connect to host."),
    ({"pycurl_error": (28, "x")}, "Operation timed out."),
    ({"pycurl_error": (35, "x")}, "SSL connect error."),
    ({"pycurl_error": (60, "x")}, "SSL verification failure."),
    ({"pycurl_error": (52, "x")}, "Server returned nothing."),
    ({"pycurl_error": (56, "x")}, "The connection to the server was interrupted."),
    ({"curl_error": (28, "x")}, "Operation timed out."),
    ({"request_error": "dns"}, "Could not resolve host."),
    ({"status_code": 429}, "Too many requests. Please try again later."),
    ({"status_code": 503}, "The service is overloaded. Please try again later."),
    ({"status_code": 502}, "The server answers with an error (HTTP 502)."),
    ({"status_code": 525}, "The server answers with an error (HTTP 525)."),
    ({"status_code": 403}, "The server answers with an error (HTTP 403)."),
    ({"status_code": 403, "body_head": "<title>Just a moment...</title> cf-chl"}, "The site's browser check could not be passed."),
])
def test_last_request_with_the_name_of_its_server(run, meta, text):
    assert run([meta]) == "hoster.example: " + text
    # the page came, the stream server is the one that failed
    assert run([(200, page("Player")), meta], urls=[LINK, "https://www.cdn.example:8443/a"]) == "cdn.example: " + text


def test_empty_answer_and_proxy(run):
    assert run([(200, "")]) == "hoster.example: Server returned nothing."
    assert run([{"pycurl_error": (5, "x")}]) == "Could not resolve proxy."


@pytest.mark.parametrize("status", [404, 410])
def test_missing_page(run, status):
    assert run([(status, "")]) == REMOVED
    # a side request that is not there says nothing about the video
    assert run([(200, page("Player")), (status, "")]) == "hoster.example: The server answers with an error (HTTP %d)." % status
    # a player page by title id: that title was never there
    assert run([(status, "")], link="https://player.example/embed/movie/5") == "No streams are available for this title yet."


def test_country_status(run):
    assert run([{"status_code": 451}]) == REGION


def test_page_without_a_video(run):
    assert run([(200, page("Player"))]) == GENERAL
    # a failed side request before the last good answer is no reason, an unknown error neither
    assert run([{"status_code": 503}, (200, page("Player"))]) == GENERAL
    assert run([{"pycurl_error": (3, "x")}]) == GENERAL
    # nothing was asked at all
    assert run([]) == ""


@pytest.mark.parametrize("error, kind", [
    (urllib.error.URLError(socket.gaierror(-2, "Name or service not known")), "dns"),
    (urllib.error.URLError(ConnectionRefusedError(111, "refused")), "connect"),
    (urllib.error.URLError(socket.timeout("timed out")), "timeout"),
    (socket.timeout("The read operation timed out"), "timeout"),
    (urllib.error.URLError(ssl.SSLError(1, "[SSL: WRONG_VERSION_NUMBER] wrong version")), "ssl"),
    (urllib.error.URLError(ssl.SSLError(1, "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed")), "verify"),
    (TypeError("bad"), ""),
])
def test_urllib_errors(load, pc, monkeypatch, error, kind):  # noqa: F811
    if isinstance(getattr(error, "reason", None), ConnectionRefusedError):
        error.reason.errno = errno.ECONNREFUSED

    def fail(self, params, post_data=None):
        self.meta = {}
        raise error
    monkeypatch.setattr(pc.common, "getURLRequestData", fail)
    cm = pc.common()
    cm.reportHttpsError = lambda *args: None
    assert cm.getPage(LINK) == (False, None)
    assert cm.meta.get("request_error") == kind


# ---- what the hoster says

@pytest.mark.parametrize("text, message", [
    # English
    ("File is no longer available as it expired or has been deleted.", REMOVED),  # uqload, lulustream, streamwish ...
    ("Video not found | DoodStream", REMOVED), ("video you are looking for is not found.", REMOVED),
    ("We can&#39;t find the video you are looking for.", REMOVED), ("We couldn\u2019t find your video.", REMOVED),
    ("Video has not been found", REMOVED), ("This video not found!", REMOVED), ("File not found - Krakenfiles.com", REMOVED),
    ("File has been deleted or never existed.", REMOVED), ("This video does not exist.", REMOVED), ("File was deleted", REMOVED),
    ("The file you were looking for could not be found, sorry for any inconvenience.", REMOVED), ("Video removed", REMOVED),
    ("The requested file does not exist", REMOVED), ("404 File Not Found", REMOVED), ("Sorry, this video has been removed", REMOVED),
    ("Countries are not allowed: RC2DERC", REGION), ("This resource is restricted in your region.", REGION),
    ("This video is being processed", PROCESSING), ("The file is still converting", PROCESSING),
    ("This video is for premium users only", PREMIUM), ("This is premium video", PREMIUM),
    ("This link has expired", EXPIRED), ("This video is a private video", "This video is a private video."),
    # Polish, Russian, Ukrainian, Turkish, German, Romanian, French, Czech
    ("Materia\u0142 na kt\u00f3ry wskazywa\u0142 ten link zosta\u0142 usuni\u0119ty przez jego w\u0142a\u015bciciela lub Administratora!", REMOVED),
    ("\u0412\u0438\u0434\u0435\u043e \u043d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d\u043e", REMOVED),
    ("\u0412\u0456\u0434\u0435\u043e \u043d\u0435 \u0437\u043d\u0430\u0439\u0434\u0435\u043d\u043e", REMOVED),
    ("\u0424\u0430\u0439\u043b \u043d\u0435 \u0437\u043d\u0430\u0439\u0434\u0435\u043d\u043e", REMOVED),
    ("\u041a\u043e\u043d\u0442\u0435\u043d\u0442 \u043d\u0435\u0434\u043e\u0441\u0442\u0443\u043f\u043d\u0438\u0439", "Content not available"),
    ("Video nicht verf\u00fcgbar", "Content not available"), ("Video bulunamad\u0131", REMOVED), ("Video wurde nicht gefunden", REMOVED), ("Videoul nu a fost g&#259;sit", REMOVED),
    ("Le fichier demand&eacute; n&#039;existe pas.", REMOVED), ("Tento soubor ji\u017e neexistuje", REMOVED),
    ("TENTO SOUBOR JI\u017d NEN\u00cd DOSTUPN\u00dd", REMOVED),
])
def test_sentences_on_the_page(run, text, message):
    assert run([(200, page(text))]) == message
    # also when a later request failed, and with the bytes of python 2
    assert run([(200, page(text)), {"status_code": 500}]) == message
    hostererrors = run.module.hostererrors
    assert hostererrors._messages(hostererrors.pageState(page(text).encode("utf-8"))) == message


def test_missing_page_says_more_than_not_available(run):
    assert run([(404, page("Video nicht verf\u00fcgbar"))]) == REMOVED


def test_bare_not_found(run):
    assert run([(200, "Not Found.")]) == REMOVED


@pytest.mark.parametrize("html", [
    page("Premium"), page("Get Premium: no adverts, faster downloads for premium users"), page("Filmy premium"),
    page("Player", '<script>var t = {e: "File not found"};\nshow("\\nVideo not found\\n")</script>'),
    page("Player", "<!-- File was deleted -->"), page("Player") + '<div class="e" style="display: none"><p>File not found</p></div>',
    page("Video deleted? Report it"), page("If the file was deleted, contact us"), page("This video may have been removed"),
    page("Report a video that was removed"), page("Video quality"), page("Video processing by VideoSoft"), page("The video player is loading"),
    page("Regulamin: Materia\u0142 na kt\u00f3ry ..."), page("Player") + "<script>unfinished File not found\nVideo not found",
    "var a = 1;\nVideo not found\n" + "x" * 3000,
])
def test_no_statement(run, html):
    assert run([(200, html)]) == GENERAL


@pytest.mark.parametrize("answer, message", [
    ({"error": "video record missing: video not found"}, REMOVED),  # byse
    ({"error": "video_not_found", "error_description": "Video 1 not found"}, REMOVED),  # vk
    ({"error": {"code": "404", "message": "Can't find object video", "type": "not_found"}}, REMOVED),  # dailymotion
    ({"success": False, "value": "not_found"}, REMOVED),  # pixeldrain
    ({"status": "success", "file": {"file_status": "deleted"}}, REMOVED),  # veev
    ({"status": "processing"}, PROCESSING), ({"error": {"reason": "GEO_BLOCKED"}}, REGION), ({"message": "Token expired"}, EXPIRED),
    ({"error": "premium-only"}, PREMIUM),
    # numbers, unknown words and other fields stay with the parser
    ({"error": 21}, GENERAL), ({"status": "EXPIRED"}, GENERAL), ({"title": "File not found"}, GENERAL), ({"error": None}, GENERAL),
    ([1, 2], GENERAL),
])
def test_api_answers(run, answer, message):
    assert run([(200, page("Player")), (200, json.dumps(answer))]) == message


def test_only_the_last_api_answer(run):
    assert run([(200, '{"error": "deleted"}'), (200, '{"status": "ok"}')]) == GENERAL
    assert run([(200, "{broken")]) == GENERAL


WIDEVINE = "urn:uuid:edef8ba9-79d6-4ace-a3c8-27dcd51d21ed"


@pytest.mark.parametrize("text, message", [
    ('#EXTM3U\n#EXT-X-KEY:METHOD=SAMPLE-AES,URI="skd://a",KEYFORMAT="com.apple.streamingkeydelivery"\n', "Video with DRM protection."),
    ('#EXTM3U\n#EXT-X-SESSION-KEY:METHOD=SAMPLE-AES-CTR,KEYFORMAT="%s"\n' % WIDEVINE, "Video with DRM protection."),
    ('<?xml version="1.0"?><MPD><ContentProtection schemeIdUri="%s"/></MPD>' % WIDEVINE.upper(), "Video with DRM protection."),
    ('#EXTM3U\n#EXT-X-KEY:METHOD=SAMPLE-AES,URI="https://a.example/key"\n', GENERAL),
    ('#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="https://a.example/key"\n', GENERAL),
])
def test_drm_in_a_playlist(run, text, message):
    assert run([(200, page("Player")), (200, text)]) == message


# ---- whose message counts

def test_message_of_the_parser_wins(run):
    def parser(url):
        run.module.common().getPage(url)
        run.init.SetIPTVPlayerLastHostError("own")
        return []
    assert run([(404, "")], parser) == "own"
    assert run([(404, "")], parser, before="host") == "own"


def test_message_of_the_host_stays(run):
    assert run([(404, "")], before="host") == "host"
    assert run([], lambda url: [{"name": "x", "url": "https://a.example/v.mp4"}], before="host") == "host"
    # one made here belongs to the link before
    assert run([(404, "")], before=run.module.hostererrors.HosterMessage("old")) == REMOVED


def test_no_message_with_a_link(run):
    def parser(url):
        run.module.common().getPage(url)
        return [{"name": "x", "url": "https://a.example/v.mp4"}]
    assert run([{"status_code": 503}], parser) == "" and len(run.links) == 1


def test_no_message_after_a_cancel(run, monkeypatch):
    monkeypatch.setattr(threading.current_thread(), "_iptvplayer_ext", {}, raising=False)
    monkeypatch.setattr(run.module.hostererrors, "IsThreadTerminated", lambda: True)
    assert run([{"pycurl_error": (42, "x")}]) == ""
    assert run([{"pycurl_error": (42, "x")}], before="host") == "host"


def test_old_metadata_does_not_count(run):
    pages = []

    def parser(url):
        cm = run.module.common()
        cm.meta = {"status_code": 503}  # of a request before this link
        cm._getPage = lambda *args: (False, None)
        pages.append(cm.getPage(url))
        return []
    assert run([], parser) == GENERAL and pages == [(False, None)]
    # requests outside of getVideoLink() are not noted
    run.script[:] = [(503, "")]
    run.module.common().getPage(LINK)
    assert run([(200, page("Player"))]) == GENERAL


def test_crash_of_a_parser(run):
    def parser(url):
        run.module.common().getPage(url)
        raise ValueError("x")
    assert run([(200, page("Player"))], parser) == ""  # the message box names the exception
    assert run([{"status_code": 503}], parser).startswith("hoster.example: ")
    assert not run.module.hostererrors._running.records


BOTH = "Reported by the host: %s\nFound by E2iPlayer: %s"


@pytest.mark.parametrize("own", ["Content not available", "Video link not found.", "No stream available", "No valid links available.", "No streams are available for this title yet."])
def test_general_message_of_the_parser_and_the_reason(run, own):
    def parser(url):
        run.module.common().getPage(url)
        run.init.SetIPTVPlayerLastHostError(own)
        return []
    assert run([(404, "")], parser) == BOTH % (own, REMOVED)
    assert run([{"status_code": 503}], parser) == BOTH % (own, "hoster.example: The service is overloaded. Please try again later.")
    # nothing better was found: only the own one, without a second line
    assert run([(200, page("Player"))], parser) == own
    assert run([(404, "")], parser, link="https://player.example/embed/movie/5") == own
    assert run([(200, page("\u041a\u043e\u043d\u0442\u0435\u043d\u0442 \u043d\u0435\u0434\u043e\u0441\u0442\u0443\u043f\u043d\u0438\u0439"))], parser) == own
    # the next link of a host that goes through its mirrors replaces it
    assert run([(200, page("This video is being processed"))], before=run.module.hostererrors._bothMessages(own, REMOVED)) == PROCESSING


@pytest.mark.parametrize("own", ["Not available in your country (geo-blocking).", "Video with DRM protection.", "Captcha was not entered.", REMOVED, EXPIRED, "text of the hoster"])
def test_exact_message_of_the_parser_stays_alone(run, own):
    def parser(url):
        run.module.common().getPage(url)
        run.init.SetIPTVPlayerLastHostError(own)
        return []
    assert run([{"status_code": 503}], parser) == own


def test_general_messages_are_compared_translated(run, monkeypatch):
    monkeypatch.setattr(run.module.hostererrors, "_", lambda text: "de:" + text)

    def parser(url):
        run.module.common().getPage(url)
        run.init.SetIPTVPlayerLastHostError("de:Content not available")
        return []
    assert run([(404, "")], parser) == "de:Reported by the host: de:Content not available\nde:Found by E2iPlayer: de:" + REMOVED


def _nested(run, inner, tail=0):
    class Parsers(object):
        @staticmethod
        def pick(url):
            return inner if "inner" in url else outer

    def outer(url):
        run.module.common().getPage(url)
        links = run.module.urlparser().getVideoLinkExt("https://inner.example/e/1")
        for _i in range(tail):
            run.module.common().getPage(url)
        return links
    return Parsers()


def test_hoster_behind_another_parser(run):
    def inner(url):
        run.module.common().getPage(url)
        return []
    # the inner page decides (404 = removed although the outer page came), once
    assert run([(200, page("Player")), (404, "")], _nested(run, inner)) == REMOVED
    assert run([(200, page("Player")), {"status_code": 503}], _nested(run, inner)) == "inner.example: The service is overloaded. Please try again later."
    # the outer parser went on after it
    assert run([(200, page("Player")), (404, ""), (200, page("Player"))], _nested(run, inner, 1)) == GENERAL
    # the message of the host outside survives both
    assert run([(200, page("Player")), (404, "")], _nested(run, inner), before="host") == "host"

    def own(url):
        run.init.SetIPTVPlayerLastHostError("own")
        return []
    assert run([(200, page("Player"))], _nested(run, own)) == "own"


def test_two_lines_only_once_behind_another_parser(run):
    def inner(url):
        run.module.common().getPage(url)
        run.init.SetIPTVPlayerLastHostError("Content not available")
        return []
    assert run([(200, page("Player")), (404, "")], _nested(run, inner)) == BOTH % ("Content not available", REMOVED)
    assert run([(200, page("Player")), (200, page("Player"))], _nested(run, inner)) == "Content not available"

    def outer(url):
        # two mirrors with a general message each, then one of its own
        for _i in range(2):
            run.module.urlparser().getVideoLinkExt("https://inner.example/e/1")
        run.init.SetIPTVPlayerLastHostError("Video link not found.")
        return []
    parsers = type("Parsers", (), {"pick": staticmethod(lambda url: inner if "inner" in url else outer)})()
    assert run([{"status_code": 503}, (404, "")], parsers) == BOTH % ("Video link not found.", REMOVED)
    # an exact message of one mirror stays although the next one only has a general one

    def exact(url):
        run.init.SetIPTVPlayerLastHostError("Video with DRM protection.")
        return []

    def mirrors(url):
        run.module.urlparser().getVideoLinkExt("https://exact.example/e/1")
        return run.module.urlparser().getVideoLinkExt("https://inner.example/e/1")
    parsers = type("Parsers", (), {"pick": staticmethod(lambda url: inner if "inner" in url else exact if "exact" in url else mirrors)})()
    assert run([(404, "")], parsers) == "Video with DRM protection."


def test_threads_do_not_mix(run):
    seen = []

    def parser(url):
        def other():
            run.module.common().getPage("https://other.example/")
            seen.append(getattr(run.module.hostererrors._running, "records", None))
        thread = threading.Thread(target=other)
        thread.start()
        thread.join()
        run.module.common().getPage(url)
        return []
    assert run([{"status_code": 503}, (200, page("Player"))], parser) == GENERAL and seen == [None]


# ---- parsers of urlparser.py that leave the message to hostererrors

@pytest.mark.parametrize("link, answers, message", [
    ("https://sendvid.com/abc12345", [(404, page("404 File Not Found"))], REMOVED),
    ("https://upzur.com/embed-abcdefghijkl.html", [(200, "<title>File was deleted</title>")], REMOVED),
    ("https://vidmoly.net/embed-abcdefghijkl.html", [(404, page("This video not found!"))] * 2, REMOVED),
    ("https://voe.sx/e/abcdefghijkl", [(404, "<title>404 - Not found</title>")], REMOVED),
    ("https://doodstream.com/e/abcdefghijkl", [(200, "<title>Video not found | DoodStream</title>")], REMOVED),
    ("https://iframe.andromedans.live/e/abc", [(404, page("Video nicht verf\u00fcgbar"))], REMOVED),
    ("https://krakenfiles.com/view/abc/file.html", [(404, page("File has been deleted or never existed.") + " " * 500)], REMOVED),
    ("https://www.soundfiles.eu/abc/file", [(404, "<title>Not Found</title>")], REMOVED),
    ("https://content.st/e/abc", [(200, '{"ok": false}')], GENERAL),
    ("https://content.st/e/abc", [{"status_code": 503}], "content.st: The service is overloaded. Please try again later."),
    ("https://vidhls.com/player/index.php?data=abc", [(200, page("Player"))], GENERAL),
    # the stub page of ok.ru in the language of the box, the player page has no stream
    ("https://ok.ru/videoembed/1", [(200, '<div class="vp_video_stub_txt">Video has not been found</div>')], BOTH % ("Content not available", REMOVED)),
    ("https://ok.ru/videoembed/1", [(200, '<div class="vp_video_stub_txt">\u0412\u0438\u0434\u0435\u043e \u043d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d\u043e</div>')], BOTH % ("Content not available", REMOVED)),
    ("https://ok.ru/videoembed/1", [(200, '<div class="vp_video_stub_txt">x</div>')], "Content not available"),
    # rumble answers "false" for a removed video, that says nothing more
    ("https://rumble.com/embed/vzzzzz/", [(200, "false")], "Content not available"),
    ("https://rumble.com/embed/vzzzzz/", [{"status_code": 503}], BOTH % ("Content not available", "rumble.com: The service is overloaded. Please try again later.")),
])
def test_real_parsers(run, link, answers, message):
    assert run(answers, "real", link=link) == message
    assert not run.links and not run.script


def test_line_of_the_message_box():
    # the real function: the two lines name their source, no 'Last error: "..."' around them
    import ast
    import os
    with open(os.path.join(os.path.dirname(__file__), "..", "IPTVPlayer", "components", "iptvplayerinit.py"), encoding="utf-8") as f:
        nodes = [n for n in ast.parse(f.read()).body if getattr(n, "name", "") in ("lastHostErrorText", "isExceptionForUser")]
    names = {"_": lambda text: text}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "iptvplayerinit.py", "exec"), names)

    class TwoLines(str):
        twoLines = True
    assert names["lastHostErrorText"]("x") == 'Last error: "x"'
    assert names["lastHostErrorText"](TwoLines("a\nb")) == "a\nb"
    # a failed connection is no second line below a message, any other exception is
    dns = "pycurl.error: (6, 'Could not resolve host: a.example')"
    shown = names["isExceptionForUser"]
    assert not shown(dns, "x") and shown(dns, "") and shown("KeyError: 'a'", "x") and not shown("", "x") and not shown("", "")
