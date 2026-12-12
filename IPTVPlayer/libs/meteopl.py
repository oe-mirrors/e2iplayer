# -*- coding: utf-8 -*-
# meteo.pl (ICM): the UM 4 km forecast maps of Poland and central Europe, one picture per field and forecast hour.
# The meteograms per locality (um/php/gpp/*.php, mgram_pict.php) went with the switch to app.meteo.pl - every
# meteogram is now the same advert picture. The maps are still served as pictures under old.meteo.pl/um/pict/<run>/
import time

from Plugins.Extensions.IPTVPlayer.components.ihost import CBaseHostClass
from Plugins.Extensions.IPTVPlayer.libs.e2ijson import loads as json_loads
from Plugins.Extensions.IPTVPlayer.p2p3.manipulateStrings import ensure_str
from Plugins.Extensions.IPTVPlayer.p2p3.UrlLib import urllib_quote
from Plugins.Extensions.IPTVPlayer.tools.iptvtools import printDBG, printExc

# the fields of the app's "more maps" view (UM4 60h)
FIELDS = [
    ("SLPH", "Sea level pressure"),
    ("T+WH", "Temperature + streamlines"),
    ("GT_H", "Ground temperature"),
    ("RS_H", "Precipitation"),
    ("FLSH", "Thunderstorms"),
    ("W__H", "Wind at 10 m"),
    ("WGSH", "Wind gusts"),
    ("CT_H", "Total cloud cover"),
    ("CH_H", "High clouds"),
    ("CM_H", "Medium clouds"),
    ("CL_H", "Low clouds"),
    ("CV_H", "Very low clouds"),
    ("F__H", "Fog"),
    ("RHwH", "Relative humidity (water)"),
    ("RHiH", "Relative humidity (ice)"),
    ("VISH", "Visibility"),
]
HOURS = 60  # the run's forecast hours: +1 .. +60
RUN_STEP = 6 * 3600  # a new run every 6 hours


class MeteoPLApi(CBaseHostClass):

    def __init__(self):
        CBaseHostClass.__init__(self)
        self.MAIN_URL = 'https://www.meteo.pl/'
        self.PICT_URL = 'https://old.meteo.pl/um/pict/'
        self.RUNS_URL = 'https://devmgramapi.meteo.pl/meteorograms/available'
        self.HTTP_HEADER = self.cm.getDefaultHeader()
        self.defaultParams = {'header': self.HTTP_HEADER}

    def pictUrl(self, run, field, hour):
        return '%s%s/%s_0000.0_0U_%s_%03d-00.png' % (self.PICT_URL, run, urllib_quote(field), run, hour)

    def getRun(self):
        # the start of the newest run in seconds: the app's meteogram API lists the runs it has
        sts, data = self.cm.getPage(self.RUNS_URL, self.defaultParams)
        if sts:
            try:
                runs = json_loads(data).get('um4_60') or []
                if runs:
                    return int(max(runs))
            except Exception:
                printExc()
        # without it: the newest run whose first map is there (a run's maps come a few hours after its start)
        start = int(time.time()) // RUN_STEP * RUN_STEP
        for i in range(5):
            run = start - i * RUN_STEP
            sts, data = self.cm.getPage(self.pictUrl(time.strftime('%Y%m%d%H', time.gmtime(run)), 'SLPH', 1), self.defaultParams)
            # a run that is not there yet answers an html 404 page
            if sts and 'PNG' in ensure_str(data[:8], errors='replace'):
                return run
        return 0

    def getList(self, cItem):
        printDBG("MeteoPLApi.getList")
        itemsTab = []
        field = cItem.get('meteo_field')
        if not field:
            runTs = self.getRun()
            if not runTs:
                return []
            runDesc = 'UM4 %s UTC' % time.strftime('%d.%m.%Y %H:%M', time.gmtime(runTs))
            for code, title in FIELDS:
                params = dict(cItem)
                params.update({'meteo_field': code, 'meteo_run': runTs, 'title': title, 'desc': runDesc})
                itemsTab.append(params)
        else:
            runTs = cItem.get('meteo_run', 0)
            run = time.strftime('%Y%m%d%H', time.gmtime(runTs))
            for hour in range(1, HOURS + 1):
                title = '%s UTC (+%dh)' % (time.strftime('%d.%m. %H:%M', time.gmtime(runTs + hour * 3600)), hour)
                params = dict(cItem)
                params.update({'type': 'picture', 'title': title, 'url': self.pictUrl(run, field, hour), 'desc': '%s - %s' % (cItem.get('title', ''), cItem.get('desc', ''))})
                itemsTab.append(params)
        return itemsTab

    def getVideoLink(self, cItem):
        printDBG("MeteoPLApi.getVideoLink")
        return [{'name': 'meteo.pl', 'url': cItem['url']}]
