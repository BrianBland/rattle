//! Redacted secret values and strict input validation.
//!
//! Owns: `SecretValue` (whose `Debug` always prints `"[redacted]"`), size
//! limits and validation helpers that reject empty values, control characters,
//! quotes and path traversal before any network request is built.

use crate::error::Error;
use client::url::Url;
use std::fmt;
use std::net::{Ipv4Addr, Ipv6Addr};

/// Maximum length of a secret name, project, version or ID in bytes.
pub const MAX_NAME: usize = 256;

/// Maximum length of an endpoint host[:port] string in bytes.
pub const MAX_ENDPOINT: usize = 512;

/// Maximum decoded secret payload size in bytes (1 MiB).
pub const MAX_SECRET_SIZE: usize = 1024 * 1024;

/// A secret value returned by a cloud secret manager.
///
/// Its `Debug` implementation always prints `"[redacted]"` so secret bytes
/// cannot leak into logs or error reports.
#[derive(Clone, PartialEq, Eq)]
pub struct SecretValue {
    bytes: Vec<u8>,
}

impl SecretValue {
    /// Wraps raw secret bytes, enforcing `MAX_SECRET_SIZE`.
    pub fn new(bytes: Vec<u8>) -> Result<SecretValue, Error> {
        if bytes.len() > MAX_SECRET_SIZE {
            return Err(Error::TooLarge("secret payload"));
        }
        Ok(SecretValue { bytes })
    }

    /// Wraps a UTF-8 secret string, enforcing `MAX_SECRET_SIZE`.
    pub fn from_string(text: String) -> Result<SecretValue, Error> {
        Self::new(text.into_bytes())
    }

    /// Returns the raw secret bytes.
    pub fn as_bytes(&self) -> &[u8] {
        &self.bytes
    }

    /// Returns the secret as UTF-8 text, if valid UTF-8.
    pub fn as_str(&self) -> Option<&str> {
        std::str::from_utf8(&self.bytes).ok()
    }

    /// Consumes the wrapper and returns the underlying bytes.
    pub fn into_bytes(self) -> Vec<u8> {
        self.bytes
    }

    /// Length of the secret in bytes.
    pub fn len(&self) -> usize {
        self.bytes.len()
    }

    /// Whether the secret is empty.
    pub fn is_empty(&self) -> bool {
        self.bytes.is_empty()
    }
}

impl fmt::Debug for SecretValue {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("[redacted]")
    }
}

/// Validates a single URL path segment (project, secret name, version, OCID).
///
/// Refuses empty strings, oversized names, ASCII control characters, quotes,
/// whitespace, path separators, query/fragment delimiters and dot segments.
pub fn validate_segment(value: &str, label: &'static str) -> Result<(), Error> {
    if value.is_empty() {
        return Err(Error::BadInput(label));
    }
    if value.len() > MAX_NAME {
        return Err(Error::TooLarge(label));
    }
    if value == "." || value == ".." || value.contains("..") {
        return Err(Error::BadInput(label));
    }
    if value.bytes().any(|b| {
        b.is_ascii_control()
            || b == b'"'
            || b == b'\''
            || b == b'/'
            || b == b'\\'
            || b == b'?'
            || b == b'#'
            || b == b'%'
            || b.is_ascii_whitespace()
    }) {
        return Err(Error::BadInput(label));
    }
    Ok(())
}

/// Validates an AWS secret identifier (name or ARN, which may contain `/` or `:`).
///
/// Refuses empty strings, oversized IDs, control characters, quotes, `?`, `#`,
/// backslashes and `.` or `..` path segments.
pub fn validate_secret_id(value: &str, label: &'static str) -> Result<(), Error> {
    if value.is_empty() {
        return Err(Error::BadInput(label));
    }
    if value.len() > MAX_NAME {
        return Err(Error::TooLarge(label));
    }
    if value.contains("..") || value.split('/').any(|seg| seg == "." || seg == "..") {
        return Err(Error::BadInput(label));
    }
    if value.bytes().any(|b| {
        b.is_ascii_control()
            || b == b'"'
            || b == b'\''
            || b == b'\\'
            || b == b'?'
            || b == b'#'
    }) {
        return Err(Error::BadInput(label));
    }
    Ok(())
}

/// Returns whether `host` (without IPv6 brackets) is a loopback address.
fn is_loopback_host(host: &str) -> bool {
    if host.eq_ignore_ascii_case("localhost") {
        return true;
    }
    if let Ok(ip) = host.parse::<Ipv4Addr>() {
        return ip.is_loopback();
    }
    if let Ok(ip) = host.parse::<Ipv6Addr>() {
        return ip.is_loopback();
    }
    false
}

/// Validates an endpoint URL (`https://host[:port]` or loopback-only
/// `http://host[:port]`), with no path, query, fragment or userinfo.
///
/// Plain `http://` is refused for any non-loopback host so tokens and signed
/// secret requests are never sent in the clear across a network.
pub fn validate_endpoint(endpoint: &str) -> Result<(), Error> {
    if endpoint.is_empty() {
        return Err(Error::BadInput("endpoint is empty"));
    }
    if endpoint.len() > MAX_ENDPOINT {
        return Err(Error::TooLarge("endpoint"));
    }
    let rest = match endpoint.split_at_checked(8) {
        Some((scheme, rest)) if scheme.eq_ignore_ascii_case("https://") => rest,
        _ => match endpoint.split_at_checked(7) {
            Some((scheme, rest)) if scheme.eq_ignore_ascii_case("http://") => rest,
            _ => return Err(Error::BadInput("endpoint must start with https:// or http://")),
        },
    };
    if rest.is_empty() {
        return Err(Error::BadInput("endpoint host is empty"));
    }
    if rest.contains("..") {
        return Err(Error::BadInput("endpoint contains path traversal"));
    }
    if rest.bytes().any(|b| {
        b.is_ascii_control()
            || b == b'"'
            || b == b'\''
            || b == b'/'
            || b == b'\\'
            || b == b'?'
            || b == b'#'
            || b == b'@'
            || b.is_ascii_whitespace()
    }) {
        return Err(Error::BadInput("endpoint contains forbidden characters"));
    }
    let parsed = Url::parse(endpoint)
        .map_err(|_| Error::BadInput("endpoint is not a valid URL"))?;
    if !parsed.secure && !is_loopback_host(&parsed.host) {
        return Err(Error::BadInput(
            "plain http:// endpoint is only allowed for loopback addresses",
        ));
    }
    Ok(())
}

/// Validates an authorization token or header value.
pub fn validate_token(token: &str) -> Result<(), Error> {
    if token.is_empty() {
        return Err(Error::BadInput("authorization token is empty"));
    }
    if token.bytes().any(|b| b.is_ascii_control()) {
        return Err(Error::BadInput("authorization token contains control characters"));
    }
    Ok(())
}
