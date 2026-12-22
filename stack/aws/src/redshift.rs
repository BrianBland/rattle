// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! The Redshift Data API: run a statement on a serverless workgroup over HTTPS, and read its rows.

use crate::{object, string, text_of, Api, Aws, Error};
use json::Value;
use object_store::sigv4::Date;

const API: Api = Api {
    host: "redshift-data",
    signing: "redshift-data",
    target: "RedshiftData",
    content_type: "application/x-amz-json-1.1",
};

/// The most pages of a result that [`rows`] follows.
pub const MAX_PAGES: usize = 100;

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Status {
    /// Not over yet: ask again.
    Running,
    /// Over. `has_rows` says whether [`rows`] has something to give.
    Finished { has_rows: bool },
    /// Failed or cancelled.
    Failed,
}

/// Starts `sql` and gives the id of the statement. A value from outside belongs in `parameters`, which the
/// SQL names as `:name`, and never in the text of the SQL.
pub fn execute(
    aws: &Aws,
    workgroup: &str,
    database: &str,
    sql: &str,
    parameters: &[(&str, &str)],
    date: &Date,
) -> Result<String, Error> {
    if workgroup.is_empty() || database.is_empty() || sql.is_empty() {
        return Err(Error::BadInput("a workgroup, a database and a statement"));
    }
    let mut fields = vec![("WorkgroupName", string(workgroup)), ("Database", string(database)), ("Sql", string(sql))];
    if !parameters.is_empty() {
        let list = parameters.iter().map(|(name, value)| object(vec![("name", string(name)), ("value", string(value))]));
        fields.push(("Parameters", Value::Array(list.collect())));
    }
    let answer = aws.json(&API, "ExecuteStatement", object(fields), date)?;
    Ok(text_of(&answer, "Id")?.to_string())
}

/// How far the statement is.
pub fn status(aws: &Aws, id: &str, date: &Date) -> Result<Status, Error> {
    let answer = aws.json(&API, "DescribeStatement", object(vec![("Id", string(id))]), date)?;
    match text_of(&answer, "Status")? {
        "SUBMITTED" | "PICKED" | "STARTED" => Ok(Status::Running),
        "FINISHED" => Ok(Status::Finished { has_rows: answer.get("HasResultSet") == Some(&Value::Bool(true)) }),
        "FAILED" | "ABORTED" => Ok(Status::Failed),
        _ => Err(Error::Answer("Status")),
    }
}

/// One value of a row as text; `None` is SQL `NULL`.
fn field(value: &Value) -> Result<Option<String>, Error> {
    let Value::Object(one) = value else {
        return Err(Error::Answer("a field"));
    };
    match one.as_slice() {
        [(kind, Value::Bool(true))] if kind == "isNull" => Ok(None),
        [(kind, Value::String(text))] if kind == "stringValue" => Ok(Some(text.clone())),
        [(kind, Value::Bool(value))] if kind == "booleanValue" => Ok(Some(value.to_string())),
        // Past 2^53 the number that JSON gave may not be the one that was sent.
        [(kind, Value::Number(n))] if kind == "longValue" => {
            if n.fract() != 0.0 || n.abs() >= 9_007_199_254_740_992.0 {
                return Err(Error::Answer("an integer too large to read exactly"));
            }
            Ok(Some(format!("{n:.0}")))
        }
        [(kind, Value::Number(n))] if kind == "doubleValue" => Ok(Some(n.to_string())),
        _ => Err(Error::Answer("a field of a type that is not read here")),
    }
}

/// Every row of a finished statement.
pub fn rows(aws: &Aws, id: &str, date: &Date) -> Result<Vec<Vec<Option<String>>>, Error> {
    let (mut rows, mut next) = (Vec::new(), None::<String>);
    for _ in 0..MAX_PAGES {
        let mut fields = vec![("Id", string(id))];
        if let Some(token) = &next {
            fields.push(("NextToken", string(token)));
        }
        let answer = aws.json(&API, "GetStatementResult", object(fields), date)?;
        let Some(Value::Array(records)) = answer.get("Records") else {
            return Err(Error::Answer("Records"));
        };
        for record in records {
            let Value::Array(values) = record else {
                return Err(Error::Answer("Records"));
            };
            rows.push(values.iter().map(field).collect::<Result<Vec<_>, _>>()?);
        }
        next = answer.get("NextToken").and_then(Value::as_str).map(str::to_string);
        if next.is_none() {
            return Ok(rows);
        }
    }
    Err(Error::Answer("more pages than MAX_PAGES"))
}
