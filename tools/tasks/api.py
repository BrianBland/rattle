# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""A small GitHub REST client: standard library only, a token when there is one, none when there is not.

The transport is one function, so a test can put a fake GitHub in its place and the real paging,
errors and headers still run. A client made `readonly` refuses everything but GET.
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"
VERSION = "2022-11-28"
PAGE = 100
MAX_PAGES = 100


class ApiError(Exception):
    def __init__(self, status, message, retry_after=None):
        super().__init__(f"HTTP {status}: {message}")
        self.status, self.message, self.retry_after = status, message, retry_after

    @property
    def limited(self):
        return self.status in (403, 429) and ("rate limit" in self.message.lower() or self.retry_after is not None)


def urllib_transport(method, url, headers, data):
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 (the URL is built here, from API)
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ApiError(0, f"the network failed: {e}") from e


class Client:
    def __init__(self, repo, token=None, transport=None, readonly=False):
        self.repo, self.token, self.readonly = repo, token, readonly
        self.transport = transport or urllib_transport

    @classmethod
    def from_env(cls, repo=None, readonly=False):
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or None
        return cls(repo or os.environ.get("GITHUB_REPOSITORY") or "rattle-foundation/rattle", token, readonly=readonly)

    def request(self, method, path, params=None, body=None):
        if self.readonly and method != "GET":
            raise ApiError(0, f"read-only client: refused {method} {path}")
        url = API + "/repos/" + self.repo + path if not path.startswith("/search") else API + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": VERSION, "User-Agent": "rattle-tasks"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        status, rh, raw = self.transport(method, url, headers, data)
        if status >= 400:
            try:
                message = json.loads(raw.decode("utf-8", "replace")).get("message", "")
            except (ValueError, AttributeError):
                message = raw[:200].decode("utf-8", "replace")
            lower = {k.lower(): v for k, v in (rh or {}).items()}
            raise ApiError(status, message, lower.get("retry-after"))
        return json.loads(raw.decode("utf-8")) if raw else None

    def get(self, path, **params):
        return self.request("GET", path, params or None)

    def post(self, path, body=None):
        return self.request("POST", path, None, body if body is not None else {})

    def patch(self, path, body):
        return self.request("PATCH", path, None, body)

    def delete(self, path, body=None):
        return self.request("DELETE", path, None, body)

    def paged(self, path, **params):
        """Every item of a list endpoint, page after page, until a page comes back short."""
        out = []
        for page in range(1, MAX_PAGES + 1):
            chunk = self.request("GET", path, {**params, "per_page": PAGE, "page": page})
            if isinstance(chunk, dict):          # search style: {"items": [...]}
                chunk = chunk.get("items", [])
            out += chunk
            if len(chunk) < PAGE:
                return out
        raise ApiError(0, f"{path}: more than {MAX_PAGES * PAGE} items; refusing to read on")

    def count(self, query):
        """How many issues or pull requests match a search; one request."""
        r = self.request("GET", "/search/issues", {"q": f"repo:{self.repo} {query}", "per_page": 1})
        return int(r.get("total_count", 0))
