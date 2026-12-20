#!/usr/bin/env python3
"""Merge a Flux image update pull request once its GitHub checks pass."""
import json
import os
import sys
import time
import urllib.error
import urllib.request

token = os.environ["AUTOMATION_TOKEN"]
repo = os.environ["REPO"]
sha = os.environ["SHA"]
api = "https://api.github.com"
headers = {
    "Authorization": f"Bearer {token}",
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "Content-Type": "application/json",
    "User-Agent": "k3s-lab-image-updates",
}
BRANCH = "flux/image-updates"
# The pull request event runs ci.yml; build.yml only runs for app/ changes.
REQUIRED_CHECKS = ("manifests", "terraform", "test-telemetry")


def call(method, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(api + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")[:300]
        raise RuntimeError(f"{method} {path} -> HTTP {error.code}: {detail}") from None


project = call("GET", f"/repos/{repo}")
assert project["full_name"] == "ondrejnr/k3s-gitops", "unexpected repository"
assert project["private"] is True, "refusing a non-private repository"

opened = call("GET", f"/repos/{repo}/pulls?state=open&head=ondrejnr:{BRANCH}&base=main&per_page=100")
if opened:
    pull = opened[0]
    print(f"Reusing pull request #{pull['number']}.", flush=True)
else:
    pull = call("POST", f"/repos/{repo}/pulls", {
        "head": BRANCH,
        "base": "main",
        "title": "chore(images): update app images",
        "body": "Automated by Flux image automation. Merged after the pull request checks pass.",
    })
    print(f"Opened pull request #{pull['number']}.", flush=True)
number = pull["number"]
assert pull["head"]["ref"] == BRANCH and pull["base"]["ref"] == "main"

deadline = time.monotonic() + 780
last = None
while True:
    runs = call("GET", f"/repos/{repo}/commits/{sha}/check-runs?per_page=100")["check_runs"]
    relevant = {run["name"]: run for run in runs if run["name"] in REQUIRED_CHECKS}
    states = {name: (run["status"], run.get("conclusion")) for name, run in sorted(relevant.items())}
    if states != last:
        print(f"Checks for {sha[:8]}: {states}", flush=True)
        last = states
    if len(relevant) < len(REQUIRED_CHECKS):
        pending = True
    else:
        failed = [
            name for name, run in relevant.items()
            if run["status"] == "completed" and run.get("conclusion") not in ("success", "neutral", "skipped")
        ]
        if failed:
            print(f"Checks failed ({', '.join(failed)}); pull request #{number} stays open.", flush=True)
            sys.exit(0)
        pending = any(run["status"] != "completed" for run in relevant.values())
    if not pending:
        break
    if time.monotonic() >= deadline:
        print(f"Checks still running after 13 minutes; pull request #{number} stays open.", flush=True)
        sys.exit(0)
    time.sleep(15)

merged = call("PUT", f"/repos/{repo}/pulls/{number}/merge", {
    "sha": sha,
    "merge_method": "squash",
    "commit_title": f"chore(images): update app images (#{number})",
})
assert merged.get("merged") is True and merged.get("sha"), "GitHub did not merge the update"
print(f"Merged #{number} for {sha} as {merged['sha']}.", flush=True)
try:
    call("DELETE", f"/repos/{repo}/git/refs/heads/{BRANCH}")
except RuntimeError as error:
    print(f"Branch cleanup: {error}", flush=True)
