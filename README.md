# AnspruchRadar · Portfolio demo

AnspruchRadar is a German and English web application that explains how to check consumer claims. It pairs a
Django and PostgreSQL backend with a Next.js interface, editable case rules and optional saved checks.

The local demo includes published example cases. Its legal and contact screens contain fictional details.
Use synthetic accounts and information when trying the workflows.

## Run locally

With Docker and Compose installed:

```sh
docker compose up --build -d --wait
```

Open [localhost:8080](http://127.0.0.1:8080) and try a case in either language. Local mail is captured by Mailpit.
Use `docker compose down` to stop the stack.

## Checks

The CI workflow runs backend checks and PostgreSQL tests, validates the OpenAPI contract and runs frontend lint,
type checking, unit tests, a build and Playwright. [Configuration](docs/configuration.md) documents the local
environment and the data model.
