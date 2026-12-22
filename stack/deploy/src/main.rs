// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! `deploy HOST NAME IMAGE`: writes the deploy file for HOST (`fly`,
//! `cloud-run`, `container-apps`, `kubernetes`, `ecs`, `oci-container`,
//! `iac-gcp`, `iac-aws`, `iac-azure` or `iac-oci`) to standard output.
//! `deploy cloud-scheduler NAME PROJECT CRON URL`: writes a Google Cloud
//! Scheduler v1 Job JSON to standard output.

use deploy::{cloud_run, container_apps, ecs, fly, iac, kubernetes, oci_container, schedule, App, Schedule};

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if let [host, name, project, cron, url] = args.as_slice()
        && host == "cloud-scheduler"
    {
        let job = match Schedule::new(name, project, cron, url) {
            Ok(job) => job,
            Err(e) => {
                eprintln!("deploy: {e:?}");
                std::process::exit(2);
            }
        };
        print!("{}", schedule::cloud_scheduler_json(&job));
        return;
    }
    let [host, name, image] = args.as_slice() else {
        eprintln!("usage: deploy fly|cloud-run|container-apps|kubernetes|ecs|oci-container|iac-gcp|iac-aws|iac-azure|iac-oci NAME IMAGE");
        eprintln!("       deploy cloud-scheduler NAME PROJECT CRON URL");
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
