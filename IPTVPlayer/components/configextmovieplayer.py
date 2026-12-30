# -*- coding: utf-8 -*-
#
#  Konfigurator dla iptv 2013
#  autorzy: j00zek, samsamsam
#

###################################################
# LOCAL import
###################################################
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc, \
                                                          GetE2VideoAspectChoices, GetE2VideoPolicyChoices, \
                                                          GetE2VideoPolicy, GetE2AudioCodecMixChoices, ExtePlayer3Cap, ExtePlayer3Version
from Plugins.Extensions.IPTVPlayer.components.configbase import ConfigBaseWidget
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _
###################################################

###################################################
# FOREIGN import
###################################################
import os
import re
import skin
from enigma import addFont, eLabel, getDesktop
from Screens.MessageBox import MessageBox
from Components.config import config, ConfigSelection, getConfigListEntry, configfile
###################################################


class SubtitleFonts:
    # The fonts for the subtitles: "Regular", the ones of the skin, the font files of the image and every other font
    # Enigma2 has loaded. The value of a file is its path; only the chosen one is loaded (faceName), under its own name.
    FONT_DIR = "/usr/share/fonts"
    SYMBOLS = re.compile(r"icon|symbol|logo|awesome|glyph|dingbat|weather|meteo|emoji|lcd|tuxtxt|^(fallback|replacement|analog|time)$", re.I)
    ROLES = re.compile(r"^[a-z0-9]+(_[a-z0-9]+)+$")  # names a skin gives its fonts by use: infobar_text, global_menu
    loaded = set()  # for images without enigma.getFontFaces

    @staticmethod
    def getFaces():
        # names of the fonts Enigma2 has loaded, None when the image cannot tell
        try:
            from enigma import getFontFaces  # not in every image
            return set(getFontFaces())
        except Exception:
            return None

    @classmethod
    def getChoices(cls):
        fonts = {}  # name in small letters: (value, name)
        try:
            for key in skin.fonts:
                name = skin.fonts[key][0]
                fonts.setdefault(name.lower(), (name, name))
        except Exception:
            printExc()
        files = []
        for path, _dirs, names in os.walk(cls.FONT_DIR):
            for name in names:
                title, ext = os.path.splitext(name)
                if ext.lower() in (".ttf", ".otf", ".ttc") and not cls.SYMBOLS.search(title):
                    files.append((os.path.join(path, name), title))
        # a file before a font of the same name that a plugin has loaded: that one may be missing after a restart
        for value, title in sorted(files):
            fonts.setdefault(title.lower(), (value, title))
        for name in sorted(cls.getFaces() or ()):
            if not (name.startswith("E2iSub_") or cls.SYMBOLS.search(name) or cls.ROLES.match(name)):
                fonts.setdefault(name.lower(), (name, name))
        fonts.pop("regular", None)
        choices = [("Regular", "Regular")] + [fonts[key] for key in sorted(fonts)]
        return choices

    @classmethod
    def faceName(cls, value):
        # the name for gFont / font="..."
        if not value.startswith("/"):
            return value
        name = "E2iSub_" + re.sub(r"[^0-9A-Za-z]+", "_", value[len(cls.FONT_DIR) + 1:])
        faces = cls.getFaces()
        # never load it twice: Enigma2 frees the first one, which a label may still use
        if name in (cls.loaded if faces is None else faces):
            return name
        try:
            if os.path.isfile(value):
                addFont(value, name, 100, 0)
                cls.loaded.add(name)
                faces = cls.getFaces()
                if faces is None or name in faces:
                    return name
        except Exception:
            printExc()
        return "Regular"


class ConfigExtMoviePlayerBase():

    def __init__(self):

        # fill aac_mix option
        options = [(None, _("From E2 settings"))]
        tmp = GetE2AudioCodecMixChoices('aac')
        for item in tmp:
            options.append((item, _(item)))
        if config.plugins.iptvplayer.aac_mix.value not in tmp:
            config.plugins.iptvplayer.aac_mix.value = None
        if len(tmp):
            self.aac_mix_avaliable = True
        else:
            self.aac_mix_avaliable = False
        config.plugins.iptvplayer.aac_mix = ConfigSelection(default=None, choices=options)

        # fill ac3_mix option
        options = [(None, _("From E2 settings"))]
        tmp = GetE2AudioCodecMixChoices('ac3')
        for item in tmp:
            options.append((item, _(item)))
        if config.plugins.iptvplayer.ac3_mix.value not in tmp:
            config.plugins.iptvplayer.ac3_mix.value = None
        if len(tmp):
            self.ac3_mix_avaliable = True
        else:
            self.ac3_mix_avaliable = False
        config.plugins.iptvplayer.ac3_mix = ConfigSelection(default=None, choices=options)

        # fill aspect option
        options = [(None, _("From E2 settings"))]
        tmp = GetE2VideoAspectChoices()
        for item in tmp:
            options.append((item, _(item)))
        if config.plugins.iptvplayer.extplayer_aspect.value not in tmp:
            config.plugins.iptvplayer.extplayer_aspect.value = None
        if len(tmp):
            self.aspect_avaliable = True
        else:
            self.aspect_avaliable = False
        config.plugins.iptvplayer.extplayer_aspect = ConfigSelection(default=None, choices=options)

        # fill policy option
        options = [(None, _("From E2 settings"))]
        tmp = GetE2VideoPolicyChoices()
        for item in tmp:
            options.append((item, _(item)))
        if config.plugins.iptvplayer.extplayer_policy.value not in tmp:
            config.plugins.iptvplayer.extplayer_policy.value = None
        if len(tmp):
            self.policy_avaliable = True
        else:
            self.policy_avaliable = False
        config.plugins.iptvplayer.extplayer_policy = ConfigSelection(default=None, choices=options)

        # fill policy 2 option
        options = [(None, _("From E2 settings"))]
        if None is not GetE2VideoPolicy('2'):
            tmp = GetE2VideoPolicyChoices()
            for item in tmp:
                options.append((item, _(item)))
        else:
            tmp = []
        if config.plugins.iptvplayer.extplayer_policy2.value not in tmp:
            config.plugins.iptvplayer.extplayer_policy2.value = None
        if len(tmp):
            self.policy2_avaliable = True
        else:
            self.policy2_avaliable = False
        config.plugins.iptvplayer.extplayer_policy2 = ConfigSelection(default=None, choices=options)

        # fill fonts option
        config.plugins.iptvplayer.extplayer_subtitle_font = ConfigSelection(default="Regular", choices=SubtitleFonts.getChoices())

        # check if border is avaliable
        self.subtitle_border_avaliable = False
        try:
            tmp = dir(eLabel)
            if 'setBorderColor' in tmp:
                self.subtitle_border_avaliable = True
        except Exception:
            printExc()
        if not self.subtitle_border_avaliable:
            config.plugins.iptvplayer.extplayer_subtitle_border_enabled.value = False

    def getSubtitleFontSettings(self):
        settings = {}
        settings['auto_enable'] = config.plugins.iptvplayer.extplayer_subtitle_auto_enable.value
        settings['wrapping_enabled'] = config.plugins.iptvplayer.extplayer_subtitle_wrapping_enabled.value
        settings['font'] = SubtitleFonts.faceName(config.plugins.iptvplayer.extplayer_subtitle_font.value)
        settings['font_size'] = config.plugins.iptvplayer.extplayer_subtitle_font_size.value
        settings['font_color'] = config.plugins.iptvplayer.extplayer_subtitle_font_color.value
        settings['background'] = config.plugins.iptvplayer.extplayer_subtitle_background.value
        settings['line_height'] = config.plugins.iptvplayer.extplayer_subtitle_line_height.value
        settings['line_spacing'] = config.plugins.iptvplayer.extplayer_subtitle_line_spacing.value

        if self.subtitle_border_avaliable and config.plugins.iptvplayer.extplayer_subtitle_border_enabled.value:
            settings['border'] = {}
            settings['border']['color'] = config.plugins.iptvplayer.extplayer_subtitle_border_color.value
            settings['border']['width'] = config.plugins.iptvplayer.extplayer_subtitle_border_width.value

        if config.plugins.iptvplayer.extplayer_subtitle_shadow_enabled.value:
            settings['shadow'] = {}
            settings['shadow']['color'] = config.plugins.iptvplayer.extplayer_subtitle_shadow_color.value
            settings['shadow']['xoffset'] = config.plugins.iptvplayer.extplayer_subtitle_shadow_xoffset.value
            settings['shadow']['yoffset'] = config.plugins.iptvplayer.extplayer_subtitle_shadow_yoffset.value
        settings['pos'] = config.plugins.iptvplayer.extplayer_subtitle_pos.value
        settings['box_valign'] = config.plugins.iptvplayer.extplayer_subtitle_box_valign.value
        settings['box_height'] = config.plugins.iptvplayer.extplayer_subtitle_box_height.value
        return settings

    def setSubtitleFontSettings(self, objConfig):
        try:
            if config.plugins.iptvplayer.extplayer_subtitle_pos.value != objConfig['pos']:
                config.plugins.iptvplayer.extplayer_subtitle_pos.value = objConfig['pos']
                config.plugins.iptvplayer.extplayer_subtitle_pos.save()
                configfile.save()
        except Exception:
            printExc()

    def getDefaultPlayerVideoOptions(self):
        defVideoOptions = {
            'aspect': config.plugins.iptvplayer.extplayer_aspect.value,
            'policy': config.plugins.iptvplayer.extplayer_policy.value,
            'policy2': config.plugins.iptvplayer.extplayer_policy2.value
        }
        printDBG(">>>>>>>>>>>>>>>>>>>>> getE2VideoOptions[%s]" % defVideoOptions)
        return defVideoOptions

    def getDefaultAudioOptions(self):
        defAudioOptions = {
            'aac': config.plugins.iptvplayer.aac_mix.value,
            'ac3': config.plugins.iptvplayer.ac3_mix.value,
        }
        printDBG(">>>>>>>>>>>>>>>>>>>>> getDefaultAudioOptions[%s]" % defAudioOptions)
        return defAudioOptions

    def getInfoBarTimeout(self):
        return config.plugins.iptvplayer.extplayer_infobar_timeout.value

    def clearVideoByIframeInjection(self):
        return config.plugins.iptvplayer.use_clear_iframe.value

    def getBlankIframeFilePath(self):
        return config.plugins.iptvplayer.clear_iframe_file.value

    def getInfoBannerrClockFormat(self):
        if getDesktop(0).size().width() < 800:
            return ''
        return config.plugins.iptvplayer.extplayer_infobanner_clockformat.value

    @staticmethod
    def getPlayerSkinFolder():
        # static: the class itself reads /proc and all fonts when it is made
        printDBG("configextmovieplayer.getPlayerSkinFolder")
        skin = config.plugins.iptvplayer.extplayer_skin.value
        if not skin:
            return "default"
        else:
            return skin


class ConfigExtMoviePlayer(ConfigBaseWidget, ConfigExtMoviePlayerBase):

    def __init__(self, session, operatingPlayer=False):
        printDBG("ConfigExtMoviePlayer.__init__ -------------------------------")
        self.list = []
        ConfigBaseWidget.__init__(self, session)
        ConfigExtMoviePlayerBase.__init__(self)
        self.setup_title = _("Configuring an external movie player")
        self.operatingPlayer = operatingPlayer
        self.runtimeOptionsValues = self.getRuntimeOptionsValues()

    def __del__(self):
        printDBG("ConfigExtMoviePlayer.__del__ -------------------------------")

    def saveAndClose(self):
        self.save()
        message = self.getMessageAfterSave()
        if message == '':
            if self.operatingPlayer:
                self.close(True)
            else:
                self.close()
        else:
            self.session.openWithCallback(self.closeAfterMessage, MessageBox, text=message, type=MessageBox.TYPE_INFO)

    def closeAfterMessage(self, arg=None):
        if self.operatingPlayer:
            self.close(True)
        else:
            self.close()

    def getMessageAfterSave(self):
        if self.operatingPlayer and self.runtimeOptionsValues != self.getRuntimeOptionsValues():
            return _('Some changes will be applied only after movie player restart.')
        else:
            return ''

    def layoutFinished(self):
        ConfigBaseWidget.layoutFinished(self)
        self.setTitle("E2iPlayer " + (_("Configuring an external movie player")))

    def getRuntimeOptionsValues(self):
        valTab = []
        valTab.append(config.plugins.iptvplayer.rambuffer_sizemb_network_proto.value)
        valTab.append(config.plugins.iptvplayer.rambuffer_sizemb_files.value)
        valTab.append(config.plugins.iptvplayer.aac_software_decode.value)
        valTab.append(config.plugins.iptvplayer.dts_software_decode.value)
        valTab.append(config.plugins.iptvplayer.wma_software_decode.value)
        valTab.append(config.plugins.iptvplayer.ac3_software_decode.value)
        valTab.append(config.plugins.iptvplayer.eac3_software_decode.value)
        valTab.append(config.plugins.iptvplayer.mp3_software_decode.value)
        valTab.append(config.plugins.iptvplayer.software_decode_as.value)
        valTab.append(config.plugins.iptvplayer.stereo_software_decode.value)
        valTab.append(config.plugins.iptvplayer.exteplayer_dts_transcode.value)
        valTab.append(config.plugins.iptvplayer.exteplayer_truehd_transcode.value)
        valTab.append(config.plugins.iptvplayer.exteplayer_heaac_transcode.value)
        valTab.append(config.plugins.iptvplayer.exteplayer_forced_subtitles.value)
        valTab.append(config.plugins.iptvplayer.exteplayer_hls_quality.value)
        valTab.append(config.plugins.iptvplayer.exteplayer_default_audio_only.value)
        valTab.append(config.plugins.iptvplayer.exteplayer_h264_limit.value)
        valTab.append(config.plugins.iptvplayer.ac3_mix.value)
        valTab.append(config.plugins.iptvplayer.aac_mix.value)
        valTab.append(config.plugins.iptvplayer.extplayer_subtitle_wrapping_enabled.value)
        valTab.append(config.plugins.iptvplayer.show_iframe.value)
        # handed to the player at start for audio items (use_clear_iframe is read when the player closes)
        valTab.append(config.plugins.iptvplayer.iframe_file.value)
        valTab.append(config.plugins.iptvplayer.clear_iframe_file.value)
        return valTab

    def runSetup(self):
        list = []

        list.append(getConfigListEntry(_("Remember last watched position"), config.plugins.iptvplayer.remember_last_position))
        if config.plugins.iptvplayer.remember_last_position.value:
            list.append(getConfigListEntry("    " + _("Skip video shorter than [min]"), config.plugins.iptvplayer.remember_last_position_time))
        list.append(getConfigListEntry(_("----------------- External exteplayer3 options -----------------"), config.plugins.iptvplayer.fakeExtePlayer3))
        list.append(getConfigListEntry("    " + _("RAM buffer size [MB] for network protocols"), config.plugins.iptvplayer.rambuffer_sizemb_network_proto))
        list.append(getConfigListEntry("    " + _("RAM buffer size [MB] for local files"), config.plugins.iptvplayer.rambuffer_sizemb_files))
        list.append(getConfigListEntry("    " + _("Use software decoder for the %s") % 'AAC', config.plugins.iptvplayer.aac_software_decode))
        list.append(getConfigListEntry("    " + _("Use software decoder for the %s") % 'AC3', config.plugins.iptvplayer.ac3_software_decode))
        list.append(getConfigListEntry("    " + _("Use software decoder for the %s") % 'EAC3', config.plugins.iptvplayer.eac3_software_decode))
        list.append(getConfigListEntry("    " + _("Use software decoder for the %s") % 'DTS', config.plugins.iptvplayer.dts_software_decode))
        list.append(getConfigListEntry("    " + _("Use software decoder for the %s") % 'WMA', config.plugins.iptvplayer.wma_software_decode))
        list.append(getConfigListEntry("    " + _("Use software decoder for the %s") % 'MP3', config.plugins.iptvplayer.mp3_software_decode))
        list.append(getConfigListEntry("    " + _("Software decoding as"), config.plugins.iptvplayer.software_decode_as))
        list.append(getConfigListEntry("    " + _("Stereo downmix mode for software decoder"), config.plugins.iptvplayer.stereo_software_decode))
        # exteplayer3 188: only what the installed player reports (EPLAYER3_EXTENDED)
        xcode = ExtePlayer3Cap('xcode')
        if xcode & 1:
            for item in (config.plugins.iptvplayer.exteplayer_dts_transcode, config.plugins.iptvplayer.exteplayer_truehd_transcode):
                if not xcode & 4:
                    # no E-AC-3 encoder in this player's FFmpeg: only AC3 (a saved E-AC-3 plays as AC3 anyway)
                    value = 'ac3' if item.value == 'eac3' else item.value
                    item.setChoices([("off", _("Off")), ("ac3", "AC3 5.1")], default="off")
                    item.value = value
            list.append(getConfigListEntry("    " + _("Convert %s to") % 'DTS', config.plugins.iptvplayer.exteplayer_dts_transcode))
            list.append(getConfigListEntry("    " + _("Convert %s to") % 'TrueHD', config.plugins.iptvplayer.exteplayer_truehd_transcode))
        if xcode & 2:
            list.append(getConfigListEntry("    " + _("Convert %s to %s") % ('HE-AAC', 'AAC-LC'), config.plugins.iptvplayer.exteplayer_heaac_transcode))
        if ExtePlayer3Cap('forcedonly'):
            list.append(getConfigListEntry("    " + _("Only forced subtitles"), config.plugins.iptvplayer.exteplayer_forced_subtitles))
        if ExtePlayer3Version() >= 188:
            list.append(getConfigListEntry("    " + _("HLS/DASH quality chosen by the player"), config.plugins.iptvplayer.exteplayer_hls_quality))
            list.append(getConfigListEntry("    " + _("Only the default audio of HLS streams"), config.plugins.iptvplayer.exteplayer_default_audio_only))
            list.append(getConfigListEntry("    " + _("Resolution limit for H.264"), config.plugins.iptvplayer.exteplayer_h264_limit))
        if self.ac3_mix_avaliable:
            list.append(getConfigListEntry(_("AC3 downmix mode"), config.plugins.iptvplayer.ac3_mix))
        if self.aac_mix_avaliable:
            list.append(getConfigListEntry(_("AAC downmix mode"), config.plugins.iptvplayer.aac_mix))

        list.append(getConfigListEntry(_("Info bar timeout"), config.plugins.iptvplayer.extplayer_infobar_timeout))

        if self.aspect_avaliable:
            list.append(getConfigListEntry(_("Default video aspect ratio"), config.plugins.iptvplayer.extplayer_aspect))
        if self.policy_avaliable:
            list.append(getConfigListEntry(_("Default video policy for 4:3"), config.plugins.iptvplayer.extplayer_policy))
        if self.policy2_avaliable:
            list.append(getConfigListEntry(_("Default video policy for 16:9"), config.plugins.iptvplayer.extplayer_policy2))

        list.append(getConfigListEntry(_("Automatically turn on external subtitles"), config.plugins.iptvplayer.extplayer_subtitle_auto_enable))
        list.append(getConfigListEntry(_("Subtitle line wrapping"), config.plugins.iptvplayer.extplayer_subtitle_wrapping_enabled))
        list.append(getConfigListEntry(_("Subtitle font"), config.plugins.iptvplayer.extplayer_subtitle_font))
        list.append(getConfigListEntry(_("Subtitle font size"), config.plugins.iptvplayer.extplayer_subtitle_font_size))
        if not config.plugins.iptvplayer.extplayer_subtitle_wrapping_enabled.value:
            list.append(getConfigListEntry(_("Subtitle line height"), config.plugins.iptvplayer.extplayer_subtitle_line_height))
            list.append(getConfigListEntry(_("Line Spacing"), config.plugins.iptvplayer.extplayer_subtitle_line_spacing))
        elif 'transparent' != config.plugins.iptvplayer.extplayer_subtitle_background.value:
            list.append(getConfigListEntry(_("Subtitle line height"), config.plugins.iptvplayer.extplayer_subtitle_line_height))

        list.append(getConfigListEntry(_("Subtitle font color"), config.plugins.iptvplayer.extplayer_subtitle_font_color))
        list.append(getConfigListEntry(_("Subtitle background"), config.plugins.iptvplayer.extplayer_subtitle_background))

        list.append(getConfigListEntry(_("Subtitle box position"), config.plugins.iptvplayer.extplayer_subtitle_pos))
        if config.plugins.iptvplayer.extplayer_subtitle_wrapping_enabled.value:
            if 'transparent' == config.plugins.iptvplayer.extplayer_subtitle_background.value:
                list.append(getConfigListEntry(_("Subtitle box height"), config.plugins.iptvplayer.extplayer_subtitle_box_height))
                list.append(getConfigListEntry(_("Subtitle vertical alignment"), config.plugins.iptvplayer.extplayer_subtitle_box_valign))

        if self.subtitle_border_avaliable:
            list.append(getConfigListEntry(_("Subtitle border enabled"), config.plugins.iptvplayer.extplayer_subtitle_border_enabled))
            if config.plugins.iptvplayer.extplayer_subtitle_border_enabled.value:
                list.append(getConfigListEntry(_("Subtitle border color"), config.plugins.iptvplayer.extplayer_subtitle_border_color))
                list.append(getConfigListEntry(_("Subtitle border width"), config.plugins.iptvplayer.extplayer_subtitle_border_width))

        list.append(getConfigListEntry(_("Subtitle shadow enabled"), config.plugins.iptvplayer.extplayer_subtitle_shadow_enabled))
        if config.plugins.iptvplayer.extplayer_subtitle_shadow_enabled.value:
            list.append(getConfigListEntry(_("Subtitle shadow color"), config.plugins.iptvplayer.extplayer_subtitle_shadow_color))
            list.append(getConfigListEntry(_("Subtitle shadow X offset"), config.plugins.iptvplayer.extplayer_subtitle_shadow_xoffset))
            list.append(getConfigListEntry(_("Subtitle shadow Y offset"), config.plugins.iptvplayer.extplayer_subtitle_shadow_yoffset))

        list.append(getConfigListEntry(_("Inject black iframe at video playback finish"), config.plugins.iptvplayer.use_clear_iframe))
        list.append(getConfigListEntry(_("Show iframe during audio playback"), config.plugins.iptvplayer.show_iframe))
        if config.plugins.iptvplayer.show_iframe.value:
            list.append(getConfigListEntry("    " + _("Radio iframe file"), config.plugins.iptvplayer.iframe_file))
        if config.plugins.iptvplayer.show_iframe.value or config.plugins.iptvplayer.use_clear_iframe.value:
            list.append(getConfigListEntry("    " + _("Black iframe file"), config.plugins.iptvplayer.clear_iframe_file))
        list.append(getConfigListEntry(_("Poster during audio playback"), config.plugins.iptvplayer.audio_cover))
        list.append(getConfigListEntry(_("Poster while the video starts"), config.plugins.iptvplayer.start_cover))
        self.list = list
        ConfigBaseWidget.runSetup(self)

    def getSubOptionsList(self):
        tab = [
            config.plugins.iptvplayer.extplayer_subtitle_border_enabled,
            config.plugins.iptvplayer.extplayer_subtitle_shadow_enabled,
            config.plugins.iptvplayer.extplayer_subtitle_wrapping_enabled,
            config.plugins.iptvplayer.extplayer_subtitle_background,
            config.plugins.iptvplayer.show_iframe,
            config.plugins.iptvplayer.use_clear_iframe,
        ]
        return tab

    def changeSubOptions(self):
        self.runSetup()
