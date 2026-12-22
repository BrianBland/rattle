// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! Amazon DynamoDB: put, get and delete one item. Attributes are strings, numbers and booleans.

use crate::{object, string, Api, Aws, Error};
use json::Value;
use object_store::sigv4::Date;

const API: Api = Api {
    host: "dynamodb",
    signing: "dynamodb",
    target: "DynamoDB_20120810",
    content_type: "application/x-amz-json-1.0",
};

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Attribute {
    S(String),
    /// A number as DynamoDB writes it, in decimal text, so that no digit is lost.
    N(String),
    Bool(bool),
}

/// The attributes of an item, or of its key, by name.
pub type Item = Vec<(String, Attribute)>;

fn check_table(table: &str) -> Result<(), Error> {
    let plain = |b: u8| b.is_ascii_alphanumeric() || b == b'-' || b == b'_' || b == b'.';
    if !(3..=255).contains(&table.len()) || !table.bytes().all(plain) {
        return Err(Error::BadInput("not the name of a table"));
    }
    Ok(())
}

fn write(item: &Item) -> Result<Value, Error> {
    let mut fields = Vec::with_capacity(item.len());
    for (name, attribute) in item {
        if name.is_empty() || fields.iter().any(|(other, _)| other == name) {
            return Err(Error::BadInput("an attribute has no name, or a name twice"));
        }
        let value = match attribute {
            Attribute::S(text) => ("S", string(text)),
            Attribute::N(number) => {
                let digits = |b: u8| b.is_ascii_digit() || b"+-.eE".contains(&b);
                if number.is_empty() || !number.bytes().all(digits) {
                    return Err(Error::BadInput("not a number"));
                }
                ("N", string(number))
            }
            Attribute::Bool(value) => ("BOOL", Value::Bool(*value)),
        };
        fields.push((name.clone(), object(vec![value])));
    }
    Ok(Value::Object(fields))
}

fn read(value: &Value) -> Result<Item, Error> {
    let Value::Object(fields) = value else {
        return Err(Error::Answer("Item"));
    };
    let mut item = Vec::with_capacity(fields.len());
    for (name, typed) in fields {
        let attribute = match typed {
            Value::Object(one) => match one.as_slice() {
                [(kind, Value::String(text))] if kind == "S" => Attribute::S(text.clone()),
                [(kind, Value::String(text))] if kind == "N" => Attribute::N(text.clone()),
                [(kind, Value::Bool(value))] if kind == "BOOL" => Attribute::Bool(*value),
                _ => return Err(Error::Answer("an attribute of a type that is not read here")),
            },
            _ => return Err(Error::Answer("Item")),
        };
        item.push((name.clone(), attribute));
    }
    Ok(item)
}

/// Writes the item, replacing the one with the same key.
pub fn put(aws: &Aws, table: &str, item: &Item, date: &Date) -> Result<(), Error> {
    check_table(table)?;
    let request = object(vec![("TableName", string(table)), ("Item", write(item)?)]);
    aws.json(&API, "PutItem", request, date).map(|_| ())
}

/// The item with this key, or `None`. The read is strongly consistent: it sees an earlier [`put`].
pub fn get(aws: &Aws, table: &str, key: &Item, date: &Date) -> Result<Option<Item>, Error> {
    check_table(table)?;
    let request = object(vec![("TableName", string(table)), ("Key", write(key)?), ("ConsistentRead", Value::Bool(true))]);
    let answer = aws.json(&API, "GetItem", request, date)?;
    answer.get("Item").map(read).transpose()
}

/// Deletes the item with this key. It is not an error if there is none.
pub fn delete(aws: &Aws, table: &str, key: &Item, date: &Date) -> Result<(), Error> {
    check_table(table)?;
    let request = object(vec![("TableName", string(table)), ("Key", write(key)?)]);
    aws.json(&API, "DeleteItem", request, date).map(|_| ())
}
