# Mykoabgleich

Lokale Web-App für mykologische Ringversuche: Vignetten mit Kultur- und Mikroskopiebildern erfassen, Merkmale auslesen, mit Artprofilen und Referenzbildern vergleichen.

## Einrichten (Mac)

1. Modelle laden. Für die Bildähnlichkeit werden Ollama ab 0.40.4 und ein Mac mit Apple-Chip benötigt.

       ollama pull qwen3-vl:8b
       ollama pull embeddinggemma-2

   Bei wenig Arbeitsspeicher: `qwen3-vl:4b`. Das Modell lässt sich unter „System“ wechseln.

2. Postgres starten, dann im Ordner der App:

       bash start.sh

   Das Skript richtet Python-Umgebung (ab 3.10) und Datenbank `mykoabgleich` ein und öffnet http://localhost:8765.
   Mit eigenen Zugangsdaten: `DATABASE_URL=postgresql://benutzer:passwort@localhost/mykoabgleich bash start.sh`

3. In der App:
   - **System**: MycoBank „Liste laden und indexieren“.
   - **Referenz**: Bilder importieren, Art und Bildart bestätigen, danach „Bildindex aktualisieren“.

## Ablauf je Vignette

Fall anlegen, Bilder hineinziehen, Bildart prüfen, „Bilder und Text auswerten“. Danach die ausgelesenen Merkmale kontrollieren; die Rangliste rechnet sofort neu.
Nach der Auflösung die offizielle Lösung eintragen und die Bilder in die Referenz übernehmen.

## Modellvergleich

Unter „Modellvergleich“ lesen mehrere Ollama-Modelle dieselben aufgelösten Fälle. Verglichen wird, auf welchem Platz die offizielle Lösung landet, ohne Handkorrekturen und ohne Bildähnlichkeit. Gewertet werden nur Fälle, die alle Modelle vollständig gelesen haben. Der Lauf lässt sich abbrechen und später fortsetzen.

## Aktualisieren

Server mit Ctrl+C beenden, dann im Ordner:

    git pull && bash start.sh

Fälle, Bilder (`daten/`) und Datenbank bleiben erhalten.

## Wie der Abgleich rechnet

- Jedes Merkmal wird mit dem Artprofil verglichen (typisch, möglich, untypisch) und danach gewichtet, wie selten es bei den anderen Arten ist. Fehlende Angaben zählen neutral.
- Deine Angaben zählen voll, Angaben aus dem Text zu 80 %, vom Bildmodell gelesene zu 50 %.
- Bildähnlichkeit zählt erst ab Referenzbildern von drei Arten je Bildart. Bilder aus demselben Fall sind ausgeschlossen.
- Die Punkte sind keine Wahrscheinlichkeit. Gewichte: `app/traits.py`, `app/matching.py`.

## Quellen und Lizenzen

- MycoBank: CC BY-NC-ND. Enthält Namen und Synonyme, keine Bestimmungsmerkmale.
- Mycology Online (Adelaide University): Bilder CC BY-NC 4.0, sofern kein Dritter genannt ist.
- Wikimedia Commons: Lizenz je Bild, wird mitgespeichert.
- Artprofile ohne Quellenangabe sind Lehrbuchwissen und in der App als „nicht gegengeprüft“ markiert.

## Betrieb

- Der Server ist nur auf diesem Rechner erreichbar und hat keine Anmeldung. Für Zugriff im Netz: `HOST=0.0.0.0 MYKO_HOSTS=localhost,rechnername.local bash start.sh`, nur in einem vertrauenswürdigen Netz.
- Bilder liegen in `daten/bilder`, alles andere in Postgres. Sicherung: Ordner `daten` und `pg_dump mykoabgleich`.
- Tests: `.venv/bin/python -m tests.test_matching`
