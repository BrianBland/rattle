# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""An aspect that builds only a crate's contracts step, whose terms the clause checker reads.

bazel build --aspects=//reference/clauses:contracts.bzl%contracts --output_groups=contracts //library/core:core
"""

load("//bazel:proofs.bzl", "ProofInfo")

def _contracts_impl(target, _ctx):
    if ProofInfo not in target:
        return []
    return [OutputGroupInfo(contracts = depset([target[ProofInfo].contracts, target[ProofInfo].passed_on]))]

contracts = aspect(implementation = _contracts_impl)
