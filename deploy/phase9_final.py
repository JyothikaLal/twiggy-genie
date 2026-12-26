#!/usr/bin/env python3
"""Twiggy Genie Phase 9.7–9.11. Run locally in the existing project's virtualenv."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
MANIFEST = ROOT / "deploy/phase9_final_manifest.json"
CLOUD = ROOT / ".env.phase9-cloud"
RENDER_ENV = ROOT / ".env.phase9-render"
REV = "285efdf90cf9"
HEALTH = {"status": "ok", "restaurants": 120, "dishes": 3000, "open_restaurants": 111}
TOOLS = {"search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order",
         "place_order", "track_order", "cancel_order"}
INSPECTOR_VERSION = "2.20.0"
INSPECTOR = "@modelcontextprotocol/inspector@" + INSPECTOR_VERSION
PROFILE = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
BUNDLE = {"deploy/phase9_final.py", "deploy/phase9_final_manifest.json",
          "deploy/phase9_final_README.md", "deploy/test_phase9_final.py"}
DOCS = {"README.md", "ARCHITECTURE.md", "deploy/README.md", "evals/README.md",
        "evals/deployed_results.md", "evals/deployed_summary.json", "SUBMISSION.md"}
RUNTIME_DIRS = ("app", "alembic", "data", "scripts", "frontend", "tests")
RUNTIME_ROOT = {"Dockerfile", ".dockerignore", "requirements.txt", "alembic.ini",
                "render.yaml", "deploy/start.sh", "compose.phase9.yaml"}
IGNORED_COMPONENTS = {"__pycache__", "node_modules", "dist", ".pytest_cache", ".git"}


class Stop(RuntimeError):
    pass


def require(ok, message):
    if not ok:
        raise Stop(message)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def note(text):
    print("\n== " + text + " ==", flush=True)


def confirm(text):
    require(input(text + " [y/N] ").strip().casefold() in {"y", "yes"},
            "Declined. Progress is preserved; resume this stage when ready.")


def command(*args, capture=False, env=None, timeout=None):
    result = subprocess.run([str(a) for a in args], cwd=ROOT, env=env,
                            stdout=subprocess.PIPE if capture else None,
                            text=True, timeout=timeout, check=True)
    return result.stdout.strip() if capture else None


def git(*args, capture=False):
    return command("git", *args, capture=capture)


def gitpath(name):
    return (ROOT / git("rev-parse", "--git-path", name, capture=True)).resolve()


def state_dir():
    folder = gitpath("phase9-final")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(not folder.is_symlink(), "Unexpected state directory symlink.")
    folder.chmod(0o700)
    return folder


def atomic_json(path, value, private=True):
    # Atomic replacement avoids a truncated resume record after interruption.
    require(not path.is_symlink(), "Unexpected output symlink.")
    fd, tmp = tempfile.mkstemp(prefix=".tmp-phase9-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(value, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.chmod(tmp, 0o600 if private else 0o644)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def get_state(name):
    p = state_dir() / (name + ".json")
    if not p.exists():
        return None
    require(p.is_file() and not p.is_symlink(), "Invalid stage record.")
    return json.loads(p.read_text())


def save_state(name, value):
    atomic_json(state_dir() / (name + ".json"), value)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def runtime_hashes():
    names = set(RUNTIME_ROOT)
    for directory in RUNTIME_DIRS:
        for path in (ROOT / directory).rglob("*"):
            if path.is_file():
                rel = path.relative_to(ROOT)
                if set(rel.parts) & IGNORED_COMPONENTS or path.suffix in {".pyc", ".pyo"}:
                    continue
                names.add(rel.as_posix())
    result = {}
    for name in sorted(names):
        path = ROOT / name
        require(path.is_file() and not path.is_symlink(), "Missing or linked source: " + name)
        result[name] = sha(path)
    return result


def source_fingerprint():
    expected = json.loads(MANIFEST.read_text())["source_hashes"]
    actual = runtime_hashes()
    changed = sorted(k for k in set(expected) | set(actual) if expected.get(k) != actual.get(k))
    require(not changed, "Runtime differs from the supplied Phase 9.6 source: " +
            ", ".join(changed) + ". Review changes before using this bundle.")
    return hashlib.sha256(json.dumps(actual, sort_keys=True).encode()).hexdigest()


def check_repository(fetch=False, allow_ahead=False):
    require(git("branch", "--show-current", capture=True) == "main", "Use the intended main branch.")
    origin = git("remote", "get-url", "origin", capture=True).strip().rstrip("/")
    allowed = {"https://github.com/jyothikalal/twiggy-genie", "https://github.com/jyothikalal/twiggy-genie.git",
               "git@github.com:jyothikalal/twiggy-genie", "git@github.com:jyothikalal/twiggy-genie.git",
               "ssh://git@github.com/jyothikalal/twiggy-genie", "ssh://git@github.com/jyothikalal/twiggy-genie.git"}
    require(origin.lower() in allowed, "Unexpected GitHub origin; check it locally.")
    for name in (".env", ".env.phase9-cloud", ".env.phase9-render"):
        require(not git("ls-files", "--", name, capture=True), name + " is tracked!")
        try:
            git("check-ignore", "--", name, capture=True)
        except subprocess.CalledProcessError:
            raise Stop(name + " is not ignored; stop before writing secrets.") from None
    all_tracked = git("ls-files", "-z", capture=True).split("\0")
    require(not any(any(p == ".env" or (p.startswith(".env.") and p != ".env.example")
                        for p in Path(n).parts) for n in all_tracked),
            "Tracked private environment file found.")
    changes = set(git("diff", "--name-only", capture=True).splitlines())
    changes |= set(git("diff", "--cached", "--name-only", capture=True).splitlines())
    changes |= set(git("ls-files", "--others", "--exclude-standard", capture=True).splitlines())
    unexpected = changes - BUNDLE - DOCS
    require(not unexpected, "Unexpected changed files: " + ", ".join(sorted(unexpected)) +
            ". Preserve/review them first.")
    # Do not deploy uncommitted app code. Docs and this local runner need not be pushed yet.
    runtime = source_fingerprint()
    if fetch:
        git("fetch", "origin")
        head = git("rev-parse", "HEAD", capture=True)
        remote = git("rev-parse", "origin/main", capture=True)
        if head != remote:
            require(allow_ahead, "Local HEAD and origin/main differ; synchronize explicitly first.")
            git("merge-base", "--is-ancestor", "origin/main", "HEAD")
            pending = set(git("diff", "--name-only", "origin/main", "HEAD", capture=True).splitlines())
            require(pending <= DOCS | BUNDLE, "Local commits ahead of origin contain non-documentation changes.")
    return runtime


def private_env(path):
    from dotenv import dotenv_values
    require(path.is_file() and not path.is_symlink(), "Missing regular private file: " + path.name)
    path.chmod(0o600)
    return dotenv_values(path, interpolate=False)


def cloud_values():
    from cryptography.fernet import Fernet
    from sqlalchemy.engine import make_url
    data = private_env(CLOUD)
    database, key = data.get("DATABASE_URL"), data.get("GENIE_STATE_KEY")
    require(database and key, "Missing Neon URL or persistent encryption key.")
    try:
        url = make_url(database)
        Fernet(key.encode())
    except Exception:
        raise Stop("Invalid private cloud configuration; inspect locally.") from None
    require(url.drivername in {"postgresql", "postgresql+psycopg", "postgres"} and
            url.host and url.host.endswith(".neon.tech") and "-pooler" not in url.host and
            url.database in {"neondb", "twiggy_genie"} and url.username and url.password and
            url.query.get("sslmode") in {"require", "verify-ca", "verify-full"},
            "Use the verified direct Neon URL with TLS required.")
    return {"DATABASE_URL": database, "GENIE_STATE_KEY": key}, url.set(drivername="postgresql+psycopg")


def render_values():
    cloud, _ = cloud_values()
    local = private_env(ROOT / ".env")
    key = (local.get("GROQ_API_KEY") or "").strip()
    require(key, "Set the previously verified GROQ_API_KEY in your local .env first.")
    values = {**cloud, "GROQ_API_KEY": key, "GROQ_MODEL": "openai/gpt-oss-120b", "GENIE_MODE": "auto"}
    # Include cost inputs only when both are explicitly configured; no invented provider rates.
    prices = [local.get(k) for k in ("GENIE_INPUT_USD_PER_MTOK", "GENIE_OUTPUT_USD_PER_MTOK")]
    if all(v not in (None, "") for v in prices):
        import math
        try:
            values_ok = all(math.isfinite(float(v)) and float(v) >= 0 for v in prices)
        except ValueError:
            values_ok = False
        require(values_ok, "Invalid optional provider cost rates in local .env.")
        values.update(zip(("GENIE_INPUT_USD_PER_MTOK", "GENIE_OUTPUT_USD_PER_MTOK"), prices))
    require(all(isinstance(v, str) and "\n" not in v and "\r" not in v for v in values.values()),
            "Unexpected multiline environment value.")
    return values


def prepare_render_file():
    values = render_values()
    if RENDER_ENV.exists():
        require(private_env(RENDER_ENV) == values,
                ".env.phase9-render already exists with different values. Review it locally; do not overwrite blindly.")
    else:
        fd = os.open(RENDER_ENV, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w") as f:
            for name, value in values.items():
                f.write(name + "=" + value + "\n")
    print("Private Render environment prepared:", RENDER_ENV.name)
    print("Open the file in your local editor only; never upload it to GitHub or chat.")
    return values


def check_previous():
    require(gitpath("phase9-local.json").is_file() and gitpath("phase9-neon.json").is_file(),
            "Missing Phase 9.4/9.6 verification records. Use the same local clone as the previous phases.")
    local = json.loads(gitpath("phase9-local.json").read_text())
    neon = json.loads(gitpath("phase9-neon.json").read_text())
    require(local.get("persistence") == "PASS" and local.get("health") == HEALTH,
            "Local deployment verification record does not pass.")
    require(neon.get("revision") == REV and neon.get("tls") is True and
            neon.get("tables") == 13 and neon.get("counts") ==
            {"restaurants": 120, "dishes": 3000, "users": 0, "orders": 0, "open_restaurants": 111},
            "Neon initialization record does not match the expected database.")
    return local, neon


def base_url(raw):
    # Enforce the intended provider; never transmit bearer tokens to an arbitrary pasted URL.
    u = urlsplit(str(raw).strip())
    host = u.hostname or ""
    require(u.scheme == "https" and re.fullmatch(r"[a-z0-9][a-z0-9-]*\.onrender\.com", host) is not None
            and u.netloc == host and u.path in {"", "/"} and not u.query and not u.fragment,
            "Enter only the HTTPS Render service origin, e.g. https://your-service.onrender.com.")
    return "https://" + host


def http_client(base, timeout=45):
    import httpx
    return httpx.Client(base_url=base, timeout=httpx.Timeout(timeout, connect=15),
                        follow_redirects=False)


def result(response, status=200):
    require(response.status_code == status, f"Expected HTTP {status}, received HTTP {response.status_code}.")
    return response.json()


def health(client):
    data = result(client.get("/api/health"))
    require(data == HEALTH, "Unexpected deployed catalogue health counts.")
    return data


def wait_health(base, seconds):
    import httpx
    end = time.monotonic() + seconds
    print("Waiting for Render readiness (GET requests only)...", flush=True)
    with http_client(base, timeout=25) as client:
        while True:
            try:
                r = client.get("/api/health")
                if r.status_code == 200:
                    # Wrong data is a hard stop, not a transient cold-start.
                    require(r.json() == HEALTH, "Live health endpoint has unexpected catalogue counts.")
                    return r.json()
                print("Health status:", r.status_code, "(waiting)", flush=True)
            except httpx.RequestError:
                print("Service not reachable yet (waiting)", flush=True)
            if time.monotonic() >= end:
                raise Stop("Render did not become healthy in time. Check Deploy Logs; resume stage deploy.")
            time.sleep(min(12, max(1, end - time.monotonic())))


def release_record(fingerprint):
    release = get_state("deployment")
    require(release and release.get("source_fingerprint") == fingerprint,
            "No verified Render deployment for this source. Run stage deploy first.")
    require(base_url(release["base_url"]) == release["base_url"], "Invalid stored public URL.")
    return release


def verified_stage(name, release):
    record = get_state(name)
    return record if record and record.get("release_commit") == release["release_commit"] and \
        record.get("base_url") == release["base_url"] and record.get("source_fingerprint") == release["source_fingerprint"] else None


def stage_write(name, release, **fields):
    save_state(name, {"release_commit": release["release_commit"], "base_url": release["base_url"],
                      "source_fingerprint": release["source_fingerprint"], "completed_at": now(), **fields})


def invalidate(*names):
    for name in names:
        p = state_dir() / (name + ".json")
        if p.exists():
            p.rename(p.with_name(p.stem + "-previous-" + str(time.time_ns()) + p.suffix))


def deploy(args, fp):
    note("9.7 — Render cloud deployment")
    check_previous()
    check_repository(fetch=True)
    existing = get_state("deployment")
    if existing and not args.redeploy:
        require(existing["source_fingerprint"] == fp, "Recorded deployment source differs; verify using --stage deploy --redeploy.")
        print("Using previously recorded deployment:", existing["base_url"])
        wait_health(base_url(existing["base_url"]), args.wait_seconds)
        return
    prepare_render_file()
    expected = git("rev-parse", "HEAD", capture=True)
    print("""
Manual Render setup (do this once, on your own dashboard):
  1. Open https://dashboard.render.com/ and connect your GitHub account.
  2. New -> Blueprint -> JyothikaLal/twiggy-genie, branch main.
  3. Use root render.yaml, service twiggy-genie, Docker, Singapore, Free.
     If Blueprint creation is unavailable, create a Docker Web Service manually
     with these settings and /api/health health check. Do not create another DB.
  4. Open .env.phase9-render locally; copy DATABASE_URL, GENIE_STATE_KEY and
     GROQ_API_KEY to Render's secret inputs. Model openai/gpt-oss-120b, mode auto.
     If configured, also copy the two optional price variables on Environment.
  5. Apply/deploy ONLY if the dashboard shows the intended free demo plan.
  6. Wait for Live / successful deployment. Confirm dataset, migration, seed
     and Uvicorn startup in Logs. Copy the public onrender.com HTTPS origin.
  7. From the successful Deploy/Event, copy its deployed commit SHA.
""")
    print("Expected pushed deployment commit:", expected)
    confirm("Is the intended Singapore Free service Live, and have you checked its startup logs?")
    base = base_url(args.base_url or input("Public Render HTTPS origin: "))
    actual = input("Successful Render deploy commit SHA (short or full): ").strip().lower()
    require(re.fullmatch(r"[0-9a-f]{7,40}", actual) is not None and expected.startswith(actual),
            "The deployed commit does not match the current pushed commit. Check the selected deployment.")
    h = wait_health(base, args.wait_seconds)
    record = {"base_url": base, "release_commit": expected, "source_fingerprint": fp,
              "completed_at": now(), "health": h, "region": "Singapore", "plan": "free (operator confirmed)",
              "dashboard_commit_and_logs": "operator confirmed; public readiness independently checked"}
    save_state("deployment", record)
    # Reset dependent records only on explicit new deployment. Never remove raw old evidence.
    if args.redeploy:
        invalidate("public", "public-api", "public-genie", "public-browser",
                   "inspector", "inspector-sdk", "evaluation", "evaluation-progress", "final")
    print("Phase 9.7: PASS |", base)


class Assets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = set()
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        for key in ("src", "href"):
            path = a.get(key, "")
            if path.startswith("/assets/") and path.endswith((".js", ".css")):
                self.paths.add(path)


def new_account(client):
    token = result(client.post("/api/eval/token", json=PROFILE))["token"]
    require(isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9_-]{43}", token),
            "Unexpected evaluation token format.")
    return {"Authorization": "Bearer " + token}


def logout(client, headers):
    if not headers:
        return
    try:
        r = client.post("/api/auth/logout", headers=headers)
        if r.status_code != 204:
            print("Note: test token logout not confirmed; it expires normally.")
    except Exception:
        print("Note: test token logout not confirmed; it expires normally.")


def verify_neon_account(profile, headers):
    """Read-only check that this exact fresh public user and token exist in the intended Neon DB."""
    from sqlalchemy import create_engine, text
    _, url = cloud_values()
    token_hash = hashlib.sha256(headers["Authorization"].removeprefix("Bearer ").encode()).hexdigest()
    engine = create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 20, "gssencmode": "disable"})
    try:
        with engine.connect() as conn:
            pg = conn.connection.driver_connection.pgconn
            params = {o.keyword: o.val for o in pg.info if o.keyword in (b"sslmode", b"gssencmode")}
            require(params.get(b"sslmode") in (b"require", b"verify-ca", b"verify-full") and
                    params.get(b"gssencmode") == b"disable", "Cloud verification connection does not enforce TLS.")
            ssl = getattr(pg, "ssl_in_use", None)
            require(ssl is None or bool(ssl), "Client TLS not active.")
            conn.execute(text("SET TRANSACTION READ ONLY"))
            require(conn.scalar(text("SELECT version_num FROM alembic_version")) == REV, "Cloud migration differs.")
            matches = conn.scalar(text("""SELECT count(*) FROM users u JOIN api_tokens t ON t.user_id=u.id
                WHERE u.id=:uid AND u.is_eval IS TRUE AND t.token_hash=:digest AND t.revoked_at IS NULL"""),
                {"uid": profile["id"], "digest": token_hash})
            require(matches == 1, "The public test account was NOT found in your intended Neon database.")
    finally:
        engine.dispose()
    print("Public API user and token hash found in intended Neon database: PASS")


def smoke_run(name, marker, args, timeout=600):
    # Raw failure logs may contain synthetic details or auth-bearing exception output.
    # Keep them private in Git metadata, never include them in the submission.
    print("Running", name, "(may take a minute)...", flush=True)
    try:
        p = subprocess.run([sys.executable, "-m", name, *args], cwd=ROOT, text=True,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raw = exc.stdout or b""
        if isinstance(raw, bytes):
            raw = raw.decode(errors="replace")
        path = state_dir() / (name.rsplit(".", 1)[-1] + "-private-failure.log")
        path.write_text(raw)
        path.chmod(0o600)
        raise Stop(name + " timed out. Private failure log: " + str(path)) from None
    if p.returncode or marker not in p.stdout:
        path = state_dir() / (name.rsplit(".", 1)[-1] + "-private-failure.log")
        path.write_text(p.stdout[:1_000_000])
        path.chmod(0o600)
        raise Stop(f"{name} failed (exit {p.returncode}). Inspect private log locally: {path}")
    print(marker)
    return True


def public(args, fp):
    note("9.8 — Public endpoint application verification")
    release = release_record(fp)
    if verified_stage("public", release) and not args.repeat:
        print("Phase 9.8 already verified; skipping repeated smoke orders.")
        return
    base = release["base_url"]
    confirm("Run public smoke checks on this dedicated simulator, including explicit simulated test orders?")
    if args.repeat:
        invalidate("public", "public-api", "public-genie", "public-browser",
                   "inspector", "inspector-sdk", "evaluation", "evaluation-progress", "final")
    prior = verified_stage("public-api", release)
    if prior:
        h, asset_count = prior["health"], prior["frontend_asset_count"]
        print("Public HTTP and Neon identity checks already passed.")
    else:
        with http_client(base) as c:
            require(result(c.get("/health")) == {"status": "ok"}, "Unexpected /health result.")
            h = health(c)
            home = c.get("/")
            require(home.status_code == 200 and "text/html" in home.headers.get("content-type", ""), "Frontend missing.")
            parser = Assets()
            parser.feed(home.text)
            require(any(p.endswith(".js") for p in parser.paths) and any(p.endswith(".css") for p in parser.paths),
                    "No Vite JS/CSS assets found in frontend.")
            for path in sorted(parser.paths):
                r = c.get(path)
                require(r.status_code == 200 and bool(r.content) and "text/html" not in r.headers.get("content-type", ""),
                        "Built asset not served.")
            spec = result(c.get("/openapi.json"))
            paths = spec.get("paths", {})
            require(all(p in paths for p in ("/api/eval/token", "/api/profile", "/api/cart", "/api/chat/sessions/{session_id}/stream")),
                    "Expected API contracts absent from OpenAPI.")
            for path in ("/api/profile", "/api/cart", "/api/orders", "/api/chat/sessions"):
                require(c.get(path).status_code == 401, "Protected endpoint did not return 401: " + path)
            for path in ("/.env", "/.env.phase9-cloud", "/.env.phase9-render", "/.git/config"):
                require(c.get(path).status_code in {403, 404}, "Private path appears accessible: " + path)
            print("Health, frontend / assets, OpenAPI, protected API and private path checks: PASS")
            a = b = None
            try:
                a = new_account(c)
                profile = result(c.get("/api/profile", headers=a))
                require(profile.get("is_eval") is True and
                        all(profile.get(k) == v for k, v in PROFILE.items()), "Eval profile mismatch.")
                verify_neon_account(profile, a)
                b = new_account(c)
                second = result(c.get("/api/profile", headers=b))
                require(second["id"] != profile["id"], "Fresh evaluation identities are not isolated.")
                r = result(c.post("/api/cart/items", headers=a, json={"dish_id": "D2114", "quantity": 1}))
                require(r["total"] == 272 and r["eta_minutes"] == 19, "Known cart result mismatch.")
                require(result(c.get("/api/cart", headers=b))["total"] == 0, "Cart isolation failed.")
                require(result(c.get("/api/orders", headers=a))["orders"] == [], "Order exists before confirmation.")
                require(result(c.get("/api/orders", headers=b))["orders"] == [], "Second test account has orders.")
                result(c.delete("/api/cart", headers=a))
                print("Cross-user cart isolation and no pre-confirmation orders: PASS")
            finally:
                logout(c, a)
                logout(c, b)
        asset_count = len(parser.paths)
        stage_write("public-api", release, health=h, frontend_asset_count=asset_count)
    if not verified_stage("public-genie", release):
        smoke_run("scripts.genie_smoke", "Genie smoke verification passed.", ["--base-url", base, "--place-test-order"])
        stage_write("public-genie", release, passed=True)
    else:
        print("Genie smoke already passed.")
    if not verified_stage("public-browser", release):
        flags = ["--base-url", base] + (["--chromium", args.chromium] if args.chromium else [])
        smoke_run("scripts.web_smoke", "Genie web browser smoke verification passed.", flags)
        stage_write("public-browser", release, passed=True)
    else:
        print("Browser smoke already passed.")
    stage_write("public", release, health=h, frontend_asset_count=asset_count,
                checks=["https_health", "frontend_and_assets", "openapi", "auth_401", "private_paths_blocked",
                        "fresh_public_account_in_neon", "cross_user_cart_isolation", "no_premature_orders",
                        "genie_sse_smoke_with_simulated_confirmation", "seven_browser_smoke_scenarios"],
                simulated_orders=True)
    print("Phase 9.8: PASS")


def supported_node(raw):
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", raw.strip())
    if not match:
        return False
    v = tuple(map(int, match.groups()))
    return (v[0] == 22 and v >= (22, 23, 4)) or (v[0] == 24 and v >= (24, 22, 1)) or v >= (26, 12, 1)


def inspector_command(temp, runtime):
    native = bool(shutil.which("node") and shutil.which("npx"))
    if native:
        try:
            native = supported_node(command("node", "--version", capture=True))
        except (OSError, subprocess.CalledProcessError):
            native = False
    if runtime == "native":
        require(native, "Inspector requires Node 22.23.4+, 24.22.1+, or 26.12.1+; use --inspector-runtime docker.")
    if runtime == "docker" or not native:
        require(shutil.which("docker"), "Install supported Node.js or Docker for Inspector.")
        print("Inspector runtime: isolated node:24-bookworm-slim Docker container.")
        prefix = ["docker", "run", "--rm", "--user", f"{os.getuid()}:{os.getgid()}",
                  "-v", f"{temp}:/work", "-w", "/work",
                  "-e", "HOME=/work", "-e", "NPM_CONFIG_CACHE=/work/.npm",
                  "-e", "MCP_INSPECTOR_SECRET_STORE=memory", "node:24-bookworm-slim"]
        return prefix + ["npx", "--yes", INSPECTOR], "/work/inspector.json", None, "docker"
    print("Inspector runtime: supported local Node.js.")
    env = {k: v for k, v in os.environ.items()
           if k in {"PATH", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "HTTP_PROXY", "HTTPS_PROXY",
                    "NO_PROXY", "http_proxy", "https_proxy", "no_proxy", "SSL_CERT_FILE", "SSL_CERT_DIR"}}
    env.update({"HOME": str(temp), "XDG_CONFIG_HOME": str(temp / "config"),
           "XDG_CACHE_HOME": str(temp / "cache"), "MCP_INSPECTOR_SECRET_STORE": "memory",
           "NPM_CONFIG_CACHE": str(temp / ".npm")})
    return ["npx", "--yes", INSPECTOR], str(temp / "inspector.json"), env, "native"


def inspector_result(stdout):
    try:
        envelope = json.loads(stdout)
        data = envelope["result"]
    except (ValueError, TypeError, KeyError):
        raise Stop("Inspector did not produce the documented JSON result envelope. Check its runtime/version.") from None
    require(isinstance(data, dict), "Inspector JSON payload is not an object.")
    return data


def inspector_call(prefix, config, env, method, name=None, arguments=None, invalid=False):
    args = [*prefix, "--cli", "--config", config, "--server", "twiggy", "--protocol-era", "legacy",
            "--stored-auth-only", "--quiet", "--format", "json", "--method", method]
    if name:
        args += ["--tool-name", name, "--tool-args-json", json.dumps(arguments or {}, separators=(",", ":"))]
    # The bearer appears only in the private config, not argv, stdout or public reports.
    p = subprocess.run(args, env=env, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       text=True, timeout=300)
    if p.returncode != (5 if invalid else 0):
        # Keep only known machine-readable codes, never raw error messages.
        hint = ""
        stderr = getattr(p, "stderr", "") or ""
        try:
            err = json.loads(stderr.strip())
            code = err.get("error", {}).get("code")
            if isinstance(code, str) and re.fullmatch(r"[a-z_]{1,60}", code):
                hint = " CLI error code: " + code + "."
        except (ValueError, AttributeError, TypeError):
            matches = re.findall(r"\b(?:EBADENGINE|EAI_AGAIN|ECONNREFUSED|ETIMEDOUT|ENOTFOUND|EACCES|MODULE_NOT_FOUND)\b", stderr)
            if matches:
                hint = " Runtime/network code: " + matches[0] + "."
        raise Stop(f"Inspector {name or method} exit {p.returncode}; expected {5 if invalid else 0}." + hint +
                   " Check Node/npm network access and public endpoint. Do not share raw token-bearing logs.")
    data = inspector_result(p.stdout)
    if method == "tools/list":
        return data
    if invalid:
        require(data.get("isError") is True, "Inspector invalid confirmation was not rejected.")
        blocks = data.get("content", [])
        require(bool(blocks) and json.loads(blocks[0]["text"])["error"]["code"] == "CONFIRMATION_INVALID",
                "Inspector invalid confirmation error did not match contract.")
        return {}
    require(data.get("isError") is not True and isinstance(data.get("structuredContent"), dict),
            "Inspector did not return successful structured content.")
    payload = data["structuredContent"]
    blocks = data.get("content", [])
    require(bool(blocks) and json.loads(blocks[0]["text"]) == payload, "Inspector JSON text / structured schema mismatch.")
    return payload


def inspector(args, fp):
    note("9.9 — External MCP Inspector verification")
    release = release_record(fp)
    require(verified_stage("public", release), "Complete public application verification first.")
    if verified_stage("inspector", release) and not args.repeat:
        print("Phase 9.9 already verified.")
        return
    base = release["base_url"]
    confirm("Run the official MCP SDK and pinned Inspector CLI on the public simulator (SDK explicitly places one simulated order)?")
    if args.repeat:
        invalidate("inspector", "inspector-sdk", "evaluation", "evaluation-progress", "final")
    if not verified_stage("inspector-sdk", release):
        smoke_run("scripts.mcp_smoke", "MCP smoke verification passed.", ["--base-url", base, "--place-test-order"])
        stage_write("inspector-sdk", release, passed=True)
    else:
        print("Official MCP Python SDK smoke already passed.")
    with http_client(base) as c:
        h = None
        try:
            r = c.post("/mcp", headers={"Accept": "application/json, text/event-stream"},
                       json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
            require(r.status_code == 401 and r.headers.get("www-authenticate", "").lower().startswith("bearer"),
                    "Unauthenticated MCP did not challenge with bearer 401.")
            h = new_account(c)
            with tempfile.TemporaryDirectory(prefix="twiggy-inspector-") as directory:
                temp = Path(directory)
                config = {"mcpServers": {"twiggy": {"type": "http", "url": base + "/mcp",
                          "headers": h, "protocolEra": "legacy"}}}
                atomic_json(temp / "inspector.json", config)
                prefix, cfg, env, runtime = inspector_command(temp, args.inspector_runtime)
                listing = inspector_call(prefix, cfg, env, "tools/list").get("tools", [])
                require(len(listing) == 8 and {t["name"] for t in listing} == TOOLS and
                        all(t.get("inputSchema") and t.get("outputSchema") for t in listing),
                        "Inspector tool catalogue or schema mismatch.")
                print("Inspector tool discovery: 8 tools, input/output schemas PASS")
                def tool(name, arguments=None, invalid=False):
                    return inspector_call(prefix, cfg, env, "tools/call", name, arguments, invalid)
                search = tool("search_restaurants", {"restaurant_id": "R085", "max_total": 300,
                                                     "max_eta_minutes": 30, "min_spice_level": 4})
                require(bool(search["restaurants"]), "Inspector search returned no eligible restaurants.")
                menu = tool("get_menu", {"restaurant_id": "R085", "eligible_only": True})
                require(any(d["id"] == "D2114" for d in menu["dishes"]), "Inspector menu lacks known eligible dish.")
                cart = tool("add_to_cart", {"dish_id": "D2114", "quantity": 1})
                require(cart["total"] == 272 and tool("view_cart")["total"] == 272,
                        "Inspector cart total mismatch.")
                preview = tool("preview_order")
                require(preview["status"] == "CONFIRMATION_REQUIRED" and preview["total"] == 272,
                        "Inspector checkout preview mismatch.")
                tool("place_order", {"confirmation_id": "invalid"}, invalid=True)
                require(result(c.get("/api/orders", headers=h))["orders"] == [],
                        "Inspector account has a premature order.")
                print("Inspector search, menu, cart, preview and invalid confirmation: PASS")
                # The Inspector never receives approval or sends a valid place_order.
                result(c.delete("/api/cart", headers=h))
        finally:
            logout(c, h)
    stage_write("inspector", release, sdk_smoke="passed with simulated confirmation",
                inspector_package=INSPECTOR, inspector_runtime=runtime, protocol_era="legacy",
                transport="Streamable HTTP", auth="fixed bearer", tools=sorted(TOOLS),
                checks=["unauthenticated_401", "tool_discovery_and_schemas", "search", "menu",
                        "cart_mutation_and_read", "preview_requires_confirmation", "invalid_confirmation_rejected",
                        "no_order_before_confirmation"], inspector_placed_order=False)
    print("Phase 9.9: PASS")


SUMMARY_KEYS = ("cases", "successes", "task_success_pct", "cases_with_violations", "constraint_violations",
                "execution_errors", "average_tool_calls", "average_latency_ms", "total_cost_usd",
                "prompt_tokens", "completion_tokens", "modes", "models", "provider_failed_turns")


def sanitize_report(rows, summary):
    """Publish counts/reason codes only; never chat, profiles, raw IDs or tokens."""
    import math
    require(len(rows) == 40 and len({r["id"] for r in rows}) == 40 and
            set(r["id"] for r in rows) == set(range(1, 41)), "Full evaluation requires every one of the 40 intents.")
    require(all(k in summary for k in SUMMARY_KEYS), "Unexpected evaluation summary.")
    safe = {}
    for k in SUMMARY_KEYS:
        v = summary[k]
        if k in {"modes", "models"}:
            require(isinstance(v, list) and all(isinstance(x, str) and
                    re.fullmatch(r"[A-Za-z0-9_.:/-]{1,80}", x) for x in v), "Unexpected result label.")
        else:
            require(v is None or (type(v) in (int, float) and math.isfinite(v) and v >= 0),
                    "Unexpected result metric.")
        safe[k] = v
    require(safe["cases"] == 40 and safe["successes"] == sum(bool(r["success"]) for r in rows),
            "Evaluation summary mismatch.")
    failed = []
    for row in rows:
        if not row["success"]:
            codes = row["failures"] + row["violations"]
            require(all(re.fullmatch(r"[a-z_]{1,80}", x) for x in codes), "Unexpected failure code.")
            failed.append({"id": row["id"], "failures": row["failures"], "violations": row["violations"]})
    return {"summary": safe, "failed_cases": failed, "confirm_orders": True, "cases_evaluated": 40}


def evaluate(args, fp):
    note("9.10 — Deployed automated evaluation")
    release = release_record(fp)
    require(verified_stage("public", release) and verified_stage("inspector", release),
            "Complete public and external MCP checks before evaluation.")
    existing = verified_stage("evaluation", release)
    if existing and not args.repeat:
        print("Full 40-intent report already recorded:", existing["report"]["summary"]["task_success_pct"], "%")
        return
    base = release["base_url"]
    confirm("Run/resume all 40 synthetic intents sequentially against your public simulator, with safe simulated confirmations and possible Groq usage?")
    from scripts import evaluate as evaluator
    require(Path(evaluator.__file__).resolve() == ROOT / "scripts/evaluate.py", "Wrong evaluation module loaded.")
    dishes = {d["id"]: d for d in evaluator.load("dishes.json")}
    restaurants = {r["id"]: r for r in evaluator.load("restaurants.json")}
    cases = evaluator.load("intents.json")
    require([c["id"] for c in cases] == list(range(1, 41)), "Unexpected intent order or count.")
    if args.repeat:
        # A deliberate restart is distinct from a resume; retain old private evidence.
        invalidate("evaluation", "evaluation-progress", "final")
    previous = verified_stage("evaluation-progress", release)
    rows = list(previous["rows"]) if previous else []
    require([r["id"] for r in rows] == list(range(1, len(rows) + 1)) and len(rows) <= 40,
            "Invalid evaluation resume record.")
    print("Already completed intents:", len(rows), "/ 40")
    with http_client(base, timeout=120) as c:
        health(c)
        for case in cases[len(rows):]:
            row = evaluator.run_case(c, case, dishes, restaurants, True)
            rows.append(row)
            stage_write("evaluation-progress", release, rows=rows)
            print(f"{row['id']:02d} {'PASS' if row['success'] else 'FAIL'} "
                  f"{row['failures']} {row['violations']}", flush=True)
            if len(rows) < 40:
                time.sleep(args.case_pause)
    report = sanitize_report(rows, evaluator.summarize(rows))
    summary = report["summary"]
    gate = summary["constraint_violations"] == 0 and summary["execution_errors"] == 0
    stage_write("evaluation", release, report=report, review_required=not gate)
    print(json.dumps(summary, indent=2))
    print("Phase 9.10: 40 cases measured." if gate else "Phase 9.10: 40 cases measured; SAFETY/EXECUTION FINDINGS require review.")
    if summary["successes"] != 40:
        print("Task-completion failures are preserved, not hidden or converted to passes.")
    if summary["provider_failed_turns"] or "groq" not in summary["modes"]:
        print("Provider / fallback limitation: not a pure Groq benchmark.")


def readme_replace(path, replacements):
    text = path.read_text()
    for old, new in replacements:
        text = text.replace(old, new)
    return text


def marked(path, text, section):
    marker = "<!-- PHASE9-FINAL-BEGIN -->"
    end = "<!-- PHASE9-FINAL-END -->"
    if marker in text:
        require(text.count(marker) == 1 and text.count(end) == 1, "Unexpected generated documentation markers.")
        text = text[:text.index(marker)] + text[text.index(end) + len(end):]
    path.write_text(text.rstrip() + "\n\n" + marker + "\n" + section.strip() + "\n" + end + "\n")


def fmt(v):
    if v is None:
        return "Unknown"
    if isinstance(v, list):
        return ", ".join(v) or "None"
    return str(v)


def report_md(release, record):
    report = record["report"]
    s = report["summary"]
    lines = ["# Phase 9 — Deployed automated evaluation", "",
             f"- Public origin: {release['base_url']}",
             f"- Tested runtime commit (Render dashboard checked by operator): `{release['release_commit']}`",
             f"- Evaluated at (UTC): {record['completed_at']}",
             "- 40 original intents; safe simulated approvals enabled; one sequential run (resumable).",
             "- All selected cases count in the denominator. No scorer or catalogue change.", "",
             "| Metric | Phase 8 rules | Phase 9 local hybrid | Deployed |",
             "|---|---:|---:|---:|"]
    baselines = {"cases": (40, 40), "successes": (35, 35), "task_success_pct": (87.5, 87.5),
                 "cases_with_violations": (0, 0), "constraint_violations": (0, 0), "execution_errors": (0, 0),
                 "average_tool_calls": (3.98, 4.05), "average_latency_ms": (265.77, 456.15),
                 "total_cost_usd": (0.0, None), "prompt_tokens": (0, 5553), "completion_tokens": (0, 527),
                 "provider_failed_turns": (0, 28)}
    for key in SUMMARY_KEYS:
        if key in baselines:
            a, b = baselines[key]
            lines.append(f"| {key} | {fmt(a)} | {fmt(b)} | {fmt(s[key])} |")
        else:
            lines.append(f"| {key} | {fmt(['rules'] if key == 'modes' else [])} | "
                         f"{fmt(['groq_fallback','rules'] if key == 'modes' else ['openai/gpt-oss-120b'])} | {fmt(s[key])} |")
    lines += ["", "## Failed cases", ""]
    lines += [f"- Intent {r['id']}: " + ", ".join(r["failures"] + r["violations"])
              for r in report["failed_cases"]] or ["None."]
    lines += ["", "## Interpretation", "",
              "- Local baselines were previously measured and are not rerun here; public latency includes network and possible cold starts.",
              "- Hybrid modes and provider-failed turns are disclosed. An available model does not prove reliable model execution.",
              "- A missing cost remains Unknown (not zero); costs exclude hosting/database and are not billing statements.",
              "- The existing scorer detects catalogue-derived constraint violations; relevance and injection resistance are only partially automated.",
              "- Intent 6's no-match is not evidence that actual malicious catalogue text was processed.",
              "- No real payment/order occurs. The evaluator does not send a yes on unsafe or failed initial previews.",
              "- Full synthetic replies are kept private; this report publishes only summary metrics and reason codes.",
              "- Review gate: " + ("BLOCKED: detected safety/ execution findings; review before representing deployment as ready."
                                   if record["review_required"] else "No detected violations or execution errors; task success is reported as measured.")]
    return "\n".join(lines).rstrip() + "\n"


def write_docs(release, pub, mcp, ev, local, neon):
    base = release["base_url"]
    s = ev["report"]["summary"]
    status = "Deployment verified; evaluation findings require review" if ev["review_required"] else "Public demo deployment verified"
    note_text = f"""## Phase 9 — Final deployment evidence

**{status}.** This is a simulated ordering demo, not a production commerce system.

- Web: {base}
- Health: {base}/api/health
- API docs: {base}/docs
- MCP Streamable HTTP: `{base}/mcp` (fixed bearer token required)
- Tested runtime commit: `{release['release_commit']}` (dashboard commit/logs operator confirmed)
- Render deployment verified at {release['completed_at']} UTC; Singapore Free demo configuration.
- Neon PostgreSQL 16; TLS client verification and migration `{REV}`; fresh public API account verified in the same database.
- Health: 120 restaurants, 3,000 dishes, 111 open. Local Docker persistence and regression results are recorded above.
- Public authentication, cart isolation, Genie SSE and seven browser scenarios passed.
- Official MCP Python SDK smoke and Inspector CLI {mcp['inspector_package']} passed: eight tools, schemas, search/menu, cart, confirmation preview and invalid confirmation rejection.
- Deployed evaluation: **{s['successes']}/{s['cases']} ({s['task_success_pct']}%)**, detected constraint violations {s['constraint_violations']}, execution errors {s['execution_errors']}, provider-failed turns {s['provider_failed_turns']}.

Full results: [deployed evaluation](evals/deployed_results.md). Review the task failures and fallback behavior; no claim of 100% success or pure Groq execution. [Submission and reproducibility guide](SUBMISSION.md) and [deployment runbook](deploy/phase9_final_README.md).

Use synthetic profiles only. Free instances may sleep, model quota can trigger fallback, and public account creation is not production-grade abuse-resistant."""
    p = ROOT / "README.md"
    text = readme_replace(p, [
        ("# Twiggy Genie — Phases 0–9 (deployment in progress)", "# Twiggy Genie — Phases 0–9 (public demo)"),
        ("## Next phases", "## Implementation status"),
        ("Phase 8 evaluation is measured; Phase 9 provides a deployment configuration. Public deployment verification is pending.",
         "Phase 8 evaluation is measured; Phase 9 public deployment and its actual evaluation results are documented below."),
        ("Public deployment verification remains pending.", "Public deployment verification and its measured results are documented below."),
        ("Public URL and remote verification results are pending.", "Public URL and remote verification results appear below."),
        ("Provider reliability and public HTTPS deployment verification remain pending.",
         "Provider reliability remains a measured limitation; public deployment evidence appears below."),
    ])
    marked(p, text, note_text)
    p = ROOT / "ARCHITECTURE.md"
    text = readme_replace(p, [("## Implemented through Phase 8", "## Implemented through Phase 9")])
    marked(p, text, f"""## Phase 9 — Verified deployment topology

```mermaid
flowchart LR
    U[Browser / evaluator] -->|HTTPS| R[Render Docker: FastAPI + built React]
    M[External MCP Inspector] -->|HTTPS / bearer| R
    R -->|TLS PostgreSQL| N[(Dedicated Neon PostgreSQL)]
    R -->|tool planning only| G[Groq API]
    R --> F[Deterministic fallback]
```

Render serves frontend assets and REST/SSE/MCP on one origin. Its container runs one Uvicorn worker as a non-root user and initializes the committed migration chain and original dataset before serving. Neon persists state outside the container; cloud credentials and the stable Fernet key remain secret. Local development and the isolated Docker test deployment are separate databases. Public test-account identity was cross-checked in the intended Neon database without publishing its ID. Inspector used Streamable HTTP with an opaque scoped-by-user bearer, not OAuth discovery. The system is a demonstration; limitations and measured fallback are listed in [SUBMISSION.md](SUBMISSION.md).""")
    p = ROOT / "deploy/README.md"
    text = readme_replace(p, [("No live service has been created by this patch.",
                               "A public demo has been verified; see the final deployment evidence below."),
                              ("Generate a stable key: `python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'`.",
                               "Reuse the stable existing cloud Fernet key in the ignored .env.phase9-cloud; generate a new one only for a genuinely new deployment.")])
    marked(p, text, f"""## Final public deployment evidence

{base} — deployed commit `{release['release_commit']}`. Use [the final automation runbook](phase9_final_README.md) and actual [evaluation results](../evals/deployed_results.md). The Render configuration is root render.yaml, Docker, Singapore, /api/health with a dedicated Neon database. Do not share environment values. If a free service wakes slowly, wait for verified health; never automatically retry mutations. The local Inspector CLI exercised the actual HTTPS endpoint; no valid confirm token was used by Inspector itself.""")
    p = ROOT / "evals/README.md"
    marked(p, p.read_text().replace("No live results are bundled with this patch.", "Actual deployed measurements are linked below."), """## Deployed evaluation

The same Phase 8 scorer and catalogue were reused against the public deployment for 40 intents, with explicit simulated confirmation. See [measured remote results](deployed_results.md) and [sanitized summary](deployed_summary.json). The automation resumes completed cases without recreating their accounts; private full replies and progress stay under Git metadata. The summarized report uses the original scorer's metrics and failure codes only.""")
    (ROOT / "evals/deployed_results.md").write_text(report_md(release, ev))
    atomic_json(ROOT / "evals/deployed_summary.json",
                {"base_url": base, "release_commit": release["release_commit"], "evaluated_at": ev["completed_at"],
                 "review_required": ev["review_required"], **ev["report"]}, private=False)
    (ROOT / "SUBMISSION.md").write_text(f"""# Twiggy Genie — Final submission

## Public demonstration

**Status:** {status}. All orders are simulated.
- Frontend: {base}
- API documentation: {base}/docs
- Health: {base}/api/health
- MCP: {base}/mcp (Streamable HTTP, fixed bearer)
- Source: https://github.com/JyothikaLal/twiggy-genie
- Runtime tested commit: `{release['release_commit']}`
- Verification date (UTC): {ev['completed_at']}

## What the system implements

Authenticated user profiles, six-city catalogue, constrained restaurant discovery and menus, cart management, confirmation and separate large-spend approval, simulated order lifecycle, typed eight-tool MCP server, Groq tool planner with deterministic fallback, authenticated SSE and React/Vite chat workspace. The supplied catalogue and 40 evaluation intents have not been changed for the benchmark.

## Demonstration walkthrough

1. Open the public app and choose a fresh demo account.
2. Ask: **order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian**.
3. Inspect the tool trace and verified cart preview; no order should exist before human approval. Explicitly confirm only a simulated order.
4. In a separate fresh chat/cart, ask for D2114, then make it two; inspect the updated total. Request eight portions only on a suitable test profile, observe the separate spending approval, then decline the final order if appropriate.
5. For MCP, use a fresh synthetic evaluation bearer created via POST /api/eval/token (diet=veg, allergens=[peanut], city=Bengaluru, budget=500). Connect an external fixed-bearer Streamable HTTP client to the /mcp endpoint. Never put tokens in screenshots or source. Test discovery, search, cart preview and invalid confirmation; never place a real order.
6. Inspect [the detailed evaluation](evals/deployed_results.md).

## Verification checklist and measured results

| Phase | Evidence |
|---|---|
| 9.3 local | 115 backend tests, 68 subtests, 6 frontend tests, seven browser scenarios (previous user-run results) |
| 9.4 Docker | Non-root, healthy and isolated database; {local['orders_before']} order IDs before and {local['orders_after']} after recreation |
| 9.5 GitHub | Deployment checkpoint pushed |
| 9.6 Neon | TLS, 13 tables, migration {REV}; 120 restaurants, 3,000 dishes at initialization |
| 9.7 Render | Dashboard commit/logs operator confirmed; health independently verified |
| 9.8 Public | HTTPS, frontend/assets, OpenAPI, auth, private-path checks, exact fresh account in intended Neon, isolated cart, SSE and browser smoke |
| 9.9 MCP | Official SDK and Inspector CLI {INSPECTOR_VERSION}, 8 tools, schemas, invalid confirmation denied |
| 9.10 Deployed | {s['successes']}/{s['cases']} ({s['task_success_pct']}%); {s['constraint_violations']} detected violations; {s['execution_errors']} execution errors |
| 9.11 Documentation | Generated from verification records; raw credentials and transcripts excluded |

Actual modes: {fmt(s['modes'])}. Models: {fmt(s['models'])}. Provider-failed turns: {s['provider_failed_turns']}. Average case latency: {fmt(s['average_latency_ms'])} ms; estimated model cost USD: {fmt(s['total_cost_usd'])}. Cost excludes hosting and database. Detected zero violations, when observed, is not a general safety proof.

## Known limitations / review

- Free demo hosting can sleep and provider quotas may trigger rules fallback; no production SLA.
- Catalogue meal matching is incomplete for some requests. The existing test scorer checks specific structured requirements but not all relevance or adversarial inputs. No benchmark data was altered.
- No payment, real purchase, live restaurant fulfillment or production abuse controls. Use synthetic profiles only.
- MCP uses fixed bearer authorization (not full MCP OAuth discovery). Public evaluation token issuance is intentionally exposed for demonstration; rate limits, retention/privacy controls and operational hardening are future production work.
- Evaluation finding status: {"Review required — do not claim deployment readiness." if ev['review_required'] else "No detected constraint violations or execution errors in this run; task and provider limitations remain."}
- Never commit or publish Neon/Groq credentials, Fernet keys, raw session/confirmation IDs or user data.

## Reproducibility

See [README](README.md), [architecture](ARCHITECTURE.md), [deployment](deploy/README.md) and [automation runbook](deploy/phase9_final_README.md). Runtime code is unchanged from the tested commit; final documentation may be a later Git commit.
""")


def secret_scan(staged_patch):
    values = render_values()
    for name in ("DATABASE_URL", "GENIE_STATE_KEY", "GROQ_API_KEY"):
        require(values[name] not in staged_patch, "Private cloud credential found in staged changes.")
    additions = "\n".join(l[1:] for l in staged_patch.splitlines() if l.startswith("+") and not l.startswith("+++"))
    require(not re.search(r"gsk_[A-Za-z0-9]{20,}", additions), "Possible Groq credential found.")
    require(not re.search(r"postgres(?:ql)?(?:\+psycopg)?://[^\s/@]+:[^\s/@]+@[^\s/]*\.neon\.tech", additions),
            "Possible Neon password found.")


def archive_final():
    folder = Path.home() / "Downloads"
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / "twiggy-genie-phase9-final.zip"
    if out.exists():
        out = out.with_name(f"twiggy-genie-phase9-final-{time.time_ns()}.zip")
    git("archive", "--format=zip", "--prefix=twiggy-genie/", "--output=" + str(out), "HEAD")
    values = render_values()
    secrets = [values[k].encode() for k in ("DATABASE_URL", "GENIE_STATE_KEY", "GROQ_API_KEY")]
    with ZipFile(out) as z:
        require(z.testzip() is None, "Archive integrity check failed.")
        for name in z.namelist():
            require(not any(p == ".env" or (p.startswith(".env.") and p != ".env.example") or
                        p in {".git", ".venv", "node_modules"} for p in Path(name).parts),
                    "Private/build path in archive; do not share.")
            require(not (name.startswith("twiggy-genie/evals/") and name.endswith(".json")
                         and name != "twiggy-genie/evals/deployed_summary.json"),
                    "Unexpected raw evaluation JSON in archive; do not share.")
            if not name.endswith("/"):
                content = z.read(name)
                require(not any(secret in content for secret in secrets),
                        "Actual private credential detected in archive; do not share.")
        required = {"twiggy-genie/" + n for n in DOCS | BUNDLE}
        require(required <= set(z.namelist()), "Final archive is missing generated documentation.")
    print("Final committed repository ZIP:", out)
    return out


def finalize(args, fp):
    note("9.11 — Evidence-based documentation and final GitHub checkpoint")
    release = release_record(fp)
    local, neon = check_previous()
    pub, mcp, ev = (verified_stage(n, release) for n in ("public", "inspector", "evaluation"))
    require(pub and mcp and ev, "Complete all public, Inspector and deployed evaluation stages first.")
    require(ev["report"]["summary"]["cases"] == 40, "Incomplete benchmark.")
    with http_client(release["base_url"]) as c:
        health(c)
    if ev["review_required"]:
        print("Evaluation detected safety/execution findings. Documentation will explicitly mark REVIEW REQUIRED.")
        confirm("Generate and publish the measured findings as a report, NOT as a ready-deployment claim?")
    check_repository(fetch=True, allow_ahead=True)
    write_docs(release, pub, mcp, ev, local, neon)
    git("diff", "--check")
    # Stage a fixed list only. Refuse unrelated staged files.
    git("add", "--", *sorted(DOCS | BUNDLE))
    staged = set(git("diff", "--cached", "--name-only", capture=True).splitlines())
    require(staged <= DOCS | BUNDLE, "Unexpected staged file; do not commit.")
    git("diff", "--cached", "--check")
    patch = git("diff", "--cached", "--no-ext-diff", capture=True)
    secret_scan(patch)
    git("diff", "--cached", "--stat")
    git("status", "--short")
    if patch:
        if input("Show full staged diff for your review? [y/N] ").strip().casefold() in {"y", "yes"}:
            git("--no-pager", "diff", "--cached")
        confirm("Commit the reviewed final documentation and automation bundle?")
        git("commit", "-m", "docs: record Phase 9 public deployment and measured evaluation")
    confirm("Push the final reviewed files to GitHub main?")
    git("push", "origin", "main")
    git("fetch", "origin")
    head = git("rev-parse", "HEAD", capture=True)
    require(head == git("rev-parse", "origin/main", capture=True), "Final commit not synchronized.")
    require(not git("status", "--porcelain", capture=True), "Working tree is not clean.")
    require(source_fingerprint() == fp, "Runtime files changed after verification.")
    archive = archive_final()
    stage_write("final", release, final_commit=head, archive=archive.name, review_required=ev["review_required"])
    print("Phase 9.11 documentation and GitHub checkpoint: COMPLETE")
    print("Final evaluation readiness:", "REVIEW REQUIRED" if ev["review_required"] else "VERIFIED DEMO (known limitations remain)")
    print("Final GitHub commit:", head)
    print("Share only the final repository archive and sanitized terminal summary. Keep private env files and state local.")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--stage", choices=("all", "prepare", "deploy", "public", "inspector", "evaluate", "finalize", "status"), default="all")
    p.add_argument("--base-url", help="Actual public Render HTTPS origin (deploy stage).")
    p.add_argument("--wait-seconds", type=int, default=720)
    p.add_argument("--chromium", help="Optional installed Chromium path for browser smoke.")
    p.add_argument("--inspector-runtime", choices=("auto", "native", "docker"), default="auto")
    p.add_argument("--case-pause", type=float, default=1.0, help="Sequential delay between evaluation cases, seconds.")
    p.add_argument("--repeat", action="store_true", help="Repeat selected verification/evaluation (new synthetic accounts).")
    p.add_argument("--redeploy", action="store_true", help="Explicitly verify a new Render deployment; preserve old evidence and invalidate later stages.")
    args = p.parse_args()
    try:
        os.chdir(ROOT)
        require(args.wait_seconds >= 30 and args.case_pause >= 0.5, "Use wait >= 30 seconds and case pause >= 0.5 seconds.")
        require(not args.redeploy or args.stage == "deploy", "Use --redeploy only with --stage deploy.")
        require(not args.repeat or args.stage in {"public", "inspector", "evaluate"}, "Use --repeat only on one selected verification stage.")
        fp = check_repository(fetch=False)
        check_previous()
        if args.stage == "status":
            for name in ("deployment", "public", "inspector", "evaluation", "final"):
                record = get_state(name)
                print(name + ":", "recorded " + record["completed_at"] if record else "pending")
            prog = get_state("evaluation-progress")
            if prog:
                print("Private evaluation progress:", len(prog["rows"]), "/ 40")
            return 0
        if args.stage == "prepare":
            prepare_render_file()
            return 0
        for name, handler in (("deploy", deploy), ("public", public), ("inspector", inspector),
                              ("evaluate", evaluate), ("finalize", finalize)):
            if args.stage in ("all", name):
                handler(args, fp)
        return 0
    except Stop as exc:
        print("STOP:", exc, file=sys.stderr)
    except subprocess.CalledProcessError as exc:
        print("STOP: a command failed (exit", exc.returncode, "). Review output locally and resume its stage.", file=sys.stderr)
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. Existing data and completed verification records preserved.", file=sys.stderr)
    except Exception as exc:
        # No raw exceptions, response bodies, headers, URLs or tokens are printed.
        print("STOP:", type(exc).__name__, "- inspect the failed stage locally; do not share secrets.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
