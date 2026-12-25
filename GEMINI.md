# HACS Release- und Versionierungs-Workflow

Bei Versionserhöhungen oder Änderungen an der Home Assistant Integration (`custom_components`) MUSS immer der folgende vollständige Ablauf eingehalten werden:

1. **Version synchronisieren**:
   - `custom_components/adlos/manifest.json`: Feld `"version"` auf die neue Versionsnummer setzen (z. B. `"3.0.0"`).
   - Sicherstellen, dass ggf. zugehörige Tests aktualisiert werden und grün durchlaufen.

2. **Git Commit**:
   - Geänderte Dateien stagen (`git add ...`)
   - Commit mit aussagekräftiger Nachricht erstellen (z. B. `git commit -m "feat/fix: ... and bump version to X.Y.Z"`).

3. **Git Tag & Push**:
   - Git-Tag erstellen: `git tag -a vX.Y.Z -m "Release vX.Y.Z: ..."`
   - Branch und Tag zu GitHub pushen: `git push origin <branch> && git push origin vX.Y.Z`

4. **GitHub Release veröffentlichen (KRITISCH FÜR HACS)**:
   - Zwingend ein GitHub Release über die CLI anlegen:
     ```bash
     gh release create vX.Y.Z --title "Release vX.Y.Z" --notes "<Release Notes>"
     ```
   - *Hintergrund:* HACS erkennt neue Versionen nur über die GitHub Releases API. Ohne diesen Schritt sieht der Nutzer in Home Assistant keine Aktualisierung!

# Pflicht-Richtlinie: Parallele Pflege der PDF-Anleitung

Bei jeder Änderung an der Integration, Diensten (`services.yaml`), Entitäten, Assist/Voice-Pipeline oder Blueprints MUSS die PDF-Anleitung `docs/Adlos_HACS_Anleitung.pdf` parallel korrigiert oder erweitert werden:
1. `VERSION` und Inhalte in `docs/manual/build_manual.py` (sowie ggf. Screenshots in `docs/manual/screenshots/`, frei von echten Zugangsdaten/Legacy-URLs) aktualisieren.
2. `python3 docs/manual/build_manual.py` ausführen und das erzeugte PDF prüfen.
3. Aktualisierte Dokumentation gemeinsam mit den Änderungen committen und pushen.
