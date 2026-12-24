#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests of how build_rattle.py builds libantt_facade.dylib. They need no Rattle compiler."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import build_rattle as build

ANTT = build.REPO_DIR / "antt"  # Cargo runs here, where the toolchain is pinned.
SHIM = '#[unsafe(no_mangle)]\npub extern "C" fn rattle_shim_test(x: usize) {\n    println!("{:?}", vec![0; x]);\n}\n'


def workspace(ws):
    ws.mkdir(parents=True)
    shims = ws.parent / "test.shims"
    shims.write_text(SHIM, encoding="utf-8")
    build.write_facade_workspace(ws, shims)


def cargo_environment():
    """For the pinned toolchain, or else for the stable one. RUSTC_BOOTSTRAP lets any of them read `trim-paths`. It installs none."""
    env = {**os.environ, "RUSTUP_AUTO_INSTALL": "0", "RUSTC_BOOTSTRAP": "1"}
    for more in ({}, {"RUSTUP_TOOLCHAIN": "stable"}):
        try:
            if subprocess.run(["cargo", "--version"], cwd=ANTT, env={**env, **more}, capture_output=True).returncode == 0:
                return {**env, **more}
        except FileNotFoundError:
            break
    raise unittest.SkipTest("neither the toolchain that antt pins nor the stable one is installed (rustup.rs)")


class Facade(unittest.TestCase):
    @unittest.skipIf(sys.platform == "win32", "the workspace is made of symbolic links")
    def test_cargo_loads_the_workspace_and_no_path_leads_out_of_it(self):
        env = cargo_environment()
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp).resolve() / "ws"
            workspace(ws)
            run = subprocess.run(["cargo", "metadata", "--offline", "--no-deps", "--format-version=1", "--manifest-path", str(ws / "Cargo.toml")],
                                 cwd=ANTT, env=env, capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            packages = json.loads(run.stdout)["packages"]
            self.assertEqual({p["name"] for p in packages}, {"antt-facade", "antt-facade-dylib"})
            # Cargo hashes the whole path of a crate outside the workspace into its symbols.
            paths = [d["path"] for p in packages for d in p["dependencies"]]
            self.assertIn(str(ws / "antt/crates/antt-elab"), paths)
            self.assertEqual([p for p in paths if not Path(p).is_relative_to(ws)], [])

    def test_the_environment_names_no_local_folder(self):
        # antt-elab's build script hashes the flags into the library.
        with mock.patch.dict(os.environ, {"RUSTFLAGS": "", "CARGO_HOME": "/home/of/cargo", "MACOSX_DEPLOYMENT_TARGET": "13.0"}):
            env = build.facade_environment()
        for folder in (str(build.REPO_DIR), "/home/of/cargo"):
            self.assertNotIn(folder, env["RUSTFLAGS"])
        self.assertIsNone(env.get("MACOSX_DEPLOYMENT_TARGET"))

    @unittest.skipUnless(sys.platform == "darwin", "it links with Apple's linker")
    def test_two_folders_give_the_same_bytes(self):
        # The real profile, flags and signature, with a facade that is empty: antt itself takes minutes.
        with mock.patch.dict(os.environ, cargo_environment()), tempfile.TemporaryDirectory() as temp:
            made = []
            for folder in ("a", "a folder with a longer name"):
                ws = Path(temp).resolve() / folder / "ws"
                workspace(ws)
                manifest = ws / "facade-pkg/Cargo.toml"
                manifest.write_text(manifest.read_text(encoding="utf-8").partition("[dependencies]")[0], encoding="utf-8")
                (ws / "facade-pkg/src").unlink()
                (ws / "facade-pkg/src").mkdir()
                (ws / "facade-pkg/src/lib.rs").touch()
                out = ws.parent / "out/libantt_facade.dylib"
                build.compile_facade(ws, ws.parent / "target", out)
                made.append(out.read_bytes())
            self.assertFalse(os.fsencode(temp) in made[0], "the library names its folder")
            self.assertTrue(made[0] == made[1], "two folders gave two libraries: compare `otool -l` and `strings -a` of them")


if __name__ == "__main__":
    unittest.main()
