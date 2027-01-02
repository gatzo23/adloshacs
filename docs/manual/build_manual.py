#!/usr/bin/env python3
"""
Generates docs/Adlos_HACS_Anleitung.pdf for the Adlos Home Assistant HACS
integration (v3.2.4) using screenshots from docs/manual/screenshots/ and
headless Google Chrome (--print-to-pdf).
"""
import base64
import io
import shutil
import subprocess
from pathlib import Path
from PIL import Image

MANUAL_DIR = Path(__file__).resolve().parent
DOCS_DIR = MANUAL_DIR.parent
REPO_ROOT = DOCS_DIR.parent
SHOTS_DIR = MANUAL_DIR / "screenshots"
BRAND_ICON = REPO_ROOT / "custom_components" / "adlos" / "brand" / "icon@2x.png"
OUT_HTML = MANUAL_DIR / "manual.html"
OUT_PDF = DOCS_DIR / "Adlos_HACS_Anleitung.pdf"


def _find_chrome() -> str:
    for candidate in (
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
    ):
        if Path(candidate).exists():
            return candidate
    found = shutil.which("google-chrome") or shutil.which("chromium")
    if found:
        return found
    raise FileNotFoundError("Google Chrome / Chromium binary not found for PDF generation")


VERSION = "v3.6.1"
DATE_STR = "Januar 2027"


def img_uri_path(p: Path, max_width: int = 720) -> str:
    im = Image.open(p)
    if im.size[0] > max_width:
        nh = int(im.size[1] * max_width / im.size[0])
        im = im.resize((max_width, nh), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def img_uri(filename: str, max_width: int = 720) -> str:
    return img_uri_path(SHOTS_DIR / filename, max_width)


def phone_pair(file1: str, cap1: str, file2: str, cap2: str, max_h: str = "102mm") -> str:
    return f"""
    <div class="phone-row">
      <figure class="phone-card">
        <div class="phone-frame"><img src="{img_uri(file1, 620)}" alt="{cap1}" style="max-height:{max_h};"></div>
        <figcaption>{cap1}</figcaption>
      </figure>
      <figure class="phone-card">
        <div class="phone-frame"><img src="{img_uri(file2, 620)}" alt="{cap2}" style="max-height:{max_h};"></div>
        <figcaption>{cap2}</figcaption>
      </figure>
    </div>
    """


ARCH_SVG = """
<svg viewBox="0 0 820 198" xmlns="http://www.w3.org/2000/svg" style="width:100%;height:auto;display:block;">
  <defs>
    <marker id="ah" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="#0284c7"/>
    </marker>
  </defs>
  <rect x="10" y="18" width="235" height="162" rx="14" fill="#f0f9ff" stroke="#0284c7" stroke-width="1.8"/>
  <text x="127" y="44" text-anchor="middle" font-size="12.5" font-weight="700" fill="#075985">Home Assistant + Adlos HACS</text>
  <text x="24" y="70" font-size="10" fill="#1e293b">• notify.adlos &amp; adlos.send_message</text>
  <text x="24" y="88" font-size="10" fill="#1e293b">• Live-Kamera-Snapshots &amp; Bilder</text>
  <text x="24" y="106" font-size="10" fill="#1e293b">• Bevorzugte Assist-Pipeline (STT/TTS)</text>
  <text x="24" y="124" font-size="10" fill="#1e293b">• 5 fertige Blueprints &amp; Urgent-Alarme</text>
  <text x="24" y="142" font-size="10" fill="#1e293b">• Event: adlos_message_received</text>
  <text x="24" y="160" font-size="9.5" fill="#0369a1" font-weight="700">Lokal im Heimnetz (kein Port offen!)</text>

  <line x1="250" y1="99" x2="314" y2="99" stroke="#0284c7" stroke-width="2.2" marker-start="url(#ah)" marker-end="url(#ah)"/>
  <text x="282" y="86" text-anchor="middle" font-size="9.5" font-weight="700" fill="#0369a1">HTTPS / SSE</text>
  <text x="282" y="116" text-anchor="middle" font-size="9" fill="#475569">AES-256-GCM</text>

  <rect x="320" y="38" width="185" height="122" rx="14" fill="#f8fafc" stroke="#64748b" stroke-width="1.6"/>
  <text x="412" y="66" text-anchor="middle" font-size="12" font-weight="700" fill="#0f172a">Ephemeres Relay</text>
  <text x="412" y="86" text-anchor="middle" font-size="9.8" fill="#334155">PocketBase (Zero-Knowledge)</text>
  <text x="412" y="105" text-anchor="middle" font-size="9.8" fill="#334155">Kein VPN · Kein DynDNS</text>
  <text x="412" y="124" text-anchor="middle" font-size="9.8" fill="#334155">Sofort-Löschung nach Abruf</text>
  <text x="412" y="143" text-anchor="middle" font-size="9.8" fill="#0284c7" font-weight="700">FCM Push (1–2 s)</text>

  <line x1="510" y1="99" x2="574" y2="99" stroke="#0284c7" stroke-width="2.2" marker-start="url(#ah)" marker-end="url(#ah)"/>
  <text x="542" y="86" text-anchor="middle" font-size="9.5" font-weight="700" fill="#0369a1">E2EE v2</text>
  <text x="542" y="116" text-anchor="middle" font-size="9" fill="#475569">Push + Chat</text>

  <rect x="580" y="18" width="230" height="162" rx="14" fill="#f0fdf4" stroke="#16a34a" stroke-width="1.8"/>
  <text x="695" y="44" text-anchor="middle" font-size="12.5" font-weight="700" fill="#166534">Adlos App (Familie)</text>
  <text x="594" y="70" font-size="10" fill="#1e293b">• 3-Sekunden-QR-Kopplung</text>
  <text x="594" y="88" font-size="10" fill="#1e293b">• Smart-Home-Chat wie ein Kontakt</text>
  <text x="594" y="106" font-size="10" fill="#1e293b">• Walkie-Talkie Sprachbefehle</text>
  <text x="594" y="124" font-size="10" fill="#1e293b">• Kamera-Bilder &amp; Autoplay-Audio</text>
  <text x="594" y="142" font-size="10" fill="#1e293b">• Urgent-Alarm (Rauch/Wasser)</text>
  <text x="594" y="160" font-size="9.5" fill="#15803d" font-weight="700">Android · iOS · Web · Desktop</text>
</svg>
"""

CSS = """
@page {
  size: A4 portrait;
  margin: 15.5mm 15mm 16mm 15mm;
  @top-left {
    content: "Adlos für Home Assistant (HACS) – Benutzerhandbuch";
    font-family: system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif;
    font-size: 8pt;
    color: #64748b;
  }
  @top-right {
    content: "Version """ + VERSION + """";
    font-family: system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif;
    font-size: 8pt;
    color: #64748b;
  }
  @bottom-left {
    content: "github.com/gatzo23/adloshacs · Home Assistant HACS · AES-256-GCM";
    font-family: system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif;
    font-size: 8pt;
    color: #94a3b8;
  }
  @bottom-right {
    content: "Seite " counter(page) " von " counter(pages);
    font-family: system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif;
    font-size: 8pt;
    font-weight: 600;
    color: #475569;
  }
}
@page :first {
  margin: 0;
  @top-left { content: none; }
  @top-right { content: none; }
  @bottom-left { content: none; }
  @bottom-right { content: none; }
}
* { box-sizing: border-box; }
body {
  margin: 0;
  font-family: system-ui, -apple-system, 'Segoe UI', Roboto, 'Noto Sans', sans-serif;
  font-size: 9.3pt;
  line-height: 1.46;
  color: #1e293b;
  background: #ffffff;
}
.cover {
  height: 297mm;
  width: 210mm;
  padding: 22mm 20mm 20mm 20mm;
  background: linear-gradient(155deg, #0c192c 0%, #075985 52%, #0284c7 100%);
  color: #ffffff;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  page-break-after: always;
}
.cover-top { display: flex; align-items: center; justify-content: space-between; }
.cover-badge {
  display: inline-block;
  padding: 5px 14px;
  border-radius: 999px;
  background: rgba(255,255,255,0.16);
  border: 1px solid rgba(255,255,255,0.3);
  font-size: 9pt;
  font-weight: 700;
  letter-spacing: 0.04em;
  text-transform: uppercase;
}
.cover-icon {
  width: 56px; height: 56px; border-radius: 14px;
  background: #fff; padding: 4px;
  box-shadow: 0 8px 20px rgba(0,0,0,0.35);
}
.cover h1 { font-size: 30pt; line-height: 1.12; margin: 10mm 0 4mm; font-weight: 800; letter-spacing: -0.02em; }
.cover-sub { font-size: 12pt; line-height: 1.48; color: #e0f2fe; max-width: 164mm; margin: 0 0 8mm; }
.cover-hero {
  display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px;
  align-items: center; margin: 2mm 0 8mm;
}
.cover-phone {
  background: #0f172a; border: 2px solid rgba(255,255,255,0.24);
  border-radius: 14px; padding: 4px; box-shadow: 0 12px 28px rgba(0,0,0,0.38);
}
.cover-phone img { width: 100%; height: auto; display: block; border-radius: 10px; max-height: 108mm; object-fit: cover; object-position: top; }
.cover-pillars { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
.cover-pillar {
  background: rgba(255,255,255,0.11); border: 1px solid rgba(255,255,255,0.22);
  border-radius: 9px; padding: 8px 10px; font-size: 8.5pt; line-height: 1.35;
}
.cover-pillar strong { display: block; font-size: 9.3pt; margin-bottom: 2px; color: #fff; }
.cover-footer {
  display: flex; justify-content: space-between; align-items: flex-end;
  border-top: 1px solid rgba(255,255,255,0.22); padding-top: 5mm;
  font-size: 8.8pt; color: #bae6fd;
}
.cover code {
  background: rgba(255,255,255,0.18);
  color: #ffffff;
  border-color: rgba(255,255,255,0.28);
}
.page-break { page-break-before: always; }
h1.ch {
  font-size: 16.8pt; color: #0f172a; margin: 0 0 3.2mm; padding-bottom: 2mm;
  border-bottom: 2.5px solid #0284c7; letter-spacing: -0.015em; page-break-after: avoid;
}
.ch-num { color: #0284c7; font-weight: 800; margin-right: 6px; }
h2 { font-size: 11.4pt; color: #0369a1; margin: 4.2mm 0 1.8mm; page-break-after: avoid; }
h3 { font-size: 10pt; color: #0f172a; margin: 3.2mm 0 1.2mm; page-break-after: avoid; }
p { margin: 0 0 2.2mm; }
ul, ol { margin: 0 0 2.5mm; padding-left: 5.2mm; }
li { margin-bottom: 1mm; }
code {
  font-family: ui-monospace, 'SFMono-Regular', Menlo, Consolas, monospace;
  font-size: 8.4pt; background: #f1f5f9; color: #0f172a;
  padding: 1px 4px; border-radius: 4px; border: 1px solid #e2e8f0;
}
pre {
  background: #0f172a; color: #f8fafc; padding: 3mm 4mm; border-radius: 7px;
  font-family: ui-monospace, 'SFMono-Regular', Menlo, Consolas, monospace;
  font-size: 8pt; line-height: 1.42; margin: 2mm 0 3mm; page-break-inside: avoid;
}
pre code { background: transparent; color: inherit; padding: 0; border: none; }
.toc-grid { display: grid; grid-template-columns: 1fr; gap: 2.2mm; margin-top: 3mm; }
.toc-item {
  display: flex; align-items: baseline; gap: 3mm; padding: 2.4mm 3.5mm;
  border-radius: 7px; background: #f8fafc; border: 1px solid #e2e8f0; page-break-inside: avoid;
}
.toc-num {
  width: 24px; height: 24px; border-radius: 6px; background: #0284c7; color: #fff;
  font-weight: 700; font-size: 9pt; display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0;
}
.toc-title { font-weight: 700; color: #0f172a; font-size: 10pt; }
.toc-desc { color: #64748b; font-size: 8.7pt; margin-top: 1px; }
.phone-row { display: grid; grid-template-columns: repeat(2, 1fr); gap: 5mm; margin: 3mm 0 3.8mm; page-break-inside: avoid; }
.phone-card { margin: 0; background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 10px; padding: 2.5mm; text-align: center; }
.phone-frame { display: inline-block; background: #0f172a; padding: 3px; border-radius: 12px; box-shadow: 0 4px 14px rgba(15,23,42,0.18); }
.phone-frame img { display: block; width: auto; max-width: 100%; border-radius: 9px; object-fit: contain; }
.phone-card figcaption { margin-top: 2mm; font-size: 8.2pt; color: #475569; font-weight: 600; }
.diagram-box { margin: 2.8mm 0 3.6mm; padding: 2.5mm; background: #fff; border: 1px solid #cbd5e1; border-radius: 9px; page-break-inside: avoid; }
.callout { padding: 3mm 4mm; border-radius: 7px; margin: 2.8mm 0 3.4mm; border-left: 4px solid #0284c7; background: #f0f9ff; font-size: 9pt; page-break-inside: avoid; }
.callout.tip { border-left-color: #16a34a; background: #f0fdf4; }
.callout.warn { border-left-color: #d97706; background: #fffbeb; }
.callout > strong:first-child { display: block; margin-bottom: 1mm; color: #0f172a; }
.card-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 3mm; margin: 2.8mm 0 3.6mm; }
.mini-card { border: 1px solid #e2e8f0; border-radius: 8px; padding: 2.8mm 3.4mm; background: #f8fafc; page-break-inside: avoid; }
.mini-card h4 { margin: 0 0 1mm; font-size: 9.5pt; color: #0369a1; }
.mini-card p { margin: 0; font-size: 8.7pt; color: #334155; }
table { width: 100%; border-collapse: collapse; margin: 2.5mm 0 3.6mm; font-size: 8.6pt; page-break-inside: avoid; }
thead th { background: #0369a1; color: #fff; font-weight: 700; text-align: left; padding: 2.2mm 2.8mm; }
tbody td { padding: 1.9mm 2.8mm; border-bottom: 1px solid #e2e8f0; vertical-align: top; }
tbody tr:nth-child(even) { background: #f8fafc; }
.split-chat { display: grid; grid-template-columns: 1.18fr 0.82fr; gap: 4mm; align-items: start; margin: 1.5mm 0 2mm; }
.split-chat table { margin: 1.5mm 0 1.5mm; font-size: 8.2pt; }
.split-chat table td, .split-chat table th { padding: 1.3mm 2mm; }
"""

HTML = f"""<!doctype html>
<html lang="de">
<head>
  <meta charset="utf-8">
  <title>Adlos für Home Assistant (HACS) – Benutzerhandbuch ({VERSION})</title>
  <style>{CSS}</style>
</head>
<body>

<!-- ==================== DECKBLATT ==================== -->
<section class="cover">
  <div>
    <div class="cover-top">
      <span class="cover-badge">Home Assistant HACS · {VERSION}</span>
      <img class="cover-icon" src="{img_uri_path(BRAND_ICON, 256)}" alt="Adlos Logo">
    </div>
    <h1>Adlos für Home Assistant<br>Anleitung (HACS)</h1>
    <p class="cover-sub">
      Dein Smart Home als Ende-zu-Ende-verschlüsselter Kontakt in der Adlos App:
      3-Sekunden-QR-Kopplung ohne Port-Forwarding, Live-Kamera-Snapshots, Urgent-TTS-Alarme,
      Walkie-Talkie Voice-to-Assist und 5 fertige Automatisierungs-Blueprints.
    </p>
    <div class="cover-hero">
      <div class="cover-phone"><img src="{img_uri('15_home_assistant_hacs_store.png', 480)}" alt="HACS Store"></div>
      <div class="cover-phone"><img src="{img_uri('13_home_assistant_hacs_qr.png', 480)}" alt="QR Kopplung"></div>
      <div class="cover-phone"><img src="{img_uri('02_home_assistant_chat.png', 480)}" alt="Home Assistant Chat"></div>
    </div>
    <div class="cover-pillars">
      <div class="cover-pillar">
        <strong>📱 3-Sekunden-QR-Pairing</strong>
        QR-Code in Home Assistant scannen – kein VPN, kein DynDNS, kein offener Router-Port nötig.
      </div>
      <div class="cover-pillar">
        <strong>🎙️ Walkie-Talkie Assist</strong>
        Sprich ins Handy → STT (Whisper) → Assist → verschlüsselte Sprachantwort per TTS zurück.
      </div>
      <div class="cover-pillar">
        <strong>🚨 Snapshots &amp; Alarme</strong>
        Live-Kamerabilder, Autoplay-Durchsagen, Alarm-Stream (<code>urgent: true</code>) &amp; 5 Blueprints.
      </div>
    </div>
  </div>
  <div class="cover-footer">
    <div>
      <strong>Repository:</strong> github.com/gatzo23/adloshacs<br>
      <strong>Domain:</strong> <code>adlos</code> · <code>notify.adlos</code> · <code>adlos.send_message</code>
    </div>
    <div style="text-align:right;">
      <strong>Stand:</strong> {DATE_STR}<br>
      <strong>Integrations-Version:</strong> {VERSION}
    </div>
  </div>
</section>

<!-- ==================== INHALTSVERZEICHNIS ==================== -->
<h1 class="ch"><span class="ch-num">0</span>Inhaltsverzeichnis</h1>
<p>Dieses Handbuch führt dich vollständig durch Installation, Kopplung, Dienste, Sprachsteuerung, Blueprints und eigene Automatisierungen mit <strong>Adlos für Home Assistant (HACS)</strong>.</p>
<div class="toc-grid">
  <div class="toc-item"><span class="toc-num">1</span><div><div class="toc-title">Überblick &amp; Funktionsweise</div><div class="toc-desc">Wie Home Assistant sicher, lokal und ohne VPN mit deiner Adlos App kommuniziert</div></div></div>
  <div class="toc-item"><span class="toc-num">2</span><div><div class="toc-title">Installation über HACS &amp; Manuelle Installation</div><div class="toc-desc">Repository hinzufügen, Integration installieren und Home Assistant neu starten</div></div></div>
  <div class="toc-item"><span class="toc-num">3</span><div><div class="toc-title">QR-Code-Kopplung, Familienmitglieder &amp; Entitäten</div><div class="toc-desc">Erster Scan, weitere Smartphones hinzufügen, Entitäten &amp; Kontakte zurücksetzen</div></div></div>
  <div class="toc-item"><span class="toc-num">4</span><div><div class="toc-title">Benachrichtigungen, Kamera-Snapshots &amp; TTS-Audio</div><div class="toc-desc">Alle Parameter von adlos.send_message &amp; notify.adlos inkl. kopierbarer YAML-Beispiele</div></div></div>
  <div class="toc-item"><span class="toc-num">5</span><div><div class="toc-title">Bidirektionaler Assist-Chat &amp; Voice-to-Assist</div><div class="toc-desc">Smart Home per Text oder Sprachnachricht steuern (bevorzugte Assist-Pipeline ab v3.2.3)</div></div></div>
  <div class="toc-item"><span class="toc-num">6</span><div><div class="toc-title">Die 5 fertigen Home-Assistant-Blueprints</div><div class="toc-desc">Türklingel, Rauch-/Wasseralarm, Waschmaschine, Einbruchsalarm &amp; Morgen-Briefing</div></div></div>
  <div class="toc-item"><span class="toc-num">7</span><div><div class="toc-title">Eigene Automatisierungen mit adlos_message_received</div><div class="toc-desc">Auf eingehende Chat- und Sprachnachrichten flexibel mit HA-Triggern reagieren</div></div></div>
  <div class="toc-item"><span class="toc-num">8</span><div><div class="toc-title">Sicherheit (AES-256-GCM v2), Updates &amp; Fehlerbehebung</div><div class="toc-desc">Verschlüsselungsstandard, HACS-Updates und schnelle Lösungen für häufige Fragen</div></div></div>
</div>

<!-- ==================== KAPITEL 1 ==================== -->
<div class="page-break"></div>
<h1 class="ch"><span class="ch-num">1</span>Überblick &amp; Funktionsweise</h1>
<p>
  Die native HACS-Integration <strong>adloshacs</strong> verbindet dein lokales <strong>Home Assistant</strong> direkt und
  Ende-zu-Ende-verschlüsselt mit deiner <strong>Adlos App</strong>. Home Assistant erscheint in deiner Chat-Liste wie ein normaler
  Kontakt – schickt dir Benachrichtigungen, Live-Kamerabilder und Sprachdurchsagen und nimmt im Gegenzug deine Text- und Sprachbefehle entgegen.
</p>
<div class="diagram-box">{ARCH_SVG}</div>

<div class="card-grid">
  <div class="mini-card">
    <h4>🔒 AES-256-GCM (v2) Ende-zu-Ende</h4>
    <p>Alle Texte, Kamera-Bilder und Sprachnachrichten werden lokal in Home Assistant mit dem ausgehandelten Raumschlüssel verschlüsselt (inkl. abwärtskompatiblem v1-CBC-Support).</p>
  </div>
  <div class="mini-card">
    <h4>🌐 Kein VPN &amp; keine offenen Ports</h4>
    <p>Home Assistant verbindet sich ausschließlich ausgehend über HTTPS/SSE mit dem ephemeren PocketBase-Relay. Dein Router bleibt komplett geschlossen.</p>
  </div>
  <div class="mini-card">
    <h4>⚡ Sofortiger Zero-Knowledge-Push</h4>
    <p>Wichtige Alarme und Kamera-Snapshots wecken dein Smartphone über FCM-Wecksignale innerhalb von 1–2 Sekunden – ohne Klartext-Inhalte an Google.</p>
  </div>
  <div class="mini-card">
    <h4>🎙️ Vollwertiges Walkie-Talkie</h4>
    <p>Sprachnachrichten aus Adlos werden automatisch auf 16 kHz Mono PCM normalisiert, an deine bevorzugte Home Assistant Assist-Pipeline (STT + Conversation + TTS) übergeben und als Sprachantwort zurückgesendet.</p>
  </div>
</div>

<!-- ==================== KAPITEL 2 ==================== -->
<div class="page-break"></div>
<h1 class="ch"><span class="ch-num">2</span>Installation über HACS &amp; Manuelle Installation</h1>

<h2>2.1 Installation über HACS (empfohlen)</h2>
<ol>
  <li>Öffne in Home Assistant in der Seitenleiste <strong>HACS</strong>.</li>
  <li>Tippe oben rechts auf das <strong>Drei-Punkte-Menü (⋮) → Benutzerdefinierte Repositories</strong>.</li>
  <li>Füge als Repository-URL <code>https://github.com/gatzo23/adloshacs</code> ein und wähle als Kategorie <strong>Integration</strong>.</li>
  <li>Suche in HACS nach <strong>Adlos</strong> (Abb. 1), öffne den Eintrag und klicke auf <strong>Herunterladen</strong>.</li>
  <li><strong>Starte Home Assistant vollständig neu</strong>, damit die neue Integration geladen wird.</li>
  <li>Gehe anschließend zu <strong>Einstellungen → Geräte &amp; Dienste → Integration hinzufügen</strong>, suche nach <strong>Adlos</strong> und richte den Eintrag ein (Abb. 2).</li>
</ol>

{phone_pair("15_home_assistant_hacs_store.png", "Abb. 1: Adlos Integration in HACS suchen und herunterladen.", "12_home_assistant_hacs.png", "Abb. 2: Installierte Adlos-Integration unter Einstellungen → Geräte & Dienste.", "104mm")}

<h2>2.2 Manuelle Installation (ohne HACS)</h2>
<p>
  Kopiere den Ordner <code>custom_components/adlos</code> aus dem GitHub-Repository direkt in dein Home-Assistant-Konfigurationsverzeichnis
  unter <code>/config/custom_components/adlos</code> und starte Home Assistant neu.
</p>

<!-- ==================== KAPITEL 3 ==================== -->
<div class="page-break"></div>
<h1 class="ch"><span class="ch-num">3</span>QR-Code-Kopplung, Familienmitglieder &amp; Entitäten</h1>

<h2>3.1 Ersteinrichtung &amp; QR-Code scannen</h2>
<ol>
  <li>Beim Hinzufügen der Integration bestätigst du die <strong>PocketBase Server-URL</strong> (Standard-Relay oder dein eigener Server) sowie den gewünschten <strong>Bot-Namen</strong> (Standard: <code>Home Assistant</code>).</li>
  <li>Im nächsten Schritt zeigt Home Assistant sofort deinen persönlichen <strong>Kopplungs-QR-Code</strong> (Abb. 3).</li>
  <li>Öffne die <strong>Adlos App</strong> auf deinem Smartphone, tippe auf <strong>Kontakt hinzufügen → QR-Code scannen</strong> und scanne den Code.</li>
  <li>Der verschlüsselte Handshake erfolgt automatisch – ab <strong>v3.2.4</strong> ist der gekoppelte Nutzer sofort im Arbeitsspeicher aktiv (ohne Neustart!) und kann direkt Benachrichtigungen empfangen und chatten.</li>
</ol>

{phone_pair("13_home_assistant_hacs_qr.png", "Abb. 3: Adlos Einstellungen & Kopplungs-QR-Code (jederzeit über „Konfigurieren“ erneut abrufbar).", "14_home_assistant_hacs_entities.png", "Abb. 4: Automatisch angelegte Entitäten: notify.adlos, personenbezogene Notify-Entität & Kopplungs-QR-Code.", "104mm")}

<h2>3.2 Weitere Smartphones koppeln &amp; Entitäten</h2>
<ul>
  <li><strong>Weitere Familienmitglieder hinzufügen:</strong> Öffne jederzeit <strong>Einstellungen → Geräte &amp; Dienste → Adlos → Konfigurieren (⚙️)</strong> oder zeige die Entität <code>image.adlos_kopplungs_qr_code</code> auf einem Dashboard an. Jedes weitere Smartphone scannt einfach denselben QR-Code.</li>
  <li><strong>Automatische Entitäten:</strong>
    <ul>
      <li><code>notify.adlos</code> – sendet an alle gekoppelten Kontakte (oder gezielt per <code>target</code>).</li>
      <li><code>notify.adlos_&lt;name&gt;</code> – pro gekoppelter Person eine eigene Benachrichtigungs-Entität (z. B. <code>notify.adlos_kai</code>).</li>
      <li><code>image.adlos_kopplungs_qr_code</code> – zeigt den aktuellen Kopplungs-QR-Code als Bild-Entität an.</li>
    </ul>
  </li>
  <li><strong>Kontakte zurücksetzen:</strong> Über den Haken <em>„Gekoppelte Kontakte zurücksetzen / leeren“</em> im Konfigurationsdialog (Abb. 3) entfernst du bei Bedarf alle bisherigen Kopplungen sauber.</li>
</ul>

<!-- ==================== KAPITEL 4 ==================== -->
<div class="page-break"></div>
<h1 class="ch"><span class="ch-num">4</span>Benachrichtigungen, Kamera-Snapshots &amp; TTS</h1>
<p>
  In Automatisierungen und Skripten stehen dir zwei Wege zur Verfügung: die moderne Aktion <strong><code>adlos.send_message</code></strong>
  (empfohlen, bietet alle Felder direkt im visuellen Editor mit Entity-Auswahl) sowie der klassische Dienst <strong><code>notify.adlos</code></strong>.
</p>

<div class="split-chat">
  <div>
    <h2 style="margin-top:0;">Parameter von <code>adlos.send_message</code></h2>
    <table>
      <thead><tr><th style="width:30%;">Feld</th><th>Beschreibung</th></tr></thead>
      <tbody>
        <tr><td><code>message</code></td><td>Haupttext der Nachricht</td></tr>
        <tr><td><code>title</code></td><td>Optionale Überschrift</td></tr>
        <tr><td><code>target</code></td><td>Name (<code>Kai</code>), Kontakt-ID oder <code>room:&lt;Name&gt;</code>; leer = an alle</td></tr>
        <tr><td><code>camera</code></td><td>Kamera-Entität (z. B. <code>camera.haustuer</code>) für automatischen Live-Snapshot</td></tr>
        <tr><td><code>image</code></td><td>Lokaler Bildpfad (<code>/config/www/...</code>) oder Bild-URL</td></tr>
        <tr><td><code>audio</code></td><td><strong>Freitext für automatisches TTS</strong>, lokaler Audio-Pfad oder Audio-URL</td></tr>
        <tr><td><code>autoplay</code></td><td><code>true</code>/Template: spielt Audio bei Ankunft in Adlos sofort ab</td></tr>
        <tr><td><code>urgent</code></td><td><code>true</code>: Alarm-Modus (aktiviert Autoplay &amp; Alarm-Audiostream)</td></tr>
        <tr><td><code>tts_entity</code> / <code>language</code></td><td>Optionale Überschreibung von TTS-Entität (z. B. <code>tts.piper</code>) &amp; Sprache (<code>de-DE</code>)</td></tr>
      </tbody>
    </table>
  </div>
  <div>
    <figure class="phone-card" style="margin-top:0;">
      <div class="phone-frame"><img src="{img_uri('02_home_assistant_chat.png', 520)}" alt="Home Assistant Chat mit Kamera-Snapshot" style="max-height:94mm;"></div>
      <figcaption>Abb. 5: Verschlüsselter Live-Kamera-Snapshot und Statusmeldungen direkt im Adlos-Chat.</figcaption>
    </figure>
  </div>
</div>

<h2>Praxis-Beispiele für Automatisierungen (YAML)</h2>
<h3>1. Kamera-Schnappschuss + Text + automatische TTS-Sprachansage kombiniert</h3>
<pre><code>action: adlos.send_message
data:
  title: "Bewegung im Büro"
  message: "Es wurde eine Person im Büro erkannt."
  camera: camera.buerokamera
  audio: "Hallo, im Büro wurde gerade Bewegung erkannt."
  autoplay: true
  target: "Kai"</code></pre>

<div class="card-grid" style="margin-top:2mm;">
  <div>
    <h3>2. Kritischer Alarm (<code>urgent: true</code>)</h3>
<pre style="margin-top:1.2mm;"><code>action: adlos.send_message
data:
  title: "🚨 RAUCHMELDER ALARM"
  message: "Rauchmelder im Flur!"
  audio: "Achtung! Rauch im Flur!"
  urgent: true</code></pre>
  </div>
  <div>
    <h3>3. Klassisch via <code>notify.adlos</code></h3>
<pre style="margin-top:1.2mm;"><code>action: notify.adlos
data:
  title: "Haustür"
  message: "Es hat geklingelt!"
  data:
    camera: camera.haustuer</code></pre>
  </div>
</div>

<!-- ==================== KAPITEL 5 ==================== -->
<div class="page-break"></div>
<h1 class="ch"><span class="ch-num">5</span>Bidirektionaler Assist-Chat &amp; Voice-to-Assist</h1>
<p>
  Du kannst Home Assistant im Adlos-Chat jederzeit direkt schreiben oder eine Sprachnachricht einsprechen – dein Smartphone wird so
  zum Ende-zu-Ende-verschlüsselten <strong>Walkie-Talkie für dein ganzes Haus</strong>:
</p>

<div class="card-grid">
  <div class="mini-card">
    <h4>💬 Text-Chat mit Assist</h4>
    <p>Schreibe z. B. <em>„Schalte das Wohnzimmerlicht aus“</em>, <em>„Wie warm ist es im Garten?“</em> oder <em>„Stelle die Heizung im Bad auf 22 Grad“</em>. Adlos leitet den Text an deinen bevorzugten Home-Assistant-Conversation-Agent weiter und sendet die Antwort verschlüsselt zurück.</p>
  </div>
  <div class="mini-card">
    <h4>🎙️ Voice-to-Assist (Walkie-Talkie)</h4>
    <p>Nimm im Home-Assistant-Chat einfach eine Sprachnachricht auf. <code>adloshacs</code> entschlüsselt das Audio, normalisiert es sauber auf 16 kHz Mono PCM, transkribiert es per STT (z. B. Whisper / Faster-Whisper), führt den Befehl über Assist aus und sendet die Antwort per TTS als <strong>verschlüsselte Sprachnachricht mit Autoplay</strong> zurück.</p>
  </div>
</div>

<h2>Bevorzugte Assist-Pipeline (seit v3.2.3)</h2>
<p>
  Seit Version <strong>v3.2.3</strong> nutzt die Integration automatisch deine in Home Assistant unter
  <strong>Einstellungen → Sprachassistenten</strong> als <em>bevorzugt (Stern)</em> markierte Assist-Pipeline – inklusive dem dort
  hinterlegten STT-Dienst, Conversation-Agent (z. B. lokales LLM / OpenAI / Gemini / HA Assist) und der konfigurierten TTS-Stimme.
  Ist kein TTS-Dienst eingerichtet, liefert die Integration automatisch eine saubere Textantwort als Fallback.
</p>

<div class="callout tip">
  <strong>💡 Tipp für schnelle Sprachantworten</strong>
  Wenn du lokal <strong>Whisper</strong> (STT) und <strong>Piper</strong> (TTS) in deiner bevorzugten Assist-Pipeline konfigurierst,
  funktioniert die gesamte Sprachsteuerung zu 100 % lokal ohne Cloud-Dienste.
</div>

<!-- ==================== KAPITEL 6 ==================== -->
<div class="page-break"></div>
<h1 class="ch"><span class="ch-num">6</span>RSS-Nachrichten-Headlines &amp; die 6 fertigen Blueprints</h1>
<h2>6.1 RSS-Nachrichten direkt über Home Assistant (<code>adlos.send_news</code>, seit v3.3.0)</h2>
<p>
  Mit dem Dienst <strong><code>adlos.send_news</code></strong> ruft Home Assistant ausgewählte RSS/Atom-Feeds
  (<em>Top-Meldungen, Deutschland, Welt, Technik, Wirtschaft, Wissenschaft, Sport, Kultur</em> sowie beliebige eigene Feed-URLs)
  direkt ab und sendet anklickbare Überschriften (<code>[Überschrift](URL)</code> für Adlos ≥ 1.0.30 oder Überschrift + Link)
  Ende-zu-Ende verschlüsselt an dein Smartphone. Durch <code>only_new: true</code> werden bereits gesendete Artikel automatisch
  übersprungen; mit <code>read_aloud</code> + <code>autoplay</code> liest Adlos die Headlines per TTS vor – z. B. nur wenn du zu Hause bist:
</p>
<pre><code>action: adlos.send_news
data:
  title: "🗞️ Nachrichten-Briefing"
  categories: [deutschland, welt, technik]
  max_items: 3
  only_new: true
  link_format: markdown
  target: "Kai"
  read_aloud: "{{{{ is_state('person.kai', 'home') }}}}"
  autoplay: "{{{{ is_state('person.kai', 'home') }}}}"</code></pre>

<h2>6.2 Persönlicher Kontext-Assistent &amp; Chat-Befehle (seit v3.4.0)</h2>
<p>
  Seit <strong>v3.4.0</strong> bringt <code>adloshacs</code> einen kompletten persönlichen Assistenten mit:
  <strong><code>adlos.send_smart</code></strong> wählt automatisch anhand von Zuhause-/Schreibtisch-Status und Ruhezeit
  den besten Kanal (unterwegs stiller Text, zu Hause/Schreibtisch TTS mit Autoplay, nachts Warteschlange via
  <code>adlos.flush_queue</code>, bei <code>priority: urgent</code> sofort Alarm-TTS).
  <strong><code>adlos.send_briefing</code></strong> vereint Wetter+Kleidungstipp, heutige Kalendertermine, offene To-Dos/Erinnerungen,
  Ruhezeit-Warteschlange und anklickbare RSS-News in einer kompakten Ansage.
  Direkt im Adlos-Chat (Text oder Sprache) versteht der Assistent u. a.:
  <em>„Erinnere mich am Schreibtisch an …“</em>, <em>„Erinnere mich zu Hause an …“</em>, <em>„Erinnere mich beim Gehen an …“</em>,
  <em>„Briefing“</em>, <em>„Hausstatus“</em>, <em>„News Technik“</em>, <em>„Was habe ich verpasst?“</em> und <em>„Erledigt“</em>.
  Bei mehrdeutigen Fragen wie <em>„Welche Neuigkeiten gibt es?“</em> oder <em>„Erinnere mich an die Steuer“</em> fragt
  Adlos seit <strong>v3.6.0</strong> kontextbasiert zurück (z. B. <em>„Nachrichten, im Haus oder beides?“</em>) und führt
  deine kurze Folgeantwort direkt aus. Über die Option <em>KI-Agent / Conversation-Entität</em> (seit <strong>v3.6.1</strong>)
  lässt sich gezielt jeder in Home Assistant eingerichtete KI-Agent (z. B. Gemini, Claude, ChatGPT oder lokales LLM) wählen.
</p>

<h2>6.3 Die 10 fertigen Home-Assistant-Blueprints</h2>
<p>
  Im Ordner <code>blueprints/automation/adlos/</code> liefert <code>adloshacs</code> zehn sofort einsatzbereite
  Automatisierungs-Vorlagen mit. Du importierst sie direkt über <strong>Einstellungen → Automatisierungen &amp; Szenen → Blueprints → Blueprint importieren</strong>
  mit der jeweiligen GitHub-URL:
</p>

<table>
  <thead><tr><th style="width:33%;">Blueprint-Datei</th><th>Einsatzzweck &amp; Besonderheiten</th></tr></thead>
  <tbody>
    <tr><td><code>doorbell_camera_snapshot.yaml</code></td><td><strong>🔔 Türklingel / Bewegung:</strong> Sendet beim Klingeln oder bei Bewegungserkennung automatisch einen verschlüsselten Live-Kamera-Snapshot inkl. Textbenachrichtigung an deine Adlos App.</td></tr>
    <tr><td><code>critical_alarm_urgent_tts.yaml</code></td><td><strong>🚨 Kritischer Alarm (Rauch/Wasser):</strong> Reagiert auf Rauch-, Wasser- oder CO-Melder und verschickt eine dringende Nachricht mit <code>urgent: true</code> + automatischer TTS-Alarmansage.</td></tr>
    <tr><td><code>appliance_finished.yaml</code></td><td><strong>🧺 Waschmaschine / Trockner fertig:</strong> Überwacht eine smarte Steckdose (Watt-Leistungssensor) und meldet zuverlässig nach Unterschreiten der Schwelle, dass die Wäsche fertig ist.</td></tr>
    <tr><td><code>away_intrusion_alert.yaml</code></td><td><strong>🛡️ Abwesenheits- / Einbruchsalarm:</strong> Löst nur aus, wenn niemand zu Hause ist – schickt sofort Kamera-Snapshot, Rauminfo und optionalen Urgent-TTS-Alarm.</td></tr>
    <tr><td><code>morning_home_briefing.yaml</code></td><td><strong>☀️ Morgendliches Haus-Briefing:</strong> Sendet zur gewünschten Uhrzeit eine kompakte Tagesübersicht mit Wetter, offenen Fenstern/Türen und schwachen Batterie-Sensoren.</td></tr>
    <tr><td><code>news_briefing.yaml</code></td><td><strong>🗞️ RSS-Nachrichten-Briefing (Zeit oder Schreibtisch-Präsenz):</strong> Holt gewählte RSS-Kategorien und sendet anklickbare Überschriften – zeitgesteuert oder bei Präsenz an Werktagen, unterwegs nur als Text und zu Hause automatisch per TTS vorgelesen.</td></tr>
    <tr><td><code>desk_start_briefing.yaml</code></td><td><strong>🧠 Schreibtisch-Start Briefing:</strong> Liest beim Hinsetzen an Werktagen Wetter+Kleidungstipp, heutige Termine, offene Aufgaben/Erinnerungen, Nacht-Meldungen und RSS-Headlines vor.</td></tr>
    <tr><td><code>context_reminders.yaml</code></td><td><strong>📌 Situations-Erinnerungen:</strong> Liefert per Sprache/Chat gespeicherte Erinnerungen exakt bei Ankunft zu Hause, am Schreibtisch, beim Gehen oder abends aus.</td></tr>
    <tr><td><code>departure_door_check.yaml</code></td><td><strong>🚪 Abfahrts- &amp; Tür-Check:</strong> Warnt 20 Min. vor Terminen oder beim Öffnen der Haustür vor offenen Fenstern, Regen/Kälte und erinnert an „beim Gehen“-Notizen.</td></tr>
    <tr><td><code>evening_trash_check.yaml</code></td><td><strong>🌙 Abend- &amp; Müll-Wächter:</strong> Meldet abends Müllkalender, offene Fenster und Lichter – durch Antwort „erledigt“ im Adlos-Chat sofort quittierbar.</td></tr>
  </tbody>
</table>

<!-- ==================== KAPITEL 7 ==================== -->
<h1 class="ch" style="margin-top:7mm;"><span class="ch-num">7</span>Eigene Automatisierungen mit <code>adlos_message_received</code></h1>
<p>
  Zusätzlich zu Assist feuert die Integration bei jeder eingehenden Text- oder transkribierten Sprachnachricht automatisch das
  Home-Assistant-Event <strong><code>adlos_message_received</code></strong>. Damit kannst du beliebige eigene Chat-Befehle
  (z. B. <code>!garage</code>, <code>!gastwlan</code> oder <code>!status</code>) per Automatisierung auslösen:
</p>

<pre><code># Event-Datenstruktur von adlos_message_received:
{{
  "user_id": "&lt;ADLOS_KONTAKT_ID&gt;",
  "user_name": "Kai",
  "room": "&lt;RAUM_ID&gt;",
  "text": "!status",
  "is_voice": false
}}</code></pre>

<pre><code># Beispiel-Automatisierung: Auf "!status" mit Haustür-Snapshot antworten
trigger:
  - trigger: event
    event_type: adlos_message_received
    event_data:
      text: "!status"
action:
  - action: adlos.send_message
    data:
      target: "{{{{ trigger.event.data.user_name }}}}"
      message: "Alles in Ordnung – Außentemperatur: {{{{ states('sensor.aussentemperatur') }}}} °C"
      camera: camera.haustuer</code></pre>

<!-- ==================== KAPITEL 8 ==================== -->
<div class="page-break"></div>
<h1 class="ch"><span class="ch-num">8</span>Sicherheit (AES-256-GCM v2), Updates &amp; FAQ</h1>

<h2>8.1 Sicherheitsarchitektur</h2>
<ul>
  <li><strong>Authentifizierte Verschlüsselung (v2):</strong> Seit v3.1.0 verschlüsselt <code>adloshacs</code> sämtliche Nachrichten, Bilder und Audiodateien mit <strong>AES-256-GCM</strong> (inkl. Legacy-v1-Kompatibilität für ältere Clients).</li>
  <li><strong>Ephemerer Transport:</strong> Eingehende Nachrichten und Handshakes werden unmittelbar nach der Verarbeitung vom PocketBase-Relay gelöscht.</li>
  <li><strong>Keine Portfreigaben nötig:</strong> Da Home Assistant selbst aktiv über HTTPS/SSE beim Relay lauscht, bleibt dein lokales Netzwerk vollständig von außen unsichtbar.</li>
</ul>

<h2>8.2 Aktualisierung über HACS</h2>
<p>
  Neue Versionen von <code>adloshacs</code> werden automatisch als GitHub-Release veröffentlicht und erscheinen direkt als
  Update-Hinweis in <strong>HACS</strong>. Klicke dort einfach auf <strong>Aktualisieren</strong> und starte Home Assistant neu –
  alle gekoppelten Kontakte und Schlüssel bleiben dabei vollständig erhalten.
</p>

<h2>8.3 Häufige Fragen &amp; Fehlerbehebung (FAQ)</h2>
<table>
  <thead><tr><th style="width:36%;">Frage / Symptom</th><th>Lösung</th></tr></thead>
  <tbody>
    <tr><td><strong>Nach QR-Scan kommen noch keine Nachrichten an</strong></td><td>Prüfe unter <em>Einstellungen → Geräte &amp; Dienste → Adlos → Konfigurieren</em>, ob <em>Aktuell gekoppelte Kontakte</em> ≥ 1 ist. Seit v3.2.4 wird der Kontakt sofort nach dem Handshake ohne Neustart aktiv.</td></tr>
    <tr><td><strong>Sprachnachrichten werden nicht verstanden</strong></td><td>Prüfe unter <em>Einstellungen → Sprachassistenten</em>, ob deine bevorzugte Assist-Pipeline eine funktionierende STT-Engine (z. B. Whisper) enthält.</td></tr>
    <tr><td><strong>Keine Sprachantwort, sondern nur Text</strong></td><td>Wähle in deiner bevorzugten Assist-Pipeline eine TTS-Entität (z. B. Piper oder HA Cloud) aus – ohne TTS sendet <code>adloshacs</code> automatisch Text als Fallback.</td></tr>
    <tr><td><strong>Kamera-Snapshot bleibt leer</strong></td><td>Prüfe, ob die angegebene Entität (z. B. <code>camera.haustuer</code>) in Home Assistant ein Live-Bild liefert und korrekt geschrieben ist.</td></tr>
    <tr><td><strong>Neues Smartphone oder Re-Pairing nötig</strong></td><td>Scanne den QR-Code aus <em>Konfigurieren</em> erneut. Bei Schlüsselkonflikten aktiviere einmalig <em>„Gekoppelte Kontakte zurücksetzen“</em> und scanne danach frisch.</td></tr>
  </tbody>
</table>

<div class="callout">
  <strong>📌 Hinweis zur Aktualität dieser Anleitung</strong>
  Dieses Handbuch wird parallel zu jeder Änderung an <strong>adloshacs</strong> gepflegt und aktualisiert.
  Die jeweils aktuelle Fassung findest du immer im GitHub-Repository unter <code>docs/Adlos_HACS_Anleitung.pdf</code>.
</div>

</body>
</html>
"""


def main():
    OUT_HTML.write_text(HTML, encoding="utf-8")
    try:
        cmd = [
            _find_chrome(),
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--no-pdf-header-footer",
            f"--print-to-pdf={OUT_PDF}",
            OUT_HTML.as_uri(),
        ]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=60)
        if res.returncode != 0 or not OUT_PDF.exists():
            raise RuntimeError(f"PDF build failed: {res.stderr}")
        print(f"✅ Built {OUT_PDF} ({OUT_PDF.stat().st_size // 1024} KB)")
    finally:
        if OUT_HTML.exists():
            OUT_HTML.unlink()


if __name__ == "__main__":
    main()
