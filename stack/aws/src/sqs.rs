// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! Amazon SQS, its JSON protocol: send, receive and delete a message of a queue.

use crate::{object, string, text_of, Api, Aws, Error};
use json::Value;
use object_store::sigv4::Date;

const API: Api = Api { host: "sqs", signing: "sqs", target: "AmazonSQS", content_type: "application/x-amz-json-1.0" };

/// The largest message that SQS takes.
pub const MAX_MESSAGE: usize = 256 * 1024;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Message {
    pub id: String,
    /// What [`delete`] takes. It is good until the message is visible again.
    pub receipt: String,
    pub body: String,
}

fn check_queue(queue_url: &str) -> Result<(), Error> {
    let bad = |b: u8| b.is_ascii_control() || b.is_ascii_whitespace();
    if !queue_url.starts_with("https://") || queue_url.len() > 512 || queue_url.bytes().any(bad) {
        return Err(Error::BadInput("not the URL of a queue"));
    }
    Ok(())
}

/// The URL of the queue `name` of this account, which the other calls take.
pub fn queue_url(aws: &Aws, name: &str, date: &Date) -> Result<String, Error> {
    let plain = |b: u8| b.is_ascii_alphanumeric() || b == b'-' || b == b'_' || b == b'.';
    if name.is_empty() || name.len() > 80 || !name.bytes().all(plain) {
        return Err(Error::BadInput("not the name of a queue"));
    }
    let answer = aws.json(&API, "GetQueueUrl", object(vec![("QueueName", string(name))]), date)?;
    Ok(text_of(&answer, "QueueUrl")?.to_string())
}

/// Sends `body` and gives the id of the message.
pub fn send(aws: &Aws, queue_url: &str, body: &str, date: &Date) -> Result<String, Error> {
    check_queue(queue_url)?;
    if body.is_empty() || body.len() > MAX_MESSAGE {
        return Err(Error::BadInput("a message has 1 to 262144 bytes"));
    }
    let request = object(vec![("QueueUrl", string(queue_url)), ("MessageBody", string(body))]);
    let answer = aws.json(&API, "SendMessage", request, date)?;
    Ok(text_of(&answer, "MessageId")?.to_string())
}

/// Takes up to `max` messages, waiting up to `wait` seconds for the first. The wait has to be shorter than
/// the timeout of the client.
pub fn receive(aws: &Aws, queue_url: &str, max: u32, wait: u32, date: &Date) -> Result<Vec<Message>, Error> {
    check_queue(queue_url)?;
    if !(1..=10).contains(&max) || wait > 20 {
        return Err(Error::BadInput("1 to 10 messages and a wait of 20 seconds at most"));
    }
    let request = object(vec![
        ("QueueUrl", string(queue_url)),
        ("MaxNumberOfMessages", Value::Number(f64::from(max))),
        ("WaitTimeSeconds", Value::Number(f64::from(wait))),
    ]);
    let answer = aws.json(&API, "ReceiveMessage", request, date)?;
    let list = match answer.get("Messages") {
        None => return Ok(Vec::new()),
        Some(Value::Array(list)) => list,
        Some(_) => return Err(Error::Answer("Messages")),
    };
    list.iter()
        .map(|message| {
            Ok(Message {
                id: text_of(message, "MessageId")?.to_string(),
                receipt: text_of(message, "ReceiptHandle")?.to_string(),
                body: text_of(message, "Body")?.to_string(),
            })
        })
        .collect()
}

/// Deletes a message that was received, so that it isn't delivered again.
pub fn delete(aws: &Aws, queue_url: &str, receipt: &str, date: &Date) -> Result<(), Error> {
    check_queue(queue_url)?;
    if receipt.is_empty() {
        return Err(Error::BadInput("no receipt handle"));
    }
    let request = object(vec![("QueueUrl", string(queue_url)), ("ReceiptHandle", string(receipt))]);
    aws.json(&API, "DeleteMessage", request, date).map(|_| ())
}
