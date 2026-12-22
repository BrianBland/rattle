//! Google Cloud Secret Manager client.
//!
//! Owns: `GcpConfig` and `GcpClient`, implementing `access_secret_version`
//! (`GET /v1/projects/{project}/secrets/{name}/versions/{version}:access`)
//! with Bearer authentication and Base64 decoding of `payload.data`.

use crate::base64;
use crate::error::Error;
use crate::secret::{validate_endpoint, validate_segment, validate_token, SecretValue};
use crate::send_request;
use client::request::Request;
use client::Options;
use std::fmt;

/// Connection and authentication settings for Google Cloud Secret Manager.
#[derive(Clone)]
pub struct GcpConfig {
    /// Endpoint URL (`"https://secretmanager.googleapis.com"` or loopback `"http://127.0.0.1:8080"`).
    pub endpoint: String,
    /// Google Cloud project ID or number.
    pub project: String,
    /// OAuth 2.0 Bearer access token. Never printed in `Debug`.
    bearer_token: String,
}

impl GcpConfig {
    pub fn new(endpoint: &str, project: &str, bearer_token: &str) -> GcpConfig {
        GcpConfig {
            endpoint: endpoint.to_string(),
            project: project.to_string(),
            bearer_token: bearer_token.to_string(),
        }
    }
}

impl fmt::Debug for GcpConfig {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("GcpConfig")
            .field("endpoint", &self.endpoint)
            .field("project", &self.project)
            .field("bearer_token", &"[redacted]")
            .finish()
    }
}

/// Client for Google Cloud Secret Manager.
#[derive(Debug)]
pub struct GcpClient {
    config: GcpConfig,
    options: Options,
}

impl GcpClient {
    pub fn new(config: GcpConfig) -> GcpClient {
        GcpClient { config, options: Options::default() }
    }

    pub fn with_options(config: GcpConfig, options: Options) -> GcpClient {
        GcpClient { config, options }
    }

    /// Reads a secret version via
    /// `GET /v1/projects/{project}/secrets/{name}/versions/{version}:access`.
    pub fn access_secret_version(&self, name: &str, version: &str) -> Result<SecretValue, Error> {
        validate_endpoint(&self.config.endpoint)?;
        validate_segment(&self.config.project, "project")?;
        validate_segment(name, "secret name")?;
        validate_segment(version, "secret version")?;
        validate_token(&self.config.bearer_token)?;

        let url = format!(
            "{}/v1/projects/{}/secrets/{}/versions/{}:access",
            self.config.endpoint, self.config.project, name, version
        );
        let auth = format!("Bearer {}", self.config.bearer_token);
        let request = Request::new("GET", &url)
            .map_err(|_| Error::BadInput("could not build GCP request URL"))?
            .header("Authorization", &auth)
            .map_err(|_| Error::BadInput("invalid Authorization header"))?;

        let response = send_request(&request, &self.options)?;
        let text = std::str::from_utf8(&response.body)
            .map_err(|_| Error::Json("response body is not valid UTF-8"))?;
        let doc = json::decode(text).map_err(|_| Error::Json("malformed JSON response"))?;
        let encoded = doc
            .get("payload")
            .and_then(|p| p.get("data"))
            .and_then(|d| d.as_str())
            .ok_or(Error::Json("missing payload.data string"))?;
        let decoded = base64::decode(encoded)?;
        SecretValue::new(decoded)
    }
}
