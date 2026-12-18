#!/usr/bin/env python3
"""Merge a Flux image update only after its real GitLab merge-request pipeline passes."""
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.request

token = os.environ["LAB_AUTOMATION_TOKEN"]
sha = os.environ["CI_COMMIT_SHA"]
api = f"{os.environ['CI_API_V4_URL']}/projects/{os.environ['CI_PROJECT_ID']}"
context = ssl.create_default_context(cafile=os.environ["CI_SERVER_TLS_CA_FILE"])
headers = {"PRIVATE-TOKEN": token, "Content-Type": "application/json"}


def call(method, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(api + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, context=context, timeout=30) as response:
        return json.load(response)


def find_mr_pipeline(iid):
    pipelines = call("GET", f"/merge_requests/{iid}/pipelines?per_page=100")
    matches = [p for p in pipelines if p["sha"] == sha and p["source"] == "merge_request_event"]
    return max(matches, key=lambda p: p["id"])["id"] if matches else None


project = call("GET", "")
assert project["path_with_namespace"] == "ondrej-group/k3s-gitops", "unexpected project"
assert project["visibility"] == "private", "refusing a non-private project"

opened = call("GET", "/merge_requests?state=opened&source_branch=flux%2Fimage-updates&target_branch=main&per_page=100")
if opened:
    mr = opened[0]
    iid = mr["iid"]
    assert mr["source_branch"] == "flux/image-updates" and mr["target_branch"] == "main"
    print(f"Reusing merge request !{iid}.", flush=True)
else:
    mr = call("POST", "/merge_requests", {
        "source_branch": "flux/image-updates",
        "target_branch": "main",
        "title": "chore(images): update app images",
        "description": "Automated by Flux image automation. Merge only after the validation pipeline succeeds.",
        "remove_source_branch": True,
        "squash": True,
    })
    iid = mr["iid"]
    assert mr["source_branch"] == "flux/image-updates" and mr["target_branch"] == "main"
    print(f"Opened merge request !{iid}.", flush=True)

pipeline_id = None
for _ in range(20):
    pipeline_id = find_mr_pipeline(iid)
    if pipeline_id:
        break
    time.sleep(2)

if not pipeline_id:
    try:
        created = call("POST", f"/merge_requests/{iid}/pipelines", {})
        pipeline_id = created["id"]
        print(f"Triggered merge request pipeline {pipeline_id}.", flush=True)
    except urllib.error.HTTPError as error:
        if error.code not in (400, 405, 409):
            raise
        for _ in range(5):
            pipeline_id = find_mr_pipeline(iid)
            if pipeline_id:
                break
            time.sleep(2)
        if not pipeline_id:
            raise RuntimeError(f"Could not find or trigger an MR validation pipeline for !{iid}")
else:
    print(f"Waiting for merge request pipeline {pipeline_id}.", flush=True)

deadline = time.monotonic() + 780
last = None
while True:
    pipeline = call("GET", f"/pipelines/{pipeline_id}")
    assert pipeline["sha"] == sha
    status = pipeline["status"]
    if status != last:
        print(f"Merge request pipeline {pipeline_id}: {status}.", flush=True)
        last = status
    if status == "success":
        break
    if status in ("failed", "canceled", "skipped", "manual"):
        print(f"Validation pipeline {pipeline_id} is {status}; merge request !{iid} stays open.", flush=True)
        sys.exit(0)
    if time.monotonic() >= deadline:
        raise TimeoutError(f"Merge request pipeline {pipeline_id} is still {status}")

merged = call("PUT", f"/merge_requests/{iid}/merge", {
    "sha": sha,
    "squash": True,
    "should_remove_source_branch": True,
})
assert merged["state"] == "merged" and merged.get("merge_commit_sha"), "GitLab did not merge the update"
print(f"Merged !{iid} for {sha} as {merged['merge_commit_sha']}.", flush=True)
