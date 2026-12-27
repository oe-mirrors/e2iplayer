#!/usr/bin/env python3
# Packs vk-layouts/*.kle (the sources of the on-screen keyboard layouts) into IPTVPlayer/vk/layouts.zip, the only file
# the plugin ships: 218 single files need a lot of flash. Run it after every change of a .kle file.
import glob
import io
import os
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    target = os.path.join(ROOT, "IPTVPlayer", "vk", "layouts.zip")
    files = sorted(glob.glob(os.path.join(ROOT, "vk-layouts", "*.kle")))
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in files:
            with io.open(path, encoding="utf-16", newline="") as f:
                data = f.read()
            # fixed date: the same layouts always give the same archive
            info = zipfile.ZipInfo(os.path.basename(path), (2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data.encode("utf-8"))
    print("%d layouts, %d bytes" % (len(files), os.path.getsize(target)))


if __name__ == "__main__":
    main()
