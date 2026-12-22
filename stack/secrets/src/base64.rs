//! Standard Base64 (RFC 4648 section 4) encoder and decoder.
//!
//! Pure, no I/O. Used to decode secret payloads from GCP Secret Manager,
//! AWS Secrets Manager (`SecretBinary`) and OCI Vault.

use crate::error::Error;

const ALPHABET: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

/// Encodes `input` into standard Base64 with `=` padding.
pub fn encode(input: &[u8]) -> String {
    let mut out = String::with_capacity(input.len().div_ceil(3) * 4);
    for chunk in input.chunks(3) {
        let b0 = chunk[0];
        let b1 = if chunk.len() > 1 { chunk[1] } else { 0 };
        let b2 = if chunk.len() > 2 { chunk[2] } else { 0 };

        out.push(ALPHABET[(b0 >> 2) as usize] as char);
        out.push(ALPHABET[(((b0 & 0x03) << 4) | (b1 >> 4)) as usize] as char);
        if chunk.len() > 1 {
            out.push(ALPHABET[(((b1 & 0x0f) << 2) | (b2 >> 6)) as usize] as char);
        } else {
            out.push('=');
        }
        if chunk.len() > 2 {
            out.push(ALPHABET[(b2 & 0x3f) as usize] as char);
        } else {
            out.push('=');
        }
    }
    out
}

fn decode_val(b: u8) -> Option<u8> {
    match b {
        b'A'..=b'Z' => Some(b - b'A'),
        b'a'..=b'z' => Some(b - b'a' + 26),
        b'0'..=b'9' => Some(b - b'0' + 52),
        b'+' => Some(62),
        b'/' => Some(63),
        _ => None,
    }
}

/// Decodes standard Base64 (RFC 4648). Refuses invalid characters, bad length
/// and non-canonical padding.
pub fn decode(input: &str) -> Result<Vec<u8>, Error> {
    let bytes = input.as_bytes();
    if bytes.is_empty() {
        return Ok(Vec::new());
    }
    if !bytes.len().is_multiple_of(4) {
        return Err(Error::Base64("length must be a multiple of 4"));
    }
    let mut out = Vec::with_capacity((bytes.len() / 4) * 3);
    let total_chunks = bytes.len() / 4;
    for (idx, chunk) in bytes.chunks_exact(4).enumerate() {
        let is_last = idx + 1 == total_chunks;
        let v0 = decode_val(chunk[0]).ok_or(Error::Base64("invalid character"))?;
        let v1 = decode_val(chunk[1]).ok_or(Error::Base64("invalid character"))?;

        if chunk[2] == b'=' {
            if !is_last || chunk[3] != b'=' {
                return Err(Error::Base64("invalid padding"));
            }
            if (v1 & 0x0f) != 0 {
                return Err(Error::Base64("non-zero trailing bits"));
            }
            out.push((v0 << 2) | (v1 >> 4));
        } else {
            let v2 = decode_val(chunk[2]).ok_or(Error::Base64("invalid character"))?;
            if chunk[3] == b'=' {
                if !is_last {
                    return Err(Error::Base64("invalid padding"));
                }
                if (v2 & 0x03) != 0 {
                    return Err(Error::Base64("non-zero trailing bits"));
                }
                out.push((v0 << 2) | (v1 >> 4));
                out.push((v1 << 4) | (v2 >> 2));
            } else {
                let v3 = decode_val(chunk[3]).ok_or(Error::Base64("invalid character"))?;
                out.push((v0 << 2) | (v1 >> 4));
                out.push((v1 << 4) | (v2 >> 2));
                out.push((v2 << 6) | v3);
            }
        }
    }
    Ok(out)
}
