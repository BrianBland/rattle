#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
#
# PROJECT=my-project CALLER=user:you@example.com stack/deploy/live/gcp-scheduler.sh
#
# Scheduled jobs: puts the notes image on a private Cloud Run service and lets Cloud Scheduler call it with what
# `deploy cloud-scheduler` writes. A job without a token is refused; the job with the file's token gets through.
# Needs the Artifact Registry, Cloud Run, Cloud Scheduler and IAM Credentials APIs. About 6 minutes; under 1 US
# cent at list prices, then everything is removed. See gcp.sh.
#
# The job is made with `gcloud scheduler jobs create http` from the values in the file, not from the file itself.
source "$(dirname "$0")/gcp.sh"

account push; push=$account
account run; runs_as=$account
account job; caller_of_job=$account
repository "$id"
may_write "$id" "$push"
image=$REGION-docker.pkg.dev/$PROJECT/$id/notes:live
build_push "$image" "$push"
service_down "$id"
gc run deploy "$id" --image="$image" --region="$REGION" --service-account="$runs_as" --no-allow-unauthenticated \
  --max-instances=1 --min-instances=0 --memory=256Mi --port=8080 >&2
url=$(gc run services describe "$id" --region="$REGION" --format='value(status.url)')
may_call "$id" "$caller_of_job"

# /api/logout answers 204 to a POST with no session. The date is far off: only `jobs run` starts it.
deploy cloud-scheduler "$id" "$PROJECT" "0 2 1 1 *" "$url/api/logout" "$caller_of_job" > job.json
of() { sed -n "s/^ *\"$1\": \"\\(.*\\)\",\\{0,1\\}\$/\\1/p" job.json; }
job_down() { later "gone scheduler jobs describe $1 --location=$REGION -- gc scheduler jobs delete $1 --location=$REGION --quiet"; }
# code_of JOB: runs it once and prints the code of the attempt; nothing is success.
code_of() {
  gc scheduler jobs run "$1" --location="$REGION" >&2
  for _ in $(seq 30); do
    [ -n "$(gc scheduler jobs describe "$1" --location="$REGION" --format='value(lastAttemptTime)')" ] && break
    sleep 5
  done
  sleep 10
  gc scheduler jobs describe "$1" --location="$REGION" --format='value(status.code)'
}
make_job() {
  local name=$1
  shift
  job_down "$name"
  gc scheduler jobs create http "$name" --location="$REGION" --schedule="$(of schedule)" --time-zone="$(of timeZone)" \
    --uri="$(of uri)" --http-method="$(of httpMethod)" "$@" >&2
}

# A right that was just given takes a minute or two: the refused job comes first, then the signed one until it passes.
make_job "$id-bare"
refused=$(code_of "$id-bare")
# 7 is PERMISSION_DENIED, 16 UNAUTHENTICATED; -1 would be an attempt that has not happened.
case $refused in 7 | 16) ;; *) echo "a job with no token: wanted a refusal, got code '$refused'" >&2; exit 1 ;; esac
say "ok: a job with no token is refused (code $refused)"
make_job "$id" --oidc-service-account-email="$(of serviceAccountEmail)" --oidc-token-audience="$(of audience)"
passes() { [ -z "$(code_of "$id")" ]; }
retry passes
say "ok: the job with the file's token is let in"
