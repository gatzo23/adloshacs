# Adlos Integration für Home Assistant (HACS) 🎯

Die native **Adlos** Integration für Home Assistant verbindet dein Smart Home direkt und Ende-zu-Ende verschlüsselt (E2EE) mit deiner **Adlos App**.

> 📘 **Ausführliche Anleitung (PDF mit Screenshots):** [**`docs/Adlos_HACS_Anleitung.pdf`**](./docs/Adlos_HACS_Anleitung.pdf)

Home Assistant verhält sich dabei für dich exakt wie ein normaler menschlicher Adlos-Kontakt:
- 📱 **QR-Code Pairing in 3 Sekunden**: In Home Assistant wird ein QR-Code angezeigt. In der Adlos-App einfach auf *Kontakt hinzufügen -> QR-Code scannen* tippen.
- 🤝 **Automatischer Handshake**: Die App und Home Assistant tauschen automatisch über die zentrale PocketBase-Relay-Instanz den symmetrischen E2EE-Schlüssel aus.
- ⚡ **Sofortiger FCM-Push**: Nachrichten und Schnappschüsse wecken dein Smartphone auch im tiefsten Schlaf innerhalb von 1–2 Sekunden zuverlässig auf.
- 💬 **Bidirektionaler Chat & 🎙️ Voice-to-Assist (Walkie-Talkie fürs Haus)**: Schreibe oder sprich Home Assistant im Adlos-Chat Befehle (*„Schalte das Wohnzimmerlicht aus“* oder *„Wie warm ist es draußen?“*). Sprachnachrichten werden über Home Assistant STT (z. B. Whisper) transkribiert, an Assist übergeben und per TTS als verschlüsselte Sprachantwort (oder Text-Fallback) zurückgesendet!
- 🧹 **Ephemeral Relay**: Nachrichten und Handshake-Datensätze werden sofort nach Empfang gelöscht – keine dauerhafte Speicherung auf dem Relay-Server.
- 🔒 **Ende-zu-Ende-Verschlüsselung**: Nachrichten und Medien werden vor der Übertragung lokal mit authentifiziertem **AES-256-GCM (v2)** verschlüsselt (inkl. Legacy-v1-Kompatibilität).
- 🧠 **Persönlicher Kontext-Assistent (neu ab v3.4.0)**: Kontextbewusster Versand (`adlos.send_smart` mit Ruhezeit-Warteschlange), komplettes Schreibtisch-Briefing (`adlos.send_briefing` mit Wetter+Tipp, Kalender, To-Dos & RSS-News), Situations-Erinnerungen (*„Erinnere mich am Schreibtisch an…“*) und direkte Chat-/Sprach-Schnellbefehle (`news`, `briefing`, `status`, `erledigt`, `verpasst`).
- 🧩 **10 fertige Home-Assistant-Blueprints**: Direkt importierbar für Türklingel/Kamera, Rauch-/Wasseralarm mit `urgent: true` + TTS, Waschmaschine fertig, Einbruchsalarm, morgendliches Haus-Briefing, RSS-News-Briefing, Schreibtisch-Start-Briefing, Situations-Erinnerungen, Abfahrts-/Tür-Check und Abend-/Müll-Wächter mit Chat-Quittierung.

---

## 🚀 Installation

### Über HACS (Empfohlen)
1. Öffne **HACS** in deiner Home Assistant Instanz.
2. Klicke oben rechts auf die 3 Punkte -> **Benutzerdefinierte Repositories**.
3. Füge die URL dieses Repositories hinzu (Kategorie: **Integration**).
4. Suche nach **Adlos** und klicke auf **Herunterladen**.
5. Starte Home Assistant neu.

### Manuelle Installation
Kopiere den Ordner `custom_components/adlos` in dein Home Assistant Verzeichnis `/config/custom_components/adlos` und starte Home Assistant neu.

---

## ⚡ Einrichtung & QR-Code Kopplung

1. Gehe in Home Assistant zu **Einstellungen -> Geräte & Dienste -> Integration hinzufügen**.
2. Wähle **Adlos** aus.
3. Bestätige den Server (z. B. `https://your-pocketbase.example.com`) und den Bot-Namen (`Home Assistant`).
4. Es erscheint der **QR-Code**:
   - Öffne die **Adlos App** auf deinem Smartphone.
   - Tippe auf **Kontakt hinzufügen -> QR-Code scannen**.
   - Scanne den QR-Code vom Bildschirm.
5. Fertig! Der Kontakt **Home Assistant** ist sofort in deiner Chat-Liste gekoppelt und startklar. 🎉

> [!TIP]
> Du kannst den QR-Code jederzeit erneut in Home Assistant unter **Einstellungen -> Geräte & Dienste -> Adlos -> Konfigurieren** oder über die Entität `image.adlos_kopplungs_qr_code` abrufen, um weitere Familienmitglieder oder Smartphones zu koppeln.

---

## 🛠️ Verwendung in Automatisierungen (`notify.adlos`)

Im visuellen Automatisierungs-Editor wählst du einfach die Aktion **Benachrichtigung senden über adlos** (`notify.adlos`):

### 1. Einfache Benachrichtigung
```yaml
action: notify.adlos
data:
  title: "Haushalt"
  message: "Die Waschmaschine ist fertig! 🧺"
```

### 2. Automatischer Kamera-Schnappschuss
Erstellt beim Auslösen der Automation automatisch einen Schnappschuss der angegebenen Kamera und sendet ihn verschlüsselt an Adlos:
```yaml
action: notify.adlos
data:
  title: "Bewegung erkannt!"
  message: "Jemand steht an der Haustür."
  data:
    camera: camera.haustuer
```

### 3. Bild aus lokalem Pfad oder URL
```yaml
action: notify.adlos
data:
  title: "Garten"
  message: "Aktuelles Bild der Gartenkamera"
  data:
    image: "/config/www/garten.jpg"
```

### 4. Audio-Datei oder Text direkt als Sprachnachricht senden (`adlos.send_message` / `notify.adlos`)
Gib im Feld `audio` einfach direkt einen Text ein – die Integration nutzt automatisch deine konfigurierte Home Assistant TTS-Entität (z. B. Piper, Cloud oder Google Translate) und sendet die Ansage Ende-zu-Ende verschlüsselt als Sprachnachricht in den Adlos-Chat. Du kannst Text, Kamera-Schnappschuss und Audio auch direkt in einem Aufruf kombinieren:

**Kamera-Schnappschuss + Text + Sprachnachricht in einem Aufruf:**
```yaml
action: adlos.send_message
data:
  camera: camera.buerokamera
  message: "Büro"
  target: "Kai"
  audio: "Hallo Kai, es wurde jemand im Büro entdeckt."
```

**Nur Text direkt als Audio senden (automatisches TTS):**
```yaml
action: adlos.send_message
data:
  audio: "Achtung! Rauchmelder im Flur meldet Rauch!"
  target: "Kai"
```

**Lokale Audio-Datei senden:**
```yaml
action: adlos.send_message
data:
  audio: "/config/www/rauchmelder.wav"
  target: "Kai"
```
*(Optional kannst du `tts_entity` und `language` explizit angeben. Funktioniert ebenso über `notify.adlos` mit `data: { audio: "Rauchmelder meldet Rauch" }`.)*

### 5. Gezielt an bestimmte Personen senden
Wenn mehrere Familienmitglieder gekoppelt sind, kannst du Benachrichtigungen gezielt an einzelne Kontakte senden (oder weglassen, um an alle zu senden):
```yaml
action: notify.adlos
data:
  message: "Mülltonne bitte rausstellen!"
  target: "Kai"
```
*(Alternativ steht für jeden Nutzer auch eine eigene Entität wie `notify.adlos_kai` zur Verfügung!)*

### 6. RSS-Nachrichten-Headlines senden & vorlesen (`adlos.send_news`)
Home Assistant ruft ausgewählte RSS/Atom-Feeds (z. B. *Deutschland*, *Welt*, *Technik*, *Wirtschaft*, *Wissenschaft*, *Sport*, *Kultur* oder eigene URLs) direkt ab, verhindert Duplikate (`only_new: true`) und sendet anklickbare Überschriften verschlüsselt an Adlos – auf Wunsch inklusive Vorlese-Modus per TTS (z. B. nur wenn du zu Hause bist):
```yaml
action: adlos.send_news
data:
  title: "🗞️ Dein Nachrichten-Briefing"
  categories:
    - deutschland
    - welt
    - technik
  max_items: 3
  only_new: true
  link_format: markdown
  target: "Kai"
  read_aloud: "{{ is_state('person.kai', 'home') }}"
  autoplay: "{{ is_state('person.kai', 'home') }}"
```

### 7. Persönlicher Kontext-Assistent (`adlos.send_smart`, `adlos.send_briefing`, Erinnerungen & Chat-Befehle)
- **Kontextbewusster Versand (`adlos.send_smart`)**: Erkennt automatisch über deine konfigurierten Optionen (*Person*, *Schreibtisch-Sensor*, *Ruhezeit*), ob du unterwegs bist (stiller Text), zu Hause/am Schreibtisch (Text + TTS-Autoplay), in der Ruhezeit (in Warteschlange sammeln bis `adlos.flush_queue` / Morgen-Briefing) oder ob ein Notfall (`priority: urgent`) vorliegt.
- **Komplettes Briefing (`adlos.send_briefing`)**: Kombiniert Wetter + Kleidungstipp, heutige Kalendertermine, offene To-Dos & Erinnerungen, Ruhezeit-Warteschlange und anklickbare RSS-News – inklusive natürlicher 20–30s Sprachansage.
- **Direkte Chat- & Sprachbefehle im Adlos-Chat** (zusätzlich zu Home Assistant Assist):
  - *„Erinnere mich am Schreibtisch an die Rechnung“* / *„Erinnere mich zu Hause an die Überweisung“* / *„Erinnere mich beim Gehen an den Müll“*
  - *„Meine Erinnerungen“*, *„Briefing“* / *„Was steht heute an?“*, *„Hausstatus“*, *„News Technik“*, *„Was habe ich verpasst?“*, *„Erledigt“* (quittiert z. B. den Abend-/Müll-Wächter)

---

## 💬 Chatten & 🎙️ Voice-to-Assist (Walkie-Talkie fürs Haus)

Du kannst Home Assistant jederzeit im Adlos-Chat **Text- oder Sprachnachrichten** senden:
- **Textnachrichten** werden direkt an **Home Assistant Assist** übergeben und als verschlüsselte Textantwort zurückgesendet.
- **Sprachnachrichten** werden automatisch entschlüsselt, über einen in Home Assistant konfigurierten STT-Dienst (z. B. Whisper / Faster-Whisper / Nabu Casa) transkribiert, an **Assist** übergeben und per TTS als **verschlüsselte Sprachantwort** (mit Autoplay – oder als Text-Fallback, falls kein TTS eingerichtet ist) zurückgeschickt.

---

## 🧩 Fertige Home-Assistant-Blueprints

Im Ordner [`blueprints/automation/adlos/`](https://github.com/gatzo23/adloshacs/tree/master/blueprints/automation/adlos) stehen 10 sofort nutzbare Blueprints bereit:

| Blueprint | Beschreibung |
| --- | --- |
| [`doorbell_camera_snapshot.yaml`](https://github.com/gatzo23/adloshacs/blob/master/blueprints/automation/adlos/doorbell_camera_snapshot.yaml) | 🔔 Türklingel / Bewegung mit verschlüsseltem Live-Kamera-Snapshot & Aktionshinweisen |
| [`critical_alarm_urgent_tts.yaml`](https://github.com/gatzo23/adloshacs/blob/master/blueprints/automation/adlos/critical_alarm_urgent_tts.yaml) | 🚨 Kritischer Alarm (Rauch-/Wassermelder) mit `urgent: true` + automatischem TTS |
| [`appliance_finished.yaml`](https://github.com/gatzo23/adloshacs/blob/master/blueprints/automation/adlos/appliance_finished.yaml) | 🧺 Waschmaschine / Trockner fertig (über Leistungssensor in Watt) |
| [`away_intrusion_alert.yaml`](https://github.com/gatzo23/adloshacs/blob/master/blueprints/automation/adlos/away_intrusion_alert.yaml) | 🛡️ Abwesenheits- / Einbruchsalarm mit Snapshot & optionalem Urgent-TTS |
| [`morning_home_briefing.yaml`](https://github.com/gatzo23/adloshacs/blob/master/blueprints/automation/adlos/morning_home_briefing.yaml) | ☀️ Morgendliches Haus-Briefing (Wetter, offene Fenster/Türen, schwache Batterien) |
| [`news_briefing.yaml`](https://github.com/gatzo23/adloshacs/blob/master/blueprints/automation/adlos/news_briefing.yaml) | 🗞️ RSS-Nachrichten-Briefing (Zeitplan oder Schreibtisch-Präsenz, unterwegs Text, zu Hause optional TTS-Vorlesen) |
| [`desk_start_briefing.yaml`](https://github.com/gatzo23/adloshacs/blob/master/blueprints/automation/adlos/desk_start_briefing.yaml) | 🧠 Schreibtisch-Start Briefing (Wetter+Tipp, Kalender, To-Dos, Nacht-Queue & RSS-News als Ansage) |
| [`context_reminders.yaml`](https://github.com/gatzo23/adloshacs/blob/master/blueprints/automation/adlos/context_reminders.yaml) | 📌 Situations-Erinnerungen (bei Ankunft zu Hause, am Schreibtisch, beim Verlassen oder abends) |
| [`departure_door_check.yaml`](https://github.com/gatzo23/adloshacs/blob/master/blueprints/automation/adlos/departure_door_check.yaml) | 🚪 Abfahrts- & Tür-Check (20 Min. vor Termin oder Haustür: offene Fenster, Regen-Warnung & Gehen-Erinnerungen) |
| [`evening_trash_check.yaml`](https://github.com/gatzo23/adloshacs/blob/master/blueprints/automation/adlos/evening_trash_check.yaml) | 🌙 Abend- & Müll-Wächter mit Quittierung per Chat-Antwort „erledigt“ (`adlos_task_acknowledged`) |

---

Zusätzlich feuert die Integration bei jeder eingehenden Nachricht das Event:
- **Event-Typ:** `adlos_message_received`
- **Event-Daten:**
  ```json
  {
    "user_id": "<ADLOS_KONTAKT_ID>",
    "user_name": "<NUTZERNAME>",
    "room": "<RAUM_ID>",
    "text": "<NACHRICHTENTEXT>",
    "is_voice": false
  }
  ```

---

## 📄 Lizenz
MIT License
