'use strict';

// NAV job probe: injected by scripts/background.js into every finished page of a tab that started with an
// "#e2itnv" fragment (the site's own redirects drop that fragment, the background script keeps the job).
// It waits until a link matching the job's pattern shows up - the element of the job's CSS selector first, then
// any <a href> of the page - and hands it to the background script, which sends it to the receiver. The job
// (selector, attribute, pattern) was put into window.__e2iNavJob by the background script right before.
// v1.23, job.load (l=1): a found link is opened in this tab instead of being reported; on the loaded page (its
// address matches the pattern) the probe waits until the page made the request of job.fetch (a regex), asks
// that address once more from here - the site sees this browser - and reports the page with that answer.
// v1.26, job.media (m=): no link is searched, the background script is asked every second whether the page's
// player runs (NAV_MEDIA) - it reads the playlist and key then and ends the job. A playlist whose segments have
// no address yet ('PART') is waited for, after 10 seconds it is taken as it is: the receiver tells the user.
// v1.27, job.open (o=): the opened page (an AJAX answer, kinox.to) holds the address to go on to only in its source;
// the browser asks for it itself because the site ties that address to the visitor's IP.
(function () {
    const job = window.__e2iNavJob || {};
    if (window.__e2iNavProbeRunning || !(job.pattern || job.media)) {
        return;
    }
    window.__e2iNavProbeRunning = true;

    const POLL_MS = 500;
    const MAX_MS = 180000; // a countdown page plus a slow phone - the background script ends the job anyway
    // anti-scraper decoys some gateways plant (hidden link sinks the page removes again after its own check)
    const DECOY_IDS = ['cs-link-sink', 'cs-payload'];
    if (job.media) {
        const mediaStarted = Date.now();
        let parts = 0;
        const mediaTimer = setInterval(function () {
            if (Date.now() - mediaStarted > MAX_MS) {
                clearInterval(mediaTimer);
                return;
            }
            chrome.runtime.sendMessage({action: 'NAV_MEDIA', partial: parts >= 10}, function (resp) {
                if (chrome.runtime.lastError || resp === 'DONE') {
                    clearInterval(mediaTimer);
                } else if (resp === 'PART') {
                    parts++;
                }
            });
        }, 1000);
        return;
    }
    let pattern;
    try {
        pattern = new RegExp(job.pattern);
    } catch (e) {
        console.log('[MyE2i-DEBUG nav] bad pattern', job.pattern, e);
        return;
    }
    if (job.open) {
        let target = null;
        try {
            const open = new RegExp(job.open);
            // (JSON in an HTML page: "\/" and "&amp;"); a page that has such an address itself is the one to wait on
            const next = open.test(location.href) ? null : open.exec(document.documentElement.outerHTML.replace(/\\\//g, '/').replace(/&amp;/g, '&'));
            target = next && new URL(next[0], location.href);
        } catch (e) {
            console.log('[MyE2i-DEBUG nav] bad open pattern or address', job.open, e);
        }
        // only an address of this very site: the origin is compared and the scheme has to be http(s) - a page without
        // an origin of its own ("null") would match a javascript: address
        if (target && /^https?:$/.test(target.protocol) && target.origin === location.origin) {
            location.href = target.href; // NOSONAR - same site and http(s) only, checked above
            return;
        }
    }
    const attr = job.attr || 'href';
    const started = Date.now();

    function valueOf(el) {
        if (!el || DECOY_IDS.includes(el.id) || el.hasAttribute('data-qs')) {
            return '';
        }
        // .href is the absolute address; getAttribute() for any other attribute (data-url, src, ...)
        const value = attr === 'href' && el.href ? el.href : el.getAttribute(attr);
        return value && pattern.test(value) ? value : '';
    }

    function find() {
        if (job.selector) {
            for (const el of document.querySelectorAll(job.selector)) {
                const value = valueOf(el);
                if (value) {
                    return value;
                }
            }
        }
        for (const el of document.querySelectorAll('a[href]')) {
            const value = valueOf(el);
            if (value) {
                return value;
            }
        }
        return '';
    }

    function report(url, data) {
        const msg = {action: 'NAV_FOUND', url: url};
        if (typeof data === 'string') {
            msg.data = data;
        }
        chrome.runtime.sendMessage(msg, function () {
            if (chrome.runtime.lastError) {
                // the tab is being closed by the background script
            }
        });
    }

    if (job.load && pattern.test(location.href)) {
        // the loaded target page: its own request first, then the same address once more from here
        let fetchPattern = null;
        try {
            fetchPattern = job.fetch ? new RegExp(job.fetch) : null;
        } catch (e) {
            console.log('[MyE2i-DEBUG nav] bad fetch pattern', job.fetch, e);
        }
        if (!fetchPattern) {
            report(location.href);
            return;
        }
        const waitTimer = setInterval(function () {
            const entry = performance.getEntriesByType('resource').find(function (e) {
                return fetchPattern.test(e.name);
            });
            if (entry) {
                clearInterval(waitTimer);
                fetch(entry.name, {credentials: 'include'}).then(function (r) {
                    return r.text();
                }).then(function (text) {
                    report(location.href, text);
                }).catch(function (e) {
                    report(location.href, '');
                    console.log('[MyE2i-DEBUG nav] fetch failed', e);
                });
            } else if (Date.now() - started > 30000) {
                clearInterval(waitTimer);
                report(location.href, '');
            }
        }, POLL_MS);
        return;
    }

    const timer = setInterval(function () {
        const value = find();
        if (value) {
            clearInterval(timer);
            if (job.load) {
                // the page would only get there on a click - open it here (once per page)
                location.href = value;
            } else {
                report(value);
            }
        } else if (Date.now() - started > MAX_MS) {
            clearInterval(timer);
        }
    }, POLL_MS);
})();
