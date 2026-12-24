#!/usr/bin/env python3
"""GitOps Self-Service Portal.

A tiny, dependency-free web UI that opens a merge request in the GitLab
sandbox project for the Stategraph/Cafe Lab exercise.  The backend uses a
project-scoped GitLab project access token (Developer role) and never exposes
that token to the browser.  Every request is recorded in SQLite on /data and
printed as a JSON audit line; Traefik BasicAuth provides the authenticated
actor in X-Webauth-User.
"""

from __future__ import annotations

import base64
import html
import json
import os
import re
import sqlite3
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

API_URL = os.environ.get("PORTAL_GITLAB_API", "https://192.168.93.10/gitlab/api/v4").rstrip("/")
PROJECT_ID = os.environ.get("PORTAL_PROJECT_ID", "5")
TOKEN = os.environ.get("PORTAL_GITLAB_TOKEN", "")
AUDIT_DB = os.environ.get("PORTAL_AUDIT_DB", "/data/audit.db")
LISTEN = os.environ.get("PORTAL_LISTEN", "0.0.0.0:8080")
BRANCH_PREFIX = os.environ.get("PORTAL_BRANCH_PREFIX", "portal")
ALLOWED_VERSIONS = ("v2", "v3")

# Target -> file in GitLab sandbox project whose lab_revision default changes.
TARGETS = {
    "stategraph-lab": {
        "file": "stategraph-lab/main.tf",
        "label": "stategraph-lab (Stategraph brána)",
    },
}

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
                        (ts, actor, client_ip, action, target, change_name, menu_version,
                         status, detail, branch, mr_iid, mr_url)
                    VALUES (:ts, :actor, :client_ip, :action, :target, :change_name, :menu_version,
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

    def commit_file(self, branch: str, file_path: str, content: str, message: str) -> dict:
        return self._request(
            "POST",
            "repository/commits",
            {
                "branch": branch,
                "commit_message": message,
                "actions": [{"action": "update", "file_path": file_path, "content": content}],
            },
        )

    def create_merge_request(self, source: str, title: str, description: str) -> dict:
        return self._request(
            "POST",
            "merge_requests",
            {
                "source_branch": source,
                "target_branch": "main",
                "title": title,
                "description": description,
                "remove_source_branch": True,
            },
        )

    def delete_branch(self, branch: str) -> None:
        try:
            self._request("DELETE", f"repository/branches/{urllib.parse.quote(branch, safe='')}")
        except PortalError:
            pass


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


def validate_request(target: str, version: str, change_name: str) -> None:
    if target not in TARGETS:
        raise PortalError("Neplatný cieľ. Povolené: " + ", ".join(sorted(TARGETS)) + ".")
    if version not in ALLOWED_VERSIONS:
        raise PortalError("Neplatná verzia. Povolené: " + ", ".join(ALLOWED_VERSIONS) + ".")
    if not CHANGE_RE.fullmatch(change_name):
        raise PortalError(
            "Názov zmeny musí mať 3–60 znakov (písmená, číslice, medzery, . _ -)."
        )


def make_branch(target: str, version: str, change_name: str) -> str:
    slug = SLUG_RE.sub("-", change_name.lower()).strip("-")[:24] or "change"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    return f"{BRANCH_PREFIX}/{target}-{version}-{slug}-{stamp}"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def html_page(audits: list[dict], actor: str, result_html: str = "", error: str = "", form: dict | None = None) -> str:
    form = form or {}
    target = html.escape(form.get("target", "stategraph-lab"))
    version = html.escape(form.get("version", "v3"))
    change_name = html.escape(form.get("change_name", ""))
    options_target = "".join(
        f'<option value="{html.escape(k)}"{" selected" if k == form.get("target", "stategraph-lab") else ""}>{html.escape(v["label"])}</option>'
        for k, v in TARGETS.items()
    )
    options_version = "".join(
        f'<option value="{v}"{" selected" if v == form.get("version", "v3") else ""}>{v}</option>'
        for v in ALLOWED_VERSIONS
    )
    rows = []
    for a in audits:
        mr = (
            f'<a href="{html.escape(a["mr_url"])}" target="_blank" rel="noopener">MR !{a["mr_iid"]}</a>'
            if a.get("mr_iid")
            else "—"
        )
        badge = "ok" if a["status"] == "success" else "fail"
        rows.append(
            "<tr>"
            f"<td>{html.escape(a['ts'])}</td><td>{html.escape(a['actor'])}</td>"
            f"<td>{html.escape(a['action'])}</td><td>{html.escape(a['target'])}</td>"
            f"<td>{html.escape(a['change_name'])}</td><td>{html.escape(a['menu_version'])}</td>"
            f'<td><span class="badge {badge}">{html.escape(a["status"])}</span></td>'
            f'<td>{mr}</td><td class="detail">{html.escape(a["detail"])}</td>'
            "</tr>"
        )
    audit_html = (
        "<table><thead><tr><th>Čas (UTC)</th><th>Actor</th><th>Akcia</th><th>Cieľ</th>"
        "<th>Názov zmeny</th><th>Verzia</th><th>Stav</th><th>MR</th><th>Detail</th></tr></thead>"
        f"<tbody>{''.join(rows) or '<tr><td colspan=\"9\">Zatiaľ žiadne akcie.</td></tr>'}</tbody></table>"
    )
    error_html = f'<div class="alert error">{html.escape(error)}</div>' if error else ""
    return f"""<!doctype html>
<html lang="sk"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>GitOps Self-Service Portal</title>
<style>
:root{{color-scheme:dark}}body{{font-family:system-ui,Segoe UI,Roboto,sans-serif;margin:0;background:#0d1117;color:#e6edf3}}
header{{background:#161b22;border-bottom:1px solid #30363d;padding:16px 28px;display:flex;justify-content:space-between;align-items:center}}
h1{{font-size:20px;margin:0}}h2{{font-size:16px;margin:0 0 14px}}main{{max-width:1180px;margin:24px auto;padding:0 20px}}
.panel{{background:#161b22;border:1px solid #30363d;border-radius:10px;padding:20px;margin-bottom:20px}}
label{{display:block;font-size:13px;color:#8b949e;margin:12px 0 4px}}select,input{{width:100%;max-width:520px;padding:9px 10px;border-radius:6px;border:1px solid #30363d;background:#0d1117;color:#e6edf3;font-size:14px}}
button{{margin-top:16px;padding:10px 16px;border-radius:6px;border:0;background:#238636;color:white;font-size:14px;font-weight:600;cursor:pointer}}
button:hover{{background:#2ea043}}a{{color:#58a6ff}}table{{width:100%;border-collapse:collapse;font-size:13px}}th,td{{text-align:left;padding:8px;border-bottom:1px solid #21262d;vertical-align:top}}th{{color:#8b949e;font-weight:500}}.detail{{max-width:340px;word-break:break-word}}
.badge{{padding:2px 8px;border-radius:10px;font-size:12px}}.badge.ok{{background:#1f6f3f;color:#b7f7c8}}.badge.fail{{background:#7d2a2a;color:#ffd0d0}}
.alert{{padding:12px 14px;border-radius:8px;margin-bottom:16px}}.alert.error{{background:#3d1717;border:1px solid #8b3a3a;color:#ffd7d7}}.alert.ok{{background:#12351f;border:1px solid #2f7a4a;color:#d7ffe4}}
.muted{{color:#8b949e;font-size:13px}}code{{background:#0d1117;border:1px solid #30363d;border-radius:4px;padding:1px 5px}}
</style></head><body>
<header><h1>GitOps Self-Service Portal</h1><div class="muted">Prihlásený: {html.escape(actor)}</div></header>
<main>
{result_html}
{error_html}
<div class="panel">
<h2>Návrh zmeny menu (GitLab MR → Stategraph brána)</h2>
<p class="muted">Vyber verziu menu a názov zmeny. Portál cez GitLab API založí vetvu, commitne zmenu do
<code>stategraph-lab/main.tf</code> (variable <code>lab_revision</code>) a otvorí merge request.
Stategraph následne spustí <code>plan</code> a politiku; merge robíš ručne v GitLabe po zelenej kontrole.</p>
<form method="post" action="/portal/create">
<label for="target">Cieľ</label><select id="target" name="target">{options_target}</select>
<label for="version">Menu verzia</label><select id="version" name="version">{options_version}</select>
<label for="change_name">Názov zmeny</label><input id="change_name" name="change_name" value="{change_name}" placeholder="napr. jesenne-menu" maxlength="60" required>
<button type="submit">Vytvor merge request</button>
</form>
</div>
<div class="panel"><h2>Audit log (posledných 20 akcií)</h2>{audit_html}</div>
</main></body></html>"""


class PortalHandler(BaseHTTPRequestHandler):
    server_version = "GitOpsPortal/1.0"
    store: AuditStore
    gitlab: GitLabClient

    def log_message(self, fmt: str, *args) -> None:
        sys.stdout.write(
            json.dumps({"ts": utc_now(), "component": "gitops-portal", "message": fmt % args})
            + "\n"
        )
        sys.stdout.flush()

    def _actor(self) -> str:
        for h in ("X-Webauth-User", "X-Forwarded-User"):
            value = self.headers.get(h)
            if value:
                return value.split(",", 1)[0].strip()
        return "portal-user"

    def _client_ip(self) -> str:
        xff = self.headers.get("X-Forwarded-For")
        if xff:
            return xff.split(",", 1)[0].strip()
        return self.client_address[0]

    def _audit(self, **kw) -> None:
        entry = {
            "ts": utc_now(), "actor": kw.get("actor", "portal-user"),
            "client_ip": kw.get("client_ip", ""), "action": kw.get("action", "create_mr"),
            "target": kw.get("target", ""), "change_name": kw.get("change_name", ""),
            "menu_version": kw.get("menu_version", ""), "status": kw.get("status", "error"),
            "detail": kw.get("detail", ""), "branch": kw.get("branch", ""),
            "mr_iid": kw.get("mr_iid"), "mr_url": kw.get("mr_url", ""),
        }
        self.store.record(entry)
        sys.stdout.write(json.dumps({"component": "gitops-portal", "event": "audit", **entry}) + "\n")
        sys.stdout.flush()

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
        path = urllib.parse.urlparse(self.path).path
        if path == "/healthz":
            self._send_json(200, {"status": "ok"})
            return
        if path in ("/", "/index.html"):
            actor = self._actor()
            self._send_html(200, html_page(self.store.recent(), actor))
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = urllib.parse.urlparse(self.path).path
        if path not in ("/create", "/api/create"):
            self._send_json(404, {"error": "not found"})
            return
        actor = self._actor()
        client_ip = self._client_ip()
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length > 16384:
            self._send_json(413, {"error": "request too large"})
            return
        raw = self.rfile.read(length).decode("utf-8", errors="replace")
        form = {k: v[0] for k, v in urllib.parse.parse_qs(raw, keep_blank_values=True).items()}
        target = form.get("target", "")
        version = form.get("version", "")
        change_name = form.get("change_name", "").strip()
        if not self._origin_ok():
            err = "Zamietnuté: chýba alebo nesedí Origin/Referer (ochrana proti CSRF)."
            self._audit(actor=actor, client_ip=client_ip, target=target, change_name=change_name,
                        menu_version=version, status="error", detail=err)
            self._send_html(403, html_page(self.store.recent(), actor, error=err, form=form))
            return
        branch = ""
        try:
            validate_request(target, version, change_name)
            if not TOKEN:
                raise PortalError("Chýba PORTAL_GITLAB_TOKEN.")
            file_path = TARGETS[target]["file"]
            original = self.gitlab.get_file(file_path, "main")
            updated, old_version = set_lab_revision(original, version)
            branch = make_branch(target, version, change_name)
            self.gitlab.create_branch(branch, "main")
            message = (
                f"self-service({target}): menu {version} - {change_name}\n\n"
                f"Requested by {actor} via GitOps Self-Service Portal.\n"
            )
            commit = self.gitlab.commit_file(branch, file_path, updated, message)
            title = f"Self-service: {target} menu {version} - {change_name}"
            description = (
                f"## Self-service změna z GitOps Portálu\n\n"
                f"- **Requested by:** `{actor}`\n"
                f"- **Change name:** `{change_name}`\n"
                f"- **Target:** `{target}` (`{file_path}`)\n"
                f"- **Menu revision:** `{old_version}` → `{version}`\n"
                f"- **Commit:** `{commit.get('short_id', '')}`\n\n"
                "Stategraph spustí `tf/init`, `tf/plan`, `env` a `tf/conftest`. "
                "MR merguj ručne až po zelenom pláne a politike; token portálu nemá právo pushovať do `main`.\n"
            )
            mr = self.gitlab.create_merge_request(branch, title, description)
            detail = f"{file_path}: lab_revision {old_version} -> {version}; branch {branch}"
            self._audit(actor=actor, client_ip=client_ip, target=target, change_name=change_name,
                        menu_version=version, status="success", detail=detail, branch=branch,
                        mr_iid=mr.get("iid"), mr_url=mr.get("web_url", ""))
            result_html = (
                '<div class="alert ok"><strong>Merge request vytvorený.</strong><br>'
                f'Vetva: <code>{html.escape(branch)}</code> · '
                f'<a href="{html.escape(mr.get("web_url", ""))}" target="_blank" rel="noopener">'
                f'Open MR !{mr.get("iid")} v GitLabe</a><br>'
                "Ďalší krok: otvor MR, počkaj na Stategraph plan + Conftest a potom ho manuálne mergni."
                "</div>"
            )
            self._send_html(200, html_page(self.store.recent(), actor, result_html=result_html, form=form))
        except PortalError as exc:
            detail = str(exc)
            self._audit(actor=actor, client_ip=client_ip, target=target, change_name=change_name,
                        menu_version=version, status="error", detail=detail, branch=branch)
            self._send_html(400, html_page(self.store.recent(), actor, error=detail, form=form))
        except Exception as exc:  # noqa: BLE001 - never leak internals/token to the page
            detail = f"Neočakávaná chyba: {type(exc).__name__}"
            self._audit(actor=actor, client_ip=client_ip, target=target, change_name=change_name,
                        menu_version=version, status="error", detail=detail, branch=branch)
            self._send_html(500, html_page(self.store.recent(), actor, error=detail, form=form))


def build_server(host: str, port: int, store: AuditStore, gitlab: GitLabClient) -> ThreadingHTTPServer:
    class Handler(PortalHandler):
        pass

    Handler.store = store
    Handler.gitlab = gitlab
    return ThreadingHTTPServer((host, port), Handler)


def main() -> None:
    host, _, port_s = LISTEN.partition(":")
    store = AuditStore(AUDIT_DB)
    gitlab = GitLabClient(API_URL, PROJECT_ID, TOKEN)
    server = build_server(host or "0.0.0.0", int(port_s or "8080"), store, gitlab)
    sys.stdout.write(
        json.dumps({"ts": utc_now(), "component": "gitops-portal", "event": "start",
                    "listen": LISTEN, "gitlab_api": API_URL, "project": PROJECT_ID}) + "\n"
    )
    sys.stdout.flush()
    server.serve_forever()


if __name__ == "__main__":
    main()
