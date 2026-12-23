# -*- coding: utf-8 -*-
# Offline test for ytchannelfeed.getVideoDetails: after three refusals (LOGIN_REQUIRED, YouTube's bot wall) in a row no
# more video details are asked for, and an unavailable or age-restricted video does not count as one.
import json
import os

import pytest

from test_hls_subtitles import PKG, ROOT, _load, _stubModule, env  # noqa: F401 - env is the fixture

BOT = {"playabilityStatus": {"status": "LOGIN_REQUIRED", "reason": "Sign in to confirm you're not a bot"}}
GONE = {"playabilityStatus": {"status": "ERROR", "reason": "Video unavailable"}}
AGE = {"playabilityStatus": {"status": "LOGIN_REQUIRED", "reason": "Sign in to confirm your age"},
       "videoDetails": {"author": "Channel", "lengthSeconds": "61", "viewCount": "5"}}


class _Cm(object):
    def __init__(self, answers):
        self.answers = answers
        self.asked = []

    def getPage(self, url, params=None, post_data=None):
        videoId = json.loads(post_data)["videoId"]
        self.asked.append(videoId)
        return True, json.dumps(self.answers[len(self.asked) - 1])


@pytest.fixture
def feed(env):  # noqa: F811
    _stubModule(PKG + ".p2p3")
    _load(PKG + ".p2p3.pVer", os.path.join(ROOT, "p2p3", "pVer.py"))
    _load(PKG + ".p2p3.manipulateStrings", os.path.join(ROOT, "p2p3", "manipulateStrings.py"))
    _stubModule(PKG + ".libs.e2ijson", loads=json.loads, dumps=json.dumps)
    return _load(PKG + ".libs.ytchannelfeed", os.path.join(ROOT, "libs", "ytchannelfeed.py"))


def _ask(feed, answers, count):
    cm = _Cm(answers)
    return cm, [feed.getVideoDetails("video%06d" % idx, cm) for idx in range(count)]


def test_stops_after_three_refusals(feed):
    cm, details = _ask(feed, [BOT] * 10, 10)
    assert len(cm.asked) == 3 and details == [None] * 10
    assert "video000003" not in feed._detailsCache  # not asked is not failed: tried again after the pause
    feed._detailsWall["until"] = 0
    assert feed.getVideoDetails("video000005", _Cm([AGE]))["channel"] == "Channel"


def test_other_answers_do_not_count(feed):
    cm, details = _ask(feed, [BOT, BOT, GONE, BOT, BOT, AGE, BOT, BOT], 8)
    assert len(cm.asked) == 8 and details[5]["views"] == "5"
