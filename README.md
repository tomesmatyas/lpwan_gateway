# LPWAN to MQTT Gateway

Django gateway for receiving LPWAN packets over UDP,
decoding configured payload segments, recording a packet/event log, and
optionally forwarding decoded values to MQTT. A separate web simulator sends
test UDP datagrams to the gateway.

## Configure and run

Copy `.env.example` to `.env`, then replace the secret key and database password
with unique values. Restrict `ALLOWED_HOSTS` to the hostnames used to access the
dashboard. Optional port settings are `APP_PORT` (default `8001`), `UDP_PORT`
(default `9999`), and `SIMULATOR_PORT` (default `8003`). Keep `.env` private:
it is ignored by Git and excluded from the Docker build context. Docker Engine
and the Docker Compose plugin are required.

```sh
cp .env.example .env
# Edit .env and replace the example secret and password.
docker compose up --build -d
```

The dashboard is at `http://localhost:8001/`, the simulator at
`http://localhost:8003/`, and Django admin at `http://localhost:8001/admin/`.
The simulator is also available through `/simulator/` on the dashboard port;
its proxied forms include Django CSRF protection.
Compose runs Gunicorn with threaded workers so idle browser connections do not
block all request handlers.
The UDP listener is published on port `9999/udp` by default. Create an admin
user with:

```sh
docker compose exec web python manage.py createsuperuser
```

The simulator lets you choose UTF-8 text, `uint8` (one byte), or `uint16`
(two bytes, Big Endian) for each packet section. For example, numeric value
`25` is sent as `19` in `uint8` and as `00 19` in `uint16`.

## Configure packet processing

1. Create a parsing profile with the `UDP` input protocol.
2. In the profile, add exactly one `ID zařízení` segment and any named measured
   value or ignored segments. Segment lengths are bytes and offsets continue
   sequentially from the start of the packet.
3. Register each device and assign it to the profile. Its device ID
   must be the lowercase hex value decoded from the configured ID segment.
4. Configure MQTT for the profile if messages should be forwarded. The broker,
   topic, credentials, QoS, and TLS option are independent for each profile.
5. Send a test packet with the simulator. Review the
   decoded device ID, measured values, full HEX payload, status, and processing
   event timeline in the dashboard's **Logy** page.

On both the dashboard and log page, expand the **i / Vysvětlení stavu** control
beside a packet's status to see its reason and complete event history. This
also shows warnings for received-but-unparsed packets and parsed packets whose
MQTT output is disabled. Processing errors identify the stage that failed.
Packets are logged even when the device is unknown or processing fails, so
the raw input and error are available for diagnosis.

## Database persistence and transfer

PostgreSQL data lives in the named `postgres_data` volume. It survives container
restarts and `docker compose down`, but it is local to that Docker host.
`docker compose down -v` removes it. To move data to another server, create and
securely transfer a logical backup:

```sh
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB"' > lpwan_gateway.sql
```

On the destination, configure `.env`, start only PostgreSQL, and restore the
backup before starting the application:

```sh
docker compose up -d db
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < lpwan_gateway.sql
docker compose up -d
```

Keep database backups outside the repository and protect them as sensitive data.
The Compose web and simulator services bind their host ports to localhost. The
UDP listener is exposed on its configured host port; restrict that port with
the host firewall as appropriate. For public dashboard access, use a
TLS-terminating reverse proxy.
