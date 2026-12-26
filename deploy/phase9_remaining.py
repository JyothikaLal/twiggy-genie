#!/usr/bin/env python3
"""Resume Twiggy Genie Phase 9.4–9.6. Run using the project's virtualenv."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
from getpass import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from urllib.request import urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
COMPOSE = ["docker", "compose", "-p", "twiggy-phase9", "-f", "compose.phase9.yaml"]
BASE = "http://127.0.0.1:8001"
REVISION = "285efdf90cf9"
VERIFIED_IMAGE_PREFIX = "sha256:938404217cdc60553da10418f625c1e20c76be1b1eee9d2394"
HEALTH = {"status": "ok", "restaurants": 120, "dishes": 3000, "open_restaurants": 111}
CLOUD = ROOT / ".env.phase9-cloud"
MANIFEST = ROOT / "deploy/phase9_remaining_manifest.json"
FILES = [
    "Dockerfile", "compose.phase9.yaml", "app/agent/engine.py", "tests/test_genie.py",
    "render.yaml", "README.md", "deploy/README.md", "deploy/phase9_remaining.py",
    "deploy/phase9_remaining_manifest.json", "deploy/phase9_remaining_README.md",
]
TABLES = {"alembic_version", "api_tokens", "cart_items", "carts", "chat_messages",
          "chat_sessions", "dishes", "order_confirmations", "order_items", "orders",
          "restaurants", "tool_call_logs", "users"}


class Stop(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise Stop(message)


def call(*args, capture=False, env=None):
    command = list(map(str, args))
    result = subprocess.run(command, cwd=ROOT, env=env, check=True,
                            stdout=subprocess.PIPE if capture else None,
                            text=True)
    return result.stdout.strip() if capture else None


def git(*args, capture=False):
    return call("git", *args, capture=capture)


def compose(*args, capture=False):
    return call(*COMPOSE, *args, capture=capture)


def note(message):
    print("\n== " + message + " ==", flush=True)


def yes(message):
    return input(message + " [y/N] ").strip().lower() in ("y", "yes")


def record_path(name):
    return (ROOT / git("rev-parse", "--git-path", "phase9-" + name + ".json", capture=True)).resolve()


def write_record(name, value):
    path = record_path(name)
    path.write_text(json.dumps(value, indent=2) + "\n")
    print("Verification record:", path)


def read_record(name):
    p = record_path(name)
    require(p.is_file(), f"Missing {name} verification record; run its stage first.")
    return json.loads(p.read_text())


def secure_git():
    require(git("branch", "--show-current", capture=True) == "main",
            "Switch to your intended main branch before running this bundle.")
    for name in (".env", ".env.phase9-cloud"):
        require(not git("ls-files", "--", name, capture=True), f"{name} is tracked; stop.")
        try:
            git("check-ignore", "--", name, capture=True)
        except subprocess.CalledProcessError:
            raise Stop(f"{name} is not ignored; do not continue.")
    tracked = git("ls-files", "-z", capture=True).split("\0")
    for name in filter(None, tracked):
        parts = Path(name).parts
        require(not any(p == ".env" or (p.startswith(".env.") and p != ".env.example")
                        for p in parts), "A tracked private environment file was found.")
        require(not any(p in (".venv", "node_modules") for p in parts),
                "A tracked build/virtual environment was found.")


def relevant_files():
    names = {"Dockerfile", ".dockerignore", "requirements.txt", "alembic.ini",
             "compose.phase9.yaml", "deploy/start.sh", "tests/test_genie.py"}
    for directory in ("app", "alembic", "data", "scripts", "frontend"):
        for path in (ROOT / directory).rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(ROOT)
            if any(p in ("__pycache__", "node_modules", "dist", ".pytest_cache", ".git")
                   for p in rel.parts) or path.suffix in (".pyc", ".pyo"):
                continue
            names.add(rel.as_posix())
    result = {}
    for name in sorted(names):
        path = ROOT / name
        require(path.is_file() and not path.is_symlink(), f"Missing or linked source: {name}")
        result[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def fingerprint():
    return hashlib.sha256(json.dumps(relevant_files(), sort_keys=True).encode()).hexdigest()


def verify_reuse():
    expected = json.loads(MANIFEST.read_text())["source_hashes"]
    current = relevant_files()
    # Compose was entered through the terminal; check its effective runtime values separately.
    current.pop("compose.phase9.yaml", None)
    changed = sorted(k for k in expected.keys() | current.keys() if expected.get(k) != current.get(k))
    require(not changed, "Source differs from the verified snapshot: " + ", ".join(changed)
            + ". Run without --reuse-smoke-results to rebuild and retest.")
    image = call("docker", "image", "inspect", "twiggy-genie:phase9",
                 "--format", "{{.Id}}", capture=True)
    require(image.startswith(VERIFIED_IMAGE_PREFIX), "Image differs from the verified smoke-test image. "
            "Run without --reuse-smoke-results to rebuild and retest.")
    return image


def web_id():
    cid = compose("ps", "-q", "web", capture=True)
    require(bool(cid) and "\n" not in cid, "Expected exactly one running web container.")
    return cid


def check_health():
    with urlopen(BASE + "/api/health", timeout=10) as reply:
        health = json.load(reply)
    require(all(health.get(k) == v for k, v in HEALTH.items()), "Unexpected /api/health result.")
    with urlopen(BASE + "/", timeout=15) as reply:
        require(reply.status == 200 and "text/html" in reply.headers.get("Content-Type", ""),
                "Frontend did not return HTML with status 200.")
    print("Health:", json.dumps(health), "| frontend: HTTP 200")


def check_container():
    compose("exec", "-T", "web", "sh", "-c",
            'test "$(id -u)" -ne 0 && test -f frontend/dist/index.html && echo "Non-root and frontend: PASS"')
    compose("exec", "-T", "web", "python", "-c",
            "from app.config import DATABASE_URL; from sqlalchemy.engine import make_url; "
            "u=make_url(DATABASE_URL); assert (u.host,u.port,u.database)==('db',5432,'twiggy_phase9'); "
            "print('Isolated database: PASS')")
    current = compose("exec", "-T", "web", "alembic", "current", capture=True)
    require(REVISION in current, "Unexpected migration revision.")
    print(current)
    compose("exec", "-T", "web", "alembic", "check")


def order_ids():
    # This runs only in the explicitly isolated Compose database.
    rows = compose("exec", "-T", "db", "psql", "-X", "-v", "ON_ERROR_STOP=1",
                   "-U", "twiggy_phase9", "-d", "twiggy_phase9", "-Atc",
                   "SELECT id FROM orders ORDER BY id;", capture=True)
    return rows.splitlines() if rows else []


def local(args):
    note("9.4 — Docker deployment verification")
    secure_git()
    require((ROOT / ".env").is_file(), "Missing existing .env.")
    dockerfile = (ROOT / "Dockerfile").read_text()
    require("npm ci --ignore-scripts --include=optional --include=dev" in dockerfile
            and "RUN chmod -R a+rX,go-w /srv/twiggy" in dockerfile
            and "USER twiggy" in dockerfile, "Expected Dockerfile fixes missing.")
    compose("config", "--quiet")
    if args.reuse_smoke_results:
        expected_image = verify_reuse()
    else:
        compose("build", "web")
    compose("up", "-d", "--no-build", "--wait", "--wait-timeout", "240")
    cid = web_id()
    image = call("docker", "inspect", "--format", "{{.Image}}", cid, capture=True)
    if args.reuse_smoke_results:
        require(image == expected_image, "Running image differs from smoke evidence.")
    check_container()
    check_health()
    if args.reuse_smoke_results:
        print("Reusing the three successful smoke tests from your supplied terminal output "
              "(recorded image ID prefix and source files matched).")
        smoke = "passed in supplied terminal output; image ID prefix/source matched"
    else:
        compose("exec", "-T", "web", "python", "-m", "scripts.groq_check")
        for module, flags in (("mcp_smoke", ["--place-test-order"]),
                              ("genie_smoke", ["--place-test-order"]), ("web_smoke", [])):
            call(sys.executable, "-m", "scripts." + module, "--base-url", BASE, *flags)
        smoke = "all three scripts passed during this run"
    # Capture only sanitized classifications before removing the old container.
    logs = compose("logs", "--no-color", "web", capture=True)
    errors = dict(sorted(Counter(re.findall(
        r"Genie provider failure: type=[A-Za-z_][A-Za-z_0-9]* status=(?:[1-5][0-9][0-9]|None)\b",
        logs)).items()))
    print("Provider exceptions recorded in current container:", json.dumps(errors))
    before = order_ids()
    require(before, "No simulated orders to verify. Run without --reuse-smoke-results.")
    print("Orders before recreation:", len(before))
    compose("down")  # Deliberately no --volumes / -v.
    compose("up", "-d", "--no-build", "--wait", "--wait-timeout", "240")
    check_health()
    check_container()
    after = order_ids()
    require(before == after, "Order IDs changed during container recreation.")
    print("Orders after recreation:", len(after), "| database persistence: PASS")
    cid = web_id()
    require(call("docker", "inspect", "--format", "{{.Image}}", cid, capture=True) == image,
            "Image changed during recreation.")
    stats = call("docker", "stats", "--no-stream", "--format",
                 "{{.Name}} | {{.MemUsage}} | {{.CPUPerc}}", cid, capture=True)
    print("Resource snapshot:", stats)
    compose("ps")
    write_record("local", {
        "completed_at": datetime.now(timezone.utc).isoformat(), "source_fingerprint": fingerprint(),
        "image_id": image, "health": HEALTH, "smoke": smoke, "orders_before": len(before),
        "orders_after": len(after), "persistence": "PASS", "provider_errors": errors,
        "resource_snapshot": stats,
    })
    if not args.keep_running:
        compose("stop")
    print("Phase 9.4: PASS")


def append_once(path, marker, section):
    text = path.read_text()
    if marker not in text:
        path.write_text(text.rstrip() + "\n\n" + section.strip() + "\n")


def checkpoint(args):
    note("9.5 — GitHub checkpoint")
    secure_git()
    evidence = read_record("local")
    require(evidence["source_fingerprint"] == fingerprint(), "Source changed after local checks; run local stage again.")
    require(evidence["persistence"] == "PASS", "Local persistence verification not passed.")
    # Stop before altering/staging unexpected work.
    staged = set(git("diff", "--cached", "--name-only", capture=True).splitlines())
    changed = set(git("diff", "--name-only", capture=True).splitlines())
    untracked = set(git("ls-files", "--others", "--exclude-standard", capture=True).splitlines())
    unexpected = (staged | changed | untracked) - set(FILES)
    require(not unexpected, "Unexpected changed/untracked files: " + ", ".join(sorted(unexpected))
            + ". Preserve or review them before the checkpoint.")
    origin = git("remote", "get-url", "origin", capture=True)
    # Do not display an embedded remote credential.
    require("github.com" in origin.lower() and "jyothikalal/twiggy-genie" in origin.lower(),
            "Unexpected origin; verify your GitHub remote manually.")
    git("fetch", "origin")
    git("merge-base", "--is-ancestor", "origin/main", "HEAD")
    render = ROOT / "render.yaml"
    yaml = render.read_text()
    if "    region: singapore\n" not in yaml:
        require(not re.search(r"(?m)^\s+region:", yaml), "An unexpected Render region is already configured.")
        require(yaml.count("    plan: free\n") == 1, "Unexpected render.yaml structure.")
        render.write_text(yaml.replace("    plan: free\n", "    plan: free\n    region: singapore\n", 1))
    readme = ROOT / "README.md"
    s = readme.read_text().replace("# Twiggy Genie — Phases 0–8",
                                    "# Twiggy Genie — Phases 0–9 (deployment in progress)", 1)
    s = s.replace("Formal natural-language evaluations and public deployment are upcoming phases.",
                  "Formal natural-language evaluations are implemented and measured. Public deployment verification remains pending.", 1)
    s = s.replace("(the previous default is llama-3.3-70b-versatile).",
                  "(the current default is openai/gpt-oss-120b).", 1)
    readme.write_text(s)
    append_once(readme, "### Phase 9 — Local verification", f"""
### Phase 9 — Local verification

Local user-reported regression: 115 backend tests and 68 subtests passed,
6 frontend tests passed, seven browser scenarios passed. The isolated Docker
deployment verifies non-root execution, Alembic head, health (120 restaurants,
3,000 dishes, 111 open), MCP/Genie/browser smokes, and database persistence.
Persistence: {evidence['orders_before']} simulated orders before and {evidence['orders_after']} after
container recreation; exact order IDs matched. Smoke evidence: {evidence['smoke']}.
Image: `{evidence['image_id']}`.

Docker fixes retain optional native esbuild dependencies, explicitly verify
esbuild execution, and normalize read/traverse permissions for the non-root
runtime. Sanitized provider exception class/status logging aids diagnosis.

| Metric (full hybrid) | Phase 8 | Phase 9 |
|---|---:|---:|
| Cases | 40 | 40 |
| Successes | 35 | 35 |
| Task success | 87.5% | 87.5% |
| Detected constraint violations | 0 | 0 |
| Execution errors | 0 | 0 |
| Average tool calls | 4.08 | 4.05 |
| Average latency (ms) | 460.80 | 456.15 |
| Prompt tokens | 9174 | 5553 |
| Completion tokens | 903 | 527 |
| Provider-failed turns | 27 | 28 |
| Total estimated cost | Unknown | Unknown |

The hybrid result is not a pure LLM benchmark. The same five intents failed.
Provider reliability and public HTTPS deployment verification remain pending.
Use test profiles only; public demo abuse prevention is not production-grade.
""")
    append_once(ROOT / "deploy/README.md", "## Production-style local Docker verification", """
## Production-style local Docker verification

Use a configured local .env from the project root:

```sh
docker compose -p twiggy-phase9 -f compose.phase9.yaml build web
docker compose -p twiggy-phase9 -f compose.phase9.yaml up -d --no-build --wait
```

Open http://127.0.0.1:8001. The separate Compose database and named volume
preserve the original development database. Run MCP, Genie and browser
smokes against port 8001. Recreate containers without -v to verify persistence.
The Docker build verifies esbuild explicitly and makes packaged runtime files
readable to the non-root twiggy user.

The planned cloud region is Singapore for Render and Neon. Use dedicated
cloud database credentials and a stable, distinct cloud Fernet key.
See deploy/phase9_remaining_README.md for the automated verification runbook.
""")
    git("diff", "--check")
    git("add", "--", *FILES)
    git("diff", "--cached", "--check")
    secure_git()
    patch = git("diff", "--cached", "--no-ext-diff", capture=True)
    # Lightweight check of new content, not a comprehensive secret scanner.
    added = "\n".join(line[1:] for line in patch.splitlines()
                      if line.startswith("+") and not line.startswith("+++"))
    require(not re.search(r"gsk_[A-Za-z0-9]{20,}", added), "Possible Groq credential in staged changes.")
    require(not re.search(r"postgres(?:ql)?(?:\+psycopg)?://[^\s/@]+:[^\s/@]+@[^\s/]*\.neon\.tech", added),
            "Possible Neon credential in staged changes.")
    git("diff", "--cached", "--stat")
    git("status", "--short")
    if patch:
        if yes("Show full staged diff for local review?"):
            git("--no-pager", "diff", "--cached")
        require(yes("Commit the reviewed Phase 9 changes?"), "Commit declined; files remain staged for review.")
        git("commit", "-m", "feat: verify Phase 9 Docker deployment and prepare cloud configuration")
    require(yes("Push main to your GitHub origin?"), "Push declined; local checkpoint preserved.")
    git("push", "origin", "main")
    git("fetch", "origin")
    require(git("rev-parse", "HEAD", capture=True) == git("rev-parse", "origin/main", capture=True),
            "Local and remote commits differ.")
    require(not git("status", "--porcelain", capture=True), "Working tree is not clean.")
    git("log", "-1", "--oneline")
    print("Phase 9.5: PASS")


def neon_url(raw):
    from sqlalchemy.engine import make_url
    try:
        u = make_url(raw)
    except Exception:
        raise Stop("Invalid PostgreSQL URL; copy the connection string only, not a psql command.") from None
    require("\n" not in raw and "\r" not in raw and u.drivername in
            ("postgres", "postgresql", "postgresql+psycopg"), "Expected a PostgreSQL URL.")
    require(u.host and u.host.endswith(".neon.tech") and "-pooler" not in u.host,
            "Expected a direct Neon hostname (disable connection pooling).")
    require(u.database in ("neondb", "twiggy_genie") and u.username and u.password,
            "Use the dedicated neondb or twiggy_genie database and owner credentials.")
    require(u.query.get("sslmode") in ("require", "verify-ca", "verify-full"),
            "Preserve the secure SSL mode provided by Neon.")
    return u.set(drivername="postgresql+psycopg")


def cloud_config():
    from cryptography.fernet import Fernet
    from dotenv import dotenv_values
    if not CLOUD.exists():
        print("Create a FREE, dedicated PostgreSQL 16 project in Singapore at https://console.neon.tech/.")
        print("Select Connect, turn pooling OFF, and copy the direct connection URL. Do not paste it into chat.")
        require(yes("Have you created the dedicated Neon database?"), "Create it and resume the neon stage.")
        raw = getpass("Paste direct Neon PostgreSQL URL (hidden): ").strip()
        neon_url(raw)
        key = Fernet.generate_key().decode()
        fd = os.open(CLOUD, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(f"DATABASE_URL={raw}\nGENIE_STATE_KEY={key}\n")
        print("Created .env.phase9-cloud (private); generated stable cloud key.")
    else:
        require(CLOUD.is_file() and not CLOUD.is_symlink(), "Cloud config must be a regular private file.")
        CLOUD.chmod(0o600)
        print("Preserving existing .env.phase9-cloud and Fernet key.")
    values = dotenv_values(CLOUD, interpolate=False)
    require(bool(values.get("DATABASE_URL")) and bool(values.get("GENIE_STATE_KEY")), "Incomplete cloud configuration.")
    neon_url(values["DATABASE_URL"])
    try:
        Fernet(values["GENIE_STATE_KEY"].encode())
    except Exception:
        raise Stop("Invalid cloud Fernet key; inspect your private file.") from None
    return {"DATABASE_URL": values["DATABASE_URL"], "GENIE_STATE_KEY": values["GENIE_STATE_KEY"]}


def cloud_db_state(engine, *, initial):
    from sqlalchemy import inspect, text
    with engine.connect() as conn:
        driver = conn.connection.driver_connection
        params = {
            opt.keyword.decode(): opt.val.decode()
            for opt in driver.pgconn.info
            if opt.keyword in (b"sslmode", b"gssencmode")
            and opt.val is not None
        }

        print("SSL mode:", params.get("sslmode"))
        print("GSS encryption mode:", params.get("gssencmode"))

        require(
            params.get("sslmode") in ("require", "verify-ca", "verify-full")
            and params.get("gssencmode") == "disable",
            "Client connection does not enforce TLS."
        )

        ssl_in_use = getattr(driver.pgconn, "ssl_in_use", None)

        if ssl_in_use is not None:
            require(bool(ssl_in_use), "Client TLS connection not active.")

        db = conn.scalar(text("SELECT current_database()"))
        print("Client-side TLS verification: PASS")
        tables = set(inspect(conn).get_table_names(schema="public"))
        print("Neon database:", db, "| TLS: active | PostgreSQL:", conn.scalar(text("SHOW server_version")))
        if initial and not tables:
            print("Dedicated cloud database is empty.")
            return
        require(tables == TABLES, "Unexpected cloud database schema; refusing to modify it.")
        revision = conn.scalar(text("SELECT version_num FROM alembic_version"))
        require(revision == REVISION, "Unexpected cloud migration revision.")
        counts = {name: conn.scalar(text(f"SELECT count(*) FROM {name}"))
                  for name in ("restaurants", "dishes", "users", "orders")}
        counts["open_restaurants"] = conn.scalar(text("SELECT count(*) FROM restaurants WHERE is_open IS TRUE"))
        require(counts["users"] == counts["orders"] == 0, "Cloud database already contains users/orders; refusing to modify.")
        if not initial:
            require(counts == {"restaurants": 120, "dishes": 3000, "users": 0, "orders": 0, "open_restaurants": 111},
                    "Unexpected cloud catalogue counts.")
            diets = dict(conn.execute(text("SELECT veg_type, count(*) FROM dishes GROUP BY veg_type")).all())
            require(diets == {"veg": 2032, "nonveg": 775, "egg": 193}, "Unexpected diet counts.")
            print("Revision:", revision, "| tables:", len(tables))
            print("Counts:", json.dumps(counts), "| diets:", json.dumps(diets))
            return {"revision": revision, "tables": len(tables), "counts": counts, "diets": diets, "tls": True}


def neon(args):
    note("9.6 — Neon cloud database")
    secure_git()
    require(read_record("local")["source_fingerprint"] == fingerprint(), "Source changed since local verification.")
    require(not git("status", "--porcelain", capture=True), "Working tree must be clean after GitHub checkpoint.")
    git("fetch", "origin")
    require(git("rev-parse", "HEAD", capture=True) == git("rev-parse", "origin/main", capture=True),
            "Push your deployment-ready checkpoint first.")
    from sqlalchemy import create_engine
    # Explicitly verify the normal application config still points to development.
    from app.config import DATABASE_URL
    from sqlalchemy.engine import make_url
    u = make_url(DATABASE_URL)
    require((u.host, u.port, u.database) == ("127.0.0.1", 5433, "twiggy"),
            "Normal development DATABASE_URL is not the expected local database.")
    cloud = cloud_config()
    engine = create_engine(neon_url(cloud["DATABASE_URL"]), pool_pre_ping=True,
                           connect_args={"connect_timeout": 20, "gssencmode": "disable"})
    try:
        cloud_db_state(engine, initial=True)
        engine.dispose()
        env = {**os.environ, **cloud, "GENIE_MODE": "rules", "GROQ_API_KEY": ""}
        for command in (("app.dataset",), ("alembic", "upgrade", "head"),
                        ("alembic", "check"), ("app.seed_data",), ("alembic", "current")):
            call(sys.executable, "-m", *command, env=env)
        evidence = cloud_db_state(engine, initial=False)
    finally:
        engine.dispose()
    write_record("neon", evidence)
    print("Local and cloud database isolation: PASS")
    print("Phase 9.6: PASS")
    archive = Path.home() / "Downloads" / "twiggy-genie-phase9.6.zip"
    archive.parent.mkdir(parents=True, exist_ok=True)
    if archive.exists():
        archive = archive.with_name("twiggy-genie-phase9.6-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".zip")
    git("archive", "--format=zip", "--prefix=twiggy-genie/", "--output=" + str(archive), "HEAD")
    with ZipFile(archive) as z:
        require(z.testzip() is None, "Archive integrity failure.")
        for name in z.namelist():
            require(not any(p == ".env" or (p.startswith(".env.") and p != ".env.example")
                            for p in Path(name).parts), "Private environment in archive; do not upload.")
    print("Updated repository ZIP:", archive)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--stage", choices=("all", "local", "checkpoint", "neon"), default="all")
    p.add_argument("--reuse-smoke-results", action="store_true",
                   help="Use supplied smoke results only if source snapshot and recorded Docker image ID prefix match.")
    p.add_argument("--keep-running", action="store_true", help="Keep isolated test Docker services running.")
    args = p.parse_args()
    try:
        require((ROOT / "compose.phase9.yaml").is_file(), "Run this bundle in the existing Twiggy Genie repository.")
        if args.stage in ("all", "local"):
            local(args)
        if args.stage in ("all", "checkpoint"):
            checkpoint(args)
        if args.stage in ("all", "neon"):
            neon(args)
    except (Stop, subprocess.CalledProcessError) as exc:
        if isinstance(exc, Stop):
            print("STOP:", exc, file=sys.stderr)
        else:
            print("STOP: a command failed (exit", exc.returncode, "). Review its output and resume the stage.", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nStopped by user; existing data and secrets preserved.", file=sys.stderr)
        return 1
    except Exception as exc:
        # Avoid logging a raw database/provider exception or embedding a connection string.
        print("STOP:", type(exc).__name__, "- review the failed stage. Do not share secrets.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
