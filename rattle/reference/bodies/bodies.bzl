# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""An aspect that builds a crate's theorem, and keeps antt's cache of it, which has the crate's MIR as terms.

bazel build --aspects=//reference/bodies:bodies.bzl%bodies --output_groups=bodies //library/core:core
"""

def _bodies_impl(target, _ctx):
    kept = [action.outputs for action in target.actions if action.mnemonic == "RattleTheorem"]
    return [OutputGroupInfo(bodies = depset(transitive = kept))]

bodies = aspect(implementation = _bodies_impl)
