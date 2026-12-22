// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! `deploy HOST NAME IMAGE`: writes the deploy file for HOST (`fly`,
//! `cloud-run`, `container-apps`, `kubernetes`, `ecs`, `oci-container`,
//! `iac-gcp`, `iac-aws`, `iac-azure` or `iac-oci`) to standard output.

use deploy::{cloud_run, container_apps, ecs, fly, iac, kubernetes, oci_container, App};

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let [host, name, image] = args.as_slice() else {
        eprintln!("usage: deploy fly|cloud-run|container-apps|kubernetes|ecs|oci-container|iac-gcp|iac-aws|iac-azure|iac-oci NAME IMAGE");
        std::process::exit(2);
    };
    let app = match App::new(name, image) {
        Ok(app) => app,
        Err(e) => {
            eprintln!("deploy: {e:?}");
            std::process::exit(2);
        }
    };
    let text = match host.as_str() {
        // The defaults are within what Azure and Fargate give.
        "container-apps" => container_apps::app_yaml(&app).expect("the default app fits"),
        "ecs" => ecs::task_definition_json(&app).expect("the default app fits"),
        "oci-container" => oci_container::instance_json(&app),
        "iac-gcp" => iac::gcp_hcl(&app),
        "iac-aws" => iac::aws_hcl(&app).expect("the default app fits"),
        "iac-azure" => iac::azure_hcl(&app).expect("the default app fits"),
        "iac-oci" => iac::oci_hcl(&app),
        "fly" => fly::fly_toml(&app),
        "cloud-run" => cloud_run::service_yaml(&app),
        "kubernetes" => kubernetes::manifest_yaml(&app),
        _ => {
            eprintln!("deploy: unknown host {host}");
            std::process::exit(2);
        }
    };
    print!("{text}");
}
