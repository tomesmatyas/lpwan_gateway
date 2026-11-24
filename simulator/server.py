import html
import logging
import os
import re
import socket
import struct
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
LOGGER = logging.getLogger("lpwan-simulator")

UDP_TARGET_HOST = os.getenv("UDP_TARGET_HOST", "udp")
UDP_TARGET_PORT = int(os.getenv("UDP_TARGET_PORT", "9999"))
HTTP_PORT = int(os.getenv("SIMULATOR_HTTP_PORT", "8080"))
MAX_PACKET_BYTES = 65507
MAX_REQUEST_BYTES = 220000

PAGE = """<!doctype html>
<html lang="cs">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>LPWAN zařízení – simulátor</title>
  <style>
    :root { color-scheme: light; font-family: Inter, ui-sans-serif, system-ui, sans-serif; color: #172033; background: #f3f5fa; }
    * { box-sizing: border-box; }
    body { margin: 0; }
    header { background: #111a2e; color: white; padding: 22px max(24px, calc((100vw - 1060px) / 2)); }
    header strong { font-size: 18px; }
    main { max-width: 1060px; margin: 0 auto; padding: 44px 24px; }
    h1 { margin: 0 0 8px; font-size: clamp(28px, 4vw, 40px); }
    h2 { margin: 0 0 12px; font-size: 19px; }
    p { color: #637087; line-height: 1.65; }
    .eyebrow { color: #546be8; font-size: 12px; font-weight: 750; letter-spacing: .12em; text-transform: uppercase; }
    .card { background: white; border: 1px solid #e1e6ef; border-radius: 14px; padding: 26px; box-shadow: 0 10px 30px #1720330b; }
    .grid { display: grid; grid-template-columns: minmax(0, 1.6fr) minmax(260px, .8fr); gap: 20px; margin-top: 26px; }
    label { display: block; margin: 18px 0 7px; font-size: 14px; font-weight: 700; }
    textarea, input, select { width: 100%; border: 1px solid #d5dbe6; border-radius: 8px; padding: 12px 13px; font: inherit; }
    textarea { min-height: 155px; resize: vertical; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; line-height: 1.55; }
    input:focus, textarea:focus, select:focus { outline: 3px solid #546be82c; border-color: #546be8; }
    .help, .muted { color: #748097; font-size: 13px; }
    button { border: 0; border-radius: 8px; padding: 12px 17px; color: white; background: #4359d8; font: inherit; font-weight: 750; cursor: pointer; }
    button:hover { background: #3549c0; }
    .actions { display: flex; flex-wrap: wrap; align-items: center; gap: 14px; margin-top: 18px; }
    .notice { margin: 0 0 20px; border: 1px solid #bbebd1; background: #eefbf3; color: #145c35; border-radius: 9px; padding: 14px 16px; }
    .error { border-color: #f3c4c4; background: #fff1f1; color: #8d2929; }
    code { background: #f0f2f7; border-radius: 4px; padding: 2px 5px; overflow-wrap: anywhere; }
    .section-list { display: grid; gap: 14px; }
    .packet-section { border: 1px solid #e1e6ef; border-radius: 10px; padding: 16px; }
    .section-heading { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
    .section-heading h3 { margin: 0; font-size: 15px; }
    .packet-section label { margin-top: 12px; }
    .packet-section textarea { min-height: 84px; }
    .section-preview, .packet-preview { display: block; min-height: 42px; margin-top: 8px; padding: 12px; border-radius: 8px; background: #f0f2f7; font: 13px/1.6 ui-monospace, SFMono-Regular, Menlo, monospace; overflow-wrap: anywhere; white-space: pre-wrap; }
    .packet-preview { min-height: 72px; }
    .section-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; margin: 14px 0 22px; }
    .button-secondary { color: #3549c0; background: #eef0ff; }
    .button-secondary:hover { background: #e0e4ff; }
    .button-remove { padding: 7px 10px; color: #8d2929; background: #fff1f1; font-size: 13px; }
    .button-remove:hover { background: #fce1e1; }
    .invalid { color: #8d2929; }
    ul { padding-left: 19px; color: #637087; line-height: 1.8; }
    .endpoint { font-size: 14px; }
    footer { margin-top: 22px; color: #748097; font-size: 12px; }
    @media (max-width: 720px) { .grid { grid-template-columns: 1fr; } main { padding-top: 30px; } .card { padding: 20px; } }
  </style>
</head>
<body>
  <header><strong>LPWAN Gateway <span style="color:#9eafff">/ simulátor zařízení</span></strong></header>
  <main>
    <p class="eyebrow">Vývojový nástroj</p>
    <h1>Odešli testovací paket</h1>
    <p>Simulátor odešle zadané bajty jako jeden UDP datagram do LPWAN Gateway. Přijímač paket uloží, dekóduje podle profilu zařízení a výsledek najdeš v logu.</p>
    {notice}
    <div class="grid">
      <section class="card">
        <h2>Sestavení paketu</h2>
        <p class="muted">Přidej pojmenované sekce a pro každou zvol kódování: text UTF-8, uint8 nebo uint16 Big Endian. Hodnoty uint se odesílají jako surové binární bajty.</p>
        <form method="post" action="/">
          <div id="section-list" class="section-list">{sections_html}</div>
          <div class="section-actions">
            <button type="button" class="button-secondary" id="add-section">+ Přidat sekci</button>
            <span class="muted">Názvy sekcí slouží jen pro orientaci a do paketu se neposílají.</span>
          </div>
          <label for="packet-preview">Výsledná HEX zpráva</label>
          <output id="packet-preview" class="packet-preview" aria-live="polite">{packet_hex}</output>
          <div id="packet-size" class="help">Maximálně 65 507 bajtů.</div>
          <div class="actions">
            <button type="submit" id="send-packet">Odeslat přes UDP</button>
            <span class="muted">Každé kliknutí odešle jeden datagram.</span>
          </div>
        </form>
      </section>
      <aside class="card">
        <p class="eyebrow">Cíl přenosu</p>
        <h2>UDP listener gateway</h2>
        <p class="endpoint"><code>{target}</code></p>
        <ul>
          <li>Datagram odchází ze simulátoru na interní Docker adresu gateway.</li>
          <li>UDP nepotvrzuje zpracování; zelená zpráva potvrzuje jen odeslání z kontejneru.</li>
          <li>Stav, rozparsované hodnoty a případné chyby zkontroluj v části <strong>Logy</strong> gateway.</li>
        </ul>
        <p class="muted">Před odesláním nastav profil se segmentem ID zařízení, zaregistruj zařízení a případně nakonfiguruj MQTT výstup profilu.</p>
      </aside>
    </div>
    <footer>Testovací nástroj je určen pro lokální vývoj a posílá pouze pakety, které zadáš.</footer>
  </main>
  <template id="section-template">
    <section class="packet-section">
      <div class="section-heading">
        <h3 data-section-number></h3>
        <button type="button" class="button-remove remove-section">Odebrat</button>
      </div>
      <label>Název sekce</label>
      <input name="section_name" type="text" maxlength="80" placeholder="např. ID zařízení">
      <label>Kódování hodnoty</label>
      <select name="section_encoding">
        <option value="uint8">8bitové číslo (uint8)</option>
        <option value="uint16">16bitové číslo (uint16, Big Endian)</option>
        <option value="text">Text (UTF-8)</option>
      </select>
      <label>Hodnota sekce</label>
      <textarea name="section_text" maxlength="65507" placeholder="např. 25"></textarea>
      <div class="help encoding-help">uint8: celé číslo 0–255, zabere 1 bajt.</div>
      <div class="help">HEX sekce:</div>
      <output class="section-preview" aria-live="polite">—</output>
    </section>
  </template>
  <script>
    const sectionList = document.getElementById("section-list");
    const sectionTemplate = document.getElementById("section-template");
    const packetPreview = document.getElementById("packet-preview");
    const packetSize = document.getElementById("packet-size");
    const sendButton = document.getElementById("send-packet");

    function updatePacketPreview() {
      const sections = [...sectionList.querySelectorAll(".packet-section")];
      const packetParts = [];
      let totalBytes = 0;
      let invalid = false;
      sections.forEach((section, index) => {
        section.querySelector("[data-section-number]").textContent = `Sekce ${index + 1}`;
        const textInput = section.querySelector('[name="section_text"]');
        const encodingInput = section.querySelector('[name="section_encoding"]');
        const preview = section.querySelector(".section-preview");
        const text = textInput.value;
        const encoding = encodingInput.value;
        const help = section.querySelector(".encoding-help");
        const formats = {
          uint8: ["uint8: celé číslo 0–255, zabere 1 bajt.", "např. 25"],
          uint16: ["uint16 Big Endian: celé číslo 0–65535, zabere 2 bajty.", "např. 25"],
          text: ["Text se převádí do UTF-8 bajtů.", "např. Ahoj"],
        };
        help.textContent = formats[encoding][0];
        textInput.placeholder = formats[encoding][1];
        if (!text) {
          preview.textContent = "Napiš data této sekce.";
          preview.classList.add("invalid");
          invalid = true;
          return;
        }
        let bytes;
        if (encoding === "uint8" || encoding === "uint16") {
          const value = Number(text);
          const maximum = encoding === "uint8" ? 255 : 65535;
          if (!/^[0-9]+$/.test(text) || !Number.isSafeInteger(value) || value > maximum) {
            preview.textContent = encoding === "uint8"
              ? "Zadej celé číslo 0–255."
              : "Zadej celé číslo 0–65535.";
            preview.classList.add("invalid");
            invalid = true;
            return;
          }
          bytes = encoding === "uint8"
            ? [value]
            : [(value >> 8) & 0xff, value & 0xff];
        } else {
          bytes = new TextEncoder().encode(text);
        }
        const formatted = Array.from(
          bytes,
          (byte) => byte.toString(16).padStart(2, "0").toUpperCase(),
        ).join(" ");
        const byteCount = bytes.length;
        preview.textContent = formatted;
        preview.classList.remove("invalid");
        packetParts.push(formatted);
        totalBytes += byteCount;
      });

      const tooLong = totalBytes > 65507;
      packetPreview.textContent = packetParts.length ? packetParts.join(" ") : "—";
      packetSize.textContent = tooLong
        ? `Paket má ${totalBytes} bajtů; limit UDP je 65 507 bajtů.`
        : `${totalBytes} ${totalBytes === 1 ? "bajt" : totalBytes >= 2 && totalBytes <= 4 ? "bajty" : "bajtů"} celkem (max. 65 507).`;
      packetSize.classList.toggle("invalid", tooLong);
      sendButton.disabled = invalid || tooLong || totalBytes === 0;
    }

    function addSection(name = "", value = "") {
      const section = sectionTemplate.content.firstElementChild.cloneNode(true);
      section.querySelector('[name="section_name"]').value = name;
      section.querySelector('[name="section_text"]').value = value;
      section.querySelector(".remove-section").addEventListener("click", () => {
        if (sectionList.children.length > 1) {
          section.remove();
          updatePacketPreview();
        }
      });
      section.querySelectorAll("input, textarea, select").forEach((input) => {
        input.addEventListener("input", updatePacketPreview);
        input.addEventListener("change", updatePacketPreview);
      });
      sectionList.append(section);
      updatePacketPreview();
    }

    document.getElementById("add-section").addEventListener("click", () => addSection());
    document.querySelectorAll("#section-list .packet-section").forEach((section) => {
      section.querySelector(".remove-section").addEventListener("click", () => {
        if (sectionList.children.length > 1) {
          section.remove();
          updatePacketPreview();
        }
      });
      section.querySelectorAll("input, textarea, select").forEach((input) => {
        input.addEventListener("input", updatePacketPreview);
        input.addEventListener("change", updatePacketPreview);
      });
    });
    updatePacketPreview();
  </script>
</body>
</html>
"""


def compose_packet_sections(
    names: list[str],
    values: list[str],
    encodings: list[str] | None = None,
) -> tuple[list[dict[str, str]], bytes]:
    if not values:
        raise ValueError("Přidej alespoň jednu sekci do paketu.")
    if len(names) != len(values):
        raise ValueError("Názvy sekcí neodpovídají jejich obsahu.")
    if encodings is None:
        encodings = ["text"] * len(values)
    if len(encodings) != len(values):
        raise ValueError("Kódování sekcí neodpovídá jejich obsahu.")

    sections = []
    packet_parts = []
    total_bytes = 0
    for index, (name, value, encoding) in enumerate(
        zip(names, values, encodings),
        start=1,
    ):
        if not value:
            raise ValueError(f"Sekce {index}: napiš data sekce.")
        try:
            if encoding == "uint8":
                if not re.fullmatch(r"[0-9]+", value):
                    raise ValueError("hodnota musí být celé číslo")
                section_bytes = struct.pack("B", int(value))
            elif encoding == "uint16":
                if not re.fullmatch(r"[0-9]+", value):
                    raise ValueError("hodnota musí být celé číslo")
                section_bytes = struct.pack(">H", int(value))
            elif encoding == "text":
                section_bytes = value.encode("utf-8")
            else:
                raise ValueError(f"Sekce {index}: neznámé kódování {encoding}.")
        except (ValueError, struct.error) as exc:
            raise ValueError(
                f"Sekce {index}: hodnota „{value}“ není platná pro {encoding}."
            ) from exc
        total_bytes += len(section_bytes)
        if total_bytes > MAX_PACKET_BYTES:
            raise ValueError(f"Paket je příliš dlouhý; maximum je {MAX_PACKET_BYTES} bajtů.")
        sections.append(
            {
                "name": name.strip() or f"Sekce {index}",
                "value": value,
                "encoding": encoding,
            }
        )
        packet_parts.append(section_bytes)
    return sections, b"".join(packet_parts)


def send_udp_packet(packet: bytes) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp_socket:
        return udp_socket.sendto(packet, (UDP_TARGET_HOST, UDP_TARGET_PORT))


class SimulatorHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self._respond(sections=[{"name": "Sekce 1", "value": ""}])

    def do_POST(self):
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._respond("Neplatná délka požadavku.", error=True, status=400)
            return

        if content_length <= 0 or content_length > MAX_REQUEST_BYTES:
            self._respond("Požadavek je prázdný nebo příliš velký.", error=True, status=413)
            return

        fields = parse_qs(
            self.rfile.read(content_length).decode("utf-8", errors="replace"),
            keep_blank_values=True,
        )
        section_names = fields.get("section_name", [])
        section_values = fields.get("section_text", [])
        section_encodings = fields.get("section_encoding", [])
        try:
            sections, packet = compose_packet_sections(
                section_names,
                section_values,
                section_encodings,
            )
            sent_bytes = send_udp_packet(packet)
        except ValueError as exc:
            if not section_values:
                sections = [{"name": "Sekce 1", "value": ""}]
            else:
                sections = [
                    {
                        "name": section_names[index] if index < len(section_names) else "",
                        "value": value,
                        "encoding": section_encodings[index] if index < len(section_encodings) else "uint8",
                    }
                    for index, value in enumerate(section_values)
                ]
            self._respond(str(exc), sections=sections, error=True, status=400)
            return
        except OSError:
            LOGGER.exception("Odeslání UDP datagramu na %s:%s selhalo", UDP_TARGET_HOST, UDP_TARGET_PORT)
            self._respond(
                "UDP datagram se nepodařilo odeslat. Zkontroluj stav služby gateway.",
                sections=sections,
                packet_hex=packet.hex(" ").upper(),
                error=True,
                status=502,
            )
            return

        LOGGER.info(
            "UDP datagram odeslán: %s bajtů na %s:%s",
            sent_bytes,
            UDP_TARGET_HOST,
            UDP_TARGET_PORT,
        )
        self._respond(
            f"Odesláno {sent_bytes} bajtů na {UDP_TARGET_HOST}:{UDP_TARGET_PORT}. "
            "Ověř přijetí a výsledek na stránce Logy gateway.",
            sections=sections,
            packet_hex=packet.hex(" ").upper(),
        )

    def _respond(self, notice="", *, sections=None, packet_hex="", error=False, status=200):
        notice_html = ""
        if notice:
            notice_html = (
                f'<div class="notice{" error" if error else ""}" role="status">'
                f"{html.escape(notice)}</div>"
            )
        if sections is None:
            sections = [{"name": "Sekce 1", "value": ""}]
        sections_html = "".join(
            (
                '<section class="packet-section">'
                '<div class="section-heading">'
                f'<h3 data-section-number>Sekce {index}</h3>'
                '<button type="button" class="button-remove remove-section">Odebrat</button>'
                "</div>"
                "<label>Název sekce</label>"
                f'<input name="section_name" type="text" maxlength="80" placeholder="např. ID zařízení" '
                f'value="{html.escape(section["name"], quote=True)}">'
                "<label>Kódování hodnoty</label>"
                '<select name="section_encoding">'
                f'<option value="uint8"{" selected" if section.get("encoding", "uint8") == "uint8" else ""}>8bitové číslo (uint8)</option>'
                f'<option value="uint16"{" selected" if section.get("encoding", "uint8") == "uint16" else ""}>16bitové číslo (uint16, Big Endian)</option>'
                f'<option value="text"{" selected" if section.get("encoding", "uint8") == "text" else ""}>Text (UTF-8)</option>'
                "</select>"
                "<label>Hodnota sekce</label>"
                f'<textarea name="section_text" maxlength="65507" placeholder="např. teplota 25">'
                f'{html.escape(section["value"])}</textarea>'
                f'<div class="help encoding-help">{html.escape(section.get("encoding", "uint8"))}</div>'
                '<div class="help">HEX sekce:</div>'
                '<output class="section-preview" aria-live="polite">—</output>'
                "</section>"
            )
            for index, section in enumerate(sections, start=1)
        )
        page = (
            PAGE.replace("{notice}", notice_html)
            .replace("{sections_html}", sections_html)
            .replace("{packet_hex}", html.escape(packet_hex))
            .replace("{target}", html.escape(f"{UDP_TARGET_HOST}:{UDP_TARGET_PORT}"))
            .encode("utf-8")
        )
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
            "form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
        )
        self.end_headers()
        self.wfile.write(page)

    def log_message(self, format_string, *args):
        LOGGER.info("%s - %s", self.client_address[0], format_string % args)


if __name__ == "__main__":
    server = ThreadingHTTPServer(("0.0.0.0", HTTP_PORT), SimulatorHandler)
    LOGGER.info(
        "LPWAN simulátor naslouchá na 0.0.0.0:%s; UDP cíl %s:%s",
        HTTP_PORT,
        UDP_TARGET_HOST,
        UDP_TARGET_PORT,
    )
    server.serve_forever()
