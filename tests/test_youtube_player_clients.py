# -*- coding: utf-8 -*-
# Offline test for YoutubeIE._resolvePlayerResponse (issue #938): one request (ANDROID) for a normal video, VISIONOS only
# when ANDROID is refused, the IOS clients and ANDROID at the host of the apps only after a LOGIN_REQUIRED (bot wall), the
# TV client only when signed in, and the first refusal is the message the user sees.
import json
import sys

from test_hls_subtitles import PKG, env  # noqa: F401 - env is the fixture
from test_youtube_live_hls import _youtube

STREAMS = {"playabilityStatus": {"status": "OK"}, "streamingData": {"adaptiveFormats": [{"itag": 140, "url": "https://x/"}]}}
BOT = {"playabilityStatus": {"status": "LOGIN_REQUIRED", "reason": "Sign in to confirm you're not a bot"}}
GONE = {"playabilityStatus": {"status": "ERROR", "reason": "Video unavailable"}}
RELOAD = {"playabilityStatus": {"status": "UNPLAYABLE", "reason": "The page needs to be reloaded."}}
LIVE = {"playabilityStatus": {"status": "OK"}, "videoDetails": {"isLive": True}, "streamingData": STREAMS["streamingData"]}
SABR = {"playabilityStatus": {"status": "OK"}, "streamingData": {"serverAbrStreamingUrl": "https://x/", "adaptiveFormats": [{"itag": 140}]}}
PLAYER = "https://www.youtube.com/s/player/01234567/player_ias_tcl.vflset/en_US/base.js"
CIPHERED = {"playabilityStatus": {"status": "OK"}, "streamingData": {"adaptiveFormats": [{"itag": 140, "signatureCipher": "s=x"}]}}
WALL = ["3", "101", "92", "5", "apps3"]  # every anonymous try at the bot wall
AUTH = {"Authorization": "Bearer t"}


def _resolve(env, answers, auth=None):  # noqa: F811 - the fixture of test_hls_subtitles
    ie = _youtube(env)
    yt = sys.modules[PKG + ".libs.youtube_dl.extractor.youtube"]
    yt.json_loads = json.loads
    asked = []

    def getPage(url, params=None, post_data=None):
        if "/watch?" in url:
            asked.append("watch")
            return False, ""
        header = params["header"]
        client = header["X-YouTube-Client-Name"]
        asked.append(("apps" if "youtubei.googleapis.com" in url else "") + client)
        assert ("Authorization" in header) == (client == "7")
        # the visitorData belongs to VISIONOS and the TV client only, in the header and in the context
        assert header.get("X-Goog-Visitor-Id") == ("VISITOR" if client in ("101", "7") else None)
        assert ("'visitorData': 'VISITOR'" in post_data) == (client in ("101", "7"))
        assert ("'signatureTimestamp': 20802001" in post_data) == (client == "7")
        answer = answers.get(asked[-1])
        return (True, json.dumps(answer)) if answer else (False, "")

    ie.cm.getPage = getPage
    playerUrl, response = ie._resolvePlayerResponse("https://www.youtube.com/watch?v=abc", "abc", auth or {}, lambda: "VISITOR", lambda: ("20802001", PLAYER))[3:5]
    # only the addresses of the TV client need the player JS
    assert playerUrl == (PLAYER if asked[-1] == "7" and (response or {}).get("streamingData") else "")
    return asked, response, env.hostErrors


def test_normal_video_is_one_request(env):  # noqa: F811
    asked, response, errors = _resolve(env, {"3": STREAMS, "101": STREAMS}, AUTH)
    assert asked == ["3"] and response == STREAMS and not errors


def test_visionos_when_android_is_refused(env):  # noqa: F811
    for refusal in (BOT, GONE, RELOAD, None):
        asked, response, errors = _resolve(env, {"3": refusal, "101": STREAMS})
        assert asked == ["3", "101"] and response == STREAMS and not errors


def test_bot_wall_anonymous_stops_without_the_watch_page(env):  # noqa: F811
    asked, response, errors = _resolve(env, {"3": BOT, "101": BOT})
    assert asked == WALL and errors == [BOT["playabilityStatus"]["reason"]]


def test_first_refusal_is_shown_when_signed_in(env):  # noqa: F811
    asked, response, errors = _resolve(env, {"3": BOT, "101": BOT, "7": RELOAD}, AUTH)
    assert asked == WALL + ["7"] and errors == [BOT["playabilityStatus"]["reason"]]


def test_watch_page_stays_the_last_resort(env):  # noqa: F811
    asked, response, errors = _resolve(env, {"3": GONE, "101": GONE})
    assert asked == ["3", "101", "watch"] and errors == ["Video unavailable"]


def test_bot_wall_next_client_plays(env):  # noqa: F811
    for idx in range(2, len(WALL)):
        answers = dict((client, BOT) for client in WALL[:idx])
        answers[WALL[idx]] = STREAMS
        asked, response, errors = _resolve(env, answers, AUTH)
        assert asked == WALL[:idx + 1] and response == STREAMS and not errors


def test_signed_in_streams_are_played(env):  # noqa: F811
    answers = dict((client, BOT) for client in WALL)
    for streams in (STREAMS, CIPHERED):
        asked, response, errors = _resolve(env, dict(answers, **{"7": streams}), AUTH)
        assert asked == WALL + ["7"] and response == streams and not errors


def test_signed_in_live_fragments_and_sabr_are_not_played(env):  # noqa: F811
    answers = dict((client, BOT) for client in WALL)
    for streams in (LIVE, SABR):
        del env.hostErrors[:]
        asked, response, errors = _resolve(env, dict(answers, **{"7": streams}), AUTH)
        assert asked == WALL + ["7"] and response == BOT and errors == [BOT["playabilityStatus"]["reason"]]


def test_signed_in_live_with_hls_is_played(env):  # noqa: F811
    live = dict(LIVE, streamingData=dict(LIVE["streamingData"], hlsManifestUrl="https://x/hls"))
    answers = dict((client, BOT) for client in WALL)
    asked, response, errors = _resolve(env, dict(answers, **{"7": live}), AUTH)
    assert response == live and not errors


def test_solved_values_go_into_the_addresses(env):  # noqa: F811
    ie = _youtube(env)
    yt = sys.modules[PKG + ".libs.youtube_dl.extractor.youtube"]
    asked = []

    def solve(self, playerUrl, nList, sigList):
        asked.append((playerUrl, nList, sigList))
        return {"raw": "sol/ved"}, {"a=b": "b=a"}

    yt.CYTPlayerSolver.solve = solve
    plain = {"url": "https://x/v?itag=18&n=raw&c=TVHTML5"}
    ciphered = {"signatureCipher": "s=a%3Db&sp=sig&url=https%3A%2F%2Fx%2Fv%3Fitag%3D140%26n%3Draw"}
    unsolved = {"url": "https://x/v?itag=22&n=other"}
    assert ie._solveStreamUrls({"formats": [plain, unsolved], "adaptiveFormats": [ciphered]}, PLAYER)
    assert asked == [(PLAYER, ["raw", "other"], ["a=b"])]
    assert plain["url"] == "https://x/v?itag=18&n=sol%2Fved&c=TVHTML5"
    assert ciphered["url"] == "https://x/v?itag=140&n=sol%2Fved&sig=b%3Da"
    # googlevideo would refuse it
    assert "url" not in unsolved
    assert not ie._solveStreamUrls({"formats": [{"url": "https://x/v?n=other"}]}, PLAYER)
