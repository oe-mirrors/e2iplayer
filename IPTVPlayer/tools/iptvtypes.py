# -*- coding: utf-8 -*-
#

def enum(**enums):
    return type('Enum', (), enums)

# Posible args and values for strwithmeta used for url:

# If meta data exists the at least "iptv_proto" MUST by added to them
#   "iptv_proto":           "m3u8" | "f4m" | "mpd" | "rtmp" | "https" | "http" | "rtsp" | "merge"
#   "iptv_format":          "mp4" | "ts" | "flv" | "wmv"
#   "iptv_urlwithlimit":    True | False
#   "iptv_livestream":      True | False
#   "iptv_bitrate":         number
#   "iptv_chank_url":       "http... link"
#   "iptv_audio_url"        "http... link"
#   "iptv_m3u8_custom_base_link" "http... link"
#   "iptv_m3u8_skip_seg"    0, 2, 3 - defaul 0 (sip first num of seg from first list)
#   "iptv_m3u8_live_start_index" segment index to start live streams at (negative values are from the end)
#   "iptv_m3u8_key_uri_replace_old" allow to replace part of AES key uri - old
#   "iptv_m3u8_key_uri_replace_new" allow to replace part of AES key uri - new
#   "iptv_proxy_gateway"    "http... link"
#   "iptv_refresh_cmd"      "refresh cmd line needed for some streams to keep playing"
#   "iptv_wget_continue"    True | False - default False
#   "iptv_wget_timeout"     in second, default 30s when iptv_wget_continue == True
#   "iptv_wget_waitretry"   in second, default 1s when iptv_wget_continue == True
#   "iptv_dash_sel"         chosen representations of an mpd ("v=<id>|vi=<set>.<rep>|vh=<height>|a=<id>|ai=<set>.<rep>",
#                           libs/dashmpd.py) - played / downloaded through the local filtered MPD

# Force buffering settings, generally this field should
# be used only to materials that we know that they do
# not work without buffering, or vice versa
#   "iptv_buffering":       "required" | "forbidden" | "remux"
#   "remux": buffering for every player, the downloader repacks the stream
#            (e.g. with iptv_use_ffmpeg + ff_out_container "mpegts")
#   "iptv_buffering_reason": why "required" / "remux" is set, when a newer exteplayer3 plays the stream directly:
#                           "hlsseg1" HLS segments or playlists with another name (.js/.png/.jpeg/.html/.woff2/.txt/
#                           none), "hlsseg2" an image in front of the TS data, "avcc" broken avcC header, "oldtls" CDN
#                           the player of old images fails on, "chunkedpl" chunked playlist the OE-A player read cut
#                           off (several joined by ","); with exteplayer3 as player and a build that covers all of them
#                           the flag is ignored (ExtePlayer3CoversBufferingReason, tools/iptvtools.py)
#   "iptv_drm_keys":        "kidhex:keyhex,..." CENC (ClearKey) keys: exteplayer3 with "drmkey" gets them as --key,
#                           getMPDLinksWithMeta lists the DRM tracks then (only played directly)
#   "iptv_buffering_space": bytes the stream needs in the buffering/downloads folder, when the
#                           host knows it (short clip); only lowers the default 1.5 GB check
#   "iptv_h264_level":      "4.2": the H.264 SPS says a level the box decoders refuse (6.0 - no picture, the last one
#                           stays); the ffmpeg downloader (buffering, merge://, downloads) writes this level instead

#   "Host": http header field
#   "User-Agent": http header field
#   "Referer": http header field
#   "Cookie": http header field
#   "Accept": http header field
#   "Range": http header field
#   "Orgin": http header field
#   "Origin": http header field
#   "X-Forwarded-For": http header field


class strwithmeta(str):
    def __new__(cls, value, meta={}):
        obj = str.__new__(cls, value)
        obj.meta = {}
        if isinstance(value, strwithmeta):
            obj.meta = dict(value.meta)
        else:
            obj.meta = {}
        obj.meta.update(meta)
        return obj
