//! Each host's file, refused values and stable output.

use crate::{actions, cloud_run, container_apps, ecs, fly, kubernetes, oci_container, App, CiDeploy, DeployError};

fn notes() -> App {
    App::new("notes", "ghcr.io/openrattleorg/notes:1.0").unwrap()
}

#[test]
fn each_file_names_the_image_port_and_health_path() {
    let app = notes().port(9000).unwrap().health("/ready").unwrap();
    let files = [fly::fly_toml(&app), cloud_run::service_yaml(&app), kubernetes::manifest_yaml(&app)];
    for file in &files {
        assert!(file.contains("ghcr.io/openrattleorg/notes:1.0"), "{file}");
        assert!(file.contains("9000"), "{file}");
        assert!(file.contains("path: \"/ready\"") || file.contains("path = \"/ready\""), "{file}");
    }
    assert!(files[0].contains("internal_port = 9000\n  force_https = true"));
    assert!(files[1].contains("containerPort: 9000"));
    assert!(files[2].contains("targetPort: 9000"));
}

#[test]
fn kubernetes_runs_without_root_on_a_read_only_root() {
    let m = kubernetes::manifest_yaml(&notes());
    for line in [
        "runAsNonRoot: true",
        "runAsUser: 65534",
        "allowPrivilegeEscalation: false",
        "readOnlyRootFilesystem: true",
        "drop: [\"ALL\"]",
        "automountServiceAccountToken: false",
    ] {
        assert!(m.contains(line), "missing {line}");
    }
    assert!(kubernetes::manifest_yaml(&notes().instances(0, 2).unwrap()).contains("replicas: 1\n"));
}

#[test]
fn scaling_follows_the_instance_limits() {
    let app = notes().instances(0, 5).unwrap();
    assert!(fly::fly_toml(&app).contains("auto_stop_machines = \"stop\""));
    assert!(fly::fly_toml(&app).contains("min_machines_running = 0"));
    let run = cloud_run::service_yaml(&app);
    assert!(run.contains("minScale: \"0\"") && run.contains("maxScale: \"5\""));
    assert!(fly::fly_toml(&notes()).contains("auto_stop_machines = \"off\""));
}

#[test]
fn values_that_could_break_out_are_refused() {
    assert_eq!(App::new("Notes", "x"), Err(DeployError::BadName("Notes".into())));
    assert_eq!(App::new("notes-", "x"), Err(DeployError::BadName("notes-".into())));
    assert_eq!(App::new("1notes", "x"), Err(DeployError::BadName("1notes".into())));
    assert_eq!(App::new(&"a".repeat(64), "x"), Err(DeployError::BadName("a".repeat(64))));
    assert!(App::new(&"a".repeat(63), "x").is_ok());
    assert_eq!(App::new("notes", "x\"\n[env]"), Err(DeployError::BadImage("x\"\n[env]".into())));
    assert_eq!(App::new("notes", ""), Err(DeployError::BadImage("".into())));
    assert_eq!(notes().health("ready"), Err(DeployError::BadPath("ready".into())));
    assert_eq!(notes().health("/a b"), Err(DeployError::BadPath("/a b".into())));
    assert_eq!(notes().port(0), Err(DeployError::BadNumber("port")));
    assert_eq!(notes().instances(3, 2), Err(DeployError::BadNumber("instances")));
    assert_eq!(notes().instances(0, 0), Err(DeployError::BadNumber("instances")));
    assert_eq!(notes().memory_mb(0), Err(DeployError::BadNumber("memory")));
    assert_eq!(notes().region("us central"), Err(DeployError::BadRegion("us central".into())));
}

#[test]
fn the_same_app_gives_the_same_fly_toml() {
    assert_eq!(
        fly::fly_toml(&notes()),
        "app = \"notes\"\nprimary_region = \"iad\"\n\n[build]\n  image = \"ghcr.io/openrattleorg/notes:1.0\"\n\n[env]\n  PORT = \"8080\"\n\n\
         [http_service]\n  internal_port = 8080\n  force_https = true\n  auto_stop_machines = \"off\"\n  auto_start_machines = true\n  min_machines_running = 1\n\n\
         [http_service.concurrency]\n  type = \"requests\"\n  soft_limit = 200\n\n\
         [[http_service.checks]]\n  method = \"GET\"\n  path = \"/health\"\n  interval = \"15s\"\n  timeout = \"2s\"\n  grace_period = \"5s\"\n\n\
         [[vm]]\n  memory = \"256mb\"\n  cpus = 1\n"
    );
}

/// YAML reads a bare `true`, `no`, `null`, `12345` or `1.0` as a boolean,
/// null or number, and refuses a bare `-`, `@x` or a value ending in `:`.
/// Every name, image, path and region the checks let through must reach
/// the host as the same string, so each is written double-quoted.
#[test]
fn yaml_values_stay_strings_whatever_they_look_like() {
    let cases = [("true", "12345", "/1.0", "123"), ("no", "1.0", "/", "1"), ("null", "ghcr.io/x/y:", "/-", "0"), ("n", "@x", "/n", "no"), ("y", "-", "/y", "true")];
    for (name, image, health, region) in cases {
        let app = App::new(name, image).unwrap().health(health).unwrap().region(region).unwrap();
        let run = cloud_run::service_yaml(&app);
        let kube = kubernetes::manifest_yaml(&app);
        for file in [&run, &kube] {
            for line in file.lines() {
                let (key, value) = line.trim_start_matches([' ', '-']).split_once(": ").unwrap_or_default();
                let from_app = ["name", "app", "image", "path", "cloud.googleapis.com/location"].contains(&key);
                if from_app && value != "PORT" {
                    assert!(value.len() > 2 && value.starts_with('"') && value.ends_with('"'), "bare {line} in\n{file}");
                }
            }
            assert!(file.contains(&format!("image: \"{image}\"\n")), "{file}");
            assert!(file.contains(&format!("path: \"{health}\"\n")), "{file}");
        }
        assert!(run.contains(&format!("  name: \"{name}\"\n")), "{run}");
        assert!(run.contains(&format!("cloud.googleapis.com/location: \"{region}\"\n")), "{run}");
        assert_eq!(kube.matches(&format!(": \"{name}\"\n")).count(), 7, "{kube}");
    }
}

#[test]
fn an_azure_app_is_written_as_the_command_reads_it() {
    let yaml = container_apps::app_yaml(&notes().port(9000).unwrap().instances(0, 5).unwrap()).unwrap();
    assert_eq!(
        yaml,
        "properties:
  configuration:
    ingress:
      external: true
      targetPort: 9000
  template:
    containers:
    - name: \"notes\"
      image: \"ghcr.io/openrattleorg/notes:1.0\"
      env:
      - name: \"PORT\"
        value: \"9000\"
      resources:
        cpu: 0.25
        memory: \"0.5Gi\"
      probes:
      - type: Startup
        httpGet:
          path: \"/health\"
          port: 9000
        periodSeconds: 3
        failureThreshold: 10
      - type: Liveness
        httpGet:
          path: \"/health\"
          port: 9000
        periodSeconds: 15
    scale:
      minReplicas: 0
      maxReplicas: 5
"
    );
}

#[test]
fn azure_gets_one_of_its_sizes_and_no_more_than_it_gives() {
    let sizes = [(1, "0.25", "0.5Gi"), (513, "0.50", "1.0Gi"), (1536, "0.75", "1.5Gi"), (2048, "1.00", "2.0Gi")];
    for (mb, cpu, memory) in sizes.into_iter().chain([(8192, "4.00", "8.0Gi")]) {
        let yaml = container_apps::app_yaml(&notes().memory_mb(mb).unwrap()).unwrap();
        assert!(yaml.contains(&format!("cpu: {cpu}\n        memory: \"{memory}\"")), "{mb}: {yaml}");
    }
    let big = notes().memory_mb(8193).unwrap();
    assert_eq!(container_apps::app_yaml(&big), Err(DeployError::BadNumber("memory")));
    let many = notes().instances(1, 1001).unwrap();
    assert_eq!(container_apps::app_yaml(&many), Err(DeployError::BadNumber("instances")));
    assert!(container_apps::app_yaml(&notes().instances(1, 1000).unwrap()).is_ok());
}

fn json_keys(doc: &str) -> Vec<&str> {
    doc.lines()
        .filter_map(|line| {
            let trimmed = line.trim();
            let rest = trimmed.strip_prefix('"')?;
            let (key, after) = rest.split_once("\":")?;
            let _ = after;
            Some(key)
        })
        .collect()
}

#[test]
fn ecs_fargate_task_definition_matches_schema_and_sizing_rules() {
    let app = notes().port(9000).unwrap().region("us-east-1").unwrap();
    let plain = ecs::task_definition_json(&app).unwrap();
    assert!(!plain.contains("logConfiguration"), "awslogs requires executionRoleArn");
    assert!(!plain.contains("executionRoleArn"));
    assert!(!plain.contains("healthCheck"), "scratch image has no shell/wget");

    let allowed_plain = [
        "family", "networkMode", "requiresCompatibilities", "cpu", "memory",
        "containerDefinitions", "name", "image", "essential", "user",
        "readonlyRootFilesystem", "linuxParameters", "capabilities", "drop",
        "portMappings", "containerPort", "protocol", "environment", "value",
    ];
    for key in json_keys(&plain) {
        assert!(allowed_plain.contains(&key), "unexpected ECS key: {key}");
    }

    let role = "arn:aws:iam::123456789012:role/ecsTaskExecutionRole";
    let with_logs = ecs::task_definition_json_with_logs(&app, role).unwrap();
    assert!(with_logs.contains(&format!("\"executionRoleArn\": \"{role}\"")));
    assert!(with_logs.contains("\"logDriver\": \"awslogs\""));
    assert!(with_logs.contains("\"awslogs-region\": \"us-east-1\""));
    let allowed_logs = [
        "family", "executionRoleArn", "networkMode", "requiresCompatibilities", "cpu", "memory",
        "containerDefinitions", "name", "image", "essential", "user",
        "readonlyRootFilesystem", "linuxParameters", "capabilities", "drop",
        "portMappings", "containerPort", "protocol", "environment", "value",
        "logConfiguration", "logDriver", "options", "awslogs-group",
        "awslogs-region", "awslogs-stream-prefix",
    ];
    for key in json_keys(&with_logs) {
        assert!(allowed_logs.contains(&key), "unexpected ECS key: {key}");
    }
    assert!(ecs::task_definition_json_with_logs(&app, "not-an-arn").is_err());

    assert_eq!(ecs::fargate_size(256), Ok((256, 512)));
    assert_eq!(ecs::fargate_size(1024), Ok((256, 1024)));
    assert_eq!(ecs::fargate_size(3000), Ok((512, 3072)));
    assert_eq!(ecs::fargate_size(6000), Ok((1024, 6144)));
    assert_eq!(ecs::fargate_size(12000), Ok((2048, 12288)));
    assert_eq!(ecs::fargate_size(30720), Ok((4096, 30720)));
    assert_eq!(ecs::fargate_size(30721), Err(DeployError::BadNumber("memory")));
    assert_eq!(ecs::fargate_size(40000), Err(DeployError::BadNumber("memory")));
    assert_eq!(ecs::task_definition_json(&notes().memory_mb(40000).unwrap()), Err(DeployError::BadNumber("memory")));
}

#[test]
fn oci_container_instance_matches_schema_keys_and_sizing() {
    let app = notes().port(9000).unwrap().health("/ready").unwrap().memory_mb(2048).unwrap();
    let json = oci_container::instance_json(&app);
    assert!(json.contains("\"dropCapabilities\": [\"ALL\"]"));
    assert!(!json.contains("\"drop\":"));
    let allowed = [
        "displayName", "shape", "shapeConfig", "ocpus", "memoryInGBs",
        "containerRestartPolicy", "containers", "imageUrl", "environmentVariables",
        "PORT", "securityContext", "securityContextType", "runAsUser", "runAsGroup",
        "isNonRootUserCheckEnabled", "isRootFileSystemReadonly", "capabilities",
        "dropCapabilities", "healthChecks", "healthCheckType", "port", "path",
        "intervalInSeconds", "timeoutInSeconds", "failureThreshold", "failureAction",
    ];
    for key in json_keys(&json) {
        assert!(allowed.contains(&key), "unexpected OCI key: {key}");
    }
    assert_eq!(oci_container::flex_size(256), (1, 1));
    assert_eq!(oci_container::flex_size(2048), (1, 2));
    assert_eq!(oci_container::flex_size(20000), (2, 20));
    assert_eq!(json, oci_container::instance_json(&app));
}

#[derive(Debug, PartialEq, Eq)]
struct WorkflowUsesStep {
    action: String,
    sha: String,
    version_comment: String,
    with_keys: Vec<String>,
}

/// Parses every `uses:` step and its nested `with:` input keys from a
/// generated GitHub Actions workflow YAML, asserting that every action is
/// pinned to a 40-character lowercase hex commit SHA with a `# v...` comment.
fn parse_workflow_uses_steps(yaml: &str) -> Vec<WorkflowUsesStep> {
    let lines: Vec<&str> = yaml.lines().collect();
    let mut steps = Vec::new();
    let mut i = 0;
    while i < lines.len() {
        let line = lines[i];
        let indent = line.len() - line.trim_start_matches(' ').len();
        let trimmed = line.trim_start_matches(' ');
        let uses_rhs = trimmed
            .strip_prefix("uses: ")
            .or_else(|| trimmed.strip_prefix("- uses: "));
        if let Some(rhs) = uses_rhs {
            let (action_ref, comment) = rhs
                .split_once(" # ")
                .unwrap_or_else(|| panic!("uses line missing `# v...` version comment: {line}"));
            let (action, sha) = action_ref
                .split_once('@')
                .unwrap_or_else(|| panic!("uses line missing `@<sha>`: {line}"));
            assert_eq!(sha.len(), 40, "expected 40-char commit SHA in `{line}`");
            assert!(
                sha.chars().all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase()),
                "SHA must be lowercase hex in `{line}`"
            );
            assert!(
                comment.starts_with('v')
                    && comment.len() > 1
                    && comment[1..].chars().all(|c| c.is_ascii_digit() || c == '.'),
                "expected `# v<semver>` comment in `{line}`"
            );

            let mut with_keys = Vec::new();
            let mut j = i + 1;
            let mut in_with_indent: Option<usize> = None;
            while j < lines.len() {
                let next = lines[j];
                if next.trim().is_empty() {
                    j += 1;
                    continue;
                }
                let next_indent = next.len() - next.trim_start_matches(' ').len();
                let next_trimmed = next.trim_start_matches(' ');
                if next_indent < indent || next_trimmed.starts_with("- ") {
                    break;
                }
                if let Some(with_indent) = in_with_indent {
                    if next_indent <= with_indent {
                        break;
                    }
                    let (key, _) = next_trimmed
                        .split_once(':')
                        .unwrap_or_else(|| panic!("expected `key: value` in `with:` block: {next}"));
                    with_keys.push(key.trim().to_string());
                } else if next_trimmed == "with:" && next_indent == indent {
                    in_with_indent = Some(next_indent);
                }
                j += 1;
            }

            steps.push(WorkflowUsesStep {
                action: action.to_string(),
                sha: sha.to_string(),
                version_comment: comment.to_string(),
                with_keys,
            });
            i = j;
            continue;
        }
        i += 1;
    }
    steps
}

fn allowed_action_inputs(action: &str) -> Option<&'static [&'static str]> {
    match action {
        "actions/checkout" => Some(&[
            "repository", "ref", "token", "persist-credentials", "path", "clean", "fetch-depth",
        ]),
        "google-github-actions/auth" => Some(&[
            "workload_identity_provider",
            "service_account",
            "audience",
            "token_format",
            "project_id",
            "create_credentials_file",
            "export_environment_variables",
        ]),
        "google-github-actions/setup-gcloud" => Some(&[
            "version",
            "project_id",
            "install_components",
            "cache",
        ]),
        "aws-actions/configure-aws-credentials" => Some(&[
            "role-to-assume",
            "aws-region",
            "role-session-name",
            "role-duration-seconds",
            "audience",
            "mask-aws-account-id",
        ]),
        "aws-actions/amazon-ecr-login" => Some(&[
            "registry-type",
            "registries",
            "mask-password",
            "skip-logout",
            "http-proxy",
        ]),
        "azure/login" => Some(&[
            "client-id",
            "tenant-id",
            "subscription-id",
            "enable-AzPSSession",
            "environment",
            "allow-no-subscriptions",
            "audience",
            "auth-type",
        ]),
        _ => None,
    }
}

#[test]
fn actions_workflows_pin_shas_validate_inputs_and_use_oidc() {
    let gcp = CiDeploy::new(
        notes().region("us-central1").unwrap(),
        "us-central1-docker.pkg.dev/demo-proj/apps",
        "projects/123456/locations/global/workloadIdentityPools/gh/providers/gh",
    )
    .unwrap()
    .target("deploy@demo-proj.iam.gserviceaccount.com")
    .unwrap();
    let aws = CiDeploy::new(
        notes().region("us-east-1").unwrap(),
        "123456789012.dkr.ecr.us-east-1.amazonaws.com",
        "arn:aws:iam::123456789012:role/github-deploy",
    )
    .unwrap()
    .target("prod-cluster")
    .unwrap();
    let azure = CiDeploy::new(
        notes().region("westeurope").unwrap(),
        "myregistry.azurecr.io",
        "00000000-0000-0000-0000-000000000000",
    )
    .unwrap()
    .target("rg-notes")
    .unwrap();

    let gcp_yaml = actions::gcp_workflow_yaml(&gcp);
    let aws_yaml = actions::aws_workflow_yaml(&aws);
    let azure_yaml = actions::azure_workflow_yaml(&azure);

    for yaml in [&gcp_yaml, &aws_yaml, &azure_yaml] {
        assert!(yaml.contains("permissions:\n  contents: read\n  id-token: write\n"), "{yaml}");
        assert!(yaml.contains("concurrency:\n  group: \"deploy-"), "{yaml}");
        assert!(yaml.contains("cancel-in-progress: false\n"), "{yaml}");
        assert!(yaml.contains("timeout-minutes: 15\n"), "{yaml}");
        assert!(yaml.contains("environment: \"production\"\n"), "{yaml}");
        assert!(!yaml.contains("secrets."), "workflow must not use static secrets:\n{yaml}");
        assert!(!yaml.contains("AWS_SECRET_ACCESS_KEY"), "{yaml}");
        assert!(!yaml.contains("AZURE_CREDENTIALS"), "{yaml}");

        let steps = parse_workflow_uses_steps(yaml);
        assert!(steps.len() >= 2, "expected at least 2 uses steps:\n{yaml}");
        for step in &steps {
            let allowed = allowed_action_inputs(&step.action)
                .unwrap_or_else(|| panic!("unexpected action `{}` in:\n{yaml}", step.action));
            for key in &step.with_keys {
                assert!(
                    allowed.contains(&key.as_str()),
                    "unexpected input `{key}` for `{}` in:\n{yaml}",
                    step.action
                );
            }
        }
    }

    let gcp_steps = parse_workflow_uses_steps(&gcp_yaml);
    assert_eq!(gcp_steps.len(), 3);
    assert_eq!(gcp_steps[0].action, "actions/checkout");
    assert_eq!(gcp_steps[1].action, "google-github-actions/auth");
    assert_eq!(gcp_steps[1].with_keys, vec!["workload_identity_provider", "service_account"]);
    assert_eq!(gcp_steps[2].action, "google-github-actions/setup-gcloud");
    assert!(gcp_yaml.contains("gcloud run deploy"));

    let aws_steps = parse_workflow_uses_steps(&aws_yaml);
    assert_eq!(aws_steps.len(), 3);
    assert_eq!(aws_steps[0].action, "actions/checkout");
    assert_eq!(aws_steps[1].action, "aws-actions/configure-aws-credentials");
    assert_eq!(aws_steps[1].with_keys, vec!["role-to-assume", "aws-region"]);
    assert_eq!(aws_steps[2].action, "aws-actions/amazon-ecr-login");
    assert!(aws_yaml.contains("ECS_CLUSTER: \"prod-cluster\""));
    assert!(aws_yaml.contains("aws ecs describe-services"));
    assert!(aws_yaml.contains("aws ecs describe-task-definition"));
    assert!(aws_yaml.contains("aws ecs register-task-definition"));
    assert!(aws_yaml.contains("--task-definition \"$NEW_TASK_DEF\""));
    assert!(!aws_yaml.contains("--force-new-deployment"));

    let azure_steps = parse_workflow_uses_steps(&azure_yaml);
    assert_eq!(azure_steps.len(), 2);
    assert_eq!(azure_steps[0].action, "actions/checkout");
    assert_eq!(azure_steps[1].action, "azure/login");
    assert_eq!(azure_steps[1].with_keys, vec!["client-id", "tenant-id", "subscription-id"]);
    assert!(azure_yaml.contains("az acr login"));
    assert!(azure_yaml.contains("az containerapp update"));
    assert!(azure_yaml.contains("AZURE_RESOURCE_GROUP: \"rg-notes\""));
}

#[test]
fn actions_rejects_unsafe_fields() {
    assert_eq!(
        CiDeploy::new(notes(), "", "role"),
        Err(DeployError::BadField("registry_host", "".into()))
    );
    assert_eq!(
        CiDeploy::new(notes(), "ghcr.io/a\"b", "role"),
        Err(DeployError::BadField("registry_host", "ghcr.io/a\"b".into()))
    );
    assert_eq!(
        CiDeploy::new(notes(), "ghcr.io/a\nb", "role"),
        Err(DeployError::BadField("registry_host", "ghcr.io/a\nb".into()))
    );
    assert_eq!(
        CiDeploy::new(notes(), "ghcr.io/a..b", "role"),
        Err(DeployError::BadField("registry_host", "ghcr.io/a..b".into()))
    );
    assert_eq!(
        CiDeploy::new(notes(), "ghcr.io/org", "role; rm -rf /"),
        Err(DeployError::BadField("role_or_provider", "role; rm -rf /".into()))
    );
    assert_eq!(
        CiDeploy::new(notes(), "ghcr.io/org", "role\ninjected: true"),
        Err(DeployError::BadField("role_or_provider", "role\ninjected: true".into()))
    );
    assert_eq!(
        CiDeploy::new(notes(), "ghcr.io/org", "${{ secrets.BAD }}"),
        Err(DeployError::BadField("role_or_provider", "${{ secrets.BAD }}".into()))
    );
    let base = CiDeploy::new(notes(), "ghcr.io/org", "role").unwrap();
    assert_eq!(
        base.clone().environment("prod\nname: evil"),
        Err(DeployError::BadField("environment", "prod\nname: evil".into()))
    );
    assert_eq!(
        base.clone().environment("prod\"evil"),
        Err(DeployError::BadField("environment", "prod\"evil".into()))
    );
    assert_eq!(
        base.clone().branch("main\x00"),
        Err(DeployError::BadField("branch", "main\x00".into()))
    );
    assert_eq!(
        base.clone().target("bad target"),
        Err(DeployError::BadField("target", "bad target".into()))
    );
}

#[test]
fn actions_workflows_are_deterministic_and_customizable() {
    let cfg = CiDeploy::new(
        notes().region("europe-west4").unwrap(),
        "europe-west4-docker.pkg.dev/demo/apps",
        "projects/1/locations/global/workloadIdentityPools/gh/providers/gh",
    )
    .unwrap()
    .environment("staging")
    .unwrap()
    .branch("release/v1")
    .unwrap();

    assert_eq!(actions::gcp_workflow_yaml(&cfg), actions::gcp_workflow_yaml(&cfg));
    assert_eq!(actions::aws_workflow_yaml(&cfg), actions::aws_workflow_yaml(&cfg));
    assert_eq!(actions::azure_workflow_yaml(&cfg), actions::azure_workflow_yaml(&cfg));

    let gcp = actions::gcp_workflow_yaml(&cfg);
    assert!(gcp.contains("      - \"release/v1\"\n"), "{gcp}");
    assert!(gcp.contains("environment: \"staging\"\n"), "{gcp}");
    assert!(gcp.contains("group: \"deploy-gcp-notes-staging\"\n"), "{gcp}");
    assert!(!gcp.contains("service_account:"), "{gcp}");
}
