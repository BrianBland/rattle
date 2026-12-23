// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A process killed while it commits, and a commit whose folder can't be
//! flushed. The system goes on after a kill, so that tests what each call
//! leaves for the next, and not what a power cut leaves of the disk:
//! `docs/CRASH.md` says what is known of that.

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

/// Lets the folder's files be made and renamed, but not the folder be opened,
/// and so not flushed. Gives false where that stops nobody, as for root.
#[cfg(unix)]
fn stop_opening(folder: &Path) -> bool {
    use std::os::unix::fs::PermissionsExt;
    std::fs::set_permissions(folder, std::fs::Permissions::from_mode(0o300)).unwrap();
    std::fs::File::open(folder).is_err()
}

/// `Ok` says that a commit is durable, so a folder that can't be flushed is an
/// error, for a path with a folder part and for one with none.
#[cfg(unix)]
#[test]
fn a_commit_whose_folder_cant_be_flushed_is_an_error() {
    if let Some(path) = std::env::var_os("DB_NO_FLUSH_CHILD") {
        // The folder of the path, or the one that this process runs in.
        let mut db = Database::open(Path::new(&path)).unwrap();
        let error = db.execute("CREATE TABLE b (x INTEGER)", &[]).unwrap_err();
        assert!(error.contains("may not be durable"), "{error}");
        // This handle has the old tables still.
        assert!(db.execute("SELECT x FROM b", &[]).is_err());
        println!("done 1");
        return;
    }
    let dir = std::env::temp_dir().join(format!("db-flush-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    let absolute = dir.join("a.db");
    let paths = [absolute.as_path(), Path::new("bare.db"), Path::new("./dot.db")];
    for path in paths {
        let mut db = Database::open(&dir.join(path)).unwrap();
        db.execute("CREATE TABLE a (x INTEGER)", &[]).unwrap();
    }
    let mut said = Vec::new();
    if stop_opening(&dir) {
        for path in paths {
            let out = Command::new(std::env::current_exe().unwrap())
                .args(["--exact", "--nocapture", "crash_tests::a_commit_whose_folder_cant_be_flushed_is_an_error"])
                .env("DB_NO_FLUSH_CHILD", path)
                .current_dir(&dir)
                .output()
                .unwrap();
            said.push((path, out));
        }
    }
    // First, so that a failure leaves no folder that nobody can remove.
    use std::os::unix::fs::PermissionsExt;
    std::fs::set_permissions(&dir, std::fs::Permissions::from_mode(0o700)).unwrap();
    for (path, out) in said {
        let said = String::from_utf8_lossy(&out.stdout).into_owned() + &String::from_utf8_lossy(&out.stderr);
        assert!(out.status.success() && said.contains("done 1"), "{}: {said}", path.display());
    }
    // The new file was in place by then. It is whole: the old tables or the new.
    for path in paths {
        let mut db = Database::open(&dir.join(path)).unwrap();
        assert!(db.execute("SELECT x FROM a", &[]).is_ok());
    }
    std::fs::remove_dir_all(&dir).unwrap();
}

/// A path with no folder part is in the folder that the process runs in.
#[test]
fn a_bare_path_is_in_the_folder_dot() {
    use crate::store::folder_of;
    assert_eq!(folder_of(Path::new("x.db")), Path::new("."));
    assert_eq!(folder_of(Path::new("a/x.db")), Path::new("a"));
    assert_eq!(folder_of(Path::new("/x.db")), Path::new("/"));
}
