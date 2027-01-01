# Stromwächter

Sagt dir, wann Strom günstig ist, wann du Auto und Waschmaschine am besten einschaltest, und warnt vor teuren Stromspitzen. Gemacht für Österreich, mit PV-Anlage, Smart Meter und den neuen Netzentgelten ab 2027.

## Was die App macht

- **Beste Zeiten** für Waschmaschine, Geschirrspüler, Trockner usw., heute und morgen, mit Kosten in Euro.
- **Auto laden**: kWh und Uhrzeit eingeben, die App nennt Startzeit und Ampere.
- **PV zuerst**: Die Sonnenprognose für dein Dach wird eingerechnet. Eigener Strom kostet nur die entgangene Einspeisung.
- **Wattpilot**: zeigt, was das Auto gerade lädt, schaltet „Laden“ und „Pause“ und startet auf Wunsch zur günstigsten Zeit selbst.
- **Anlage**: Leistung, Ertrag, Autarkie, Eigenverbrauch, Phasen und Zählerstände vom Fronius.
- **Spitzenwarnung**: Läuft eine Viertelstunde auf eine neue Höchstspitze zu, kommt eine Meldung, solange du noch reagieren kannst.
- **Meldungen aufs Handy**: in der Android-App direkt, in der PC-Version über die kostenlose App [ntfy](https://ntfy.sh).

Selbst schaltet die App nur den Wattpilot, und auch das erst, wenn du „Zur günstigsten Zeit laden“ einschaltest. Bei allem anderen gibt sie nur Bescheid.

## Android-App (APK)

Die App läuft ganz allein am Handy (ab Android 8), ein eigener Rechner ist nicht nötig.

1. APK-Datei am Handy öffnen und die Installation aus dieser Quelle erlauben. Android warnt dabei, weil die App nicht aus dem Play Store kommt.
2. Benachrichtigungen erlauben und die vier Schritte der Einrichtung durchgehen. Erst danach kommen Meldungen.
3. In den App-Einstellungen von Android den Akku auf „Nicht eingeschränkt“ stellen. Sonst verzögern manche Hersteller die Meldungen.

Die Spitzenwarnung braucht einen Zähler im Heimnetz und den Schalter „Auch überwachen, wenn die App zu ist“ (Einstellungen → Stromzähler). Das Handy muss dafür im WLAN zu Hause sein. Wer lückenlos messen will, nimmt die PC-Version.

Einen Fronius findet die App selbst: Einstellungen → Stromzähler → „Fronius im WLAN suchen“. Sie fragt dabei jedes Gerät im eigenen WLAN einmal, im Mobilfunknetz sucht sie nie.

Selbst bauen (Android SDK 35 und Python 3.11 nötig):

```
cd android
gradle assembleRelease
```

Zum Signieren eine Datei `schluessel.properties` mit `datei`, `alias` und `passwort` anlegen und ihren Pfad in `STROMWAECHTER_SCHLUESSEL` angeben. Updates lassen sich nur mit demselben Schlüssel installieren. Der Schlüssel gehört nicht ins Repository.

## PC-Version starten

Du brauchst einen Rechner, der immer läuft (Raspberry Pi, NAS, alter PC), mit Python 3.11 oder neuer. Zusatzpakete sind nicht nötig, nur unter Windows einmal `pip install tzdata`.

```
cd stromwaechter
python3 app.py --demo     # ausprobieren mit erfundenen Daten
python3 app.py            # echter Betrieb
```

Dann am Handy im WLAN `http://<Adresse des Rechners>:8088` öffnen und über „Zum Startbildschirm“ als App ablegen.

**Nur im Heimnetz betreiben.** Die Oberfläche hat kein Passwort, und wer sie öffnet, kann auch den Wattpilot schalten. Also keinen Port im Router freigeben. Von unterwegs geht es über ein VPN, die Meldungen kommen auch ohne.

### Automatisch starten (Raspberry Pi)

`/etc/systemd/system/stromwaechter.service` anlegen, Pfad und Benutzer anpassen:

```
[Unit]
Description=Stromwaechter
After=network-online.target

[Service]
User=pi
WorkingDirectory=/home/pi/app_draht.py/stromwaechter
ExecStart=/usr/bin/python3 app.py
Restart=always

[Install]
WantedBy=multi-user.target
```

Danach `sudo systemctl enable --now stromwaechter`.

## Einrichten

1. **Stromvertrag**: Voreingestellt ist aWATTar HOURLY (Stundenpreise, 1,5 ct/kWh netto Aufschlag). Bitte mit dem eigenen Vertrag vergleichen. Bei Fixpreis ändert der Börsenpreis deine Rechnung nicht, dann zählen nur Sonne und verbilligte Netzzeiten.
2. **Netzbereich** wählen. Für einige Bereiche fehlt der Arbeitspreis (siehe unten), dann bitte von der Netzrechnung eintragen.
3. **PV**: Standort, Dachneigung und Ausrichtung. Vorgabe sind 19,4 kWp, 30 Grad, Süden. Mehrere Dachflächen sind möglich.
4. **Meldungen** (nur PC-Version): ntfy am Handy installieren und das angezeigte Thema abonnieren.
5. **Smart Meter** verbinden (nächster Abschnitt).

## Smart Meter verbinden

| Weg | Was du brauchst | Kann |
|---|---|---|
| CSV-Datei | Viertelstundenwerte im Portal des Netzbetreibers aktivieren (Opt-in) und exportieren | bisherige Spitzen auswerten |
| Fronius | Wechselrichter oder Datenlogger mit Fronius Smart Meter. Beim GEN24 muss die Solar API eingeschaltet sein | live, mit PV-Leistung |
| Shelly Pro 3EM | am Hausanschluss eingebaut (Elektriker) | live |
| Smart-Meter-Adapter | Kundenschnittstelle beim Netzbetreiber freischalten, Schlüssel im Adapter eintragen, Token erzeugen | live, direkt vom Zähler |
| Home Assistant | Adresse `http://…:8123/api/states/sensor.name`, langlebiger Token | live |
| anderes | jede Adresse im Heimnetz, die JSON liefert; Ebenen im Pfad mit `/` trennen | live |

Nach dem Eintragen auf „Zähler testen“ drücken und mit der Anzeige am Zähler vergleichen: Bezug muss positiv sein.

## Fronius Wattpilot

Einstellungen → Auto und Wattpilot → „Wattpilot im WLAN suchen“, dann das Passwort aus der Wattpilot-App eingeben. Die App merkt sich nicht das Passwort, sondern nur den daraus gerechneten Schlüssel.

Mit „Zur günstigsten Zeit laden“ schaltet die App den Wattpilot zu den geplanten Zeiten ein, stellt den Ladestrom ein und gibt ihn danach wieder frei. Gezählt wird, was seit dem Anstecken geladen wurde.

- Am Wattpilot sollte „Eco“ eingestellt sein. Auf „Standard“ lädt er sofort nach dem Anstecken.
- Die App sperrt das Laden nie von sich aus. Ist das Handy zur Ladezeit nicht im WLAN, lädt der Wattpilot so, wie er eingestellt ist. Verlässt es das WLAN während einer Ladung, lädt das Auto weiter, bis es voll ist oder die App den Wattpilot wieder erreicht.
- „Laden“ und „Pause“ von Hand gehen vor und gelten bis zum Abstecken.
- Ist im Wattpilot selbst schon ein Stromtarif oder „Next Trip“ eingestellt, sollte nur eines von beiden steuern.

Fronius veröffentlicht diese Schnittstelle nicht. Nach einem Update des Wattpilot kann es sein, dass die App angepasst werden muss. Die Bedeutung der Felder stammt aus den freien Projekten [joscha82/wattpilot](https://github.com/joscha82/wattpilot) (MIT) und [ruaan-deysel/wattpilot-api](https://github.com/ruaan-deysel/wattpilot-api) (Apache 2.0).

## Die neuen Netzentgelte

- **Leistungspreis**: Es zählt die höchste Viertelstunde im Monat, mindestens 2 kW. Der Teil über 10 kW kostet 50 % mehr.
- **SNAP**: April bis September, 10 bis 16 Uhr, Netz-Arbeitspreis 20 % billiger. Nur mit Viertelstundenmessung.
- **WiNAP**: Oktober bis März, 23 bis 5 Uhr, 20 % billiger, erstmals ab Oktober 2027.

Hinterlegte Werte (netto, Stand 1. 1. 2027, in `kern/tarif.py`):

| Netzbereich | Leistungspreis ab | €/kW und Monat bis / über 10 kW | Arbeitspreis ct/kWh | Stand |
|---|---|---|---|---|
| Kärnten | 1. 7. 2027 | 3,51 / 5,27 | 10,52, ab Juli 7,79 | beschlossen |
| Klagenfurt | 1. 7. 2027 | 2,50 / 3,75 | fehlt, ab Juli 5,68 | beschlossen |
| Salzburg | 1. 10. 2027 | 2,10 / 3,15 | fehlt, ab Oktober 5,18 | beschlossen |
| Niederösterreich | 2028 | offen | 7,52 | beschlossen |
| Burgenland, Steiermark, Tirol, Vorarlberg, Kleinwalsertal | 2028 | offen | 8,44 / 8,31 / 6,68 / 4,20 / 16,67 | Entwurf |
| Wien | 2028 | 2,46 / 3,69 (Entwurf) | fehlt | Entwurf |
| Oberösterreich, Linz, Graz, Innsbruck | 2028 | offen | fehlt | fehlt |

Die Zahlen stammen aus Berichten über die Verordnung BGBl. II 381/2026 (SNE-T-V 2027), nicht aus dem Gesetzestext selbst. Maßgeblich ist deine Netzrechnung. Für 2028 rechnet die App mit dem 1. Jänner und, wo der Preis offen ist, mit angenommenen 2,50 €/kW. Beides lässt sich in den Einstellungen ändern.

## Was ins Internet geht

- Börsenpreise: aWATTar, ersatzweise energy-charts.info (bei Viertelstundentarifen umgekehrt). Gesendet wird nur das Datum.
- Sonnenprognose: Open-Meteo. Gesendet werden Dachdaten und der auf etwa 1 km gerundete Standort.
- Meldungen der PC-Version: ntfy.sh oder dein eigener ntfy-Server. Wer das Thema kennt, kann mitlesen.

Messwerte und Einstellungen bleiben im Ordner `daten/`. Er ist vom Hochladen ins Repository ausgenommen.

## Tests

```
python3 -m unittest discover -s tests -t .
```
