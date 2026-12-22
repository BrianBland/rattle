// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! Amazon Bedrock, the Converse API: one message to a model and its answer in text.

use crate::{decode, object, string, Aws, Call, Error};
use json::Value;
use object_store::sigv4::Date;

/// Sends `prompt` to the model and gives the text of its answer. `model` is a model id or the id of an
/// inference profile, such as `eu.amazon.nova-micro-v1:0`; an ARN is not taken.
pub fn converse(aws: &Aws, model: &str, prompt: &str, max_tokens: u32, date: &Date) -> Result<String, Error> {
    let plain = |b: u8| b.is_ascii_alphanumeric() || b"-_.:".contains(&b);
    if model.is_empty() || model.len() > 256 || model.starts_with('.') || !model.bytes().all(plain) {
        return Err(Error::BadInput("not the id of a model"));
    }
    if prompt.is_empty() || max_tokens == 0 {
        return Err(Error::BadInput("a prompt and at least one token"));
    }
    let message = object(vec![
        ("role", string("user")),
        ("content", Value::Array(vec![object(vec![("text", string(prompt))])])),
    ]);
    let body = json::encode(&object(vec![
        ("messages", Value::Array(vec![message])),
        ("inferenceConfig", object(vec![("maxTokens", Value::Number(f64::from(max_tokens)))])),
    ]));

    // The id is one segment of the path, so its ':' is escaped. Every service but S3 signs the escaped path
    // escaped once more.
    let path = format!("/model/{}/converse", model.replace(':', "%3A"));
    let signed_path = path.replace('%', "%25");
    let answer = aws.post(
        Call {
            host: "bedrock-runtime",
            service: "bedrock",
            path: &path,
            signed_path: &signed_path,
            headers: &[("content-type", "application/json")],
            body: body.as_bytes(),
        },
        date,
    )?;
    let answer = decode(&answer)?;
    let content = answer.get("output").and_then(|it| it.get("message")).and_then(|it| it.get("content"));
    let Some(Value::Array(parts)) = content else {
        return Err(Error::Answer("output.message.content"));
    };
    Ok(parts.iter().filter_map(|part| part.get("text").and_then(Value::as_str)).collect())
}
