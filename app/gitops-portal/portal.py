#!/usr/bin/env python3
"""GitOps Self-Service Portal.

A tiny, dependency-free web UI that opens a merge request in the GitLab
sandbox project for the Stategraph/Cafe Lab exercise.  The backend uses a
project-scoped GitLab project access token (Developer role) and never exposes
that token to the browser.  Every request is recorded in SQLite on /data and
printed as a JSON audit line. Authentication is delegated to Authentik via
OIDC (authorization code flow); the signed session cookie provides the actor.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import sqlite3
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

API_URL = os.environ.get("PORTAL_GITLAB_API", "https://192.168.93.10/gitlab/api/v4").rstrip("/")
PROJECT_ID = os.environ.get("PORTAL_PROJECT_ID", "5")
TOKEN = os.environ.get("PORTAL_GITLAB_TOKEN", "")
GITHUB_API = os.environ.get("PORTAL_GITHUB_API", "https://api.github.com").rstrip("/")
GITHUB_REPO = os.environ.get("PORTAL_GITHUB_REPO", "ondrejnr/k3s-gitops")
GITHUB_TOKEN = os.environ.get("PORTAL_GITHUB_TOKEN", "")
GITHUB_BASE_BRANCH = os.environ.get("PORTAL_GITHUB_BASE_BRANCH", "main")
AUDIT_DB = os.environ.get("PORTAL_AUDIT_DB", "/data/audit.db")
LISTEN = os.environ.get("PORTAL_LISTEN", "0.0.0.0:8080")
BRANCH_PREFIX = os.environ.get("PORTAL_BRANCH_PREFIX", "portal")

TEMPLATES = [
    {
        "id": "release-v3",
        "name": "Vydať menu v3",
        "kicker": "Release",
        "description": "Nastaví lab_revision na v3 a spustí Stategraph plan + Conftest. Ideálne pre novú verziu menu.",
        "operation": "set_revision",
        "version": "v3",
        "file": "stategraph-lab/main.tf",
        "icon": "rocket",
        "accent": "green",
        "tags": ["lab_revision", "Stategraph"],
        "fields": [],
    },
    {
        "id": "rollback-v2",
        "name": "Rollback na v2",
        "kicker": "Rollback",
        "description": "Vráti lab_revision na predchádzajúcu verziu v2 cez rovnaký MR a schvaľovací proces.",
        "operation": "set_revision",
        "version": "v2",
        "file": "stategraph-lab/main.tf",
        "icon": "undo",
        "accent": "blue",
        "tags": ["lab_revision", "Rollback"],
        "fields": [],
    },
    {
        "id": "add-menu",
        "name": "Menu resource a prefix",
        "kicker": "Terraform",
        "description": "Nastaví prefix random_pet.menu (lab-menu / lab-cafe / lab-special). Ak resource chýba, pridá ho aj s output menu_id.",
        "operation": "set_menu_resource",
        "file": "stategraph-lab/main.tf",
        "icon": "sparkles",
        "accent": "violet",
        "tags": ["random_pet", "output"],
        "fields": [
            {
                "name": "prefix",
                "label": "Prefix resource",
                "type": "select",
                "options": ["lab-menu", "lab-cafe", "lab-special"],
                "default": "lab-menu",
            }
        ],
    },
    {
        "id": "policy-guard",
        "name": "Ochrana dĺžky názvu",
        "kicker": "Policy",
        "description": "Pridá Rego pravidlo random_pet.length <= 4 a Terraform output, takže Stategraph spustí plan + Conftest.",
        "operation": "add_policy_guard",
        "file": "policy/main.rego + stategraph-lab/main.tf",
        "icon": "shield",
        "accent": "amber",
        "tags": ["Rego", "Conftest"],
        "fields": [],
    },
    {
        "id": "release-v4",
        "name": "Vydať menu v4",
        "kicker": "Release",
        "description": "Nastaví lab_revision na v4 a spustí Stategraph plan + Conftest cez rovnaký schvaľovací proces ako v3.",
        "operation": "set_revision",
        "version": "v4",
        "file": "stategraph-lab/main.tf",
        "icon": "rocket",
        "accent": "green",
        "tags": ["lab_revision", "Stategraph"],
        "fields": [],
    },
    {
        "id": "rollback-v1",
        "name": "Rollback na v1",
        "kicker": "Rollback",
        "description": "Vráti lab_revision na základnú verziu v1 cez merge request s planom a policy kontrolou.",
        "operation": "set_revision",
        "version": "v1",
        "file": "stategraph-lab/main.tf",
        "icon": "undo",
        "accent": "blue",
        "tags": ["lab_revision", "Rollback"],
        "fields": [],
    },
    {
        "id": "release-channel",
        "name": "Kanál vydania",
        "kicker": "Konfigurácia",
        "description": "Nastaví channel (dev / staging / prod) v terraform_data.app_config.input. In-place update bez nahradenia resource.",
        "operation": "set_app_channel",
        "file": "stategraph-lab/main.tf",
        "icon": "tag",
        "accent": "violet",
        "tags": ["app_config", "in-place"],
        "fields": [
            {
                "name": "channel",
                "label": "Kanál",
                "type": "select",
                "options": ["dev", "staging", "prod"],
                "default": "dev",
            }
        ],
    },
    {
        "id": "release-note",
        "name": "Poznámka k vydaniu",
        "kicker": "Konfigurácia",
        "description": "Pridá alebo upraví release_note v terraform_data.app_config.input. Vhodné na krátky popis zmeny v pláne.",
        "operation": "set_release_note",
        "file": "stategraph-lab/main.tf",
        "icon": "note",
        "accent": "blue",
        "tags": ["app_config", "in-place"],
        "fields": [
            {
                "name": "note",
                "label": "Poznámka (3–80 znakov)",
                "type": "text",
                "default": "",
                "placeholder": "napr. jesenne-menu-2026",
                "maxlength": 80,
            }
        ],
    },
    {
        "id": "menu-item",
        "name": "Položka menu",
        "kicker": "Dáta",
        "description": "Vytvorí alebo upraví terraform_data.menu_item (názov, kategória, cena). Existujúcu položku mení in-place.",
        "operation": "set_menu_item",
        "file": "stategraph-lab/main.tf",
        "icon": "sparkles",
        "accent": "green",
        "tags": ["terraform_data", "upsert"],
        "fields": [
            {
                "name": "item_name",
                "label": "Názov položky",
                "type": "text",
                "default": "",
                "placeholder": "napr. Latte",
                "maxlength": 40,
            },
            {
                "name": "category",
                "label": "Kategória",
                "type": "select",
                "options": ["coffee", "tea", "dessert", "food"],
                "default": "coffee",
            },
            {
                "name": "price",
                "label": "Cena (EUR)",
                "type": "number",
                "default": "3.50",
                "min": "0.50",
                "max": "99.99",
                "step": "0.01",
            },
        ],
    },
    {
        "id": "menu-file",
        "name": "Vygenerovať menu.txt",
        "kicker": "Súbor",
        "description": "Pridá provider local a resource local_file.menu, ktorý vygeneruje menu.txt s aktuálnou lab_revision. Create-only.",
        "operation": "set_local_menu_file",
        "file": "stategraph-lab/main.tf",
        "icon": "file",
        "accent": "amber",
        "tags": ["local_file", "provider"],
        "fields": [],
    },
    {
        "id": "policy-blast-radius",
        "name": "Limit počtu zmien",
        "kicker": "Policy",
        "description": "Pridá Rego pravidlo, ktoré zablokuje plán s viac ako 5 zmenenými resource a Terraform output pre spustenie workflow.",
        "operation": "add_policy_blast_radius",
        "file": "policy/main.rego + stategraph-lab/main.tf",
        "icon": "shield",
        "accent": "amber",
        "tags": ["Rego", "Conftest"],
        "fields": [],
    },
    {
        "id": "policy-menu-prefix",
        "name": "Allowlist prefixov menu",
        "kicker": "Policy",
        "description": "Obmedzí prefix random_pet.menu na lab-menu / lab-cafe / lab-special a pridá output pre Stategraph workflow.",
        "operation": "add_policy_menu_prefix",
        "file": "policy/main.rego + stategraph-lab/main.tf",
        "icon": "shield",
        "accent": "amber",
        "tags": ["Rego", "Conftest"],
        "fields": [],
    },
    {
        "id": "cafe-release-v3",
        "name": "Cafe Lab: menu v3",
        "kicker": "Cafe Lab · Terraform",
        "description": "Nastaví lab_revision na v3 v cafe-lab/main.tf. Stategraph spustí plan a cafe politiku cez GitLab MR.",
        "operation": "set_revision",
        "target": "cafe-lab",
        "provider": "gitlab",
        "version": "v3",
        "file": "cafe-lab/main.tf",
        "icon": "rocket",
        "accent": "green",
        "tags": ["Cafe Lab", "Stategraph"],
        "fields": [],
    },
    {
        "id": "cafe-rollback-v2",
        "name": "Cafe Lab: rollback v2",
        "kicker": "Cafe Lab · Rollback",
        "description": "Vráti lab_revision v cafe-lab/main.tf na v2 cez Stategraph plan, cafe politiku a GitLab MR.",
        "operation": "set_revision",
        "target": "cafe-lab",
        "provider": "gitlab",
        "version": "v2",
        "file": "cafe-lab/main.tf",
        "icon": "undo",
        "accent": "blue",
        "tags": ["Cafe Lab", "Rollback"],
        "fields": [],
    },
    {
        "id": "flux-cafe-release-v3",
        "name": "Flux: Cafe Lab menu v3",
        "kicker": "Flux · GitHub PR",
        "description": "Vytvorí GitHub PR, ktorý zmení revision v Cafe Lab ConfigMape na v3. Po merge Flux nasadí zmenu do klastra.",
        "operation": "set_flux_revision",
        "target": "flux-cafe-lab",
        "provider": "github",
        "version": "v3",
        "file": "clusters/k3s-lab/cafe-lab/configmap.yaml",
        "icon": "flux",
        "accent": "green",
        "tags": ["Flux", "GitHub PR"],
        "fields": [],
    },
    {
        "id": "flux-cafe-rollback-v2",
        "name": "Flux: Cafe Lab rollback v2",
        "kicker": "Flux · Rollback",
        "description": "Vytvorí GitHub PR, ktorý vráti revision v Cafe Lab ConfigMape na v2. Po merge Flux nasadí rollback.",
        "operation": "set_flux_revision",
        "target": "flux-cafe-lab",
        "provider": "github",
        "version": "v2",
        "file": "clusters/k3s-lab/cafe-lab/configmap.yaml",
        "icon": "undo",
        "accent": "blue",
        "tags": ["Flux", "Rollback"],
        "fields": [],
    },
]
TEMPLATES_BY_ID = {t["id"]: t for t in TEMPLATES}
MENU_RESOURCE_PREFIXES = ["lab-menu", "lab-cafe", "lab-special"]
MENU_ITEM_CATEGORIES = ["coffee", "tea", "dessert", "food"]
RELEASE_CHANNELS = ["dev", "staging", "prod"]
POLICY_GUARD_MARKER = "portal-template: random-pet-length-guard"
BLAST_RADIUS_MARKER = "portal-template: blast-radius-guard"
MENU_PREFIX_MARKER = "portal-template: menu-prefix-guard"
RELEASE_NOTE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._:-]{2,79}$")
MENU_ITEM_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{1,39}$")
PRICE_RE = re.compile(r"^\d{1,2}(?:\.\d{1,2})?$")
FLUX_MENU_VERSIONS = ["v1", "v2", "v3", "v4"]
FLUX_REVISION_RE = re.compile(r"^([ \t]*revision:[ \t]*)(v\d+)([ \t]*)$", re.MULTILINE)

OIDC_ISSUER = os.environ.get("PORTAL_OIDC_ISSUER", "https://192.168.93.10/auth/application/o/gitops-portal/")
OIDC_CLIENT_ID = os.environ.get("PORTAL_OIDC_CLIENT_ID", "")
OIDC_CLIENT_SECRET = os.environ.get("PORTAL_OIDC_CLIENT_SECRET", "")
SESSION_SECRET = os.environ.get("PORTAL_SESSION_SECRET", "")
BASE_URL = os.environ.get("PORTAL_BASE_URL", "https://192.168.93.10/portal").rstrip("/")
BASE_PATH = urllib.parse.urlparse(BASE_URL).path.rstrip("/") or ""
OIDC_CALLBACK = BASE_URL + "/oauth2/callback"
SESSION_TTL = 12 * 3600
OIDC_STATE_TTL = 600

# Only members of this Authentik group may use the portal. Authentik enforces
# the application policy; this is defence in depth when the claim is present.
ALLOWED_GROUP = "labops-sso-admins"

CHANGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{2,59}$")
SLUG_RE = re.compile(r"[^a-z0-9]+")


class PortalError(Exception):
    """Unexpected portal/GitLab failure safe to show to the user."""


class AuditStore:
    def __init__(self, path: str) -> None:
        self.path = path
        self.lock = threading.Lock()
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=5)
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    client_ip TEXT NOT NULL,
                    action TEXT NOT NULL,
                    target TEXT NOT NULL,
                    change_name TEXT NOT NULL,
                    menu_version TEXT NOT NULL,
                    status TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    branch TEXT NOT NULL DEFAULT '',
                    mr_iid INTEGER,
                    mr_url TEXT NOT NULL DEFAULT ''
                )
                """
            )
            columns = [row[1] for row in conn.execute("PRAGMA table_info(audit)")]
            if "template_id" not in columns:
                conn.execute("ALTER TABLE audit ADD COLUMN template_id TEXT NOT NULL DEFAULT ''")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS apply_requests (
                    mr_iid INTEGER PRIMARY KEY,
                    branch TEXT NOT NULL DEFAULT '',
                    requested_at TEXT NOT NULL,
                    state TEXT NOT NULL DEFAULT 'requested'
                )
                """
            )
            conn.commit()
        finally:
            conn.close()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=5)
        conn.row_factory = sqlite3.Row
        return conn

    def record(self, entry: dict) -> int:
        with self.lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """
                    INSERT INTO audit
                        (ts, actor, client_ip, action, target, template_id, change_name, menu_version,
                         status, detail, branch, mr_iid, mr_url)
                    VALUES (:ts, :actor, :client_ip, :action, :target, :template_id, :change_name, :menu_version,
                            :status, :detail, :branch, :mr_iid, :mr_url)
                    """,
                    entry,
                )
                conn.commit()
                return int(cur.lastrowid)
            finally:
                conn.close()

    def recent(self, limit: int = 20) -> list[dict]:
        with self.lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def stats(self) -> dict:
        with self.lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT COUNT(*) AS total, "
                    "COALESCE(SUM(CASE WHEN status = 'success' THEN 1 ELSE 0 END), 0) AS success, "
                    "COALESCE(SUM(CASE WHEN status = 'error' THEN 1 ELSE 0 END), 0) AS error FROM audit"
                ).fetchone()
                return {"total": row["total"], "success": row["success"], "error": row["error"]}
            finally:
                conn.close()

    def apply_state(self, mr_iid: int) -> dict | None:
        with self.lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT * FROM apply_requests WHERE mr_iid = ?", (int(mr_iid),)
                ).fetchone()
                return dict(row) if row else None
            finally:
                conn.close()

    def mark_apply_requested(self, mr_iid: int, branch: str, state: str = "requested") -> None:
        with self.lock:
            conn = self._connect()
            try:
                conn.execute(
                    "INSERT OR IGNORE INTO apply_requests (mr_iid, branch, requested_at, state) "
                    "VALUES (?, ?, ?, ?)",
                    (int(mr_iid), branch, utc_now(), state),
                )
                conn.commit()
            finally:
                conn.close()

    def update_apply_state(self, mr_iid: int, state: str) -> None:
        with self.lock:
            conn = self._connect()
            try:
                conn.execute(
                    "UPDATE apply_requests SET state = ? WHERE mr_iid = ?", (state, int(mr_iid))
                )
                conn.commit()
            finally:
                conn.close()

    def pending_apply_requests(self) -> list[dict]:
        with self.lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT * FROM apply_requests WHERE state = 'requested' ORDER BY mr_iid"
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()


class GitLabClient:
    def __init__(self, api_url: str, project_id: str, token: str) -> None:
        self.api_url = api_url
        self.project_id = project_id
        self.token = token
        # urllib uses SSL_CERT_FILE from the environment when present.
        self.context = ssl.create_default_context()

    def _url(self, path: str) -> str:
        return f"{self.api_url}/projects/{self.project_id}/{path.lstrip('/')}"

    def _request(self, method: str, path: str, payload: dict | None = None) -> dict:
        data = json.dumps(payload).encode() if payload is not None else None
        headers = {"PRIVATE-TOKEN": self.token, "Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self._url(path), data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, context=self.context, timeout=20) as resp:
                body = resp.read().decode()
                return json.loads(body) if body else {}
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:400]
            try:
                detail = json.loads(detail).get("message", detail)
            except Exception:
                pass
            raise PortalError(f"GitLab API {method} {path} failed (HTTP {exc.code}): {detail}") from exc
        except urllib.error.URLError as exc:
            raise PortalError(f"GitLab API unavailable: {exc.reason}") from exc

    def get_file(self, file_path: str, ref: str = "main") -> str:
        encoded = urllib.parse.quote(file_path, safe="")
        data = self._request("GET", f"repository/files/{encoded}?ref={urllib.parse.quote(ref)}")
        return base64.b64decode(data["content"]).decode()

    def create_branch(self, branch: str, ref: str = "main") -> None:
        self._request("POST", "repository/branches", {"branch": branch, "ref": ref})

    def commit_files(self, branch: str, files: dict[str, str], message: str) -> dict:
        actions = [
            {"action": "update", "file_path": file_path, "content": content}
            for file_path, content in files.items()
        ]
        return self._request(
            "POST",
            "repository/commits",
            {"branch": branch, "commit_message": message, "actions": actions},
        )

    def commit_file(self, branch: str, file_path: str, content: str, message: str) -> dict:
        return self.commit_files(branch, {file_path: content}, message)

    def create_merge_request(self, source: str, title: str, description: str) -> dict:
        return self._request(
            "POST",
            "merge_requests",
            {
                "source_branch": source,
                "target_branch": "main",
                "title": title,
                "description": description,
                # Keep the branch so Stategraph can still fetch it if the MR
                # is merged while a plan job is still starting.
                "remove_source_branch": False,
            },
        )

    def delete_branch(self, branch: str) -> None:
        try:
            self._request("DELETE", f"repository/branches/{urllib.parse.quote(branch, safe='')}")
        except PortalError:
            pass

    def list_open_merge_requests(self) -> list[dict]:
        data = self._request("GET", "merge_requests?state=opened&per_page=100")
        return data if isinstance(data, list) else []

    def get_merge_request(self, iid: int) -> dict:
        data = self._request("GET", f"merge_requests/{int(iid)}")
        return data if isinstance(data, dict) else {}

    def branch_exists(self, branch: str) -> bool:
        try:
            self._request("GET", f"repository/branches/{urllib.parse.quote(branch, safe='')}")
            return True
        except PortalError:
            return False

    def get_commit_statuses(self, sha: str) -> list[dict]:
        if not sha:
            return []
        data = self._request(
            "GET", f"repository/commits/{urllib.parse.quote(sha, safe='')}/statuses?per_page=50&all=true"
        )
        return data if isinstance(data, list) else []

    def create_merge_request_note(self, iid: int, body: str) -> dict:
        return self._request("POST", f"merge_requests/{int(iid)}/notes", {"body": body})


class GitHubClient:
    def __init__(self, api_url: str, repo: str, token: str, base_branch: str = "main") -> None:
        self.api_url = api_url.rstrip("/")
        self.repo = repo
        self.token = token
        self.base_branch = base_branch
        self.context = ssl.create_default_context()

    @property
    def enabled(self) -> bool:
        return bool(self.token and self.repo)

    def _request(self, method: str, path: str, payload: dict | None = None) -> dict:
        if not self.token:
            raise PortalError("Chýba PORTAL_GITHUB_TOKEN.")
        data = json.dumps(payload).encode() if payload is not None else None
        headers = {
            "Authorization": "Bearer " + self.token,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if data is not None:
            headers["Content-Type"] = "application/json"
        url = self.api_url + "/repos/" + self.repo + "/" + path.lstrip("/")
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, context=self.context, timeout=20) as resp:
                body = resp.read().decode()
                return json.loads(body) if body else {}
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:400]
            try:
                detail = json.loads(detail).get("message", detail)
            except Exception:
                pass
            raise PortalError(f"GitHub API {method} {path} failed (HTTP {exc.code}): {detail}") from exc
        except urllib.error.URLError as exc:
            raise PortalError(f"GitHub API unavailable: {exc.reason}") from exc

    def get_file(self, file_path: str, ref: str | None = None) -> str:
        branch = ref or self.base_branch
        data = self._request(
            "GET",
            "contents/" + urllib.parse.quote(file_path, safe="") + "?ref=" + urllib.parse.quote(branch),
        )
        if isinstance(data, dict) and data.get("encoding") == "base64" and "content" in data:
            return base64.b64decode(data["content"]).decode()
        raise PortalError("GitHub contents API nevrátil base64 obsah.")

    def get_branch_head(self, branch: str) -> str:
        data = self._request("GET", "branches/" + urllib.parse.quote(branch, safe=""))
        sha = str((data.get("commit") or {}).get("sha", "")) if isinstance(data, dict) else ""
        if not sha:
            raise PortalError("GitHub vetva nemá SHA.")
        return sha

    def create_branch(self, branch: str, ref: str | None = None) -> None:
        source = ref or self.base_branch
        sha = self.get_branch_head(source)
        self._request("POST", "git/refs", {"ref": "refs/heads/" + branch, "sha": sha})

    def commit_files(self, branch: str, files: dict[str, str], message: str) -> dict:
        head_sha = self.get_branch_head(branch)
        commit = self._request("GET", "git/commits/" + head_sha)
        tree_sha = str((commit.get("tree") or {}).get("sha", "")) if isinstance(commit, dict) else ""
        if not tree_sha:
            raise PortalError("GitHub commit nemá tree SHA.")
        entries = []
        for file_path, content in files.items():
            blob = self._request("POST", "git/blobs", {"content": content, "encoding": "utf-8"})
            entries.append({"path": file_path, "mode": "100644", "type": "blob", "sha": blob["sha"]})
        new_tree = self._request("POST", "git/trees", {"base_tree": tree_sha, "tree": entries})
        new_commit = self._request(
            "POST",
            "git/commits",
            {"message": message, "tree": new_tree["sha"], "parents": [head_sha]},
        )
        self._request("PATCH", "git/refs/heads/" + urllib.parse.quote(branch, safe="/"), {"sha": new_commit["sha"]})
        return {"id": new_commit["sha"], "short_id": new_commit["sha"][:8]}

    def create_pull_request(self, branch: str, title: str, body: str) -> dict:
        return self._request(
            "POST",
            "pulls",
            {"head": branch, "base": self.base_branch, "title": title, "body": body},
        )

    def list_open_pull_requests(self) -> list[dict]:
        data = self._request("GET", "pulls?state=open&per_page=100")
        return data if isinstance(data, list) else []


APPLY_CHECK_NAME = "stategraph apply"
PLAN_CHECK_NAME = "terrateam_job"
AUTO_APPLY_INTERVAL = int(os.environ.get("PORTAL_AUTO_APPLY_INTERVAL", "20"))


def apply_gate_state(statuses: list[dict]) -> str:
    """Classify Stategraph checks for a commit: needs_apply/done/failed/not_ready."""
    latest: dict[str, str] = {}
    for status in statuses:
        name = status.get("name")
        if name and name not in latest:
            latest[name] = str(status.get("status", ""))
    apply_status = latest.get(APPLY_CHECK_NAME, "")
    if apply_status == "success":
        return "done"
    if apply_status in ("failed", "canceled"):
        return "failed"
    if latest.get(PLAN_CHECK_NAME) == "success" and apply_status in ("", "pending"):
        return "needs_apply"
    return "not_ready"


def _auto_log(event: str, **fields) -> None:
    sys.stdout.write(json.dumps({"ts": utc_now(), "component": "gitops-portal", "event": event, **fields}) + "\n")
    sys.stdout.flush()


def _cleanup_merged_branch(gitlab: GitLabClient, branch: str) -> None:
    if branch.startswith(BRANCH_PREFIX + "/"):
        gitlab.delete_branch(branch)


def auto_apply_once(store: AuditStore, gitlab: GitLabClient) -> None:
    """Complete Stategraph apply for merged portal MRs whose plan is green.

    The human merge in GitLab is the approval. Stategraph still requires an
    explicit `stategraph apply` comment; the portal posts it as `project_5_bot`
    so the external check does not stay Pending after merge.
    """
    for req in store.pending_apply_requests():
        try:
            mr = gitlab.get_merge_request(req["mr_iid"])
            state = apply_gate_state(gitlab.get_commit_statuses(str(mr.get("sha", ""))))
            if state == "done":
                _cleanup_merged_branch(gitlab, req.get("branch", ""))
                store.update_apply_state(req["mr_iid"], "done")
                _auto_log("apply_completed", mr_iid=req["mr_iid"])
            elif state == "failed":
                store.update_apply_state(req["mr_iid"], "failed")
                _auto_log("apply_failed", mr_iid=req["mr_iid"])
        except PortalError as exc:
            _auto_log("apply_poll_error", mr_iid=req.get("mr_iid"), detail=str(exc))

    for row in store.recent(50):
        if row.get("action") != "create_mr" or row.get("status") != "success" or not row.get("mr_iid"):
            continue
        iid = int(row["mr_iid"])
        if store.apply_state(iid) is not None:
            continue
        try:
            mr = gitlab.get_merge_request(iid)
            if mr.get("state") != "merged":
                continue
            branch = row.get("branch") or str(mr.get("source_branch", ""))
            gate = apply_gate_state(gitlab.get_commit_statuses(str(mr.get("sha", ""))))
            if gate == "needs_apply":
                if not branch.startswith(BRANCH_PREFIX + "/") or not gitlab.branch_exists(branch):
                    store.mark_apply_requested(iid, branch, "skipped")
                    _auto_log("apply_skipped", mr_iid=iid, reason="source branch missing")
                    continue
                gitlab.create_merge_request_note(iid, "stategraph apply")
                store.mark_apply_requested(iid, branch, "requested")
                store.record({
                    "ts": utc_now(), "actor": "gitops-portal", "client_ip": "",
                    "action": "stategraph_apply", "target": row.get("target", "stategraph-lab"),
                    "template_id": row.get("template_id", ""), "change_name": row.get("change_name", ""),
                    "menu_version": row.get("menu_version", ""), "status": "success",
                    "detail": f"MR !{iid}: po merge odoslané 'stategraph apply' (plan bol zelený)",
                    "branch": branch, "mr_iid": iid, "mr_url": row.get("mr_url", ""),
                })
                _auto_log("apply_requested", mr_iid=iid, branch=branch)
            elif gate == "done":
                store.mark_apply_requested(iid, branch, "done")
                _cleanup_merged_branch(gitlab, branch)
            elif gate == "failed":
                store.mark_apply_requested(iid, branch, "failed")
        except PortalError as exc:
            _auto_log("auto_apply_error", mr_iid=iid, detail=str(exc))


def auto_apply_loop(store: AuditStore, gitlab: GitLabClient, stop_event: threading.Event) -> None:
    while not stop_event.is_set():
        try:
            auto_apply_once(store, gitlab)
        except Exception as exc:  # noqa: BLE001 - background loop must stay alive
            _auto_log("auto_apply_loop_error", detail=f"{type(exc).__name__}: {exc}")
        if stop_event.wait(AUTO_APPLY_INTERVAL):
            return


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64url(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sign_json(payload: dict, secret: str) -> str:
    data = _b64url(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
    sig = _b64url(hmac.new(secret.encode(), data.encode(), hashlib.sha256).digest())
    return data + "." + sig


def verify_json(value: str, secret: str) -> dict | None:
    if not value or not secret or "." not in value:
        return None
    data, sig = value.rsplit(".", 1)
    expected = _b64url(hmac.new(secret.encode(), data.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        obj = json.loads(_unb64url(data).decode())
    except Exception:
        return None
    if not isinstance(obj, dict) or int(obj.get("exp", 0)) < int(time.time()):
        return None
    return obj


def decode_jwt_payload(token: str) -> dict:
    try:
        parts = token.split(".")
        if len(parts) < 2:
            raise ValueError("not a JWT")
        return json.loads(_unb64url(parts[1]).decode())
    except Exception as exc:
        raise PortalError("Neplatný id_token z Authentiku.") from exc


class OIDCClient:
    """Minimal Authentik OIDC (authorization code) client with stdlib only."""

    def __init__(self, issuer: str, client_id: str, client_secret: str) -> None:
        self.issuer = issuer.rstrip("/")
        self.client_id = client_id
        self.client_secret = client_secret
        self.context = ssl.create_default_context()
        self.discovery: dict | None = None
        self.lock = threading.Lock()

    def get_discovery(self) -> dict:
        if self.discovery is not None:
            return self.discovery
        with self.lock:
            if self.discovery is not None:
                return self.discovery
            url = self.issuer + "/.well-known/openid-configuration"
            try:
                with urllib.request.urlopen(url, context=self.context, timeout=10) as resp:
                    data = json.loads(resp.read().decode())
            except urllib.error.URLError as exc:
                raise PortalError(f"Authentik OIDC discovery zlyhalo: {exc.reason}") from exc
            for key in ("authorization_endpoint", "token_endpoint", "userinfo_endpoint"):
                if not data.get(key):
                    raise PortalError(f"OIDC discovery neobsahuje {key}.")
            self.discovery = data
            return data

    def authorization_url(self, state: str, nonce: str) -> str:
        disco = self.get_discovery()
        params = {
            "response_type": "code",
            "client_id": self.client_id,
            "redirect_uri": OIDC_CALLBACK,
            "scope": "openid profile email",
            "state": state,
            "nonce": nonce,
        }
        return disco["authorization_endpoint"] + "?" + urllib.parse.urlencode(params)

    def exchange_code(self, code: str) -> dict:
        disco = self.get_discovery()
        data = urllib.parse.urlencode(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": OIDC_CALLBACK,
                "client_id": self.client_id,
                "client_secret": self.client_secret,
            }
        ).encode()
        req = urllib.request.Request(
            disco["token_endpoint"],
            data=data,
            method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, context=self.context, timeout=15) as resp:
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:300]
            raise PortalError(f"OIDC token endpoint HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise PortalError(f"OIDC token endpoint unavailable: {exc.reason}") from exc

    def userinfo(self, access_token: str) -> dict:
        disco = self.get_discovery()
        req = urllib.request.Request(
            disco["userinfo_endpoint"],
            headers={"Authorization": "Bearer " + access_token, "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, context=self.context, timeout=15) as resp:
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError as exc:
            raise PortalError(f"OIDC userinfo HTTP {exc.code}") from exc
        except urllib.error.URLError as exc:
            raise PortalError(f"OIDC userinfo unavailable: {exc.reason}") from exc

    def validate_id_token(self, id_token: str, nonce: str) -> dict:
        claims = decode_jwt_payload(id_token)
        issuer = str(claims.get("iss", "")).rstrip("/")
        if issuer != self.issuer:
            raise PortalError("id_token issuer nesedí.")
        aud = claims.get("aud")
        if isinstance(aud, list):
            aud_ok = self.client_id in aud
        else:
            aud_ok = aud == self.client_id
        if not aud_ok:
            raise PortalError("id_token audience nesedí.")
        if int(claims.get("exp", 0)) < int(time.time()) - 30:
            raise PortalError("id_token expiroval.")
        if not nonce or claims.get("nonce") != nonce:
            raise PortalError("id_token nonce nesedí.")
        if not claims.get("sub"):
            raise PortalError("id_token neobsahuje sub.")
        return claims

    def end_session_url(self) -> str:
        try:
            disco = self.get_discovery()
            url = disco.get("end_session_endpoint", "")
            if url:
                return url + "?" + urllib.parse.urlencode({"post_logout_redirect_uri": BASE_URL + "/"})
        except PortalError:
            pass
        return BASE_PATH + "/"


def _matching_brace(text: str, open_idx: int) -> int:
    depth = 0
    in_string = False
    escaped = False
    for idx in range(open_idx, len(text)):
        ch = text[idx]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return idx
    return -1


def _find_block(content: str, pattern: str) -> tuple[int, int, int] | None:
    """Return (header_start, open_brace, close_brace) for the first HCL block."""
    match = re.search(pattern, content)
    if not match:
        return None
    open_idx = content.find("{", match.start())
    if open_idx == -1:
        return None
    close_idx = _matching_brace(content, open_idx)
    if close_idx == -1:
        return None
    return match.start(), open_idx, close_idx


def _resource_pattern(resource_type: str, resource_name: str) -> str:
    return (
        'resource\\s+"' + re.escape(resource_type) + '"\\s+"'
        + re.escape(resource_name) + '"\\s*\\{'
    )


def _resource_input_span(content: str, resource_type: str, resource_name: str) -> tuple[int, int] | None:
    block = _find_block(content, _resource_pattern(resource_type, resource_name))
    if not block:
        return None
    _start, open_idx, close_idx = block
    body = content[open_idx + 1 : close_idx]
    match = re.search(r"\binput\s*=\s*\{", body)
    if not match:
        return None
    open_rel = body.find("{", match.start())
    close_rel = _matching_brace(body, open_rel)
    if close_rel == -1:
        return None
    return open_idx + 1 + open_rel + 1, open_idx + 1 + close_rel


def get_app_config_attr(content: str, key: str) -> str | None:
    span = _resource_input_span(content, "terraform_data", "app_config")
    if not span:
        return None
    inner = content[span[0] : span[1]]
    match = re.search(
        r"^\s*" + re.escape(key) + r'\s*=\s*"([^"]*)"\s*$', inner, re.MULTILINE
    )
    return match.group(1) if match else None


def set_app_config_attr(content: str, key: str, value: str, label: str) -> tuple[str, str]:
    span = _resource_input_span(content, "terraform_data", "app_config")
    if not span:
        raise PortalError("V súbore sa nenašiel terraform_data.app_config s blokom input.")
    inner = content[span[0] : span[1]]
    pattern = re.compile(
        r"^([ \t]*)" + re.escape(key) + r'\s*=\s*"([^"]*)"[ \t]*$', re.MULTILINE
    )
    match = pattern.search(inner)
    if match:
        old = match.group(2)
        if old == value:
            raise PortalError(f'{label} je už nastavené na "{value}"; nie je čo meniť.')
        replacement = match.group(1) + key + ' = "' + value + '"'
        new_inner = inner[: match.start()] + replacement + inner[match.end() :]
        updated = content[: span[0]] + new_inner + content[span[1] :]
        return updated, old
    stripped = inner.rstrip()
    trailing = inner[len(stripped) :]
    line = '\n    ' + key + ' = "' + value + '"'
    if stripped:
        new_inner = stripped + line + (trailing if trailing else "\n  ")
    else:
        new_inner = line + (trailing if trailing else "\n  ")
    return content[: span[0]] + new_inner + content[span[1] :], ""


def validate_release_note(note: str) -> str:
    value = (note or "").strip()
    if not RELEASE_NOTE_RE.fullmatch(value):
        raise PortalError(
            "Poznámka musí mať 3–80 znakov (písmená, číslice, medzery, . _ : -)."
        )
    return value


def validate_menu_item_name(name: str) -> str:
    value = (name or "").strip()
    if not MENU_ITEM_NAME_RE.fullmatch(value):
        raise PortalError(
            "Názov položky musí mať 2–40 znakov (písmená, číslice, medzery, . _ -)."
        )
    return value


def normalize_price(raw: str) -> str:
    value = (raw or "").strip()
    if not PRICE_RE.fullmatch(value):
        raise PortalError("Cena musí byť číslo od 0.50 do 99.99 s najviac 2 desatinnými miestami.")
    try:
        price = Decimal(value)
    except InvalidOperation as exc:
        raise PortalError("Cena musí byť platné číslo od 0.50 do 99.99.") from exc
    if price < Decimal("0.50") or price > Decimal("99.99"):
        raise PortalError("Cena musí byť v rozsahu 0.50 až 99.99.")
    return f"{price:.2f}"


def set_release_channel(content: str, channel: str) -> tuple[str, str]:
    if channel not in RELEASE_CHANNELS:
        raise PortalError("Neplatný kanál. Povolené: " + ", ".join(RELEASE_CHANNELS) + ".")
    updated, old = set_app_config_attr(content, "channel", channel, "Kanál")
    if old:
        return updated, f"terraform_data.app_config channel {old} -> {channel}"
    return updated, f"terraform_data.app_config channel added ({channel})"


def set_release_note(content: str, note: str) -> tuple[str, str]:
    value = validate_release_note(note)
    updated, old = set_app_config_attr(content, "release_note", value, "Poznámka")
    if old:
        return updated, f'terraform_data.app_config release_note "{old}" -> "{value}"'
    return updated, f'terraform_data.app_config release_note added ("{value}")'


def _menu_item_block(name: str, category: str, price: str) -> str:
    return (
        'resource "terraform_data" "menu_item" {\n'
        '  input = {\n'
        '    name     = "' + name + '"\n'
        '    category = "' + category + '"\n'
        '    price    = ' + price + "\n"
        + '  }\n'
        + '}'
    )


def _read_menu_item(content: str) -> dict | None:
    block = _find_block(content, _resource_pattern("terraform_data", "menu_item"))
    if not block:
        return None
    body = content[block[1] + 1 : block[2]]
    name = re.search(r'^\s*name\s*=\s*"([^"]*)"\s*$', body, re.MULTILINE)
    category = re.search(r'^\s*category\s*=\s*"([^"]*)"\s*$', body, re.MULTILINE)
    price = re.search(r"^\s*price\s*=\s*([0-9]+(?:\.[0-9]+)?)\s*$", body, re.MULTILINE)
    if not name or not category or not price:
        raise PortalError("Existujúci terraform_data.menu_item má neznámy formát; uprav ho ručne.")
    try:
        price_value = f"{Decimal(price.group(1)):.2f}"
    except InvalidOperation as exc:
        raise PortalError("Existujúci terraform_data.menu_item má neplatnú cenu.") from exc
    return {"name": name.group(1), "category": category.group(1), "price": price_value}


def _insert_before_outputs(content: str, block_text: str) -> str:
    match = re.search(r'^output\s+"', content, re.MULTILINE)
    if match:
        before = content[: match.start()].rstrip("\n")
        after = content[match.start() :]
        return before + "\n\n" + block_text + "\n\n" + after
    return content.rstrip("\n") + "\n\n" + block_text + "\n"


def set_menu_item(content: str, name: str, category: str, price_raw: str) -> tuple[str, str]:
    item_name = validate_menu_item_name(name)
    if category not in MENU_ITEM_CATEGORIES:
        raise PortalError("Neplatná kategória. Povolené: " + ", ".join(MENU_ITEM_CATEGORIES) + ".")
    price = normalize_price(price_raw)
    desired = {"name": item_name, "category": category, "price": price}
    block_text = _menu_item_block(item_name, category, price)
    block = _find_block(content, _resource_pattern("terraform_data", "menu_item"))
    if block:
        if _read_menu_item(content) == desired:
            raise PortalError("terraform_data.menu_item už má rovnaké hodnoty; nie je čo meniť.")
        updated = content[: block[0]] + block_text + content[block[2] + 1 :]
        detail = "terraform_data.menu_item updated (" + item_name + ", " + category + ", " + price + ")"
        return updated, detail
    updated = _insert_before_outputs(content, block_text)
    detail = "terraform_data.menu_item added (" + item_name + ", " + category + ", " + price + ")"
    return updated, detail


def _ensure_local_provider(content: str) -> str:
    block = _find_block(content, r"required_providers\s*\{")
    if not block:
        raise PortalError("V súbore sa nenašiel blok required_providers.")
    _start, open_idx, close_idx = block
    body = content[open_idx + 1 : close_idx]
    if re.search(r"\blocal\s*=\s*\{", body):
        return content
    addition = (
        '\n    local = {\n'
        '      source  = "hashicorp/local"\n'
        '      version = "2.5.2"\n'
        '    }'
    )
    stripped = body.rstrip()
    trailing = body[len(stripped) :]
    if stripped:
        new_body = stripped + addition + (trailing if trailing else "\n  ")
    else:
        new_body = addition + (trailing if trailing else "\n  ")
    return content[: open_idx + 1] + new_body + content[close_idx:]


def add_local_menu_file(content: str) -> tuple[str, str]:
    if _find_block(content, _resource_pattern("local_file", "menu")):
        raise PortalError("Resource local_file.menu už v stategraph-lab/main.tf existuje.")
    updated = _ensure_local_provider(content)
    block_text = (
        'resource "local_file" "menu" {\n'
        '  filename        = "${path.module}/menu.txt"\n'
        '  content         = "Cafe Lab menu\\nrevision: ${var.lab_revision}\\n"\n'
        '  file_permission = "0644"\n'
        '}'
    )
    updated = _insert_before_outputs(updated, block_text)
    return updated, "stategraph-lab/main.tf: added local provider + local_file.menu (menu.txt)"


def add_policy_blast_radius(content: str) -> tuple[str, str]:
    if BLAST_RADIUS_MARKER in content:
        raise PortalError("Policy pravidlo blast-radius už v policy/main.rego existuje.")
    snippet = (
        f"\n# {BLAST_RADIUS_MARKER}\n"
        "violation contains msg if {\n"
        '  changed := [c | c := input.resource_changes[_]; c.change.actions != ["no-op"]]\n'
        "  count(changed) > 5\n"
        '  msg := sprintf("plan changes %d resources; limit is 5", [count(changed)])\n'
        "}\n"
    )
    return content.rstrip("\n") + "\n" + snippet, "policy/main.rego: added blast-radius guard (max 5 changes)"


def add_policy_menu_prefix(content: str) -> tuple[str, str]:
    if MENU_PREFIX_MARKER in content:
        raise PortalError("Policy pravidlo allowlistu prefixov už v policy/main.rego existuje.")
    snippet = (
        f"\n# {MENU_PREFIX_MARKER}\n"
        'allowed_menu_prefixes := {"lab-menu", "lab-cafe", "lab-special"}\n\n'
        "violation contains msg if {\n"
        "  change := input.resource_changes[_]\n"
        '  change.address == "random_pet.menu"\n'
        "  change.change.after.prefix != null\n"
        "  not allowed_menu_prefixes[change.change.after.prefix]\n"
        '  msg := sprintf("%s: random_pet.menu prefix must be one of lab-menu, lab-cafe, lab-special", [change.address])\n'
        "}\n"
    )
    return content.rstrip("\n") + "\n" + snippet, "policy/main.rego: added random_pet.menu prefix allowlist"


def add_policy_touch_output(content: str, output_name: str, value_expr: str) -> tuple[str, str]:
    """Touch stategraph-lab so Stategraph evaluates a policy-only change too."""
    pattern = 'output\\s+"' + re.escape(output_name) + '"\\s*\\{'
    if re.search(pattern, content):
        raise PortalError(f'Output {output_name} už v stategraph-lab/main.tf existuje.')
    updated = content.rstrip("\n") + (
        '\n\noutput "' + output_name + '" {\n'
        "  value = " + value_expr + "\n"
        "}\n"
    )
    return updated, f'stategraph-lab/main.tf: added output "{output_name}"'


def get_flux_menu_revision(content: str) -> str:
    match = FLUX_REVISION_RE.search(content or "")
    return match.group(2) if match else ""


def set_flux_menu_revision(content: str, version: str) -> tuple[str, str]:
    if version not in FLUX_MENU_VERSIONS:
        raise PortalError("Neplatná verzia pre Flux ConfigMap.")
    match = FLUX_REVISION_RE.search(content or "")
    if not match:
        raise PortalError("V ConfigMape sa nenašla položka revision.")
    old = match.group(2)
    if old == version:
        raise PortalError(f"Verzia {version} je už v Cafe Lab ConfigMape.")
    updated = content[: match.start(2)] + version + content[match.end(2) :]
    return updated, f"clusters/k3s-lab/cafe-lab/configmap.yaml: revision {old} -> {version}"


def get_lab_revision(content: str) -> str:
    match = re.search(
        r'variable\s+"lab_revision"\s*\{.*?default\s*=\s*"(v\d+)"', content, re.DOTALL
    )
    return match.group(1) if match else ""


def set_lab_revision(content: str, version: str) -> tuple[str, str]:
    """Update default = "vN" inside variable "lab_revision"; return (new, old)."""
    pattern = re.compile(
        r'(variable\s+"lab_revision"\s*\{.*?default\s*=\s*")(v\d+)(")', re.DOTALL
    )
    match = pattern.search(content)
    if not match:
        raise PortalError("V súbore sa nenašiel variable \"lab_revision\" s default hodnotou.")
    old = match.group(2)
    if old == version:
        raise PortalError(f"Verzia {version} je už nastavená na main; nie je čo meniť.")
    return content[: match.start(2)] + version + content[match.end(2) :], old


def set_menu_resource(content: str, prefix: str) -> tuple[str, str]:
    if prefix not in MENU_RESOURCE_PREFIXES:
        raise PortalError("Neplatný prefix. Povolené: " + ", ".join(MENU_RESOURCE_PREFIXES) + ".")
    block = re.search(r'(resource\s+"random_pet"\s+"menu"\s*\{)(.*?)(\n\})', content, re.DOTALL)
    if block:
        body = block.group(2)
        current = re.search(r'(\bprefix\s*=\s*")([^"]*)(")', body)
        if current:
            old_prefix = current.group(2)
            if old_prefix == prefix:
                raise PortalError(f'Prefix "{prefix}" je už nastavený na random_pet.menu; vyber iný.')
            new_body = body[: current.start(2)] + prefix + body[current.end(2) :]
        else:
            old_prefix = ""
            new_body = f'\n  prefix = "{prefix}"' + body
        updated = content[: block.start(2)] + new_body + content[block.end(2) :]
        if old_prefix:
            return updated, f"random_pet.menu prefix {old_prefix} -> {prefix}"
        return updated, f"random_pet.menu prefix added ({prefix})"
    snippet = (
        f'\nresource "random_pet" "menu" {{\n'
        f'  prefix = "{prefix}"\n'
        f'  length = 2\n'
        f'}}\n'
    )
    marker = '\noutput "sandbox_inventory"'
    idx = content.find(marker)
    if idx == -1:
        updated = content.rstrip("\n") + "\n" + snippet
    else:
        updated = content[:idx] + "\n" + snippet + content[idx:]
    if not re.search(r'output\s+"menu_id"\s*\{', updated):
        updated = updated.rstrip("\n") + (
            '\n\noutput "menu_id" {\n'
            '  value = random_pet.menu.id\n'
            '}\n'
        )
    return updated, f"random_pet.menu added (prefix={prefix})"


def add_policy_guard(content: str) -> tuple[str, str]:
    if POLICY_GUARD_MARKER in content:
        raise PortalError("Policy pravidlo ochrany dĺžky už v policy/main.rego existuje.")
    snippet = (
        f"\n# {POLICY_GUARD_MARKER}\n"
        "violation contains msg if {\n"
        "  change := input.resource_changes[_]\n"
        "  change.type == \"random_pet\"\n"
        "  change.change.after.length != null\n"
        "  change.change.after.length > 4\n"
        "  msg := sprintf(\"%s: random_pet length must be at most 4\", [change.address])\n"
        "}\n"
    )
    return content.rstrip("\n") + "\n" + snippet, "policy/main.rego: added random_pet length <= 4 guard"


def add_policy_guard_output(content: str) -> tuple[str, str]:
    """Touch stategraph-lab so Stategraph evaluates the policy change too."""
    if re.search(r'output\s+"policy_guard"\s*\{', content):
        raise PortalError("Output policy_guard už v stategraph-lab/main.tf existuje.")
    updated = content.rstrip("\n") + (
        '\n\noutput "policy_guard" {\n'
        '  value = "random_pet.length <= 4"\n'
        '}\n'
    )
    return updated, 'stategraph-lab/main.tf: added output "policy_guard"'


def template_available(template: dict, main_content: str, policy_content: str) -> tuple[bool, str]:
    operation = template["operation"]
    if operation == "set_revision":
        current = get_lab_revision(main_content)
        if not current:
            return False, "V cieli sa nenašiel lab_revision"
        if current == template["version"]:
            return False, f"Verzia {template['version']} je už na main"
        return True, ""
    if operation == "set_flux_revision":
        current = get_flux_menu_revision(main_content)
        if not current:
            return False, "GitHub ConfigMap sa nepodarilo načítať"
        if current == template["version"]:
            return False, f"Verzia {template['version']} je už v ConfigMape"
        return True, ""
    if operation == "set_menu_resource":
        return True, ""
    if operation == "add_policy_guard":
        if POLICY_GUARD_MARKER in policy_content:
            return False, "Pravidlo už existuje"
        if re.search(r'output\s+"policy_guard"\s*\{', main_content):
            return False, "Output policy_guard už existuje"
        return True, ""
    if operation in ("set_app_channel", "set_release_note"):
        if not _resource_input_span(main_content, "terraform_data", "app_config"):
            return False, "Chýba terraform_data.app_config"
        return True, ""
    if operation == "set_menu_item":
        return True, ""
    if operation == "set_local_menu_file":
        if _find_block(main_content, _resource_pattern("local_file", "menu")):
            return False, "Resource local_file.menu už existuje"
        if not re.search(r"required_providers\s*\{", main_content):
            return False, "Chýba required_providers"
        return True, ""
    if operation == "add_policy_blast_radius":
        if BLAST_RADIUS_MARKER in policy_content:
            return False, "Pravidlo blast-radius už existuje"
        if re.search(r'output\s+"policy_blast_radius"\s*\{', main_content):
            return False, "Output policy_blast_radius už existuje"
        return True, ""
    if operation == "add_policy_menu_prefix":
        if MENU_PREFIX_MARKER in policy_content:
            return False, "Pravidlo allowlistu prefixov už existuje"
        if re.search(r'output\s+"policy_menu_prefix"\s*\{', main_content):
            return False, "Output policy_menu_prefix už existuje"
        return True, ""
    return False, "Neznáma operácia"


def validate_change_name(change_name: str) -> None:
    if not CHANGE_RE.fullmatch(change_name):
        raise PortalError(
            "Názov zmeny musí mať 3–60 znakov (písmená, číslice, medzery, . _ -)."
        )


def make_branch(template_id: str, change_name: str) -> str:
    slug = SLUG_RE.sub("-", change_name.lower()).strip("-")[:24] or "change"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    return f"{BRANCH_PREFIX}/{template_id}-{slug}-{stamp}"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


ICON_SYMBOLS = {
    "rocket": "↗",
    "undo": "↺",
    "sparkles": "✦",
    "shield": "◈",
    "tag": "◆",
    "note": "✎",
    "file": "▤",
    "flux": "↯",
}


def html_page(
    audits: list[dict],
    actor: str,
    actor_name: str = "",
    result_html: str = "",
    error: str = "",
    form: dict | None = None,
    template_states: list[dict] | None = None,
    current_rev: str = "",
    open_mrs: int | None = None,
    stats: dict | None = None,
) -> str:
    form = form or {}
    stats = stats or {"total": 0, "success": 0, "error": 0}
    template_states = template_states or [
        {"template": t, "available": True, "reason": ""} for t in TEMPLATES
    ]
    selected_id = form.get("template_id", "")
    selected_state = next(
        (s for s in template_states if s["template"]["id"] == selected_id), None
    )
    if selected_id not in TEMPLATES_BY_ID or (selected_state and not selected_state["available"]):
        selected_id = next(
            (s["template"]["id"] for s in template_states if s["available"]),
            TEMPLATES[0]["id"],
        )
    change_name = html.escape(form.get("change_name", ""))
    selected_tpl = TEMPLATES_BY_ID.get(selected_id, TEMPLATES[0])

    cards = []
    for st in template_states:
        t = st["template"]
        available = st["available"]
        selected = t["id"] == selected_id
        classes = "template-card accent-" + t["accent"]
        if selected:
            classes += " selected"
        if not available:
            classes += " unavailable"
        tags = "".join(f'<span class="tag">{html.escape(tag)}</span>' for tag in t["tags"])
        status = (
            '<span class="card-ready"><span class="dot-green"></span>Pripravené</span>'
            if available
            else f'<span class="card-blocked"><span class="dot-amber"></span>{html.escape(st["reason"])}</span>'
        )
        cards.append(
            f'<label class="{classes}" data-template-id="{html.escape(t["id"])}" '
            f'data-template-name="{html.escape(t["name"])}" '
            f'data-template-summary="{html.escape(t["description"])}" '
            f'data-template-file="{html.escape(t["file"])}" '
            f'data-template-action="{html.escape(t["operation"])}">'
            f'<input type="radio" name="template_id" value="{html.escape(t["id"])}" '
            f'{"checked" if selected else ""} {"disabled" if not available else ""}>'
            '<div class="card-top">'
            f'<span class="tpl-icon icon-{t["accent"]}">{ICON_SYMBOLS.get(t["icon"], "✦")}</span>'
            f'<span class="tpl-kicker">{html.escape(t["kicker"])}</span>'
            f'<span class="tpl-radio" aria-hidden="true"></span>'
            '</div>'
            f'<h3>{html.escape(t["name"])}</h3>'
            f'<p>{html.escape(t["description"])}</p>'
            f'<div class="tags">{tags}</div>'
            f'<div class="card-status">{status}</div>'
            '</label>'
        )

    field_groups = []
    for st in template_states:
        t = st["template"]
        hidden = " hidden" if t["id"] != selected_id else ""
        inner = []
        for field in t["fields"]:
            fid = f'field-{t["id"]}-{field["name"]}'
            if field["type"] == "select":
                opts = "".join(
                    f'<option value="{html.escape(o)}"{" selected" if o == form.get(field["name"], field["default"]) else ""}>{html.escape(o)}</option>'
                    for o in field["options"]
                )
                inner.append(
                    f'<div class="field"><label for="{fid}">{html.escape(field["label"])}</label>'
                    f'<select id="{fid}" name="{html.escape(field["name"])}">{opts}</select></div>'
                )
            elif field["type"] == "text":
                value = html.escape(str(form.get(field["name"], field.get("default", ""))))
                placeholder = html.escape(str(field.get("placeholder", "")))
                maxlength = str(int(field.get("maxlength", 80)))
                inner.append(
                    '<div class="field"><label for="' + fid + '">' + html.escape(field["label"]) + '</label>'
                    '<input type="text" id="' + fid + '" name="' + html.escape(field["name"]) + '" value="' + value + '" placeholder="' + placeholder + '" maxlength="' + maxlength + '" autocomplete="off" required></div>'
                )
            elif field["type"] == "number":
                value = html.escape(str(form.get(field["name"], field.get("default", ""))))
                attrs = ""
                for attr in ("min", "max", "step"):
                    if attr in field:
                        attrs += ' ' + attr + '="' + html.escape(str(field[attr])) + '"'
                inner.append(
                    '<div class="field"><label for="' + fid + '">' + html.escape(field["label"]) + '</label>'
                    '<input type="number" id="' + fid + '" name="' + html.escape(field["name"]) + '" value="' + value + '"' + attrs + ' inputmode="decimal" required></div>'
                )
        if not inner:
            inner.append('<p class="no-fields">Táto šablóna nemá ďalšie parametre.</p>')
        field_groups.append(
            f'<div class="dynamic-field-group" data-template="{html.escape(t["id"])}"{hidden}>{"".join(inner)}</div>'
        )

    rows = []
    for a in audits:
        if a.get("mr_iid"):
            link_label = ("PR #" if a.get("action") == "create_pr" else "MR !") + str(a["mr_iid"])
            mr = (
                f'<a class="mr-link" href="{html.escape(a["mr_url"])}" target="_blank" rel="noopener">'
                f'{html.escape(link_label)} ↗</a>'
            )
        else:
            mr = '<span class="dash">—</span>'
        badge = "ok" if a["status"] == "success" else "fail"
        label = "Úspech" if a["status"] == "success" else "Chyba"
        tpl_id = a.get("template_id") or a.get("target") or ""
        tpl_name = TEMPLATES_BY_ID.get(tpl_id, {}).get("name", tpl_id)
        ts = html.escape(str(a["ts"]).replace("T", " ").replace("+00:00", ""))
        rows.append(
            "<tr>"
            f'<td class="mono">{ts}</td><td><span class="actor-cell">{html.escape(a["actor"])}</span></td>'
            f"<td>{html.escape(tpl_name)}</td>"
            f"<td>{html.escape(a['change_name'])}</td>"
            f'<td><span class="badge {badge}"><span class="badge-dot"></span>{label}</span></td>'
            f"<td>{mr}</td><td class='detail'>{html.escape(a['detail'])}</td>"
            "</tr>"
        )
    empty_row = (
        '<tr><td colspan="7"><div class="empty"><span>◌</span>'
        "Zatiaľ žiadne akcie. Vytvor prvý merge request.</div></td></tr>"
    )
    audit_html = (
        '<div class="table-wrap"><table><thead><tr><th>Čas (UTC)</th><th>Actor</th><th>Šablóna</th>'
        "<th>Názov zmeny</th><th>Stav</th><th>MR</th><th>Detail</th></tr></thead>"
        f"<tbody>{''.join(rows) or empty_row}</tbody></table></div>"
    )

    initials = "".join(part[0].upper() for part in (actor_name or actor or "?").replace("_", " ").replace("-", " ").split()[:2]) or "?"
    display_name = actor_name or actor or "používateľ"
    error_html = f'<div class="alert error"><span class="alert-icon">!</span><div>{html.escape(error)}</div></div>' if error else ""
    open_mrs_txt = "…" if open_mrs is None else str(open_mrs)
    rev_txt = current_rev or "?"
    return f"""<!doctype html>
<html lang="sk"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>GitOps Portal</title>
<link rel="stylesheet" href="{BASE_PATH}/static/style.css">
</head><body>
<div class="layout">
  <aside class="sidebar">
    <a class="brand" href="#top"><span class="brand-mark">G</span><span><strong>GitOps</strong><small>Self-Service Portal</small></span></a>
    <nav class="nav">
      <a class="nav-item active" href="#top"><span>◈</span> Prehľad</a>
      <a class="nav-item" href="#templates"><span>✦</span> Šablóny zmien</a>
      <a class="nav-item" href="#audit"><span>≡</span> Audit log</a>
      <a class="nav-item" href="https://192.168.93.10/gitlab/ondrej-group/stategraph-oxid-lab" target="_blank" rel="noopener"><span>↗</span> GitLab projekt</a>
    </nav>
    <div class="sidebar-note">
      <span class="pulse-dot"></span>
      <div><strong>Lab je online</strong><small>Authentik SSO · GitLab MR</small></div>
    </div>
  </aside>
  <div class="content" id="top">
    <header class="topbar">
      <div><p class="eyebrow">Self-service change</p><h1>Prehľad zmien</h1></div>
      <div class="topbar-right">
        <span class="env-pill"><span class="pulse-dot"></span>stategraph-oxid-lab</span>
        <div class="user-chip"><span class="avatar">{html.escape(initials)}</span><div><strong>{html.escape(actor)}</strong><small>{html.escape(display_name)}</small></div></div>
        <a class="logout-btn" href="{BASE_PATH}/logout">Odhlásiť</a>
      </div>
    </header>
    <main>
      {result_html}
      {error_html}
      <section class="hero">
        <div class="hero-copy">
          <span class="eyebrow">GitLab → Stategraph · GitHub → Flux</span>
          <h2>Bezpečná zmena bez ručného commitu</h2>
          <p>Vyber pripravenú šablónu, pomenuj zmenu a portál vytvorí GitLab MR pre Stategraph alebo GitHub PR pre Flux. Plán, politika a merge ostávajú pod tvojou kontrolou.</p>
        </div>
        <div class="hero-steps">
          <div class="hero-step"><span>01</span><strong>Šablóna</strong><small>vyber zmenu</small></div>
          <div class="hero-step"><span>02</span><strong>MR / PR</strong><small>vetva + commit</small></div>
          <div class="hero-step"><span>03</span><strong>Plan / CI</strong><small>politika &amp; checks</small></div>
          <div class="hero-step"><span>04</span><strong>Merge</strong><small>ručne v GitLabe / GitHube</small></div>
        </div>
      </section>
      <section class="stats-grid">
        <div class="stat-card"><span class="stat-label">Aktuálna verzia na main</span><strong class="stat-accent">{html.escape(rev_txt)}</strong><small>variable <code>lab_revision</code></small></div>
        <div class="stat-card"><span class="stat-label">Otvorené MR / PR</span><strong>{html.escape(open_mrs_txt)}</strong><small>GitLab + GitHub</small></div>
        <div class="stat-card"><span class="stat-label">Audit záznamy</span><strong>{stats["total"]}</strong><small>{stats["success"]} úspešné · {stats["error"]} chyby</small></div>
        <div class="stat-card"><span class="stat-label">Ochrana vetvy</span><strong class="stat-small">main · protected</strong><small>Merge iba Maintaineri</small></div>
      </section>
      <section class="panel" id="templates">
        <div class="section-head">
          <div><span class="eyebrow">Krok 1</span><h2>Vyber šablónu zmeny</h2></div>
          <span class="muted">Klikni na kartu · vybraná šablóna sa zobrazí vpravo dole</span>
        </div>
        <form id="change-form" method="post" action="{BASE_PATH}/create">
          <input type="hidden" name="target" value="{html.escape(selected_tpl.get('target', 'stategraph-lab'))}">
          <div class="template-grid">{''.join(cards)}</div>
          <div class="config-layout">
            <div class="config-card">
              <div class="config-head"><div><span class="eyebrow">Krok 2</span><h3 id="preview-template">{html.escape(selected_tpl["name"])}</h3></div><span class="config-icon icon-{selected_tpl["accent"]}" id="preview-icon">{ICON_SYMBOLS.get(selected_tpl["icon"], "✦")}</span></div>
              <p class="config-desc" id="preview-summary">{html.escape(selected_tpl["description"])}</p>
              <div class="field">
                <label for="change_name">Názov zmeny <span class="req">*</span></label>
                <input id="change_name" name="change_name" value="{change_name}" placeholder="napr. jesenne-menu" maxlength="60" required autocomplete="off">
                <div class="field-meta"><span>Krátky popis pre audit a názov MR</span><span id="change-counter">0/60</span></div>
              </div>
              <div id="dynamic-fields">{''.join(field_groups)}</div>
              <div class="preview-box">
                <span class="preview-label">Zmena súboru</span>
                <code id="preview-file">{html.escape(selected_tpl["file"])}</code>
                <span class="preview-action" id="preview-action">operation: {html.escape(selected_tpl["operation"])}</span>
              </div>
              <button type="submit" id="submit-btn" class="btn-primary">Vytvoriť merge request <span aria-hidden="true">→</span></button>
              <p class="hint">Portál nevie mergovať do <code>main</code>. Po vytvorení MR počkaj na komentár Stategraph „Plans 👍“, potom MR mergni. Portál po merge sám pridá komentár <code>stategraph apply</code> a pipeline sa dorovná na Success.</p>
            </div>
          </div>
        </form>
      </section>
      <section class="panel" id="audit">
        <div class="section-head"><div><span class="eyebrow">História</span><h2>Audit log</h2></div><span class="muted">Posledných 20 akcií · SQLite PVC + JSON logy</span></div>
        {audit_html}
      </section>
    </main>
    <footer class="footer">GitOps Self-Service Portal · Authentik SSO · token je project-scoped a read-only voči <code>main</code></footer>
  </div>
</div>
<script src="{BASE_PATH}/static/app.js"></script>
</body></html>"""


class PortalHandler(BaseHTTPRequestHandler):
    server_version = "GitOpsPortal/1.0"
    store: AuditStore
    gitlab: GitLabClient
    github: GitHubClient
    oidc: OIDCClient

    def log_message(self, fmt: str, *args) -> None:
        sys.stdout.write(
            json.dumps({"ts": utc_now(), "component": "gitops-portal", "message": fmt % args})
            + "\n"
        )
        sys.stdout.flush()

    def _cookie(self, name: str) -> str:
        raw = self.headers.get("Cookie", "")
        if not raw:
            return ""
        jar = SimpleCookie()
        try:
            jar.load(raw)
        except Exception:
            return ""
        morsel = jar.get(name)
        return morsel.value if morsel else ""

    def _cookie_header(self, name: str, value: str, max_age: int) -> str:
        path = BASE_PATH or "/"
        cookie = f"{name}={value}; Path={path}; Max-Age={max_age}; HttpOnly; SameSite=Lax"
        if BASE_URL.startswith("https://"):
            cookie += "; Secure"
        return cookie

    def _session(self) -> dict | None:
        payload = verify_json(self._cookie("portal_session"), SESSION_SECRET)
        if not payload or not payload.get("sub") or not payload.get("username"):
            return None
        return payload

    def _redirect(self, location: str, cookies: list[tuple[str, str, int]] | None = None) -> None:
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Cache-Control", "no-store")
        for name, value, max_age in cookies or []:
            self.send_header("Set-Cookie", self._cookie_header(name, value, max_age))
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _event(self, event: str, **fields) -> None:
        sys.stdout.write(
            json.dumps({"ts": utc_now(), "component": "gitops-portal", "event": event, **fields}) + "\n"
        )
        sys.stdout.flush()

    def _handle_login(self) -> None:
        if not (OIDC_CLIENT_ID and OIDC_CLIENT_SECRET and SESSION_SECRET):
            self._send_html(500, html_page(self.store.recent(), "", error="SSO nie je nakonfigurované (chýba OIDC klient alebo session secret)."))
            return
        state = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)
        try:
            auth_url = self.oidc.authorization_url(state, nonce)
        except PortalError as exc:
            self._send_html(502, html_page(self.store.recent(), "", error=str(exc)))
            return
        state_cookie = sign_json(
            {"state": state, "nonce": nonce, "exp": int(time.time()) + OIDC_STATE_TTL},
            SESSION_SECRET,
        )
        self._redirect(auth_url, cookies=[("portal_oidc", state_cookie, OIDC_STATE_TTL)])

    def _handle_callback(self, qs: dict) -> None:
        if qs.get("error"):
            self._send_html(403, html_page(self.store.recent(), "", error="Authentik prihlásenie zamietol: " + qs["error"][0]))
            return
        code = qs.get("code", [""])[0]
        state = qs.get("state", [""])[0]
        state_payload = verify_json(self._cookie("portal_oidc"), SESSION_SECRET)
        if not code or not state or not state_payload or state_payload.get("state") != state:
            self._send_html(400, html_page(self.store.recent(), "", error="Neplatný alebo expirovaný OIDC state. Skús prihlásenie znova."))
            return
        try:
            tokens = self.oidc.exchange_code(code)
            id_token = tokens.get("id_token", "")
            if not id_token:
                raise PortalError("OIDC odpoveď neobsahuje id_token.")
            claims = self.oidc.validate_id_token(id_token, state_payload.get("nonce", ""))
            info = self.oidc.userinfo(tokens.get("access_token", ""))
            groups = info.get("groups")
            if isinstance(groups, list) and groups and ALLOWED_GROUP not in groups:
                raise PortalError("Účet nemá prístup (chýba skupina labops-sso-admins).")
            username = (
                info.get("preferred_username")
                or claims.get("preferred_username")
                or info.get("nickname")
                or claims.get("sub")
            )
            session = {
                "sub": claims.get("sub", ""),
                "username": str(username),
                "name": str(info.get("name") or username),
                "exp": int(time.time()) + SESSION_TTL,
            }
            session_cookie = sign_json(session, SESSION_SECRET)
            self._event("login", username=session["username"], sub=session["sub"],
                        client_ip=self._client_ip())
            self._redirect(BASE_PATH + "/", cookies=[
                ("portal_oidc", "", 0),
                ("portal_session", session_cookie, SESSION_TTL),
            ])
        except PortalError as exc:
            self._event("login_failed", detail=str(exc), client_ip=self._client_ip())
            self._send_html(403, html_page(self.store.recent(), "", error=str(exc)))

    def _handle_logout(self) -> None:
        session = self._session()
        if session:
            self._event("logout", username=session.get("username", ""), client_ip=self._client_ip())
        self._redirect(self.oidc.end_session_url(), cookies=[("portal_session", "", 0)])

    def _client_ip(self) -> str:
        xff = self.headers.get("X-Forwarded-For")
        if xff:
            return xff.split(",", 1)[0].strip()
        return self.client_address[0]

    def _audit(self, **kw) -> None:
        entry = {
            "ts": utc_now(), "actor": kw.get("actor", "portal-user"),
            "client_ip": kw.get("client_ip", ""), "action": kw.get("action", "create_mr"),
            "target": kw.get("target", "stategraph-lab"), "template_id": kw.get("template_id", ""),
            "change_name": kw.get("change_name", ""), "menu_version": kw.get("menu_version", ""),
            "status": kw.get("status", "error"), "detail": kw.get("detail", ""),
            "branch": kw.get("branch", ""), "mr_iid": kw.get("mr_iid"),
            "mr_url": kw.get("mr_url", ""),
        }
        self.store.record(entry)
        sys.stdout.write(json.dumps({"component": "gitops-portal", "event": "audit", **entry}) + "\n")
        sys.stdout.flush()

    def _portal_context(self) -> dict:
        gitlab_cache: dict[str, str] = {}
        github_cache: dict[str, str] = {}

        def gitlab_file(path: str) -> str:
            if path not in gitlab_cache:
                try:
                    gitlab_cache[path] = self.gitlab.get_file(path, "main")
                except PortalError:
                    gitlab_cache[path] = ""
            return gitlab_cache[path]

        def github_file(path: str) -> str:
            if path not in github_cache:
                github = getattr(self, "github", None)
                if not github or not github.enabled:
                    github_cache[path] = ""
                else:
                    try:
                        github_cache[path] = github.get_file(path, GITHUB_BASE_BRANCH)
                    except PortalError:
                        github_cache[path] = ""
            return github_cache[path]

        stategraph_main = gitlab_file("stategraph-lab/main.tf")
        policy_content = gitlab_file("policy/main.rego")
        current_rev = get_lab_revision(stategraph_main)
        cafe_main = gitlab_file("cafe-lab/main.tf")
        cafe_policy = gitlab_file("cafe-lab/policy/main.rego")
        flux_config = github_file("clusters/k3s-lab/cafe-lab/configmap.yaml")
        open_mrs: int | None = None
        try:
            open_mrs = len(self.gitlab.list_open_merge_requests())
        except PortalError:
            open_mrs = None
        github = getattr(self, "github", None)
        if github and github.enabled:
            try:
                pr_count = len(github.list_open_pull_requests())
                open_mrs = pr_count if open_mrs is None else open_mrs + pr_count
            except PortalError:
                pass
        states = []
        for t in TEMPLATES:
            provider = t.get("provider", "gitlab")
            target = t.get("target", "stategraph-lab")
            if provider == "github":
                content_main, content_policy = flux_config, ""
            elif target == "cafe-lab":
                content_main, content_policy = cafe_main, cafe_policy
            else:
                content_main, content_policy = stategraph_main, policy_content
            available, reason = template_available(t, content_main, content_policy)
            states.append({"template": t, "available": available, "reason": reason})
        return {
            "template_states": states,
            "current_rev": current_rev or "?",
            "open_mrs": open_mrs,
            "stats": self.store.stats(),
        }

    def _render_page(self, status: int, session: dict, result_html: str = "", error: str = "", form: dict | None = None) -> None:
        ctx = self._portal_context()
        self._send_html(
            status,
            html_page(
                self.store.recent(),
                session.get("username", ""),
                actor_name=session.get("name", ""),
                result_html=result_html,
                error=error,
                form=form,
                template_states=ctx["template_states"],
                current_rev=ctx["current_rev"],
                open_mrs=ctx["open_mrs"],
                stats=ctx["stats"],
            ),
        )

    def _send_static(self, path: str) -> None:
        static_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
        name = os.path.basename(path)
        if name not in ("style.css", "app.js"):
            self._send_json(404, {"error": "not found"})
            return
        full = os.path.join(static_dir, name)
        try:
            data = open(full, "rb").read()
        except OSError:
            self._send_json(404, {"error": "not found"})
            return
        ctype = "text/css; charset=utf-8" if name.endswith(".css") else "application/javascript; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "public, max-age=300")
        self.end_headers()
        self.wfile.write(data)

    def _send_html(self, status: int, body: str) -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, status: int, obj: dict) -> None:
        data = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin") or self.headers.get("Referer")
        if not origin:
            return False
        host = self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or ""
        host = host.split(",", 1)[0].strip()
        parsed = urllib.parse.urlparse(origin)
        return parsed.netloc == host

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path == "/healthz":
            self._send_json(200, {"status": "ok"})
            return
        if path.startswith("/static/"):
            self._send_static(path)
            return
        if path == "/login":
            self._handle_login()
            return
        if path == "/oauth2/callback":
            self._handle_callback(urllib.parse.parse_qs(parsed.query))
            return
        if path == "/logout":
            self._handle_logout()
            return
        if path in ("/", "/index.html"):
            session = self._session()
            if not session:
                self._redirect(BASE_PATH + "/login")
                return
            self._render_page(200, session)
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = urllib.parse.urlparse(self.path).path
        if path not in ("/create", "/api/create"):
            self._send_json(404, {"error": "not found"})
            return
        session = self._session()
        if not session:
            self._redirect(BASE_PATH + "/login")
            return
        actor = session["username"]
        client_ip = self._client_ip()
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length > 16384:
            self._send_json(413, {"error": "request too large"})
            return
        raw = self.rfile.read(length).decode("utf-8", errors="replace")
        form = {k: v[0] for k, v in urllib.parse.parse_qs(raw, keep_blank_values=True).items()}
        template_id = form.get("template_id", "").strip()
        change_name = form.get("change_name", "").strip()
        template = TEMPLATES_BY_ID.get(template_id)
        provider = template.get("provider", "gitlab") if template else "gitlab"
        target = template.get("target", "stategraph-lab") if template else "stategraph-lab"
        audit_extra = {"template_id": template_id, "target": target,
                       "menu_version": "", "change_name": change_name}
        if template:
            audit_extra["menu_version"] = template.get("version", "") or template["operation"]
        if not self._origin_ok():
            err = "Zamietnuté: chýba alebo nesedí Origin/Referer (ochrana proti CSRF)."
            self._audit(actor=actor, client_ip=client_ip, status="error", detail=err, **audit_extra)
            self._render_page(403, session, error=err, form=form)
            return
        branch = ""
        try:
            if not template:
                raise PortalError("Neplatná šablóna zmeny.")
            validate_change_name(change_name)
            if provider == "gitlab":
                if not TOKEN:
                    raise PortalError("Chýba PORTAL_GITLAB_TOKEN.")
                if target == "cafe-lab":
                    main_content = self.gitlab.get_file("cafe-lab/main.tf", "main")
                    try:
                        policy_content = self.gitlab.get_file("cafe-lab/policy/main.rego", "main")
                    except PortalError:
                        policy_content = ""
                else:
                    main_content = self.gitlab.get_file("stategraph-lab/main.tf", "main")
                    policy_content = self.gitlab.get_file("policy/main.rego", "main")
            elif provider == "github":
                github = getattr(self, "github", None)
                if not github or not github.enabled:
                    raise PortalError("Chýba PORTAL_GITHUB_TOKEN.")
                main_content = github.get_file(template["file"], GITHUB_BASE_BRANCH)
                policy_content = ""
            else:
                raise PortalError("Neznámy provider šablóny.")
            available, reason = template_available(template, main_content, policy_content)
            if not available:
                raise PortalError(f"Šablóna „{template['name']}“ teraz nie je dostupná: {reason}.")
            operation = template["operation"]
            if operation == "set_revision":
                file_path = template["file"]
                updated, old_version = set_lab_revision(main_content, template["version"])
                files = {file_path: updated}
                detail = f"{file_path}: lab_revision {old_version} -> {template['version']}"
            elif operation == "set_flux_revision":
                file_path = template["file"]
                updated, detail = set_flux_menu_revision(main_content, template["version"])
                files = {file_path: updated}
                audit_extra["menu_version"] = template["version"]
            elif operation == "set_menu_resource":
                file_path = "stategraph-lab/main.tf"
                prefix = form.get("prefix", "")
                updated, detail = set_menu_resource(main_content, prefix)
                files = {file_path: updated}
                audit_extra["menu_version"] = f"prefix={prefix}"
            elif operation == "add_policy_guard":
                updated_policy, detail_policy = add_policy_guard(policy_content)
                updated_main, detail_main = add_policy_guard_output(main_content)
                file_path = "policy/main.rego, stategraph-lab/main.tf"
                files = {
                    "policy/main.rego": updated_policy,
                    "stategraph-lab/main.tf": updated_main,
                }
                detail = f"{detail_policy}; {detail_main}"
                audit_extra["menu_version"] = "policy-guard"
            elif operation == "set_app_channel":
                file_path = "stategraph-lab/main.tf"
                channel = form.get("channel", "")
                updated, detail = set_release_channel(main_content, channel)
                files = {file_path: updated}
                audit_extra["menu_version"] = f"channel={channel}"
            elif operation == "set_release_note":
                file_path = "stategraph-lab/main.tf"
                note = form.get("note", "")
                updated, detail = set_release_note(main_content, note)
                files = {file_path: updated}
                audit_extra["menu_version"] = "release-note"
            elif operation == "set_menu_item":
                file_path = "stategraph-lab/main.tf"
                item_name = form.get("item_name", "")
                category = form.get("category", "")
                price = form.get("price", "")
                updated, detail = set_menu_item(main_content, item_name, category, price)
                files = {file_path: updated}
                audit_extra["menu_version"] = "item=" + item_name.strip()[:20]
            elif operation == "set_local_menu_file":
                file_path = "stategraph-lab/main.tf"
                updated, detail = add_local_menu_file(main_content)
                files = {file_path: updated}
                audit_extra["menu_version"] = "menu-file"
            elif operation == "add_policy_blast_radius":
                updated_policy, detail_policy = add_policy_blast_radius(policy_content)
                updated_main, detail_main = add_policy_touch_output(
                    main_content, "policy_blast_radius", '"max 5 resource changes"'
                )
                file_path = "policy/main.rego, stategraph-lab/main.tf"
                files = {
                    "policy/main.rego": updated_policy,
                    "stategraph-lab/main.tf": updated_main,
                }
                detail = f"{detail_policy}; {detail_main}"
                audit_extra["menu_version"] = "policy-blast-radius"
            elif operation == "add_policy_menu_prefix":
                updated_policy, detail_policy = add_policy_menu_prefix(policy_content)
                updated_main, detail_main = add_policy_touch_output(
                    main_content, "policy_menu_prefix", '"lab-menu, lab-cafe, lab-special"'
                )
                file_path = "policy/main.rego, stategraph-lab/main.tf"
                files = {
                    "policy/main.rego": updated_policy,
                    "stategraph-lab/main.tf": updated_main,
                }
                detail = f"{detail_policy}; {detail_main}"
                audit_extra["menu_version"] = "policy-menu-prefix"
            else:
                raise PortalError("Neznáma operácia šablóny.")
            branch = make_branch(template_id, change_name)
            message = (
                f"self-service({template_id}): {template['name']} - {change_name}\n\n"
                f"Requested by {actor} via GitOps Self-Service Portal.\n"
            )
            title = f"Self-service: {template['name']} - {change_name}"
            audit_extra["menu_version"] = audit_extra["menu_version"] or template_id
            if provider == "github":
                self.github.create_branch(branch, GITHUB_BASE_BRANCH)
                commit = self.github.commit_files(branch, files, message)
                description = (
                    "## Self-service zmena z GitOps Portálu (Flux)\n\n"
                    f"- **Šablóna:** {template['name']} (`{template_id}`)\n"
                    f"- **Requested by:** `{actor}`\n"
                    f"- **Change name:** `{change_name}`\n"
                    f"- **Súbory:** `{file_path}`\n"
                    f"- **Detail:** {detail}\n"
                    f"- **Commit:** `{commit.get('short_id', '')}`\n\n"
                    "Po merge Flux zosynchronizuje zmenu do klastra. Skontroluj zelené GitHub CI checks "
                    "a PR merguj ručne; portál nemá právo mergovať.\n"
                )
                pr = self.github.create_pull_request(branch, title, description)
                self._audit(actor=actor, client_ip=client_ip, action="create_pr", status="success",
                            detail=f"{detail}; branch {branch}", branch=branch,
                            mr_iid=pr.get("number"), mr_url=pr.get("html_url", ""), **audit_extra)
                result_html = (
                    '<div class="alert ok"><span class="alert-icon">✓</span><div>'
                    '<strong>Pull request vytvorený.</strong>'
                    f'<p>Šablóna <b>{html.escape(template["name"])}</b> · vetva <code>{html.escape(branch)}</code></p>'
                    f'<p><a class="mr-link" href="{html.escape(pr.get("html_url", ""))}" target="_blank" rel="noopener">'
                    f'Otvoriť PR #{pr.get("number")} v GitHube ↗</a></p>'
                    '<p class="muted">Ďalší krok: počkaj na zelené GitHub CI checks (lab-ci), potom PR mergni. Po merge Flux automaticky zosynchronizuje zmenu do klastra (do ~1–2 min).</p>'
                    '</div></div>'
                )
                self._render_page(200, session, result_html=result_html, form=form)
                return
            self.gitlab.create_branch(branch, "main")
            commit = self.gitlab.commit_files(branch, files, message)
            description = (
                "## Self-service zmena z GitOps Portálu\n\n"
                f"- **Šablóna:** {template['name']} (`{template_id}`)\n"
                f"- **Requested by:** `{actor}`\n"
                f"- **Change name:** `{change_name}`\n"
                f"- **Súbory:** `{file_path}`\n"
                f"- **Detail:** {detail}\n"
                f"- **Commit:** `{commit.get('short_id', '')}`\n\n"
                "Stategraph spustí `tf/init`, `tf/plan`, `env` a `tf/conftest`. "
                "MR merguj ručne až po zelenom pláne a politike; token portálu nemá právo pushovať do `main`.\n"
            )
            mr = self.gitlab.create_merge_request(branch, title, description)
            # Kick off the Stategraph plan immediately: the note event always
            # reaches Stategraph (note_events webhook), even when the MR open
            # event is not delivered. The only human action left is the merge.
            try:
                self.gitlab.create_merge_request_note(int(mr.get("iid", 0)), "stategraph plan")
            except PortalError:
                pass  # plan may still arrive via the MR open event
            self._audit(actor=actor, client_ip=client_ip, status="success",
                        detail=f"{detail}; branch {branch}", branch=branch,
                        mr_iid=mr.get("iid"), mr_url=mr.get("web_url", ""), **audit_extra)
            result_html = (
                '<div class="alert ok"><span class="alert-icon">✓</span><div>'
                '<strong>Merge request vytvorený.</strong>'
                f'<p>Šablóna <b>{html.escape(template["name"])}</b> · vetva <code>{html.escape(branch)}</code></p>'
                f'<p><a class="mr-link" href="{html.escape(mr.get("web_url", ""))}" target="_blank" rel="noopener">'
                f'Otvoriť MR !{mr.get("iid")} v GitLabe ↗</a></p>'
                '<p class="muted">Stategraph plan už beží (portál ho spustil automaticky). Jediný potrebný krok: počkaj na zelený plán a <b>mergni</b>. Po merge portál automaticky spustí apply.</p>'
                '</div></div>'
            )
            self._render_page(200, session, result_html=result_html, form=form)
        except PortalError as exc:
            detail = str(exc)
            self._audit(actor=actor, client_ip=client_ip, status="error", detail=detail, branch=branch, **audit_extra)
            self._render_page(400, session, error=detail, form=form)
        except Exception as exc:  # noqa: BLE001 - never leak internals/token to the page
            detail = f"Neočakávaná chyba: {type(exc).__name__}"
            self._audit(actor=actor, client_ip=client_ip, status="error", detail=detail, branch=branch, **audit_extra)
            self._render_page(500, session, error=detail, form=form)


def build_server(
    host: str, port: int, store: AuditStore, gitlab: GitLabClient,
    oidc: OIDCClient, github: GitHubClient | None = None,
) -> ThreadingHTTPServer:
    class Handler(PortalHandler):
        pass

    Handler.store = store
    Handler.gitlab = gitlab
    Handler.github = github or GitHubClient(GITHUB_API, GITHUB_REPO, GITHUB_TOKEN, GITHUB_BASE_BRANCH)
    Handler.oidc = oidc
    return ThreadingHTTPServer((host, port), Handler)


def main() -> None:
    host, _, port_s = LISTEN.partition(":")
    store = AuditStore(AUDIT_DB)
    gitlab = GitLabClient(API_URL, PROJECT_ID, TOKEN)
    github = GitHubClient(GITHUB_API, GITHUB_REPO, GITHUB_TOKEN, GITHUB_BASE_BRANCH)
    oidc = OIDCClient(OIDC_ISSUER, OIDC_CLIENT_ID, OIDC_CLIENT_SECRET)
    server = build_server(host or "0.0.0.0", int(port_s or "8080"), store, gitlab, oidc, github)
    if TOKEN:
        stop_event = threading.Event()
        threading.Thread(
            target=auto_apply_loop, args=(store, gitlab, stop_event),
            name="portal-auto-apply", daemon=True,
        ).start()
    sys.stdout.write(
        json.dumps({"ts": utc_now(), "component": "gitops-portal", "event": "start",
                    "listen": LISTEN, "gitlab_api": API_URL, "project": PROJECT_ID,
                    "oidc_issuer": OIDC_ISSUER, "base_url": BASE_URL}) + "\n"
    )
    sys.stdout.flush()
    server.serve_forever()


if __name__ == "__main__":
    main()
