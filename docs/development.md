# Development

How to run and check tfl-mcp on your machine. For deploying, see [deployment/](../deployment/README.md).

## Prerequisites

- Python 3.13 and [Poetry](https://python-poetry.org/) 2.x.
- An `OPENAI_API_KEY`, only if you run the agent in `tfl_status_agent/`.

## Environment variables

Copy `.env.example` to `.env` (gitignored) at the repo root.

| Variable | Used by |
|---|---|
| `OPENAI_API_KEY` | The agent (`tfl_status_agent/`). It refuses to start without it. |
| `FUNCTION_APP_URL` | The agent and `scripts/verify_deployed_mcp.py`: the hosted MCP server. The agent refuses to start without it. |
| `FUNCTION_MCP_KEY` | The same callers: the MCP extension system key of the Function App. |
| `TFL_STATUS_AGENT_PUBLIC_URL` | Optional. The URL the agent card advertises. Defaults to `http://localhost:8002`. |
| `AGENT_AAD_CLIENT_ID`, `AGENT_AAD_TENANT_ID` | `infra/deploy.sh`, after `scripts/setup-agent-auth.sh` printed them. The agent's Entra app registration; not needed to run anything locally. |

## Install and run the MCP server

```sh
poetry install
poetry run python tfl.py       # stdio MCP server
```

`tfl.py` exposes five tools:

- `get_tfl_status(lines)`: status for one or more named line ids (for example `victoria`, `dlr`, `mildmay`).
- `get_disrupted_lines(modes)`: every line currently disrupted, across tube, DLR, Overground and Elizabeth line by default.
- `find_station(query, modes)`: an `id` and a `journey_id` per station for a place name. Needed before the next two.
- `plan_journey(origin, destination, preference, step_free, when, when_is)`: up to three journey options between two `journey_id`s from `find_station`, reflecting live disruption. `when` is local London time (`2026-09-21T09:00`); omit it to travel now.
- `get_arrivals(stop_id, line_ids)`: the next trains arriving at a station, soonest first.

To use it from Claude Desktop, add a stdio server entry to its MCP configuration:

```json
{
  "mcpServers": {
    "tfl": {
      "command": "poetry",
      "args": ["run", "python", "tfl.py"],
      "cwd": "/path/to/tfl-mcp"
    }
  }
}
```

Any other MCP client works the same way; see the [MCP documentation](https://modelcontextprotocol.io/docs/develop/build-server).

## Run the agent locally

The agent calls the hosted MCP server, so `FUNCTION_APP_URL` and `FUNCTION_MCP_KEY` must be set.

```sh
poetry run uvicorn tfl_status_agent.server:app --port 8002        # local server, no auth locally
poetry run python scripts/verify_agent_card.py                    # discovery check
poetry run python scripts/ask_tfl_status_agent.py "victoria line status"   # real end-to-end call
```

`ask_tfl_status_agent.py` prints progress lines live; pass `--blocking` for the old single response. A real end-to-end call (A2A, LangGraph, MCP tool, live TfL API) takes 15 to 20 seconds or more, so the script sets a 60-second client timeout. Against a deployed agent, pass its FQDN and a bearer token as extra arguments; the script's docstring has the exact usage.

## Checks

```sh
poetry run pytest tests/ -v
poetry run ruff check . && poetry run ruff format --check .
poetry run pyright
```

The Function App has its own isolated environment, never installed through Poetry:

```sh
python3.13 -m venv function_app/.venv
function_app/.venv/bin/pip install pip==26.2.2
function_app/.venv/bin/pip install --no-deps -r function_app/requirements.txt
function_app/.venv/bin/pip check
PIP_UPLOADED_PRIOR_TO=P14D function_app/.venv/bin/pip install pytest==9.1.1
cd function_app && .venv/bin/pytest tests -v
```

The root `tfl_status.py` is the single source of truth; the Function App's copy and the other repo rules are in `AGENTS.md`, "Gotchas".

`scripts/ci-local.sh` runs all of the above in the order CI does and stops at the first failure; run it before `gh pr ready`. GitHub Actions runs the same checks on pull requests (drafts run only the light ones); see [deployment/github.md](../deployment/github.md).

### Security checks locally

```sh
poetry run pip install pip-audit==2.10.1 bandit==1.9.4
poetry run pip-audit --local
poetry run bandit -r . -lll -x ./tests,./function_app/tests,./.venv,./function_app/.venv
gitleaks git . --redact
```

## Dependencies

- **Cooldown:** `poetry.toml` makes Poetry resolve only releases at least 14 days old, the same window as Dependabot. `poetry install` is not affected: it installs what `poetry.lock` names.
- **A security fix younger than 14 days** is taken only on the owner's yes for that package and version, with a one-off command and no committed exclusion: `POETRY_SOLVER_MIN_RELEASE_AGE_EXCLUDE=<package> poetry update <package>`.
- **Exact pins:** Poetry is pinned in `.github/workflows/ci.yml`, `.github/workflows/security.yml` and `tfl_status_agent/Dockerfile` (the image also pins pip, and so do `scripts/compile-function-requirements.sh`, the `function-app-test` job, `scripts/ci-local.sh` and the Checks block above); bump all three Poetry pins together and all pip pins together. GitHub Actions are pinned by commit with the release as a comment; Dependabot updates them.
- **Dependabot** opens weekly PRs as set in `.github/dependabot.yml`; its alerts and security updates are repo settings.
- **Function App:** `function_app/requirements.txt` pins every package, direct and transitive, with `==`, and has no hashes on purpose (the Function App's own build installs it). `scripts/compile-function-requirements.sh` regenerates it with pip under the same 14-day window, for Linux and Python 3.13; run it when a direct range or the dependency set should move, then review the diff. Dependabot bumps single pins; `pip check` in CI (`function-app-test`) fails when a pin is missing or a bump breaks another package. The test tool (`pytest`, exact pin, and its helpers) installs under the same window in CI and in `scripts/ci-local.sh`.
- **Docker images** (both `FROM` lines of `tfl_status_agent/Dockerfile` and the two `docker run` images in `.github/workflows/security.yml`) carry `@sha256:<digest>` after the tag; the digest decides what runs. Dependabot (docker ecosystem) updates the `FROM` digests and ignores Python minor and major updates (the image stays on the Python of `.python-version`; moving up is a deliberate repo-wide migration). The two `docker run` images are not covered by Dependabot: bump them by hand in `security.yml`, in one edit: set the new tag, then its multi-platform index digest (`docker buildx imagetools inspect <image>:<tag> --format '{{.Manifest.Digest}}'`, or a `HEAD` on the registry manifest with `Accept: application/vnd.oci.image.index.v1+json` and the `Docker-Content-Digest` header).
- `tests/test_supply_chain.py` fails the PR when the cooldown, an exact pin, a commit-pinned action or an image digest is missing. Keeping the Poetry and pip pins equal is by hand.

## Changing tools

Deploy the Function App first, then the agent (why: `AGENTS.md`, "Gotchas"). How: [deployment/README.md](../deployment/README.md).
