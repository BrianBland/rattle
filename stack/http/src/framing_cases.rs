//! Cases for `Request::framing`: which refusal comes first, the bounds of a length, and the answers of the iterators that
//! it had before its text was proved. They are not in `mod tests`, for the reason that `head::proved` gives: a planted bug
//! has to fail the test that `stack/controls.py` names, and the table and the comparison with the iterators fail with it.

use crate::request::{Framing, Refused, Request};

/// A request with these fields, made without the parser: values may have blanks around them, and any version may stand.
fn made(version: (u8, u8), fields: &[(&str, &str)]) -> Request {
    Request {
        method: "POST".into(),
        path: "/a".into(),
        query: None,
        version,
        headers: fields.iter().map(|(n, v)| (n.to_string(), v.to_string())).collect(),
    }
}

/// `Request::framing` as it was before its text was proved, with iterators: the oracle of the test below.
fn framing_by_iterators(request: &Request) -> Result<Framing, Refused> {
    let named = |name: &'static str| request.headers.iter().filter(move |(n, _)| n.eq_ignore_ascii_case(name)).map(|(_, v)| v);
    let blank = |c| c == ' ' || c == '\t';
    let codings: Vec<&str> = named("transfer-encoding").flat_map(|v| v.split(',')).map(|c| c.trim_matches(blank)).collect();
    if codings.is_empty() {
        let mut length = None;
        for value in named("content-length") {
            if value.is_empty() || !value.bytes().all(|b| b.is_ascii_digit()) {
                return Err(Refused::Malformed);
            }
            let n: usize = value.parse().map_err(|_| Refused::Malformed)?;
            if length.is_some_and(|l: usize| l != n) {
                return Err(Refused::Malformed);
            }
            length = Some(n);
        }
        return Ok(Framing::Length(length.unwrap_or(0)));
    }
    if request.version == (1, 0) || named("content-length").next().is_some() {
        return Err(Refused::Malformed);
    }
    let first = codings.iter().position(|c| c.eq_ignore_ascii_case("chunked"));
    if codings.iter().any(|c| c.is_empty()) || first.is_some_and(|i| i + 1 != codings.len()) {
        return Err(Refused::Malformed);
    }
    if codings.len() == 1 && first == Some(0) { Ok(Framing::Chunked) } else { Err(Refused::Unsupported) }
}

#[test]
fn which_refusal_comes_first_is_fixed() {
    let (te, cl) = ("Transfer-Encoding", "Content-Length");
    let (malformed, unsupported) = (Err(Refused::Malformed), Err(Refused::Unsupported));
    let cases: [(&[(&str, &str)], Result<Framing, Refused>, Result<Framing, Refused>); 22] = [
        // fields, answer in HTTP/1.1, answer in HTTP/1.0
        (&[], Ok(Framing::Length(0)), Ok(Framing::Length(0))),
        (&[(cl, "04"), (cl, "4"), ("CONTENT-length", "0004")], Ok(Framing::Length(4)), Ok(Framing::Length(4))),
        (&[(cl, "4"), (cl, "4"), (cl, "5")], malformed, malformed),
        (&[(cl, "4"), (cl, "")], malformed, malformed),
        (&[(cl, "4"), (cl, "+4")], malformed, malformed),
        (&[(cl, "4, 4")], malformed, malformed),
        (&[(te, "chunked")], Ok(Framing::Chunked), malformed),
        (&[(te, "gzip")], unsupported, malformed),
        (&[(te, "gzip, chunked")], unsupported, malformed),
        (&[(te, "gzip"), (te, "chunked")], unsupported, malformed),
        (&[(te, "chunked"), (te, "gzip")], malformed, malformed),
        (&[(te, "gzip, chunked, chunked")], malformed, malformed),
        (&[(te, "gzip, chunked, br")], malformed, malformed),
        // An empty item is seen before an unknown coding, wherever it stands.
        (&[(te, "gzip,")], malformed, malformed),
        (&[(te, "gzip"), (te, "")], malformed, malformed),
        (&[(te, "gzip, \t,br")], malformed, malformed),
        // So is a length, good or bad, before or after.
        (&[(te, "gzip"), (cl, "4")], malformed, malformed),
        (&[(cl, "4"), (te, "gzip")], malformed, malformed),
        (&[(cl, "x"), (te, "gzip")], malformed, malformed),
        (&[(cl, "4"), (te, "chunked"), (cl, "4")], malformed, malformed),
        // Not `chunked`: a parameter, a longer word, a letter that is not ASCII (U+212A folds to k elsewhere).
        (&[(te, "chunked;q=1")], unsupported, malformed),
        (&[(te, "chun\u{212a}ed")], unsupported, malformed),
    ];
    for (fields, new, old) in cases {
        assert_eq!(made((1, 1), fields).framing(), new, "HTTP/1.1 {fields:?}");
        assert_eq!(made((1, 0), fields).framing(), old, "HTTP/1.0 {fields:?}");
    }
}

#[test]
fn a_length_is_read_up_to_the_largest_usize() {
    let most = usize::MAX.to_string();
    let over = (usize::MAX as u128 + 1).to_string();
    let length = |value: &str| made((1, 1), &[("Content-Length", value)]).framing();
    assert_eq!(length(&most), Ok(Framing::Length(usize::MAX)));
    assert_eq!(length(&format!("000{most}")), Ok(Framing::Length(usize::MAX)));
    assert_eq!(length(&"0".repeat(5000)), Ok(Framing::Length(0)));
    for value in [over.clone(), format!("0{over}"), format!("{most}0"), "9".repeat(5000)] {
        assert_eq!(length(&value), Err(Refused::Malformed), "{value:?}");
    }
    // A number that does not fit is refused beside one that does, in either order.
    for fields in [[most.as_str(), over.as_str()], [over.as_str(), most.as_str()]] {
        let two = fields.map(|v| ("Content-Length", v));
        assert_eq!(made((1, 1), &two).framing(), Err(Refused::Malformed), "{two:?}");
    }
}

/// On a request that `parse` never makes, `framing` answers more than `Framed` of `specs/Framing.antt` allows.
/// `framing/proofs/Outside.antt` proves the same of the specification.
#[test]
fn framing_of_a_request_that_no_parser_makes() {
    assert_eq!(made((1, 1), &[("Transfer-Encoding", " chunked\t")]).framing(), Ok(Framing::Chunked));
    assert_eq!(made((2, 0), &[("Transfer-Encoding", "chunked")]).framing(), Ok(Framing::Chunked));
    // The blanks around a length are not taken off.
    assert_eq!(made((1, 1), &[("Content-Length", " 4")]).framing(), Err(Refused::Malformed));
}

#[test]
fn framing_answers_as_it_did_with_iterators() {
    let names = ["Transfer-Encoding", "Content-Length", "transfer-ENCODING", "content-length", "Transfer-Encodin", "Content-Length2", "X", ""];
    let atoms = ["chunked", "CHUNKED", "gzip", "chunke", "chunkedd", "", " ", "\t", ",", ";q=1", "0", "4", "04", "+", "-", "\u{212a}",
        "18446744073709551615", "18446744073709551616", "\u{a0}"];
    let mut seed = 0x9e37_79b9_7f4a_7c15u64;
    let mut next = |n: usize| {
        seed ^= seed << 13;
        seed ^= seed >> 7;
        seed ^= seed << 17;
        (seed % n as u64) as usize
    };
    let mut seen = [0usize; 4];
    let mut two_spellings = 0;
    for _ in 0..200_000 {
        let fields: Vec<(String, String)> = (0..next(5))
            .map(|_| {
                // Every other name is one of the two that count.
                let name = names[if next(2) == 0 { next(2) } else { next(names.len()) }];
                // Half of the values are such that a request with only those is often taken.
                let value = match next(2) {
                    0 if name.eq_ignore_ascii_case("content-length") => ["4", "04", "0004", "0"][next(4)].to_string(),
                    0 => ["chunked", "Chunked", "gzip, chunked", "gzip"][next(4)].to_string(),
                    _ => (0..next(4)).map(|_| atoms[next(atoms.len())]).collect(),
                };
                (name.to_string(), value)
            })
            .collect();
        let mut request = made([(1, 1), (1, 1), (1, 0), (2, 0)][next(4)], &[]);
        request.headers = fields;
        let want = framing_by_iterators(&request);
        assert_eq!(request.framing(), want, "{request:?}");
        for name in names {
            let first = request.headers.iter().find(|(n, _)| n.eq_ignore_ascii_case(name)).map(|(_, v)| v.as_str());
            assert_eq!(request.header(name), first, "{name:?} in {request:?}");
        }
        let lengths = request.headers.iter().filter(|(n, _)| n.eq_ignore_ascii_case("content-length"));
        let mut spelled: Vec<&String> = lengths.map(|(_, v)| v).collect();
        spelled.dedup();
        two_spellings += (matches!(want, Ok(Framing::Length(_))) && spelled.len() > 1) as usize;
        seen[match want {
            Ok(Framing::Length(_)) => 0,
            Ok(Framing::Chunked) => 1,
            Err(Refused::Malformed) => 2,
            Err(_) => 3,
        }] += 1;
    }
    assert!(seen.iter().all(|n| *n > 5000), "each answer is met often: {seen:?}");
    assert!(two_spellings > 1000, "one length spelled in two ways is met often: {two_spellings}");
}
