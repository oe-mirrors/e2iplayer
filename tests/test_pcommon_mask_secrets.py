# pCommon.maskSecrets(): captcha service credentials (2captcha/9kw key in the URL,
# DeathByCaptcha password in the POST data) never reach the debug log. pCommon itself
# needs enigma2, so only the helpers and their constants are taken out of the source.
import ast
import os
import re

import pytest

SOURCE = os.path.join(os.path.dirname(__file__), "..", "IPTVPlayer", "libs", "pCommon.py")
NAMES = ("_SECRET_FIELDS", "_SECRET_FIELD_RE", "_SECRET_JSON_RE", "_SECRET_HEADER_RE", "_SECRET_USERINFO_RE", "_COOKIE_FIELDS", "_COOKIE_HEADER_RE", "_PROXY_FIELDS",
         "maskCookies", "_maskField", "maskSecrets")


@pytest.fixture(scope="module")
def maskSecrets():
    with open(SOURCE, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    nodes = [n for n in tree.body if (isinstance(n, ast.FunctionDef) and n.name in NAMES)
             or (isinstance(n, ast.Assign) and any(getattr(t, "id", None) in NAMES for t in n.targets))]
    assert len(nodes) == len(NAMES)
    namespace = {"re": re}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), SOURCE, "exec"), namespace)
    return namespace["maskSecrets"]


def test_api_key_in_url(maskSecrets):
    url = "https://2captcha.com/in.php?key=abc123SECRET&method=userrecaptcha&googlekey=6Lc-site&json=1"
    masked = maskSecrets(url)
    assert "abc123SECRET" not in masked
    assert "key=***&method=userrecaptcha" in masked
    # googlekey is the public site key, not a credential
    assert "googlekey=6Lc-site" in masked
    assert maskSecrets("https://www.9kw.eu/index.cgi?apikey=XYZ&action=x") == "https://www.9kw.eu/index.cgi?apikey=***&action=x"


def test_password_in_post_data(maskSecrets):
    post = {"username": "me", "password": "hunter2", "type": "4", "token_params": "{}"}
    masked = maskSecrets(post)
    assert masked == {"username": "me", "password": "***", "type": "4", "token_params": "{}"}
    assert post["password"] == "hunter2"  # the request itself still gets the real data
    assert maskSecrets("username=me&password=hunter2&type=4") == "username=me&password=***&type=4"
    assert maskSecrets(b"username=me&password=hunter2") == "username=me&password=***"


def test_params_dict_with_url(maskSecrets):
    params = {"url": "https://2captcha.com/res.php?key=SECRET&action=get&id=1", "header": {"User-Agent": "x"}}
    masked = maskSecrets(params)
    assert "SECRET" not in str(masked)
    assert masked["header"] == {"User-Agent": "x"}


def test_ordinary_values_unchanged(maskSecrets):
    url = "https://site.example/video?id=5&monkey=1&keyword=abc"
    assert maskSecrets(url) == url
    assert maskSecrets(None) is None
    assert maskSecrets(42) == 42


def test_oauth_tokens(maskSecrets):
    # the token request of the YouTube sign-in: the refresh token alone opens the account
    masked = maskSecrets("client_id=ID&client_secret=SEC&refresh_token=1%2F%2F0abc-DEF_g&grant_type=refresh_token")
    assert masked == "client_id=***&client_secret=***&refresh_token=***&grant_type=refresh_token"
    assert maskSecrets({"access_token": "ya29.x", "expires_in": 3599}) == {"access_token": "***", "expires_in": 3599}
    assert maskSecrets('{"refresh_token": "1//0abc", "device_code": "AH-1"}') == '{"refresh_token": "***", "device_code": "***"}'


def test_logins_of_the_sites(maskSecrets):
    # weeb.tv, freedisc.pl, subsource.net
    assert maskSecrets({"username": "me", "userpassword": "x1"}) == {"username": "me", "userpassword": "***"}
    assert maskSecrets("email_login=me&password_login=x1") == "email_login=me&password_login=***"
    assert maskSecrets({"X-API-Key": "x1", "Accept": "*/*"}) == {"X-API-Key": "***", "Accept": "*/*"}
    assert maskSecrets("-H X-Api-Key: x1 -H Proxy-Authorization: Basic x2") == "-H X-Api-Key: *** -H Proxy-Authorization: ***"


def test_cookies_keep_their_names_only(maskSecrets):
    assert maskSecrets({"Cookie": "sid=x1; lang=de"}) == {"Cookie": "sid=***; lang=***"}
    assert maskSecrets({"cookie_items": {"sid": "x1"}}) == {"cookie_items": {"sid": "***"}}
    # command lines of the players and downloaders
    assert maskSecrets("wget --header 'Cookie: sid=x1; lang=de' --header 'Referer: https://r.example/?a=b' 'https://a.example/v?id=5'") == \
        "wget --header 'Cookie: sid=***; lang=***' --header 'Referer: https://r.example/?a=b' 'https://a.example/v?id=5'"
    assert maskSecrets("exteplayer3 -h 'Cookie: sid=x1\r\nReferer: https://r.example/?a=b\r\n'") == "exteplayer3 -h 'Cookie: sid=***\r\nReferer: https://r.example/?a=b\r\n'"
    assert maskSecrets({"set-cookie": b"sid=x1; path=/"})["set-cookie"].startswith("sid=***")


def test_login_in_an_address(maskSecrets):
    assert maskSecrets("http://user:pa55@proxy.example:3128") == "http://***@proxy.example:3128"
    assert maskSecrets({"http_proxy": "user:p@ss@proxy:1"}) == {"http_proxy": "***@proxy:1"}
    for url in ("https://a.example/@user/x:1", "https://a.example:8080/p?mail=a@b.example", "https://a.example/a:b@c"):
        assert maskSecrets(url) == url
