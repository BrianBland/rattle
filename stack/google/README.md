# google

Clients for Google Cloud APIs, over the HTTPS client of this stack: Cloud Firestore, BigQuery and Cloud Storage. Firestore and BigQuery can be tried without a billing account; Cloud Storage takes one.

```rust
use google::{bigquery, firestore, Google};

let google = Google::new("my-project", &token, client::Options { tls: Some(roots), ..Default::default() })?;

let note = vec![("text".to_string(), firestore::Field::String("hello".to_string()))];
firestore::put(&google, "notes", "n1", &note)?;
let found = firestore::get(&google, "notes", "n1")?; // Some(fields), or None
firestore::delete(&google, "notes", "n1")?;

let who = [("who", bigquery::Parameter::String("ada".to_string()))];
let rows = bigquery::query(&google, "SELECT @who AS name", &who, 100_000_000)?;
```

## Tokens

Every request carries an OAuth access token.

| Where the program runs | How |
|---|---|
| On Google Cloud | `Google::with_tokens(project, Arc::new(Tokens::of_this_machine()), options)`: the metadata server of the machine gives the token of its service account, and a new one is fetched before it ends |
| Elsewhere | `Google::new(project, token, options)` with a token from `gcloud auth print-access-token`. It lasts about an hour and is not renewed |
| With another source of tokens | `Tokens::new` takes a function that returns a token and how long it lasts |

A token is used until it has four minutes left. If renewing it then fails, the old one is used until it ends, and the source is asked again after five seconds. If a service refuses one before that, the request goes out once more with a new one. Threads that need a new token at the same time wait for one renewal. A token is never printed: `Debug` leaves it out and no error holds it, or the body of an answer.

**The key file of a service account can't be used.** It takes signing with RSA (`RS256`), and the `crypto` crate of this stack only verifies RSA signatures.

## Cloud Storage

```rust
use google::storage;

let written = storage::put(&google, "my-bucket", "reports/may.csv", &data, "text/csv")?;
let object = storage::get(&google, "my-bucket", "reports/may.csv")?; // Some(object), or None
// Changed, if somebody else wrote it in the meantime
storage::put_if(&google, "my-bucket", "reports/may.csv", &newer, "text/csv", written.generation)?;
```

| Rule | How |
|---|---|
| Cut or changed data is an error | Upload: the CRC32C goes along in the metadata of a multipart upload, the service refuses data that does not match it (`Service` with status 400), and the one in the answer and the size have to be those of what was sent. Download: the CRC32C that comes along has to be that of the data; without one the data is taken as it is |
| A name reaches one object | It is encoded as a single part of the path, so a `/`, `..`, `?` or `&` in it stays a part of the name |
| No lost write | `put_if` names the generation that it replaces, or 0 for "only if there is none" |
| Memory has a limit | No object over `Options::max_body` (10 MiB by default), to read or to write |

An object that is stored compressed comes as it is stored. A request is not tried again, but for a refused token. After `Client` and `Answer` errors a write may have been done or not: `put` can be repeated; for `put_if`, look at the object first.

The requests and the answers are tested against a scripted server on the same machine. On 2026-12-25 `google_live storage` passed against a real bucket, with a short-lived token of a service account that had rights on that bucket only: `put_if`, `head`, `get`, a refused second write and `delete`, and an upload with a wrong checksum was answered with 400. A checksum in the `x-goog-hash` header of a simple upload was not held to the data when it was tried the same day, which is why uploads are multipart. The metadata server has not been tried for real.

## What is not here

| API | Not done |
|---|---|
| Firestore | other databases than `(default)`, queries, transactions, listing, updating some fields only, fields of other types than string, integer and boolean (reading one is an error), IDs that need escaping in a path |
| Cloud Storage | listing objects, buckets, links that let others read an object, uploads in pieces |
| BigQuery | loading and streaming data, jobs other than one statement, nested and repeated values (reading one is an error), parameters of other types than `STRING`, `INT64` and `BOOL` |

At most 10,000 rows are read, and a statement may take 60 requests, each of which waits up to 10 seconds for its job.
