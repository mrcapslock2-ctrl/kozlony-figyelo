# Telepítés a saját szerveredre

## Ajánlott: a szerver maga frissít (nincs szükség kulcsokra a GitHubon)

Egyszer, root-ként a szerveren (pl. a RackForest webes konzoljában):

```
curl -fsSLo /tmp/kf.sh https://raw.githubusercontent.com/mrcapslock2-ctrl/kozlony-figyelo/main/deploy/install.sh && bash /tmp/kf.sh
```

A telepítő bekéri a domaint és a Claude API-kulcsot. Beíráskor a kulcs nem látszik, és csak a szerveren tárolódik (`/opt/kozlony-figyelo/config.env`, csak root olvashatja). Utána:
- az app elindul, a szerver többi oldalának érintése nélkül (lásd lent),
- a szerver **2 percenként** megnézi, van-e új verzió a `main` ágon, és ha van, frissít,
- ha egy új verzió nem indul el, **automatikusan visszaáll** az előzőre, és azt a hibás verziót nem próbálja újra.

A frissítések naplója: `journalctl -u kozlony-figyelo-update -n 50`

Kényszerített újratelepítés: `FORCE=1 bash /opt/kozlony-figyelo/src/deploy/pull-update.sh`

---

## Alternatíva: telepítés GitHub Actionsből SSH-n

(Csak akkor kell, ha a fenti helyett ezt választod: állítsd a `DEPLOY_MODE` változót `ssh` értékre.)

Az élesítés automatikus. Amikor a `main` ágra új verzió kerül, a GitHub:

1. lefuttatja a teszteket,
2. elkészíti az app Docker-image-ét,
3. SSH-n bejelentkezik a szerveredre, és elindítja az új verziót.

## A szerver többi oldalát nem érinti

- Az app saját mappában (`~/kozlony-figyelo`), saját Docker-projektként fut, és **csak a szerver saját címén** (`127.0.0.1:8740`) érhető el.
- Ha a szerveren már fut **nginx vagy Apache**, a telepítő **egyetlen új fájlt** ad hozzá a saját domainedhez (`kozlony-figyelo.conf`). Más oldal beállításaihoz nem nyúl.
- Újratöltés előtt lefuttatja a webszerver **konfigurációs tesztjét**. Ha az hibát jelez, a saját fájlját visszavonja, és a webszerver **változatlanul fut tovább**.
- Ha a domain már szerepel egy másik oldal beállításaiban, **semmit nem változtat**, csak megáll, és szól.
- A HTTPS-tanúsítványt (Let's Encrypt, certbot) **csak az új domainre** kéri.
- Erőforrás-korlát: az app legfeljebb 1 processzormagot és 768 MB memóriát használhat, így nem lassíthatja a többi oldalt.
- Saját webszervert (Caddy) csak akkor indít, ha a 80-as és a 443-as port szabad.
- Ismeretlen webszervernél (pl. lighttpd) megáll, és megmondja, mit kell kézzel beállítani.

Munka közben a változtatások az `elonezet` ágra kerülnek, ezek **nem** települnek. Ha azt írod: „jó, mehet”, a jóváhagyott verzió a `main` ágra kerül, és élesedik.

---

## Egyszeri beállítás (kb. 15 perc)

### 1. Domain → szerver

A domainszolgáltatód DNS-beállításainál vegyél fel egy **A rekordot**:

| Név | Típus | Érték |
|---|---|---|
| `kozlony` (vagy amit szeretnél) | A | a szervered IP-címe |

Így lesz a cím például `kozlony.sajatdomain.hu`. A szerveren legyen nyitva a **80-as és a 443-as port**.

### 2. Belépés a szerverre a GitHub számára

A GitHub egy SSH-kulccsal lép be a szerveredre. A saját gépeden, egy terminálban:

```bash
ssh-keygen -t ed25519 -f kozlony_deploy -N "" -C "kozlony-figyelo deploy"
ssh-copy-id -i kozlony_deploy.pub FELHASZNALO@SZERVER_IP
```

Ez két fájlt hoz létre. A `kozlony_deploy` a privát kulcs: ennek a tartalma kerül a GitHubra (3. lépés). Utána a fájlt törölheted a gépedről.

A felhasználó legyen `root`, vagy olyan felhasználó, aki **jelszó nélkül használhatja a `sudo`-t**. Erre azért van szükség, mert a webszerverhez hozzá kell adni az új oldalt. Ha a szerveren még nincs Docker, az első telepítés feltelepíti.

> Kulcs helyett jelszóval is működik: ilyenkor az `SSH_PRIVATE_KEY` helyett az `SSH_PASSWORD` titkot add meg. A kulcs a biztonságosabb.

### 3. GitHub-titkok

A tárolóban: **Settings → Secrets and variables → Actions → New repository secret**

| Név | Érték | Kötelező? |
|---|---|---|
| `SSH_HOST` | a szerver IP-címe vagy neve | igen |
| `SSH_USER` | a felhasználónév (pl. `root`) | igen |
| `SSH_PRIVATE_KEY` | a `kozlony_deploy` fájl teljes tartalma | igen (vagy `SSH_PASSWORD`) |
| `DOMAIN` | pl. `kozlony.sajatdomain.hu` (https:// nélkül) | igen |
| `ANTHROPIC_API_KEY` | Claude API-kulcs: console.anthropic.com | igen |
| `ADMIN_TOKEN` | egy hosszú, véletlen szöveg: ez védi a módosító gombokat | ajánlott |
| `CONTACT_EMAIL` | e-mail-cím a push-szolgáltatók felé | ajánlott |
| `NTFY_TOPIC` | ntfy témanév, ha az ntfy appot is használnád | nem |
| `SSH_PORT` | ha nem a 22-es port | nem |

Haladó beállítások (Settings → Secrets and variables → Actions → **Variables** fül):

| Név | Mire jó |
|---|---|
| `APP_PORT` | ha a 8740-es port foglalt a szerveren, ide írj egy szabad portot |
| `WEB_MODE` | alapból `auto` (felismeri). `none`: a webszervert kézzel állítod be, a telepítő csak az appot indítja |

Ezeket csak te látod. Én sem férek hozzájuk.

> **Opcionális extra biztonság:** a **Settings → Environments → production** oldalon bekapcsolhatod a „Required reviewers” lehetőséget, és megadhatod magadat. Ilyenkor minden élesítés előtt a GitHubon is jóvá kell hagynod egy gombbal.

---

## Élesítés

1. Megírod: **„jó, mehet”**.
2. A jóváhagyott verziót a `main` ágra teszem.
3. A tároló **Actions** fülén követheted a folyamatot (3–5 perc). Zöld pipa = fut.
4. Megnyitod a `https://a-te-domained` címet. Az első közlönyszámok feldolgozása néhány percig tart.

Ezután: a 🔔 ikonnal bekapcsolod a telefonos értesítéseket. iPhone-on előbb add hozzá az oldalt a főképernyőhöz.

## Visszaállítás egy korábbi verzióra

**Actions → „Teszt és telepítés” → Run workflow**, a `main` ágon. A „version” mezőbe írd be egy korábbi, sikeres futás commit-azonosítóját (SHA). Ezt az Actions fülön látod, vagy megadom én.

## Ha valami nem működik

| Tünet | Teendő |
|---|---|
| Piros X: „Hiányzó GitHub titkok” | A hibaüzenet felsorolja, melyik titok hiányzik (3. lépés) |
| Piros X az SSH-lépésnél | Ellenőrizd a `SSH_HOST`, `SSH_USER` és a kulcs értékét; próbáld ki a saját gépedről: `ssh -i kozlony_deploy FELHASZNALO@SZERVER_IP` |
| Az oldal nem jön be / tanúsítványhiba | A DNS-rekord még nem frissült (akár 1 óra), vagy zárva van a 80-as/443-as port |
| „az app nem válaszolt” | A futás naplója az utolsó 80 sort mutatja. Küldd el nekem |
| „a domain már szerepel egy másik oldal beállításaiban” | A domaint már használja egy másik oldal. Válassz másik aldomaint (pl. `kozlony2.…`), vagy szólj |
| „a konfigurációs teszt hibát jelzett” | A webszerver beállításai már a telepítés előtt is hibásak voltak. A telepítő semmit nem változtatott; a hibaüzenet megmutatja, melyik fájlban van a gond |
| „A 8740-es port foglalt” | Állíts be másik `APP_PORT` változót |

A szerveren az app a felhasználó saját mappájában, a `~/kozlony-figyelo` könyvtárban fut. Az adatbázis a `~/kozlony-figyelo/data` mappában van: ezt érdemes rendszeresen menteni.
