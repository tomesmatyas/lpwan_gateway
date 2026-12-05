# 1. Chytrá brána

Chytrá brána (LPWAN Gateway) je softwarová brána, která propojuje svět
jednoduchých LPWAN senzorů se světem nadřazených systémů (CMS – Central
Management System dodavatele, např. ThingsBoard). Řeší tři zásadní problémy
integrace IoT zařízení:

1. **Protokolová nekompatibilita** – senzory typicky posílají data úspornými
   transportními protokoly (v současné verzi brány UDP datagramy), zatímco
   nadřazené systémy očekávají standardní integrační protokoly, typicky MQTT.
2. **Formátová nekompatibilita** – senzory kvůli úspoře energie a přenosového
   pásma posílají surová binární data (např. 3 bajty: `01 0A FF`), zatímco CMS
   očekává strukturovaná, pojmenovaná data v JSON
   (např. `{"temperature": 21.5}`).
3. **Správa a diagnostika** – bez brány není vidět, co ze senzorů reálně
   chodí, zda se data podařilo dekódovat a zda byla doručena dál. Brána proto
   každý paket loguje včetně kompletní časové osy zpracování.

Důležité je, že překlad **není napevno naprogramovaný** pro konkrétní senzor.
Veškerá logika (volba protokolů, rozložení binárního payloadu, cílový MQTT
broker) je **deklarativní konfigurace uložená v databázi**, kterou uživatel
vytváří ve webovém rozhraní. Tentýž běžící kód brány tak obslouží libovolný
počet různých typů zařízení.

Brána je postavena na frameworku **Django** (Python), data ukládá do
**PostgreSQL** a celé řešení běží jako sada **Docker** kontejnerů. Součástí
projektu je i **webový simulátor LPWAN zařízení**, kterým lze celý řetězec
předvést bez fyzického hardwaru.

## 1.1 Základní model / Architektura

Základní tok dat: **senzor → brána → CMS dodavatele**. Brána na vstupu přijme
paket vstupním protokolem (UDP) ve vstupním datovém formátu
(surový binární payload), přeloží jej a na výstupu odešle výstupním protokolem
(MQTT) ve výstupním datovém formátu (JSON s pojmenovanými klíči).

```mermaid
flowchart LR
    subgraph Zdroje["LPWAN zařízení"]
        S1["Senzor<br>(binární payload)"]
        SIM["Simulátor zařízení<br><i>simulator/server.py</i>"]
    end

    subgraph GW["Chytrá brána (Docker)"]
        direction TB
        UDP["UDP listener<br>vstupní protokol UDP<br><i>engine/udp.py</i>"]
        PIPE["Zpracování paketu<br>identifikace zařízení → profil<br><i>engine/processing.py</i>"]
        PARSE["Překlad datového formátu<br>binární payload → JSON<br><i>engine/parser.py</i>"]
        OUT["MQTT publisher<br>výstupní protokol MQTT<br><i>engine/mqtt.py</i>"]
        DB[("PostgreSQL<br>konfigurace + log paketů")]
        UI["Webové UI<br>profily · zařízení · logy"]
    end

    CMS["CMS dodavatele<br>(ThingsBoard / MQTT broker)"]

    S1 -- "UDP datagram" --> UDP
    SIM -- "UDP datagram" --> UDP
    UDP --> PIPE
    PIPE --> PARSE --> OUT
    OUT -- "MQTT publish (JSON)" --> CMS
    PIPE <--> DB
    UI <--> DB
```

### Datový model

Konfiguraci i provozní data nese pět entit ([api/models.py](../api/models.py)):

```mermaid
erDiagram
    DeviceProfile ||--o{ Device : "zařízení profilu"
    DeviceProfile ||--o{ FieldMapping : "segmenty payloadu"
    DeviceProfile ||--|| MQTTOutput : "konfigurace výstupu"
    Device ||--o{ PacketLog : "přijaté pakety"
    PacketLog ||--o{ PacketEvent : "časová osa zpracování"
```

Klíčovým konfiguračním prvkem je **profil zařízení** (`DeviceProfile`).
Určuje vstupní a výstupní protokol a sdružuje mapu segmentů i nastavení
MQTT výstupu:

```python
class DeviceProfile(models.Model):
    class InputProtocol(models.TextChoices):
        UDP = "udp", "UDP"

    class OutputProtocol(models.TextChoices):
        MQTT = "mqtt", "MQTT"

    name = models.CharField(max_length=120, unique=True)
    input_protocol = models.CharField(
        max_length=16, choices=InputProtocol.choices, default=InputProtocol.UDP,
    )
    output_protocol = models.CharField(
        max_length=16, choices=OutputProtocol.choices, default=OutputProtocol.MQTT,
    )
```

Každé fyzické **zařízení** (`Device`) je přiřazeno právě jednomu profilu.
Každý přijatý paket se zapíše do logu (`PacketLog` – stavový automat
*Přijato → Parsováno → Zpracováno / Chyba*) a každá fáze zpracování vytvoří
událost (`PacketEvent` se stupněm *info / varování / chyba*) – vzniká tak
kompletní auditní stopa od příjmu po doručení.

### Nasazení

Řešení je navrženo pro jednoduché nasazení v serverové infrastruktuře –
celé se spouští jediným příkazem `docker compose up --build -d` a tvoří
čtyři kontejnery ([docker-compose.yml](../docker-compose.yml)):

| Služba | Role |
| --- | --- |
| `db` | PostgreSQL 16 (konfigurace + logy, trvalý volume) |
| `web` | Webové UI (Gunicorn, 3 workery) |
| `udp` | Samostatný UDP listener (`manage.py udp_listener`) |
| `simulator` | Webový simulátor LPWAN zařízení |

```yaml
  udp:
    build: .
    restart: unless-stopped
    command: ["python", "manage.py", "udp_listener"]
    ports:
      - "${UDP_PORT:-9999}:${UDP_PORT:-9999}/udp"
```

Oddělení UDP listeneru do vlastní služby znamená, že příjem paketů běží
nezávisle na webovém rozhraní a obě části lze škálovat či restartovat
samostatně.

## 1.2 Protokolový překlad

Brána překládá mezi vstupním transportním protokolem senzorů a výstupním
integračním protokolem CMS. Který protokol se pro dané zařízení použije,
určuje jeho profil. V současné verzi je implementován vstup **UDP** a výstup
**MQTT**; díky tomu, že protokoly jsou výčtovou vlastností profilu a pipeline
zpracování je na transportu nezávislá, lze další protokoly doplňovat jako
samostatné adaptéry (viz kapitola 3).

### Vstup: UDP

Samostatná služba ([udp_listener](../engine/management/commands/udp_listener.py))
naslouchá na portu `9999` (konfigurovatelné proměnnou `UDP_PORT`):

```python
def serve_udp(host: str, port: int) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp_socket:
        udp_socket.bind((host, port))
        while True:
            data, address = udp_socket.recvfrom(65507)
            packet = process_datagram(data, address)
```

U UDP není identifikátor zařízení nikde „vedle" dat – je součástí binárního
payloadu. Funkce [`process_datagram`](../engine/udp.py) proto projde všechny
UDP profily, podle jejich segmentu *ID zařízení* vyřízne příslušné bajty
a snaží se najít registrované zařízení:

```python
for profile in profiles:
    for segment in profile.field_mappings.all():
        if segment.segment_type != FieldMapping.SegmentType.DEVICE_ID:
            continue
        end = segment.start_byte + segment.byte_length
        candidate = data[segment.start_byte:end].hex()
        device = (
            Device.objects.filter(device_id=candidate, profile=profile)
            .select_related("profile")
            .first()
        )
        if device is not None:
            packet.device = device
            packet.source_device_id = candidate
            ...
```

Neznámé pakety se zahazují až po zalogování – v UI je vidět, jaké ID brána
z payloadu vyčetla, což výrazně usnadňuje registraci nového zařízení.

### Jádro překladu: pipeline zpracování

Přijaté pakety se sbíhají ve funkci [`process_packet`](../engine/processing.py),
která paket provede fázemi *příjem → identifikace zařízení → parsování →
výstup*. Každá fáze zapisuje `PacketEvent`, a pokud nelze pokračovat, paket
skončí v definovaném stavu se srozumitelným důvodem:

```python
def process_packet(packet: PacketLog) -> None:
    stage = "input"
    try:
        bytes.fromhex(packet.payload_hex)          # validace vstupu

        stage = "device"
        if packet.device is None:                  # neregistrované zařízení
            packet.status = PacketLog.Status.RECEIVED
            ...
            return
        profile = packet.device.profile
        if profile.input_protocol != packet.input_protocol:
            raise ValueError("Vstupní protokol paketu neodpovídá profilu ...")

        stage = "parsing"
        packet.parsed_payload = parse_payload(
            packet.payload_hex,
            packet.device.profile_id,
        )

        stage = "output"
        output = MQTTOutput.objects.filter(profile=profile, enabled=True).first()
        if output is None:                         # výstup vypnut → stav „Parsováno"
            packet.status = PacketLog.Status.PARSED
            ...
            return
        publish_packet(packet, output)
        packet.status = PacketLog.Status.PROCESSED
    except (ValueError, MQTTDeliveryError) as exc:
        packet.status = PacketLog.Status.ERROR
        packet.error_message = str(exc)
```

Pipeline navíc kontroluje, že vstupní protokol paketu odpovídá protokolu
profilu – po doplnění dalších vstupních protokolů (kap. 3) tak paket nemůže
„omylem" projít přes profil určený pro jiný transport.

### Výstup: MQTT

Po úspěšném dekódování brána publikuje zprávu na broker nakonfigurovaný
u profilu ([`publish_packet`](../engine/mqtt.py)). Podporováno je přihlášení
jménem a heslem, TLS a QoS 0–2. Doručení je synchronně ověřené – brána čeká
na potvrzení spojení i publikace, jinak paket označí chybou:

```python
client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
if output.username:
    client.username_pw_set(output.username, output.password)
if output.use_tls:
    client.tls_set()
client.connect(output.broker_host, output.broker_port, keepalive=10)
...
result = client.publish(topic=output.topic, payload=message, qos=output.qos)
result.wait_for_publish(timeout=10)
if not result.is_published():
    raise MQTTDeliveryError("MQTT broker nepotvrdil doručení zprávy.")
```

### Napojení na ThingsBoard

Protože ThingsBoard přijímá telemetrii po MQTT a autentizuje zařízení
*access tokenem* v poli *username*, stačí k napojení na centrální server
vyplnit MQTT výstup profilu takto:

| Pole MQTT výstupu | Hodnota pro ThingsBoard |
| --- | --- |
| Adresa brokeru | host ThingsBoard serveru |
| Port | `1883` (resp. `8883` + TLS) |
| Topic | `v1/devices/me/telemetry` |
| Uživatelské jméno | *access token* zařízení z ThingsBoard |
| Heslo | prázdné |

Brána tak bez jakékoli změny kódu plní výstup semestrální práce: překlad
zvoleného protokolu (UDP) na MQTT a zaslání na centrální server ThingsBoard.

## 1.3 Překlad datového formátu

Vstupním formátem je **surový binární payload** (v logu zobrazovaný jako HEX),
výstupním formátem **JSON s pojmenovanými klíči**. Překlad je deklarativní –
nedefinuje se kódem, ale **mapou segmentů** profilu (`FieldMapping`):

```python
class FieldMapping(models.Model):
    class SegmentType(models.TextChoices):
        DEVICE_ID = "device_id", "ID zařízení"
        VALUE = "value", "Měřená hodnota"
        IGNORE = "ignore", "Ignorovat / rezervováno"

    class DataType(models.TextChoices):
        SIGNED_INT = "signed_int", "Signed integer"
        UNSIGNED_INT = "unsigned_int", "Unsigned integer"

    profile = models.ForeignKey(DeviceProfile, related_name="field_mappings", ...)
    field_name = models.CharField(max_length=120, blank=True)
    segment_type = models.CharField(choices=SegmentType.choices, ...)
    start_byte = models.PositiveIntegerField()
    byte_length = models.PositiveSmallIntegerField(...)
    data_type = models.CharField(choices=DataType.choices)
    multiplier = models.DecimalField(max_digits=12, decimal_places=6, default=1)
```

Každý segment má:

| Parametr | Význam |
| --- | --- |
| úloha segmentu | `ID zařízení` / `měřená hodnota` / `ignorovat (rezervováno)` |
| název segmentu | klíč ve výstupním JSON (např. `temperature`) |
| délka (bajty) | kolik bajtů segment zabírá; offsety navazují automaticky |
| číselný typ | `unsigned int` / `signed int` (big-endian, dvojkový doplněk) |
| násobitel | dekadický koeficient pro převod na fyzikální jednotku |

Na úrovni databáze je integritními omezeními vynuceno, že profil má nejvýše
jeden segment ID zařízení a názvy měřených hodnot se v rámci profilu
neopakují (`UniqueConstraint` v [api/models.py](../api/models.py)).

Dekódování provádí [`parse_payload`](../engine/parser.py). Jádro překladu
jednoho segmentu:

```python
raw_value = int.from_bytes(
    payload[start:end],
    byteorder="big",
    signed=mapping.data_type == "signed_int",
)
with localcontext() as context:
    context.prec = integer_digits + 12
    value = Decimal(raw_value) * mapping.multiplier
parsed[mapping.field_name] = (
    int(value) if value == value.to_integral_value() else float(value)
)
```

Implementační zajímavost: násobení probíhá v typu `Decimal` s dynamicky
nastavenou přesností, takže ani u dlouhých segmentů (např. 13bajtová
hodnota) nedochází ke ztrátě přesnosti, jakou by způsobil `float`.

Příklad: payload `FF 9C 64` s mapou *teplota (2 B, signed, ×0,1)* +
*vlhkost (1 B, unsigned, ×1)* se přeloží na:

```json
{"temperature": -10, "humidity": 100}
```

Výslednou zprávu brána publikuje na MQTT v jednotném výstupním formátu:

```json
{
  "packet_id": 42,
  "device_id": "010aff",
  "received_at": "2026-12-05T01:00:00+00:00",
  "data": {"temperature": -10, "humidity": 100}
}
```

Parser zároveň validuje konzistenci: payload musí být platný hex a žádný
segment nesmí přesahovat jeho délku – jinak je paket označen stavem *Chyba*
s popisem příčiny (např. *„Pole temperature přesahuje délku payloadu
(1 bajtů)."*).

## 1.4 Uživatelské rozhraní

UI je webová aplikace (Django šablony + Bootstrap) v češtině. Hlavní části:

* **Přehled (dashboard)** – počty profilů, zařízení a paketů + poslední
  pakety ([dashboard.html](../api/templates/dashboard.html)).
* **Logy** – posledních 50 paketů s plným HEX payloadem, dekódovanými
  hodnotami, stavem (*Přijato / Parsováno / Zpracováno / Chyba*)
  a rozbalitelnou časovou osou událostí zpracování
  ([logs.html](../api/templates/logs.html)). U každého paketu lze přes
  ovládací prvek *„i / Vysvětlení stavu"* zobrazit důvod stavu a kompletní
  historii fází – včetně varování (zařízení neregistrováno, parsování
  nenastaveno, MQTT vypnuto) a chyb s označením fáze, která selhala.
* **Simulátor** – webový formulář simulátoru LPWAN zařízení je dostupný
  i přímo z menu brány přes reverzní proxy `/simulator/`
  ([`simulator_proxy_view`](../api/views.py)); umožňuje poskládat paket ze
  sekcí (UTF-8 text / `uint8` / `uint16`), zobrazit živý HEX náhled
  a odeslat jej na UDP vstup brány.
* **Administrace** – standardní Django admin pro servisní zásahy.

### 1.4.1 Tvorba zařízení

Stránka **Zařízení** (`/devices/`, [`devices_view`](../api/views.py)) slouží
k registraci zařízení formulářem [`DeviceForm`](../api/forms.py):

```python
class DeviceForm(BootstrapModelForm):
    device_id = forms.CharField(
        max_length=120,
        help_text="U UDP musí odpovídat lowercase hex ID vyčtenému ze segmentu v profilu.",
    )

    class Meta:
        model = Device
        fields = ("name", "device_id", "mac_address", "profile")
```

Zadává se název, **ID zařízení**, volitelně MAC adresa a výběr **profilu**.
ID musí odpovídat lowercase HEX hodnotě, kterou brána vyčte ze
segmentu *ID zařízení* v payloadu – podle ní se příchozí datagramy párují na
zařízení. Zařízení lze upravovat a mazat (s potvrzovacím dialogem). Smazání
profilu, který má přiřazená zařízení, databáze zablokuje
(`on_delete=PROTECT`), takže nelze omylem rozbít běžící konfiguraci. Pakety
neznámých zařízení se přesto logují, aby bylo možné diagnostikovat chybnou
registraci.

### 1.4.2 Nastavení komunikačního rozhraní

Na detailu profilu (`/parsing/profiles/<id>/`,
[`parsing_profile_view`](../api/views.py)) se nastavuje komunikační rozhraní
daného typu zařízení. Stránka obsahuje tři nezávisle ukládané sekce
(protokoly, rozložení segmentů, MQTT výstup):

* **Vstupní a výstupní protokol** ([`ProfileProtocolForm`](../api/forms.py)) –
  v současné verzi UDP na vstupu a MQTT na výstupu; UI u UDP zobrazuje číslo
  portu listeneru. Výběrové pole je připravené na rozšíření o další
  protokoly (kap. 3).
* **MQTT výstup** ([`MQTTOutputForm`](../api/forms.py)) – zapnutí/vypnutí
  výstupu, adresa a port brokeru, topic, QoS (0–2), uživatelské jméno, heslo
  a TLS. Formulář obsahuje praktické ochrany:

```python
def clean_password(self):
    password = self.cleaned_data["password"]
    if not password and self.instance.pk:
        return self.instance.password      # prázdné pole = zachovat heslo

def clean(self):
    cleaned_data = super().clean()
    if cleaned_data.get("enabled") and not cleaned_data.get("broker_host"):
        self.add_error("broker_host", "Pro zapnutý MQTT výstup je nutná adresa brokeru.")
```

Každý profil má vlastní nezávislou konfiguraci, takže různé typy zařízení
mohou publikovat na různé brokery či topicy (např. různé tenancy
v ThingsBoard).

### 1.4.3 Mapování datových formátů a klíčů

Třetí sekcí detailu profilu je **editor rozložení segmentů**
([segment_editor.html](../api/templates/segment_editor.html),
[`LayoutSegmentFormSet`](../api/forms.py)). Uživatel skládá payload jako
posloupnost řádků-segmentů; u každého volí úlohu, název (klíč ve výstupním
JSON), délku v bajtech, číselný typ a násobitel. Řádky lze dynamicky přidávat
a odebírat (JavaScript v
[segment_editor_script.html](../api/templates/segment_editor_script.html)).

**Offsety se nezadávají ručně** – dopočítávají se při uložení z pořadí
a délek segmentů, takže nelze vytvořit překrývající se ani děravé mapování:

```python
@transaction.atomic
def save_layout(self):
    offset = 0
    for form in self.forms:
        ...
        mapping = form.save(commit=False)
        mapping.profile = self.instance
        mapping.start_byte = offset
        mapping.save()
        offset += mapping.byte_length
```

Validace formsetu dále vynucuje **právě jeden segment „ID zařízení"**
v profilu a vyplněný název u každé měřené hodnoty:

```python
def clean(self):
    ...
    if device_id_segments != 1:
        raise ValidationError(
            "Rozložení musí obsahovat právě jeden segment ID zařízení."
        )
```

Tím je definován kompletní překlad *binární payload → pojmenované klíče
JSON* popsaný v kapitole 1.3: názvy segmentů typu *měřená hodnota* se stávají
klíči ve výstupní MQTT zprávě.

## 1.5 Ukázkový scénář prezentace

1. V **Profilech zařízení** vytvoř profil, nastav vstup *UDP*, výstup *MQTT*
   a rozložení: `ID zařízení` (2 B) + `temperature` (2 B, signed, ×0,1).
2. V **Zařízeních** zaregistruj zařízení s ID odpovídajícím prvním dvěma
   bajtům payloadu (lowercase hex).
3. V **MQTT výstupu** profilu vyplň broker (např. ThingsBoard:
   `v1/devices/me/telemetry` + access token) a výstup zapni.
4. V **Simulátoru** poskládej paket (sekce `uint16` s ID + `uint16`
   s hodnotou) a odešli jej.
5. V **Lozích** ukaž přijatý paket: HEX payload, dekódovanou teplotu, stav
   a časovou osu *příjem → identifikace → parsování → MQTT výstup*.

---

# 2. Nasazení aplikace do zařízení

Celá brána je kontejnerizovaná, takže „instalace do zařízení" (server, VPS,
průmyslové PC, Raspberry Pi s 64bit OS apod.) se skládá jen z instalace
Dockeru, vytvoření konfiguračního souboru a spuštění jednoho příkazu. Na
hostitelském systému není potřeba instalovat Python, PostgreSQL ani žádné
knihovny – vše si nesou kontejnery.

## 2.1 Požadavky

* Linux server s **Dockerem** a pluginem **Docker Compose**,
* otevřený UDP port pro příjem paketů (výchozí `9999/udp`),
* volitelně reverzní proxy (nginx/Caddy) s TLS, pokud má být webové
  rozhraní dostupné veřejně.

Instalace Dockeru na čistém Debianu/Ubuntu:

```sh
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER   # poté se znovu přihlásit
```

## 2.2 Získání aplikace a konfigurace

```sh
git clone https://github.com/tomesmatyas/lpwan_gateway.git
cd lpwan_gateway
```

Veškerá konfigurace prostředí se zadává souborem **`.env`** v kořeni
projektu (je ignorován Gitem a vyloučen z Docker build kontextu, takže
tajemství nikdy neopustí server):

```ini
# .env – povinné hodnoty
SECRET_KEY=<dlouhý náhodný řetězec>
POSTGRES_DB=lpwan
POSTGRES_USER=lpwan
POSTGRES_PASSWORD=<silné heslo>
ALLOWED_HOSTS=gateway.example.com,localhost

# volitelné porty (výchozí hodnoty)
APP_PORT=8001        # webové UI (bind na 127.0.0.1)
UDP_PORT=9999        # UDP vstup pro senzory
SIMULATOR_PORT=8003  # simulátor (bind na 127.0.0.1)
```

Bezpečný `SECRET_KEY` lze vygenerovat např. příkazem:

```sh
python3 -c "import secrets; print(secrets.token_urlsafe(50))"
```

## 2.3 Spuštění

Celá sestava (PostgreSQL, web, UDP listener, simulátor) se sestaví a spustí
jedním příkazem:

```sh
docker compose up --build -d
```

Při startu služba `web` automaticky provede databázové migrace
(`manage.py migrate`) a připraví statické soubory (`collectstatic`) – viz
`command` v [docker-compose.yml](../docker-compose.yml); není tedy potřeba
žádná ruční inicializace databáze. Služby mají `restart: unless-stopped`,
takže po restartu zařízení naběhnou samy.

Prvotní vytvoření účtu do administrace:

```sh
docker compose exec web python manage.py createsuperuser
```

## 2.4 Ověření běhu

```sh
docker compose ps                  # stav všech čtyř služeb
docker compose logs -f udp         # živý log UDP listeneru
curl http://localhost:8001/        # dostupnost webového UI
```

Po startu je dostupné:

| Rozhraní | Adresa |
| --- | --- |
| Webové UI | `http://localhost:8001/` (bind jen na localhost) |
| Simulátor | `http://localhost:8003/` nebo `/simulator/` v UI |
| Django admin | `http://localhost:8001/admin/` |
| UDP vstup | port `9999/udp` (publikován na všech rozhraních) |

Funkční test celého řetězce lze provést simulátorem (kap. 1.5) nebo ručně:

```sh
# UDP datagram (3 bajty 01 0A FF)
printf '\x01\x0a\xff' > /dev/udp/localhost/9999
```

## 2.5 Zabezpečení provozu

* Web i simulátor jsou v Compose záměrně navázány na `127.0.0.1` – veřejný
  přístup se řeší reverzní proxy s TLS terminací (nginx/Caddy) směřující na
  `127.0.0.1:8001`.
* UDP port je vystaven veřejně (senzory na něj musí dosáhnout); na firewallu
  hostitele je vhodné jej omezit na adresní rozsahy senzorové sítě.
* `DEBUG` je ve výchozím stavu vypnutý; `ALLOWED_HOSTS` omezuje, pod jakými
  doménami lze UI otevřít.

## 2.6 Aktualizace a správa

```sh
# nasazení nové verze
git pull
docker compose up --build -d      # migrace proběhnou automaticky

# zastavení (data v DB zůstávají v named volume postgres_data)
docker compose down

# záloha databáze
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB"' > lpwan_gateway.sql

# obnova na novém zařízení: nejprve jen DB, pak restore, pak zbytek
docker compose up -d db
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < lpwan_gateway.sql
docker compose up -d
```

Data PostgreSQL žijí v pojmenovaném volume `postgres_data` – přežijí
restart kontejnerů i `docker compose down`; smaže je až
`docker compose down -v`. Přenos instalace na jiné zařízení se tedy redukuje
na: nainstalovat Docker, přenést repozitář + `.env` + zálohu DB a provést
obnovu podle příkazů výše.

---

# 3. Výhled do diplomové práce

Cílem diplomové práce je **univerzální protokolová gateway** pro překlad
low-power komunikačních protokolů sítí LPWA na konvenční IoT protokoly.
Současná implementace je funkčním základem, který výstupy semestrální práce
naplňuje (jednoduchá gateway překládající zvolený protokol – UDP – na MQTT
se zasláním na centrální server ThingsBoard). Architektura byla od začátku
navrhována tak, aby se dala rozšiřovat v následujících směrech.

## 3.1 Univerzálnost protokolů

**Cíl:** volba vstupního a výstupního protokolu v profilu z širší nabídky.

Současný stav už obsahuje potřebný mechanismus – protokoly jsou výčtové
hodnoty na profilu (`DeviceProfile.InputProtocol` /
`OutputProtocol`) a pipeline `process_packet` je na konkrétním transportu
nezávislá (vstupy jen vytvářejí `PacketLog`). Rozšíření znamená doplnit
další „adaptéry" po vzoru stávajícího `engine/udp.py`:

* **vstupy:** HTTP(S) webhook (JSON s `device_id` a hex payloadem – vhodný
  pro LPWAN síťové servery, které posílají identifikátor zařízení mimo
  binární payload), CoAP, plain TCP, integrace na LoRaWAN síťové servery
  (ChirpStack, The Things Network – jejich nativní webhook/MQTT formáty),
  Sigfox callback,
* **výstupy:** HTTP(S) REST, CoAP, AMQP/Kafka pro integraci do podnikových
  sběrnic; u MQTT doplnit šablonu topicu a payloadu (per-zařízení topic,
  přímé mapování na formát telemetrie ThingsBoard bez obálky `data`).

## 3.2 Kombinace příjmu a odesílání dat po vrstvách

Rozšiřování brány bude probíhat **postupně po vrstvách**: nejprve
transportní vrstva, nad ní aplikační protokoly a nakonec datové formáty.
Které kombinace dávají smysl, není libovolné – určují to příslušné
standardy (RFC) a způsob, jakým jsou LPWA technologie postaveny. Platí
zejména tato pravidla vrstvení:

* **MQTT, HTTP/1.1, AMQP a Kafka** jsou definovány výhradně nad **TCP**
  (zabezpečení přes TLS); varianta pro UDP existuje jen jako samostatný
  protokol **MQTT-SN**.
* **CoAP** (RFC 7252) je navržen primárně nad **UDP** (zabezpečení DTLS);
  rozšíření RFC 8323 jej definuje i nad TCP/TLS a WebSockets.
* **LwM2M** běží nad CoAP, přebírá tedy jeho transporty.
* **HTTP/3** je jediná cesta, jak provozovat HTTP nad UDP (QUIC) – pro
  LPWA zařízení je však příliš těžkotonážní, uvažuje se jen na straně CMS.
* Surový **binární stream bez aplikačního protokolu** je možný jen nad
  UDP/TCP přímo (současný stav brány na UDP).

### Příjem dat (uplink: zařízení/síťový server → brána)

| Transportní vrstva | Aplikační vrstva | Datové formáty | Poznámka |
| --- | --- | --- | --- |
| UDP | – (raw datagram) | binární stream | **současný stav** |
| UDP (+DTLS) | CoAP | binární, CBOR, JSON, SenML | RFC 7252; typické pro NB-IoT |
| UDP (+DTLS) | LwM2M (nad CoAP) | TLV, SenML JSON/CBOR | správa zařízení + telemetrie |
| UDP | MQTT-SN | binární, JSON | varianta MQTT pro ne-TCP sítě |
| TCP (+TLS) | HTTP webhook | JSON (hex/Base64 payload), XML | push z LPWAN síťového serveru |
| TCP (+TLS) | MQTT (subscribe) | JSON, CBOR, binární | odběr z brokeru síťového serveru |
| TCP (+TLS) | CoAP over TCP | jako CoAP | RFC 8323 |

### Odesílání dat (brána → CMS / cílový server)

| Transportní vrstva | Aplikační vrstva | Datové formáty | Poznámka |
| --- | --- | --- | --- |
| TCP (+TLS) | MQTT (publish) | JSON, CBOR, Protobuf | **současný stav** (JSON, ThingsBoard) |
| TCP (+TLS) | HTTP REST | JSON, XML | push na API serveru |
| TCP (+TLS) | AMQP | JSON, binární | podnikové sběrnice (RabbitMQ) |
| TCP | Kafka | JSON, Avro, Protobuf | velkoobjemový sběr |
| UDP (+DTLS) | CoAP | JSON, CBOR | pro CoAP-nativní servery |

### Vazba na LPWA technologie

Volba kombinace na vstupu vyplývá z toho, jak jsou jednotlivé technologie
postaveny:

* **LoRaWAN** – zařízení nekomunikuje IP protokolem; data předává síťový
  server (ChirpStack, TTN), který integrace nabízí přes HTTP webhook nebo
  MQTT (tj. TCP kombinace z tabulky příjmu). Samotné rádiové brány používají
  Semtech UDP packet forwarder (UDP/JSON) nebo Basics Station (WebSockets/TLS).
* **NB-IoT / LTE-M** – zařízení má vlastní IP konektivitu; kvůli režii
  a spotřebě se doporučuje UDP + CoAP/LwM2M (binární či CBOR formáty),
  u LTE-M je únosné i TCP + MQTT.
* **Sigfox** – data vydává výhradně backend operátora přes HTTP callback
  (TCP + JSON s hex payloadem).

Plán implementace proto postupuje po vrstvách: ① doplnit transporty
(TCP, DTLS/TLS k stávajícímu UDP), ② nad ně aplikační protokoly
(HTTP webhook, CoAP, MQTT-SN, MQTT subscribe), ③ nakonec dekodéry
formátů (k binárnímu streamu přibudou CBOR, JSON a SenML), přičemž
profil zařízení bude nově volit trojici
*transport → aplikační protokol → formát* místo dnešní jediné hodnoty.

## 3.3 Rozšířená konfigurace datových polí a překladu binárních streamů

**Cíl:** rozšířená konfigurace datových polí.

Deklarativní model `FieldMapping` se rozšíří o další možnosti dekódování:

* little-endian pořadí bajtů, reálná čísla IEEE 754 (`float`/`double`),
* bitová pole (hodnoty kratší než bajt, příznakové registry),
* textové segmenty a pole s proměnnou délkou (TLV struktury),
* aditivní offset vedle násobitele (lineární transformace `a·x + b`),
* volitelné podmíněné parsování podle typu zprávy (první bajt jako
  diskriminátor více rozložení v rámci jednoho profilu),
* šablony výstupní zprávy (mapování klíčů, jednotky, metadata).

## 3.4 Downlink a fronta pro spící zařízení

**Cíl:** komunikace ve směru downlink s frontou pro zařízení v režimu spánku.

LPWA zařízení většinu času spí a přijímat mohou jen krátce po svém vysílání
(obdoba třídy A u LoRaWAN). Plán:

* nový model `DownlinkMessage` (zařízení, payload, priorita, expirace,
  stav *zařazeno → odesláno → potvrzeno*),
* příjem downlink požadavků z CMS (MQTT subscribe / REST API brány),
* **store-and-forward fronta:** zpráva čeká v databázi a odešle se
  v okamžiku, kdy brána od zařízení přijme uplink (otevřené přijímací
  okno) – u UDP odpovědí na zdrojovou adresu datagramu,
* zpětný překlad formátu: JSON příkaz z CMS → binární payload podle mapy
  segmentů profilu (inverze současného parseru),
* logování downlinku do stejné časové osy `PacketEvent`.

## 3.5 Cílový server pro sběr dat (ThingsBoard)

Nad rámec současného ručního nastavení výstupu na ThingsBoard:

* předpřipravený typ výstupu „ThingsBoard" (stačí zadat host + token),
* automatické zakládání zařízení v ThingsBoard přes jeho REST API při
  registraci v bráně (provisioning),
* obousměrná integrace – RPC příkazy z ThingsBoard jako zdroj downlink
  zpráv (navazuje na 3.4).

## 3.6 Provozní vlastnosti a nasazení

**Cíl:** jednoduchá nasaditelnost v serverové infrastruktuře (již splněno
Docker Compose sestavou) a produkční robustnost:

* perzistentní **retry fronta výstupu** – dnes je doručení synchronní
  a při výpadku brokeru skončí paket chybou; cílem je opakované doručování
  na pozadí s exponenciálním back-off,
* přihlašování a role ve webovém rozhraní (dnes je UI otevřené, určené pro
  provoz za reverzní proxy),
* metriky a monitoring (počty paketů, chybovost, latence doručení),
* vícenásobné instance UDP listeneru a horizontální škálování.

## 3.7 Teoretická část práce

Textová část naváže popisem běžně užívaných technologií LPWA (LoRaWAN,
Sigfox, NB-IoT, LTE-M), jejich hlavních protokolů a datových formátů
a srovnáním s konvenčními IoT protokoly (MQTT, CoAP, HTTP), z něhož vyplyne
návrh rozšířené architektury gateway dle bodů 3.1–3.6.
