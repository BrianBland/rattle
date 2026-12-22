# google-live

One check of each client of `google` against a real project: it writes, reads back, removes, and says so in one line per step.

```sh
STACK_OUT=out ./test.sh google-live
export GOOGLE_CLOUD_PROJECT=my-project
export GOOGLE_ACCESS_TOKEN="$(gcloud auth print-access-token)"
export GOOGLE_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt
out/google_live firestore notes
out/google_live bigquery rattle_live
```

| Check | What it needs | What it does |
|---|---|---|
| `firestore COLLECTION` | the Firestore database `(default)`, in Native mode | puts a document, reads it, deletes it, finds it gone |
| `bigquery DATASET` | the BigQuery API; a dataset name that is not taken | creates the dataset, a table from a query, queries it with a parameter, drops the dataset |

Neither needs a billing account: Firestore has a free quota, and BigQuery has its sandbox. A check removes what it made also when a step fails; if the removal fails too, the document or the dataset stays.

On 2026-12-22 both passed against a real project on the free Spark plan of Firebase, with no billing account: Firestore in `eur3`, BigQuery in its sandbox, with a token from Cloud Shell.
