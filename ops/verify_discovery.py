"""Combined S02/S03/S04 synthetic browser acceptance and actual dependency failures."""
import os
import shutil
import subprocess
from pathlib import Path

PROJECT = 'anspruchradar-discovery-qa'
COMPOSE = ['docker', 'compose', '-p', PROJECT, '-f', 'compose.yaml', '-f', 'compose.test.yaml']
ENV = {**os.environ, 'TEST_APP_PORT': '18083', 'E2E_BASE_URL': 'http://localhost:18083',
       'CATALOGUE_QA': '1', 'CHECKS_QA': '1', 'CHECKS_QA_PROJECT': PROJECT,
       'DISCOVERY_QA': '1', 'DISCOVERY_QA_PROJECT': PROJECT}


def run(*command, **kwargs):
    return subprocess.run(command, check=True, env=ENV, **kwargs)


def browser(phase, down=''):
    command = ['npm.cmd' if os.name == 'nt' else 'npm', 'run', 'test:e2e', '--', '--workers=1']
    if down == 'valkey':
        command.extend(['checks.spec.ts', 'discovery.spec.ts'])
    subprocess.run(command, cwd='frontend', check=True, env={
        **ENV, 'E2E_EXPECT_DOWN': '1' if down in {'db', 'backend'} else '0',
        'CHECKS_DEPENDENCY_DOWN': down, 'DISCOVERY_DEPENDENCY_DOWN': down,
    })
    destination = Path('.local/qa/discovery') / phase
    destination.mkdir(parents=True, exist_ok=True)
    for path in Path('frontend/test-results').rglob('*.png'):
        shutil.copyfile(path, destination / f'{path.parent.name}-{path.name}')


if __name__ == '__main__':
    existing = subprocess.check_output(['docker', 'volume', 'ls', '--filter', f'label=com.docker.compose.project={PROJECT}', '-q'])
    if existing.strip():
        raise SystemExit(f'Inspect existing {PROJECT} QA data before retrying')
    try:
        run(*COMPOSE, 'up', '-d', '--wait', '--wait-timeout', '360', 'gateway', 'valkey')
        source = "import sys; sys.path.insert(0, '/app/tests')\n"
        for filename, call in (('catalogue_seed.py', 'seed'), ('checks_seed.py', 'seed_checks'), ('discovery_seed.py', 'seed_discovery')):
            source += Path('backend/tests', filename).read_text(encoding='utf-8') + f'\n{call}()\n'
        run(*COMPOSE, 'exec', '-T', '-e', 'DJANGO_SETTINGS_MODULE=config.settings.test',
            '-e', 'CATALOGUE_QA=isolated-synthetic-only', '-e', f'DISCOVERY_QA_PROJECT={PROJECT}',
            'backend', 'uv', 'run', '--no-sync', 'python', 'manage.py', 'shell', input=source, encoding='utf-8')
        browser('healthy')
        for service in ('db', 'valkey', 'backend'):
            try:
                run(*COMPOSE, 'stop', service)
                browser(service + '-unavailable', down=service)
            finally:
                run(*COMPOSE, 'up', '-d', '--wait', service)
        browser('recovered')
    except Exception:
        # Keep bounded startup/failure diagnostics before removing this QA project.
        subprocess.run([*COMPOSE, 'logs', '--no-color', '--tail', '100', 'backend', 'db', 'frontend'], env=ENV, check=False)
        raise
    finally:
        # Only this fixed disposable project and its own volume are removed.
        run(*COMPOSE, 'down', '--volumes')
