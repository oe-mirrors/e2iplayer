# Offline test of two list helpers taken from the host sources (they need Enigma2 to import):
# - LocalMedia: the poster "Film.jpg" next to "Film.mkv" becomes the video row's icon and no row of its own, the start
#   of "Film.txt" its description (no row either); a text file's content for the article view
# - ARTE: the youth protection slot from the list's ageRating (16 -> 22:00, 18 -> 23:00, 0 / 12 / empty -> none)
import ast
import os
import types

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "IPTVPlayer")


def _methods(fileName, className, names, ns):
    src = open(os.path.join(ROOT, "hosts", fileName), encoding="utf-8").read()
    cls = [n for n in ast.parse(src).body if isinstance(n, ast.ClassDef) and n.name == className][0]
    body = [n for n in cls.body if (isinstance(n, ast.FunctionDef) and n.name in names)
            or (isinstance(n, ast.Assign) and any(getattr(t, "id", "") in ("YOUTH_SLOTS", "TEXT_MAX_BYTES") for t in n.targets))]
    stub = ast.ClassDef(name=className, bases=[], keywords=[], body=body, decorator_list=[])
    exec(compile(ast.fix_missing_locations(ast.Module(body=[stub], type_ignores=[])), fileName, "exec"), ns)
    return ns[className]


def _readTextFile(path):
    with open(path, encoding="utf-8") as f:
        return True, f.read()


LocalMedia = _methods("hostlocalmedia.py", "LocalMedia", ("_attachCovers", "_sidecarDesc", "_readTextFile"),
                      {"os_path": os.path, "ReadTextFile": _readTextFile, "ensure_str": lambda t: t})
ArteTV = _methods("hostartetv.py", "ArteTV", ("_youthSlot",), {})


def _tabs(videos, pictures, audios=(), texts=()):
    return {"video": [{"raw_name": n} for n in videos], "audio": [{"raw_name": n} for n in audios],
            "picture": [{"raw_name": n} for n in pictures], "text": [{"raw_name": n} for n in texts]}


def test_cover_next_to_the_video_is_its_icon():
    tabs = _tabs(["Film.mkv", "Serie - S01E02.mp4", "Ohne Bild.ts"], ["Film.jpg", "Serie - S01E02.jpeg", "Urlaub.jpg", "Film.png"],
                 audios=["Song.mp3"], texts=["Film.txt", "Song.txt", "Liesmich.txt", "Film.nfo"])
    LocalMedia._attachCovers(tabs)
    covers = dict((item["raw_name"], item.get("cover")) for item in tabs["video"])
    assert covers == {"Film.mkv": "Film.jpg", "Serie - S01E02.mp4": "Serie - S01E02.jpeg", "Ohne Bild.ts": None}
    # only the posters / descriptions disappear as rows; other pictures (also Film.png) and texts stay
    assert [item["raw_name"] for item in tabs["picture"]] == ["Urlaub.jpg", "Film.png"]
    assert [item["raw_name"] for item in tabs["text"]] == ["Liesmich.txt", "Film.nfo"]


def test_setting_off_lists_every_file():
    # "Hide the poster and description next to a video" = No: they stay rows of their own, the video row keeps
    # the poster as icon
    tabs = _tabs(["Film.mkv"], ["Film.jpg", "Urlaub.jpg"], texts=["Film.txt"])
    LocalMedia._attachCovers(tabs, False)
    assert tabs["video"][0]["cover"] == "Film.jpg"
    assert [item["raw_name"] for item in tabs["picture"]] == ["Film.jpg", "Urlaub.jpg"]
    assert [item["raw_name"] for item in tabs["text"]] == ["Film.txt"]


def test_text_file_for_the_article_view(tmp_path):
    path = tmp_path / "Liesmich.txt"
    path.write_bytes(b"\xef\xbb\xbfZeile 1\r\nA | B\tC\n")
    assert LocalMedia._readTextFile(str(path)) == "Zeile 1[/br]A ¦ B    C[/br]"
    # an old .nfo in Windows-1252
    path.write_bytes("Grüße".encode("cp1252"))
    assert LocalMedia._readTextFile(str(path)) == "Grüße"
    # only the start of a big file; a UTF-8 character cut by the limit is dropped, not turned into Windows-1252
    path.write_bytes(b"a" * (LocalMedia.TEXT_MAX_BYTES - 1) + "ää".encode("utf-8"))
    assert LocalMedia._readTextFile(str(path)) == "a" * (LocalMedia.TEXT_MAX_BYTES - 1) + "[/br]..."


def test_txt_start_as_description(tmp_path):
    video = tmp_path / "Film.mkv"
    assert LocalMedia._sidecarDesc(str(video)) == ""
    (tmp_path / "Film.txt").write_bytes(b"Zeile eins\r\nZeile zwei\n")
    assert LocalMedia._sidecarDesc(str(video)) == "Zeile eins[/br]Zeile zwei"
    (tmp_path / "Film.txt").write_text("x" * 500, encoding="utf-8")
    assert LocalMedia._sidecarDesc(str(video)) == "x" * 400 + "..."


def test_arte_youth_slot_from_age_rating():
    assert ArteTV._youthSlot({"ageRating": 16}) == ("22:00", "05:59")
    assert ArteTV._youthSlot({"ageRating": "18"}) == ("23:00", "05:59")
    for item in ({"ageRating": 12}, {"ageRating": 0}, {"ageRating": None}, {}, {"ageRating": "x"}):
        assert ArteTV._youthSlot(item) is None


def test_watched_switch_of_localmedia():
    # the host's own "Allow watched flag to be set": off = no marks shown, none set, the global one off = none set
    class IPTVWatchedHelper(object):
        def isMarkingAllowed(self):
            return cfg.favourites_use_watched_flag.value

        def getWatchedState(self, watchedKey):
            return "watched"

    cfg = types.SimpleNamespace(local_watched=types.SimpleNamespace(value=True), favourites_use_watched_flag=types.SimpleNamespace(value=True))
    config = types.SimpleNamespace(plugins=types.SimpleNamespace(iptvplayer=cfg))
    ns = {"IPTVWatchedHelper": IPTVWatchedHelper, "config": config}
    src = open(os.path.join(ROOT, "hosts", "hostlocalmedia.py"), encoding="utf-8").read()
    cls = [n for n in ast.parse(src).body if isinstance(n, ast.ClassDef) and n.name == "LocalWatchedHelper"]
    exec(compile(ast.Module(body=cls, type_ignores=[]), "hostlocalmedia.py", "exec"), ns)
    helper = ns["LocalWatchedHelper"]()
    assert helper.isMarkingAllowed() and helper.getWatchedState("video:a") == "watched"
    cfg.favourites_use_watched_flag.value = False
    assert not helper.isMarkingAllowed()
    cfg.favourites_use_watched_flag.value = True
    cfg.local_watched.value = False
    assert not helper.isMarkingAllowed() and helper.getWatchedState("video:a") == "none"
    assert src.count("LocalWatchedHelper('localmedia')") == 2
