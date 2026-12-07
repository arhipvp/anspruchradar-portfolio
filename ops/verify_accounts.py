"""Combined S02–S05 synthetic browser acceptance and actual dependency failures."""

import os
import shutil
import subprocess
from pathlib import Path

PROJECT = "anspruchradar-accounts-qa"
COMPOSE = ["docker", "compose", "-p", PROJECT, "-f", "compose.yaml", "-f", "compose.test.yaml"]
ENV = {
    **os.environ,
    "TEST_APP_PORT": "18084",
    "E2E_BASE_URL": "http://localhost:18084",
    "CATALOGUE_QA": "1",
    "CHECKS_QA": "1",
    "CHECKS_QA_PROJECT": PROJECT,
    "ACCOUNT_QA": "1",
    "ACCOUNT_SECURITY_QA": "1",
    "DISCOVERY_QA": "1",
    "DISCOVERY_QA_PROJECT": PROJECT,
}


def run(*command, **kwargs):
    return subprocess.run(command, check=True, env=ENV, **kwargs)


def prepare_notification_owner():
    # Synthetic precondition only: never print or persist the session in QA logs.
    if ENV.get("NOTIFICATION_QA") != "1":
        return
    source = """from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client
client = Client()
client.force_login(get_user_model().objects.get(email='radar-b@example.test'))
print(client.cookies[settings.SESSION_COOKIE_NAME].value)
"""
    output = subprocess.check_output(
        [
            *COMPOSE,
            "exec",
            "-T",
            "backend",
            "uv",
            "run",
            "--no-sync",
            "python",
            "manage.py",
            "shell",
        ],
        input=source,
        encoding="utf-8",
        env=ENV,
    )
    ENV["NOTIFICATION_QA_SESSION"] = output.strip().splitlines()[-1]


def browser(phase, down=""):
    if down not in {"", "db", "backend", "valkey", "mailpit", "receiver"}:
        raise ValueError("Unknown disposable dependency scenario")
    # The optional analytics receiver is independent of account/check/intake
    # availability. Its outage must exercise their normal working paths.
    product_down = "" if down == "receiver" else down
    command = ["npm.cmd" if os.name == "nt" else "npm", "run", "test:e2e", "--", "--workers=1"]
    if down == "mailpit":
        command.extend(["accounts.spec.ts"])
        if ENV.get("TRUST_QA"):
            command.append("trust.spec.ts")
    elif down == "valkey":
        command.extend(
            ["checks.spec.ts", "discovery.spec.ts", "accounts.spec.ts", "measurement.spec.ts"]
            + (["notifications.spec.ts"] if ENV.get("NOTIFICATION_QA") else [])
            + (["trust.spec.ts"] if ENV.get("TRUST_QA") else [])
        )
    subprocess.run(
        command,
        cwd="frontend",
        check=True,
        env={
            **ENV,
            "E2E_EXPECT_DOWN": "1" if down in {"db", "backend"} else "0",
            "CHECKS_DEPENDENCY_DOWN": product_down,
            "DISCOVERY_DEPENDENCY_DOWN": product_down,
            "ACCOUNT_DEPENDENCY_DOWN": product_down,
        },
    )
    destination = (
        Path(
            ".local/qa/trust"
            if ENV.get("TRUST_QA")
            else ".local/qa/notifications"
            if ENV.get("NOTIFICATION_QA")
            else ".local/qa/accounts"
        )
        / phase
    )
    destination.mkdir(parents=True, exist_ok=True)
    for path in Path("frontend/test-results").rglob("*.png"):
        shutil.copyfile(path, destination / f"{path.parent.name}-{path.name}")


def verify():
    existing = subprocess.check_output(
        ["docker", "volume", "ls", "--filter", f"label=com.docker.compose.project={PROJECT}", "-q"]
    )
    if existing.strip():
        raise SystemExit(f"Inspect existing {PROJECT} QA data before retrying")
    try:
        run(
            *COMPOSE,
            "up",
            "-d",
            "--wait",
            "--wait-timeout",
            "360",
            "gateway",
            "valkey",
            "mailpit",
            "worker",
            "worker-auth",
            "worker-news",
            "beat",
        )
        source = "import sys; sys.path.insert(0, '/app/tests')\n"
        for filename, call in (
            ("catalogue_seed.py", "seed"),
            ("checks_seed.py", "seed_checks"),
            ("discovery_seed.py", "seed_discovery"),
            ("accounts_seed.py", "seed_accounts"),
        ):
            source += Path("backend/tests", filename).read_text(encoding="utf-8") + f"\n{call}()\n"
        run(
            *COMPOSE,
            "exec",
            "-T",
            "-e",
            "DJANGO_SETTINGS_MODULE=config.settings.test",
            "-e",
            "CATALOGUE_QA=isolated-synthetic-only",
            "-e",
            f"DISCOVERY_QA_PROJECT={PROJECT}",
            "backend",
            "uv",
            "run",
            "--no-sync",
            "python",
            "manage.py",
            "shell",
            input=source,
            encoding="utf-8",
        )
        browser("healthy")
        prepare_notification_owner()
        for service in ("db", "valkey", "backend", "mailpit"):
            try:
                run(*COMPOSE, "stop", service)
                browser(service + "-unavailable", down=service)
            finally:
                run(*COMPOSE, "up", "-d", "--wait", service)
        if ENV.get("MEASUREMENT_QA_ENV_FILE"):
            try:
                run(*COMPOSE, "stop", "analytics-forward")
                browser("receiver-unavailable", down="receiver")
            finally:
                run(*COMPOSE, "up", "-d", "--wait", "analytics-forward")
        browser("recovered")
    except Exception:
        # Keep bounded startup/failure diagnostics before removing this QA project.
        subprocess.run(
            [*COMPOSE, "logs", "--no-color", "--tail", "100", "backend", "db", "frontend"],
            env=ENV,
            check=False,
        )
        raise
    finally:
        # Only this fixed disposable project and its own volume are removed.
        run(*COMPOSE, "down", "--volumes")


if __name__ == "__main__":
    verify()
