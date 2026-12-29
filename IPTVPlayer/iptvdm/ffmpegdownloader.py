# -*- coding: utf-8 -*-
#
#  IPTV download manager API
#
#  $Id$
#
#  Last Modified: 28.12.2026
#   - the live check reads a local playlist from its file (was requested like a web address, traceback in the log)
#  20.12.2026
#   - a link's iptv_h264_level rewrites the SPS level (also buffered playback): the box decoders refuse level 6.0
#  06.12.2026
#   - progress lines without "frame=" ("size= time=", VTi ffmpeg 7.0.2 with -c copy, audio only) count as progress:
#     a complete download was INTERRUPTED
#   - a download of a merge:// link with iptv_extra_audios (the other audio renditions of the HLS master) muxes them as further
#     audio tracks with language / title, the link's own audio first and default; never MPEG-TS then
#  21.11.2026
#   - a download copies H.264 with constraint_set4/5 set to 0 (H264_FIX_OPTS, "Constrained High" of BongaCams ...:
#     sound without a picture on the boxes); other video codecs / ffmpeg before 5.0: the same run again without it
#  15.11.2026
#   - a host's "Create MKV" also wins over the resolver's ff_out_container (merge:// with HLS audio became .ts)
#  28.10.2026
#   - buffering live DASH starts 30 s behind the edge and reads those at once (-readrate_initial_burst, ffmpeg 6.1+;
#     older ones keep -re): with -re alone the 2 MB buffer of a 200 kbit/s stream took 80 s
#  26.10.2026
#   - a host's "Create MKV" (e2i_postprocess_container) sets the output container (HLS with "auto" became .ts)
#   - live DASH is read with -re: dashdec runs past the live edge otherwise (425 Too Early, buffering / recording
#     stopped after a few seconds)
#   - _execute(): the ffmpeg run on its own, DASHDownloader (dashdownloader.py) puts its parts together with it
#  25.10.2026
#   - a DASH link of getMPDLinksWithMeta (iptv_dash_sel) is read from the local filtered MPD (libs/dashmpd.py)
#     with only the chosen representations - -video_rep_index / -audio_rep_index came from an ffmpeg patch OE-A
#     no longer carries, ffmpeg 9 stopped at once with "Unrecognized option"
#   - a clean ffmpeg exit (code 0) of a fast download counts as finished when the last progress line plus its
#     speed (speed=167x) reaches the end (the final "Lsize=" line can get lost at the exit: was INTERRUPTED)
#  18.10.2026
#   - HLS segments refused by their extension (ffmpeg >= 7.1.1, "not in allowed_segment_extensions", vidara's
#     .js audio): the same run again with -allowed_segment_extensions ALL -extension_picky 0 for the HLS inputs
#     (without extension_picky when that build does not know it); older ffmpeg never gets the options
#  17.10.2026
#   - a DM download whose link names iptv_master_url takes that master playlist (program of the variant), the
#     variant again when the master gives nothing (masterFallback, without a second sidecar / live check);
#     ffmpeg's "[hls @ ...] Skip ('#EXT-X-...')" lines are left out of the log
#  12.10.2026
#   - a stopped live recording in MP4 / MOV keeps its name (ffmpeg still reopens the file by name for the index);
#     the live check also sends Authorization and cannot stop a download from starting
#   - stopping a live recording is its normal end: DOWNLOADED, renamed to its container and its .txt written (no
#     cover / subtitles: terminate() reports the finish at once) - live = the link says so, or its playlist (DASH
#     type "dynamic", HLS without #EXT-X-ENDLIST, read in a work thread at the start), else no duration from
#     ffmpeg; a single file (by its extension) is never live
#     (was INTERRUPTED and kept the requested .mp4 name over MPEG-TS); speed from the growing file when
#     ffmpeg's progress line has no bitrate (bitrate=N/A, live MPEG-TS: the list showed no B/s)
#  Earlier: 10.10.2026
#   - _dataAvail(): ffmpeg's lines before the stream mapping and its error lines go to the debug log
#     (each distinct error line once, capped, per-packet warnings left out).
#  Earlier: 31.08.2026
#   - _getDownloadSpeed()/_getDuration()/_getStartTime() null-guard their regex
#     matches (ffmpeg emits "N/A" progress fields that used to raise -> printExc
#     spam on nearly every line).
#   - _checkWorkingCallBack() always clears self.iptv_sys.
#   - _terminate() resolves the download even when self.console is already gone.
#   - _cmdFinished() honours ffmpeg's exit code and uses a completeness tolerance
#     (>=97% of the known duration) so segment rounding no longer marks a finished
#     download INTERRUPTED.
#   - updateStatistic() cross-checks the real on-disk file size so size/percent
#     never stalls at 0 when ffmpeg's own "size=" line is missing/lagging.
#   - HTTP inputs get -reconnect_streamed / -reconnect_delay_max / -rw_timeout so a
#     dropped or stalled connection recovers or fails instead of hanging.
#   - merge:// inputs are stream-mapped explicitly (audio_url -> :a, video_url ->
#     :v) so a stray track in one playlist can't shadow the intended stream; a DM
#     download whose link names iptv_master_url takes that master playlist instead.
#   - _fixFileExtension(): rename the output to the container ffmpeg actually
#     wrote (-f matroska -> .mkv etc.) instead of leaving it under the .mp4 name
#     the DM requested; the DM re-reads the path via getFullFileName().
#   Applies to every FFMPEGDownloader user (DASH, iptv_use_ffmpeg, kinoger, all
#   merge:// hosts), not only Arte.
#
###################################################
# LOCAL import
###################################################
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc, iptv_system, eConnectCallback, rm, WriteTextFile, GetNice, KeepDebugArtifact
from Plugins.Extensions.IPTVPlayer.tools.iptvtypes import strwithmeta
from Plugins.Extensions.IPTVPlayer.iptvdm.basedownloader import BaseDownloader
from Plugins.Extensions.IPTVPlayer.iptvdm.iptvdh import DMHelper
from Plugins.Extensions.IPTVPlayer.iptvdm.downloaderhelpers import SidecarMixin, shellQuote, h264FixOpts, h264FixRefused, fixMkvH264Header, fixMkvH264HeaderWhenDone, MKV_LANG_CODES
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _
from Plugins.Extensions.IPTVPlayer.libs import dashmpd
from Plugins.Extensions.IPTVPlayer.libs.pCommon import maskSecrets
###################################################
from Plugins.Extensions.IPTVPlayer.p2p3.manipulateStrings import strDecode
###################################################
# FOREIGN import
###################################################
from Tools.BoundFunction import boundFunction
from Components.config import config
from enigma import eConsoleAppContainer
import re
import datetime
###################################################


MANIFEST_MAX_BYTES = 4 * 1024 * 1024


def manifestIsLive(url, getPage=None):
    # whether an HLS / DASH source is live, from its own playlist: a DASH manifest of type "dynamic", an HLS media
    # playlist without #EXT-X-ENDLIST (a master playlist: its first variant); None when it cannot be read.
    # getPage: pCommon's (the tests hand in their own)
    if getPage is None:
        from Plugins.Extensions.IPTVPlayer.libs.pCommon import common
        getPage = common().getPage
    from Plugins.Extensions.IPTVPlayer.p2p3.UrlParse import urljoin
    meta = getattr(url, 'meta', None) or {}
    header = dict((key, meta[key]) for key in ('User-Agent', 'Referer', 'Origin', 'Cookie', 'Authorization') if meta.get(key))
    url = str(url)
    for _step in range(2):
        try:
            # never more than a playlist: a media file behind the url (a link whose parts became files) was read
            # whole into enigma2's memory, 1.9 GB of ARTE film -> out of memory
            if url.startswith('/'):
                # a playlist a resolver wrote to a local file
                with open(url, 'rb') as fp:
                    sts, data = True, fp.read(MANIFEST_MAX_BYTES)
            else:
                sts, data = getPage(url, {'header': header, 'return_data': True, 'timeout': 15, 'max_data_size': MANIFEST_MAX_BYTES})
        except Exception:
            printExc()
            return None
        if sts and data and len(data) >= MANIFEST_MAX_BYTES:
            # cut off: no playlist, or not all of it (its end mark may be missing)
            return None
        data = strDecode(data) if sts and data else ''
        if '<MPD' in data[:4096]:
            return re.search(r'<MPD\b[^>]*\btype\s*=\s*["\']dynamic', data) is not None
        if '#EXTM3U' not in data[:1024]:
            return None
        if '#EXT-X-STREAM-INF' not in data:
            return '#EXT-X-ENDLIST' not in data and '#EXT-X-PLAYLIST-TYPE:VOD' not in data
        variants = [line.strip() for line in data.splitlines() if line.strip() and not line.strip().startswith('#')]
        if not variants:
            return None
        url = urljoin(url, variants[0])
    return None


###################################################
# One instance of this class can be used only for
# one download
###################################################


class FFMPEGDownloader(BaseDownloader, SidecarMixin):

    # a download counts as complete once this fraction of the known duration is
    # reached - ffmpeg's segment-summed duration and its final time= often differ
    # by a segment, so an exact match must not be required
    DURATION_COMPLETE_RATIO = 0.97
    # a clean exit (code 0) may lose ffmpeg's final progress line: the last one plus speed x max(1, seconds since
    # it) also counts - only while that line is at most this many seconds old (else the download had stalled)
    PROGRESS_EXTRAPOLATE_SECS = 3
    # ... and only when that line is already this close to the end (box: 96.9 % at 167x)
    PROGRESS_EXTRAPOLATE_MIN_RATIO = 0.95

    # ffmpeg output lines written to the debug log after the stream mapping (before it every line is logged);
    # ERROR_SPAM lines repeat per packet or per retry and are never logged, each distinct error line is logged
    # once and at most MAX_ERROR_LINES per download
    ERROR_LINE = re.compile(r'(?i)\b(?:error|failed|invalid|forbidden|denied|not found|server returned|unauthorized|timed out|refused|unable to|reset by peer)\b')
    ERROR_SPAM = re.compile(r'(?i)invalid dts|non-monotonous|will reconnect at|\[hls @ [^\]]+\] skip \(')
    MAX_ERROR_LINES = 20

    # extra input options for HTTP(S) sources: recover from dropped connections
    # and give up on a stalled socket instead of hanging forever (rw_timeout is in
    # microseconds)
    HTTP_INPUT_OPTS = ('-reconnect', '1', '-reconnect_streamed', '1',
                       '-reconnect_delay_max', '30', '-rw_timeout', '60000000')

    # ffmpeg >= 7.1.1 refuses HLS segments whose name does not end in a media extension (vidara's audio: .js):
    # "... is not in allowed_segment_extensions". Only after that error the HLS inputs get these options - older
    # builds never print it and would stop at an option they do not know
    SEGMENT_EXT_OPTS = (('-allowed_segment_extensions', 'ALL', '-extension_picky', '0'), ('-allowed_segment_extensions', 'ALL'))

    # buffering live DASH: the start this many seconds behind the edge, read at once (_liveBufferBurst); the
    # option came with ffmpeg 6.1, the version is read by isWorkingCorrectly() (ffmpeg -version)
    LIVE_BUFFER_BURST = 30
    READRATE_BURST_FFMPEG = (6, 1)
    FFMPEG_VERSION = (0, 0)

    # -f <container> -> the extension the finished file should actually carry
    CONTAINER_EXT = {'matroska': '.mkv', 'webm': '.webm', 'mpegts': '.ts',
                     'mp4': '.mp4', 'mov': '.mp4', 'flv': '.flv'}
    KNOWN_EXT = ('.mp4', '.mkv', '.ts', '.webm', '.mov', '.flv', '.avi', '.m4v')
    # e2i_postprocess_container of a host link -> -f <container>
    POSTPROCESS_CONTAINER = {'mkv': 'matroska', 'matroska': 'matroska', 'mp4': 'mp4',
                             'ts': 'mpegts', 'mpegts': 'mpegts', 'webm': 'webm'}
    # file extension of a source -> its container (the "auto" output format)
    SOURCE_CONTAINER = (('.mp4', 'mp4'), ('.m4v', 'mp4'), ('.mov', 'mp4'), ('.webm', 'webm'),
                        ('.flv', 'flv'), ('.ts', 'mpegts'), ('.mkv', 'matroska'))

    def __init__(self):
        printDBG('FFMPEGDownloader.__init__ ----------------------------------')
        BaseDownloader.__init__(self)

        # instance of E2 console
        self.console = None
        self.iptv_sys = None
        self._initSidecarState()
        self.totalDuration = 0
        self.downloadDuration = 0
        self.liveStream = False
        self.headerReceived = False
        self.loggedErrors = set()
        self.speedFromProgress = False  # ffmpeg's progress line gave a speed (bitrate x speed)
        self.progressSpeed = 0.0  # speed factor of the last progress line (speed=167x), for _looksComplete
        self.progressTime = None  # when the last progress line came
        self.lastProgressLine = ''
        self.sizeSample = None  # (time, file size) of the last statistic update, for the speed without it
        self.liveState = {}  # {'live': True / False / None} from the source's own playlist (_startLiveCheck)
        self.parseReObj = {}
        self.parseReObj['start_time'] = re.compile(r'\sstart\:\s*?([0-9]+?)\.')
        self.parseReObj['duration'] = re.compile(r'[\s=]([0-9]+?)\:([0-9]+?)\:([0-9]+?)\.')
        self.parseReObj['size'] = re.compile(r'size=\s*?([0-9]+?)([kK][iI]?[bB])', re.IGNORECASE)
        self.parseReObj['bitrate'] = re.compile(r'bitrate=\s*?([0-9]+?(?:\.[0-9]+?)?)kbits')
        self.parseReObj['speed'] = re.compile(r'speed=\s*?([0-9]+?(?:\.[0-9]+?)?)x')

        self.ffmpegOutputContener = 'matroska'
        self.fileCmdPath = ''
        # the DM download path sets this so the finished file may be renamed to
        # its real container extension; stays False for buffered playback, where
        # the player already holds the file open under the requested name
        self.allowFinalRename = False
        # the merge:// link to run again when a master playlist gave nothing (start())
        self.masterFallback = None
        self.fallbackRun = False  # start() of the variant after a master that gave nothing
        # HLS segments with other extensions (.js ...): 0 = ffmpeg's defaults, 1 = SEGMENT_EXT_OPTS, 2 = without
        # extension_picky (ffmpeg builds that have the extension check but not that option)
        self.segmentExtLevel = 0
        self.segmentExtRefused = False
        self.segmentExtUnknownOption = False
        self.runUrl = None
        # H264_FIX_OPTS in a download; off for the rest of it when ffmpeg refused them (h264FixRefused)
        self.h264Fix = True
        self.h264FixUsed = False  # this ffmpeg run has them
        self.h264FixRefused = False

    def __del__(self):
        printDBG("FFMPEGDownloader.__del__ ----------------------------------")

    def getName(self):
        return "ffmpeg"

    def isWorkingCorrectly(self, callBackFun):
        self.iptv_sys = iptv_system(DMHelper.GET_FFMPEG_PATH() + " -version 2>&1 ", boundFunction(self._checkWorkingCallBack, callBackFun))

    def _checkWorkingCallBack(self, callBackFun, code, data):
        reason = ''
        sts = True
        if code == 0:
            # "ffmpeg version 9.0.2" / "n6.1.1"; a git build ("N-12345-g...") stays unknown
            match = re.search(r'ffmpeg version n?(\d+)\.(\d+)', strDecode(data or ''))
            if match:
                FFMPEGDownloader.FFMPEG_VERSION = (int(match.group(1)), int(match.group(2)))
        if code != 0:
            ffmpegBinaryName = DMHelper.GET_FFMPEG_PATH()
            if ffmpegBinaryName == '':
                ffmpegBinaryName = 'ffmpeg'
            sts = False
            if code == 127:
                reason = _('Utility "%s" can not be found.') % ffmpegBinaryName
            else:
                reason = data
        self.iptv_sys = None
        callBackFun(sts, reason)

    def start(self, url, filePath, params={}):
        '''
            Owervrite start from BaseDownloader
        '''
        self.url = url
        self.filePath = filePath
        self.downloaderParams = params
        self.fileExtension = ''  # should be implemented in future
        self.outData = ''
        self.contentType = 'unknown'
        self.speedFromProgress = False
        self.progressSpeed = 0.0
        self.progressTime = None
        self.lastProgressLine = ''
        self.sizeSample = None

        cmdTab = [DMHelper.GET_FFMPEG_PATH(), '-y']
        tmpUri = strwithmeta(url)
        fallbackRun, self.fallbackRun = getattr(self, 'fallbackRun', False), False
        self.segmentExtRefused = False
        self.segmentExtUnknownOption = False
        self.runUrl = url  # what a run with the segment options starts again
        if not fallbackRun:
            self.segmentExtLevel = 0
            self.h264Fix = True
        self.h264FixRefused = False
        segmentExtOpts = self.SEGMENT_EXT_OPTS[self.segmentExtLevel - 1] if self.segmentExtLevel else ()
        isHls = tmpUri.meta.get('iptv_proto', '') == 'm3u8'
        if not fallbackRun:
            # (the variant after a master that gave nothing keeps the sidecar lookup and live check already running)
            self._prepareSidecarData(tmpUri.meta)
            try:
                self._startLiveCheck(tmpUri.meta)  # optional: the download must not depend on it
            except Exception:
                printExc()
                self.liveState = {}

        if 'iptv_m3u8_live_start_index' in tmpUri.meta:
            cmdTab.extend(['-live_start_index', str(tmpUri.meta['iptv_m3u8_live_start_index'])])

        if 'iptv_m3u8_key_uri_replace_old' in tmpUri.meta and 'iptv_m3u8_key_uri_replace_new' in tmpUri.meta:
            cmdTab.extend(['-key_uri_old', str(tmpUri.meta['iptv_m3u8_key_uri_replace_old']), '-key_uri_new', str(tmpUri.meta['iptv_m3u8_key_uri_replace_new'])])

        def _addHttpOpts(cmdTab, meta):
            headers = []
            try:
                for key in meta:
                    if key == 'Range':
                        continue
                    elif key == 'User-Agent':
                        cmdTab.extend(['-user_agent', meta[key]])
                    elif key == 'Referer':
                        cmdTab.extend(['-referer', meta[key]])
                    elif key == 'Origin':
                        headers.append('%s: %s' % (key, meta[key]))
                    elif key in ['Cookie', 'Authorization']:
                        headers.append('%s: %s' % (key, meta[key]))
                    elif key == 'http_proxy':
                        # the proxy was ignored here (also used for the HLS / DASH segments)
                        cmdTab.extend(['-http_proxy', meta[key]])
            except Exception:
                printExc()

            if len(headers):
                cmdTab.extend(['-headers', '\r\n'.join(headers) + '\r\n'])

        mapOpts = []
        self.masterFallback = None
        masterUrl = '%s' % tmpUri.meta.get('iptv_master_url', '')
        if self.allowFinalRename and masterUrl.lower().startswith(('http://', 'https://')):
            # DM download of a merge:// HLS variant: some ffmpeg builds (5.1.x) stop after a second on the separate
            # video/audio media playlists of a low-latency stream, the master runs. iptv_master_program = the
            # variant's program in the master (its streams optional: "?"; without it ffmpeg picks the best one);
            # iptv_master_<header> = the headers the master needs. The master link can be used once only: when it
            # gives nothing (a restart in the download manager), the download runs again with the variant
            fallbackMeta = dict(tmpUri.meta)
            fallbackMeta.pop('iptv_master_url', None)
            self.masterFallback = strwithmeta('%s' % tmpUri, fallbackMeta)
            masterMeta = dict(tmpUri.meta)
            for headerName in ('User-Agent', 'Referer', 'Origin', 'Cookie'):
                headerValue = masterMeta.get('iptv_master_' + headerName.lower().replace('-', '_'))
                if headerValue:
                    masterMeta[headerName] = headerValue
            program = '%s' % tmpUri.meta.get('iptv_master_program', '')
            if program.isdigit():
                mapOpts = ['-map', '0:p:%s:v:0?' % program, '-map', '0:p:%s:a:0?' % program]
            printDBG("FFMPEGDownloader::start master playlist instead of the variant, program[%s]%s" % (program, '' if mapOpts else ' (ffmpeg picks the streams)'))
            tmpUri = strwithmeta(masterUrl, masterMeta)
            self.url = tmpUri
        if self.url.startswith("merge://"):
            try:
                urlsKeys = self.url.split('merge://', 1)[1].split('|')
                for idx, item in enumerate(urlsKeys):
                    oneUrl = tmpUri.meta[item]
                    oneMeta = dict(tmpUri.meta)
                    if '://' in str(oneUrl):
                        # (a local file has no user_agent / headers options: "Option not found", ffmpeg stops)
                        _addHttpOpts(cmdTab, oneMeta)
                    if str(oneUrl).lower().startswith(('http://', 'https://')):
                        cmdTab.extend(self.HTTP_INPUT_OPTS)
                    if segmentExtOpts and (isHls or '.m3u8' in str(oneUrl).lower()):
                        cmdTab.extend(segmentExtOpts)
                    cmdTab.extend(self._localPlaylistOpts(oneUrl))
                    cmdTab.extend(['-i', oneUrl])
                    if 'audio' in item:
                        mapOpts += ['-map', '%d:a' % idx]
                    elif 'video' in item:
                        mapOpts += ['-map', '%d:v' % idx]
                    else:
                        mapOpts += ['-map', str(idx)]
                mapOpts += self._extraAudioOpts(tmpUri.meta, len(urlsKeys), cmdTab, _addHttpOpts)
            except Exception:
                printExc()
                mapOpts = []
        else:
            if "://" in self.url:
                url, httpParams = DMHelper.getDownloaderParamFromUrlWithMeta(tmpUri, True)
                _addHttpOpts(cmdTab, httpParams)
                if self.url.lower().startswith(('http://', 'https://')):
                    cmdTab.extend(self.HTTP_INPUT_OPTS)
            else:
                url = self.url
            burst = self._liveBufferBurst(tmpUri.meta)
            if tmpUri.meta.get('iptv_dash_sel'):
                # the MPD with only the chosen video / audio representation (dashdec opens all of them otherwise)
                url = dashmpd.localManifestUrl(tmpUri, startDelay=burst) or url
            if burst:
                # buffering: the start that much behind the live edge, read at once - then at its own pace
                cmdTab.extend(['-readrate', '1', '-readrate_initial_burst', str(burst)])
            elif tmpUri.meta.get('iptv_livestream') and self._isDashSource(tmpUri.meta):
                # live DASH at its own pace: dashdec does not wait at the live edge, a copy as fast as ffmpeg can
                # asks for segments that do not exist yet (livesim: 425 Too Early until it gives up after 100)
                cmdTab.append('-re')
            if segmentExtOpts and (isHls or '.m3u8' in str(url).lower()):
                cmdTab.extend(segmentExtOpts)
            cmdTab.extend(self._localPlaylistOpts(url))
            cmdTab.extend(['-i', url])

        cmdTab.extend(mapOpts)
        outContainer = self._outContainer()
        cmdTab.extend(['-c:v', 'copy', '-c:a', 'copy'])
        level = str(strwithmeta(self.url).meta.get('iptv_h264_level', '') or '')
        self.h264FixUsed = self._useH264Fix() or (bool(level) and self.h264Fix and self._ffmpegHasH264Fix())
        if self.h264FixUsed:
            cmdTab.extend(h264FixOpts(level))
        if outContainer in ('mp4', 'mov'):
            # index at the start of the finished file, so players can seek in it right away
            cmdTab.extend(['-movflags', '+faststart'])
        cmdTab.extend(['-f', outContainer, self.filePath])
        self._execute(cmdTab)

        if not fallbackRun:
            self.onStart()
        return BaseDownloader.CODE_OK

    def _extraAudios(self, meta):
        # the further audio tracks a download takes along: download manager only, and when the setting is on
        extras = [extra for extra in (meta.get('iptv_extra_audios') or []) if isinstance(extra, dict) and extra.get('url')]
        if not extras or not self.allowFinalRename or not config.plugins.iptvplayer.download_all_audio.value:
            return []
        return extras

    def _extraAudioOpts(self, meta, firstInput, cmdTab, addHttpOpts):
        # a download only: the further audio renditions of a merge:// link (iptv_extra_audios = [{'url', 'lang',
        # 'title'}] from getDirectM3U8Playlist) as own inputs after the link's ones (cmdTab gets their -i), their -map and every audio
        # track's language / title (returned); the link's own audio stays the first and default track
        extras = self._extraAudios(meta)
        if not extras:
            return []
        opts = []
        tracks = [(meta.get('iptv_audio_lang', ''), meta.get('iptv_audio_label', ''))]
        for idx, extra in enumerate(extras, firstInput):
            extraUrl = str(extra['url'])
            if '://' in extraUrl:
                addHttpOpts(cmdTab, dict(meta))
            if extraUrl.lower().startswith(('http://', 'https://')):
                cmdTab.extend(self.HTTP_INPUT_OPTS)
            cmdTab.extend(self._localPlaylistOpts(extraUrl))
            cmdTab.extend(['-i', extraUrl])
            opts += ['-map', '%d:a' % idx]
            tracks.append((extra.get('lang', ''), extra.get('title', '')))
        for n, (lang, title) in enumerate(tracks):
            code = str(lang or '').strip().lower().split('-')[0]
            code = MKV_LANG_CODES.get(code, code if len(code) == 3 and code.isalpha() else '')
            if code:  # Matroska wants ISO 639-2 ("de" -> "ger", a 3-letter code of the master as it is)
                opts += ['-metadata:s:a:%d' % n, 'language=%s' % code]
            if title:
                opts += ['-metadata:s:a:%d' % n, 'title=%s' % title]
            opts += ['-disposition:a:%d' % n, 'default' if n == 0 else '0']
        printDBG("FFMPEGDownloader::start %d further audio tracks %s" % (len(extras), [title for lang, title in tracks]))
        return opts

    def _useH264Fix(self):
        # only a download in the download manager: buffered playback goes to exteplayer3, which fixes such streams
        # itself (and must not wait for a second run). ffmpeg before 5.0 has no such option (a git build reads 0.0)
        if not self.allowFinalRename or not self.h264Fix:
            return False
        return self._ffmpegHasH264Fix()

    def _ffmpegHasH264Fix(self):
        # ffmpeg before 5.0 has no such option (a git build reads 0.0). A link's iptv_h264_level (an SPS level the
        # decoders refuse) also applies to buffered playback: exteplayer3 does not change the level
        return self.FFMPEG_VERSION == (0, 0) or self.FFMPEG_VERSION >= (5, 0)

    def _execute(self, cmdTab):
        # ffmpeg with these arguments (through cmdwrap: no shell quoting), its output to _dataAvail, its end to
        # _cmdFinished
        self.fileCmdPath = self.filePath + '.iptv.cmd'
        rm(self.fileCmdPath)
        WriteTextFile(self.fileCmdPath, '|'.join(cmdTab))

        cmd = '/usr/bin/cmdwrap' + (' "%s" "|" %s ' % (shellQuote(self.fileCmdPath), GetNice() + 2))

        printDBG("FFMPEGDownloader::start cmd[%s]" % maskSecrets(cmd))

        self.console = eConsoleAppContainer()
        self.console_appClosed_conn = eConnectCallback(self.console.appClosed, self._cmdFinished)
        self.console_stderrAvail_conn = eConnectCallback(self.console.stderrAvail, self._dataAvail)
        self.console.execute(cmd)

        self.status = DMHelper.STS.DOWNLOADING

    @staticmethod
    def _localPlaylistOpts(url):
        # a playlist the plugin wrote itself (a local file) with http segments: ffmpeg opens the segments of a
        # local playlist only with "file,crypto,data" ("Protocol 'https' not on whitelist"), and a local key file
        # without a media extension not at all ("blocked for security reasons")
        url = str(url)
        if '://' in url or '.m3u8' not in url.lower():
            return []
        return ['-protocol_whitelist', 'file,crypto,data,http,https,tcp,tls', '-allowed_extensions', 'ALL']

    def _liveBufferBurst(self, meta):
        # seconds of a live DASH link read at once when buffering (-readrate_initial_burst, ffmpeg 6.1+): with -re
        # alone the buffer filled only as fast as the stream plays (livesim 200 kbit/s: 80 s to the 2 MB start)
        if self.allowFinalRename or not meta.get('iptv_livestream') or not meta.get('iptv_dash_sel'):
            return 0
        if self.FFMPEG_VERSION < self.READRATE_BURST_FFMPEG:
            return 0
        return self.LIVE_BUFFER_BURST

    def _getDuration(self, data):
        try:
            obj = self.parseReObj['duration'].search(data)
            if obj:
                return 3600 * int(obj.group(1)) + 60 * int(obj.group(2)) + int(obj.group(3))
        except Exception:
            printExc()
        return 0

    def _getStartTime(self, data):
        try:
            obj = self.parseReObj['start_time'].search(data)
            if obj:
                return int(obj.group(1))
        except Exception:
            printExc()
        return 0

    def _getFileSize(self, data):
        try:
            match = self.parseReObj['size'].search(data)
            if match:
                return int(match.group(1)) * 1024
        except Exception:
            printExc()
        return 0

    def _getDownloadSpeed(self, data):
        try:
            bitrateObj = self.parseReObj['bitrate'].search(data)
            speedObj = self.parseReObj['speed'].search(data)
            if bitrateObj is None or speedObj is None:
                return 0
            return int(float(bitrateObj.group(1)) * float(speedObj.group(1)) * 1000 / 8)
        except Exception:
            printExc()
        return 0

    def _logOutputLine(self, item):
        if self.ERROR_SPAM.search(item):
            return
        if self.ERROR_LINE.search(item):
            # error lines often start with a long signed URL - keep head and tail so the reason at the end survives
            if item in self.loggedErrors or len(self.loggedErrors) >= self.MAX_ERROR_LINES:
                return
            self.loggedErrors.add(item)
            if len(item) > 400:
                item = item[:150] + ' ... ' + item[-150:]
        elif self.headerReceived:
            return
        else:
            item = item[:300]
        printDBG('FFMPEGDownloader ffmpeg: %s' % item)

    @staticmethod
    def _isProgressLine(item):
        # ffmpeg's progress line: "frame=... size=... time=..." with video, "size=... time=..." without frame= for audio
        # only and for every -c copy run of some builds (VTi ffmpeg 7.0.2) - read as progress as well, else the
        # downloaded duration stays 0 and a complete download counts as interrupted
        return 'frame=' in item or ('size=' in item and 'time=' in item)

    def _dataAvail(self, data):
        if None is data:
            return

        data = self.outData + strDecode(data).replace('\n', '\r')

        # ffmpeg separates progress updates with a bare CR; the text after the last
        # CR is always the still-incomplete chunk - hold it for the next call
        data = data.split('\r')
        self.outData = data.pop()

        for item in data:
            # what ffmpeg says before the stream mapping and every error line go to the log (the progress lines stay
            # silent) - without them a failed download left no reason behind
            progressLine = self._isProgressLine(item)
            if item.strip() and not progressLine and not item.lstrip().startswith('size='):
                self._logOutputLine(item)
            if 'allowed_segment_extensions' in item:
                self.segmentExtRefused = True
            elif 'extension_picky' in item and ('Unrecognized' in item or 'not found' in item):
                self.segmentExtUnknownOption = True
            elif self.h264FixUsed and h264FixRefused(item):
                self.h264FixRefused = True
            if not self.headerReceived:
                if 'Duration:' in item:
                    duration = self._getDuration(item) - self._getStartTime(item)
                    if duration > 0 and (duration < self.totalDuration or 0 == self.totalDuration):
                        self.totalDuration = duration
                elif 'Stream mapping:' in item:
                    self.headerReceived = True
                    if self.totalDuration == 0:
                        self.liveStream = True

            if progressLine:
                self.lastUpadateTime = self.progressTime = datetime.datetime.now()
                self.lastProgressLine = item.strip()
                speedObj = self.parseReObj['speed'].search(item)
                self.progressSpeed = float(speedObj.group(1)) if speedObj else 0.0

                # ffmpeg's speed when this line has one, else the growing file's (updateStatistic)
                speed = self._getDownloadSpeed(item)
                self.speedFromProgress = bool(speed)
                if speed:
                    self.downloadSpeed = speed

                fileSize = self._getFileSize(item)
                if fileSize > self.localFileSize:
                    self.localFileSize = fileSize

                # downloaded duration is a plain progress counter - keep it
                # advancing from every progress line, not only when the parsed
                # size grows (updateStatistic() now also bumps localFileSize from
                # disk, which would otherwise freeze this)
                duration = self._getDuration(item)
                if duration > self.downloadDuration:
                    self.downloadDuration = duration

    def _terminate(self):
        printDBG("FFMPEGDownloader._terminate")
        self._terminateSidecar()
        if None is not self.iptv_sys:
            self.iptv_sys.kill()
            self.iptv_sys = None
        if DMHelper.STS.DOWNLOADING == self.status:
            if self.console:
                # self.console.sendCtrlC()
                self.console.sendCtrlC()  # kill # produce zombies
            self._cmdFinished(-1, True)
            return BaseDownloader.CODE_OK
        return BaseDownloader.CODE_NOT_DOWNLOADING

    def _cmdFinished(self, code, terminated=False):
        printDBG("FFMPEGDownloader._cmdFinished code[%r] terminated[%r]" % (code, terminated))

        # fix 241026: the last progress line ("... Lsize= ... time=<end>") may still sit in the held-back chunk -
        # parse it, else a fast download (ffmpeg 9 at 170x speed: ~90 s of media between two progress lines) ends
        # below DURATION_COMPLETE_RATIO and counts as interrupted although the whole file is there (box log, cda)
        if getattr(self, 'outData', ''):
            self._dataAvail('\r')

        if not KeepDebugArtifact('debug_keep_ffmpeg_cmd'):
            rm(self.fileCmdPath)

        # break circular references
        if None is not self.console:
            self.console_appClosed_conn = None
            self.console_stderrAvail_conn = None
            self.console = None

        self._refreshLocalFileSize()
        printDBG("FFMPEGDownloader._cmdFinished total[%s] downloaded[%s] size[%s] speed[%sx] last[%s]" % (self.totalDuration, self.downloadDuration, self.localFileSize, getattr(self, 'progressSpeed', 0), getattr(self, 'lastProgressLine', '')[-200:]))

        if not terminated and 0 >= self.localFileSize and self.runUrl is not None and self.h264FixUsed and self.h264FixRefused:
            # HEVC / VP9 ... or an ffmpeg without the option: it stopped before writing anything
            printDBG("FFMPEGDownloader h264_metadata refused -> again without it")
            self.h264Fix = False
            self.fallbackRun = True  # same download: no second sidecar / live check / onStart
            self.start(self.runUrl, self.filePath, self.downloaderParams)
            return

        if not terminated and 0 >= self.localFileSize and self.runUrl is not None:
            level = 0
            if self.segmentExtRefused and self.segmentExtLevel == 0:
                level = 1
            elif self.segmentExtUnknownOption and self.segmentExtLevel == 1:
                level = 2
            if level:
                printDBG("FFMPEGDownloader segments refused by their extension -> again with %s" % ' '.join(self.SEGMENT_EXT_OPTS[level - 1]))
                self.segmentExtLevel = level
                self.fallbackRun = True  # same download: no second sidecar / live check / onStart
                self.start(self.runUrl, self.filePath, self.downloaderParams)
                return

        fallback = getattr(self, 'masterFallback', None)
        if not terminated and fallback is not None and 0 >= self.localFileSize:
            # the master link gave nothing (used up already, e.g. a restart in the download manager): the variant
            printDBG("FFMPEGDownloader master playlist gave nothing -> again with the variant")
            self.fallbackRun = True
            self.start(fallback, self.filePath, self.downloaderParams)
            return

        # a live recording has no end of its own: stopping it in the download manager is how it ends
        liveStop = terminated and self.allowFinalRename and 0 < self.localFileSize and self._isLiveRecording()
        if liveStop:
            printDBG("FFMPEGDownloader live recording stopped -> kept as finished file")
            self.status = DMHelper.STS.DOWNLOADED
        elif terminated:
            self.status = DMHelper.STS.INTERRUPTED
        elif 0 >= self.localFileSize:
            self.status = DMHelper.STS.ERROR
        elif not self._looksComplete(code) and (self.allowFinalRename or code not in (0, None)):
            # short file: a clean ffmpeg exit here is odd, a non-zero one is a real
            # failure - either way it is not a finished download. fix 241026: buffered playback
            # (allowFinalRename unset) plays what a clean exit left - the progress count can lag
            # behind a very fast download, and the player shows itself where the file ends
            self.status = DMHelper.STS.INTERRUPTED if code in (0, None) else DMHelper.STS.ERROR
        else:
            # whole timeline present -> keep it even if ffmpeg exited non-zero on a
            # trailing segment glitch (common with -c copy of HLS)
            self.status = DMHelper.STS.DOWNLOADED

        if liveStop:
            # stopped in the download manager: terminate() reports the finish itself (onFinish), so only what runs
            # at once - the real file name and the .txt; no cover or subtitles, they would finish after that report.
            # MP4 / MOV keep their name: ffmpeg, stopped just now, still reopens the file by name for the index
            # (+faststart)
            if self._outContainer() not in ('mp4', 'mov'):
                self._fixFileExtension()
                # each SPS / PPS once in the H.264 header of an MKV (Enigma2 media player) - once ffmpeg, stopped
                # just now, has written the end of the file
                fixMkvH264HeaderWhenDone(self.filePath)
            if self.sidecarEnabled:
                self._writeTxtSidecar(self.filePath)
            return

        if not terminated:
            # ffmpeg has stopped writing -> name the file after its real container,
            # even for a partial (an incomplete .mkv is still an .mkv)
            self._fixFileExtension()
            if self.allowFinalRename:
                # each SPS / PPS once in the H.264 header of an MKV (Enigma2 media player)
                fixMkvH264Header(self.filePath)
            # sidecar (.txt/.jpg) only for a real, complete DM download -
            # allowFinalRename is unset for buffered playback, which must not
            # wait on an image download before the player can proceed
            if self.allowFinalRename and self.sidecarEnabled and DMHelper.STS.DOWNLOADED == self.status:
                self._writeTxtSidecar(self.filePath)
                if self.sidecarImg:
                    self._startImgSidecarDownload(self.filePath)
                    return
                self._finishDownloadFlow()
                return
            # onFinish(), after the subtitles of a download (_cleanUp() has nothing to do here)
            self._finishDownloadFlow()

    def _cleanUp(self):
        # required by SidecarMixin._finishDownloadFlow(); the .iptv.cmd temp
        # file is already removed at the top of _cmdFinished, nothing else
        # to do here
        pass

    def _outContainer(self):
        # the container passed to ffmpeg's -f; it also drives the final file
        # extension (_fixFileExtension), so both must read it the same way.
        # A host's ff_out_container wins; a download in the download manager
        # uses the setting of its source (DASH, HLS or a single file; "auto" =
        # the container of the source); buffered playback, whose file the
        # player holds under its name, Matroska. Buffered HLS is always MPEG-TS, also against the host: its ADTS
        # audio gives no codec data before the first packet, so ffmpeg writes the Matroska track's CodecPrivate only
        # when the file is finished - exteplayer3 reads the growing file before that and stays without sound
        meta = strwithmeta(self.url).meta
        if not self.allowFinalRename and self._isHlsSource(meta):
            return 'mpegts'
        # a download: the host's "Create MKV" (urlmetahelper: e2i_postprocess_container), as hlsdl / wget honour
        # it - before ff_out_container, which the resolvers set to mpegts on every merge:// of an HLS audio track
        # for buffered playback (VOE with its own audio playlist was saved as .ts with "Create MKV" on)
        if self.allowFinalRename and str(meta.get('e2i_postprocess_ffmpeg', '')) in ('1', 'True'):
            wanted = self.POSTPROCESS_CONTAINER.get(str(meta.get('e2i_postprocess_container', 'mkv')).strip().lower())
            if wanted:
                return wanted
        if self._extraAudios(meta) and str(meta.get('ff_out_container', '')).lower() not in ('matroska', 'mp4', 'mov'):
            return 'matroska'  # several audio tracks with their names: not MPEG-TS
        if 'ff_out_container' in meta:
            return str(meta['ff_out_container']).lower()
        if not self.allowFinalRename:
            return self.ffmpegOutputContener
        if self._isDashSource(meta):
            try:
                return str(config.plugins.iptvplayer.dash_out_container.value).lower()
            except Exception:
                printExc()
            return self.ffmpegOutputContener
        try:
            setting = config.plugins.iptvplayer.hls_out_container if self._isHlsSource(meta) else config.plugins.iptvplayer.file_out_container
            choice = str(setting.value).lower()
        except Exception:
            printExc()
            choice = 'auto'
        return self._sourceContainer(meta) if choice == 'auto' else choice

    def _sourceContainer(self, meta):
        # "auto": the container the site delivers - one MP4/WebM/FLV file stays
        # one, HLS (MPEG-TS segments) becomes .ts, also as a live recording. A
        # merge:// of separate audio/video parts, a live recording of a single
        # file (an MP4 stopped without its index does not play) and anything
        # unknown stay Matroska
        url = str(self.url)
        if url.startswith('merge://'):
            return self.ffmpegOutputContener
        if str(meta.get('iptv_proto', '')).lower() == 'm3u8' or '.m3u8' in url.lower():
            return 'mpegts'
        if meta.get('iptv_livestream'):
            return self.ffmpegOutputContener
        path = url.split('?', 1)[0].split('#', 1)[0].rstrip('/').lower()
        for ext, container in self.SOURCE_CONTAINER:
            if path.endswith(ext):
                return container
        return self.ffmpegOutputContener

    def _isHlsSource(self, meta):
        # M3U8 by proto or URL, also a merge:// whose audio/video parts are M3U8s
        if str(meta.get('iptv_proto', '')).lower() == 'm3u8' or '.m3u8' in str(self.url).lower():
            return True
        if str(self.url).startswith('merge://'):
            for key in str(self.url).split('merge://', 1)[1].split('|'):
                if '.m3u8' in str(meta.get(key, '')).lower():
                    return True
        return False

    def _isDashSource(self, meta):
        # MPD by proto or URL, also a merge:// whose audio/video parts are MPDs
        if str(meta.get('iptv_proto', '')).lower() in ('mpd', 'dash'):
            return True
        url = str(self.url).lower()
        if url.startswith('mpd://') or '.mpd' in url:
            return True
        if url.startswith('merge://'):
            for key in str(self.url).split('merge://', 1)[1].split('|'):
                if '.mpd' in str(meta.get(key, '')).lower():
                    return True
        return False

    def _looksComplete(self, code=None):
        # unknown duration (livestream / no header) -> nothing to compare against, only the exit code
        if self.totalDuration <= 0:
            return code in (0, None) or bool(self._isLiveRecording())
        needed = self.totalDuration * self.DURATION_COMPLETE_RATIO
        if self.downloadDuration >= needed:
            return True
        # a clean exit only: ffmpeg's final progress line ("Lsize= ... time=<end>") can get lost at the exit - a fast
        # download (ffmpeg 9: ~90 s of media between two lines at 170x) then stopped short of the ratio although the
        # whole file is there. The last line plus what its speed adds until now counts, while that line is recent
        speed = getattr(self, 'progressSpeed', 0)
        progressTime = getattr(self, 'progressTime', None)
        # only the last stretch: a clean exit well before the end (HLS playlist cut short) stays interrupted
        if code != 0 or speed <= 0 or progressTime is None or self.downloadDuration < self.totalDuration * self.PROGRESS_EXTRAPOLATE_MIN_RATIO:
            return False
        secs = (datetime.datetime.now() - progressTime).total_seconds()
        if secs > self.PROGRESS_EXTRAPOLATE_SECS:
            return False
        return self.downloadDuration + speed * max(1, secs) >= needed

    def _fixFileExtension(self):
        # ffmpeg writes the container chosen by -f, which need not match the name
        # the DM requested (host asks for .mp4, we mux Matroska). Rename the
        # output to the real extension so players that trust the suffix (gstplayer,
        # DLNA, file managers) don't choke. The DM re-reads the path via
        # getFullFileName() after the download.
        try:
            if not self.allowFinalRename:
                return
            if DMHelper.getFileSize(self.filePath) <= 0:
                return
            wantExt = self.CONTAINER_EXT.get(self._outContainer())
            if not wantExt:
                return
            low = str(self.filePath).lower()
            curExt = ''
            for ext in self.KNOWN_EXT:
                if low.endswith(ext):
                    curExt = ext
                    break
            if curExt == wantExt:
                return
            base = self.filePath[:-len(curExt)] if curExt else self.filePath
            newPath = DMHelper.makeUnikalFileName(base + wantExt, False, False)
            bRet, msg = self.moveFullFileName(newPath)
            if bRet:
                self.fileExtension = wantExt
                printDBG("FFMPEGDownloader renamed output to match container -> %s" % self.filePath)
            else:
                printDBG("FFMPEGDownloader could not rename output: %s" % msg)
        except Exception:
            printExc()

    def _refreshLocalFileSize(self):
        # ffmpeg's own "size=" progress line can be missing or lag behind; the file
        # on disk is the ground truth (getFileSize returns -1 on a missing file)
        diskSize = DMHelper.getFileSize(self.filePath)
        if diskSize > self.localFileSize:
            self.localFileSize = diskSize

    def _startLiveCheck(self, meta):
        # a real download only: is the source live? Read from its playlist in a work thread while ffmpeg runs (an
        # E2iPlayer work thread - pCommon's requests need its kill state). A single file (by its extension) is no
        # live stream; anything else not known as HLS / DASH stays unknown (ffmpeg's missing duration decides)
        self.liveState = {}
        if not self.allowFinalRename or meta.get('iptv_livestream'):
            return
        if not (self._isHlsSource(meta) or self._isDashSource(meta)):
            path = str(self.url).split('?', 1)[0].split('#', 1)[0].lower()
            if path.endswith(('.mp4', '.mkv', '.webm', '.mov', '.m4v', '.avi', '.flv', '.wmv', '.mp3', '.m4a', '.aac')):
                self.liveState = {'live': False}
            return
        url = self.url
        if str(url).startswith('merge://'):
            keys = str(url).split('merge://', 1)[1].split('|')
            parts = [meta.get(key) for key in sorted(keys, key=lambda key: key != 'video_url') if meta.get(key)]
            if not parts:
                return
            url = parts[0]
            if not getattr(url, 'meta', None):
                # a plain part url: the headers of the whole link
                url = strwithmeta(url, dict((key, meta[key]) for key in ('User-Agent', 'Referer', 'Origin', 'Cookie', 'Authorization') if meta.get(key)))
        state = self.liveState = {'live': None}

        def liveCheck():
            state['live'] = manifestIsLive(url)
            printDBG("FFMPEGDownloader live check [%s]: %r" % (maskSecrets(str(url))[:120], state['live']))

        from Plugins.Extensions.IPTVPlayer.components.asynccall import AsyncMethod
        AsyncMethod(liveCheck)()

    def _isLiveRecording(self):
        # stopping ends a live recording: the link says live, or the source's playlist does (DASH "dynamic", HLS
        # without end mark); without that answer (not read yet / unreadable) ffmpeg's missing duration decides
        if strwithmeta(self.url).meta.get('iptv_livestream'):
            return True
        live = self.liveState.get('live')
        if live is not None:
            return live
        return self.isLiveStream()

    def isLiveStream(self):
        return self.liveStream

    def updateStatistic(self):
        self._refreshLocalFileSize()
        now = datetime.datetime.now()
        if not self.speedFromProgress and self.sizeSample is not None:
            # no bitrate in ffmpeg's progress line (bitrate=N/A): the speed from the growing file
            secs = (now - self.sizeSample[0]).total_seconds()
            if secs > 0 and self.localFileSize >= self.sizeSample[1]:
                self.downloadSpeed = int((self.localFileSize - self.sizeSample[1]) / secs)
        self.sizeSample = (now, self.localFileSize)
        if self.lastUpadateTime is not None:
            d = datetime.datetime.now() - self.lastUpadateTime
            if d.seconds > 3:
                # if we not get new stats update this mean that we do not download any data
                self.downloadSpeed = 0

    def hasDurationInfo(self):
        return True

    def getTotalFileDuration(self):
        # total duration in seconds
        if self.isLiveStream():
            return self.downloadDuration
        return self.totalDuration

    def getDownloadedFileDuration(self):
        # downloaded duration in seconds
        return self.downloadDuration
