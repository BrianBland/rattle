// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! OFFSET and LIMIT cut the rows of the answer. A bare `count(*)` is one
//! row, so they keep it, or drop it, and never change the number.

use crate::engine::{self, Tables};
use crate::parse;
use crate::value::Value;

fn run(tables: &mut Tables, sql: &str) -> Vec<Vec<Value>> {
    let (statement, wanted) = parse::parse(sql).unwrap();
    assert_eq!(wanted, 0, "{sql}");
    engine::run(tables, &statement, &[]).unwrap().rows
}

fn five() -> Tables {
    let mut t = Tables::new();
    run(&mut t, "CREATE TABLE a (id INTEGER PRIMARY KEY, x INTEGER)");
    run(&mut t, "INSERT INTO a VALUES (1, 1), (2, 2), (3, 3), (4, 4), (5, 5)");
    t
}

#[test]
fn a_limit_does_not_change_the_count() {
    let mut t = five();
    let five = vec![vec![Value::Int(5)]];
    assert_eq!(run(&mut t, "SELECT count(*) FROM a"), five);
    assert_eq!(run(&mut t, "SELECT count(*) FROM a LIMIT 1"), five);
    assert_eq!(run(&mut t, "SELECT count(*) FROM a LIMIT 3"), five);
    assert_eq!(run(&mut t, "SELECT count(*) FROM a WHERE x > 1 LIMIT 2"), vec![vec![Value::Int(4)]]);
}

#[test]
fn the_one_row_of_a_count_can_be_cut_away() {
    let mut t = five();
    assert!(run(&mut t, "SELECT count(*) FROM a LIMIT 0").is_empty());
    assert!(run(&mut t, "SELECT count(*) FROM a LIMIT 1 OFFSET 1").is_empty());
    assert_eq!(run(&mut t, "SELECT count(*) FROM a LIMIT 1 OFFSET 0"), vec![vec![Value::Int(5)]]);
}

#[test]
fn the_right_side_of_and_and_or_is_read_only_when_it_can_matter() {
    let mut t = five();
    run(&mut t, "INSERT INTO a VALUES (6, 0)");
    let ids = |rows: Vec<Vec<Value>>| rows.into_iter().map(|r| r[0].clone()).collect::<Vec<_>>();
    // Row 6 has x = 0: the division is not made there.
    let got = ids(run(&mut t, "SELECT id FROM a WHERE x <> 0 AND 10 / x > 2 ORDER BY id"));
    assert_eq!(got, vec![Value::Int(1), Value::Int(2), Value::Int(3)]);
    let got = ids(run(&mut t, "SELECT id FROM a WHERE x = 0 OR 10 / x > 4 ORDER BY id"));
    assert_eq!(got, vec![Value::Int(1), Value::Int(2), Value::Int(6)]);
    // Where the left side does not decide, the right side is read and its error stands.
    let (statement, _) = parse::parse("SELECT id FROM a WHERE x >= 0 AND 'a' > 1").unwrap();
    assert!(engine::run(&mut t, &statement, &[]).is_err());
}
