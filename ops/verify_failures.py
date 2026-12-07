"""Exercise real local dependency outages, always restarting affected services."""
import os
import shutil
import subprocess
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

COMPOSE = ["docker", "compose", "-p", "anspruchradar-test", "-f", "compose.yaml",
           "-f", "compose.test.yaml"]
ORIGIN = os.environ.get("E2E_BASE_URL", "http://localhost:18080")


def status(path):
    try:
        with urlopen(ORIGIN + path, timeout=6) as response:
            return response.status
    except HTTPError as error:
        return error.code
    except (URLError, TimeoutError):
        return 0


def wait_ready():
    for _ in range(45):
        if status("/health/ready/") == 200:
            return
        time.sleep(1)
    raise RuntimeError("Backend did not recover")


def run(*command, **kwargs):
    subprocess.run(command, check=True, **kwargs)


def capture(phase):
    destination = Path(".local/qa") / phase
    destination.mkdir(parents=True, exist_ok=True)
    for path in Path("frontend/test-results").rglob("*.png"):
        shutil.copyfile(path, destination / f"{path.parent.name}-{path.name}")


if __name__ == "__main__":
    wait_ready()
    try:
        run(*COMPOSE, "stop", "db")
        assert status("/health/live/") == 200, "Liveness must not query the DB"
        assert status("/health/ready/") == 503, "Readiness must reflect the actual DB outage"
        env = {**os.environ, "E2E_BASE_URL": ORIGIN, "E2E_EXPECT_DOWN": "1",
               "ACCOUNT_DEPENDENCY_DOWN": "db"}
        npm = "npm.cmd" if os.name == "nt" else "npm"
        run(npm, "run", "test:e2e", cwd="frontend", env=env)
        capture("database-unavailable")
    finally:
        run(*COMPOSE, "start", "db")
        wait_ready()
    try:
        run(*COMPOSE, "stop", "backend")
        assert status("/health/ready/") in {0, 502, 503, 504}
        run(npm, "run", "test:e2e", cwd="frontend",
            env={**env, "ACCOUNT_DEPENDENCY_DOWN": "backend"})
        capture("backend-unavailable")
    finally:
        run(*COMPOSE, "start", "backend")
        wait_ready()
    recovered_env = {**os.environ, "E2E_BASE_URL": ORIGIN, "E2E_EXPECT_DOWN": "0",
                     "ACCOUNT_DEPENDENCY_DOWN": ""}
    run(npm, "run", "test:e2e", cwd="frontend", env=recovered_env)
    capture("recovered")
    print("Actual PostgreSQL/API outages and recovery verified")
