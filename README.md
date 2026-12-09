# Journey Log

A personal journal: daily entries, metrics you define yourself, and charts of them over time. Work in progress; so far there are the local stack, login, and a page with the API's health.

Python 3.13 (FastAPI, psycopg 3, Pydantic), Postgres 17, React and TanStack. All data access goes through Postgres functions. See the [plan](docs/PLAN.md) and the [specs](docs/specs/).

## Prerequisites

- Docker with Compose. On Windows: Docker Desktop with WSL integration enabled, and the repo in the WSL filesystem, not on `C:\`.
- [just](https://just.systems), git and [gh](https://cli.github.com).

Python, uv, Node and pnpm are not needed: project tools run in containers. To edit with types, open the folder in VS Code's dev container.

## Quick start

```sh
git clone https://github.com/CarloseRochav/journey-log.git
cd journey-log
just up
just create-user me@example.com   # to log in; asks for a password
```

`docker compose up` works too. No `.env` file is needed; [.env.example](.env.example) lists the optional overrides, such as ports that are already taken.

| Address | What |
| --- | --- |
| <http://localhost:5173> | The app, through Vite |
| <http://localhost:5173/status> | The API's health, without login |
| <http://localhost:8000/docs> | The API's documentation |
| <http://localhost:8080> | The built app behind nginx, after `just up-prod` |

## Commands

| Command | Does |
| --- | --- |
| `just up` / `just down` | Start / stop the stack; the data stays |
| `just up-prod` | Start nginx and the API, without Vite |
| `just check` | Every check, as in CI |
| `just migrate` | Apply the migrations |
| `just create-user <email> [--timezone <name>]` | Add a user; the time zone defaults to `Etc/UTC` |
| `just set-password <email>` | Change a password, log that user out everywhere and lift the lock of that email (a lock per address ends on its own, 15 minutes after its last failure) |
| `just seed-local <email>` | Apply your personal seed file to a user |
| `just migration "<name>"` | Create a migration |
| `just gen-client` | Regenerate `api/openapi.json` and `web/src/client` after an API change |

There is no signup page: users are added with `just create-user`. Both user commands ask for the password, which needs at least 12 characters, or read it from stdin, as in `just create-user me@example.com < password.txt`.

`just seed-local` sets a user's time zone, abstinence trackers and metrics from `api/seeds/local/personal.toml`, which git ignores. Start from [the example](api/seeds/personal.example.toml). It can be run again after an edit: trackers are matched by name and metrics by key, and nothing is deleted.

Rules for changing the code are in [AGENTS.md](AGENTS.md).
