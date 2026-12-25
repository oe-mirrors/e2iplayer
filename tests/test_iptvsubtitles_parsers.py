# Offline tests for the Python subtitle parsers of IPTVPlayer/tools/iptvsubtitles.py (used when the
# C parser extension is missing or fails): SRT, ASS/SSA, MicroDVD, SubViewer, TMPlayer, MPL2.
import importlib.util
import io
import os
import re
import sys
import types

import pytest

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "IPTVPlayer")


class _Helper(object):
    @staticmethod
    def getSearchGroups(data, pattern, grupsNum=1, ignoreCase=False):
        m = re.search(pattern, data, re.I if ignoreCase else 0)
        return [m.group(i + 1) if m else '' for i in range(grupsNum)]


def _stub(name, **attrs):
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    sys.modules[name] = mod


@pytest.fixture
def handler(tmp_path):
    saved = dict(sys.modules)
    for name in ("Plugins", "Plugins.Extensions", "Plugins.Extensions.IPTVPlayer", "Plugins.Extensions.IPTVPlayer.tools",
                 "Plugins.Extensions.IPTVPlayer.libs", "Plugins.Extensions.IPTVPlayer.p2p3"):
        _stub(name)
    _stub("Plugins.Extensions.IPTVPlayer.tools.iptvtools", AtomicWriteBytes=lambda p, d: open(p, 'wb').write(d), AtomicWriteText=lambda p, t, e='utf-8', er='replace': open(p, 'wb').write(t.encode(e, er)), printDBG=lambda *a: None, printExc=lambda *a: None,
          GetSubtitlesDir=lambda f="": str(tmp_path / f), byteify=lambda x, *a, **k: x,
          IsSubtitlesParserExtensionCanBeUsed=lambda: False)
    _stub("Plugins.Extensions.IPTVPlayer.libs.pCommon", CParsingHelper=_Helper)
    _stub("Plugins.Extensions.IPTVPlayer.p2p3.manipulateStrings", ensure_str=lambda s, *a, **k: s)
    spec = importlib.util.spec_from_file_location("iptvsubtitles_under_test", os.path.join(ROOT, "tools", "iptvsubtitles.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    def load(name, text, fps=0):
        path = tmp_path / name
        with io.open(str(path), "w", encoding="utf-8", newline="") as f:
            f.write(text)
        h = mod.IPTVSubtitlesHandler()
        sts = h.loadSubtitles(str(path), fps=fps)
        return sts, h.subAtoms

    load.handlerClass = mod.IPTVSubtitlesHandler
    load.embeddedClass = mod.IPTVEmbeddedSubtitlesHandler
    yield load
    sys.modules.clear()
    sys.modules.update(saved)


ASS = u"""\ufeff[Script Info]
Title: test
ScriptType: v4.00+

[V4+ Styles]
Format: Name, Fontname, Fontsize
Style: Default,Arial,20

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:05.00,0:00:07.50,Default,,0,0,0,,Hello, {\\i1}world{\\i0}!
Comment: 0,0:00:06.00,0:00:08.00,Default,,0,0,0,,not shown
Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\\an8}first\\Nsecond line
Dialogue: 0,0:00:03.00,0:00:04.00,Default,,0,0,0,,{\\p1}m 0 0 l 10 10{\\p0}
"""


def test_ass(handler):
    sts, atoms = handler("movie.ass", ASS)
    assert sts
    assert atoms == [{'start': 1000, 'end': 2000, 'text': 'first\nsecond line'},
                     {'start': 5000, 'end': 7500, 'text': 'Hello, world!'}]


def test_ssa_extension_and_field_order(handler):
    text = u"[Events]\nFormat: Start, End, Text\nDialogue: 0:00:01.50,0:00:02.25,a, b\n"
    sts, atoms = handler("movie.ssa", text)
    assert sts and atoms == [{'start': 1500, 'end': 2250, 'text': 'a, b'}]


def test_microdvd_fps_from_first_line(handler):
    text = u"{1}{1}25.000\n{25}{50}One|{y:i}Two\n{100}{}Three\n{200}{250}Four\n"
    sts, atoms = handler("movie.sub", text)
    assert sts
    assert atoms[0] == {'start': 1000, 'end': 2000, 'text': 'One\nTwo'}
    # no end frame: until the next line, 5s at most
    assert atoms[1] == {'start': 4000, 'end': 8000, 'text': 'Three'}
    assert atoms[2] == {'start': 8000, 'end': 10000, 'text': 'Four'}


def test_microdvd_fps_from_file_name_and_srt_extension(handler):
    sts, atoms = handler("Movie_de_0_1_2_fps25.srt", u"{25}{50}content decides, not the extension\n")
    assert sts and atoms == [{'start': 1000, 'end': 2000, 'text': 'content decides, not the extension'}]


def test_subviewer(handler):
    text = u"[INFORMATION]\n[TITLE]x\n[END INFORMATION]\n\n00:00:01.00,00:00:03.50\nline one[br]line two\n\n00:01:00.00,00:01:02.00\nlast\n"
    sts, atoms = handler("movie.sub", text)
    assert sts
    assert atoms == [{'start': 1000, 'end': 3500, 'text': 'line one\nline two'},
                     {'start': 60000, 'end': 62000, 'text': 'last'}]


def test_tmplayer(handler):
    text = u"00:00:01:Hello|world\n00:00:03=Next\n00:00:20:Long gap\n"
    sts, atoms = handler("movie.txt", text)
    assert sts
    assert atoms == [{'start': 1000, 'end': 3000, 'text': 'Hello\nworld'},
                     {'start': 3000, 'end': 8000, 'text': 'Next'},
                     {'start': 20000, 'end': 25000, 'text': 'Long gap'}]


def test_mpl2_in_txt(handler):
    sts, atoms = handler("movie.txt", u"[10][25]/Hi|there\n")
    assert sts and atoms == [{'start': 1000, 'end': 2500, 'text': 'Hi\nthere'}]


def test_srt_still_works(handler):
    sts, atoms = handler("movie.srt", u"1\n00:00:01,000 --> 00:00:02,000\n<i>Hi</i>\n\n2\n00:00:03,000 --> 00:00:04,000\nBye\n")
    assert sts and atoms == [{'start': 1000, 'end': 2000, 'text': 'Hi'}, {'start': 3000, 'end': 4000, 'text': 'Bye'}]


def test_unknown_or_empty_fails(handler):
    assert handler("movie.txt", u"just some text\nwithout timing\n")[0] is False
    assert handler("movie.srt", u"")[0] is False


def test_open_ends_cut_at_next_cue(handler):
    # two MicroDVD lines without end frame in a row (default 23.976 fps): the first ends when the second starts
    sts, atoms = handler("movie.sub", u"{25}{}One\n{50}{}Two\n")
    assert sts and atoms == [{'start': 1042, 'end': 2085, 'text': 'One'}, {'start': 2085, 'end': 7085, 'text': 'Two'}]
    # MPL2 without end time, same rule
    sts, atoms = handler("movie.txt", u"[10][]One\n[25][30]Two\n")
    assert sts and atoms == [{'start': 1000, 'end': 2500, 'text': 'One'}, {'start': 2500, 'end': 3000, 'text': 'Two'}]


def test_microdvd_known_fps_wins_over_first_line(handler):
    # like the C parser: an fps from the caller / file name beats {1}{1}<fps> in the file
    sts, atoms = handler("Movie_de_0_1_2_fps25.sub", u"{1}{1}50\n{25}{50}Hi\n")
    assert sts and atoms == [{'start': 1000, 'end': 2000, 'text': 'Hi'}]


# YouTube auto-generated captions: per-word timestamps + <c> spans and a 10 ms cue between two roll-up lines
YT_ASR = (u"WEBVTT\nKind: captions\nLanguage: en\n\n"
          u"00:00:12.559 --> 00:00:14.350 align:start position:0%\n \nso<00:00:12.759><c> in</c>\n\n"
          u"00:00:14.350 --> 00:00:14.360 align:start position:0%\nso in\n \n\n"
          u"00:00:14.360 --> 00:00:17.029 align:start position:0%\nso in\n"
          u"college<00:00:15.360><c> I</c><00:00:15.440><c.colorE5E5E5> was</c>\n")


def test_youtube_asr_vtt_cleaned_for_c_parser(handler):
    # the C parser prints unknown tags (<00:00:15.360>, <c>) as text - they are gone before it sees the file
    clean = handler.handlerClass()._cleanWebVtt(YT_ASR)
    assert '<' not in clean and '00:00:14.350 --> 00:00:14.360' not in clean
    assert 'college I was' in clean
    # markup the parsers handle themselves stays, other formats are untouched
    assert handler.handlerClass()._cleanWebVtt(u"WEBVTT\n\n00:01.000 --> 00:03.000\n<i>Hi</i>\n") == u"WEBVTT\n\n00:01.000 --> 00:03.000\n<i>Hi</i>\n"
    srt = u"1\n00:00:01,000 --> 00:00:01,010\n<00:00:01.500>x\n"
    assert handler.handlerClass()._cleanWebVtt(srt) == srt


def test_youtube_asr_vtt_python_parser(handler):
    sts, atoms = handler("yt_en_0_abc.vtt", YT_ASR)
    assert sts and atoms == [{'start': 12559, 'end': 14350, 'text': 'so in'},
                             {'start': 14360, 'end': 17029, 'text': 'so in\ncollege I was'}]


# speaker change ">>" arrives as "&gt;&gt;"; the last cue before a pause runs until the next speech
YT_ASR_PAUSE = (u"WEBVTT\nKind: captions\nLanguage: bg\n\n"
                u"00:00:20.000 --> 00:00:41.500 align:start position:0%\n \n"
                u"&gt;&gt; Как<00:00:20.400><c> си</c><00:00:20.900><c> приключил?</c>\n\n"
                u"00:00:41.500 --> 00:00:43.000 align:start position:0%\n"
                u"Tom &amp; Jerry &#8212; &lt;3&lrm;\n")


def test_youtube_asr_vtt_entities_and_pause(handler):
    clean = handler.handlerClass()._cleanWebVtt(YT_ASR_PAUSE)
    assert '&' not in clean.replace('Tom & Jerry', '')
    assert u'>> Как си приключил?' in clean
    # cut 3 s after the last word (20.900), a cue without word timestamps keeps its end
    assert '00:00:20.000 --> 00:00:23.900 align:start position:0%' in clean
    assert '00:00:41.500 --> 00:00:43.000' in clean
    sts, atoms = handler("yt_bg_0_abc.vtt", YT_ASR_PAUSE)
    assert sts and atoms == [{'start': 20000, 'end': 23900, 'text': u'>> Как си приключил?'},
                             {'start': 41500, 'end': 43000, 'text': u'Tom & Jerry — <3'}]


def test_srt_time_without_a_fraction(handler):
    sts, atoms = handler("movie.srt", u"1\n00:00:01 --> 00:00:02,500\nHi\n\n2\n01:03 --> 01:04\nBye\n")
    assert sts and atoms == [{'start': 1000, 'end': 2500, 'text': 'Hi'}, {'start': 63000, 'end': 64000, 'text': 'Bye'}]


def test_cache_belongs_to_one_file(handler, tmp_path):
    text = u"1\n00:00:01,000 --> 00:00:02,000\n%s\n"
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
        assert handler(name + "/01.srt", text % name)[1][0]['text'] == name
    one = str(tmp_path / "one" / "01.srt")
    h = handler.handlerClass()
    # read again from the cache, the file replaced meanwhile is read anew
    assert h.loadSubtitles(one) and not h.saveCache and h.subAtoms[0]['text'] == "one"
    handler("one/01.srt", text % "new")
    os.utime(one, (1000, 1000))
    assert h.loadSubtitles(one) and h.subAtoms[0]['text'] == "new"
    assert os.path.exists(h._getCacheFileName(one))
    h.removeCacheFile(one)
    assert not os.path.exists(h._getCacheFileName(one))


def test_cues_by_time(handler):
    h = handler.handlerClass()
    h.subAtoms = [{'start': 1000, 'end': 2000, 'text': 'a'}, {'start': 1500, 'end': 21000, 'text': 'b'}, {'start': 60000, 'end': 61000, 'text': 'c'}]
    h._fillPailsOfAtoms()
    assert h.getSubtitles(500, None) == ([], '')
    assert h.getSubtitles(1700, []) == ([0, 1], 'a\nb')
    assert h.getSubtitles(1800, [0, 1]) == ([0, 1], None)
    assert h.getSubtitles(15000, [0, 1]) == ([1], 'b')
    # a pause without any cue around: hidden once, then nothing to do
    assert h.getSubtitles(35000, [1]) == ([], '')
    assert h.getSubtitles(35100, []) == ([], None)


def test_embedded_cue_without_an_end(handler):
    # exteplayer3 sends its end 1 ms before the start then
    h = handler.embeddedClass()
    h.addSubAtom({'start': 9000, 'end': 8999, 'text': 'first\nline two'})
    assert h.getSubtitles(8999)[1] is None
    assert h.getSubtitles(13900)[1] == 'first\nline two'
    assert h.getSubtitles(14000)[0] == []
    # the next cue ends it
    h.addSubAtom({'start': 11000, 'end': 12000, 'text': 'second'})
    assert h.getSubtitles(10900)[1] == 'first\nline two'
    assert h.getSubtitles(11000)[1] == 'second'
    assert h.getSubtitles(12500)[0] == []
    # cues with an end keep it, also when they overlap
    h.addSubAtom({'start': 11500, 'end': 13000, 'text': 'third'})
    assert h.getSubtitles(11600)[1] == 'second\nthird'
    h.flushSubtitles()
    assert h.getSubtitles(11600)[0] == [] and h.openAtoms == []
