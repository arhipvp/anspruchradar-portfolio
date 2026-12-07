"""Closed synthetic checks QA, including actual PostgreSQL/Valkey/API outages."""
import os
import shutil
import subprocess
from pathlib import Path

PROJECT = 'anspruchradar-checks-qa'
COMPOSE = ['docker', 'compose', '-p', PROJECT, '-f', 'compose.yaml', '-f', 'compose.test.yaml']
ENV = {**os.environ, 'TEST_APP_PORT': '18082', 'E2E_BASE_URL': 'http://localhost:18082',
       'CATALOGUE_QA': '1', 'CHECKS_QA': '1', 'CHECKS_QA_PROJECT': PROJECT}


def run(*command, **kwargs):
    return subprocess.run(command, check=True, env=ENV, **kwargs)


def browser(phase, down=''):
    npm = 'npm.cmd' if os.name == 'nt' else 'npm'
    command = [npm, 'run', 'test:e2e', '--', '--workers=1']
    if down == 'valkey':
        command.append('checks.spec.ts')
    subprocess.run(command, cwd='frontend', check=True, env={
        **ENV, 'E2E_EXPECT_DOWN': '1' if down in {'db', 'backend'} else '0',
        'CHECKS_DEPENDENCY_DOWN': down,
    })
    destination = Path('.local/qa/checks') / phase
    destination.mkdir(parents=True, exist_ok=True)
    for path in Path('frontend/test-results').rglob('*.png'):
        shutil.copyfile(path, destination / f'{path.parent.name}-{path.name}')


if __name__ == '__main__':
    existing = subprocess.check_output(['docker', 'volume', 'ls', '--filter',
                                        f'label=com.docker.compose.project={PROJECT}', '-q'])
    if existing.strip():
        raise SystemExit(f'Inspect existing {PROJECT} QA data before retrying')
    try:
        run(*COMPOSE, 'up', '-d', '--wait', '--wait-timeout', '360', 'gateway', 'valkey')
        source = "import sys; sys.path.insert(0, '/app/tests')\n"
        source += Path('backend/tests/catalogue_seed.py').read_text(encoding='utf-8') + '\nseed()\n'
        source += Path('backend/tests/checks_seed.py').read_text(encoding='utf-8') + '\nseed_checks()\n'
        run(*COMPOSE, 'exec', '-T', '-e', 'DJANGO_SETTINGS_MODULE=config.settings.test',
            '-e', 'CATALOGUE_QA=isolated-synthetic-only', 'backend', 'uv', 'run', '--no-sync',
            'python', 'manage.py', 'shell', input=source, encoding='utf-8')
        browser('healthy')
        for service in ('db', 'valkey', 'backend'):
            try:
                run(*COMPOSE, 'stop', service)
                browser(service + '-unavailable', down=service)
            finally:
                run(*COMPOSE, 'up', '-d', '--wait', service)
        browser('recovered')
    finally:
        # Fixed disposable project only; never delete the normal local/test volumes.
        run(*COMPOSE, 'down', '--volumes')
