// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A process killed while it commits. The system goes on, so this tests what
//! each call leaves for the next, and not what a power cut leaves of the
//! disk: `docs/CRASH.md` says what is known of that.

use crate::store::Database;
use crate::value::Value;
use std::io::{BufRead, BufReader, Write};
use std::path::Path;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

/// Adds the rows 1, 2, 3 and so on, each in a commit of its own, and says so
/// after each. It ends when it is killed.
fn insert_until_killed(path: &Path) {
    let mut db = Database::open(path).unwrap();
    db.execute("CREATE TABLE a (x INTEGER)", &[]).unwrap();
    for n in 1..100_000 {
        db.execute("INSERT INTO a VALUES (?)", &[Value::Int(n)]).unwrap();
        println!("done {n}");
        std::io::stdout().flush().unwrap();
    }
}

/// The number in a line `done 7`. The harness may have put its own words
/// before it.
fn reported(line: &str) -> Option<u64> {
    line.rsplit_once("done ")?.1.parse().ok()
}

#[test]
fn a_kill_leaves_the_old_or_the_new_tables() {
    // The child is this same test, run again with the path set.
    if let Some(path) = std::env::var_os("DB_KILLED_CHILD") {
        return insert_until_killed(Path::new(&path));
    }
    let dir = std::env::temp_dir().join(format!("db-kill-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    for round in 0..24u64 {
        let path = dir.join(format!("{round}.db"));
        let mut child = Command::new(std::env::current_exe().unwrap())
            .args(["--exact", "--nocapture", "crash_tests::a_kill_leaves_the_old_or_the_new_tables"])
            .env("DB_KILLED_CHILD", &path)
            .stdout(Stdio::piped())
            .spawn()
            .unwrap();
        let mut lines = BufReader::new(child.stdout.take().unwrap()).lines();
        let mut done = 0u64;
        // The kill comes after some commits and then a little later each time,
        // so it lands in different calls of the next one.
        while done < 1 + round % 8 {
            done = reported(&lines.next().unwrap().unwrap()).unwrap_or(done);
        }
        let wait = Instant::now();
        while wait.elapsed() < Duration::from_micros(round * 31 % 400) {}
        child.kill().unwrap();
        child.wait().unwrap();
        // What it said before it died counts too; a last line may be cut.
        for line in lines.map_while(Result::ok) {
            done = reported(&line).unwrap_or(done);
        }
        let mut db = Database::open(&path).unwrap();
        let rows = db.execute("SELECT x FROM a", &[]).unwrap().rows;
        let count = rows.len() as u64;
        assert!(count == done || count == done + 1, "round {round}: {done} were committed, {count} are there");
        let wanted: Vec<Vec<Value>> = (1..=count).map(|n| vec![Value::Int(n as i64)]).collect();
        assert_eq!(rows, wanted, "round {round}");
    }
    std::fs::remove_dir_all(&dir).unwrap();
}
