#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
#
# PROJECT=my-project CALLER=user:you@example.com stack/deploy/live/gcp-registry.sh
#
# Artifact Registry: makes a repository, pushes the notes image as a service account that may write to this
# repository alone, and finds it there by its digest. Needs the Artifact Registry and IAM Credentials APIs.
# About 3 minutes; under 1 US cent at list prices, then everything is removed. See gcp.sh.
source "$(dirname "$0")/gcp.sh"

account push; push=$account
repository "$id"
may_write "$id" "$push"
image=$REGION-docker.pkg.dev/$PROJECT/$id/notes
build_push "$image:live" "$push"
digest=$(dk image inspect -f '{{index .RepoDigests 0}}' "$image:live")
listed=$(gc artifacts docker images list "$image" --format='value(version)')
expect "the image is in the repository" "${digest#*@}" "$(grep -F -x "${digest#*@}" <<< "$listed")"
