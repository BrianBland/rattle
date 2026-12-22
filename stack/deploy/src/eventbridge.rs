// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! Amazon EventBridge Scheduler: the input of `CreateSchedule`
//! (`aws scheduler create-schedule --cli-input-json file://schedule.json`).
//!
//! Owns: `EventBridgeSchedule`, `aws_cron` and `schedule_json`. The cron line
//! is the five-field one of UNIX, as for the other clouds; AWS has six fields
//! and counts the days of the week from 1, so it is rewritten here. Every
//! string is validated before formatting.

use crate::schedule::ScheduleError;

/// The most retries that EventBridge Scheduler takes.
pub const MAX_RETRIES: u32 = 185;

/// A schedule that invokes a resource of AWS, such as a Lambda function.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EventBridgeSchedule {
    name: String,
    expression: String,
    target_arn: String,
    role_arn: String,
    timezone: String,
    retries: u32,
}

const DAYS: [&str; 7] = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"];

/// The days of the week of a UNIX cron field (0 is Sunday) by name, for lists
/// and ranges of them.
fn days(field: &str) -> Option<String> {
    let day = |text: &str| text.parse::<usize>().ok().and_then(|n| DAYS.get(n));
    let mut out = Vec::new();
    for part in field.split(',') {
        out.push(match part.split_once('-') {
            Some((from, to)) => format!("{}-{}", day(from)?, day(to)?),
            None => (*day(part)?).to_string(),
        });
    }
    Some(out.join(","))
}

/// One field other than the days of the week. `first` is the lowest value of
/// the field, from which `*/n` counts.
fn field(text: &str, first: u32) -> Option<String> {
    let fine = |b: u8| b.is_ascii_digit() || matches!(b, b'*' | b'/' | b',' | b'-');
    if text.is_empty() || text.len() > 32 || !text.bytes().all(fine) {
        return None;
    }
    Some(match text.strip_prefix("*/") {
        Some(step) => format!("{first}/{step}"),
        None => text.to_string(),
    })
}

/// `cron(...)` for a five-field UNIX cron line. A line that restricts both the
/// day of the month and the day of the week runs on either in UNIX, which AWS
/// cannot say: it is refused.
pub fn aws_cron(cron: &str) -> Option<String> {
    let parts: Vec<&str> = cron.split(' ').collect();
    let [minute, hour, day, month, weekday] = parts.as_slice() else {
        return None;
    };
    let (day, weekday) = match (*day, *weekday) {
        (day, "*") => (field(day, 1)?, "?".to_string()),
        ("*", weekday) => ("?".to_string(), days(weekday)?),
        _ => return None,
    };
    let (minute, hour, month) = (field(minute, 0)?, field(hour, 0)?, field(month, 1)?);
    Some(format!("cron({minute} {hour} {day} {month} {weekday} *)"))
}

fn is_name(name: &str) -> bool {
    let plain = |b: u8| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_' | b'.');
    !name.is_empty() && name.len() <= 64 && name.bytes().all(plain)
}

fn is_arn(arn: &str) -> bool {
    let plain = |b: u8| b.is_ascii_alphanumeric() || b":_-/.".contains(&b);
    arn.starts_with("arn:aws") && arn.len() <= 1600 && arn.bytes().all(plain)
}

impl EventBridgeSchedule {
    /// Invokes `target_arn` on `cron`, in UTC with 3 retries. `role_arn` is the
    /// role that the scheduler takes to do it.
    pub fn new(name: &str, cron: &str, target_arn: &str, role_arn: &str) -> Result<EventBridgeSchedule, ScheduleError> {
        if !is_name(name) {
            return Err(ScheduleError::BadName(name.to_string()));
        }
        let Some(expression) = aws_cron(cron) else {
            return Err(ScheduleError::BadCron(cron.to_string()));
        };
        for arn in [target_arn, role_arn] {
            if !is_arn(arn) {
                return Err(ScheduleError::BadArn(arn.to_string()));
            }
        }
        Ok(EventBridgeSchedule {
            name: name.to_string(),
            expression,
            target_arn: target_arn.to_string(),
            role_arn: role_arn.to_string(),
            timezone: "UTC".to_string(),
            retries: 3,
        })
    }

    pub fn timezone(mut self, tz: &str) -> Result<EventBridgeSchedule, ScheduleError> {
        let plain = |b: u8| b.is_ascii_alphanumeric() || b"_/+-.".contains(&b);
        if tz.is_empty() || tz.len() > 50 || !tz.bytes().all(plain) {
            return Err(ScheduleError::BadTimeZone(tz.to_string()));
        }
        self.timezone = tz.to_string();
        Ok(self)
    }

    pub fn retries(mut self, retries: u32) -> Result<EventBridgeSchedule, ScheduleError> {
        if retries > MAX_RETRIES {
            return Err(ScheduleError::BadRetries(retries));
        }
        self.retries = retries;
        Ok(self)
    }
}

/// The JSON that `CreateSchedule` takes.
pub fn schedule_json(s: &EventBridgeSchedule) -> String {
    format!(
        "{{\n\
         \x20 \"Name\": \"{name}\",\n\
         \x20 \"ScheduleExpression\": \"{expression}\",\n\
         \x20 \"ScheduleExpressionTimezone\": \"{tz}\",\n\
         \x20 \"FlexibleTimeWindow\": {{\n\
         \x20   \"Mode\": \"OFF\"\n\
         \x20 }},\n\
         \x20 \"Target\": {{\n\
         \x20   \"Arn\": \"{target}\",\n\
         \x20   \"RoleArn\": \"{role}\",\n\
         \x20   \"RetryPolicy\": {{\n\
         \x20     \"MaximumRetryAttempts\": {retries}\n\
         \x20   }}\n\
         \x20 }}\n\
         }}\n",
        name = s.name,
        expression = s.expression,
        tz = s.timezone,
        target = s.target_arn,
        role = s.role_arn,
        retries = s.retries,
    )
}
