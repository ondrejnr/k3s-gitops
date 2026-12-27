#!/usr/bin/env python3
"""Flux Dashboard - live overview of GitOps reconciliation in the lab.

A tiny, dependency-free read-only dashboard over the Flux CRDs. It lists
Kustomizations, HelmReleases and sources straight from the Kubernetes API
with its own read-only ServiceAccount, refreshes in the browser every 15 s
and links every object to the Flux Status UI for details and actions.
Authentication is delegated to Authentik via the Traefik forwardAuth
middleware (the same pattern Headlamp uses).
"""

from __future__ import annotations

import html
import json
import os
import ssl
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LISTEN = os.environ.get("DASHBOARD_LISTEN", "0.0.0.0:8081")
K8S_API = os.environ.get("DASHBOARD_K8S_API", "https://kubernetes.default.svc")
FLUX_STATUS_URL = os.environ.get("DASHBOARD_FLUX_STATUS_URL", "https://192.168.93.10")
BASE_URL = os.environ.get("DASHBOARD_BASE_URL", "https://192.168.93.10/flux-dashboard")
BASE_PATH = urllib.parse.urlparse(BASE_URL).path.rstrip("/") or ""
REFRESH_SECONDS = int(os.environ.get("DASHBOARD_REFRESH", "15"))

KINDS = [
    ("Kustomization", "kustomizations", "kustomize.toolkit.fluxcd.io"),
    ("HelmRelease", "helmreleases", "helm.toolkit.fluxcd.io"),
    ("GitRepository", "gitrepositories", "source.toolkit.fluxcd.io"),
    ("HelmRepository", "helmrepositories", "source.toolkit.fluxcd.io"),
    ("OCIRepository", "ocirepositories", "source.toolkit.fluxcd.io"),
    ("ImageUpdateAutomation", "imageupdateautomations", "image.toolkit.fluxcd.io"),
]

STATUS_COLORS = {
    "Ready": "ok",
    "Failed": "fail",
    "Progressing": "prog",
    "Suspended": "susp",
}


def _load_token() -> str:
    with open("/var/run/secrets/kubernetes.io/serviceaccount/token") as f:
        return f.read().strip()


def _load_ca() -> ssl.SSLContext:
    return ssl.create_default_context(cafile="/var/run/secrets/kubernetes.io/serviceaccount/ca.crt")


TOKEN = _load_token()
SSL_CTX = _load_ca()


def api_get(path: str) -> dict:
    req = urllib.request.Request(
        K8S_API + path,
        headers={"Authorization": "Bearer " + TOKEN, "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, context=SSL_CTX, timeout=10) as r:
        return json.load(r)


def condition_of(obj: dict) -> tuple[str, str]:
    """Return (status, message) of the Ready condition, or Unknown.

    Flux sets condition status to True/False/String; map to the labels the
    UI shows. A Ready condition with status True means Ready, False means
    Failed, anything else (e.g. Unknown, or a missing Ready condition with
    a Suspended condition present) falls through.
    """
    conds = (obj.get("status") or {}).get("conditions") or []
    ready = next((c for c in conds if c.get("type") == "Ready"), None)
    if ready is not None:
        raw = ready.get("status", "")
        if raw == "True":
            return "Ready", ready.get("message", "")
        if raw == "False":
            return "Failed", ready.get("message", "")
        return raw or "Unknown", ready.get("message", "")
    if any(c.get("type") == "Suspended" for c in conds):
        suspended = next(c for c in conds if c.get("type") == "Suspended")
        if suspended.get("status") == "True":
            return "Suspended", suspended.get("message", "")
    return "Unknown", ""


def collect() -> dict:
    out: dict = {"generated": int(time.time()), "kinds": {}}
    for kind, plural, group in KINDS:
        try:
            data = api_get(f"/apis/{group}/v1/{plural}")
        except Exception as e:  # noqa: BLE001
            out["kinds"][kind] = {"error": str(e), "items": []}
            continue
        items = []
        for it in data.get("items", []):
            status, message = condition_of(it)
            items.append({
                "name": it["metadata"]["name"],
                "namespace": it["metadata"]["namespace"],
                "status": status,
                "message": message,
            })
        items.sort(key=lambda x: (x["namespace"], x["name"]))
        out["kinds"][kind] = {"items": items}
    return out


def counts(snapshot: dict) -> dict:
    c = {"Ready": 0, "Failed": 0, "Progressing": 0, "Suspended": 0, "Unknown": 0}
    for kind in snapshot["kinds"].values():
        for it in kind["items"]:
            c[it["status"]] = c.get(it["status"], 0) + 1
    return c


PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Flux Dashboard</title>
<style>
:root {
  --bg: #0b1220; --panel: #111a2c; --panel2: #0e1626; --line: #1e2a44;
  --text: #dbe4f3; --muted: #7d8aa5; --ok: #34d399; --fail: #f87171;
  --prog: #fbbf24; --susp: #94a3b8; --unk: #64748b; --accent: #6366f1;
}
* { box-sizing: border-box; margin: 0; padding: 0; }
body { background: var(--bg); color: var(--text); font: 14px/1.5 "Segoe UI", system-ui, sans-serif; padding: 24px; }
header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; flex-wrap: wrap; gap: 12px; }
h1 { font-size: 20px; font-weight: 600; }
h1 small { color: var(--muted); font-weight: 400; margin-left: 10px; }
.links a { color: var(--accent); text-decoration: none; margin-left: 16px; font-size: 13px; }
.links a:hover { text-decoration: underline; }
.summary { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 12px; margin-bottom: 20px; }
.stat { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 14px 16px; }
.stat .num { font-size: 26px; font-weight: 700; }
.stat .lbl { color: var(--muted); font-size: 12px; text-transform: uppercase; letter-spacing: 0.5px; }
.num.ok { color: var(--ok); } .num.fail { color: var(--fail); }
.num.prog { color: var(--prog); } .num.susp { color: var(--susp); } .num.unk { color: var(--unk); }
section { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; margin-bottom: 20px; overflow: hidden; }
section > h2 { font-size: 14px; padding: 12px 16px; border-bottom: 1px solid var(--line); color: var(--muted); text-transform: uppercase; letter-spacing: 0.5px; display: flex; justify-content: space-between; }
section > h2 .cnt { color: var(--text); }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
td, th { padding: 8px 16px; text-align: left; border-top: 1px solid var(--line); }
th { color: var(--muted); font-weight: 500; font-size: 12px; text-transform: uppercase; }
tr:hover td { background: var(--panel2); }
a.res { color: var(--text); text-decoration: none; }
a.res:hover { color: var(--accent); }
.badge { display: inline-block; padding: 1px 8px; border-radius: 999px; font-size: 11px; font-weight: 600; }
.badge.ok { background: rgba(52,211,153,.15); color: var(--ok); }
.badge.fail { background: rgba(248,113,113,.15); color: var(--fail); }
.badge.prog { background: rgba(251,191,36,.15); color: var(--prog); }
.badge.susp { background: rgba(148,163,184,.15); color: var(--susp); }
.badge.unk { background: rgba(100,116,139,.15); color: var(--unk); }
.msg { color: var(--muted); font-size: 12px; max-width: 480px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.msg.fail { color: var(--fail); }
footer { color: var(--muted); font-size: 12px; text-align: center; margin-top: 8px; }
#refresh { color: var(--muted); font-size: 12px; margin-right: 16px; }
</style>
</head>
<body>
<header>
  <h1>Flux Dashboard <small>k3s-lab GitOps</small></h1>
  <div class="links">
    <span id="refresh"></span>
    <a href="@@FLUX_STATUS_URL@@/resources">Flux Status</a>
    <a href="https://192.168.93.10/headlamp">Headlamp</a>
  </div>
</header>
<div class="summary" id="summary"></div>
<div id="sections"></div>
<footer>Read-only view &middot; details and actions in Flux Status &middot; auto-refresh every @@REFRESH@@s</footer>
<script>
const FLUX_STATUS = @@FLUX_STATUS_JS@@;
const BASE = @@BASE_PATH_JS@@;
const KINDS = @@KINDS_JS@@;
const REFRESH = @@REFRESH@@;
let snapshot = null;

function badge(status) {
  const cls = ({Ready: "ok", Failed: "fail", Progressing: "prog", Suspended: "susp"})[status] || "unk";
  return `<span class="badge ${cls}">${status}</span>`;
}

function esc(s) {
  const d = document.createElement("div");
  d.textContent = String(s);
  return d.innerHTML;
}

function render() {
  if (!snapshot) return;
  const c = snapshot.counts;
  document.getElementById("summary").innerHTML = [
    ["Ready", c.Ready, "ok"], ["Failed", c.Failed, "fail"],
    ["Progressing", c.Progressing, "prog"], ["Suspended", c.Suspended, "susp"],
    ["Unknown", c.Unknown, "unk"],
  ].map(([l, n, cls]) => `<div class="stat"><div class="num ${cls}">${n}</div><div class="lbl">${l}</div></div>`).join("");
  let out = "";
  for (const kind of KINDS) {
    const k = snapshot.kinds[kind];
    if (!k) continue;
    const items = k.items || [];
    if (k.error) {
      out += `<section><h2>${kind} <span class="cnt">error</span></h2><table><tr><td class="msg fail">${esc(k.error)}</td></tr></table></section>`;
      continue;
    }
    if (!items.length) continue;
    const rows = items.map(it => {
      const url = `${FLUX_STATUS}/resource/${kind}/${encodeURIComponent(it.namespace)}/${encodeURIComponent(it.name)}`;
      return `<tr><td><a class="res" href="${url}" target="_blank" rel="noopener">${esc(it.namespace)}/${esc(it.name)}</a></td>` +
        `<td>${badge(it.status)}</td><td class="msg ${it.status === "Failed" ? "fail" : ""}" title="${esc(it.message)}">${esc(it.message || "\u2014")}</td></tr>`;
    }).join("");
    out += `<section><h2>${kind} <span class="cnt">${items.length}</span></h2>` +
      `<table><tr><th>Object</th><th>Status</th><th>Message</th></tr>${rows}</table></section>`;
  }
  document.getElementById("sections").innerHTML = out;
  document.getElementById("refresh").textContent = "updated " + new Date(snapshot.generated * 1000).toLocaleTimeString();
}

async function poll() {
  try {
    const r = await fetch(BASE + "/api/snapshot", {cache: "no-store"});
    if (r.ok) snapshot = await r.json();
  } catch (e) { /* keep last snapshot */ }
  render();
}

poll();
setInterval(poll, REFRESH * 1000);
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?")[0]
        if BASE_PATH and path.startswith(BASE_PATH):
            path = path[len(BASE_PATH):] or "/"
        if path == "/healthz":
            self._send(200, b'{"status":"ok"}', "application/json")
            return
        if path == "/api/snapshot":
            try:
                snap = collect()
                snap["counts"] = counts(snap)
                self._send(200, json.dumps(snap).encode(), "application/json")
            except Exception as e:  # noqa: BLE001
                self._send(500, json.dumps({"error": str(e)}).encode(), "application/json")
            return
        if path == "/":
            body = (
                PAGE
                .replace("@@FLUX_STATUS_URL@@", html.escape(FLUX_STATUS_URL, quote=True))
                .replace("@@FLUX_STATUS_JS@@", json.dumps(FLUX_STATUS_URL))
                .replace("@@KINDS_JS@@", json.dumps([k[0] for k in KINDS]))
                .replace("@@REFRESH@@", str(REFRESH_SECONDS))
                .replace("@@BASE_PATH_JS@@", json.dumps(BASE_PATH))
            ).encode()
            self._send(200, body, "text/html; charset=utf-8")
            return
        self._send(404, b'{"error":"not found"}', "application/json")

    def log_message(self, fmt: str, *args) -> None:  # noqa: N802
        print(json.dumps({"ts": time.time(), "msg": fmt % args}), flush=True)


if __name__ == "__main__":
    host, port = LISTEN.rsplit(":", 1)
    srv = ThreadingHTTPServer((host, int(port)), Handler)
    print(json.dumps({"ts": time.time(), "msg": f"flux-dashboard listening on {LISTEN}"}), flush=True)
    srv.serve_forever()
