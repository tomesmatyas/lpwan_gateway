# 1. Chytrá brána

Chytrá brána (LPWAN Gateway) je softwarová brána, která propojuje svět
jednoduchých LPWAN senzorů se světem nadřazených systémů (CMS – Central
Management System dodavatele). Řeší tři zásadní problémy integrace IoT
zařízení:

1. **Protokolová nekompatibilita** – senzory typicky posílají data úspornými
   transportními protokoly (UDP datagramy, případně HTTP webhook ze síťového
   serveru LPWAN operátora), zatímco nadřazené systémy očekávají standardní
   integrační protokoly, typicky MQTT.
2. **Formátová nekompatibilita** – senzory kvůli úspoře energie a přenosového
   pásma posílají surová binární data (např. 3 bajty: `01 0A FF`), zatímco CMS
   očekává strukturovaná, pojmenovaná data v JSON
   (např. `{"temperature": 21.5}`).
3. **Správa a diagnostika** – bez brány není vidět, co ze senzorů reálně
   chodí, zda se data podařilo dekódovat a zda byla doručena dál. Brána proto
   každý paket loguje včetně kompletní časové osy zpracování.

Brána je postavena na frameworku **Django** (Python), data ukládá do
**PostgreSQL** a celé řešení běží jako sada **Docker** kontejnerů. Součástí
projektu je i **webový simulátor LPWAN zařízení**, kterým lze celý řetězec
předvést bez fyzického hardwaru.

## 1.1 Základní model / Architektura

Základní tok dat: **senzor → brána → CMS dodavatele**. Brána na vstupu přijme
paket vstupním protokolem (UDP / HTTP webhook) ve vstupním datovém formátu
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
        WH["HTTP webhook<br>POST /api/webhook/<br><i>api/views.py</i>"]
        PIPE["Zpracování paketu<br>identifikace zařízení → profil<br><i>engine/processing.py</i>"]
        PARSE["Překlad datového formátu<br>binární payload → JSON<br><i>engine/parser.py</i>"]
        OUT["MQTT publisher<br>výstupní protokol MQTT<br><i>engine/mqtt.py</i>"]
        DB[("PostgreSQL<br>konfigurace + log paketů")]
        UI["Webové UI<br>profily · zařízení · logy"]
    end

    CMS["CMS dodavatele<br>(MQTT broker / odběratel)"]

    S1 -- "UDP datagram" --> UDP
    S1 -- "JSON webhook" --> WH
    SIM -- "UDP datagram" --> UDP
    UDP --> PIPE
    WH --> PIPE
    PIPE --> PARSE --> OUT
    OUT -- "MQTT publish (JSON)" --> CMS
    PIPE <--> DB
    UI <--> DB
```

Klíčovým konfiguračním prvkem je **profil zařízení**
([`DeviceProfile`](../api/models.py)). Profil určuje:

* **vstupní protokol** (UDP / HTTP webhook) a **výstupní protokol** (MQTT),
* **rozložení binárního payloadu** – posloupnost segmentů
  ([`FieldMapping`](../api/models.py)),
* **parametry MQTT výstupu** ([`MQTTOutput`](../api/models.py)) – broker,
  port, topic, QoS, přihlašovací údaje, TLS.

Každé fyzické **zařízení** ([`Device`](../api/models.py)) je přiřazeno právě
jednomu profilu. Každý přijatý paket se zapíše do logu
([`PacketLog`](../api/models.py)) a každá fáze jeho zpracování vytvoří
událost ([`PacketEvent`](../api/models.py)) – vzniká tak kompletní auditní
stopa od příjmu po doručení.

Nasazení tvoří čtyři kontejnery ([docker-compose.yml](../docker-compose.yml)):
`db` (PostgreSQL), `web` (UI + webhook, Gunicorn), `udp` (UDP listener) a
`simulator` (simulátor LPWAN zařízení).

## 1.2 Protokolový překlad

Brána překládá mezi vstupními transportními protokoly senzorů a výstupním
integračním protokolem CMS. Který protokol se pro dané zařízení použije,
určuje jeho profil – brána tedy může současně obsluhovat UDP senzory
i webhooky z LPWAN síťového serveru.

**Vstupní protokoly:**

* **UDP** – samostatná služba ([`udp_listener`](../engine/management/commands/udp_listener.py))
  naslouchá na portu `9999` (konfigurovatelné proměnnou `UDP_PORT`). Přijatý
  datagram ([`process_datagram`](../engine/udp.py)) se nejprve zaloguje a poté
  brána podle segmentu „ID zařízení" definovaného v UDP profilech vyčte
  identifikátor přímo z binárních dat a dohledá registrované zařízení.
* **HTTP webhook** – endpoint `POST /api/webhook/`
  ([`WebhookView`](../api/views.py)) přijímá JSON
  `{"device_id": "...", "payload_hex": "..."}`. Identifikátor zařízení zde
  přichází mimo payload (posílá jej síťový server), proto se v payloadu
  segment ID přeskakuje.

**Výstupní protokol:**

* **MQTT** – po úspěšném dekódování brána publikuje zprávu na broker
  nakonfigurovaný u profilu ([`publish_packet`](../engine/mqtt.py)).
  Podporováno je přihlášení jménem/heslem, TLS a QoS 0–2; doručení se
  ověřuje potvrzením publikace, jinak je paket označen chybou.

Celý překlad řídí funkce [`process_packet`](../engine/processing.py), která
paket provede fázemi *příjem → identifikace zařízení → parsování → výstup*
a zároveň kontroluje, že vstupní protokol paketu odpovídá protokolu profilu.
Výsledek každé fáze se ukládá jako `PacketEvent`, takže v UI je u každého
paketu vidět, kde a proč se zpracování případně zastavilo.

## 1.3 Překlad datového formátu

Vstupním formátem je **surový binární payload** (v logu zobrazovaný jako HEX),
výstupním formátem **JSON s pojmenovanými klíči**. Překlad je deklarativní –
nedefinuje se kódem, ale **mapou segmentů** profilu
([`FieldMapping`](../api/models.py)).

Každý segment má:

| Parametr | Význam |
| --- | --- |
| úloha segmentu | `ID zařízení` / `měřená hodnota` / `ignorovat (rezervováno)` |
| název segmentu | klíč ve výstupním JSON (např. `temperature`) |
| délka (bajty) | kolik bajtů segment zabírá; offsety navazují automaticky |
| číselný typ | `unsigned int` / `signed int` (big-endian, dvojkový doplněk) |
| násobitel | dekadický koeficient pro převod na fyzikální jednotku |

Dekódování provádí [`parse_payload`](../engine/parser.py): z payloadu vyřízne
bajty segmentu, interpretuje je jako big-endian celé číslo (se znaménkem či
bez) a vynásobí násobitelem – výpočet probíhá v typu `Decimal`, aby nedošlo
ke ztrátě přesnosti. Například payload `FF 9C 64` s mapou
*teplota (2 B, signed, ×0,1)* + *vlhkost (1 B, unsigned, ×1)* se přeloží na:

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
s popisem příčiny.

## 1.4 Uživatelské rozhraní

UI je webová aplikace (Django šablony + Bootstrap) v češtině. Hlavní části:

* **Přehled (dashboard)** – počty profilů, zařízení a paketů + poslední
  pakety ([dashboard.html](../api/templates/dashboard.html)).
* **Logy** – posledních 50 paketů s plným HEX payloadem, dekódovanými
  hodnotami, stavem (*Přijato / Parsováno / Zpracováno / Chyba*) a rozbalitelnou
  časovou osou událostí zpracování ([logs.html](../api/templates/logs.html)).
* **Simulátor** – webový formulář simulátoru LPWAN zařízení je dostupný i
  přímo z menu brány přes reverzní proxy `/simulator/`; umožňuje poskládat
  paket ze sekcí (UTF-8 text / `uint8` / `uint16`), zobrazit jeho HEX náhled
  a odeslat jej na UDP vstup brány.
* **Administrace** – standardní Django admin pro servisní zásahy.

### 1.4.1 Tvorba zařízení

Stránka **Zařízení** (`/devices/`, [`devices_view`](../api/views.py)) slouží
k registraci zařízení formulářem [`DeviceForm`](../api/forms.py): název,
**ID zařízení**, volitelně MAC adresa a výběr **profilu**. U UDP profilů musí
ID odpovídat lowercase HEX hodnotě, kterou brána vyčte ze segmentu
„ID zařízení" v payloadu – podle ní se příchozí datagramy párují na
zařízení. Zařízení lze upravovat a mazat (s potvrzením); pakety neznámých
zařízení se přesto logují, aby bylo možné diagnostikovat chybnou registraci.

### 1.4.2 Nastavení komunikačního rozhraní

Na detailu profilu (`/parsing/profiles/<id>/`,
[`parsing_profile_view`](../api/views.py)) se nastavuje komunikační rozhraní
daného typu zařízení:

* **Vstupní a výstupní protokol** ([`ProfileProtocolForm`](../api/forms.py)) –
  UDP nebo HTTP webhook na vstupu, MQTT na výstupu. U webhooku UI zobrazuje
  cílovou adresu endpointu, u UDP číslo portu.
* **MQTT výstup** ([`MQTTOutputForm`](../api/forms.py)) – zapnutí/vypnutí
  výstupu, adresa a port brokeru, topic, QoS (0–2), uživatelské jméno, heslo
  (uložené heslo se znovu nezobrazuje) a TLS. Každý profil má vlastní
  nezávislou konfiguraci, takže různé typy zařízení mohou publikovat na různé
  brokery či topicy.

### 1.4.3 Mapování datových formátů a klíčů

Třetí sekcí detailu profilu je **editor rozložení segmentů**
([segment_editor.html](../api/templates/segment_editor.html),
[`LayoutSegmentFormSet`](../api/forms.py)). Uživatel skládá payload jako
posloupnost řádků-segmentů; u každého volí úlohu, název (klíč ve výstupním
JSON), délku v bajtech, číselný typ a násobitel. Offsety se dopočítávají
automaticky z pořadí a délek segmentů, takže nelze vytvořit překrývající se
mapování. Validace vynucuje **právě jeden segment „ID zařízení"** v profilu
a vyplněný název u každé měřené hodnoty. Tím je definován kompletní překlad
*binární payload → pojmenované klíče JSON* popsaný v kapitole 1.3.

---

## Ukázkový scénář prezentace

1. V **Profilech zařízení** vytvoř profil, nastav vstup *UDP*, výstup *MQTT*
   a rozložení: `ID zařízení` (2 B) + `temperature` (2 B, signed, ×0,1).
2. V **Zařízeních** zaregistruj zařízení s ID odpovídajícím prvním dvěma
   bajtům payloadu (lowercase hex).
3. V **Simulátoru** poskládej paket (sekce `uint16` s ID + `uint16`
   s hodnotou) a odešli jej.
4. V **Lozích** ukaž přijatý paket: HEX payload, dekódovanou teplotu, stav
   a časovou osu *příjem → identifikace → parsování → MQTT výstup*.
