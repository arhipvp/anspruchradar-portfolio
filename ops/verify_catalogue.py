"""Disposable, synthetic catalogue browser QA. Never seeds the normal local/test database."""
import os
import shutil
import subprocess
from pathlib import Path

PROJECT = 'anspruchradar-catalogue-qa'
COMPOSE = ['docker', 'compose', '-p', PROJECT, '-f', 'compose.yaml', '-f', 'compose.test.yaml']
ENV = {**os.environ, 'TEST_APP_PORT': '18081', 'E2E_BASE_URL': 'http://localhost:18081',
       'CATALOGUE_QA': '1', 'E2E_EXPECT_DOWN': '0'}


def run(*args, **kwargs):
    return subprocess.run(args, check=True, env=ENV, **kwargs)


def browser(phase, down=False, empty=False):
    npm = 'npm.cmd' if os.name == 'nt' else 'npm'
    command = [npm, 'run', 'test:e2e', '--', '--workers=1']
    if empty:
        command.append('foundation.spec.ts')
    subprocess.run(command, check=True, cwd='frontend', env={
        **ENV, 'E2E_EXPECT_DOWN': '1' if down else '0', 'CATALOGUE_EMPTY': '1' if empty else '0',
    })
    destination = Path('.local/qa/catalogue') / phase
    destination.mkdir(parents=True, exist_ok=True)
    for path in Path('frontend/test-results').rglob('*.png'):
        shutil.copyfile(path, destination / f'{path.parent.name}-{path.name}')


if __name__ == '__main__':
    # A previous interrupted QA volume is an error: do not silently reuse or erase it.
    existing = subprocess.check_output(['docker', 'volume', 'ls', '--filter',
                                        f'label=com.docker.compose.project={PROJECT}', '-q'])
    if existing.strip():
        raise SystemExit(f'Existing {PROJECT} volume; inspect the interrupted QA before retrying')
    try:
        run(*COMPOSE, 'up', '-d', '--wait', '--wait-timeout', '360', 'gateway')
        browser('empty', empty=True)
        run(*COMPOSE, 'exec', '-T', '-e', 'DJANGO_SETTINGS_MODULE=config.settings.test',
            '-e', 'CATALOGUE_QA=isolated-synthetic-only', 'backend', 'uv', 'run', '--no-sync',
            'python', 'manage.py', 'shell',
            input=Path('backend/tests/catalogue_seed.py').read_text(encoding='utf-8') + '\nseed()\n',
            encoding='utf-8')
        browser('healthy')
        try:
            run(*COMPOSE, 'stop', 'db')
            browser('database-unavailable', down=True)
        finally:
            run(*COMPOSE, 'up', '-d', '--wait', 'db')
        try:
            run(*COMPOSE, 'stop', 'backend')
            browser('backend-unavailable', down=True)
        finally:
            run(*COMPOSE, 'up', '-d', '--wait', 'backend')
        browser('recovered')
    finally:
        # Only this script's fixed, disposable project. Normal volumes are untouched.
        run(*COMPOSE, 'down', '--volumes')
