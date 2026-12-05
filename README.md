# Közlöny Figyelő

Ez egy saját szerveren futtatható webapp. Folyamatosan figyeli a **Magyar Közlöny** új számait, és mindegyikről mesterséges intelligenciával (Claude) közérthető összefoglalót készít. Új szám megjelenésekor **push értesítést** küld a telefonodra.

## Hogyan működik?

1. Az app 15 percenként lekéri a `https://magyarkozlony.hu/feed` RSS-csatornát.
2. Ha új szám jelent meg, letölti a PDF-et, és kinyeri belőle a szöveget.
3. A Claude elkészíti az összefoglalót, amelynek középpontjában egy **teljes, pontokba szedett tartalomjegyzék** áll:
   - a számban megjelent **minden** tétel (törvény, rendelet, határozat, közlemény, személyi döntés) a közlöny sorrendjében, kihagyás és összevonás nélkül,
   - tételenként: azonosító, cím, oldalszám, 1-2 mondatos leírás, kiket érint, mikor lép hatályba,
   - mellette egy mondatos **címsor**, a **legfontosabb változások**, egy rövid **áttekintés** és **témacímkék**.
4. Push értesítést küld (a címsorral és a pontokba szedett tartalomjegyzékkel) minden feliratkozott eszközre, és ha beállítottad, ntfy-ra is.

A hosszú (több száz oldalas) számokat darabokban dolgozza fel, majd a darabok eredményéből készíti el a végső összegzést.

## Ígéret-figyelő

Minden új számnál az app összeveti a megjelent jogszabályokat a kormány ígéreteivel és nyilatkozataival, és jelzi, ha valami **ellentmond** nekik vagy **teljesíti** őket.

- **Két lépésben dolgozik:** először a tartalomjegyzékből kiválasztja a gyanús tételeket, aztán az adott jogszabály **eredeti szövege** alapján ellenőrzi őket. Minden találathoz indoklás, rövid idézet a közlönyből és bizonyossági szint tartozik (alacsony, közepes vagy magas).
- **Ellentmondásnál** a push értesítés első sora: „⚠️ Lehetséges ellentmondás N kormányzati ígérettel”.
- **Kezdő lista:** az app 10 ígérettel indul, mindegyikhez forráslink tartozik. Az *Ígéret-figyelő* fülön ezeket ki- és bekapcsolhatod, törölheted, és újakat is felvehetsz (szöveg, ki mondta, mikor, forrás). Ha bővítetted a listát, a „Korábbi számok újraellenőrzése” gombbal a régebbi számokat is összeveti vele.
- **Pártatlanság:** az AI csak a jogszabály és az ígéret szövegét veti össze, politikai minősítést nem ad. Bizonytalan esetben inkább kihagyja a tételt.

> A kezdő lista megfogalmazásai a forráscikkekből származnak. Érdemes őket ellenőrizni, és pontos idézetekre cserélni.

## Szó szerinti idézetek

Az app minden ígérethez megpróbálja a forrásból kikeresni a **szó szerinti** megfogalmazást:
1. Letölti a forrásoldalt (cikk, közlemény).
2. Az AI kimásolja belőle azt a mondatot, amelyben az ígéret elhangzott.
3. A program **betű szerint ellenőrzi**, hogy a mondat valóban szerepel a forrásban (csak a szóközöket és az idézőjelek típusát egységesíti).

Csak az így ellenőrzött idézet kapja a „Szó szerint, ellenőrizve” jelzést, és csak ez kerül az ígéret-összevetésbe. Ha nem sikerül, az ígéret „Összefoglalás” jelzéssel marad, a hiba okával együtt. Kézzel is megadhatsz idézetet: ezt a program a forrás alapján ellenőrzi.

## Kormányzati nyilatkozatok figyelése

Óránként átnézi a **kormany.hu** friss közleményeit (és a `STATEMENT_FEEDS`-ben megadott RSS forrásokat).
- Az AI kigyűjti a konkrét, jövőre vonatkozó vállalásokat (mit, kinek, mikorra), szó szerinti idézettel.
- Csak a betű szerint ellenőrzött idézet marad meg, a már ismert ígéretek ismétlését kiszűri.
- A találatok **javaslatként** kerülnek az *Ígéretek → Javaslatok* fülre. Figyelni csak akkor kezdi őket, ha elfogadod.

## Ígéretek állapota

Minden ígéretnél idővonal mutatja, mikor hangzott el, mely jogszabályok érintették, és mikor jár le a vállalt határidő. Az állapotot automatikusan számolja:

| Állapot | Mikor |
|---|---|
| teljesült / részben teljesült | megjelent egy teljesítő jogszabály |
| ellentmondás | megjelent egy ellentmondó jogszabály |
| vegyes | teljesítő és ellentmondó jogszabály is megjelent |
| határidő lejárt | a határidő elmúlt, teljesítés nélkül |
| nincs még intézkedés | még nem jelent meg kapcsolódó jogszabály |

Az alacsony bizonyosságú találatokat csak akkor veszi figyelembe, ha nincs más. Az állapot indoklással kézzel is felülbírálható.

## Hatálybalépési naptár

Az AI minden tételhez géppel olvasható hatálybalépési dátumot is kiszámol. A „kihirdetését követő napon” típusú szabályokat a megjelenés napjából vezeti le. A *Naptár* fülön ezek napokra bontva látszanak.

A naptár **feliratkozható**: `https://<a-te-címed>/naptar.ics` (csak a jelentősek: `?fontos=3`). iPhone-on, Androidon, Google és Outlook naptárban is működik.

## Megosztás

Megosztható egy teljes szám, egy tétel és egy ígéret-találat is. A megosztott link (`/s/...`) előnézeti képet és címet kap, így a Facebook, a Messenger, a Viber és az X is szépen jeleníti meg. Telefonon a rendszer megosztás-menüje nyílik meg. A pontos előnézethez állítsd be a `PUBLIC_URL`-t.

## Hivatalos Értesítő és Indokolások Tára

Alapból mindhárom kiadványt figyeli, és mindegyikhez a típusának megfelelő összefoglalót készít. A listán kiadvány szerint szűrhetsz.
- Az **Indokolások Tára** a jogszabályok hivatalos indoklásait közli. Ezek nem külön számként jelennek meg a listán, hanem közvetlenül a jogszabálynál, **„Miért született ez a jogszabály?”** címmel, link visz a teljes indoklásra. Róluk külön értesítés sem megy (`INLINE_TYPES`, `NOTIFY_TYPES`).
- Az ígéret-összevetés alapból csak a Magyar Közlönyre fut (`PROMISE_CHECK_TYPES`).

## Telepítés (Docker)

> **Éles telepítés a saját szerveredre, automatikusan a GitHubról:** lásd [TELEPITES.md](TELEPITES.md).


```bash
cp .env.example .env        # majd töltsd ki: legalább az ANTHROPIC_API_KEY kell
docker compose up -d --build
```

Az app ezután a `http://szerver:8000` címen érhető el. Az adatbázis és a push-kulcsok a `./data` mappába kerülnek, ezt érdemes menteni.

Első indításkor csak a legutóbbi 3 számot dolgozza fel, és ezekről még nem küld értesítést. A `INITIAL_BACKFILL` változóval állíthatod, hány számot dolgozzon fel.

### HTTPS kell a push értesítésekhez

A böngészők csak HTTPS-en engedik a push értesítéseket. A legegyszerűbb megoldás egy fordított proxy (reverse proxy), például a Caddy:

```
kozlony.sajatdomain.hu {
    reverse_proxy localhost:8000
}
```

(Ingyenes alternatíva még a Cloudflare Tunnel, illetve a Fly.io vagy a Railway, ha nincs saját szervered.)

## Értesítések a telefonon

**A) Web Push (PWA)**: nyisd meg az oldalt, koppints a 🔔 ikonra, majd a „Bekapcsolás” gombra.
- **Android/Chrome:** azonnal működik.
- **iPhone (iOS 16.4+):** előbb Safariban *Megosztás → Főképernyőhöz adás*, aztán a főképernyőről indított appban kapcsold be.

**B) ntfy app (nagyon megbízható, iOS-en is)**: állítsd be a `.env`-ben a `NTFY_TOPIC=valami-titkos-nev` értéket, telepítsd az [ntfy](https://ntfy.sh) appot, és iratkozz fel ugyanerre a témára.

A 🔔 menüben teszt értesítést is küldhetsz.

## Beállítások (`.env`)

| Változó | Alapérték | Leírás |
|---|---|---|
| `ANTHROPIC_API_KEY` | – | **Kötelező.** Claude API-kulcs |
| `ANTHROPIC_MODEL` | `claude-sonnet-5-5` | Az összefoglaláshoz használt modell |
| `WATCH_TYPES` | `Magyar Közlöny` | A figyelt kiadványok, pl. `Magyar Közlöny,Hivatalos Értesítő` |
| `POLL_MINUTES` | `15` | Ennyi percenként ellenőriz |
| `PUBLIC_URL` | – | Az app nyilvános címe (az ntfy-értesítés linkjéhez) |
| `ADMIN_TOKEN` | – | Ha megadod, az „Ellenőrzés most” és az „Újra-összefoglalás” gomb csak ezzel a tokennel működik |
| `NTFY_TOPIC` / `NTFY_SERVER` / `NTFY_TOKEN` | – | Az ntfy értesítés beállításai |
| `VAPID_SUBJECT` | `mailto:admin@example.com` | Kapcsolattartási cím a push-szolgáltatók felé |

**Költség:** egy átlagos közlönyszám összefoglalása néhány tized dollárba kerül, a hosszú, több száz oldalas számoké többe.

## Futtatás Docker nélkül

```bash
pip install -r requirements.txt
ANTHROPIC_API_KEY=... uvicorn app.main:app --port 8000
```

## Tesztek

```bash
pip install pytest reportlab
pytest -q
```

## API

- `GET /api/issues?q=&type=&limit=&offset=` – az összefoglalók listája, kereséssel
- `GET /api/issues/{id}` – egy szám részletei
- `POST /api/check` – azonnali ellenőrzés
- `POST /api/issues/{id}/reprocess` – az összefoglaló újragenerálása
- `GET /api/status` – az app állapota
- `GET/POST /api/promises`, `PUT/DELETE /api/promises/{id}` – az ígéretek kezelése
- `GET /api/promise-hits` – az összes talált ellentmondás és teljesítés
- `POST /api/promise-recheck` – az összevetés újrafuttatása
- `GET /api/promises?allapot=javasolt` – a javasolt ígéretek; `POST /api/promises/{id}/verify-quote` – az idézet ellenőrzése
- `GET /api/statements`, `POST /api/statements/check` – a figyelt közlemények
- `GET /api/calendar`, `GET /naptar.ics` – a hatálybalépések
- `GET /s/{k|t|h}/{szám}[/{tétel}]` – a megosztható oldal; `GET /og/...png` – az előnézeti kép

> Az összefoglalókat mesterséges intelligencia készíti, ezért tévedhetnek. Jogi kérdésekben mindig az eredeti közlöny szövege az irányadó.
