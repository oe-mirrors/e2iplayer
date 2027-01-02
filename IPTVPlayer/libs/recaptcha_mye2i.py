# -*- coding: utf-8 -*-

###################################################
# LOCAL import
###################################################
from Plugins.Extensions.IPTVPlayer.components.iptvplayerinit import TranslateTXT as _
from Plugins.Extensions.IPTVPlayer.components.asynccall import IsThreadTerminated, MainSessionWrapper
from Plugins.Extensions.IPTVPlayer.components.recaptcha_mye2i_widget import UnCaptchaReCaptchaMyE2iWidget
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG
###################################################
# FOREIGN import
###################################################
import threading

# one MyE2i window at a time: a second one (group search, site self-test) took the same port and covered the first,
# which then stayed open with its answer already there
_windowLock = threading.Lock()


class UnCaptchaReCaptcha:
    def __init__(self, lang='en'):
        self.sessionEx = MainSessionWrapper()

    def processCaptcha(self, sitekey, referer='', captchaType='', captchaAction='', captchaData='', hint='', pageReferer=''):
        # hint: what the user has to do on the opened page (e.g. click the player of a NAV job's page) - shown on
        # the box and on the browser's start page
        # referer is the page to open; pageReferer the Referer the browser sends for it (CF/COOKIES/NAV jobs,
        # extension 1.22+; empty = none, the start page on the box is never sent)
        answer = ''
        # set by a run that must not wait for a browser (site self-test): 'open' False = no window, 'sites' notes the page
        thread = threading.current_thread()
        run = getattr(thread, 'e2iMyE2iRun', None)
        if run is not None:
            run['sites'].append(referer)
            if not run['open']:
                printDBG('MyE2i: not opened in this run: %s' % referer)
                return answer
        if captchaType == 'CF':
            title = _("MyE2i Cloudflare solution")
        elif captchaType == 'COOKIES':
            title = _("MyE2i browser check solution")
        elif captchaType == 'NAV':
            # a page whose link only the site's scripts build (ad gateway, countdown): captchaData = JSON
            # {"selector", "attr", "pattern"}, the answer is the usual base64 JSON with the link in "url"; or {"media"}:
            # the playlist and key of the page's running player ("media" in the answer)
            title = _("MyE2i: open the page in the browser")
        else:
            title = _("MyE2i reCAPTCHA solution")
        # a host running for the web interface or in the background gets a note instead of a window: nothing to wait for
        locked, needLock = False, getattr(thread, 'e2iWebNotices', None) is None
        while needLock and not locked:
            locked = _windowLock.acquire(timeout=1)
            if not locked and hasattr(thread, '_iptvplayer_ext') and IsThreadTerminated():
                return answer
        try:
            if run is not None and not run['open']:
                # cancelled in another thread of the run (global search) while this one waited for its turn
                printDBG('MyE2i: not opened in this run: %s' % referer)
                return answer
            retArg = self.sessionEx.waitForFinishOpen(UnCaptchaReCaptchaMyE2iWidget, title=title, sitekey=sitekey, referer=referer, captchaType=captchaType, captchaAction=captchaAction, captchaData=captchaData, hint=hint, pageReferer=pageReferer)
        finally:
            if locked:
                _windowLock.release()

        if retArg is not None and len(retArg) and retArg[0]:
            answer = retArg[0]
        elif run is not None:
            run['open'] = False  # cancelled: the site's next pages would only open the window again
        return answer
