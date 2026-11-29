# -*- coding: utf-8 -*-
#
#  Buffered playback in the debug log: a few lines per playback instead of one per segment - the download
#  rate every minute, each player start, each time the player read the buffer empty, and a summary at the
#  end. Tells a slow line (low rate, buffer runs) from a dead server (no new data) or a player problem
#  (rate fine, player leaves anyway) in a forum log, for every host.
#
import os
import time

from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, formatBytes


def _mbit(size, secs):
    return '%.2f Mbit/s' % (size * 8 / 1000000.0 / secs) if secs > 0 else '? Mbit/s'


class BufferStats(object):

    def __init__(self, filePath, downloaderName='', live=None, clock=time.time, log=printDBG):
        self.filePath = filePath
        self.clock = clock
        self.log = log
        now = clock()
        self.startedAt = now
        self.earlier = 0  # bytes of earlier downloader runs: a live rebuffer writes the file again from the start
        self.lastFileSize = 0
        self.sample = (now, 0)
        self.playerStarts = 0
        self.emptyRuns = 0
        self.restarts = 0
        self.stalls = 0
        self.waitSince = now
        self.waited = 0.0
        self.playerSince = None
        self.done = False
        self.log('BufferStats start: downloader[%s] live[%s]' % (downloaderName, live))

    def downloaded(self):
        try:
            size = os.path.getsize(self.filePath)
        except Exception:
            size = 0
        if size < self.lastFileSize:
            self.earlier += self.lastFileSize
        self.lastFileSize = size
        return self.earlier + size

    def _at(self, now):
        return '+%ds' % int(now - self.startedAt)

    def tick(self):
        # every minute: the data of the last minute, or that none came
        now = self.clock()
        total = self.downloaded()
        lastTime, lastTotal = self.sample
        self.sample = (now, total)
        state = 'playing' if self.playerSince is not None else 'buffering'
        if total <= lastTotal:
            self.stalls += 1
            self.log('BufferStats %s: no new data for %d s (%s, %s in total)' % (self._at(now), int(now - lastTime), state, formatBytes(float(total))))
        else:
            self.log('BufferStats %s: %s in %d s = %s (%s, %s in total)' % (self._at(now), formatBytes(float(total - lastTotal)), int(now - lastTime), _mbit(total - lastTotal, now - lastTime), state, formatBytes(float(total))))

    def downloaderRestart(self):
        # live streams: rebuffering drops the buffer file and starts the downloader again - called before, so the
        # bytes of this run still count
        self.downloaded()
        self.earlier += self.lastFileSize
        self.lastFileSize = 0
        self.restarts += 1
        self.log('BufferStats %s: downloader started again (%d)' % (self._at(self.clock()), self.restarts))

    def playerStart(self, bufferSize):
        now = self.clock()
        if self.playerSince is not None:
            return
        self.downloaded()  # keeps the last file size: the file may be gone at the summary
        waited = now - self.waitSince
        self.waited += waited
        self.playerStarts += 1
        self.playerSince = now
        self.log('BufferStats %s: player start %d after %.1f s buffering, buffer %s' % (self._at(now), self.playerStarts, waited, formatBytes(float(max(bufferSize, 0)))))

    def playerLeft(self, ret, stillDownloading):
        now = self.clock()
        self.downloaded()
        played = now - self.playerSince if self.playerSince is not None else 0
        self.playerSince = None
        self.waitSince = now
        if ret is None:
            # the player stopped by itself: it read the whole buffer
            if stillDownloading:
                self.emptyRuns += 1
                what = 'read the buffer empty (%d), still downloading' % self.emptyRuns
            else:
                what = 'reached the end of the buffer, download finished'
        else:
            what = 'left with [%s]' % ret
        self.log('BufferStats %s: player %s after %d s' % (self._at(now), what, int(played)))

    def summary(self):
        if self.done:
            return
        self.done = True
        now = self.clock()
        if self.playerSince is None:
            self.waited += now - self.waitSince
        duration = now - self.startedAt
        total = self.downloaded()
        self.log('BufferStats end after %d s: %s = %s on average, player starts %d, buffer read empty %d, buffering %d s, '
                 'minutes without new data %d, downloader restarts %d' % (int(duration), formatBytes(float(total)), _mbit(total, duration),
                                                                          self.playerStarts, self.emptyRuns, int(self.waited), self.stalls, self.restarts))
