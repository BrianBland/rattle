// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Cloud Storage: get, put, head and delete an object over its JSON API.
//!
//! An object goes and comes as a whole, up to `Options::max_body` bytes. The CRC32C of the data goes along with a
//! write and comes back with a read, and data that does not match it is `Error::Damaged`.

use crate::checksum::{crc32c, encoded};
use crate::{decode, Error, Google};
use client::Response;
use json::Value;

const SERVICE: &str = "storage";

/// What the service says of an object.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Info {
    /// In bytes.
    pub size: u64,
    /// Another number after each write. Give it to `put_if`.
    pub generation: u64,
    pub content_type: String,
}

/// An object's data, as it is stored: if `content_encoding` says `gzip`, it is still compressed.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Object {
    pub data: Vec<u8>,
    pub content_type: String,
    pub content_encoding: String,
    /// `None` if the answer did not say.
    pub generation: Option<u64>,
}

/// The object's data, or `None` if there is no such object, or no such bucket.
pub fn get(google: &Google, bucket: &str, object: &str) -> Result<Option<Object>, Error> {
    let path = format!("{}?alt=media", path(bucket, object)?);
    // Without this field the service would unpack what is stored as gzip, and its checksum would not be of what it
    // sends.
    let Some(response) = found(google.send(SERVICE, "GET", &path, &[("Accept-Encoding", "gzip")], None))? else {
        return Ok(None);
    };
    if crc_of(&response).is_some_and(|crc| crc != encoded(crc32c(&response.body))) {
        return Err(Error::Damaged);
    }
    let field = |name: &str| response.header(name).unwrap_or("").to_string();
    Ok(Some(Object {
        content_type: field("Content-Type"),
        content_encoding: field("Content-Encoding"),
        generation: response.header("x-goog-generation").and_then(|g| g.parse().ok()),
        data: response.body,
    }))
}

/// Writes the object, over the one that is there.
///
/// The checksum of `data` goes along, for the service to refuse data that arrives changed. Whether it did is not
/// taken on trust: `Damaged` if the size or the checksum in its answer is not that of `data`, or if the answer has no
/// checksum. The bucket then holds what the service wrote; write the object again.
pub fn put(google: &Google, bucket: &str, object: &str, data: &[u8], content_type: &str) -> Result<Info, Error> {
    write(google, bucket, object, data, content_type, String::new())
}

/// Writes the object only if it still has this generation, or with 0 only if there is none. Otherwise `Changed`.
pub fn put_if(
    google: &Google,
    bucket: &str,
    object: &str,
    data: &[u8],
    content_type: &str,
    generation: u64,
) -> Result<Info, Error> {
    write(google, bucket, object, data, content_type, format!("&ifGenerationMatch={generation}"))
}

/// What the service says of the object, without its data, or `None` if there is none.
pub fn head(google: &Google, bucket: &str, object: &str) -> Result<Option<Info>, Error> {
    let path = path(bucket, object)?;
    found(google.send(SERVICE, "GET", &path, &[], None))?.map(|response| info(&response)).transpose()
}

/// Deletes the object. If there is none, `Service` with status 404.
pub fn delete(google: &Google, bucket: &str, object: &str) -> Result<(), Error> {
    let path = path(bucket, object)?;
    google.send(SERVICE, "DELETE", &path, &[], None).map(|_| ())
}

fn found(result: Result<Response, Error>) -> Result<Option<Response>, Error> {
    match result {
        Ok(response) => Ok(Some(response)),
        Err(Error::Service { status: 404, .. }) => Ok(None),
        Err(error) => Err(error),
    }
}

fn write(
    google: &Google,
    bucket: &str,
    object: &str,
    data: &[u8],
    content_type: &str,
    only_if: String,
) -> Result<Info, Error> {
    if data.len() > google.options.max_body {
        return Err(Error::TooLarge);
    }
    let (bucket, name) = (bucket_name(bucket)?, encoded_name(object)?);
    let path = format!("/upload/storage/v1/b/{bucket}/o?uploadType=media&name={name}{only_if}");
    let sum = encoded(crc32c(data));
    let hash = format!("crc32c={sum}");
    let headers = [("Content-Type", content_type), ("x-goog-hash", hash.as_str())];
    let response = match google.send(SERVICE, "POST", &path, &headers, Some(data)) {
        Err(Error::Service { status: 412, .. }) => return Err(Error::Changed),
        other => other?,
    };
    let written = info(&response)?;
    let same = decode(&response.body).ok().and_then(|answer| Some(answer.get("crc32c")?.as_str()? == sum));
    if same == Some(true) && written.size == data.len() as u64 { Ok(written) } else { Err(Error::Damaged) }
}

fn bucket_name(name: &str) -> Result<&str, Error> {
    let known = |b: u8| b.is_ascii_lowercase() || b.is_ascii_digit() || b"-_.".contains(&b);
    let ends = |b: Option<&u8>| b.is_some_and(u8::is_ascii_alphanumeric);
    let bytes = name.as_bytes();
    if !(3..=222).contains(&bytes.len()) || !bytes.iter().all(|b| known(*b)) || !ends(bytes.first()) || !ends(bytes.last()) {
        return Err(Error::BadInput("not the name of a bucket"));
    }
    Ok(name)
}

fn path(bucket: &str, object: &str) -> Result<String, Error> {
    Ok(format!("/storage/v1/b/{}/o/{}", bucket_name(bucket)?, encoded_name(object)?))
}

/// The name as one part of a path or a query, so that a `/`, a `..` or a `&` in it stays a part of the name.
fn encoded_name(object: &str) -> Result<String, Error> {
    if !(1..=1024).contains(&object.len()) || object == "." || object == ".." || object.contains(['\r', '\n']) {
        return Err(Error::BadInput("an object's name has 1 to 1024 bytes and no line break, and is not . or .."));
    }
    let plain = |b: u8| b.is_ascii_alphanumeric() || b"-_.~".contains(&b);
    Ok(object.bytes().map(|b| if plain(b) { char::from(b).to_string() } else { format!("%{b:02X}") }).collect())
}

/// The checksum of what is stored: `x-goog-hash: crc32c=..,md5=..`, in one field or two.
fn crc_of(response: &Response) -> Option<&str> {
    let fields = response.headers.iter().filter(|(name, _)| name.eq_ignore_ascii_case("x-goog-hash"));
    fields.flat_map(|(_, value)| value.split(',')).find_map(|part| part.trim().strip_prefix("crc32c="))
}

/// The service writes these numbers as text, since JSON's own do not carry 64 bits.
fn info(response: &Response) -> Result<Info, Error> {
    let read = || {
        let answer = decode(&response.body).ok()?;
        let number = |name: &str| answer.get(name)?.as_str()?.parse().ok();
        let content_type = answer.get("contentType").and_then(Value::as_str).unwrap_or("").to_string();
        Some(Info { size: number("size")?, generation: number("generation")?, content_type })
    };
    read().ok_or(Error::Answer("not an object"))
}
