# SPDX-License-Identifier: Apache-2.0
"""Build a PEP 427 cp311-abi3 wheel for rattle_py using Python stdlib only."""

import argparse
import base64
import datetime
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import zipfile

DIST_NAME = "rattle_py"
DIST_VERSION = "0.1.0"
ABI_TAG = "cp311-abi3"


def _find_cc():
    env_cc = os.environ.get("CC")
    if env_cc:
        return env_cc
    for candidate in ("gcc", "cc", "clang"):
        found = shutil.which(candidate)
        if found:
            return found
    raise RuntimeError("no C compiler found (tried CC, gcc, cc, clang)")


def _platform_tag():
    return sysconfig.get_platform().replace("-", "_").replace(".", "_")


def _kernel_lib_name():
    if sys.platform == "win32":
        return "rattle_py_kernel.dll"
    if sys.platform == "darwin":
        return "librattle_py_kernel.dylib"
    return "librattle_py_kernel.so"


def _ext_module_name():
    if sys.platform == "win32":
        return "_rattle_py.pyd"
    return "_rattle_py.abi3.so"


def _sha256_record(data):
    digest = hashlib.sha256(data).digest()
    encoded = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return f"sha256={encoded}", len(data)


def _zip_date_time():
    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    if epoch:
        ts = datetime.datetime.fromtimestamp(int(epoch), tz=datetime.timezone.utc)
        return (ts.year, ts.month, ts.day, ts.hour, ts.minute, ts.second)
    return (2026, 1, 1, 0, 0, 0)


def _write_reproducible_entry(zf, arcname, payload):
    info = zipfile.ZipInfo(filename=arcname, date_time=_zip_date_time())
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    zf.writestr(info, payload)


def _write_metadata(dist_info_prefix, plat_tag):
    metadata = (
        "Metadata-Version: 2.1\n"
        "Name: rattle-py\n"
        f"Version: {DIST_VERSION}\n"
        "Summary: CPython abi3 NumPy interop example for Rattle\n"
        "License: Apache-2.0\n"
        "Requires-Python: >=3.11\n"
    ).encode("utf-8")
    wheel_meta = (
        "Wheel-Version: 1.0\n"
        "Generator: rattle-build-wheel\n"
        "Root-Is-Purelib: false\n"
        f"Tag: {ABI_TAG}-{plat_tag}\n"
    ).encode("utf-8")
    return [
        (f"{dist_info_prefix}/METADATA", metadata),
        (f"{dist_info_prefix}/WHEEL", wheel_meta),
    ]


def build_wheel(out_dir, source_root=None, library=None):
    if source_root is None:
        source_root = Path(__file__).resolve().parent
    else:
        source_root = Path(source_root).resolve()

    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    cc = _find_cc()
    plat_tag = _platform_tag()
    kernel_name = _kernel_lib_name()
    ext_name = _ext_module_name()
    include_dir = sysconfig.get_path("include")
    if not include_dir or not (Path(include_dir) / "Python.h").exists():
        raise RuntimeError(f"Python.h not found in {include_dir!r}")

    with tempfile.TemporaryDirectory(prefix="rattle_wheel_build_") as tmp:
        build_dir = Path(tmp)
        kernel_path = build_dir / kernel_name
        ext_path = build_dir / ext_name
        kernel_src = source_root / "src" / "kernel.rs"
        ext_src = source_root / "ext" / "rattle_pyext.c"

        if library is not None:
            lib_src = Path(library).resolve()
            if not lib_src.is_file():
                raise FileNotFoundError(f"prebuilt library not found: {lib_src}")
            shutil.copy2(lib_src, kernel_path)
        else:
            rustc_cmd = [
                "rustc",
                "--edition",
                "2024",
                "--crate-name",
                "rattle_py_kernel",
                "--crate-type=cdylib",
                "-D",
                "warnings",
                str(kernel_src),
                "-o",
                str(kernel_path),
            ]
            subprocess.run(rustc_cmd, check=True)

        cc_cmd = [
            cc,
            "-shared",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-DPy_LIMITED_API=0x030B0000",
            f"-I{include_dir}",
            str(ext_src),
            "-o",
            str(ext_path),
        ]
        if sys.platform == "win32":
            libs_dir = Path(sys.base_prefix) / "libs"
            if not (libs_dir / "python3.lib").exists():
                raise RuntimeError(f"python3.lib not found in {libs_dir}")
            cc_cmd.extend([
                f"-L{libs_dir}",
                f"-L{build_dir}",
                "-Wl,--no-insert-timestamp",
                "-Wl,--image-base,0x10000000",
                str(kernel_path),
                "-lpython3",
            ])
        elif sys.platform == "darwin":
            cc_cmd.extend([
                "-fPIC",
                "-undefined",
                "dynamic_lookup",
                f"-L{build_dir}",
                "-lrattle_py_kernel",
                "-Wl,-rpath,@loader_path",
            ])
        else:
            cc_cmd.extend([
                "-fPIC",
                f"-L{build_dir}",
                "-lrattle_py_kernel",
                "-Wl,-rpath,$ORIGIN",
                "-Wl,-z,nodelete",
                "-lm",
            ])
        subprocess.run(cc_cmd, check=True)

        dist_info = f"{DIST_NAME}-{DIST_VERSION}.dist-info"
        wheel_filename = f"{DIST_NAME}-{DIST_VERSION}-{ABI_TAG}-{plat_tag}.whl"
        wheel_path = out_dir / wheel_filename

        init_bytes = (source_root / "rattle_py" / "__init__.py").read_bytes()
        entries = [
            (f"{DIST_NAME}/__init__.py", init_bytes),
            (f"{DIST_NAME}/{ext_name}", ext_path.read_bytes()),
            (f"{DIST_NAME}/{kernel_name}", kernel_path.read_bytes()),
        ]
        entries.extend(_write_metadata(dist_info, plat_tag))

        record_lines = []
        with zipfile.ZipFile(wheel_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for arcname, payload in entries:
                _write_reproducible_entry(zf, arcname, payload)
                digest, size = _sha256_record(payload)
                record_lines.append(f"{arcname},{digest},{size}")
            record_path = f"{dist_info}/RECORD"
            record_lines.append(f"{record_path},,")
            _write_reproducible_entry(zf, record_path, ("\n".join(record_lines) + "\n").encode("utf-8"))

        return wheel_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out-dir",
        default="dist",
        help="directory where the built .whl file will be written",
    )
    parser.add_argument(
        "--library",
        default=None,
        help="optional prebuilt Rattle shared library (e.g. bazel-bin/examples/python/shared)",
    )
    args = parser.parse_args()
    wheel_path = build_wheel(args.out_dir, library=args.library)
    print(wheel_path)


if __name__ == "__main__":
    main()
