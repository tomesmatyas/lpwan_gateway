# LPWAN to MQTT Gateway

Django application for receiving LPWAN webhooks, recording packet logs, and
viewing them in a dashboard. Payload decoding and MQTT forwarding remain future work.

## Configure and run

Create a private environment file and set unique credentials before starting:

```sh
cp .env.example .env
python -c 'import secrets; print(secrets.token_urlsafe(64))'
```

Put the generated value into `SECRET_KEY` in `.env`. Replace
`POSTGRES_PASSWORD` with a strong password, and set `ALLOWED_HOSTS` to the
hostnames used to access the deployment. Docker Compose reads `.env` for its
`${VARIABLE}` substitutions. The `.env` file is ignored by Git and excluded
from the Docker build context.

```sh
docker compose up --build -d
```

The dashboard is at `http://localhost:8001/`; the Django admin is at
`http://localhost:8001/admin/`. Create an admin user with:

```sh
docker compose exec web python manage.py createsuperuser
```

The webhook endpoint remains `POST http://localhost:8001/api/webhook/`:

```sh
curl -X POST http://localhost:8001/api/webhook/ \
  -H 'Content-Type: application/json' \
  -d '{"device_id":"sensor-001","payload_hex":"0102a0ff"}'
```

Each valid webhook is saved as a `PacketLog`. Its initial status is `received`;
the parser and MQTT publisher are not implemented yet.

## Database persistence and transfer

PostgreSQL data lives in the named `postgres_data` volume. It survives container
restarts and `docker compose down`, but it is local to that Docker host.
`docker compose down -v` removes it. To move data to another server, create and
securely transfer a logical backup:

```sh
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB"' > lpwan_gateway.sql
```

On the destination, configure `.env`, start only PostgreSQL, and restore the
backup before starting the web service:

```sh
docker compose up -d db
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < lpwan_gateway.sql
docker compose up -d web
```

Keep database backups outside the repository and protect them as sensitive data.
The Compose web service uses Gunicorn and binds its host port to localhost;
for public production access, place it behind a TLS-terminating reverse proxy.