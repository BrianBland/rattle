// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

use super::*;
use std::io::{Read, Write};
use std::net::TcpListener;
use std::thread::JoinHandle;

const DATE: Date = Date { year: 2026, month: 12, day: 22, hour: 12, minute: 30, second: 5 };

fn credentials() -> Credentials {
    Credentials::new("AKIDEXAMPLE", "SECRETEXAMPLE").with_session_token("TOKENEXAMPLE")
}

fn aws() -> Aws {
    Aws::new("eu-north-1", credentials(), Options::default()).unwrap()
}

/// A server that reads one request and answers it. It gives the port and, once asked, the request.
fn server(status: &str, extra: &str, body: &str) -> (u16, JoinHandle<String>) {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let port = listener.local_addr().unwrap().port();
    let answer = format!("HTTP/1.1 {status}\r\n{extra}Content-Length: {}\r\n\r\n{body}", body.len());
    let handle = std::thread::spawn(move || {
        let (mut stream, _) = listener.accept().unwrap();
        let (mut request, mut byte) = (Vec::new(), [0u8; 1]);
        while !request.ends_with(b"\r\n\r\n") && stream.read_exact(&mut byte).is_ok() {
            request.push(byte[0]);
        }
        let head = String::from_utf8_lossy(&request).to_lowercase();
        let length = head.split("content-length:").nth(1).and_then(|it| it.split("\r\n").next());
        let length = length.and_then(|it| it.trim().parse().ok()).unwrap_or(0);
        let mut rest = vec![0u8; length];
        stream.read_exact(&mut rest).unwrap();
        request.extend_from_slice(&rest);
        stream.write_all(answer.as_bytes()).unwrap();
        String::from_utf8(request).unwrap()
    });
    (port, handle)
}

/// Runs one call against a server that answers `body`, and gives the call's result and the request.
fn exchange<T>(body: &str, call: impl FnOnce(&Aws) -> T) -> (T, String) {
    let (port, handle) = server("200 OK", "", body);
    let result = call(&aws().loopback(port));
    (result, handle.join().unwrap())
}

fn header<'r>(request: &'r str, name: &str) -> &'r str {
    let prefix = format!("{name}:");
    let line = request.lines().find(|line| line.to_lowercase().starts_with(&prefix));
    line.unwrap_or_else(|| panic!("no {name} in {request}"))[prefix.len()..].trim()
}

fn body_of(request: &str) -> &str {
    request.split_once("\r\n\r\n").unwrap().1
}

/// The `Authorization` that the request has to carry, made again from what was sent.
fn expected_authorization(request: &str, path: &str, service: &str, names: &[&str]) -> String {
    let headers: Vec<Header> = names.iter().map(|name| Header::new(name, header(request, name))).collect();
    let body = body_of(request).as_bytes();
    let host = header(request, "host");
    sigv4::sign(&credentials(), "POST", path, "", &headers, body, &DATE, "eu-north-1", service, host).authorization
}

#[test]
fn a_region_that_is_not_a_host_label_is_refused() {
    for region in ["", "eu-north-1.example.com", "eu north", "EU", "a/b", "x@y"] {
        let refused = Aws::new(region, credentials(), Options::default());
        assert!(matches!(refused, Err(Error::BadInput(_))), "{region:?}");
    }
}

#[test]
fn neither_key_nor_token_is_printed() {
    let text = format!("{:?}", aws());
    assert!(!text.contains("SECRETEXAMPLE") && !text.contains("TOKENEXAMPLE") && !text.contains("AKID"), "{text}");
}

#[test]
fn without_roots_nothing_is_sent_to_aws() {
    let refused = sqs::queue_url(&aws(), "jobs", &DATE);
    assert!(matches!(refused, Err(Error::Client(client::Error::BadUrl(_)))), "{refused:?}");
}

#[test]
fn a_message_is_sent_signed_with_the_session_token() {
    let queue = "https://sqs.eu-north-1.amazonaws.com/123456789012/jobs";
    let (id, request) = exchange(r#"{"MessageId":"m-1"}"#, |aws| sqs::send(aws, queue, "hello", &DATE));
    assert_eq!(id.unwrap(), "m-1");
    assert!(request.starts_with("POST / HTTP/1.1\r\n"), "{request}");
    assert_eq!(header(&request, "x-amz-target"), "AmazonSQS.SendMessage");
    assert_eq!(header(&request, "content-type"), "application/x-amz-json-1.0");
    assert_eq!(header(&request, "x-amz-security-token"), "TOKENEXAMPLE");
    assert_eq!(body_of(&request), format!(r#"{{"QueueUrl":"{queue}","MessageBody":"hello"}}"#));
    let signed = expected_authorization(&request, "/", "sqs", &["content-type", "x-amz-target"]);
    assert_eq!(header(&request, "authorization"), signed);
}

#[test]
fn received_messages_are_read_and_an_empty_queue_gives_none() {
    let queue = "https://sqs.eu-north-1.amazonaws.com/123456789012/jobs";
    let answer = r#"{"Messages":[{"MessageId":"m","ReceiptHandle":"r","Body":"b","MD5OfBody":"x"}]}"#;
    let (messages, request) = exchange(answer, |aws| sqs::receive(aws, queue, 3, 1, &DATE));
    let one = sqs::Message { id: "m".into(), receipt: "r".into(), body: "b".into() };
    assert_eq!(messages.unwrap(), [one]);
    assert!(body_of(&request).contains(r#""MaxNumberOfMessages":3"#), "{request}");
    let (none, _) = exchange("{}", |aws| sqs::receive(aws, queue, 1, 0, &DATE));
    assert_eq!(none.unwrap(), []);
}

#[test]
fn a_delete_that_answers_with_no_body_is_done() {
    let queue = "https://sqs.eu-north-1.amazonaws.com/123456789012/jobs";
    let (done, request) = exchange("", |aws| sqs::delete(aws, queue, "r", &DATE));
    done.unwrap();
    assert_eq!(header(&request, "x-amz-target"), "AmazonSQS.DeleteMessage");
}

#[test]
fn a_queue_call_with_a_bad_argument_sends_nothing() {
    // There is no server: a request that went out would fail as `Client`, not as `BadInput`.
    let aws = aws().loopback(9);
    let queue = "https://sqs.eu-north-1.amazonaws.com/123456789012/jobs";
    assert!(matches!(sqs::send(&aws, "http://elsewhere/q", "x", &DATE), Err(Error::BadInput(_))));
    assert!(matches!(sqs::send(&aws, queue, "", &DATE), Err(Error::BadInput(_))));
    assert!(matches!(sqs::receive(&aws, queue, 11, 0, &DATE), Err(Error::BadInput(_))));
    assert!(matches!(sqs::receive(&aws, queue, 1, 21, &DATE), Err(Error::BadInput(_))));
    assert!(matches!(sqs::queue_url(&aws, "a/b", &DATE), Err(Error::BadInput(_))));
}

#[test]
fn an_item_is_written_with_its_types_and_read_back() {
    let item: dynamodb::Item = vec![
        ("id".into(), dynamodb::Attribute::S("a".into())),
        ("count".into(), dynamodb::Attribute::N("12345678901234567890".into())),
        ("done".into(), dynamodb::Attribute::Bool(true)),
    ];
    let wire = r#"{"id":{"S":"a"},"count":{"N":"12345678901234567890"},"done":{"BOOL":true}}"#;
    let (put, request) = exchange("{}", |aws| dynamodb::put(aws, "notes", &item, &DATE));
    put.unwrap();
    assert_eq!(header(&request, "x-amz-target"), "DynamoDB_20120810.PutItem");
    assert_eq!(body_of(&request), format!(r#"{{"TableName":"notes","Item":{wire}}}"#));
    let answer = format!(r#"{{"Item":{wire}}}"#);
    let (read, request) = exchange(&answer, |aws| dynamodb::get(aws, "notes", &item[..1].to_vec(), &DATE));
    assert_eq!(read.unwrap(), Some(item.clone()));
    assert!(body_of(&request).contains(r#""ConsistentRead":true"#), "{request}");
    let (absent, _) = exchange("{}", |aws| dynamodb::get(aws, "notes", &item[..1].to_vec(), &DATE));
    assert_eq!(absent.unwrap(), None);
}

#[test]
fn an_item_that_dynamodb_would_refuse_is_not_sent() {
    let aws = aws().loopback(9);
    let number = |text: &str| vec![("n".to_string(), dynamodb::Attribute::N(text.into()))];
    let twice = [number("1"), number("2")].concat();
    for item in [number(""), number("1x"), twice] {
        assert!(matches!(dynamodb::put(&aws, "notes", &item, &DATE), Err(Error::BadInput(_))), "{item:?}");
    }
    assert!(matches!(dynamodb::put(&aws, "no", &number("1"), &DATE), Err(Error::BadInput(_))));
}

#[test]
fn a_statement_keeps_its_values_out_of_the_sql() {
    let sql = "select name from users where id = :id";
    let (id, request) = exchange(r#"{"Id":"s-1"}"#, |aws| {
        redshift::execute(aws, "wg", "dev", sql, &[("id", "1 or 1=1")], &DATE)
    });
    assert_eq!(id.unwrap(), "s-1");
    assert_eq!(header(&request, "x-amz-target"), "RedshiftData.ExecuteStatement");
    assert!(body_of(&request).contains(r#""Parameters":[{"name":"id","value":"1 or 1=1"}]"#), "{request}");
    assert!(body_of(&request).contains(sql), "{request}");
}

#[test]
fn the_status_and_the_rows_of_a_statement_are_read() {
    let (status, _) = exchange(r#"{"Status":"STARTED"}"#, |aws| redshift::status(aws, "s", &DATE));
    assert_eq!(status.unwrap(), redshift::Status::Running);
    let done = r#"{"Status":"FINISHED","HasResultSet":true}"#;
    let (status, _) = exchange(done, |aws| redshift::status(aws, "s", &DATE));
    assert_eq!(status.unwrap(), redshift::Status::Finished { has_rows: true });
    let answer = r#"{"Records":[[{"stringValue":"a"},{"longValue":42},{"isNull":true},{"booleanValue":false}]]}"#;
    let (rows, _) = exchange(answer, |aws| redshift::rows(aws, "s", &DATE));
    let row = vec![Some("a".to_string()), Some("42".to_string()), None, Some("false".to_string())];
    assert_eq!(rows.unwrap(), [row]);
    let large = r#"{"Records":[[{"longValue":9007199254740993}]]}"#;
    let (rows, _) = exchange(large, |aws| redshift::rows(aws, "s", &DATE));
    assert!(matches!(rows, Err(Error::Answer(_))), "{rows:?}");
}

#[test]
fn the_path_of_a_model_is_escaped_once_and_signed_escaped_twice() {
    let answer = r#"{"output":{"message":{"role":"assistant","content":[{"text":"Bon"},{"text":"jour"}]}}}"#;
    let (text, request) = exchange(answer, |aws| bedrock::converse(aws, "eu.amazon.nova-micro-v1:0", "Hi", 16, &DATE));
    assert_eq!(text.unwrap(), "Bonjour");
    assert!(request.starts_with("POST /model/eu.amazon.nova-micro-v1%3A0/converse HTTP/1.1\r\n"), "{request}");
    let signed_path = "/model/eu.amazon.nova-micro-v1%253A0/converse";
    let signed = expected_authorization(&request, signed_path, "bedrock", &["content-type"]);
    assert_eq!(header(&request, "authorization"), signed);
    let aws = aws().loopback(9);
    for model in ["", "a/b", "..", "arn:aws:bedrock:::x/y"] {
        assert!(matches!(bedrock::converse(&aws, model, "x", 1, &DATE), Err(Error::BadInput(_))), "{model:?}");
    }
}

#[test]
fn an_error_of_a_service_keeps_its_name_and_not_its_message() {
    let body = r#"{"__type":"com.amazonaws.sqs#QueueDoesNotExist","message":"no queue SECRETEXAMPLE"}"#;
    let (port, handle) = server("400 Bad Request", "", body);
    let failed = sqs::queue_url(&aws().loopback(port), "jobs", &DATE).unwrap_err();
    handle.join().unwrap();
    assert_eq!(failed, Error::Service { status: 400, code: "QueueDoesNotExist".into() });
    assert!(!format!("{failed} {failed:?}").contains("SECRET"));

    let typed = "x-amzn-errortype: AccessDeniedException:http://internal.amazon.com/\r\n";
    let (port, handle) = server("403 Forbidden", typed, "");
    let failed = sqs::queue_url(&aws().loopback(port), "jobs", &DATE).unwrap_err();
    handle.join().unwrap();
    assert_eq!(failed, Error::Service { status: 403, code: "AccessDeniedException".into() });
}
