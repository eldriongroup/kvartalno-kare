# Kvartalno Kare

Private real-time Texas Hold'em web application for a small group of players, and a practical AI-assisted software-engineering learning project.

## Status

MVP Features 001–009 are represented in the repository. Final validation and live deployment remain pending. Start with [Project Source of Truth](SOURCE_OF_TRUTH.md) and [Release gates](docs/RELEASE.md).

## Prerequisites

- Node.js `22.22.3` (pinned in `.nvmrc`)
- npm `11.20.0` (recorded by `packageManager` in `package.json`)
- Python `3.11.4` (pinned in `.python-version`)

## Installation

Verify npm and update it if the reported version is not `11.20.0`:

```text
npm --version
npm install --global npm@11.20.0
```

```text
npm ci
python -m venv apps/api/.venv
```

Activate the virtual environment using the command appropriate for your shell, then install the API:

```text
python -m pip install --upgrade pip
python -m pip install -e "apps/api[dev]"
```

For a first installation while intentionally updating dependencies, use `npm install`. For reproducible clean-clone and CI installation, use `npm ci` with the committed lockfile.

Install the Playwright browser once after installing Node dependencies:

```text
npx playwright install chromium
```

## Development

Frontend:

```text
npx nx run web:serve
```

Backend (from `apps/api`, with the virtual environment active):

```text
python -m uvicorn app.main:app --reload
```

Both applications (with the virtual environment active):

```text
npx nx run-many --targets=serve --projects=web,api --parallel
```

FastAPI remains directly runnable without Node or Nx. Production hosting for the API must use native Python install and start commands.

## Quality checks

```text
npx nx run web:lint
npx nx run web:test
npx nx run web:build
npx nx run api:lint
npx nx run api:typecheck
npx nx run api:test
npx nx run web-e2e:e2e
```

Playwright starts both the Angular and FastAPI development servers; activate the API virtual environment first so `python` resolves to the installed API dependencies.

## Routes and endpoints

The Angular app includes authentication, lobby, administration and live table routes; inspect `apps/web/src/app/app.routes.ts` for current paths. FastAPI provides health, authentication, lobby and authenticated gameplay WebSockets. The development proxy supports local development; production uses public HTTPS/WSS runtime endpoints.

## Documentation

- [Technology and deployment stack](docs/architecture/tech-and-deployment-stack.md)
- [MVP product decisions](docs/product/mvp-product-decisions.md)
- [ADR-001: Polyglot Nx monorepo](docs/architecture/adr-001-polyglot-nx-monorepo.md)
