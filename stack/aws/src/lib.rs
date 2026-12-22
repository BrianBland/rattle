// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! `aws`: clients for the AWS APIs that have no crate of their own here: SQS, DynamoDB, the Redshift
//! Data API and Bedrock.
//!
//! Owns: [`Aws`] (a region, credentials and the options of `client`) and [`Error`]. Every call goes to
//! `https://{service}.{region}.amazonaws.com`, signed with `object_store::sigv4`. The host is made from a
//! checked region and is never taken from the caller, so a signed request and a session token can't be
//! sent anywhere else. The one other address is `http://127.0.0.1`, for tests ([`Aws::loopback`]).
//!
//! The certificates to trust are the caller's: `Options.tls`. Without them nothing is sent.

pub mod bedrock;
pub mod dynamodb;
mod error;
pub mod redshift;
pub mod sqs;

pub use error::Error;

use client::request::Request;
use client::url::Url;
use client::{Options, Response};
use json::Value;
use object_store::sigv4::{self, Credentials, Date, Header};
use std::fmt;

/// A JSON protocol of AWS: where it is, the name it signs with and the prefix of its operations.
pub(crate) struct Api {
    pub host: &'static str,
    pub signing: &'static str,
    pub target: &'static str,
    pub content_type: &'static str,
}

/// One request: the host's first label, the signing name, the path as sent and as signed.
pub(crate) struct Call<'a> {
    pub host: &'a str,
    pub service: &'a str,
    pub path: &'a str,
    pub signed_path: &'a str,
    pub headers: &'a [(&'a str, &'a str)],
    pub body: &'a [u8],
}

/// The account to talk to: a region and the credentials of one of its principals.
pub struct Aws {
    region: String,
    credentials: Credentials,
    options: Options,
    loopback: Option<u16>,
}

impl fmt::Debug for Aws {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("Aws").field("region", &self.region).field("credentials", &"[redacted]").finish()
    }
}

impl Aws {
    /// Refuses a region that is not lower-case letters, digits and hyphens: it becomes part of a host name.
    pub fn new(region: &str, credentials: Credentials, options: Options) -> Result<Aws, Error> {
        let plain = |b: u8| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-';
        if region.is_empty() || region.len() > 32 || !region.bytes().all(plain) {
            return Err(Error::BadInput("not a region"));
        }
        Ok(Aws { region: region.to_string(), credentials, options, loopback: None })
    }

    /// Sends to `http://127.0.0.1:{port}` in place of AWS, signed for the same region.
    pub fn loopback(mut self, port: u16) -> Aws {
        self.loopback = Some(port);
        self
    }

    pub fn region(&self) -> &str {
        &self.region
    }

    /// One operation of a JSON protocol: `POST /` with its name in `X-Amz-Target`.
    pub(crate) fn json(&self, api: &Api, operation: &str, body: Value, date: &Date) -> Result<Value, Error> {
        let target = format!("{}.{operation}", api.target);
        let text = json::encode(&body);
        let answer = self.post(
            Call {
                host: api.host,
                service: api.signing,
                path: "/",
                signed_path: "/",
                headers: &[("content-type", api.content_type), ("x-amz-target", &target)],
                body: text.as_bytes(),
            },
            date,
        )?;
        // Some operations, such as SQS's DeleteMessage, answer with no body.
        if answer.is_empty() {
            return Ok(Value::Object(Vec::new()));
        }
        decode(&answer)
    }

    /// Signs and sends a `POST`, and gives the body of a `2xx` answer.
    pub(crate) fn post(&self, call: Call<'_>, date: &Date) -> Result<Vec<u8>, Error> {
        if !date.is_valid() {
            return Err(Error::BadInput("not a date and a time"));
        }
        let token = self.credentials.session_token.as_deref();
        if token.is_some_and(|t| t.is_empty() || t.bytes().any(|b| b.is_ascii_control())) {
            return Err(Error::BadInput("the session token has control characters or is empty"));
        }
        let url = match self.loopback {
            Some(port) => format!("http://127.0.0.1:{port}{}", call.path),
            None => format!("https://{}.{}.amazonaws.com{}", call.host, self.region, call.path),
        };
        let authority = Url::parse(&url).map_err(|_| Error::BadInput("not a URL"))?.authority();
        let signed_headers: Vec<Header> = call.headers.iter().map(|(name, value)| Header::new(name, value)).collect();
        let signed = sigv4::sign(
            &self.credentials,
            "POST",
            call.signed_path,
            "",
            &signed_headers,
            call.body,
            date,
            &self.region,
            call.service,
            &authority,
        );

        let mut request = Request::new("POST", &url).map_err(Error::Client)?;
        let added = [
            ("x-amz-date", signed.amz_date.as_str()),
            ("x-amz-content-sha256", signed.content_sha256.as_str()),
            ("authorization", signed.authorization.as_str()),
        ];
        let session = token.map(|t| ("x-amz-security-token", t));
        for (name, value) in call.headers.iter().copied().chain(added).chain(session) {
            request = request.header(name, value).map_err(Error::Client)?;
        }
        let response = client::send(&request.body(call.body), &self.options).map_err(Error::Client)?;
        if (200..300).contains(&response.status) {
            Ok(response.body)
        } else {
            Err(Error::Service { status: response.status, code: error_code(&response) })
        }
    }
}

pub(crate) fn decode(body: &[u8]) -> Result<Value, Error> {
    let text = std::str::from_utf8(body).map_err(|_| Error::Answer("not UTF-8"))?;
    json::decode(text).map_err(|_| Error::Answer("not JSON"))
}

/// The name of the error, from `x-amzn-errortype` or `__type`. Only its letters and digits are kept, and no
/// message: a service may repeat in it what was sent.
fn error_code(response: &Response) -> String {
    let named = response.header("x-amzn-errortype").map(str::to_string).or_else(|| {
        let body = decode(&response.body).ok()?;
        body.get("__type").or_else(|| body.get("code")).and_then(Value::as_str).map(str::to_string)
    });
    let named = named.unwrap_or_default();
    let name = named.split(':').next().unwrap_or_default();
    let name = name.rsplit('#').next().unwrap_or_default();
    name.chars().filter(char::is_ascii_alphanumeric).take(64).collect()
}

/// A field of an answer that has to be there.
pub(crate) fn text_of<'v>(value: &'v Value, name: &'static str) -> Result<&'v str, Error> {
    value.get(name).and_then(Value::as_str).ok_or(Error::Answer(name))
}

/// An object from names and values.
pub(crate) fn object(fields: Vec<(&str, Value)>) -> Value {
    Value::Object(fields.into_iter().map(|(name, value)| (name.to_string(), value)).collect())
}

pub(crate) fn string(value: &str) -> Value {
    Value::String(value.to_string())
}

#[cfg(test)]
mod tests;
