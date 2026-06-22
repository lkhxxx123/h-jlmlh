# docker/data — bind-mount data directory

This directory holds persistent data for the local Docker stack. Each
subdirectory is bind-mounted into a service so the data lives on your
host (and survives `docker compose down` without `-v`).

| Subdir  | Mounted into       | Notes                          |
|---------|--------------------|--------------------------------|
| pg      | db → /var/lib/...  | PostgreSQL data dir — must be **empty** on first start |
| redis   | redis → /data      | Redis AOF/RDB — must be **empty** on first start |
| uploads | api, worker → /data/uploads | User-uploaded files |

## First-time setup after a fresh `git clone`

```bash
mkdir -p docker/data/pg docker/data/redis docker/data/uploads
```

The `pg` and `redis` subdirectories must be empty when you first run
`docker compose up -d`. PostgreSQL and Redis refuse to initialize a
data directory that already contains files, so we don't check those
into git.

The empty subdirectories aren't tracked in git (and that's intentional
— `pg/` containing a `.gitkeep` would prevent postgres from
initializing). The `pg/`, `redis/`, and `uploads/` subdirectories
themselves are created on demand by the steps above or by your
existing local copy.
