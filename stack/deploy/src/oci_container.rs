// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! Oracle Cloud Container Instances: an instance payload JSON, for
//! `oci container-instances container-instance create --from-json` (paired
//! with `--compartment-id`, `--availability-domain` and `--vnics` on the CLI).
//!
//! Owns: the Container Instance JSON payload and OCPU/memory sizing.
//! Uses `dropCapabilities` per OCI `ContainerCapabilities`.

use crate::App;

/// Rounds `memory_mb` up to a whole number of gigabytes (at least 1 GB) and
/// pairs it with a matching OCPU count for `CI.Standard.E4.Flex`.
pub fn flex_size(memory_mb: u32) -> (u32, u32) {
    let gb = memory_mb.div_ceil(1024).max(1);
    let ocpus = gb.div_ceil(16).max(1);
    (ocpus, gb)
}

/// The Oracle Cloud Container Instance JSON for `app`: non-root user 65534,
/// read-only root filesystem, all Linux capabilities dropped via
/// `dropCapabilities`, `PORT` env var, and an HTTP health check on the health path.
pub fn instance_json(app: &App) -> String {
    let (ocpus, memory_gb) = flex_size(app.memory_mb);
    format!(
        "{{\n\
         \x20 \"displayName\": \"{name}\",\n\
         \x20 \"shape\": \"CI.Standard.E4.Flex\",\n\
         \x20 \"shapeConfig\": {{\n\
         \x20   \"ocpus\": {ocpus},\n\
         \x20   \"memoryInGBs\": {memory_gb}\n\
         \x20 }},\n\
         \x20 \"containerRestartPolicy\": \"ALWAYS\",\n\
         \x20 \"containers\": [\n\
         \x20   {{\n\
         \x20     \"displayName\": \"{name}\",\n\
         \x20     \"imageUrl\": \"{image}\",\n\
         \x20     \"environmentVariables\": {{\n\
         \x20       \"PORT\": \"{port}\"\n\
         \x20     }},\n\
         \x20     \"securityContext\": {{\n\
         \x20       \"securityContextType\": \"LINUX\",\n\
         \x20       \"runAsUser\": 65534,\n\
         \x20       \"runAsGroup\": 65534,\n\
         \x20       \"isNonRootUserCheckEnabled\": true,\n\
         \x20       \"isRootFileSystemReadonly\": true,\n\
         \x20       \"capabilities\": {{\n\
         \x20         \"dropCapabilities\": [\"ALL\"]\n\
         \x20       }}\n\
         \x20     }},\n\
         \x20     \"healthChecks\": [\n\
         \x20       {{\n\
         \x20         \"healthCheckType\": \"HTTP\",\n\
         \x20         \"port\": {port},\n\
         \x20         \"path\": \"{health}\",\n\
         \x20         \"intervalInSeconds\": 15,\n\
         \x20         \"timeoutInSeconds\": 5,\n\
         \x20         \"failureThreshold\": 3,\n\
         \x20         \"failureAction\": \"KILL\"\n\
         \x20       }}\n\
         \x20     ]\n\
         \x20   }}\n\
         \x20 ]\n\
         }}\n",
        name = app.name,
        ocpus = ocpus,
        memory_gb = memory_gb,
        image = app.image,
        port = app.port,
        health = app.health,
    )
}
