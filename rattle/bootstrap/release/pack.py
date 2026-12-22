#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""pack.py KIND FOLDER ARCHIVE EPOCH: packs FOLDER into ARCHIVE (zip or tar.gz), the same bytes each time.

The names in the archive start with FOLDER's own name. Files come in sorted order, with the time EPOCH (seconds), owner
root and no names; a file is executable in the archive if it is on disk. A symlink goes into a tar.gz as a link and is
refused in a zip. The gzip header has no name and no time.
"""
import gzip, io, os, stat, sys, tarfile, time, zipfile


def walk(folder):
    for base, dirs, files in os.walk(folder):
        dirs.sort()
        for name in sorted(files + [d for d in dirs if os.path.islink(os.path.join(base, d))]):
            yield os.path.join(base, name)


def main():
    if len(sys.argv) != 5 or sys.argv[1] not in ("zip", "tar.gz"):
        sys.exit(__doc__)
    kind, folder, archive, epoch = sys.argv[1], os.path.abspath(sys.argv[2]), sys.argv[3], int(sys.argv[4])
    top = os.path.basename(folder)
    paths = sorted(walk(folder), key=lambda p: os.path.relpath(p, folder).replace(os.sep, "/"))
    if kind == "zip":
        when = time.gmtime(max(epoch, 315532800))[:6]  # a zip cannot hold a time before 1980
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for p in paths:
                if os.path.islink(p):
                    sys.exit(f"pack.py: {p} is a symlink, which a zip does not take")
                rel = os.path.relpath(p, folder).replace(os.sep, "/")
                info = zipfile.ZipInfo(f"{top}/{rel}", date_time=when)
                info.compress_type = zipfile.ZIP_DEFLATED
                executable = os.access(p, os.X_OK) or p.endswith((".exe", ".dll"))
                info.external_attr = (stat.S_IFREG | (0o755 if executable else 0o644)) << 16
                with open(p, "rb") as f:
                    z.writestr(info, f.read(), compresslevel=9)
    else:
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w", format=tarfile.PAX_FORMAT) as t:
            for p in paths:
                rel = os.path.relpath(p, folder).replace(os.sep, "/")
                info = tarfile.TarInfo(f"{top}/{rel}")
                info.mtime, info.uid, info.gid, info.uname, info.gname = epoch, 0, 0, "", ""
                if os.path.islink(p):
                    info.type, info.linkname, info.mode = tarfile.SYMTYPE, os.readlink(p), 0o777
                    t.addfile(info)
                else:
                    with open(p, "rb") as f:
                        data = f.read()
                    info.size, info.mode = len(data), 0o755 if os.access(p, os.X_OK) else 0o644
                    t.addfile(info, io.BytesIO(data))
        with open(archive, "wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=9) as g:
            g.write(buffer.getvalue())


main()
