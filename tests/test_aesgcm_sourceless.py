# libs/aesgcm as the feed installs it: only .pyc files, no source. The class name check of deprecations.py read the
# source line of the caller and failed there ("'NoneType' object is not iterable"), so nothing was decrypted.
import compileall
import os
import shutil
import subprocess
import sys

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "IPTVPlayer", "libs", "aesgcm")
# AES-256-GCM, test case 14 of the GCM specification: key, nonce and plain text are zero
CODE = ("from aesgcm import python_aesgcm\n"
        "assert not python_aesgcm.__file__.endswith('.py')\n"
        "c = python_aesgcm.new(bytes(32))\n"
        "assert c.open(bytes(12), bytes.fromhex('cea7403d4d606b6e074ec5d3baf39d18d0d1c8a799996bf0265b98b5d48ab919')) == bytes(16)\n")


def test_aesgcm_works_without_source(tmp_path):
    pkg = tmp_path / "aesgcm"
    shutil.copytree(SRC, str(pkg), ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    assert compileall.compile_dir(str(pkg), quiet=1, legacy=True)
    for path in pkg.glob("*.py"):
        path.unlink()
    res = subprocess.run([sys.executable, "-c", CODE], cwd=str(tmp_path), capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
