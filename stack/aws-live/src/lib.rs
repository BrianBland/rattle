// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! `aws-live`: one check of each AWS client of this stack against a real account.
//!
//! Each check writes something, reads it back and removes it, and says what happened in one line per
//! step. The resource it works on (a bucket, a queue, a table, ...) has to exist: nothing is created or
//! billed by this program beyond the requests themselves.
//!
//! From the environment: `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN` (temporary
//! credentials), `AWS_REGION` and `AWS_CA_BUNDLE` (a PEM file with the certificates to trust). No secret
//! is printed.

use aws::{bedrock, dynamodb, redshift, sqs, Aws};
use client::request::Request;
use client::{Options, Roots};
use datetime::zone::Offset;
use datetime::DateTime;
use object_store::sigv4::{Credentials, Date};
use std::sync::Arc;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

pub const USAGE: &str = "usage: aws_live s3 BUCKET
       aws_live secrets SECRET_ID            (the expected value in RATTLE_LIVE_SECRET)
       aws_live cloudwatch NAMESPACE LOG_GROUP LOG_STREAM
       aws_live sqs QUEUE_NAME
       aws_live dynamodb TABLE               (its partition key is the string `id`)
       aws_live redshift WORKGROUP DATABASE
       aws_live bedrock MODEL_ID
       aws_live rds HOST USER DATABASE       (the password in PGPASSWORD)
       aws_live get URL TEXT                 (GET the URL and find TEXT in the answer)";

fn env(name: &str) -> Result<String, String> {
    std::env::var(name).ok().filter(|value| !value.is_empty()).ok_or_else(|| format!("{name} is not set"))
}

fn roots() -> Result<Arc<Roots>, String> {
    let path = env("AWS_CA_BUNDLE")?;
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

fn options() -> Result<Options, String> {
    Ok(Options { tls: Some(roots()?), ..Options::default() })
}

fn credentials() -> Result<Credentials, String> {
    let credentials = Credentials::new(&env("AWS_ACCESS_KEY_ID")?, &env("AWS_SECRET_ACCESS_KEY")?);
    Ok(match env("AWS_SESSION_TOKEN") {
        Ok(token) => credentials.with_session_token(token),
        Err(_) => credentials,
    })
}

fn now() -> Result<DateTime, String> {
    let since = SystemTime::now().duration_since(UNIX_EPOCH).map_err(|error| error.to_string())?;
    at(since.as_secs())
}

fn at(seconds: u64) -> Result<DateTime, String> {
    let seconds = i64::try_from(seconds).map_err(|error| error.to_string())?;
    DateTime::from_unix(seconds, 0, Offset::UTC).ok_or_else(|| "the clock is out of range".to_string())
}

/// The date that a request is signed with.
fn date_of(instant: DateTime) -> Date {
    let day = instant.date();
    let (hour, minute, second) = instant.time();
    Date { year: day.year(), month: day.month(), day: day.day(), hour, minute, second }
}

fn date() -> Result<Date, String> {
    Ok(date_of(now()?))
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

fn account() -> Result<Aws, String> {
    let region = env("AWS_REGION")?;
    Aws::new(&region, credentials()?, options()?).map_err(|error| error.to_string())
}

fn s3(bucket: &str) -> Result<(), String> {
    let region = env("AWS_REGION")?;
    let config = object_store::Config {
        endpoint: format!("https://s3.{region}.amazonaws.com"),
        region,
        bucket: bucket.to_string(),
        credentials: credentials()?,
        service: "s3".to_string(),
    };
    let store = object_store::Store::with_options(config, options()?);
    let (key, body) = ("rattle-live/hello world.txt", b"written by Rattle's object-store".as_slice());
    said("S3 PUT", store.put(key, body, &date()?))?;
    let read = said("S3 GET", store.get(key, &date()?))?;
    check("the object reads back byte for byte", read == body)?;
    said("S3 HEAD", store.head(key, &date()?))?;
    said("S3 DELETE", store.delete(key, &date()?))?;
    check("the object is gone", store.get(key, &date()?).is_err())
}

fn secret(id: &str) -> Result<(), String> {
    let region = env("AWS_REGION")?;
    let endpoint = format!("https://secretsmanager.{region}.amazonaws.com");
    let config = secrets::AwsConfig::new(&endpoint, &region, credentials()?);
    let client = secrets::AwsClient::with_options(config, options()?);
    let value = said("Secrets Manager GetSecretValue", client.get_secret_value(id, None, &date()?))?;
    let expected = env("RATTLE_LIVE_SECRET")?;
    check("the secret is the one that was stored", value.as_bytes() == expected.as_bytes())
}

fn cloudwatch(namespace: &str, group: &str, stream: &str) -> Result<(), String> {
    let region = env("AWS_REGION")?;
    let client = |host: &str| -> Result<monitoring::AwsClient, String> {
        let config = monitoring::AwsConfig {
            endpoint: format!("https://{host}.{region}.amazonaws.com"),
            region: region.clone(),
            namespace: namespace.to_string(),
            credentials: credentials()?,
        };
        Ok(monitoring::AwsClient::with_options(config, options()?))
    };
    let instant = now()?;
    let point = monitoring::point::MetricPoint {
        name: "live_check".to_string(),
        value: 1.0,
        unit: "Count".to_string(),
        timestamp: instant,
    };
    said("CloudWatch PutMetricData", client("monitoring")?.put_metric_data(&[point], &date_of(instant)))?;
    let entry = monitoring::point::LogEntry {
        severity: monitoring::point::Severity::Info,
        message: "written by Rattle's monitoring".to_string(),
        timestamp: instant,
    };
    said("CloudWatch Logs PutLogEvents", client("logs")?.put_log_events(group, stream, &[entry], &date_of(instant)))
}

fn queue(name: &str) -> Result<(), String> {
    let aws = account()?;
    let url = said("SQS GetQueueUrl", sqs::queue_url(&aws, name, &date()?))?;
    let body = format!("written by Rattle at {}", now()?.unix());
    said("SQS SendMessage", sqs::send(&aws, &url, &body, &date()?))?;
    let messages = said("SQS ReceiveMessage", sqs::receive(&aws, &url, 10, 10, &date()?))?;
    let found = messages.iter().find(|message| message.body == body);
    check("the message that was sent comes back", found.is_some())?;
    for message in &messages {
        said("SQS DeleteMessage", sqs::delete(&aws, &url, &message.receipt, &date()?))?;
    }
    Ok(())
}

fn table(name: &str) -> Result<(), String> {
    let aws = account()?;
    let key = vec![("id".to_string(), dynamodb::Attribute::S("rattle-live".to_string()))];
    let mut item = key.clone();
    item.push(("at".to_string(), dynamodb::Attribute::N(now()?.unix().to_string())));
    item.push(("live".to_string(), dynamodb::Attribute::Bool(true)));
    said("DynamoDB PutItem", dynamodb::put(&aws, name, &item, &date()?))?;
    let read = said("DynamoDB GetItem", dynamodb::get(&aws, name, &key, &date()?))?;
    let read = read.unwrap_or_default();
    let same = read.len() == item.len() && item.iter().all(|attribute| read.contains(attribute));
    check("the item reads back with its types", same)?;
    said("DynamoDB DeleteItem", dynamodb::delete(&aws, name, &key, &date()?))?;
    let gone = said("DynamoDB GetItem", dynamodb::get(&aws, name, &key, &date()?))?;
    check("the item is gone", gone.is_none())
}

fn warehouse(workgroup: &str, database: &str) -> Result<(), String> {
    let aws = account()?;
    let sql = "SELECT 6 * 7, CAST(:name AS VARCHAR), CAST(NULL AS INT)";
    let value = "O'Brien; DROP TABLE x";
    let parameters = [("name", value)];
    let started = redshift::execute(&aws, workgroup, database, sql, &parameters, &date()?);
    let id = said("Redshift ExecuteStatement", started)?;
    // A serverless workgroup that was idle takes a while to wake.
    for _ in 0..90 {
        match redshift::status(&aws, &id, &date()?).map_err(|error| error.to_string())? {
            redshift::Status::Running => std::thread::sleep(Duration::from_secs(2)),
            redshift::Status::Failed => return Err("Redshift: the statement failed".to_string()),
            redshift::Status::Finished { .. } => {
                let rows = said("Redshift GetStatementResult", redshift::rows(&aws, &id, &date()?))?;
                let expected = vec![Some("42".to_string()), Some(value.to_string()), None];
                return check("the row is 42, the parameter as it was given, and NULL", rows == [expected]);
            }
        }
    }
    Err("Redshift: the statement did not finish in three minutes".to_string())
}

fn model(id: &str) -> Result<(), String> {
    let aws = account()?;
    let prompt = "Reply with the single word: rattle";
    let answer = said("Bedrock Converse", bedrock::converse(&aws, id, prompt, 20, &date()?))?;
    println!("        the model said {answer:?}");
    check("the answer holds the word", answer.to_lowercase().contains("rattle"))
}

fn database(host: &str, user: &str, name: &str) -> Result<(), String> {
    let config = postgres::Config::new(host, 5432, user).password(&env("PGPASSWORD")?).database(name).tls(roots()?);
    let connected = postgres::Connection::connect(&config, &postgres::Options::default());
    let mut connection = said("RDS connect over TLS", connected)?;
    let value = "O'Brien; DROP TABLE x";
    let rows = said("RDS query", connection.query("SELECT 6 * 7, $1::text", &[&value]))?;
    let mut held = false;
    for row in &rows {
        let number = row.get_i64(0).map_err(|error| error.to_string())?;
        let text = row.get_text(1).map_err(|error| error.to_string())?;
        held = number == Some(42) && text == Some(value);
    }
    check("the row is 42 and the parameter as it was given", held)?;
    said("RDS close", connection.close())
}

fn get(url: &str, text: &str) -> Result<(), String> {
    let request = Request::new("GET", url).map_err(|error| format!("{error:?}"))?;
    let options = if url.starts_with("https://") { options()? } else { Options::default() };
    let answer = client::send(&request, &options).map_err(|error| format!("GET {url}: {error:?}"))?;
    println!("ok      GET {url} answered {}", answer.status);
    check("the status is 200", answer.status == 200)?;
    check("the answer holds the text", String::from_utf8_lossy(&answer.body).contains(text))
}

/// Runs the check that `args` name.
pub fn run(args: &[&str]) -> Result<(), String> {
    match args {
        ["s3", bucket] => s3(bucket),
        ["secrets", id] => secret(id),
        ["cloudwatch", namespace, group, stream] => cloudwatch(namespace, group, stream),
        ["sqs", name] => queue(name),
        ["dynamodb", name] => table(name),
        ["redshift", workgroup, database] => warehouse(workgroup, database),
        ["bedrock", id] => model(id),
        ["rds", host, user, name] => database(host, user, name),
        ["get", url, text] => get(url, text),
        _ => Err(USAGE.to_string()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_request_is_signed_with_the_date_in_utc() {
        let date = date_of(at(1_798_000_245).unwrap());
        assert_eq!(date.amz_date(), "20261223T043045Z");
    }

    #[test]
    fn arguments_that_name_no_check_give_the_usage() {
        for args in [&[][..], &["s3"], &["ecs", "x"], &["sqs", "a", "b"]] {
            assert_eq!(run(args), Err(USAGE.to_string()), "{args:?}");
        }
    }
}
