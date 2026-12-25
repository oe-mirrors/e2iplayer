# -*- coding: utf-8 -*-
#
###################################################
# LOCAL import
###################################################
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc, byteify, RemoveDisallowedFilenameChars, GetMovieMetaDataDir, AtomicWriteText

###################################################

###################################################
# FOREIGN import
###################################################
import hashlib
import io
import json
from copy import deepcopy
###################################################
# {
# "host":"",
# "title":"",
# "file_path":"",
#
# "tracks":
#    {
#        "audio":-1,
#        "audio_lang":"",  (language tag|title of the chosen audio track, see IPTVExtMoviePlayer._restoreAudioTrack)
#        "video":-1,
#        "subtitles":
#        {
#            "idx":-1,
#
#            "tracks":[
#                {"title":"", "id":"126", "provider":"opensubtitles.org", "lang":"pl", "delay_ms":0, "path":"/ole/sub_pl.srt", "encoding":""},
#                {"title":"", "id":"", "provider":"", "lang":"en", "delay_ms":0, "path":"/ole/sub_en.srt", "encoding":"windows-1250"},
#            ]
#        }
#    },
# "aspect_ratio":-1,
# "video_options":{"aspect":"4:3", "policy":None, "policy2":None, "videomode":None}
# "last_position":0
# }


def shortMetaFileName(fileName, maxBytes=250):
    # a file system takes 255 bytes for a name, a long title of a list gave OSError 36 and no saved position:
    # the start of the name and a hash of all of it (shorter names stay as they are, so their files are still found)
    raw = fileName.encode('utf-8')
    if len(raw) <= maxBytes:
        return fileName
    stem, _sep, ext = fileName.rpartition('.')
    digest = hashlib.md5(raw).hexdigest()
    keep = maxBytes - len(digest) - len(ext.encode('utf-8')) - 2
    return '%s_%s.%s' % (stem.encode('utf-8')[:keep].decode('utf-8', 'ignore'), digest, ext)


def localPrintDBG(txt):
    # printDBG(txt)
    pass


class IPTVMovieMetaDataHandler():
    META_DATA = {"host": "", "title": "", "file_path": "", "aspect_ratio": -1, "last_position": -1, "tracks": {"audio": -1, "video": -1, "subtitle": -1, "subtitles": {"idx": -1, "tracks": []}}}
    SUBTITLE_TRACK = {"title": "", "id": "", "provider": "", "lang": "", "delay_ms": 0, "path": "", "encoding": ""}
    EXTENSION = 'iptv'
    ENCODING = 'utf-8'

    def __init__(self, host="", title="", filePath=""):
        printDBG(">>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>... [%s]\n" % self.META_DATA)
        localPrintDBG("IPTVMovieMetaDataHandler.__init__ host[%s], title[%s], filePath[%s]" % (host, title, filePath))
        if "" != host:
            fileName = "{0}_{1}.{2}".format(host, title, self.EXTENSION)
        else:
            fileName = filePath.split('/')[-1] + '.' + self.EXTENSION

        self.filePath = GetMovieMetaDataDir(shortMetaFileName(RemoveDisallowedFilenameChars(fileName)))
        self.data = deepcopy(self.META_DATA)
        self.data.update({"host": host, "title": title, "file_path": filePath})
        self.isModified = False

    def load(self):
        localPrintDBG("IPTVMovieMetaDataHandler.load")
        sts = False
        try:
            try:
                with io.open(self.filePath, 'r', encoding=self.ENCODING, errors='replace', newline='') as fp:
                    data = byteify(json.loads(fp.read()))
                if data != {}:
                    sts = True
                    self.data.update(data)
            except IOError:
                # no metadata file yet - normal on the first open of a title
                pass
            except Exception:
                printExc()
        except Exception:
            printExc()
        return sts

    def save(self, force=False):
        localPrintDBG("IPTVMovieMetaDataHandler.save force[%s]" % force)
        sts = False
        if not force:
            force = self.isModified
        if force:

            try:
                AtomicWriteText(self.filePath, json.dumps(self.data), self.ENCODING, 'strict')
                sts = True
            except Exception:
                printExc()
        return sts

    ##################################################
    # AUDIO
    ##################################################
    def getAudioTrackIdx(self):
        localPrintDBG("IPTVMovieMetaDataHandler.getAudioTrackIdx")
        idx = -1
        try:
            idx = int(self.data['tracks']['audio'])
        except Exception:
            printExc()
        return idx

    def setAudioTrackIdx(self, idx):
        localPrintDBG("IPTVMovieMetaDataHandler.setAudioTrackIdx id[%s]" % idx)
        sts = False
        try:
            self.data['tracks']['audio'] = int(idx)
            sts = True
        except Exception:
            printExc()
        if sts:
            self.isModified = True
        return sts

    def getAudioTrackLang(self):
        # the language tag + title of the chosen track ("ger|Deutsch (Klare Sprache)"); '' when none was chosen
        try:
            return str(self.data['tracks'].get('audio_lang', '') or '')
        except Exception:
            printExc()
        return ''

    def setAudioTrackLang(self, key):
        try:
            self.data['tracks']['audio_lang'] = str(key or '')
            self.isModified = True
            return True
        except Exception:
            printExc()
        return False

    ##################################################
    # SUBTITLES EMBEDED
    ##################################################
    def getEmbeddedSubtileTrackIdx(self):
        localPrintDBG("IPTVMovieMetaDataHandler.getEmbeddedSubtileTrackIdx")
        idx = -1
        try:
            idx = int(self.data['tracks'].get('subtitle', -1))
        except Exception:
            printExc()
        return idx

    def setEmbeddedSubtileTrackIdx(self, idx):
        localPrintDBG("IPTVMovieMetaDataHandler.setEmbeddedSubtileTrackIdx id[%s]" % idx)
        sts = False
        try:
            self.data['tracks']['subtitle'] = int(idx)
            sts = True
        except Exception:
            printExc()
        if sts:
            self.isModified = True
        return sts

    ##################################################
    # SUBTITLES
    ##################################################
    def hasSubtitlesTracks(self):
        localPrintDBG("IPTVMovieMetaDataHandler.hasSubtitlesTracks")
        ret = False
        try:
            if len(self.data['tracks']['subtitles']['tracks']):
                ret = True
        except Exception:
            printExc()
        return ret

    def getSubtitlesTracks(self):
        localPrintDBG("IPTVMovieMetaDataHandler.getSubtitlesTracks")
        tracks = []
        try:
            for item in self.data['tracks']['subtitles']['tracks']:
                track = deepcopy(self.SUBTITLE_TRACK)
                track.update(item)
                tracks.append(track)
        except Exception:
            printExc()
        return tracks

    def getSubtitleTrack(self):
        localPrintDBG("IPTVMovieMetaDataHandler.getSubtitleTrack")
        track = None
        try:
            idx = self.getSubtitleIdx()
            if idx > -1:
                track = dict(self.SUBTITLE_TRACK, **self.data['tracks']['subtitles']['tracks'][idx])
        except Exception:
            printExc()
        return track

    def setSubtitleTrackEncoding(self, encoding):
        # the encoding found for the file of the current track
        try:
            idx = self.getSubtitleIdx()
            if idx > -1:
                self.data['tracks']['subtitles']['tracks'][idx]['encoding'] = encoding
                self.isModified = True
                return True
        except Exception:
            printExc()
        return False

    def setSubtitleTrackDelay(self, delay_ms):
        localPrintDBG("IPTVMovieMetaDataHandler.setSubtitleTrackDelay")
        sts = False
        try:
            if self.getSubtitleIdx() > -1:
                self.data['tracks']['subtitles']['tracks'][self.getSubtitleIdx()]['delay_ms'] = delay_ms
            sts = True
        except Exception:
            printExc()
        if sts:
            self.isModified = True
        return sts

    def getSubtitleTrackDelay(self):
        delay_ms = 0
        try:
            delay_ms = self.data['tracks']['subtitles']['tracks'][self.getSubtitleIdx()]['delay_ms']
        except Exception:
            printExc()
        return delay_ms

    def getSubtitleIdx(self):
        localPrintDBG("IPTVMovieMetaDataHandler.getSubtitleIdx")
        idx = -1
        try:
            # (asked for ten times a second during playback: no copy of the tracks)
            idx = self.data['tracks']['subtitles']['idx']
            if idx >= len(self.data['tracks']['subtitles']['tracks']):
                idx = -1
        except Exception:
            printExc()
        return idx

    def setSubtitleIdx(self, idx):
        localPrintDBG("IPTVMovieMetaDataHandler.setSubtitleIdx idx[%s]" % idx)
        sts = False
        try:
            if idx < len(self.getSubtitlesTracks()):
                self.data['tracks']['subtitles']['idx'] = idx
                sts = True
        except Exception:
            printExc()
        if sts:
            self.isModified = True
        return sts

    def addSubtitleTrack(self, subtitlesTrack):
        localPrintDBG("IPTVMovieMetaDataHandler.addSubtitleTrack")
        idx = -1
        try:
            track = deepcopy(self.SUBTITLE_TRACK)
            track.update(subtitlesTrack)
            localPrintDBG(">>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>> track[%s]" % track)
            self.data['tracks']['subtitles']['tracks'].append(track)
            idx = len(self.data['tracks']['subtitles']['tracks']) - 1
        except Exception:
            printExc()
        if idx > -1:
            self.isModified = True
        return idx

    def removeSubtitleTrack(self, idx):
        localPrintDBG("IPTVMovieMetaDataHandler.removeSubtitleTrack")
        sts = False
        currIdx = self.getSubtitleIdx()
        try:
            del self.data['tracks']['subtitles']['tracks'][idx]
            sts = True
            if currIdx == idx:
                self.setSubtitleIdx(-1)
        except Exception:
            printExc()
        if sts:
            self.isModified = True
        return sts

    ##################################################
    # SUBTITLES
    ##################################################
    def getVideoOption(self, option):
        localPrintDBG("IPTVMovieMetaDataHandler.getVideoOption")
        ret = None
        if 'video_options' in self.data:
            try:
                return self.data['video_options'].get(option, None)
            except Exception:
                printExc()
        return ret

    def setVideoOption(self, option, value):
        localPrintDBG("IPTVMovieMetaDataHandler.getVideoOption")
        sts = False
        try:
            if 'video_options' not in self.data:
                self.data['video_options'] = {}
            self.data['video_options'][option] = value
            sts = True
        except Exception:
            printExc()
        if sts:
            self.isModified = True
        return sts

    ##################################################
    # LAST POSITION
    ##################################################
    def getLastPosition(self):
        localPrintDBG("IPTVMovieMetaDataHandler.getLastPosition")
        lastPosition = -1
        try:
            lastPosition = self.data['last_position']
        except Exception:
            printExc()
        return lastPosition

    def setLastPosition(self, lastPosition):
        localPrintDBG("IPTVMovieMetaDataHandler.setLastPosition")
        sts = False
        try:
            self.data['last_position'] = lastPosition
            sts = True
        except Exception:
            printExc()
        if sts:
            self.isModified = True
        return sts
