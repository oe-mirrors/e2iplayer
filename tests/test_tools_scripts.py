# Offline tests for tools/e2ijs.py (temp files of parallel scripts, time limit), tools/iptvnaming.py (season 0),
# tools/iptvwatchedhelper.py (markers written only on a change) and scripts/fakejd.py (lost keep-alive, skipped captcha).
import importlib.util
import json
import os
import sys
import threading
import types

import pytest

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "IPTVPlayer")
PKG = "Plugins.Extensions.IPTVPlayer"


def _stub(name, **attrs):
    mod = types.ModuleType(name)
    mod.__path__ = []
    mod.__dict__.update(attrs)
    sys.modules[name] = mod
    return mod


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *path))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def env(tmp_path):
    saved = dict(sys.modules)
    try:
        for name in ("Plugins", "Plugins.Extensions", PKG, PKG + ".tools", PKG + ".components", PKG + ".p2p3", "Components", "Tools"):
            _stub(name)

        def createTmpFile(name, data=''):
            path = str(tmp_path / name)
            with open(path, 'w') as f:
                f.write(data)
            return True, path

        def readTextFile(path):
            if not os.path.isfile(path):
                return False, ''
            with open(path) as f:
                return True, f.read()

        def writeTextFile(path, data):
            with open(path, 'w') as f:
                f.write(data)
            return True

        def rm(path):
            if os.path.isfile(path):
                os.remove(path)
            return True

        state = types.SimpleNamespace(tmp=tmp_path, commands=[], execute=None, writes=[])

        def atomicWrite(path, data):
            state.writes.append(os.path.basename(path))
            writeTextFile(path, data)
        config = _stub("Components.config", config=types.SimpleNamespace(plugins=types.SimpleNamespace(iptvplayer=types.SimpleNamespace())))
        _stub("Tools.Directories", fileExists=os.path.exists, resolveFilename=lambda *a: '', SCOPE_PLUGINS=0)
        tools = _stub(PKG + ".tools.iptvtools", CreateTmpFile=createTmpFile, ReadTextFile=readTextFile, WriteTextFile=writeTextFile, rm=rm,
                      GetJSCacheDir=lambda name: str(tmp_path / name), KeepDebugArtifact=lambda *a: False, AtomicWriteText=atomicWrite,
                      mkdirs=lambda path, *a: os.makedirs(path, exist_ok=True) or True, printDBG=lambda *a: None, printExc=lambda *a: None)
        tools.__getattr__ = lambda name: (lambda *a, **k: '')
        _stub(PKG + ".components.iptvplayerinit", TranslateTXT=lambda text: text, GetIPTVNotify=None)
        _stub(PKG + ".components.asynccall", iptv_execute=lambda: (lambda cmd: state.commands.append(cmd) or (state.execute(cmd) if state.execute else {'sts': True, 'code': 0, 'data': ''})))
        _stub(PKG + ".components.ihost").__getattr__ = lambda name: type(name, (object,), {})
        _stub(PKG + ".components.iptvchoicebox", IPTVChoiceBoxItem=None)
        _stub(PKG + ".components.iptvconfigmenu", IsMediaNamingNormalized=lambda: True)
        _load(PKG + ".p2p3.pVer", "p2p3", "pVer.py")
        _load(PKG + ".p2p3.manipulateStrings", "p2p3", "manipulateStrings.py")
        state.config = config.config.plugins.iptvplayer
        yield state
    finally:
        sys.modules.clear()
        sys.modules.update(saved)


def _e2ijs(quickjs):
    module = _load(PKG + ".tools.e2ijs", "tools", "e2ijs.py")
    module.quickjs_available = lambda: quickjs
    module.duktape_version = lambda: '226'
    module.DUK_PATH, module.QJS_PATH = 'duk', 'qjs'
    return module


@pytest.mark.parametrize('quickjs', [True, False])
def test_scripts_of_two_threads_do_not_mix(env, quickjs):
    e2ijs = _e2ijs(quickjs)
    both = threading.Barrier(2)

    def execute(cmd):
        # both scripts are written before one of them runs
        both.wait(5)
        path = [part.strip('"') for part in cmd.split() if part.strip('"').endswith('.js')][-1]
        with open(path) as f:
            data = f.read()
        both.wait(5)
        return {'sts': True, 'code': 0, 'data': data}
    env.execute = execute
    results = {}
    threads = [threading.Thread(target=lambda code=code: results.setdefault(code, e2ijs.js_execute(code)['data'])) for code in ('A', 'B')]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert results == {'A': 'A', 'B': 'B'} and list(env.tmp.iterdir()) == []


def test_duktape_gets_a_time_limit(env):
    e2ijs = _e2ijs(False)
    assert e2ijs.js_execute_ext([{'code': 'while(1);'}])['sts']
    assert e2ijs.js_execute_ext([{'code': 'while(1);'}], {'timeout_sec': 7})['sts']
    assert ' -t 60 ' in env.commands[0] and ' -t 7 ' in env.commands[1]
    # the compile step of a cached script has a file name per thread as well
    e2ijs.js_execute_ext([{'name': 'lib', 'code': 'x'}])
    assert str(threading.get_ident()) in env.commands[2]


def test_season_zero_is_named(env):
    naming = _load(PKG + ".tools.iptvnaming", "tools", "iptvnaming.py")
    assert naming.normalizeMediathekTitle('Show - Special', sxeHint='S00E05') == 'Show - S00E05 - Special'
    assert naming.normalizeMediathekTitle('Show - Start', sxeHint='S1E2') == 'Show - S01E02 - Start'
    assert naming._pad2('') == naming._pad2(None) == ''


def test_watched_markers_are_written_on_a_change_only(env):
    env.config.ConfigDir = types.SimpleNamespace(value=str(env.tmp))
    module = _load(PKG + ".tools.iptvwatchedhelper", "tools", "iptvwatchedhelper.py")
    helper = module.IPTVWatchedHelper('test')
    helper.isMarkingAllowed = lambda: True
    helper._ensureWatchedDir = lambda hostName=None: True
    helper.getWatchedFilePath = lambda key: str(env.tmp / (key + '.watched'))
    parent, children = {'k': 'P'}, [{'k': 'c1'}, {'k': 'c2'}]

    def key(item):
        return item['k']
    helper.markItemWatched({}, 'c1')
    env.writes[:] = []
    for _run in range(3):
        row = dict(parent)
        assert helper.updateParentWatchedState(row, children, key) and helper.recomputeGroupWatched(children, key, dict(parent))
        assert helper.recomputeKeyState('P', ['c1', 'c2'])
        # the row gets its mark also when nothing was written
        assert row.get('isStarted') is True and not row.get('isWatched')
    assert env.writes == ['P.watched'] and helper.getWatchedState('P') == 'started'
    helper.markItemWatched({}, 'c2')
    env.writes[:] = []
    for _run in range(3):
        row = dict(parent)
        assert helper.updateParentWatchedState(row, children, key) and row.get('isWatched') is True
    assert env.writes == ['P.watched'] and helper.getWatchedState('P') == 'watched'
    helper.unmarkItemWatched({}, 'c2')
    helper.recomputeKeyState('P', ['c1', 'c2'])
    assert helper.getWatchedState('P') == 'started'


@pytest.fixture
def fakejd(monkeypatch):
    import signal
    monkeypatch.setattr(signal, 'signal', lambda *a: None)
    spec = importlib.util.spec_from_file_location("fakejd_under_test", os.path.join(ROOT, "scripts", "fakejd.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_lost_keepalive_does_not_end_the_captcha(fakejd):
    class Jd(object):
        answers = [None, ValueError('no answer'), {'rid': 1}, fakejd.MYJDException('session gone')]
        updates = 0

        def get_session_token(self):
            return 'x'

        def request_api(self, *args):
            answer = self.answers.pop(0)
            if isinstance(answer, BaseException):
                raise answer
            return answer

        def update_request_id(self):
            self.updates += 1
    jd = Jd()
    for _try in range(3):
        fakejd.keepAlive(jd)
    assert jd.updates == 3
    with pytest.raises(fakejd.MYJDException):
        fakejd.keepAlive(jd)


@pytest.mark.parametrize('request_,result', [({'url': '/captcha/skip', 'params': [], 'rid': 1}, ''),
                                             ({'url': '/captcha/solve', 'params': ['1', '"TOKEN"'], 'rid': 1}, 'TOKEN')])
def test_skipped_captcha_is_no_token(fakejd, monkeypatch, request_, result):
    monkeypatch.setattr(fakejd, 'decrypt', lambda token, data: json.dumps(request_))
    monkeypatch.setattr(fakejd, 'encrypt', lambda token, data: b'')
    monkeypatch.setattr(fakejd, 'updateStatus', lambda *a: None)
    handler = fakejd.MyjdRequestHandler.__new__(fakejd.MyjdRequestHandler)
    handler.server = types.SimpleNamespace(get_device_secret=lambda: b'x', captcha_result=None, captcha_data={'id': 1})
    handler.path, handler.headers = '/t_00_1/x', {'Content-Length': '0'}
    handler.rfile = types.SimpleNamespace(read=lambda size: b'')
    handler.wfile = types.SimpleNamespace(write=lambda data: None)
    handler._set_headers = lambda *a: None
    handler.do_POST()
    assert handler.server.captcha_result == result


def test_requests_of_fakejd_have_a_time_limit(fakejd, monkeypatch):
    seen = []

    class Opener(object):
        def open(self, req, timeout=None):
            seen.append(timeout)
            raise OSError('timed out')
    monkeypatch.setattr(fakejd, 'build_opener', lambda *a: Opener())
    assert fakejd.getPage('http://a/')[0] == 0 and seen[0]


def test_the_captcha_log_shows_no_session(fakejd, capsys, monkeypatch):
    monkeypatch.setattr(fakejd, 'DEBUGE', True)
    fakejd.printDBG('url [http://api/my/keepalive?sessiontoken=abc123&rid=7&signature=beef]')
    fakejd.printDBG('url [http://api/my/connect?email=me%40mail.org&appkey=JD]')
    fakejd.printDBG('POST /t_abc123_device/captcha/get HTTP/1.1')
    text = capsys.readouterr().out
    assert 'keepalive' in text and '_device/captcha/get' in text and 'appkey=JD' in text and 'rid=7' in text
    assert not [secret for secret in ('abc123', 'beef', 'mail.org') if secret in text]
