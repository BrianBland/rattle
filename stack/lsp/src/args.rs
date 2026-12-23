// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! The words after `lsp`: `[--goals COMMAND...] [-- CHECK...]`.

/// The command for goals and the command for errors, each empty if not given.
pub fn commands(words: &[String]) -> Result<(Vec<String>, Vec<String>), String> {
    let mut goals = Vec::new();
    let mut rest = words;
    if let Some((first, after)) = rest.split_first()
        && first == "--goals"
    {
        let end = after.iter().position(|word| word == "--").unwrap_or(after.len());
        goals = after[..end].to_vec();
        if goals.is_empty() {
            return Err("--goals needs a command".to_owned());
        }
        rest = &after[end..];
    }
    match rest.split_first() {
        None => Ok((goals, Vec::new())),
        Some((flag, check)) if flag == "--" && !check.is_empty() => Ok((goals, check.to_vec())),
        Some((flag, _)) if flag == "--" => Err("-- needs a command".to_owned()),
        Some((word, _)) => Err(format!("`{word}` is not understood")),
    }
}
