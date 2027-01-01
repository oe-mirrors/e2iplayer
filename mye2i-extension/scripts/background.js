'use strict';

function e2ilog(...args) {
    console.log("[MyE2i-DEBUG bg]", ...args);
}

// Match pattern of the local relay page (e2it.html) that mye2iserver.py serves on the box, in the
// LAN over plain http - it is not a link to any website.
const E2IT_TAB_URL = "http://*/e2it.html*"; // NOSONAR

// Failures worth seeing on the box (not just in the extension's own console):
// forwarded to the open e2it.html tab, which posts them to mye2iserver.py.
function e2iBoxLog(msg) {
    e2ilog(msg);
    chrome.tabs.query({url: [E2IT_TAB_URL]}, function (tabs) {
        if (tabs !== undefined && tabs.length > 0) {
            e2iSendToTab(tabs[0].id, {action: "DEBUG_LOG", msg: '[bg] ' + msg});
        }
    });
}

// A message to the content script of a tab; cb(answer), undefined when nobody took it: a start page that was open while
// the extension was reloaded has lost its script, a tab may be loading or closing.
function e2iSendToTab(tabId, message, cb) {
    chrome.tabs.sendMessage(tabId, message, function (resp) {
        // reading lastError is what keeps Chrome from listing "Unchecked runtime.lastError" as an error of the extension
        const failed = !!chrome.runtime.lastError;
        cb?.(failed ? undefined : resp);
    });
}

function E2iSendMsgTo(to, tabId, payload, cb) {
    e2iSendToTab(tabId, {
        __MYE2I: true,
        to,
        from: 'FROM_BACKGROUND',
        payload
    }, cb);

}

function E2iSendMsgToProxy(tabId, payload, cb) {
    E2iSendMsgTo('TO_PROXY', tabId, payload, cb);
}

function E2iSendMsgToPage(tabId, payload, cb) {
    E2iSendMsgTo('TO_PAGE', tabId, payload, cb);
}

const readyTabs = new Set();
const lastStatus = new Map();

chrome.tabs.onRemoved.addListener((tabId) => {
  readyTabs.delete(tabId);
  lastStatus.delete(tabId);
  dbgRemoveTab(tabId);
  navTakeJob(tabId);
  refererRemoveRule(tabId);
});

// ---- Referer for the opened page (v1.22) ---------------------------------
// The solve button of the relay page opens the job's page. The relay page says
// no-referrer, so a site never learns the box address. A job with "ref=" in its
// fragment (an embed page that only plays inside the page embedding it) is
// opened here instead (contentscripts/e2it.js -> OPEN_SOLVER): a new tab, a
// session rule that sets that Referer on the tab's top-level requests to the
// page's host (the Cloudflare reload included), then the page. The rule goes
// with the tab.
const REFERER_RULE_BASE = 1000000;

function refererRuleId(tabId) {
    return REFERER_RULE_BASE + tabId;
}

function refererRemoveRule(tabId) {
    if (!chrome.declarativeNetRequest?.updateSessionRules) {
        return;
    }
    chrome.declarativeNetRequest.updateSessionRules({removeRuleIds: [refererRuleId(tabId)]}).catch(() => {});
}

// "ref" of the fragment: an absolute http(s) address without credentials, '' otherwise
function refererOfJob(target) {
    const sep = target.hash.indexOf('_sep_');
    if (sep < 0) {
        return '';
    }
    let value = '';
    for (const part of target.hash.slice(sep + 5).split('&')) {
        if (part.startsWith('ref=')) {
            try {
                value = decodeURIComponent(part.slice(4));
            } catch (e) {
                return '';
            }
        }
    }
    if (!value || /[\r\n]/.test(value)) {
        return '';
    }
    try {
        const url = new URL(value);
        if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) {
            return '';
        }
        url.hash = '';
        return url.href;
    } catch (e) {
        return '';
    }
}

async function refererOpenSolver(url, openerTab) {
    const target = new URL(url);
    if (!['http:', 'https:'].includes(target.protocol) || !target.hash.startsWith('#e2it')) {
        throw new Error('not a MyE2i job address');
    }
    const referer = refererOfJob(target);
    const props = {url: 'about:blank', active: true};
    if (openerTab) {
        props.openerTabId = openerTab.id;
        props.windowId = openerTab.windowId;
        props.index = openerTab.index + 1;
    }
    const tab = await chrome.tabs.create(props);
    let withReferer = false;
    if (referer && chrome.declarativeNetRequest?.updateSessionRules) {
        try {
            await chrome.declarativeNetRequest.updateSessionRules({
                removeRuleIds: [refererRuleId(tab.id)],
                addRules: [{
                    id: refererRuleId(tab.id),
                    priority: 1,
                    action: {type: 'modifyHeaders', requestHeaders: [{header: 'referer', operation: 'set', value: referer}]},
                    condition: {tabIds: [tab.id], resourceTypes: ['main_frame'], requestDomains: [target.hostname]}
                }]
            });
            withReferer = true;
        } catch (e) {
            e2iBoxLog('Referer rule failed, the page opens without it: ' + e);
        }
    }
    try {
        await chrome.tabs.update(tab.id, {url: target.href});
    } catch (e) {
        // the relay page opens it itself then (without the Referer) - no second, empty tab
        chrome.tabs.remove(tab.id).catch(() => {});
        throw e;
    }
    e2iBoxLog(withReferer ? 'page opened with the Referer ' + referer : 'page opened without a Referer');
}

// A result for the receiver goes to the open local e2it.html tab, which passes it on to mye2iserver.py
// (/response). The token is sent as it is - e2it.js percent-encodes it.
// cb('DONE'), or cb('NO_START_PAGE') when no start page took it - the result is lost then and the user has to know.
function e2iRelayResponse(captchaId, token, cb) {
    chrome.tabs.query({
        url: [E2IT_TAB_URL]
    }, function (tabs) {
        let open = tabs?.length || 0;
        let taken = false;
        if (!open) {
            cb?.('NO_START_PAGE');
            return;
        }
        for (const tab of tabs) {
            e2iSendToTab(tab.id, {
                action: "SEND_RESPONSE",
                data: {captchaId: captchaId, token: token}
            }, (resp) => {
                taken = taken || resp === 'OK'; // ('ERR': refused by the box or not reached, undefined: no script there)
                open -= 1;
                if (!open) {
                    cb?.(taken ? 'DONE' : 'NO_START_PAGE');
                }
            });
        }
    });
}

// ---- NAV jobs ------------------------------------------------------------
// A tab opened with "#e2itnv" (contentscripts/rc2ContentscriptProxy.js -> NAV_REGISTER) is followed across the
// site's own redirects, which drop the fragment: contentscripts/navProbe.js is injected into every finished page
// of the tab and reports the first link that matches the job's pattern (NAV_FOUND); a top-level navigation to
// such an address (a click, a script redirect) counts too. The link goes to the receiver as the usual base64
// JSON result {url, user_agent, cookie, links} and the tab is closed, before the page could use a one-time
// token itself. Jobs live in chrome.storage.session - the service worker is suspended after ~30 s idle.
// v1.23 ("navhold"): closing the tab comes too late when a click navigates it to the link right away (CimaNow
// since 07.11.2026) - the page could spend a one-time token before the box asks. A session rule blocks the tab's
// requests to such a link while the job runs; onBeforeNavigate still sees the address.
const NAV_BLOCK_RULE_BASE = 2000000;

function navBlockRuleId(tabId) {
    return NAV_BLOCK_RULE_BASE + tabId;
}

async function navBlockLinks(tabId, job) {
    // a job that has to load the link (l=1) is not held back
    if (!job?.pattern || job.load || !chrome.declarativeNetRequest?.updateSessionRules) {
        return;
    }
    try {
        await chrome.declarativeNetRequest.updateSessionRules({
            removeRuleIds: [navBlockRuleId(tabId)],
            addRules: [{
                id: navBlockRuleId(tabId),
                priority: 2,
                action: {type: 'block'},
                condition: {tabIds: [tabId], resourceTypes: ['main_frame', 'sub_frame'], regexFilter: job.pattern}
            }]
        });
    } catch (e) {
        // a pattern RE2 does not take: the link is still reported, only not held back
        e2iBoxLog('nav block rule failed: ' + e);
    }
}

function navUnblockLinks(tabId) {
    if (chrome.declarativeNetRequest?.updateSessionRules) {
        chrome.declarativeNetRequest.updateSessionRules({removeRuleIds: [navBlockRuleId(tabId)]}).catch(() => {});
    }
}

// The job as the server put it into the address: "#e2itnv_sep_c=..&s=..". Selector and pattern come base64 encoded
// (s=, r=), the attribute plain (a=, default href). v1.23: l=1 lets the tab load the found link and x= (base64
// regex) names a request of that page whose answer comes back with it (navProbe.js). v1.26: m= (base64 JSON) names
// where the page's own player keeps its playlist and key (navReadPlayer). v1.27: o= (base64 regex) finds the address to go on to in
// the source of the opened page (navProbe.js).
function navJobFromFragment(fragment) {
    const params = {};
    for (const part of ((fragment || '').split('_sep_')[1] || '').split('&')) {
        const [name, value] = part.split('=');
        params[name] = value || '';
    }
    const decoded = (read) => {
        try {
            return read();
        } catch (e) {
            return '';
        }
    };
    const b64 = (value) => decoded(() => atob(decodeURIComponent(value || '')));
    return {
        captchaId: decoded(() => decodeURIComponent(params.c || '')),
        selector: b64(params.s),
        attr: decoded(() => decodeURIComponent(params.a || '')) || 'href',
        pattern: b64(params.r),
        load: params.l === '1',
        fetch: b64(params.x),
        open: b64(params.o),
        media: decoded(() => JSON.parse(b64(params.m) || 'null')) || null
    };
}

async function navRegister(tabId, fragment) {
    const job = navJobFromFragment(fragment);
    await navSetJob(tabId, job);
    // the page may already be loaded - its probe finds nothing and waits
    chrome.tabs.get(tabId, (tab) => {
        if (!chrome.runtime.lastError && tab?.status === 'complete') {
            navInjectProbe(tabId, job);
        }
    });
}

async function navGetJobs() {
    const stored = await chrome.storage.session.get('navJobs');
    return stored.navJobs || {};
}

async function navSetJob(tabId, job) {
    const jobs = await navGetJobs();
    jobs[tabId] = job;
    await chrome.storage.session.set({navJobs: jobs});
    await navBlockLinks(tabId, job);
}

async function navTakeJob(tabId) {
    navUnblockLinks(tabId);
    try {
        const jobs = await navGetJobs();
        const job = jobs[tabId];
        if (job) {
            delete jobs[tabId];
            await chrome.storage.session.set({navJobs: jobs});
        }
        return job;
    } catch (e) {
        e2ilog('nav job cleanup failed: ' + e);
        return undefined;
    }
}

function navInjectProbe(tabId, job) {
    chrome.scripting.executeScript({
        target: {tabId},
        func: (j) => { window.__e2iNavJob = j; },
        args: [{selector: job.selector || '', attr: job.attr || 'href', pattern: job.pattern || '', load: !!job.load, fetch: job.fetch || '', open: job.open || '', media: !!job.media}]
    }).then(() => chrome.scripting.executeScript({
        target: {tabId},
        files: ['contentscripts/navProbe.js']
    })).catch((e) => e2iBoxLog('nav probe injection failed: ' + e));
}

function navMatches(job, url) {
    try {
        return !!job && !!job.pattern && new RegExp(job.pattern).test(url);
    } catch (e) {
        return false;
    }
}

// v1.26 ("navmedia"): runs in the page. The job names the page's own object that holds the blob: addresses of the
// playlist and the AES key its player uses once the user started it. Only read, nothing of the page is changed;
// null as long as the player does not run, 'PART' while segments of the playlist have no address yet.
async function navReadPlayer(media, partial) {
    const player = window[media.object];
    const blobUrl = (name) => {
        const value = player && name ? player[name] : '';
        return typeof value === 'string' && value.startsWith('blob:') ? value : '';
    };
    const playlistUrl = blobUrl(media.playlist);
    const keyUrl = blobUrl(media.key);
    if (!playlistUrl || !keyUrl) {
        return null;
    }
    let playlist = await (await fetch(playlistUrl)).text();
    const key = new Uint8Array(await (await fetch(keyUrl)).arrayBuffer());
    // a segment the player loaded ahead: its web address instead of the blob:
    const partUrl = blobUrl(media.part);
    if (partUrl && player[media.partUrl]) {
        playlist = playlist.split(partUrl).join(new URL(player[media.partUrl], location.href).href);
    }
    if (!playlist.includes('#EXTINF') || key.length !== 16) {
        return null;
    }
    // filehost.net: only the first segments have their address in the playlist, the others a placeholder
    // (https://segment.invalid/0/11) - the player's own list {placeholder: address} is complete a moment later
    const addresses = (media.addresses && player[media.addresses]) || {};
    playlist = playlist.split('\n').map((line) => {
        const address = Object.hasOwn(addresses, line.trim()) ? addresses[line.trim()] : '';
        return typeof address === 'string' && /^https?:\/\//.test(address) ? address : line;
    }).join('\n');
    if (!partial && /^https?:\/\/[^/\s]+\.invalid\//m.test(playlist)) {
        return 'PART';
    }
    return {playlist, key: Array.from(key, (b) => b.toString(16).padStart(2, '0')).join('')};
}

async function navTakeMedia(tabId, url, partial) {
    const job = (await navGetJobs())[tabId];
    if (!job?.media) {
        return 'DONE';
    }
    const results = await chrome.scripting.executeScript({target: {tabId}, world: 'MAIN', func: navReadPlayer, args: [job.media, !!partial]});
    const found = results?.[0]?.result;
    if (!found) {
        return 'WAIT';
    }
    if (found === 'PART') {
        return found;
    }
    await navFinish(tabId, url, undefined, found);
    return 'DONE';
}

// runs in the page of a NAV job whose result nobody took
function navShowNote(text) {
    const note = document.createElement('div');
    note.id = 'mye2i-no-start-page';
    note.setAttribute('style', 'position:fixed;top:0;left:0;right:0;z-index:2147483647;padding:12px 16px;background:#ffd54f;' +
        'color:#000;font:16px/1.4 sans-serif;text-align:center;box-shadow:0 2px 6px rgba(0,0,0,.4)');
    note.textContent = text;
    (document.body || document.documentElement).appendChild(note);
}

const NO_START_PAGE_TEXT = 'The result did not reach the box: no open MyE2i start page took it. Reload the start page (F5) or open the address shown on the receiver screen again, then press the button once more.';

async function navFinish(tabId, url, data, media) {
    const job = await navTakeJob(tabId);
    if (!job) {
        return;
    }
    e2iBoxLog('nav job ' + job.captchaId + ': link found' + (typeof data === 'string' ? ' (with the page\'s answer, ' + data.length + ' chars)' : ''));
    const result = {user_agent: navigator.userAgent, cookie: [], url: url, links: [url]};
    if (typeof data === 'string') {
        // l=1 + x=: the answer of the request the loaded page made (navProbe.js asked once more)
        result.data = data;
    }
    if (media) {
        result.media = media;
    }
    // UTF-8 first: btoa() throws on anything outside Latin-1
    const token = btoa(unescape(encodeURIComponent(JSON.stringify(result))));
    e2iRelayResponse(job.captchaId, token, (sent) => {
        if (sent !== 'NO_START_PAGE') {
            chrome.tabs.remove(tabId).catch(() => {});
            return;
        }
        chrome.scripting.executeScript({target: {tabId}, func: navShowNote, args: ['MyE2i: ' + NO_START_PAGE_TEXT]})
            .catch((e) => e2ilog('note not shown: ' + e));
    });
}

chrome.webNavigation.onBeforeNavigate.addListener(async (details) => {
    if (details.frameId !== 0) {
        return;
    }
    const jobs = await navGetJobs();
    // l=1: the tab loads the link, navProbe.js reports it from the loaded page
    if (navMatches(jobs[details.tabId], details.url) && !jobs[details.tabId].load) {
        navFinish(details.tabId, details.url);
    }
});

// ---- Firefox: inject the fragment-triggered content scripts ------------
// Chrome runs contentscripts/rc2ContentscriptProxy.js (and, for the debug
// snapshot, dbgHook.js) via manifest "include_globs": ["*#e2it*"]. Firefox
// matches globs without the URL fragment, so those manifest entries never
// fire there - the Firefox build (build_release.py --firefox) leaves them
// out and this listener injects the same files as soon as a top-level
// navigation with an "#e2it" fragment commits.
const IS_FIREFOX = typeof navigator !== 'undefined' && navigator.userAgent.includes('Firefox');

if (IS_FIREFOX) {
    chrome.webNavigation.onCommitted.addListener(async (details) => {
        if (details.frameId !== 0 || !details.url.includes('#e2it')) {
            return;
        }
        const target = {tabId: details.tabId};
        try {
            if (details.url.includes('#e2itnv')) {
                // without a script in the page: one that redirects at once is gone before the script ran
                await navRegister(details.tabId, new URL(details.url).hash);
                return;
            }
            if (details.url.includes('#e2itdbg')) {
                await chrome.scripting.executeScript({
                    target,
                    files: ['contentscripts/dbgHook.js'],
                    world: 'MAIN',
                    injectImmediately: true
                });
            }
            await chrome.scripting.executeScript({
                target,
                files: ['contentscripts/rc2ContentscriptProxy.js'],
                injectImmediately: true
            });
        } catch (e) {
            e2iBoxLog('fragment script injection failed: ' + e);
        }
    });
}

// ---- Debug snapshot support -------------------------------------------
// A tab opened with "#e2itdbg" registers itself here (DBG_REGISTER). The
// probe script is injected after every finished load of such a tab, because
// a Cloudflare challenge can reload the page and drop the fragment. The tab
// list lives in chrome.storage.session: a MV3 service worker is suspended
// after ~30 s idle and would otherwise forget the tab while the user is
// still solving the challenge.
const DBG_HOOK_ID = 'e2i-dbg-hook';

async function dbgGetTabs() {
    const stored = await chrome.storage.session.get('dbgTabs');
    return stored.dbgTabs || [];
}

async function dbgAddTab(tabId) {
    const tabs = await dbgGetTabs();
    if (!tabs.includes(tabId)) {
        tabs.push(tabId);
        await chrome.storage.session.set({dbgTabs: tabs});
    }
    // fetch()/XHR recorder, also for pages reached after a redirect (the
    // static manifest entry only covers URLs that still carry the fragment)
    try { await chrome.scripting.unregisterContentScripts({ids: [DBG_HOOK_ID]}); } catch (e) {}
    try {
        await chrome.scripting.registerContentScripts([{
            id: DBG_HOOK_ID,
            js: ['contentscripts/dbgHook.js'],
            matches: ['<all_urls>'],
            runAt: 'document_start',
            world: 'MAIN',
            allFrames: false,
            persistAcrossSessions: false
        }]);
    } catch (e) {
        e2iBoxLog('debug hook registration failed: ' + e);
    }
}

async function dbgRemoveTab(tabId) {
    try {
        const tabs = await dbgGetTabs();
        if (!tabs.includes(tabId)) {
            return;
        }
        const left = tabs.filter((id) => id !== tabId);
        await chrome.storage.session.set({dbgTabs: left});
        if (left.length === 0) {
            try { await chrome.scripting.unregisterContentScripts({ids: [DBG_HOOK_ID]}); } catch (e) {}
        }
    } catch (e) {
        e2ilog('debug tab cleanup failed: ' + e);
    }
}

function dbgInjectProbe(tabId) {
    chrome.scripting.executeScript({
        target: {tabId},
        files: ['contentscripts/dbgProbe.js']
    }).catch((e) => e2iBoxLog('probe injection failed: ' + e));
}

chrome.tabs.onUpdated.addListener(async (tabId, changeInfo) => {
    if (changeInfo.status !== 'complete') {
        return;
    }
    const tabs = await dbgGetTabs();
    if (tabs.includes(tabId)) {
        dbgInjectProbe(tabId);
    }
    const jobs = await navGetJobs();
    if (jobs[tabId]) {
        navInjectProbe(tabId, jobs[tabId]);
    }
});

/*
chrome.webNavigation.onCommitted.addListener((details) => {
  if (details.frameId === 0) {
    readyTabs.delete(details.tabId);
    lastStatus.delete(details.tabId);
  }
});
*/

function SendHttpStatus(tabId) {
    if (readyTabs.has(tabId)) {
        const data = lastStatus.get(tabId);
        if (data) {
            E2iSendMsgToProxy(tabId, {
                action: "HTTP_STATUS",
                ...data
            });
        }
    }
}

chrome.webRequest.onCompleted.addListener(
    (details) => {
    if (details.tabId >= 0 && details.type === "main_frame" && details.url.includes("#e2itco")) {
      lastStatus.set(details.tabId, {
        status: details.statusCode,
        url: details.url
      });
      //SendHttpStatus(details.tabId);
    }
}, {
    urls: ["<all_urls>"]
});


chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {

    // debug snapshot sections can be megabytes - only log the start
    e2ilog('MESSAGE IN BACGROUND chrome.runtime.onMessag(): ' + JSON.stringify(msg).slice(0, 500));

    const tabId = sender.tab.id;

    if (msg.action === "PROXY_READY") {
        readyTabs.add(tabId);
        SendHttpStatus(tabId);
        sendResponse('OK');
    }
    
    if (msg.action === "runMainScript") {
            chrome.scripting.executeScript({
            target: { tabId },
            world: 'MAIN',
            files: ["contentscripts/rc2Contentscript.js"]
        }).then(sendResponse);
    }

    if (msg.action === "OPEN_SOLVER") {
        refererOpenSolver(msg.url, sender.tab).then(
            () => sendResponse({ok: true}),
            (e) => sendResponse({ok: false, error: String(e?.message || e)})
        );
        return true;
    }

    if (msg.action === "CLOSE_ME" && sender.tab?.id) {
        chrome.tabs.remove(sender.tab.id);
        sendResponse('OK');
    }

    if (msg.action === "GET_COOKIE") {

        let request = msg.data;

        //chrome.cookies.getAll
        let cookieParams =  {};
        if (request.name) {
            cookieParams.name = request.name;
        }

        if (request.type === 'domain') {
            e2ilog("MyE2i get base on domain " + request.domain);
            cookieParams.domain = request.domain;
        }

        if (request.type === 'url') {
            e2ilog("MyE2i get base on url " + request.url);
            cookieParams.url = request.url;
        }

        if (request.with_partition_key === true) {
            e2ilog("MyE2i with partition key " + JSON.stringify(request.partition_key));
            cookieParams.partitionKey = request.partition_key;
        }

        try {
            chrome.cookies.getAll(cookieParams, function(cookies){
                if (chrome.runtime.lastError) {
                    e2ilog("MyE2i cookie query failed: " + chrome.runtime.lastError.message);
                }
                e2ilog("MyE2i cookie callback!");
                e2ilog("MyE2i get cookies: " + JSON.stringify(cookies));
                sendResponse({cookies: cookies || [], idx:request.idx})
             });
        } catch(e) {
            e2ilog("MyE2i cookie getAll error! Remove partitionKey!");
            if (request.with_partition_key === true) {
                delete cookieParams.partitionKey;

                chrome.cookies.getAll(cookieParams, function(cookies){
                    e2ilog("MyE2i cookie callback after removing partitionKey!");
                    e2ilog("MyE2i get cookies: " + JSON.stringify(cookies));
                    sendResponse({cookies: cookies || [], idx:request.idx})
                 });
            }
        }

        //chrome.cookies.getAll({url: request.url, name: request.name}, sendResponse);
        //chrome.cookies.getAll({url: request.url}, sendResponse);
        // keep sendResponse channel open
        return true;

    }

    if (msg.action === "DEBUG_LOG") {
        // Debug lines from the challenge tab go to the local e2it.html tab (same relay
        // pattern as SEND_RESPONSE), which passes them on to mye2iserver.py.
        chrome.tabs.query({
            url: [E2IT_TAB_URL]
        }, function (tabs) {
            if (tabs !== undefined && tabs.length > 0) {
                for (const tab of tabs) {
                    e2iSendToTab(tab.id, {
                        action: "DEBUG_LOG",
                        msg: msg.msg
                    });
                }
            }
            sendResponse('DONE');
        });
        return true;
    }

    if (msg.action === "DBG_REGISTER") {
        dbgAddTab(tabId).then(() => {
            sendResponse('OK');
            // a small page can already be "complete" before the tab was
            // stored above (the onUpdated listener then found nothing to
            // do) - inject right away in that case. The probe guards itself
            // against running twice.
            chrome.tabs.get(tabId, (tab) => {
                if (tab?.status === 'complete') {
                    dbgInjectProbe(tabId);
                }
            });
        });
        return true;
    }

    if (msg.action === "NAV_REGISTER") {
        navRegister(tabId, msg.fragment).then(() => sendResponse('OK'));
        return true;
    }

    if (msg.action === "NAV_FOUND") {
        navFinish(tabId, msg.url, msg.data).then(() => sendResponse('OK')).catch((e) => {
            e2iBoxLog('nav job finish failed: ' + e);
            sendResponse('ERROR');
        });
        return true;
    }

    if (msg.action === "NAV_MEDIA") {
        navTakeMedia(tabId, sender.tab.url, msg.partial).then(sendResponse).catch((e) => {
            // the page is just being replaced or its blob is gone: asked again in a second
            e2ilog('player not readable: ' + e);
            sendResponse('WAIT');
        });
        return true;
    }

    if (msg.action === "DBG_DONE") {
        dbgRemoveTab(tabId).then(() => sendResponse('OK'));
        return true;
    }

    if (msg.action === "DEBUG_DUMP") {
        // one section of the debug snapshot: hand it to the still-open local
        // e2it.html tab, which POSTs it to mye2iserver.py (/debugdump).
        chrome.tabs.query({
            url: [E2IT_TAB_URL]
        }, function (tabs) {
            if (tabs === undefined || tabs.length === 0) {
                sendResponse('NO_E2IT_TAB');
                return;
            }
            e2iSendToTab(tabs[0].id, {
                action: "DEBUG_DUMP",
                name: msg.name,
                data: msg.data
            }, function (resp) {
                sendResponse(resp || 'DONE');
            });
        });
        return true;
    }

    if (msg.action === "SEND_RESPONSE") {
        let response = msg.response;

        let callbackUrl = "" + response.callbackUrl + "";
        if (callbackUrl.includes("://") && callbackUrl.endsWith('/')) {
            callbackUrl += "response?" + "c=" + response.captchaId + "&token=" + response.token;
            const xhr = new XMLHttpRequest();
            xhr.onload = function () {
                e2ilog(Date.now() + " | response send OK");
                sendResponse('OK');
            };
            xhr.onerror = function () {
                e2ilog(Date.now() + " | response send FAILED");
                sendResponse('ERROR');
            };
            xhr.open("GET", callbackUrl);
            xhr.responseType = "text";
            xhr.send();
        } else {
            e2iRelayResponse(response.captchaId, response.token, sendResponse);
        }
        
    }

  return true;
});
