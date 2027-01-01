#!/usr/bin/env python3
"""lab-ci: GitHub-triggered CI that does not depend on GitHub Actions.

GitHub Actions is blocked on this account by a billing lock, so every workflow
run ends in startup_failure before a job is created. This daemon runs on the
cloud-worker node instead: it polls GitHub for new commits on main and new
commits on open pull requests, runs the same checks as .github/workflows/ci.yml,
builds the app images with podman, pushes them to the in-cluster registry and
reports commit statuses back to GitHub.

Only the Python standard library is required on the host; the telemetry tests
run in the same python:3.12-slim image the telemetry Dockerfile uses.
"""

from __future__ import annotations

import argparse
import base64
import fcntl
import json
import logging
import os
import shlex
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

LOG = logging.getLogger("lab-ci")

STATE_DIR = Path(os.environ.get("LAB_CI_STATE_DIR", "/var/lib/lab-ci"))
WORK_DIR = STATE_DIR / "work"
LOG_DIR = STATE_DIR / "logs"
STATE_FILE = STATE_DIR / "state.json"
RERUN_FILE = STATE_DIR / "rerun"
LOCK_FILE = STATE_DIR / "lock"

REPOSITORY = os.environ.get("GITHUB_REPOSITORY", "ondrejnr/k3s-gitops")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
DEFAULT_BRANCH = os.environ.get("LAB_CI_DEFAULT_BRANCH", "main")
POLL_SECONDS = int(os.environ.get("LAB_CI_POLL_SECONDS", "45"))
REGISTRY = os.environ.get("LAB_CI_REGISTRY", "192.168.93.10:30500")
REGISTRY_NAMESPACE = os.environ.get("LAB_CI_REGISTRY_NAMESPACE", "ondrej-group/k3s-gitops")
APP_VERSION = os.environ.get("LAB_CI_APP_VERSION", "1.1.0")
TLS_VERIFY = os.environ.get("LAB_CI_TLS_VERIFY", "true").lower() != "false"
PYTHON_TEST_IMAGE = os.environ.get("LAB_CI_PYTHON_IMAGE", "python:3.12-slim")
STATUS_PREFIX = os.environ.get("LAB_CI_STATUS_PREFIX", "lab-ci")
STATUS_DESCRIPTION_LIMIT = 140
LOG_RETENTION_DAYS = int(os.environ.get("LAB_CI_LOG_RETENTION_DAYS", "14"))

STOP_REQUESTED = False


class GitHubError(RuntimeError):
    def __init__(self, method: str, path: str, status: int, body: str) -> None:
        super().__init__(f"{method} {path}: HTTP {status}: {body[:500]}")
        self.status = status


class GitHub:
    def __init__(self, repository: str, token: str) -> None:
        self.repository = repository
        self.token = token

    def request(self, method: str, path: str, body: Optional[Dict[str, Any]] = None) -> Any:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(
            "https://api.github.com" + path,
            data=data,
            method=method,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {self.token}",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "lab-ci",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raise GitHubError(method, path, exc.code, exc.read().decode("utf-8", "replace")) from exc
        except urllib.error.URLError as exc:
            raise GitHubError(method, path, 0, str(exc.reason)) from exc
        if not raw:
            return None
        return json.loads(raw.decode("utf-8"))

    def get(self, path: str) -> Any:
        return self.request("GET", path)

    def set_status(self, sha: str, check: str, state: str, description: str) -> None:
        context = f"{STATUS_PREFIX}/{check}"
        text = " ".join(description.split())
        if len(text) > STATUS_DESCRIPTION_LIMIT:
            text = text[: STATUS_DESCRIPTION_LIMIT - 1] + "…"
        LOG.info("status %s %s: %s (%s)", sha[:8], context, state, text)
        try:
            self.request(
                "POST",
                f"/repos/{self.repository}/statuses/{sha}",
                {"state": state, "context": context, "description": text},
            )
        except GitHubError as exc:
            LOG.warning("could not post status %s on %s: %s", context, sha[:8], exc)


def run_logged(
    cmd: List[str],
    log_path: Path,
    cwd: Optional[Path] = None,
    env: Optional[Dict[str, str]] = None,
    timeout: int = 900,
) -> int:
    printable = " ".join(shlex.quote(str(part)) for part in cmd)
    LOG.info("run: %s", printable)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    with open(log_path, "a", encoding="utf-8") as log:
        log.write(f"$ {printable}\n")
        log.flush()
        try:
            proc = subprocess.run(
                [str(part) for part in cmd],
                cwd=str(cwd) if cwd else None,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                errors="replace",
                timeout=timeout,
            )
            output = proc.stdout or ""
            code = proc.returncode
        except subprocess.TimeoutExpired as exc:
            output = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
            output += f"\n[lab-ci] command timed out after {timeout}s\n"
            code = 124
        except FileNotFoundError as exc:
            output = f"[lab-ci] {exc}\n"
            code = 127
        log.write(output)
        log.flush()
    if code != 0:
        tail = "\n".join(output.strip().splitlines()[-15:])
        LOG.error("failed (exit %s), log %s\n%s", code, log_path, tail)
    return code


def job_log(sha: str, name: str) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return LOG_DIR / f"{stamp}-{sha[:8]}-{name}.log"


def log_name(path: Path) -> str:
    return path.name


def checkout(github: GitHub, sha: str, fetch_ref: str, dest: Path) -> Tuple[bool, str]:
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True, exist_ok=True)
    log_path = job_log(sha, "checkout")
    basic = base64.b64encode(f"x-access-token:{github.token}".encode("utf-8")).decode("ascii")
    env = os.environ.copy()
    env.update(
        {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "http.https://github.com/.extraHeader",
            "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {basic}",
            "GIT_TERMINAL_PROMPT": "0",
        }
    )
    steps = [
        ["git", "init", "-q"],
        ["git", "remote", "add", "origin", f"https://github.com/{github.repository}.git"],
        ["git", "fetch", "-q", "--depth", "1", "origin", fetch_ref],
        ["git", "-c", "advice.detachedHead=false", "checkout", "-q", "FETCH_HEAD"],
    ]
    for step in steps:
        if run_logged(step, log_path, cwd=dest, env=env, timeout=300) != 0:
            return False, log_name(log_path)
    proc = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=str(dest),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if proc.returncode != 0 or proc.stdout.strip() != sha:
        LOG.error("checkout of %s produced %r", sha, proc.stdout.strip())
        return False, log_name(log_path)
    return True, log_name(log_path)


def telemetry_test_cmd(workdir: Path) -> List[str]:
    smoke = (
        "from telemetry.detect import SeriesStats; s=SeriesStats(); "
        "[s.update(x) for x in (1.0, 2.0, 3.0)]; assert s.count == 3"
    )
    return app_test_cmd(workdir, "app/telemetry", smoke)


def telemetry_api_test_cmd(workdir: Path) -> List[str]:
    smoke = "from telemetry_api.app import app; assert app.title == 'lab-telemetry-api'"
    return app_test_cmd(workdir, "app/telemetry-api", smoke)


def app_test_cmd(workdir: Path, app_dir: str, smoke: str) -> List[str]:
    script = (
        "python -m pip install --no-cache-dir -q -r requirements.txt && "
        "python -m pytest tests -q && "
        f'python -c "{smoke}"'
    )
    return [
        "podman",
        "run",
        "--rm",
        "--network",
        "host",
        "-v",
        f"{workdir}:/src:Z",
        "-w",
        f"/src/{app_dir}",
        PYTHON_TEST_IMAGE,
        "sh",
        "-c",
        script,
    ]


Check = Tuple[str, List[str], int, str]

CHECKS: List[Check] = [
    ("manifests", ["bash", "scripts/ci/validate-manifests.sh"], 1200, "kubernetes manifests valid"),
    ("terraform", ["bash", "scripts/ci/validate-terraform.sh"], 900, "terraform valid"),
]

IMAGE_SPECS = [
    ("demo", "app", "app/Dockerfile"),
    ("telemetry", "app/telemetry", "app/telemetry/Dockerfile"),
    ("telemetry-api", "app/telemetry-api", "app/telemetry-api/Dockerfile"),
]


def run_check(name: str, cmd: List[str], workdir: Path, sha: str, timeout: int, ok_text: str, github: GitHub) -> bool:
    log_path = job_log(sha, name)
    code = run_logged(cmd, log_path, cwd=workdir, timeout=timeout)
    if code == 0:
        github.set_status(sha, name, "success", ok_text)
        return True
    github.set_status(sha, name, "failure", f"exit {code}; log {log_name(log_path)}")
    return False


def build_and_push(github: GitHub, workdir: Path, sha: str, release: bool) -> bool:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    short = sha[:8]
    release_tag = f"main-{stamp}-{short}"
    built: List[Tuple[str, List[str]]] = []
    for name, context, dockerfile in IMAGE_SPECS:
        repository = f"{REGISTRY}/{REGISTRY_NAMESPACE}/{name}"
        tags = [f"{repository}:{sha}"]
        if release:
            tags.append(f"{repository}:{release_tag}")
        cmd = [
            "podman",
            "build",
            "--network",
            "host",
            "-f",
            dockerfile,
            "--build-arg",
            f"VCS_REF={sha}",
        ]
        if name == "demo":
            cmd += ["--build-arg", f"APP_VERSION={APP_VERSION}"]
        for tag in tags:
            cmd += ["-t", tag]
        cmd.append(context)
        log_path = job_log(sha, f"build-{name}")
        if run_logged(cmd, log_path, cwd=workdir, timeout=1500) != 0:
            github.set_status(sha, "images", "failure", f"{name} build failed; log {log_name(log_path)}")
            return False
        built.append((name, tags))

    for name, tags in built:
        for tag in tags:
            push = ["podman", "push"]
            if not TLS_VERIFY:
                push.append("--tls-verify=false")
            push.append(tag)
            log_path = job_log(sha, f"push-{name}")
            if run_logged(push, log_path, timeout=600) != 0:
                github.set_status(sha, "images", "failure", f"{name} push failed; log {log_name(log_path)}")
                return False

    message = f"pushed {release_tag} @ {short}" if release else f"pushed pull request images @ {short}"
    LOG.info("images done: %s", message)
    github.set_status(sha, "images", "success", message)
    return True


def process_commit(
    github: GitHub,
    ref_key: str,
    sha: str,
    fetch_ref: str,
    should_build: bool,
    is_main: bool,
) -> None:
    LOG.info("=== processing %s @ %s (build=%s) ===", ref_key, sha[:8], should_build)
    for name in ("manifests", "terraform", "test-telemetry"):
        github.set_status(sha, name, "pending", "queued on cloud-worker")
    if should_build and is_main:
        github.set_status(sha, "images", "pending", "waiting for validation")

    workdir = WORK_DIR / f"{ref_key.replace('/', '-')}-{sha[:12]}"
    ok, checkout_log = checkout(github, sha, fetch_ref, workdir)
    if not ok:
        for name in ("manifests", "terraform", "test-telemetry"):
            github.set_status(sha, name, "failure", f"checkout failed; log {checkout_log}")
        if should_build and is_main:
            github.set_status(sha, "images", "failure", "not run: checkout failed")
        shutil.rmtree(workdir, ignore_errors=True)
        return

    checks_ok = True
    for name, cmd, timeout, ok_text in CHECKS:
        if not run_check(name, cmd, workdir, sha, timeout, ok_text, github):
            checks_ok = False
    if not run_check(
        "test-telemetry",
        telemetry_test_cmd(workdir),
        workdir,
        sha,
        900,
        "telemetry tests passed",
        github,
    ):
        checks_ok = False
    if not run_check(
        "test-telemetry-api",
        telemetry_api_test_cmd(workdir),
        workdir,
        sha,
        900,
        "telemetry-api tests passed",
        github,
    ):
        checks_ok = False

    if should_build and checks_ok:
        if is_main:
            images_ok = build_and_push(github, workdir, sha, release=True)
        else:
            github.set_status(sha, "images", "pending", "building pull request images")
            images_ok = build_and_push(github, workdir, sha, release=False)
        LOG.info("%s images: %s", ref_key, "success" if images_ok else "failure")
    elif should_build:
        LOG.warning("%s: skipping image build because validation failed", ref_key)
        if is_main:
            github.set_status(sha, "images", "failure", "not run: validation failed")

    shutil.rmtree(workdir, ignore_errors=True)
    LOG.info("=== finished %s @ %s: checks=%s ===", ref_key, sha[:8], "success" if checks_ok else "failure")


def compare_touches_app(github: GitHub, base: str, head: str) -> bool:
    try:
        data = github.get(f"/repos/{github.repository}/compare/{base}...{head}")
    except GitHubError as exc:
        LOG.warning("compare %s...%s failed (%s); assuming app changed", base[:8], head[:8], exc)
        return True
    files = data.get("files") if isinstance(data, dict) else None
    if not files:
        LOG.info("compare %s...%s returned no file list; assuming app changed", base[:8], head[:8])
        return True
    app_changed = any(str(item.get("filename", "")).startswith("app/") for item in files)
    LOG.info("compare %s...%s: %d files, app changed=%s", base[:8], head[:8], len(files), app_changed)
    return app_changed


def pull_touches_app(github: GitHub, number: int) -> bool:
    page = 1
    while page <= 30:
        try:
            files = github.get(f"/repos/{github.repository}/pulls/{number}/files?per_page=100&page={page}")
        except GitHubError as exc:
            LOG.warning("listing files of PR #%s failed (%s); assuming app changed", number, exc)
            return True
        if not isinstance(files, list):
            return True
        if any(str(item.get("filename", "")).startswith("app/") for item in files):
            return True
        if len(files) < 100:
            return False
        page += 1
    return True


def load_state() -> Dict[str, Any]:
    if not STATE_FILE.exists():
        return {"main": None, "prs": {}}
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        LOG.warning("state file unreadable (%s); starting fresh", exc)
        return {"main": None, "prs": {}}
    state.setdefault("main", None)
    state.setdefault("prs", {})
    return state


def save_state(state: Dict[str, Any]) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, STATE_FILE)


def apply_rerun_requests(state: Dict[str, Any]) -> bool:
    if not RERUN_FILE.exists():
        return False
    try:
        keys = {line.strip() for line in RERUN_FILE.read_text(encoding="utf-8").splitlines() if line.strip()}
    except OSError as exc:
        LOG.warning("could not read rerun request: %s", exc)
        return False
    RERUN_FILE.unlink(missing_ok=True)
    changed = False
    for key in keys:
        if key == "main" and state.get("main") is not None:
            state["main"] = None
            changed = True
        elif key.isdigit() and key in state.get("prs", {}):
            del state["prs"][key]
            changed = True
        LOG.info("rerun requested for %s", key)
    return changed


def list_open_pulls(github: GitHub) -> List[Dict[str, Any]]:
    pulls: List[Dict[str, Any]] = []
    page = 1
    while page <= 20:
        batch = github.get(f"/repos/{github.repository}/pulls?state=open&per_page=100&page={page}")
        if not isinstance(batch, list) or not batch:
            break
        pulls.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return pulls


def cleanup_old_logs() -> None:
    if not LOG_DIR.exists():
        return
    cutoff = time.time() - LOG_RETENTION_DAYS * 86400
    for entry in LOG_DIR.iterdir():
        try:
            if entry.is_file() and entry.stat().st_mtime < cutoff:
                entry.unlink()
        except OSError:
            pass


def poll_once(github: GitHub, state: Dict[str, Any]) -> None:
    if apply_rerun_requests(state):
        save_state(state)

    branch = github.get(f"/repos/{github.repository}/branches/{DEFAULT_BRANCH}")
    head_sha = str(branch["commit"]["sha"])
    previous = state.get("main")
    previous_sha = str(previous["sha"]) if isinstance(previous, dict) and previous.get("sha") else None
    if head_sha != previous_sha:
        LOG.info(
            "new %s commit %s (previous %s)",
            DEFAULT_BRANCH,
            head_sha[:8],
            previous_sha[:8] if previous_sha else "none",
        )
        app_changed = True if previous_sha is None else compare_touches_app(github, previous_sha, head_sha)
        process_commit(
            github,
            ref_key="main",
            sha=head_sha,
            fetch_ref=f"refs/heads/{DEFAULT_BRANCH}",
            should_build=app_changed,
            is_main=True,
        )
        state["main"] = {"sha": head_sha}
        save_state(state)

    open_pulls = list_open_pulls(github)
    open_numbers = set()
    for pull in open_pulls:
        if pull.get("base", {}).get("ref") != DEFAULT_BRANCH:
            continue
        number = int(pull["number"])
        open_numbers.add(str(number))
        head = pull.get("head", {})
        sha = str(head.get("sha", ""))
        if not sha or state["prs"].get(str(number)) == sha:
            continue
        LOG.info("PR #%s head %s is new", number, sha[:8])
        app_changed = pull_touches_app(github, number)
        process_commit(
            github,
            ref_key=f"pr-{number}",
            sha=sha,
            fetch_ref=f"refs/pull/{number}/head",
            should_build=app_changed,
            is_main=False,
        )
        state["prs"][str(number)] = sha
        save_state(state)

    stale = [key for key in state["prs"] if key not in open_numbers]
    if stale:
        for key in stale:
            del state["prs"][key]
        save_state(state)


def handle_signal(signum: int, _frame: Any) -> None:
    global STOP_REQUESTED
    STOP_REQUESTED = True
    LOG.info("received signal %s, stopping after current step", signum)


def main() -> int:
    parser = argparse.ArgumentParser(description="GitHub-polling CI runner for the k3s lab")
    parser.add_argument("--once", action="store_true", help="run a single poll cycle and exit")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
    if not TOKEN:
        LOG.error("GITHUB_TOKEN is not set")
        return 2

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    lock = open(LOCK_FILE, "w", encoding="utf-8")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        LOG.error("another lab-ci instance holds %s", LOCK_FILE)
        return 1

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    github = GitHub(REPOSITORY, TOKEN)
    state = load_state()
    LOG.info(
        "lab-ci started: repo=%s branch=%s registry=%s/%s poll=%ss state=%s",
        REPOSITORY,
        DEFAULT_BRANCH,
        REGISTRY,
        REGISTRY_NAMESPACE,
        POLL_SECONDS,
        STATE_FILE,
    )
    cleanup_old_logs()
    while not STOP_REQUESTED:
        try:
            poll_once(github, state)
        except GitHubError as exc:
            LOG.error("GitHub request failed: %s", exc)
        except Exception:  # keep the daemon alive across unexpected pipeline errors
            LOG.exception("poll cycle failed")
        if args.once or STOP_REQUESTED:
            break
        deadline = time.time() + POLL_SECONDS
        while time.time() < deadline and not STOP_REQUESTED:
            time.sleep(min(1.0, max(0.0, deadline - time.time())))
    LOG.info("lab-ci stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
