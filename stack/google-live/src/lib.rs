// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! `google-live`: one check of each Google Cloud client of this stack against a real project.
//!
//! Each check writes something, reads it back and removes it, and says what happened in one line per
//! step.
//!
//! From the environment: `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CA_BUNDLE` (a PEM file with the certificates to
//! trust) and `GOOGLE_ACCESS_TOKEN`. Without a token, the metadata server of the machine is asked, as on Google
//! Cloud. The token is not printed.

use client::{Options, Roots};
use google::bigquery::{query, Parameter};
use google::firestore::{self, Field};
use google::token::Tokens;
use google::{storage, Google};
use std::sync::Arc;
use std::time::{SystemTime, UNIX_EPOCH};

pub const USAGE: &str = "usage: google_live firestore COLLECTION   (the database `(default)` has to exist)
       google_live bigquery DATASET       (a dataset that does not exist yet: it is made and dropped)
       google_live storage BUCKET         (a bucket that exists: one object is made and deleted)";

/// The bytes that a statement of the check may read.
const MOST: u64 = 100 * 1024 * 1024;

fn env(name: &str) -> Result<String, String> {
    std::env::var(name).ok().filter(|value| !value.is_empty()).ok_or_else(|| format!("{name} is not set"))
}

fn roots() -> Result<Arc<Roots>, String> {
    let path = env("GOOGLE_CA_BUNDLE")?;
    let text = std::fs::read_to_string(&path).map_err(|error| format!("{path}: {error}"))?;
    let certificates = tls::pem::certificates(&text).map_err(|error| format!("{path}: {error:?}"))?;
    let mut roots = Roots::new();
    for certificate in &certificates {
        // A bundle of a system also holds roots with algorithms that are not implemented.
        let _ = roots.add_der(certificate);
    }
    if roots.is_empty() {
        return Err(format!("{path}: no certificate that can be used"));
    }
    Ok(Arc::new(roots))
}

fn project() -> Result<Google, String> {
    let project = env("GOOGLE_CLOUD_PROJECT")?;
    let options = Options { tls: Some(roots()?), ..Options::default() };
    let google = match env("GOOGLE_ACCESS_TOKEN") {
        Ok(token) => Google::new(&project, &token, options),
        Err(_) => Google::with_tokens(&project, Arc::new(Tokens::of_this_machine()), options),
    };
    google.map_err(|error| error.to_string())
}

fn said<T, E: std::fmt::Display>(step: &str, result: Result<T, E>) -> Result<T, String> {
    match result {
        Ok(value) => {
            println!("ok      {step}");
            Ok(value)
        }
        Err(error) => Err(format!("{step}: {error}")),
    }
}

fn check(step: &str, holds: bool) -> Result<(), String> {
    let result = if holds { Ok(()) } else { Err("not as expected") };
    said(step, result)
}

/// Runs `remove` whatever became of `checks`, so that a failed step leaves nothing behind.
fn then_remove(checks: Result<(), String>, remove: impl FnOnce() -> Result<(), String>) -> Result<(), String> {
    match (checks, remove()) {
        (Ok(()), removed) => removed,
        (Err(first), Ok(())) => Err(first),
        (Err(first), Err(second)) => Err(format!("{first}; then {second}")),
    }
}

/// A text that no earlier run wrote.
fn stamp() -> Result<String, String> {
    let since = SystemTime::now().duration_since(UNIX_EPOCH).map_err(|error| error.to_string())?;
    Ok(format!("rattle-live-{}", since.as_nanos()))
}

fn check_firestore(google: &Google, collection: &str) -> Result<(), String> {
    let id = stamp()?;
    let document = vec![
        ("text".to_string(), Field::String("hello from Rattle".to_string())),
        ("count".to_string(), Field::Integer(9_007_199_254_740_993)),
        ("done".to_string(), Field::Bool(true)),
    ];
    said("put a document", firestore::put(google, collection, &id, &document))?;
    let read = said("get the document", firestore::get(google, collection, &id)).and_then(|found| {
        // Firestore answers the fields in an order of its own.
        let same = found.is_some_and(|found| {
            found.len() == document.len() && document.iter().all(|field| found.contains(field))
        });
        check("it holds what was put", same)
    });
    then_remove(read, || said("delete the document", firestore::delete(google, collection, &id)))?;
    let after = said("get it again", firestore::get(google, collection, &id))?;
    check("it is gone", after.is_none())
}

/// A dataset's name goes into the statements, so only what can't end a name is taken.
fn dataset_name(name: &str) -> Result<&str, String> {
    let plain = |b: u8| b.is_ascii_alphanumeric() || b == b'_';
    if name.is_empty() || name.len() > 128 || !name.bytes().all(plain) {
        return Err("not the name of a dataset: letters, digits and `_`".to_string());
    }
    Ok(name)
}

fn check_bigquery(google: &Google, dataset: &str) -> Result<(), String> {
    let dataset = dataset_name(dataset)?;
    let name = stamp()?;
    let run = |statement: &str, parameters: &[(&str, Parameter)]| query(google, statement, parameters, MOST);
    // Without `IF NOT EXISTS`: a dataset that is there is somebody's, and is not dropped below.
    said("create the dataset", run(&format!("CREATE SCHEMA {dataset}"), &[]))?;
    let checks = (|| {
        let create = format!("CREATE TABLE {dataset}.greetings AS SELECT '{name}' AS name, 7 AS n");
        said("create a table from a query", run(&create, &[]))?;
        let select = format!("SELECT name, n FROM {dataset}.greetings WHERE name = @name");
        let parameters = [("name", Parameter::String(name.clone()))];
        let rows = said("query it with a parameter", run(&select, &parameters))?;
        let expected = vec![vec![Some(name.clone()), Some("7".to_string())]];
        check("it answers the row", rows.columns == ["name", "n"] && rows.rows == expected)
    })();
    then_remove(checks, || {
        said("drop the dataset", run(&format!("DROP SCHEMA {dataset} CASCADE"), &[])).map(|_| ())
    })
}

fn check_storage(google: &Google, bucket: &str) -> Result<(), String> {
    let name = format!("{}.txt", stamp()?);
    let data = format!("hello from Rattle, {name}").into_bytes();
    // With generation 0 the write happens only if there is no object of this name, so nobody's is overwritten.
    let written = said("put a new object", storage::put_if(google, bucket, &name, &data, "text/plain", 0))?;
    let checks = (|| {
        let info = said("look at it", storage::head(google, bucket, &name))?;
        check("it says what was written", info.as_ref() == Some(&written))?;
        let object = said("get it", storage::get(google, bucket, &name))?;
        check("it holds what was put", object.is_some_and(|object| object.data == data))?;
        let again = storage::put_if(google, bucket, &name, &data, "text/plain", 0);
        check("a second write of a new object is refused", again == Err(google::Error::Changed))
    })();
    then_remove(checks, || said("delete the object", storage::delete(google, bucket, &name)))?;
    let after = said("look again", storage::head(google, bucket, &name))?;
    check("it is gone", after.is_none())
}

pub fn run(args: &[&str]) -> Result<(), String> {
    match args {
        ["firestore", collection] => check_firestore(&project()?, collection),
        ["bigquery", dataset] => check_bigquery(&project()?, dataset),
        ["storage", bucket] => check_storage(&project()?, bucket),
        _ => Err(USAGE.to_string()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_dataset_name_that_could_end_a_statement_is_refused() {
        for name in ["", "a b", "a;b", "a`b", "a.b", "a-b"] {
            assert!(dataset_name(name).is_err(), "{name:?}");
        }
        assert_eq!(dataset_name("rattle_live_1"), Ok("rattle_live_1"));
    }

    #[test]
    fn a_failed_check_still_removes_and_says_both_failures() {
        let mut removed = false;
        let result = then_remove(Err("check".to_string()), || {
            removed = true;
            Err("remove".to_string())
        });
        assert!(removed);
        assert_eq!(result, Err("check; then remove".to_string()));
    }

    #[test]
    fn an_unknown_check_answers_the_usage() {
        assert_eq!(run(&["spanner", "x"]), Err(USAGE.to_string()));
    }
}
