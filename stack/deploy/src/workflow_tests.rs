// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! The workflows in `deploy/github/`, which people copy: GitHub's own advice for them.

const WORKFLOWS: &[(&str, &str)] = &[
    ("release.yml", include_str!("../github/release.yml")),
    ("scheduled.yml", include_str!("../github/scheduled.yml")),
    ("secrets.yml", include_str!("../github/secrets.yml")),
    ("pages.yml", include_str!("../github/pages.yml")),
    ("registry.yml", include_str!("../github/registry.yml")),
    ("registry-proved.yml", include_str!("../github/registry-proved.yml")),
];

fn lines(text: &str) -> impl Iterator<Item = &str> {
    text.lines().filter(|l| !l.trim_start().starts_with('#'))
}

#[test]
fn every_action_is_pinned_to_a_commit() {
    for (name, text) in WORKFLOWS {
        for line in lines(text).filter(|l| l.contains("uses:")) {
            let pin = line.split_once('@').map_or("", |(_, pin)| pin);
            let commit = pin.split(' ').next().unwrap_or("");
            assert!(commit.len() == 40 && commit.bytes().all(|b| b.is_ascii_hexdigit()), "{name}: {line}");
        }
    }
}

#[test]
fn a_run_line_never_holds_an_expression() {
    // `${{ ... }}` in a script is pasted into it before the shell reads it.
    for (name, text) in WORKFLOWS {
        let mut block = None;
        for line in lines(text) {
            let depth = line.len() - line.trim_start().len();
            if block.is_some_and(|b| depth <= b && !line.trim().is_empty()) {
                block = None;
            }
            let key = line.trim_start().trim_start_matches("- ");
            if block.is_some() || key.starts_with("run:") {
                assert!(!line.contains("${{"), "{name}: {line}");
            }
            if key == "run: |" {
                block = Some(line.len() - key.len());
            }
        }
    }
}

#[test]
fn every_workflow_states_what_its_token_may_do() {
    for (name, text) in WORKFLOWS {
        assert!(lines(text).any(|l| l.starts_with("permissions:")), "{name}");
        assert!(!text.contains("write-all") && !text.contains("pull_request_target"), "{name}");
        // A checkout must not leave the token in the folder that the next steps read.
        let checkouts = text.matches("uses: actions/checkout@").count();
        assert_eq!(text.matches("persist-credentials: false").count(), checkouts, "{name}");
    }
}
