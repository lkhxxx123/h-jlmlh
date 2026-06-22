# apps/api

FastAPI backend for Jlmlh Agent Webchat.

## Dev (outside Docker)

```bash
uv sync                              # install deps
uv run alembic upgrade head          # apply migrations (needs Postgres running)
uv run uvicorn app.main:app --reload --port 8000
```

## Tests

```bash
uv run pytest                        # all tests
uv run pytest tests/unit             # only unit
uv run pytest -k auth                # by name pattern
```
