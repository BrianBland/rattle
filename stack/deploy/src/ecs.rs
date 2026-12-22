// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! AWS ECS Fargate: a task definition JSON, for
//! `aws ecs register-task-definition --cli-input-json`.
//!
//! Owns: the Fargate task definition JSON and valid CPU/memory tier rounding.
//! No container `healthCheck` is written: the `cloud` image is `scratch` with
//! neither a shell nor `wget`, so ECS health checks belong on the load
//! balancer's target group against the app's health path.

use crate::{App, DeployError};

/// Maximum memory Fargate accepts for a task (30 GiB at 4 vCPU).
const MAX_FARGATE_MB: u32 = 30720;

/// Rounds `memory_mb` up to a valid AWS Fargate `(cpu, memory)` tier, or
/// returns `Err(DeployError::BadNumber("memory"))` when `memory_mb` is 0 or
/// exceeds 30,720 MiB.
pub fn fargate_size(memory_mb: u32) -> Result<(u32, u32), DeployError> {
    if memory_mb == 0 || memory_mb > MAX_FARGATE_MB {
        return Err(DeployError::BadNumber("memory"));
    }
    Ok(if memory_mb <= 512 {
        (256, 512)
    } else if memory_mb <= 1024 {
        (256, 1024)
    } else if memory_mb <= 2048 {
        (256, 2048)
    } else if memory_mb <= 4096 {
        (512, memory_mb.div_ceil(1024) * 1024)
    } else if memory_mb <= 8192 {
        (1024, memory_mb.div_ceil(1024) * 1024)
    } else if memory_mb <= 16384 {
        (2048, memory_mb.div_ceil(1024) * 1024)
    } else {
        (4096, memory_mb.div_ceil(1024) * 1024)
    })
}

fn check_arn(arn: &str) -> Result<(), DeployError> {
    let fine = |c: char| c.is_ascii_alphanumeric() || ":_-/+=,.@".contains(c);
    if !arn.starts_with("arn:") || arn.len() > 256 || !arn.chars().all(fine) {
        return Err(DeployError::BadName(arn.to_string()));
    }
    Ok(())
}

/// The AWS ECS Fargate task definition JSON for `app` without `awslogs`
/// (since Fargate requires `executionRoleArn` whenever `awslogs` is enabled).
pub fn task_definition_json(app: &App) -> Result<String, DeployError> {
    render(app, None)
}

/// The AWS ECS Fargate task definition JSON for `app` with `executionRoleArn`
/// and the `awslogs` log driver enabled.
pub fn task_definition_json_with_logs(
    app: &App,
    execution_role_arn: &str,
) -> Result<String, DeployError> {
    check_arn(execution_role_arn)?;
    render(app, Some(execution_role_arn))
}

fn render(app: &App, execution_role_arn: Option<&str>) -> Result<String, DeployError> {
    let (cpu, memory) = fargate_size(app.memory_mb)?;
    let role_line = match execution_role_arn {
        Some(arn) => format!("  \"executionRoleArn\": \"{arn}\",\n"),
        None => String::new(),
    };
    let log_block = match execution_role_arn {
        Some(_) => format!(
            ",\n\
             \x20     \"logConfiguration\": {{\n\
             \x20       \"logDriver\": \"awslogs\",\n\
             \x20       \"options\": {{\n\
             \x20         \"awslogs-group\": \"/ecs/{name}\",\n\
             \x20         \"awslogs-region\": \"{region}\",\n\
             \x20         \"awslogs-stream-prefix\": \"ecs\"\n\
             \x20       }}\n\
             \x20     }}",
            name = app.name,
            region = app.region,
        ),
        None => String::new(),
    };
    let (mount_block, volume_block) = match &app.data {
        Some(dir) => (
            format!(
                ",\n\
                 \x20     \"mountPoints\": [\n\
                 \x20       {{\n\
                 \x20         \"sourceVolume\": \"data\",\n\
                 \x20         \"containerPath\": \"{dir}\"\n\
                 \x20       }}\n\
                 \x20     ]"
            ),
            ",\n\x20 \"volumes\": [\n\x20   {\n\x20     \"name\": \"data\"\n\x20   }\n\x20 ]",
        ),
        None => (String::new(), ""),
    };
    Ok(format!(
        "{{\n\
         \x20 \"family\": \"{name}\",\n\
         {role_line}\
         \x20 \"networkMode\": \"awsvpc\",\n\
         \x20 \"requiresCompatibilities\": [\"FARGATE\"],\n\
         \x20 \"cpu\": \"{cpu}\",\n\
         \x20 \"memory\": \"{memory}\",\n\
         \x20 \"containerDefinitions\": [\n\
         \x20   {{\n\
         \x20     \"name\": \"{name}\",\n\
         \x20     \"image\": \"{image}\",\n\
         \x20     \"essential\": true,\n\
         \x20     \"user\": \"65534:65534\",\n\
         \x20     \"readonlyRootFilesystem\": true,\n\
         \x20     \"linuxParameters\": {{\n\
         \x20       \"capabilities\": {{\n\
         \x20         \"drop\": [\"ALL\"]\n\
         \x20       }}\n\
         \x20     }},\n\
         \x20     \"portMappings\": [\n\
         \x20       {{\n\
         \x20         \"containerPort\": {port},\n\
         \x20         \"protocol\": \"tcp\"\n\
         \x20       }}\n\
         \x20     ],\n\
         \x20     \"environment\": [\n\
         \x20       {{\n\
         \x20         \"name\": \"PORT\",\n\
         \x20         \"value\": \"{port}\"\n\
         \x20       }}\n\
         \x20     ]{mount_block}{log_block}\n\
         \x20   }}\n\
         \x20 ]{volume_block}\n\
         }}\n",
        name = app.name,
        role_line = role_line,
        cpu = cpu,
        memory = memory,
        image = app.image,
        port = app.port,
        log_block = log_block,
    ))
}
