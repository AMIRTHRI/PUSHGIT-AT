#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PUSHGIT-AT — Smart GitHub Push, Build & Release Automation
PROGRAMMER : AMIR TAHERI

Push folders or ZIP archives to GitHub, manage repositories, trigger/watch
GitHub Actions builds (Android APK and more), publish releases, generate
bilingual READMEs and auto-diagnose Git/GitHub/Gradle problems.

Run:        python pushgit_at.py
Bootstrap:  python pushgit_at.py --bootstrap     (creates the whole project)
Help:       python pushgit_at.py --help
"""
from __future__ import annotations

import argparse
import base64
import getpass
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

APP_NAME = "PUSHGIT-AT"
APP_VERSION = "2.0.0"
PROGRAMMER = "AMIR TAHERI"
DEFAULT_TELEGRAM = "@YOUR_CHANNEL"   # change it in Settings (or edit here)


# ============================================================================
# Dependencies (auto-install, Termux friendly)
# ============================================================================
def _pip_install(pkg):
    return subprocess.call([sys.executable, "-m", "pip", "install", "--quiet", pkg]) == 0


def ensure_module(mod, pkg=None):
    try:
        return __import__(mod)
    except ImportError:
        if _pip_install(pkg or mod):
            try:
                return __import__(mod)
            except ImportError:
                return None
        return None


for _m, _p in (("requests", "requests"), ("rich", "rich")):
    if ensure_module(_m, _p) is None:
        print(f"[{APP_NAME}] Could not install '{_p}'. Run: pip install {_p}")
        sys.exit(1)

import requests  # noqa: E402
from rich import box  # noqa: E402
from rich.align import Align  # noqa: E402
from rich.console import Console  # noqa: E402
from rich.live import Live  # noqa: E402
from rich.markup import escape  # noqa: E402
from rich.panel import Panel  # noqa: E402
from rich.progress import (BarColumn, Progress, SpinnerColumn, TaskProgressColumn,  # noqa: E402
                           TextColumn, TimeElapsedColumn)
from rich.prompt import Confirm, Prompt  # noqa: E402
from rich.rule import Rule  # noqa: E402
from rich.table import Table  # noqa: E402
from rich.text import Text  # noqa: E402

console = Console(highlight=False)

CONFIG_DIR = Path.home() / ".pushgit_at"
CONFIG_FILE = CONFIG_DIR / "config.json"
LOG_FILE = CONFIG_DIR / "pushgit_at.log"
WORK_DIR = CONFIG_DIR / "work"
DIST_DIR = CONFIG_DIR / "dist"
GITHUB_API = "https://api.github.com"

ASSUME_YES = False
PROXY = None
SECRETS = set()


class UserAbort(Exception):
    pass


# ============================================================================
# Small helpers
# ============================================================================
def redact(s):
    for sec in SECRETS:
        if sec:
            s = s.replace(sec, "***")
    return re.sub(r"(ghp_|gho_|ghs_|github_pat_)[A-Za-z0-9_]{20,}", "***", s)


def slug(name):
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-.") or "project"


def human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def clean_path(raw):
    return Path(raw.strip().strip("'\"")).expanduser().resolve()


def ask(msg, default="", choices=None, secret=False):
    if secret:
        return getpass.getpass(f"{msg}: ").strip()
    if ASSUME_YES:
        return default
    return Prompt.ask(f"[bold cyan]{msg}[/]", default=default, choices=choices,
                      show_default=bool(default))


def confirm(msg, default=True):
    if ASSUME_YES:
        return default
    return Confirm.ask(f"[bold yellow]{msg}[/]", default=default)


def open_url(url):
    for cmd in (["termux-open-url", url], ["xdg-open", url], ["open", url]):
        if shutil.which(cmd[0]):
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
    console.print(f"[underline cyan]{url}[/]")


def make_progress():
    return Progress(SpinnerColumn("dots12", style="bright_cyan"),
                    TextColumn("[bold white]{task.description}"),
                    BarColumn(bar_width=28, complete_style="bright_green",
                              finished_style="green", pulse_style="bright_cyan"),
                    TaskProgressColumn(), TimeElapsedColumn(), console=console)


# ============================================================================
# Config
# ============================================================================
class Config:
    DEFAULTS = {"default_branch": "main", "telegram": DEFAULT_TELEGRAM, "animations": True,
                "default_private": False, "commit_message": "Update via PUSHGIT-AT",
                "workflow_file": "android-build.yml", "proxy": ""}

    def __init__(self):
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        try:
            if LOG_FILE.exists() and LOG_FILE.stat().st_size > 1_000_000:
                LOG_FILE.replace(LOG_FILE.with_suffix(".old"))
        except OSError:
            pass
        try:
            self.data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            self.data = {}

    def get(self, key, default=None):
        if key == "github_token":
            env = os.environ.get("PUSHGIT_TOKEN") or os.environ.get("GITHUB_TOKEN")
            if env:
                return env
        val = self.data.get(key)
        return self.DEFAULTS.get(key, default) if val is None else val

    def set(self, key, value):
        self.data[key] = value
        CONFIG_FILE.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
        try:
            os.chmod(CONFIG_FILE, 0o600)
        except OSError:
            pass


# ============================================================================
# Colors, logo, banner
# ============================================================================
_GLYPHS = {
    "P": ["██████╗ ", "██╔══██╗", "██████╔╝", "██╔═══╝ ", "██║     ", "╚═╝     "],
    "U": ["██╗   ██╗", "██║   ██║", "██║   ██║", "██║   ██║", "╚██████╔╝", " ╚═════╝ "],
    "S": ["███████╗", "██╔════╝", "███████╗", "╚════██║", "███████║", "╚══════╝"],
    "H": ["██╗  ██╗", "██║  ██║", "███████║", "██╔══██║", "██║  ██║", "╚═╝  ╚═╝"],
    "G": [" ██████╗ ", "██╔════╝ ", "██║  ███╗", "██║   ██║", "╚██████╔╝", " ╚═════╝ "],
    "I": ["██╗", "██║", "██║", "██║", "██║", "╚═╝"],
    "T": ["████████╗", "╚══██╔══╝", "   ██║   ", "   ██║   ", "   ██║   ", "   ╚═╝   "],
    "-": ["       ", "       ", "█████╗ ", "╚════╝ ", "       ", "       "],
    "A": [" █████╗ ", "██╔══██╗", "███████║", "██╔══██║", "██║  ██║", "╚═╝  ╚═╝"],
}
_STOPS = [(255, 61, 127), (255, 159, 67), (254, 228, 64), (0, 245, 160), (0, 198, 255), (138, 99, 255)]


def _grad(t):
    t = max(0.0, min(1.0, t))
    seg = t * (len(_STOPS) - 1)
    i = int(seg)
    if i >= len(_STOPS) - 1:
        return _STOPS[-1]
    f = seg - i
    a, b = _STOPS[i], _STOPS[i + 1]
    return tuple(int(a[k] + (b[k] - a[k]) * f) for k in range(3))


def gradient_text(s, bold=True):
    out, n = Text(), max(len(s) - 1, 1)
    for i, ch in enumerate(s):
        r, g, b = _grad(i / n)
        out.append(ch, style=f"{'bold ' if bold else ''}rgb({r},{g},{b})")
    return out


def logo_lines(text):
    rows = [""] * 6
    for ch in text:
        g = _GLYPHS[ch]
        w = max(len(x) for x in g)
        for i in range(6):
            rows[i] += g[i].ljust(w)
    return rows


_animated_once = False


def typewriter(text, style, animate, delay=0.012):
    if not animate:
        console.print(Align.center(Text(text, style=style)))
        return
    buf = Text()
    with Live(console=console, refresh_per_second=60) as live:
        for ch in text:
            buf.append(ch, style=style)
            live.update(Align.center(buf))
            time.sleep(delay)


def show_banner(cfg, user=None):
    global _animated_once
    console.clear()
    animate = bool(cfg.get("animations")) and not _animated_once and console.is_terminal
    _animated_once = True
    if console.width >= 80:
        for ln in logo_lines(APP_NAME):
            console.print(Align.center(gradient_text(ln)))
            if animate:
                time.sleep(0.07)
    else:
        console.print(Panel(Align.center(gradient_text(" ".join(APP_NAME))), box=box.DOUBLE_EDGE,
                            border_style="bright_magenta"))
    typewriter(f"PROGRAMMER : {PROGRAMMER}", "bold white", animate)
    typewriter(f"✈ Telegram : {cfg.get('telegram')}", "bold cyan", animate)
    status = f"[green]● @{user}[/]" if user else "[yellow]● not signed in (Settings)[/]"
    console.print(Align.center(Text.from_markup(f"[dim italic]v{APP_VERSION} · Smart GitHub Push & Build[/]  {status}")))
    console.print(Rule(style="bright_magenta"))


# ============================================================================
# Logging
# ============================================================================
class Log:
    @staticmethod
    def _p(level, color, msg):
        msg = redact(str(msg))
        console.print(f"[dim]{datetime.now():%H:%M:%S}[/] [bold {color}]{level:<5}[/] {escape(msg)}")
        try:
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(f"{datetime.now().isoformat()} [{level}] {msg}\n")
        except OSError:
            pass

    info = staticmethod(lambda m: Log._p("INFO", "cyan", m))
    ok = staticmethod(lambda m: Log._p("OK", "green", m))
    warn = staticmethod(lambda m: Log._p("WARN", "yellow", m))
    error = staticmethod(lambda m: Log._p("FAIL", "red", m))
    step = staticmethod(lambda m: Log._p("STEP", "magenta", m))


# ============================================================================
# Git wrapper (token is sent as a per-command header, never stored in .git/config)
# ============================================================================
class GitError(Exception):
    pass


def _git_env():
    env = dict(os.environ)
    env.update({"GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C", "LANG": "C"})
    return env


class Git:
    def __init__(self, cwd, token=None):
        self.cwd = str(cwd)
        self.token = token

    def _base(self, auth):
        cmd = ["git", "-c", "core.quotepath=false"]
        if PROXY:
            cmd += ["-c", f"http.proxy={PROXY}"]
        if auth and self.token:
            b = base64.b64encode(f"x-access-token:{self.token}".encode()).decode()
            cmd += ["-c", f"http.extraheader=Authorization: Basic {b}"]
        return cmd

    def run(self, *args, auth=False, strip=True):
        p = subprocess.run(self._base(auth) + list(args), cwd=self.cwd, capture_output=True,
                           text=True, env=_git_env())
        out = p.stdout.strip() if strip else p.stdout
        return p.returncode, out, (p.stderr or "").strip()

    def stream(self, *args, label="git", auth=True):
        proc = subprocess.Popen(self._base(auth) + list(args), cwd=self.cwd, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, env=_git_env())
        buf, lines = b"", []
        with make_progress() as prog:
            task = prog.add_task(label, total=100)
            while True:
                ch = proc.stdout.read(1)
                if not ch:
                    break
                if ch in (b"\r", b"\n"):
                    line = buf.decode("utf-8", "replace").strip()
                    buf = b""
                    if line:
                        lines.append(line)
                        m = re.search(r"(\d{1,3})%", line)
                        if m:
                            prog.update(task, completed=min(int(m.group(1)), 100),
                                        description=f"{label} · {line.split(':')[0][:26]}")
                else:
                    buf += ch
            proc.wait()
            if proc.returncode == 0:
                prog.update(task, completed=100)
        return proc.returncode, redact("\n".join(lines))

    def is_repo(self):
        return self.run("rev-parse", "--is-inside-work-tree")[0] == 0

    def has_commits(self):
        return self.run("rev-parse", "--verify", "-q", "HEAD")[0] == 0

    def branch(self):
        rc, out, _ = self.run("symbolic-ref", "--short", "-q", "HEAD")
        return out if rc == 0 else None

    def set_remote(self, url):
        _, remotes, _ = self.run("remote")
        self.run("remote", "set-url" if "origin" in remotes.split() else "add", "origin", url)

    def ensure_identity(self, me):
        if self.run("config", "user.name")[1] and self.run("config", "user.email")[1]:
            return
        login = me["login"]
        self.run("config", "user.name", me.get("name") or login)
        self.run("config", "user.email", me.get("email") or f"{me['id']}+{login}@users.noreply.github.com")
        Log.info("Git identity was missing — set it (locally) from your GitHub profile.")

    def ls_files(self):
        rc, out, _ = self.run("ls-files", "-co", "--exclude-standard", "-z", strip=False)
        return [f for f in out.split("\0") if f] if rc == 0 else []

    def fix_exec_bits(self):
        fixed = []
        for f in self.ls_files():
            if f == "gradlew" or f.endswith("/gradlew") or f.endswith(".sh"):
                if self.run("update-index", "--add", "--chmod=+x", "--", f)[0] == 0:
                    fixed.append(f)
        return fixed


# ============================================================================
# GitHub REST client
# ============================================================================
class GitHubError(Exception):
    def __init__(self, status, message):
        super().__init__(f"{status}: {message}")
        self.status, self.message = status, message


class GitHub:
    def __init__(self, token):
        self.s = requests.Session()
        self.s.headers.update({"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                               "X-GitHub-Api-Version": "2022-11-28", "User-Agent": f"{APP_NAME}/{APP_VERSION}"})
        if PROXY:
            self.s.proxies = {"http": PROXY, "https": PROXY}

    def req(self, method, path, ok=(200,), **kw):
        url = path if path.startswith("http") else GITHUB_API + path
        timeout = kw.pop("timeout", 30)
        last = None
        for attempt in range(3):
            try:
                r = self.s.request(method, url, timeout=timeout, **kw)
            except requests.RequestException as e:
                last = e
                time.sleep(1.5 * (attempt + 1))
                continue
            if r.status_code in ok:
                return r
            if r.status_code in (500, 502, 503, 504) and attempt < 2:
                time.sleep(2)
                continue
            if r.status_code == 403 and r.headers.get("X-RateLimit-Remaining") == "0":
                raise GitHubError(403, "API rate limit exceeded — try again later.")
            try:
                msg = r.json().get("message", r.text[:200])
            except Exception:
                msg = r.text[:200]
            raise GitHubError(r.status_code, msg)
        raise GitHubError(0, f"Network error: {last}")

    # ---- account / repos
    def me(self):
        r = self.req("GET", "/user")
        return r.json(), r.headers.get("X-OAuth-Scopes")

    def repo_get(self, o, n):
        try:
            return self.req("GET", f"/repos/{o}/{n}").json()
        except GitHubError as e:
            if e.status == 404:
                return None
            raise

    def create_repo(self, name, private=False, desc=""):
        return self.req("POST", "/user/repos", ok=(201,),
                        json={"name": name, "private": private, "description": desc}).json()

    def update_repo(self, o, n, **f):
        return self.req("PATCH", f"/repos/{o}/{n}", json=f).json()

    def delete_repo(self, o, n):
        self.req("DELETE", f"/repos/{o}/{n}", ok=(204,))

    def list_repos(self):
        return self.req("GET", "/user/repos", params={"per_page": 100, "sort": "updated",
                        "affiliation": "owner,collaborator,organization_member"}).json()

    def set_topics(self, o, n, names):
        self.req("PUT", f"/repos/{o}/{n}/topics", json={"names": names})

    # ---- branches
    def branches(self, o, n):
        return self.req("GET", f"/repos/{o}/{n}/branches", params={"per_page": 100}).json()

    def create_branch(self, o, n, name, sha):
        self.req("POST", f"/repos/{o}/{n}/git/refs", ok=(201,), json={"ref": f"refs/heads/{name}", "sha": sha})

    def delete_branch(self, o, n, name):
        self.req("DELETE", f"/repos/{o}/{n}/git/refs/heads/{name}", ok=(204,))

    def protect(self, o, n, b):
        self.req("PUT", f"/repos/{o}/{n}/branches/{b}/protection", json={
            "required_status_checks": None, "enforce_admins": False, "restrictions": None,
            "required_pull_request_reviews": {"required_approving_review_count": 1}})

    # ---- actions
    def list_workflows(self, o, n):
        return self.req("GET", f"/repos/{o}/{n}/actions/workflows").json().get("workflows", [])

    def dispatch(self, o, n, wf, ref, inputs):
        self.req("POST", f"/repos/{o}/{n}/actions/workflows/{wf}/dispatches", ok=(204,),
                 json={"ref": ref, "inputs": inputs or {}})

    def list_runs(self, o, n, workflow=None, **params):
        base = f"/repos/{o}/{n}/actions/" + (f"workflows/{workflow}/runs" if workflow else "runs")
        params.setdefault("per_page", 15)
        return self.req("GET", base, params=params).json().get("workflow_runs", [])

    def get_run(self, o, n, rid):
        return self.req("GET", f"/repos/{o}/{n}/actions/runs/{rid}").json()

    def get_jobs(self, o, n, rid):
        return self.req("GET", f"/repos/{o}/{n}/actions/runs/{rid}/jobs").json().get("jobs", [])

    def cancel_run(self, o, n, rid):
        self.req("POST", f"/repos/{o}/{n}/actions/runs/{rid}/cancel", ok=(202,))

    def rerun_failed(self, o, n, rid):
        self.req("POST", f"/repos/{o}/{n}/actions/runs/{rid}/rerun-failed-jobs", ok=(201,))

    def artifacts(self, o, n, rid):
        return self.req("GET", f"/repos/{o}/{n}/actions/runs/{rid}/artifacts").json().get("artifacts", [])

    def run_logs(self, o, n, rid):
        return self.req("GET", f"/repos/{o}/{n}/actions/runs/{rid}/logs", timeout=180).content

    def get_file(self, o, n, path, ref):
        d = self.req("GET", f"/repos/{o}/{n}/contents/{path}", params={"ref": ref}).json()
        return base64.b64decode(d["content"]).decode("utf-8", "replace")

    def download(self, url, dest, label):
        dest.parent.mkdir(parents=True, exist_ok=True)
        with self.s.get(url, stream=True, timeout=60) as r:
            if r.status_code != 200:
                raise GitHubError(r.status_code, "download failed")
            total = int(r.headers.get("Content-Length", 0)) or None
            with make_progress() as prog, open(dest, "wb") as f:
                t = prog.add_task(label, total=total)
                for chunk in r.iter_content(128 * 1024):
                    f.write(chunk)
                    prog.advance(t, len(chunk))

    # ---- releases
    def create_release(self, o, n, tag, name, body="", draft=False, prerelease=False):
        payload = {"tag_name": tag, "name": name, "body": body, "draft": draft, "prerelease": prerelease}
        if not body:
            payload["generate_release_notes"] = True
        return self.req("POST", f"/repos/{o}/{n}/releases", ok=(201,), json=payload).json()

    def release_by_tag(self, o, n, tag):
        try:
            return self.req("GET", f"/repos/{o}/{n}/releases/tags/{tag}").json()
        except GitHubError as e:
            if e.status == 404:
                return None
            raise

    def list_releases(self, o, n):
        return self.req("GET", f"/repos/{o}/{n}/releases", params={"per_page": 30}).json()

    def update_release(self, o, n, rid, **f):
        return self.req("PATCH", f"/repos/{o}/{n}/releases/{rid}", json=f).json()

    def delete_release(self, o, n, rid, tag=None):
        self.req("DELETE", f"/repos/{o}/{n}/releases/{rid}", ok=(204,))
        if tag:
            try:
                self.req("DELETE", f"/repos/{o}/{n}/git/refs/tags/{tag}", ok=(204,))
            except GitHubError:
                pass

    def upload_asset(self, upload_url, path, name, cb=None):
        size = path.stat().st_size

        def gen():
            with open(path, "rb") as f:
                while True:
                    chunk = f.read(256 * 1024)
                    if not chunk:
                        break
                    if cb:
                        cb(len(chunk))
                    yield chunk
        headers = {"Authorization": self.s.headers["Authorization"], "Accept": "application/vnd.github+json",
                   "Content-Type": "application/octet-stream", "Content-Length": str(size)}
        r = requests.post(upload_url.split("{")[0], params={"name": name}, headers=headers, data=gen(),
                          timeout=600, proxies=self.s.proxies or None)
        if r.status_code != 201:
            try:
                msg = r.json().get("message", r.text[:200])
                if "already_exists" in r.text:
                    msg = "already_exists"
            except Exception:
                msg = r.text[:200]
            raise GitHubError(r.status_code, msg)
        return r.json()

    # ---- secrets
    def put_secret(self, o, n, name, value):
        nacl_public = ensure_module("nacl.public", "pynacl")
        if nacl_public is None:
            raise GitHubError(0, "PyNaCl is required: pip install pynacl  (Termux: pkg install libsodium)")
        from nacl import encoding, public
        key = self.req("GET", f"/repos/{o}/{n}/actions/secrets/public-key").json()
        sealed = public.SealedBox(public.PublicKey(key["key"].encode(), encoding.Base64Encoder())).encrypt(value.encode())
        self.req("PUT", f"/repos/{o}/{n}/actions/secrets/{name}", ok=(201, 204),
                 json={"encrypted_value": base64.b64encode(sealed).decode(), "key_id": key["key_id"]})

    def list_secrets(self, o, n):
        return self.req("GET", f"/repos/{o}/{n}/actions/secrets").json().get("secrets", [])

    def delete_secret(self, o, n, name):
        self.req("DELETE", f"/repos/{o}/{n}/actions/secrets/{name}", ok=(204,))


# ============================================================================
# Files: zip extraction, project detection, scans
# ============================================================================
def _skip_member(name):
    n = name.replace("\\", "/")
    return n.startswith("__MACOSX/") or n.endswith(".DS_Store") or n.endswith("Thumbs.db")


def safe_extract(zip_path, dest, label=None):
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    with zipfile.ZipFile(zip_path) as zf:
        members = [m for m in zf.infolist() if not _skip_member(m.filename)]
        if any(m.flag_bits & 0x1 for m in members):
            zf.setpassword(ask("This ZIP is password protected. Password", secret=True).encode())
        with make_progress() as prog:
            t = prog.add_task(label or f"Extracting {Path(zip_path).name}", total=max(len(members), 1))
            for m in members:
                name = m.filename.replace("\\", "/")
                target = (root / name).resolve()
                if target != root and root not in target.parents:
                    Log.warn(f"Skipped unsafe path: {name}")
                    prog.advance(t)
                    continue
                if name.endswith("/"):
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(m) as src, open(target, "wb") as out:
                        shutil.copyfileobj(src, out)
                    if (m.external_attr >> 16) & 0o111:
                        try:
                            target.chmod(target.stat().st_mode | 0o111)
                        except OSError:
                            pass
                prog.advance(t)
    return dest


def smart_extract(zip_path):
    dest = WORK_DIR / f"{slug(zip_path.stem)}-{datetime.now():%Y%m%d-%H%M%S}"
    safe_extract(zip_path, dest)
    root = dest
    while True:
        entries = [e for e in root.iterdir() if e.name != "__MACOSX"]
        if len(entries) == 1 and entries[0].is_dir() and entries[0].name != ".git":
            root = entries[0]
        else:
            break
    return root


def find_zips():
    home = Path.home()
    dirs = [Path.cwd(), home / "storage/downloads", home / "storage/shared/Download", Path("/sdcard/Download"),
            Path("/storage/emulated/0/Download"), Path("/sdcard/Download/Telegram"),
            Path("/sdcard/Telegram/Telegram Documents"), home / "Downloads", home]
    seen, found = set(), []
    for d in dirs:
        try:
            for f in d.glob("*.zip"):
                if f.resolve() not in seen:
                    seen.add(f.resolve())
                    found.append(f)
        except OSError:
            continue
    return sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)[:12]


def detect_project(path):
    has = lambda *names: any((path / n).exists() for n in names)
    if has("gradlew", "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts"):
        for dp, dn, fn in os.walk(path):
            dn[:] = [d for d in dn if d not in (".git", "build", "node_modules", ".gradle")]
            if "AndroidManifest.xml" in fn:
                return "android"
            if dp[len(str(path)):].count(os.sep) >= 4:
                dn[:] = []
        return "gradle"
    if has("pubspec.yaml"):
        return "flutter"
    if has("package.json"):
        return "node"
    if has("pyproject.toml", "requirements.txt", "setup.py"):
        return "python"
    if has("go.mod"):
        return "go"
    if has("Cargo.toml"):
        return "rust"
    return "generic"


GITIGNORES = {
    "common": ".DS_Store\nThumbs.db\n*.log\n.idea/\n.vscode/\n.pushgit_at/\n",
    "android": "*.iml\n.gradle/\n/local.properties\n**/build/\n/captures/\n.externalNativeBuild/\n.cxx/\n"
               "*.keystore\n*.jks\nkeystore.properties\n!gradle/wrapper/gradle-wrapper.jar\n",
    "gradle": ".gradle/\n**/build/\n/local.properties\n!gradle/wrapper/gradle-wrapper.jar\n",
    "flutter": ".dart_tool/\n.packages\nbuild/\n.flutter-plugins*\nandroid/local.properties\n*.jks\n",
    "node": "node_modules/\ndist/\n.env\n.env.*\nnpm-debug.log*\n",
    "python": "__pycache__/\n*.pyc\n.venv/\nvenv/\n.env\ndist/\n*.egg-info/\n",
    "go": "bin/\n*.exe\n.env\n",
    "rust": "target/\n",
    "generic": "",
}


def write_gitignore(path, ptype):
    gi = path / ".gitignore"
    existing = gi.read_text(encoding="utf-8", errors="ignore") if gi.exists() else ""
    wanted = (GITIGNORES["common"] + GITIGNORES.get(ptype, "")).splitlines()
    add = [ln for ln in wanted if ln and ln not in existing.splitlines()]
    if add:
        with open(gi, "a", encoding="utf-8") as f:
            f.write(("\n" if existing and not existing.endswith("\n") else "") + "\n".join(add) + "\n")
    return len(add)


SECRET_RE = re.compile(r"(ghp_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{50,}|AKIA[0-9A-Z]{16}|"
                       r"-----BEGIN (?:RSA |EC |OPENSSH |)PRIVATE KEY-----)")
SENSITIVE_NAMES = {"local.properties", "keystore.properties", ".env"}
SENSITIVE_EXT = (".jks", ".keystore", ".p12", ".pem")


def scan_secrets(root, files, limit=3000):
    hits = []
    for rel in files[:limit]:
        p = root / rel
        try:
            if p.stat().st_size > 1_000_000:
                continue
            data = p.read_bytes()
            if b"\0" in data[:2048]:
                continue
            if SECRET_RE.search(data.decode("utf-8", "ignore")):
                hits.append(rel)
        except OSError:
            continue
    return hits


def ignore_paths(git, root, rels):
    with open(root / ".gitignore", "a", encoding="utf-8") as f:
        f.write("\n# added by PUSHGIT-AT\n" + "\n".join(f"/{r}" for r in rels) + "\n")
    for r in rels:
        git.run("rm", "--cached", "-q", "--ignore-unmatch", "--", r)


def squash_history(git, branch, message):
    git.run("checkout", "--orphan", "pushgit_tmp")
    git.run("add", "-A")
    git.run("commit", "-m", message)
    git.run("branch", "-D", branch)
    git.run("branch", "-m", branch)


# ============================================================================
# Templates: Android workflow, README generators
# ============================================================================
ANDROID_WORKFLOW = r"""name: Android Build

on:
  workflow_dispatch:
    inputs:
      build_type:
        description: "Build type"
        type: choice
        options: [debug, release, both]
        default: debug
      flavor:
        description: "Product flavor (leave empty if none)"
        type: string
        default: ""
      module:
        description: "Gradle module"
        type: string
        default: app
      version_name:
        description: "Version used for names/tag (empty = 1.0.<run number>)"
        type: string
        default: ""
      publish_release:
        description: "Publish a GitHub Release with the built files"
        type: boolean
        default: false
  push:
    tags: ["v*"]

permissions:
  contents: write

jobs:
  build:
    runs-on: ubuntu-latest
    timeout-minutes: 60
    env:
      BUILD_TYPE: ${{ github.event.inputs.build_type || (startsWith(github.ref, 'refs/tags/') && 'release' || 'debug') }}
      FLAVOR: ${{ github.event.inputs.flavor }}
      MODULE: ${{ github.event.inputs.module || 'app' }}
      VERSION_INPUT: ${{ github.event.inputs.version_name }}
    steps:
      - uses: actions/checkout@v4

      - uses: actions/setup-java@v4
        with:
          distribution: temurin
          java-version: "17"

      - uses: gradle/actions/setup-gradle@v4

      - name: Prepare
        run: |
          chmod +x ./gradlew
          if [ -n "$VERSION_INPUT" ]; then V="$VERSION_INPUT";
          elif [[ "$GITHUB_REF" == refs/tags/v* ]]; then V="${GITHUB_REF_NAME#v}";
          else V="1.0.${GITHUB_RUN_NUMBER}"; fi
          echo "VERSION=$V" >> "$GITHUB_ENV"

      - name: Build
        run: |
          CAP=""
          if [ -n "$FLAVOR" ]; then CAP="$(echo "${FLAVOR:0:1}" | tr '[:lower:]' '[:upper:]')${FLAVOR:1}"; fi
          case "$BUILD_TYPE" in
            debug)   TASKS="$MODULE:assemble${CAP}Debug" ;;
            release) TASKS="$MODULE:assemble${CAP}Release" ;;
            both)    TASKS="$MODULE:assemble${CAP}Debug $MODULE:assemble${CAP}Release" ;;
          esac
          ./gradlew $TASKS --stacktrace

      - name: Sign release APKs (optional)
        if: ${{ env.BUILD_TYPE != 'debug' }}
        env:
          KEYSTORE_BASE64: ${{ secrets.KEYSTORE_BASE64 }}
          KEYSTORE_PASSWORD: ${{ secrets.KEYSTORE_PASSWORD }}
          KEY_ALIAS: ${{ secrets.KEY_ALIAS }}
          KEY_PASSWORD: ${{ secrets.KEY_PASSWORD }}
        run: |
          if [ -z "$KEYSTORE_BASE64" ]; then echo "No keystore secrets set - release APK stays unsigned."; exit 0; fi
          echo "$KEYSTORE_BASE64" | base64 -d > "$RUNNER_TEMP/release.jks"
          BT="$(ls -d "$ANDROID_HOME"/build-tools/* | sort -V | tail -1)"
          find . -name "*-release-unsigned.apk" | while read -r f; do
            out="${f%-unsigned.apk}.apk"
            "$BT/zipalign" -p -f 4 "$f" "${out}.aligned"
            "$BT/apksigner" sign --ks "$RUNNER_TEMP/release.jks" --ks-pass env:KEYSTORE_PASSWORD \
              --ks-key-alias "$KEY_ALIAS" --key-pass env:KEY_PASSWORD --out "$out" "${out}.aligned"
            rm -f "${out}.aligned" "$f"
          done

      - name: Collect outputs
        run: |
          mkdir -p dist
          find . -path ./dist -prune -o -type f \( -name "*.apk" -o -name "*.aab" \) -path "*/build/outputs/*" -print | while read -r f; do
            cp "$f" "dist/${GITHUB_REPOSITORY##*/}-v${VERSION}-$(basename "$f")"
          done
          ls -la dist

      - uses: actions/upload-artifact@v4
        with:
          name: app-${{ env.BUILD_TYPE }}${{ env.FLAVOR && format('-{0}', env.FLAVOR) || '' }}-${{ env.VERSION }}
          path: dist/*
          if-no-files-found: error

      - name: Publish GitHub Release
        if: ${{ github.event.inputs.publish_release == 'true' || startsWith(github.ref, 'refs/tags/') }}
        uses: softprops/action-gh-release@v2
        with:
          tag_name: ${{ startsWith(github.ref, 'refs/tags/') && github.ref_name || format('v{0}', env.VERSION) }}
          name: ${{ github.event.repository.name }} v${{ env.VERSION }}
          files: dist/*
          generate_release_notes: true
"""

CI_WORKFLOW = """name: CI
on: [push, pull_request]
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.11"
      - run: pip install -r requirements.txt
      - run: python -m py_compile pushgit_at.py
"""


def generic_readme_en(name, desc, features, install, lic):
    feats = "\n".join(f"- {f}" for f in features) or "- (add your features here)"
    return (f"# {name}\n\n{desc}\n\n## Features\n{feats}\n\n## Installation\n```bash\n{install}\n```\n\n"
            f"## Build\nThis project can be built on GitHub Actions. See `.github/workflows/`.\n\n"
            f"## License\n{lic}\n\n---\nPushed with **{APP_NAME}** — by {PROGRAMMER}.\n")


def generic_readme_fa(name, desc, features, install, lic):
    feats = "\n".join(f"- {f}" for f in features) or "- (ویژگی‌ها را اینجا اضافه کنید)"
    return (f"# {name}\n\n{desc}\n\n## ویژگی‌ها\n{feats}\n\n## نصب\n```bash\n{install}\n```\n\n"
            f"## بیلد\nاین پروژه روی GitHub Actions بیلد می‌شود. پوشه `.github/workflows/` را ببینید.\n\n"
            f"## لایسنس\n{lic}\n\n---\nپوش‌شده با **{APP_NAME}** — ساخته‌ی {PROGRAMMER}.\n")


README_EN = """# PUSHGIT-AT

**Smart GitHub Push, Build & Release Automation — one colorful terminal menu.**

PROGRAMMER : AMIR TAHERI · Telegram : @YOUR_CHANNEL

Push a folder or a ZIP file to GitHub, build your Android app on GitHub Actions
(any version/flavor), publish the APK as a Release, manage repositories, and let
the built-in **Doctor** diagnose and fix problems for you.

## Features

- **Smart push** — folder or ZIP (auto-finds ZIPs in your Downloads, safe extraction, strips the
  extra root folder, supports password-protected ZIPs). Creates the repository if it does not exist.
- **Live progress** — real progress bar parsed from `git push`, colored timestamped log, log file.
- **Preflight** — project-type detection, `.gitignore` generation, large-file handling (ignore or
  Git LFS), secret/keystore scan, and automatic `gradlew` executable-bit fix (ZIPs from phones lose it).
- **Auto-diagnosis** — rejected pushes, unrelated histories, bad token, missing `workflow` scope,
  files over 100 MB, stale `index.lock`, flaky connections, push protection and more.
- **Android CI generator** — workflow with debug / release / both, flavors, modules, automatic APK
  signing from secrets, GitHub Release, and tag-triggered builds.
- **Build pipeline** — run several variants at once, watch them live, download artifacts, publish a
  Release. Failed build? The logs are downloaded and analysed for you.
- **Repository management** — create, edit, delete, branches, protection, releases, runs, Actions secrets.
- **Proxy support**, config stored with `0600` permissions, token never written to `.git/config`.

## Install

```bash
pip install -r requirements.txt     # optional: pip install pynacl  (Actions secrets)
python pushgit_at.py
```

Termux (Android):

```bash
pkg install python git
termux-setup-storage                # lets the tool read your Download folder
pip install -r requirements.txt
python pushgit_at.py
```

First run: **Settings → GitHub Access Token**. Create a classic token at
https://github.com/settings/tokens with scopes **repo**, **workflow** (and **delete_repo** only if you
want to delete repositories).

## Usage

Interactive menu: `python pushgit_at.py`

Non-interactive (for scripts and other developers):

```bash
python pushgit_at.py --push ./my-project --repo my-project --private -m "first commit" -y
python pushgit_at.py --zip ~/storage/downloads/app.zip --repo MyApp -y
python pushgit_at.py --doctor ./my-project
python pushgit_at.py --bootstrap            # generate this whole project folder
```

## Typical Android flow

1. **[2] Push a ZIP** — extract, preflight, create repo, push.
2. **[13] Build → Watch → Release** — pick variants (debug/release, flavor), watch the builds,
   download the APKs and publish them in a GitHub Release.
3. For signed release APKs: **[17] Actions secrets → keystore** once.

## License

MIT — see `LICENSE`.
"""

README_FA = """# PUSHGIT-AT

**اتوماسیون هوشمند پوش، بیلد و ریلیز گیت‌هاب — همه در یک منوی رنگی ترمینال.**

برنامه‌نویس : AMIR TAHERI · کانال تلگرام : @YOUR_CHANNEL

یک پوشه یا فایل ZIP را روی گیت‌هاب پوش کنید، اپلیکیشن اندروید را روی GitHub Actions (با هر نسخه یا
flavor) بیلد کنید، APK را در Release منتشر کنید، ریپازیتوری‌ها را مدیریت کنید و بگذارید **Doctor**
داخلی مشکلات را تشخیص بدهد و رفع کند.

## ویژگی‌ها

- **پوش هوشمند** — پوشه یا ZIP (پیدا کردن خودکار ZIPها در Download، اکسترکت امن، حذف پوشه ریشه اضافه،
  پشتیبانی از ZIP رمزدار). اگر ریپازیتوری وجود نداشته باشد ساخته می‌شود.
- **پیشرفت زنده** — پروگرس‌بار واقعی از خروجی `git push`، لاگ رنگی با زمان و ذخیره در فایل.
- **بررسی قبل از پوش** — تشخیص نوع پروژه، ساخت `.gitignore`، مدیریت فایل‌های بزرگ (ignore یا Git LFS)،
  اسکن توکن و keystore، و اصلاح خودکار دسترسی اجرایی `gradlew` (ZIPهای گوشی آن را از دست می‌دهند).
- **عیب‌یابی خودکار** — رد شدن push، تاریخچه‌های نامرتبط، توکن نامعتبر، نبود scope به نام `workflow`،
  فایل بالای ۱۰۰ مگابایت، `index.lock`، اتصال ناپایدار، push protection و موارد دیگر.
- **ساخت workflow اندروید** — حالت debug / release / both، flavor، ماژول، امضای خودکار APK از طریق
  Secrets، انتشار Release و بیلد با تگ.
- **پایپ‌لاین بیلد** — اجرای چند نسخه همزمان، مشاهده زنده، دانلود خروجی‌ها و انتشار Release. اگر بیلد
  شکست بخورد، لاگ‌ها دانلود و تحلیل می‌شوند.
- **مدیریت ریپازیتوری** — ساخت، ویرایش، حذف، شاخه‌ها، محافظت، Release، اجراها و Secrets.
- **پشتیبانی از پروکسی**؛ تنظیمات با دسترسی `0600` ذخیره می‌شود و توکن هرگز در `.git/config` نوشته نمی‌شود.

## نصب

```bash
pip install -r requirements.txt     # اختیاری: pip install pynacl  (برای Secrets)
python pushgit_at.py
```

ترموکس (اندروید):

```bash
pkg install python git
termux-setup-storage                # دسترسی به پوشه Download
pip install -r requirements.txt
python pushgit_at.py
```

بار اول: **Settings ← GitHub Access Token**. توکن classic را از
https://github.com/settings/tokens بسازید و scopeهای **repo** و **workflow** را فعال کنید
(**delete_repo** فقط برای حذف ریپازیتوری).

## استفاده

منوی تعاملی: `python pushgit_at.py`

حالت غیرتعاملی (برای اسکریپت‌ها و سایر برنامه‌نویس‌ها):

```bash
python pushgit_at.py --push ./my-project --repo my-project --private -m "first commit" -y
python pushgit_at.py --zip ~/storage/downloads/app.zip --repo MyApp -y
python pushgit_at.py --doctor ./my-project
python pushgit_at.py --bootstrap            # ساخت کل پوشه پروژه
```

## روند معمول برای پروژه اندروید

۱. **[2] Push a ZIP** — اکسترکت، بررسی، ساخت ریپو و پوش.
۲. **[13] Build → Watch → Release** — انتخاب نسخه‌ها (debug/release و flavor)، مشاهده بیلد،
   دانلود APK و انتشار در Release.
۳. برای APK امضاشده: یک‌بار **[17] Actions secrets ← keystore** را اجرا کنید.

## لایسنس

MIT — فایل `LICENSE` را ببینید.
"""

MIT = """MIT License

Copyright (c) {year} {who}

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""


def bootstrap(dest, telegram):
    dest = Path(dest).expanduser().resolve()
    dest.mkdir(parents=True, exist_ok=True)
    me = Path(__file__).resolve()
    if me != (dest / "pushgit_at.py").resolve():
        shutil.copy2(me, dest / "pushgit_at.py")
    (dest / "requirements.txt").write_text("requests>=2.31.0\nrich>=13.7.0\npyyaml>=6.0\n", encoding="utf-8")
    (dest / "README.md").write_text(README_EN.replace("@YOUR_CHANNEL", telegram), encoding="utf-8")
    (dest / "README.fa.md").write_text(README_FA.replace("@YOUR_CHANNEL", telegram), encoding="utf-8")
    (dest / "LICENSE").write_text(MIT.format(year=datetime.now().year, who=PROGRAMMER), encoding="utf-8")
    (dest / ".gitignore").write_text(GITIGNORES["common"] + GITIGNORES["python"], encoding="utf-8")
    wf = dest / ".github" / "workflows"
    wf.mkdir(parents=True, exist_ok=True)
    (wf / "ci.yml").write_text(CI_WORKFLOW, encoding="utf-8")
    return dest


# ============================================================================
# Diagnostics ("smart problem fixing")
# ============================================================================
class Diagnostics:
    RULES = [
        (r"not a git repository", "No git repository in this folder.", "fix_init"),
        (r"please tell me who you are|empty ident name|unable to auto-detect email", "Git identity is not set.", "fix_identity"),
        (r"remote origin already exists", "Remote 'origin' already exists.", "fix_remote"),
        (r"refusing to allow a personal access token to create or update workflow",
         "Your token cannot push .github/workflows files (needs the 'workflow' scope).", "fix_workflow_scope"),
        (r"gh013|push declined due to repository rule violations|push protection|secret scanning",
         "GitHub push protection blocked the push (a secret was detected).", "fix_secret"),
        (r"gh001|this exceeds github's file size limit|file .* is \d+(\.\d+)? mb",
         "A file exceeds GitHub's 100 MB limit.", "fix_large"),
        (r"gh006|protected branch", "The target branch is protected.", "fix_protected"),
        (r"unrelated histories", "Local and remote histories are unrelated.", "fix_unrelated"),
        (r"non-fast-forward|fetch first|failed to push some refs|updates were rejected",
         "Push rejected: the remote has commits you don't have.", "fix_pull"),
        (r"authentication failed|invalid username or password|could not read username|http 401|bad credentials|http 403|permission to .* denied",
         "GitHub rejected your credentials/permissions.", "fix_auth"),
        (r"repository not found|http 404|not found", "Repository not found (wrong name or no access).", "fix_repo_missing"),
        (r"dubious ownership", "Git refuses this folder (ownership mismatch).", "fix_safe_dir"),
        (r"index\.lock", "A stale git lock file exists.", "fix_lock"),
        (r"rpc failed|unexpected disconnect|remote end hung up|http 400|http 408|http 5\d\d|curl 56|curl 18|early eof",
         "The connection dropped during a large transfer.", "fix_buffer"),
        (r"could not resolve host|network is unreachable|timed out|couldn't connect|failed to connect",
         "Network problem — GitHub is unreachable.", "fix_network"),
    ]

    @classmethod
    def handle(cls, text, ctx):
        low = (text or "").lower()
        for pattern, explanation, handler in cls.RULES:
            if re.search(pattern, low):
                Log.warn(explanation)
                res = getattr(cls, handler)(ctx, text)
                if res is None:
                    continue
                return bool(res)
        Log.error("No automatic fix known for this error:")
        console.print(Panel(escape("\n".join((text or "").splitlines()[-12:])), border_style="red"))
        return False

    @staticmethod
    def fix_init(ctx, _):
        if confirm("Initialize a git repository here?"):
            ctx["git"].run("init")
            return True
        return False

    @staticmethod
    def fix_identity(ctx, _):
        ctx["git"].ensure_identity(ctx["app"].me_info())
        return True

    @staticmethod
    def fix_remote(ctx, _):
        ctx["git"].set_remote(ctx["remote_url"])
        Log.ok("Remote 'origin' updated.")
        return True

    @staticmethod
    def fix_workflow_scope(ctx, _):
        c = ask("[1] Update token  [2] Push WITHOUT workflow files  [0] Cancel", "1", ["0", "1", "2"])
        if c == "1":
            ctx["app"].set_token_interactive()
            ctx["git"].token = ctx["app"].token
            return True
        if c == "2":
            ctx["git"].run("rm", "-r", "--cached", "-q", "--ignore-unmatch", ".github/workflows")
            ctx["git"].run("commit", "--amend", "--no-edit")
            return True
        return False

    @staticmethod
    def fix_secret(ctx, _):
        Log.warn("Remove the secret from your files, revoke/rotate it, then push again.")
        files = ctx["git"].ls_files()
        hits = scan_secrets(Path(ctx["path"]), files)
        for h in hits:
            console.print(f"  [red]•[/] {escape(h)}")
        if hits and confirm("Add these files to .gitignore and untrack them?", False):
            ignore_paths(ctx["git"], Path(ctx["path"]), hits)
            squash_history(ctx["git"], ctx["branch"], "Initial commit")
            return True
        return False

    @staticmethod
    def fix_large(ctx, _):
        git, root = ctx["git"], Path(ctx["path"])
        big = [f for f in git.ls_files() if (root / f).is_file() and (root / f).stat().st_size >= 100 * 1024 * 1024]
        for f in big:
            console.print(f"  [red]•[/] {escape(f)}  ({human_size((root / f).stat().st_size)})")
        c = ask("[1] Ignore these files & rewrite local history  [2] Git LFS  [0] Cancel", "1", ["0", "1", "2"])
        if c == "1" and big:
            ignore_paths(git, root, big)
            squash_history(git, ctx["branch"], "Initial commit")
            return True
        if c == "2" and big:
            if not shutil.which("git-lfs"):
                Log.warn("git-lfs is not installed (Termux: pkg install git-lfs).")
                return False
            git.run("lfs", "install", "--local")
            pats = sorted({"*" + Path(f).suffix if Path(f).suffix else f for f in big})
            git.run("lfs", "migrate", "import", "--everything", "--include=" + ",".join(pats))
            return True
        return False

    @staticmethod
    def fix_protected(ctx, _):
        new = ask("Push to a new branch instead — branch name (empty = cancel)", "")
        if new:
            ctx["git"].run("checkout", "-b", slug(new))
            ctx["branch"] = slug(new)
            return True
        return False

    @staticmethod
    def fix_unrelated(ctx, _):
        c = ask("[1] Merge unrelated histories  [2] Force-overwrite remote  [0] Cancel", "1", ["0", "1", "2"])
        git, br = ctx["git"], ctx["branch"]
        if c == "1":
            rc, out = git.stream("pull", "--no-rebase", "--allow-unrelated-histories", "--no-edit", "origin", br,
                                 label="Merging")
            if rc != 0:
                git.run("merge", "--abort")
                Log.error("Merge conflict — resolve manually or force-overwrite.")
                return False
            return True
        if c == "2":
            ctx["force"] = True
            return True
        return False

    @staticmethod
    def fix_pull(ctx, _):
        c = ask("[1] Pull with rebase  [2] Merge  [3] Force-overwrite remote  [0] Cancel", "1", ["0", "1", "2", "3"])
        git, br = ctx["git"], ctx["branch"]
        if c in ("1", "2"):
            args = ["pull", "--rebase"] if c == "1" else ["pull", "--no-rebase", "--no-edit"]
            rc, out = git.stream(*args, "origin", br, label="Syncing with remote")
            if rc != 0:
                git.run("rebase", "--abort")
                git.run("merge", "--abort")
                Log.error("Conflicts while syncing — resolve them manually, or force-overwrite.")
                return False
            return True
        if c == "3" and confirm("This OVERWRITES the remote branch. Continue?", False):
            ctx["force"] = True
            return True
        return False

    @staticmethod
    def fix_auth(ctx, _):
        app = ctx["app"]
        try:
            GitHub(app.token).me()
            Log.warn("Token is valid but lacks access. Check scopes (repo, workflow), org SSO authorization, "
                     "or — for fine-grained tokens — 'Contents: Read and write' on this repository.")
            return False
        except GitHubError:
            Log.error("Token is invalid or expired.")
            if confirm("Enter a new token now?"):
                app.set_token_interactive()
                ctx["git"].token = app.token
                return True
            return False

    @staticmethod
    def fix_repo_missing(ctx, _):
        app = ctx["app"]
        gh = GitHub(app.token)
        if gh.repo_get(app.username, ctx["repo"]) is None and confirm("Repository doesn't exist. Create it now?"):
            gh.create_repo(ctx["repo"], bool(app.cfg.get("default_private")), "")
            return True
        return False

    @staticmethod
    def fix_safe_dir(ctx, _):
        subprocess.run(["git", "config", "--global", "--add", "safe.directory", str(ctx["path"])])
        return True

    @staticmethod
    def fix_lock(ctx, text):
        lock = Path(ctx["path"]) / ".git" / "index.lock"
        if lock.exists() and confirm(f"Delete stale lock file {lock}? (make sure no other git is running)"):
            lock.unlink()
            return True
        return False

    @staticmethod
    def fix_buffer(ctx, _):
        if ctx.get("buffer_done"):
            return None
        ctx["buffer_done"] = True
        git = ctx["git"]
        for k, v in (("http.postBuffer", "524288000"), ("http.version", "HTTP/1.1"),
                     ("http.lowSpeedLimit", "0"), ("http.lowSpeedTime", "999999")):
            git.run("config", k, v)
        Log.info("Tuned git for unstable connections (bigger buffer, HTTP/1.1). Retrying...")
        return True

    @staticmethod
    def fix_network(ctx, _):
        ctx["net_tries"] = ctx.get("net_tries", 0) + 1
        if ctx["net_tries"] > 2:
            Log.warn("Still unreachable. Check your connection, or set a proxy in Settings.")
            return False
        Log.info("Retrying in 5 seconds...")
        time.sleep(5)
        return True


BUILD_HINTS = [
    (r"gradlew: permission denied|permission denied.*gradlew", "gradlew is not executable in the repository.", "chmod"),
    (r"unsupported class file major version|requires java 17|requires java 11|invalid source release|incompatible.*java",
     "Java version mismatch — change java-version in the workflow (AGP 8+ needs 17).", None),
    (r"licen[cs]es? .*not been accepted|accept.*licen[cs]e",
     "Android SDK licenses not accepted — add a step: yes | sdkmanager --licenses.", None),
    (r"outofmemoryerror|java heap space|gc overhead",
     "Out of memory — add org.gradle.jvmargs=-Xmx4g to gradle.properties.", None),
    (r"could not resolve|could not get resource|connection reset|read timed out",
     "Dependency resolution failed — check repositories{} (google(), mavenCentral()) and versions.", None),
    (r"sdk location not found", "local.properties is missing (expected on CI) — remove any hard-coded sdk.dir usage.", None),
    (r"keystore was tampered|incorrect password|failed to load signer|cannot recover key",
     "Signing failed — check KEYSTORE_PASSWORD / KEY_ALIAS / KEY_PASSWORD secrets (menu 17).", None),
    (r"lintvital|lint found errors", "Lint blocked the release build — fix issues or use lint { abortOnError false }.", None),
    (r"could not find or load main class org\.gradle\.wrapper|gradle-wrapper\.jar",
     "gradle/wrapper/gradle-wrapper.jar is missing from the repo (is *.jar ignored?).", None),
    (r"task '.*' not found|could not get unknown property|could not find method",
     "Task/flavor/module name mismatch — check the 'flavor' and 'module' inputs and your build.gradle.", None),
    (r"missing classes detected while running r8|duplicate class",
     "R8/duplicate class problem — add the suggested ProGuard rules or remove the duplicate dependency.", None),
    (r"execution failed for task ':.*:compile", "Compilation error — see the error lines below.", None),
]


# ============================================================================
# Application
# ============================================================================
MENU = [
    ("PUSH & SYNC", [("1", "Push a folder", "push_folder"), ("2", "Push a ZIP (smart extract)", "push_zip"),
                     ("3", "Re-push the last project", "repush_last"), ("4", "Sync / status of a local project", "sync_local")]),
    ("REPOSITORIES", [("5", "List my repositories", "list_repos"), ("6", "Create a repository", "create_repo"),
                      ("7", "Clone a repository", "clone_repo"), ("8", "Edit repository", "edit_repo"),
                      ("9", "Delete repository", "delete_repo"), ("10", "Branches", "branches_menu")]),
    ("BUILD & RELEASE", [("11", "Generate Android build workflow", "gen_workflow"),
                         ("12", "Trigger a build", "trigger_build"),
                         ("13", "Build → Watch → Release (pipeline)", "build_pipeline"),
                         ("14", "Workflow runs (watch / artifacts / diagnose)", "runs_menu"),
                         ("15", "Create release / upload files", "release_flow"),
                         ("16", "Manage releases", "manage_releases"),
                         ("17", "Actions secrets (keystore)", "secrets_menu")]),
    ("TOOLS", [("18", "Generate README (EN + FA)", "readme_flow"), ("19", "Project Doctor", "doctor"),
               ("20", ".gitignore generator", "gitignore_flow"), ("21", "Publish PUSHGIT-AT itself", "publish_self"),
               ("22", "Settings", "settings_menu"), ("23", "View log", "view_log")]),
]


class App:
    def __init__(self):
        global PROXY
        self.cfg = Config()
        self.token = self.cfg.get("github_token")
        self.username = self.cfg.get("github_username")
        self._me = None
        PROXY = self.cfg.get("proxy") or os.environ.get("HTTPS_PROXY") or None
        if self.token:
            SECRETS.add(self.token)

    # ---- auth ----
    def gh(self):
        if not self.token:
            Log.warn("No GitHub Access Token yet — opening Settings.")
            self.set_token_interactive()
        if not self.token:
            raise UserAbort()
        return GitHub(self.token)

    def me_info(self, gh=None):
        if self._me:
            return self._me
        gh = gh or self.gh()
        try:
            data, scopes = gh.me()
        except GitHubError as e:
            if e.status == 401:
                Log.error("Token rejected by GitHub (invalid/expired).")
                self.set_token_interactive()
                data, scopes = self.gh().me()
            else:
                raise
        self._me, self.scopes = data, scopes
        self.username = data["login"]
        self.cfg.set("github_username", self.username)
        return data

    def set_token_interactive(self):
        tok = ask("Paste your GitHub token (hidden)", secret=True)
        if not tok:
            return
        try:
            data, scopes = GitHub(tok).me()
        except GitHubError as e:
            Log.error(f"Token check failed: {e.message}")
            return
        self.token = tok
        SECRETS.add(tok)
        self.cfg.set("github_token", tok)
        self._me, self.scopes, self.username = data, scopes, data["login"]
        self.cfg.set("github_username", self.username)
        Log.ok(f"Signed in as @{self.username}  ·  scopes: {scopes or 'fine-grained token'}")

    def api_error(self, e):
        hints = {401: "Token invalid/expired — update it in Settings.",
                 403: "Missing permission/scope (repo, workflow, delete_repo) or org SSO not authorized.",
                 404: "Not found — wrong name, or your token can't see it.",
                 422: "GitHub rejected the request (name already exists or invalid input)."}
        Log.error(f"GitHub API → {e.message}")
        if e.status in hints:
            Log.warn(hints[e.status])

    # ---- selection helpers ----
    def pick_repo(self, title="Repository"):
        gh = self.gh()
        self.me_info(gh)
        try:
            repos = gh.list_repos()[:25]
        except GitHubError as e:
            self.api_error(e)
            repos = []
        if repos:
            t = Table(box=box.SIMPLE_HEAVY, header_style="bold magenta")
            for c in ("#", "Repository", "Vis", "Updated"):
                t.add_column(c)
            for i, r in enumerate(repos, 1):
                t.add_row(str(i), r["full_name"], "🔒" if r["private"] else "🌐", r["updated_at"][:10])
            console.print(t)
        raw = ask(f"{title} (number or owner/name)", self.cfg.get("last_repo", ""))
        if raw.isdigit() and 1 <= int(raw) <= len(repos):
            full = repos[int(raw) - 1]["full_name"]
        else:
            full = raw if "/" in raw else f"{self.username}/{raw}"
        self.cfg.set("last_repo", full)
        o, n = full.split("/", 1)
        return o, n

    def choose_zip(self):
        zips = find_zips()
        if zips:
            t = Table(title="ZIP files found on this device", box=box.SIMPLE_HEAVY, header_style="bold magenta")
            for c in ("#", "Name", "Size", "Modified", "Folder"):
                t.add_column(c)
            for i, z in enumerate(zips, 1):
                st = z.stat()
                t.add_row(str(i), z.name, human_size(st.st_size), f"{datetime.fromtimestamp(st.st_mtime):%Y-%m-%d %H:%M}", str(z.parent))
            console.print(t)
            raw = ask("Pick a number, or paste a path", "1")
        else:
            Log.warn("No ZIP found automatically. (Termux: run 'termux-setup-storage' once.)")
            raw = ask("Path to the ZIP file")
        if raw.isdigit() and 1 <= int(raw) <= len(zips):
            return zips[int(raw) - 1]
        return clean_path(raw)

    # ---- preflight ----
    def preflight(self, src, git, ptype):
        gi = src / ".gitignore"
        if not gi.exists() and confirm(f"No .gitignore found. Create one for '{ptype}'?"):
            write_gitignore(src, ptype)
            Log.ok(".gitignore created.")
        files = git.ls_files()
        sizes = {}
        for f in files:
            try:
                sizes[f] = (src / f).stat().st_size
            except OSError:
                pass
        big = [f for f, s in sizes.items() if s >= 95 * 1024 * 1024]
        if big:
            Log.warn(f"{len(big)} file(s) exceed GitHub's 100 MB limit:")
            for f in big:
                console.print(f"  [red]•[/] {escape(f)}  ({human_size(sizes[f])})")
            c = ask("[1] Ignore them  [2] Git LFS  [3] Continue anyway  [0] Abort", "1", ["0", "1", "2", "3"])
            if c == "0":
                return False
            if c == "1":
                ignore_paths(git, src, big)
            if c == "2":
                if shutil.which("git-lfs"):
                    git.run("lfs", "install", "--local")
                    for pat in sorted({"*" + Path(f).suffix if Path(f).suffix else f for f in big}):
                        git.run("lfs", "track", pat)
                else:
                    Log.warn("git-lfs not installed (Termux: pkg install git-lfs). Ignoring files instead.")
                    ignore_paths(git, src, big)
        mid = [f for f, s in sizes.items() if 50 * 1024 * 1024 <= s < 95 * 1024 * 1024]
        if mid:
            Log.warn(f"{len(mid)} file(s) are over 50 MB (GitHub warns above this size).")
        hits = scan_secrets(src, files)
        if hits:
            Log.warn("Possible secrets/tokens found in:")
            for h in hits[:10]:
                console.print(f"  [red]•[/] {escape(h)}")
            if not confirm("Continue and push anyway?", False):
                return False
        sensitive = [f for f in files if Path(f).name in SENSITIVE_NAMES or f.lower().endswith(SENSITIVE_EXT)]
        if sensitive:
            Log.warn("Sensitive files would be pushed (keystores / local config):")
            for f in sensitive:
                console.print(f"  [yellow]•[/] {escape(f)}")
            if confirm("Add them to .gitignore (recommended)?"):
                ignore_paths(git, src, sensitive)
        if ptype in ("android", "gradle", "flutter"):
            if ptype != "flutter" and not (src / "gradlew").exists():
                Log.warn("No gradlew found — CI builds need the Gradle wrapper (gradlew + gradle/wrapper/).")
            elif ptype != "flutter" and not (src / "gradle/wrapper/gradle-wrapper.jar").exists():
                Log.warn("gradle/wrapper/gradle-wrapper.jar is missing — builds will fail.")
        wf = src / ".github" / "workflows"
        has_wf = wf.exists() and any(wf.glob("*.y*ml"))
        if ptype == "android" and not has_wf and confirm("No GitHub Actions workflow. Generate the Android build workflow?"):
            wf.mkdir(parents=True, exist_ok=True)
            (wf / "android-build.yml").write_text(ANDROID_WORKFLOW, encoding="utf-8")
            Log.ok("Created .github/workflows/android-build.yml")
        return True

    # ---- push ----
    def push_path(self, src, repo_name=None, private=None, message=None):
        gh = self.gh()
        me = self.me_info(gh)
        owner = self.username
        ptype = detect_project(src)
        Log.info(f"Project: {src}  [type: {ptype}]")
        repo_name = slug(repo_name or ask("Repository name", slug(src.name)))
        repo = gh.repo_get(owner, repo_name)
        created = False
        if repo is None:
            if private is None:
                private = confirm("Create as PRIVATE repository?", bool(self.cfg.get("default_private")))
            desc = ask("Short description (optional)", "")
            with console.status("[cyan]Creating repository..."):
                repo = gh.create_repo(repo_name, private, desc)
            created = True
            Log.ok(f"Repository created: {repo['html_url']}")
        else:
            Log.info(f"Repository exists: {repo['html_url']}")
        git = Git(src, self.token)
        fresh = not git.is_repo()
        if fresh:
            git.run("init")
        branch = git.branch()
        if fresh or not branch:
            branch = self.cfg.get("default_branch") if created or fresh and repo.get("size", 0) == 0 else repo["default_branch"]
            git.run("symbolic-ref", "HEAD", f"refs/heads/{branch}")
        remote_url = f"https://github.com/{owner}/{repo_name}.git"
        git.set_remote(remote_url)
        git.ensure_identity(me)
        ctx = {"git": git, "branch": branch, "remote_url": remote_url, "path": src, "app": self, "repo": repo_name}

        if not self.preflight(src, git, ptype):
            Log.warn("Cancelled.")
            return
        message = message or ask("Commit message", self.cfg.get("commit_message"))
        with console.status("[cyan]Staging files..."):
            git.run("add", "-A")
            fixed = git.fix_exec_bits()
        if fixed:
            Log.ok(f"Set executable bit on: {', '.join(fixed[:4])}{' ...' if len(fixed) > 4 else ''}")
        changes = len([ln for ln in git.run("status", "--porcelain")[1].splitlines() if ln])
        Log.info(f"{changes} change(s) staged.")
        rc, out, err = git.run("commit", "-m", message)
        if rc != 0 and "nothing to commit" not in (out + err).lower():
            if Diagnostics.handle(out + "\n" + err, ctx):
                rc, out, err = git.run("commit", "-m", message)
        if not git.has_commits():
            Log.error("Nothing to push (the folder is empty or fully ignored).")
            return
        Log.ok("Committed." if rc == 0 else "Nothing new to commit — pushing existing commits.")

        for attempt in range(1, 6):
            args = ["push", "-u", "--progress"] + (["--force"] if ctx.get("force") else []) + ["origin", ctx["branch"]]
            rc, out = git.stream(*args, label=f"Pushing → {owner}/{repo_name}")
            if rc == 0:
                break
            Log.error(f"Push failed (attempt {attempt}). Running diagnostics...")
            if not Diagnostics.handle(out, ctx):
                return
        else:
            Log.error("Giving up after several attempts.")
            return
        branch = ctx["branch"]
        if created and branch != repo.get("default_branch"):
            try:
                gh.update_repo(owner, repo_name, default_branch=branch)
            except GitHubError:
                pass
        self.cfg.set("last_project", {"path": str(src), "repo": repo_name})
        self.cfg.set("last_repo", f"{owner}/{repo_name}")
        console.print(Panel(f"[bold green]Pushed successfully![/]\n[underline cyan]{repo['html_url']}[/]  [dim]({branch})[/]",
                            border_style="green", box=box.DOUBLE))
        wf = src / ".github" / "workflows"
        if wf.exists() and any(wf.glob("*.y*ml")) and confirm("Trigger a build now?", False):
            self.build_pipeline(owner, repo_name)

    def push_folder(self):
        src = clean_path(ask("Path to the folder"))
        if not src.is_dir():
            Log.error("Folder not found.")
            return
        self.push_path(src)

    def push_zip(self, zip_path=None, **kw):
        zp = zip_path or self.choose_zip()
        if not zp.exists() or not zipfile.is_zipfile(zp):
            Log.error("Not a valid ZIP file.")
            return
        try:
            root = smart_extract(zp)
        except (zipfile.BadZipFile, RuntimeError) as e:
            Log.error(f"Extraction failed: {e}")
            return
        Log.ok(f"Extracted → {root}")
        self.push_path(root, **kw)

    def repush_last(self):
        last = self.cfg.get("last_project")
        if not last or not Path(last["path"]).is_dir():
            Log.warn("No previous project found.")
            return
        Log.info(f"Last project: {last['path']} → {last['repo']}")
        self.push_path(Path(last["path"]), repo_name=last["repo"])

    def sync_local(self):
        src = clean_path(ask("Local project folder", (self.cfg.get("last_project") or {}).get("path", ".")))
        git = Git(src, self.token)
        if not git.is_repo():
            Log.error("Not a git repository.")
            return
        c = ask("[1] Status  [2] Pull (rebase)  [3] Last 10 commits  [0] Back", "1", ["0", "1", "2", "3"])
        if c == "1":
            console.print(Panel(escape(git.run("status", "-sb")[1]), title="git status"))
        elif c == "2":
            br = git.branch() or "main"
            rc, out = git.stream("pull", "--rebase", "origin", br, label="Pulling")
            if rc != 0:
                Diagnostics.handle(out, {"git": git, "branch": br, "path": src, "app": self, "repo": src.name, "remote_url": ""})
            else:
                Log.ok("Up to date.")
        elif c == "3":
            console.print(Panel(escape(git.run("log", "--oneline", "-n", "10")[1] or "(no commits)"), title="git log"))

    # ---- repositories ----
    def list_repos(self):
        gh = self.gh()
        self.me_info(gh)
        try:
            repos = gh.list_repos()
        except GitHubError as e:
            return self.api_error(e)
        t = Table(title=f"{len(repos)} repositories", box=box.SIMPLE_HEAVY, header_style="bold magenta")
        for c in ("Name", "Vis", "★", "Lang", "Updated"):
            t.add_column(c)
        for r in repos[:40]:
            t.add_row(r["full_name"], "🔒" if r["private"] else "🌐", str(r["stargazers_count"]),
                      r.get("language") or "-", r["updated_at"][:10])
        console.print(t)

    def create_repo(self):
        gh = self.gh()
        self.me_info(gh)
        try:
            r = gh.create_repo(slug(ask("New repository name")), confirm("Private?", bool(self.cfg.get("default_private"))),
                               ask("Description (optional)", ""))
            Log.ok(f"Created: {r['html_url']}")
        except GitHubError as e:
            self.api_error(e)

    def clone_repo(self):
        gh = self.gh()
        o, n = self.pick_repo("Repository to clone")
        dest = ask("Destination folder", f"./{n}")
        git = Git(Path.cwd(), self.token)
        rc, out = git.stream("clone", "--progress", f"https://github.com/{o}/{n}.git", dest, label=f"Cloning {o}/{n}")
        if rc == 0:
            Log.ok(f"Cloned into {dest}")
        else:
            Diagnostics.handle(out, {"git": git, "branch": "", "path": Path.cwd(), "app": self, "repo": n, "remote_url": ""})

    def edit_repo(self):
        gh = self.gh()
        o, n = self.pick_repo()
        try:
            r = gh.repo_get(o, n)
            if not r:
                return Log.error("Repository not found.")
            console.print(Panel(f"[bold]{r['full_name']}[/]\n{r.get('description') or '-'}\n"
                                f"{'private' if r['private'] else 'public'} · default branch: {r['default_branch']} · "
                                f"topics: {', '.join(r.get('topics', [])) or '-'}", border_style="cyan"))
            c = ask("[1] Description  [2] Visibility  [3] Topics  [4] Rename  [5] Default branch  [6] Archive  [0] Back",
                    "0", [str(i) for i in range(7)])
            if c == "1":
                gh.update_repo(o, n, description=ask("New description", r.get("description") or ""))
            elif c == "2":
                gh.update_repo(o, n, private=confirm("Make it PRIVATE? (No = public)", r["private"]))
            elif c == "3":
                gh.set_topics(o, n, [slug(t).lower() for t in ask("Topics (comma-separated)", ",".join(r.get("topics", []))).split(",") if t.strip()])
            elif c == "4":
                new = slug(ask("New name"))
                gh.update_repo(o, n, name=new)
                self.cfg.set("last_repo", f"{o}/{new}")
            elif c == "5":
                gh.update_repo(o, n, default_branch=ask("Default branch", r["default_branch"]))
            elif c == "6" and confirm("Archive (read-only)?", False):
                gh.update_repo(o, n, archived=True)
            if c != "0":
                Log.ok("Updated.")
        except GitHubError as e:
            self.api_error(e)

    def delete_repo(self):
        gh = self.gh()
        o, n = self.pick_repo("Repository to DELETE")
        Log.warn(f"This permanently deletes {o}/{n}. It cannot be undone. (Token needs the 'delete_repo' scope.)")
        if ask(f"Type the full name '{o}/{n}' to confirm", "") != f"{o}/{n}":
            return Log.info("Cancelled.")
        try:
            gh.delete_repo(o, n)
            Log.ok("Deleted.")
        except GitHubError as e:
            self.api_error(e)

    def branches_menu(self):
        gh = self.gh()
        o, n = self.pick_repo()
        try:
            r = gh.repo_get(o, n)
            brs = gh.branches(o, n)
            t = Table(box=box.SIMPLE_HEAVY, header_style="bold magenta")
            t.add_column("Branch")
            t.add_column("Protected")
            for b in brs:
                t.add_row(b["name"] + ("  ★ default" if b["name"] == r["default_branch"] else ""), "🔒" if b["protected"] else "-")
            console.print(t)
            c = ask("[1] Create  [2] Delete  [3] Protect  [4] Set default  [0] Back", "0", ["0", "1", "2", "3", "4"])
            if c == "1":
                base = ask("From branch", r["default_branch"])
                sha = next(b["commit"]["sha"] for b in brs if b["name"] == base)
                gh.create_branch(o, n, ask("New branch name"), sha)
            elif c == "2":
                name = ask("Branch to delete")
                if confirm(f"Delete '{name}'?", False):
                    gh.delete_branch(o, n, name)
            elif c == "3":
                gh.protect(o, n, ask("Branch to protect", r["default_branch"]))
            elif c == "4":
                gh.update_repo(o, n, default_branch=ask("New default branch"))
            if c != "0":
                Log.ok("Done.")
        except (GitHubError, StopIteration) as e:
            self.api_error(e) if isinstance(e, GitHubError) else Log.error("Base branch not found.")

    # ---- build & release ----
    def gen_workflow(self):
        src = clean_path(ask("Project folder", (self.cfg.get("last_project") or {}).get("path", ".")))
        wf = src / ".github" / "workflows"
        wf.mkdir(parents=True, exist_ok=True)
        name = ask("Workflow file name", self.cfg.get("workflow_file"))
        target = wf / name
        if target.exists() and not confirm(f"{name} exists. Overwrite?", False):
            return
        target.write_text(ANDROID_WORKFLOW, encoding="utf-8")
        Log.ok(f"Written: {target}")
        Log.info("Optional signing secrets: KEYSTORE_BASE64, KEYSTORE_PASSWORD, KEY_ALIAS, KEY_PASSWORD (menu 17).")
        if confirm("Commit & push it now?"):
            self.push_path(src, repo_name=(self.cfg.get("last_project") or {}).get("repo"), message="Add Android build workflow")

    def choose_workflow(self, gh, o, n):
        try:
            wfs = gh.list_workflows(o, n)
        except GitHubError as e:
            self.api_error(e)
            wfs = []
        if not wfs:
            Log.warn("No workflows found on GitHub yet (push your .github/workflows/*.yml first).")
            return None
        t = Table(box=box.SIMPLE_HEAVY, header_style="bold magenta")
        for c in ("#", "Name", "File", "State"):
            t.add_column(c)
        for i, w in enumerate(wfs, 1):
            t.add_row(str(i), w["name"], Path(w["path"]).name, w["state"])
        console.print(t)
        default = "1"
        for i, w in enumerate(wfs, 1):
            if Path(w["path"]).name == self.cfg.get("workflow_file"):
                default = str(i)
        raw = ask("Workflow #", default)
        return wfs[int(raw) - 1] if raw.isdigit() and 1 <= int(raw) <= len(wfs) else wfs[0]

    def read_dispatch_inputs(self, gh, o, n, wf_path, ref):
        try:
            text = gh.get_file(o, n, wf_path, ref)
        except GitHubError:
            return True, {}
        yaml = ensure_module("yaml", "pyyaml")
        if yaml is None:
            return ("workflow_dispatch" in text), {}
        try:
            data = yaml.safe_load(text) or {}
        except Exception:
            return ("workflow_dispatch" in text), {}
        on = data.get("on", data.get(True))
        if isinstance(on, dict):
            wd = on.get("workflow_dispatch", "missing")
            return wd != "missing", ((wd or {}).get("inputs") or {}) if isinstance(wd, dict) or wd is None else {}
        if isinstance(on, list):
            return "workflow_dispatch" in on, {}
        return on == "workflow_dispatch", {}

    @staticmethod
    def prompt_inputs(spec):
        vals = {}
        for name, meta in spec.items():
            meta = meta or {}
            t, default = meta.get("type", "string"), meta.get("default")
            label = f"{name} — {meta.get('description', name)}"
            if t == "boolean":
                vals[name] = "true" if confirm(label, str(default).lower() == "true") else "false"
            elif t == "choice":
                opts = [str(o) for o in meta.get("options", [])]
                vals[name] = ask(label + f" {opts}", str(default) if default is not None else opts[0], opts)
            else:
                v = ask(label, "" if default is None else str(default))
                if v != "" or meta.get("required"):
                    vals[name] = v
        return vals

    def find_new_run(self, gh, o, n, wf, ref, t0, known, timeout=75):
        end = time.time() + timeout
        with console.status("[cyan]Waiting for GitHub to start the run..."):
            while time.time() < end:
                try:
                    for r in gh.list_runs(o, n, workflow=wf, event="workflow_dispatch", branch=ref):
                        created = datetime.strptime(r["created_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
                        if r["id"] not in known and created >= t0 - 15:
                            return r
                except GitHubError:
                    pass
                time.sleep(3)
        return None

    def watch_runs(self, gh, o, n, run_ids):
        results, pending = {}, set(run_ids)
        try:
            with make_progress() as prog:
                tasks = {rid: prog.add_task(f"#{rid} queued", total=100) for rid in run_ids}
                while pending:
                    for rid in list(pending):
                        try:
                            run = gh.get_run(o, n, rid)
                            steps = [s for j in gh.get_jobs(o, n, rid) for s in j.get("steps", [])]
                        except GitHubError:
                            continue
                        done = sum(1 for s in steps if s["status"] == "completed")
                        cur = next((s["name"] for s in steps if s["status"] == "in_progress"), run["status"])
                        prog.update(tasks[rid], completed=(done / len(steps) * 100) if steps else 0,
                                    description=f"#{rid} {cur[:32]}")
                        if run["status"] == "completed":
                            prog.update(tasks[rid], completed=100)
                            results[rid] = run
                            pending.discard(rid)
                    if pending:
                        time.sleep(4)
        except KeyboardInterrupt:
            Log.warn("Detached — builds keep running on GitHub.")
        return results

    def diagnose_run(self, gh, o, n, rid):
        Log.step(f"Analysing logs of run #{rid} ...")
        try:
            data = gh.run_logs(o, n, rid)
        except GitHubError as e:
            return self.api_error(e)
        text = ""
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for name in zf.namelist():
                if name.endswith(".txt"):
                    text += zf.read(name).decode("utf-8", "replace") + "\n"
        low = text.lower()
        found = False
        for pattern, hint, action in BUILD_HINTS:
            if re.search(pattern, low):
                found = True
                Log.warn(hint)
                if action == "chmod":
                    last = self.cfg.get("last_project") or {}
                    if last.get("path") and confirm("Fix it now from your local project (chmod +x gradlew) and push?"):
                        git = Git(Path(last["path"]), self.token)
                        git.run("update-index", "--add", "--chmod=+x", "gradlew")
                        git.run("commit", "-m", "Make gradlew executable")
                        rc, out = git.stream("push", "origin", git.branch() or "main", label="Pushing fix")
                        Log.ok("Fixed — trigger the build again.") if rc == 0 else Log.error(out[-300:])
        errs = [ln for ln in text.splitlines() if re.search(r"(error:|FAILED|What went wrong|Exception)", ln)]
        if errs:
            console.print(Panel(escape("\n".join(e[:200] for e in errs[-18:])), title="Last error lines", border_style="red"))
        elif not found:
            Log.info("No obvious error found. Open the run on GitHub for the full log.")

    def trigger_build(self):
        self._dispatch_flow(single=True)

    def build_pipeline(self, owner=None, repo=None):
        self._dispatch_flow(single=False, owner=owner, repo=repo)

    def _dispatch_flow(self, single, owner=None, repo=None):
        gh = self.gh()
        self.me_info(gh)
        o, n = (owner, repo) if owner and repo else self.pick_repo()
        wf = self.choose_workflow(gh, o, n)
        if not wf:
            return
        wf_file = Path(wf["path"]).name
        self.cfg.set("workflow_file", wf_file)
        try:
            ref = ask("Branch / tag to build", gh.repo_get(o, n)["default_branch"])
        except GitHubError as e:
            return self.api_error(e)
        ok, spec = self.read_dispatch_inputs(gh, o, n, wf["path"], ref)
        if not ok:
            return Log.error(f"{wf_file} has no 'workflow_dispatch' trigger. Add it under 'on:' to run it manually.")
        variants = []
        while True:
            Log.step(f"Build variant #{len(variants) + 1}")
            if spec:
                variants.append(self.prompt_inputs(spec))
            else:
                raw = ask("Inputs (key=value,key=value — optional)", "")
                variants.append(dict(p.split("=", 1) for p in raw.split(",") if "=" in p))
            if single or not confirm("Add another variant to build in parallel?", False):
                break
        runs, known = [], set()
        for v in variants:
            t0 = time.time()
            try:
                gh.dispatch(o, n, wf_file, ref, v)
            except GitHubError as e:
                self.api_error(e)
                continue
            Log.ok(f"Dispatched {v or '(no inputs)'}")
            run = self.find_new_run(gh, o, n, wf_file, ref, t0, known)
            if run:
                known.add(run["id"])
                runs.append(run)
                Log.info(f"Run #{run['id']} → {run['html_url']}")
            else:
                Log.warn("Run not detected yet — check the Actions tab.")
        if not runs:
            return
        if single and not confirm("Watch the build live?", True):
            return
        results = self.watch_runs(gh, o, n, [r["id"] for r in runs])
        t = Table(title="Build results", box=box.ROUNDED, header_style="bold magenta")
        for c in ("Run", "Result", "Link"):
            t.add_column(c)
        for rid, run in results.items():
            ok_ = run.get("conclusion") == "success"
            t.add_row(f"#{rid}", f"[{'green' if ok_ else 'red'}]{run.get('conclusion')}[/]", run["html_url"])
        console.print(t)
        failed = [rid for rid, r in results.items() if r.get("conclusion") != "success"]
        for rid in failed:
            self.diagnose_run(gh, o, n, rid)
        if failed or single or not results:
            return
        if confirm("Download the artifacts and publish a GitHub Release?", True):
            files = self.download_artifacts(gh, o, n, list(results))
            if files:
                self.publish_release(gh, o, n, files)

    def download_artifacts(self, gh, o, n, run_ids):
        out_dir = DIST_DIR / f"{n}-{datetime.now():%Y%m%d-%H%M%S}"
        files = []
        for rid in run_ids:
            try:
                arts = gh.artifacts(o, n, rid)
            except GitHubError as e:
                self.api_error(e)
                continue
            for a in arts:
                zp = out_dir / f"{a['name']}.zip"
                try:
                    gh.download(a["archive_download_url"], zp, f"Downloading {a['name'][:30]}")
                    ex = safe_extract(zp, out_dir / a["name"], f"Extracting {a['name'][:28]}")
                except (GitHubError, zipfile.BadZipFile) as e:
                    Log.error(f"{a['name']}: {e}")
                    continue
                zp.unlink(missing_ok=True)
                files += [f for f in ex.rglob("*") if f.is_file()]
        if files:
            Log.ok(f"{len(files)} file(s) saved in {out_dir}")
        else:
            Log.warn("No artifacts found (they may have expired).")
        return files

    def publish_release(self, gh, o, n, files, tag=None):
        tag = tag or ask("Release tag", f"v1.0.{datetime.now():%y%m%d%H%M}")
        title = ask("Release title", tag)
        notes = ask("Release notes (empty = auto-generate)", "")
        pre = confirm("Mark as pre-release?", False)
        try:
            rel = gh.release_by_tag(o, n, tag)
            if rel:
                Log.info(f"Release '{tag}' exists — adding files to it.")
            else:
                rel = gh.create_release(o, n, tag, title, notes, prerelease=pre)
                Log.ok(f"Release created: {rel['html_url']}")
            taken = {a["name"] for a in rel.get("assets", [])}
            with make_progress() as prog:
                for f in files:
                    name = f.name
                    k = 1
                    while name in taken:
                        name, k = f"{f.stem}-{k}{f.suffix}", k + 1
                    t = prog.add_task(f"Uploading {name[:30]}", total=f.stat().st_size)
                    try:
                        gh.upload_asset(rel["upload_url"], f, name, cb=lambda x, t=t: prog.advance(t, x))
                        taken.add(name)
                    except GitHubError as e:
                        Log.error(f"{name}: {e.message}")
            console.print(Panel(f"[bold green]Release ready[/]\n[underline cyan]{rel['html_url']}[/]", border_style="green"))
        except GitHubError as e:
            self.api_error(e)

    def release_flow(self):
        gh = self.gh()
        o, n = self.pick_repo()
        p = clean_path(ask("File or folder to upload (APK/AAB/ZIP...)"))
        files = [p] if p.is_file() else [f for f in p.rglob("*") if f.is_file()] if p.is_dir() else []
        if not files:
            return Log.error("Nothing to upload.")
        self.publish_release(gh, o, n, files)

    def manage_releases(self):
        gh = self.gh()
        o, n = self.pick_repo()
        try:
            rels = gh.list_releases(o, n)
        except GitHubError as e:
            return self.api_error(e)
        t = Table(box=box.SIMPLE_HEAVY, header_style="bold magenta")
        for c in ("#", "Tag", "Title", "Flags", "Assets", "Date"):
            t.add_column(c)
        for i, r in enumerate(rels, 1):
            flags = ("draft " if r["draft"] else "") + ("pre" if r["prerelease"] else "")
            t.add_row(str(i), r["tag_name"], (r["name"] or "")[:28], flags or "-", str(len(r["assets"])), (r["published_at"] or "")[:10])
        console.print(t)
        if not rels:
            return
        c = ask("[1] Delete  [2] Publish draft  [3] Toggle pre-release  [4] Open  [0] Back", "0", ["0", "1", "2", "3", "4"])
        if c == "0":
            return
        idx = ask("Release #", "1")
        if not idx.isdigit() or not 1 <= int(idx) <= len(rels):
            return
        r = rels[int(idx) - 1]
        try:
            if c == "1" and confirm(f"Delete release {r['tag_name']} (and its tag)?", False):
                gh.delete_release(o, n, r["id"], r["tag_name"])
            elif c == "2":
                gh.update_release(o, n, r["id"], draft=False)
            elif c == "3":
                gh.update_release(o, n, r["id"], prerelease=not r["prerelease"])
            elif c == "4":
                open_url(r["html_url"])
            Log.ok("Done.")
        except GitHubError as e:
            self.api_error(e)

    def runs_menu(self):
        gh = self.gh()
        o, n = self.pick_repo()
        try:
            runs = gh.list_runs(o, n)
        except GitHubError as e:
            return self.api_error(e)
        t = Table(title=f"Recent runs — {o}/{n}", box=box.SIMPLE_HEAVY, header_style="bold magenta")
        for c in ("ID", "Workflow", "Status", "Branch", "Event", "Created"):
            t.add_column(c)
        for r in runs:
            col = "green" if r.get("conclusion") == "success" else "red" if r.get("conclusion") else "yellow"
            t.add_row(str(r["id"]), r["name"][:24], f"[{col}]{r.get('conclusion') or r['status']}[/]",
                      r["head_branch"], r["event"], r["created_at"][:16].replace("T", " "))
        console.print(t)
        if not runs:
            return
        c = ask("[w] Watch  [d] Download artifacts  [l] Diagnose logs  [c] Cancel  [r] Re-run failed  [0] Back",
                "0", ["w", "d", "l", "c", "r", "0"])
        if c == "0":
            return
        rid = int(ask("Run ID", str(runs[0]["id"])))
        try:
            if c == "w":
                self.watch_runs(gh, o, n, [rid])
            elif c == "d":
                files = self.download_artifacts(gh, o, n, [rid])
                if files and confirm("Publish them as a GitHub Release?", False):
                    self.publish_release(gh, o, n, files)
            elif c == "l":
                self.diagnose_run(gh, o, n, rid)
            elif c == "c":
                gh.cancel_run(o, n, rid)
                Log.ok("Cancel requested.")
            elif c == "r":
                gh.rerun_failed(o, n, rid)
                Log.ok("Re-run started.")
        except GitHubError as e:
            self.api_error(e)

    def secrets_menu(self):
        gh = self.gh()
        o, n = self.pick_repo()
        c = ask("[1] Set a secret  [2] Keystore → 4 signing secrets  [3] List  [4] Delete  [0] Back", "0", ["0", "1", "2", "3", "4"])
        try:
            if c == "1":
                gh.put_secret(o, n, ask("Secret name").upper(), ask("Value (hidden)", secret=True))
                Log.ok("Secret saved (encrypted).")
            elif c == "2":
                ks = clean_path(ask("Path to your .jks / .keystore file"))
                if not ks.is_file():
                    return Log.error("Keystore not found.")
                gh.put_secret(o, n, "KEYSTORE_BASE64", base64.b64encode(ks.read_bytes()).decode())
                gh.put_secret(o, n, "KEYSTORE_PASSWORD", ask("Keystore password", secret=True))
                gh.put_secret(o, n, "KEY_ALIAS", ask("Key alias"))
                gh.put_secret(o, n, "KEY_PASSWORD", ask("Key password", secret=True))
                Log.ok("Signing secrets saved. Release builds will now be signed.")
            elif c == "3":
                for s in gh.list_secrets(o, n):
                    console.print(f"  [cyan]•[/] {s['name']}  [dim]{s['updated_at'][:10]}[/]")
            elif c == "4":
                gh.delete_secret(o, n, ask("Secret name").upper())
                Log.ok("Deleted.")
        except GitHubError as e:
            self.api_error(e)

    # ---- tools ----
    def readme_flow(self):
        path = clean_path(ask("Project folder", "."))
        name = ask("Project name", path.name)
        desc = ask("Short description", "")
        feats = [f.strip() for f in ask("Key features (comma-separated)", "").split(",") if f.strip()]
        install = ask("Install command", "pip install -r requirements.txt")
        lic = ask("License", "MIT")
        (path / "README.md").write_text(generic_readme_en(name, desc, feats, install, lic), encoding="utf-8")
        (path / "README.fa.md").write_text(generic_readme_fa(name, desc, feats, install, lic), encoding="utf-8")
        Log.ok("README.md and README.fa.md written.")

    def gitignore_flow(self):
        path = clean_path(ask("Project folder", "."))
        ptype = detect_project(path)
        ptype = ask(f"Project type", ptype, list(GITIGNORES.keys()))
        Log.ok(f".gitignore updated (+{write_gitignore(path, ptype)} lines).")

    def doctor(self, path=None):
        path = clean_path(path or ask("Project folder to diagnose", "."))
        rows = []
        add = lambda label, ok, note="": rows.append((label, ok, note))
        add("Git installed", bool(shutil.which("git")), "Termux: pkg install git")
        try:
            requests.get(GITHUB_API, timeout=6, proxies={"https": PROXY} if PROXY else None)
            add("GitHub reachable", True)
        except requests.RequestException:
            add("GitHub reachable", False, "Check internet / set a proxy in Settings")
        if self.token:
            try:
                me = self.me_info()
                add("Token valid", True, f"@{me['login']}")
                sc = getattr(self, "scopes", None)
                if sc is not None:
                    add("Scope: repo", "repo" in sc, "Needed to push")
                    add("Scope: workflow", "workflow" in sc, "Needed to push .github/workflows")
                else:
                    add("Token type", "warn", "Fine-grained: needs Contents + Workflows (+ Actions) write")
            except GitHubError as e:
                add("Token valid", False, e.message)
        else:
            add("Token configured", False, "Settings → token")
        if path.is_dir():
            ptype = detect_project(path)
            add("Project type", None, ptype)
            git = Git(path, self.token)
            isrepo = git.is_repo()
            add("Git repository", isrepo if isrepo else "warn", "" if isrepo else "Will be initialised on push")
            add(".gitignore", (path / ".gitignore").exists(), "Menu 20 creates it")
            files = git.ls_files() if isrepo else [str(p.relative_to(path)) for p in path.rglob("*") if p.is_file() and ".git" not in p.parts][:5000]
            big = [f for f in files if (path / f).is_file() and (path / f).stat().st_size >= 95 * 1024 * 1024]
            add("No files ≥ 95 MB", not big, f"{len(big)} large file(s)" if big else "")
            hits = scan_secrets(path, files)
            add("No leaked tokens/keys", not hits, ", ".join(hits[:3]))
            sens = [f for f in files if Path(f).name in SENSITIVE_NAMES or f.lower().endswith(SENSITIVE_EXT)]
            add("No keystores / .env in push", not sens, ", ".join(sens[:3]))
            if ptype in ("android", "gradle"):
                gw = path / "gradlew"
                add("gradlew present", gw.exists(), "Needed for CI builds")
                if gw.exists() and isrepo:
                    mode = git.run("ls-files", "-s", "gradlew")[1][:6]
                    add("gradlew executable in git", mode == "100755" if mode else "warn", "Auto-fixed on push")
                add("gradle-wrapper.jar", (path / "gradle/wrapper/gradle-wrapper.jar").exists(), "Don't ignore *.jar")
            wf = path / ".github" / "workflows"
            ymls = list(wf.glob("*.y*ml")) if wf.exists() else []
            add("GitHub Actions workflow", bool(ymls), "Menu 11 generates one")
            if ymls:
                add("workflow_dispatch trigger", any("workflow_dispatch" in y.read_text(errors="ignore") for y in ymls),
                    "Required to run builds manually")
        else:
            add("Project folder", False, "not found")
        t = Table(title="PUSHGIT-AT Doctor", box=box.ROUNDED, header_style="bold magenta")
        for c in ("Check", "", "Note"):
            t.add_column(c)
        for label, ok, note in rows:
            mark = "[dim]·[/]" if ok is None else "[yellow]⚠[/]" if ok == "warn" else "[green]✔[/]" if ok else "[red]✘[/]"
            t.add_row(label, mark, note if ok is not True else "")
        console.print(t)
        if path.is_dir() and not (path / ".gitignore").exists() and confirm("Create a recommended .gitignore?"):
            write_gitignore(path, detect_project(path))
            Log.ok(".gitignore created.")

    def publish_self(self):
        dest = bootstrap(ask("Folder to build the project in", str(Path.home() / "PUSHGIT-AT")), self.cfg.get("telegram"))
        Log.ok(f"Project files created in {dest}")
        self.push_path(dest, repo_name="PUSHGIT-AT", message="Initial release of PUSHGIT-AT")

    def settings_menu(self):
        while True:
            tok = f"{self.token[:4]}…{self.token[-4:]}" if self.token else "not set"
            t = Table(title="Settings", box=box.ROUNDED, header_style="bold magenta")
            t.add_column("#")
            t.add_column("Setting")
            t.add_column("Value")
            rows = [("1", "GitHub Access Token", tok), ("2", "Telegram channel", self.cfg.get("telegram")),
                    ("3", "Default branch", self.cfg.get("default_branch")),
                    ("4", "Create repos private by default", str(self.cfg.get("default_private"))),
                    ("5", "Default commit message", self.cfg.get("commit_message")),
                    ("6", "Proxy (http://… / socks5h://…)", self.cfg.get("proxy") or "none"),
                    ("7", "Animations", str(self.cfg.get("animations"))),
                    ("8", "Verify token now", "")]
            for r in rows:
                t.add_row(*r)
            console.print(t)
            c = ask("Select (0 = back)", "0", [str(i) for i in range(9)])
            if c == "0":
                return
            if c == "1":
                self.set_token_interactive()
            elif c == "2":
                self.cfg.set("telegram", ask("Telegram channel (e.g. @mychannel)", self.cfg.get("telegram")))
            elif c == "3":
                self.cfg.set("default_branch", ask("Default branch", self.cfg.get("default_branch")))
            elif c == "4":
                self.cfg.set("default_private", confirm("Private by default?", bool(self.cfg.get("default_private"))))
            elif c == "5":
                self.cfg.set("commit_message", ask("Commit message", self.cfg.get("commit_message")))
            elif c == "6":
                global PROXY
                PROXY = ask("Proxy URL (empty = none)", self.cfg.get("proxy") or "") or None
                self.cfg.set("proxy", PROXY or "")
                if PROXY and PROXY.startswith("socks"):
                    ensure_module("socks", "requests[socks]")
            elif c == "7":
                self.cfg.set("animations", confirm("Enable animations?", bool(self.cfg.get("animations"))))
            elif c == "8":
                self._me = None
                try:
                    me = self.me_info()
                    Log.ok(f"Token OK — @{me['login']} · scopes: {getattr(self, 'scopes', None) or 'fine-grained'}")
                except (GitHubError, UserAbort) as e:
                    Log.error(str(e))

    def view_log(self):
        try:
            lines = LOG_FILE.read_text(encoding="utf-8").splitlines()[-40:]
        except OSError:
            lines = ["(log is empty)"]
        console.print(Panel(escape("\n".join(lines)), title=str(LOG_FILE), border_style="cyan"))

    # ---- main menu ----
    def main_menu(self):
        actions = {k: getattr(self, fn) for _, items in MENU for k, _, fn in items}
        while True:
            show_banner(self.cfg, self.username if self.token else None)
            t = Table(box=box.ROUNDED, border_style="bright_magenta", show_header=False, padding=(0, 1))
            t.add_column(style="bold bright_cyan", justify="right")
            t.add_column()
            for i, (section, items) in enumerate(MENU):
                if i:
                    t.add_section()
                t.add_row("", f"[bold bright_yellow]{section}[/]")
                for k, label, _ in items:
                    t.add_row(k, label)
            t.add_section()
            t.add_row("0", "Exit")
            console.print(t)
            c = ask("Select an option", "0")
            if c == "0":
                console.print(gradient_text(f"Goodbye — {APP_NAME}  ·  {self.cfg.get('telegram')}"))
                return
            fn = actions.get(c)
            if not fn:
                Log.warn("Invalid option.")
                time.sleep(1)
                continue
            try:
                fn()
            except UserAbort:
                Log.info("Cancelled.")
            except GitHubError as e:
                self.api_error(e)
            except KeyboardInterrupt:
                Log.warn("Interrupted.")
            except Exception as e:  # noqa: BLE001
                Log.error(f"Unexpected error: {e}")
            if not ASSUME_YES:
                Prompt.ask("\n[dim]Press Enter to return to the menu[/]", default="", show_default=False)


# ============================================================================
# Entry point
# ============================================================================
def main():
    global ASSUME_YES
    ap = argparse.ArgumentParser(prog="pushgit_at", description=f"{APP_NAME} — smart GitHub push, build & release tool")
    ap.add_argument("--bootstrap", nargs="?", const="PUSHGIT-AT", metavar="DIR", help="create the full project folder (script, READMEs, LICENSE, CI)")
    ap.add_argument("--push", metavar="PATH", help="push a folder non-interactively")
    ap.add_argument("--zip", metavar="FILE", help="extract and push a ZIP non-interactively")
    ap.add_argument("--doctor", metavar="PATH", help="run diagnostics on a project")
    ap.add_argument("--repo", help="repository name for --push/--zip")
    ap.add_argument("--private", action="store_true", help="create the repository as private")
    ap.add_argument("-m", "--message", help="commit message")
    ap.add_argument("-y", "--yes", action="store_true", help="accept defaults, no prompts")
    ap.add_argument("--no-anim", action="store_true", help="disable animations")
    ap.add_argument("--version", action="version", version=f"{APP_NAME} {APP_VERSION}")
    args = ap.parse_args()
    ASSUME_YES = args.yes
    app = App()
    if args.no_anim:
        app.cfg.data["animations"] = False
    try:
        if args.bootstrap:
            dest = bootstrap(args.bootstrap, app.cfg.get("telegram"))
            console.print(f"[bold green]Project created:[/] {dest}")
        elif args.push:
            app.push_path(clean_path(args.push), repo_name=args.repo, private=True if args.private else None, message=args.message)
        elif args.zip:
            app.push_zip(clean_path(args.zip), repo_name=args.repo, private=True if args.private else None, message=args.message)
        elif args.doctor:
            app.doctor(args.doctor)
        else:
            app.main_menu()
    except UserAbort:
        console.print("[yellow]Cancelled.[/]")
    except GitHubError as e:
        app.api_error(e)
        sys.exit(1)
    except KeyboardInterrupt:
        console.print("\n[bold yellow]Interrupted. Goodbye![/]")


if __name__ == "__main__":
    main()