# LPWAN to MQTT Gateway

Django application that receives LPWAN packets over an HTTP webhook, stores
them in PostgreSQL, decodes configured payload fields, and can forward decoded
JSON to an MQTT broker.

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
`http://localhost:8001/admin/`. Create a staff user to manage devices,
parsing profiles, and MQTT settings with:

```sh
docker compose exec web python manage.py createsuperuser
```

## Packet processing

The dashboard guides setup through these sections:

1. **Input:** configure the LPWAN provider to POST JSON to
   `http://localhost:8001/api/webhook/`.
2. **Devices:** register the incoming `device_id` and assign it a profile.
3. **Parsing:** create profile mappings for payload fields. Offsets are
   zero-based bytes; multibyte values use big-endian byte order. Supported
   fields are signed and unsigned integers from 1 to 8 bytes, with a multiplier.
4. **MQTT output:** configure and enable a broker, topic, optional credentials,
   and TLS.
5. **Logs:** review the received payload, decoded JSON, and processing state.

The webhook endpoint is `POST http://localhost:8001/api/webhook/`:

```sh
curl -X POST http://localhost:8001/api/webhook/ \
  -H 'Content-Type: application/json' \
  -d '{"device_id":"sensor-001","payload_hex":"0102a0ff"}'
```

Each structurally valid webhook is saved as a `PacketLog`. Known devices with a
configured profile are decoded immediately. If MQTT output is enabled, the
decoded JSON is published to the configured topic and the packet is marked
`processed`; otherwise it is marked `parsed`. Unknown devices remain in the
logs as `received`, and malformed payloads or failed MQTT delivery are marked
`error`.

The published MQTT JSON contains `packet_id`, `device_id`, `received_at`, and
the decoded `data` object. Broker credentials are stored in the application
database; restrict access to the database and dashboard configuration pages.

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