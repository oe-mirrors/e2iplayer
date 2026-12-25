# The meta data file of a played title (tools/iptvmoviemetadata.py): the remembered subtitle tracks.
import importlib.util
import json
import os
import sys
import types

import pytest

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "IPTVPlayer")


@pytest.fixture
def handler(tmp_path, monkeypatch):
    base = "Plugins.Extensions.IPTVPlayer"
    for name in ("Plugins", "Plugins.Extensions", base, base + ".tools"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    tools = types.ModuleType(base + ".tools.iptvtools")

    def write(path, text, encoding='utf-8', errors='replace'):
        with open(path, "w", encoding=encoding) as f:
            f.write(text)
    tools.__dict__.update(printDBG=lambda *a: None, printExc=lambda *a: None, byteify=lambda x: x, RemoveDisallowedFilenameChars=lambda n: n,
                          GetMovieMetaDataDir=lambda f="": str(tmp_path / f), AtomicWriteText=write)
    monkeypatch.setitem(sys.modules, base + ".tools.iptvtools", tools)
    spec = importlib.util.spec_from_file_location("iptvmoviemetadata_under_test", os.path.join(ROOT, "tools", "iptvmoviemetadata.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def make():
        meta = module.IPTVMovieMetaDataHandler("host", "Film", "https://x.y/film.mp4")
        meta.load()
        return meta
    return make


def test_encoding_is_kept_with_the_track(handler):
    meta = handler()
    meta.setSubtitleIdx(meta.addSubtitleTrack({"title": "a", "path": "/a.srt"}))
    assert meta.setSubtitleTrackEncoding("windows-1250") and meta.save()
    again = handler()
    assert again.getSubtitleTrack()["encoding"] == "windows-1250" and again.getSubtitleTrack()["path"] == "/a.srt"
    # a track saved by an older version has none
    del again.data["tracks"]["subtitles"]["tracks"][0]["encoding"]
    assert again.getSubtitleTrack()["encoding"] == ""


def test_encoding_without_a_track(handler):
    assert handler().setSubtitleTrackEncoding("utf-8") is False


def test_removed_track_is_saved(handler):
    meta = handler()
    for name in "abc":
        meta.addSubtitleTrack({"title": name, "path": "/%s.srt" % name})
    meta.setSubtitleIdx(0)
    meta.save()
    meta = handler()
    assert meta.removeSubtitleTrack(2) is True
    assert meta.isModified and meta.save()
    assert [track["title"] for track in handler().getSubtitlesTracks()] == ["a", "b"]
    assert handler().getSubtitleTrack()["title"] == "a"


def test_returned_track_is_a_copy(handler):
    meta = handler()
    meta.setSubtitleIdx(meta.addSubtitleTrack({"title": "a", "path": "/a.srt"}))
    meta.getSubtitleTrack()["title"] = "x"
    assert meta.getSubtitleTrack()["title"] == "a"
    # an index behind the last track counts as none
    meta.data["tracks"]["subtitles"]["idx"] = 5
    assert meta.getSubtitleIdx() == -1 and meta.getSubtitleTrack() is None
    assert json.loads(json.dumps(meta.data)) == meta.data
