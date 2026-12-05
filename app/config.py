"""Beállítások környezeti változókból."""
import os
from pathlib import Path


def _list(name: str, default: str) -> list[str]:
    return [x.strip() for x in os.getenv(name, default).split(",") if x.strip()]


FEED_URL = os.getenv("FEED_URL", "https://magyarkozlony.hu/feed")
# Mely kiadványokat figyeljük (a feed mag:type mezője alapján)
WATCH_TYPES = _list("WATCH_TYPES", "Magyar Közlöny,Hivatalos Értesítő,Indokolások Tára")
# Melyikekről menjen push értesítés (az indoklásokról alapból nem)
NOTIFY_TYPES = _list("NOTIFY_TYPES", "Magyar Közlöny,Hivatalos Értesítő")
# Ezek nem külön tételként jelennek meg a listán, hanem a jogszabálynál („Miért született?”)
INLINE_TYPES = _list("INLINE_TYPES", "Indokolások Tára")
# Melyiknél fusson az Ígéret-figyelő összevetés
PROMISE_CHECK_TYPES = _list("PROMISE_CHECK_TYPES", "Magyar Közlöny")

# Kormányzati nyilatkozatok figyelése
STATEMENTS_ENABLED = os.getenv("STATEMENTS_ENABLED", "1") == "1"
STATEMENT_PAGES = _list("STATEMENT_PAGES", "https://kormany.hu/")   # ezekről az oldalakról gyűjti a /hirek/ linkeket
STATEMENT_FEEDS = _list("STATEMENT_FEEDS", "")                      # további RSS források
STATEMENT_POLL_MINUTES = int(os.getenv("STATEMENT_POLL_MINUTES", "60"))
STATEMENT_BACKFILL = int(os.getenv("STATEMENT_BACKFILL", "5"))
POLL_MINUTES = int(os.getenv("POLL_MINUTES", "15"))
# Első indításkor ennyi legutóbbi számot dolgoz fel (értesítés nélkül)
INITIAL_BACKFILL = int(os.getenv("INITIAL_BACKFILL", "3"))

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")  # elsődleges forrás: környezeti változó
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")
# Egy AI-hívásba küldött szöveg maximális hossza (karakter)
CHUNK_CHARS = int(os.getenv("CHUNK_CHARS", "120000"))

DATA_DIR = Path(os.getenv("DATA_DIR", "./data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "kozlony.db"
VAPID_KEY_PATH = DATA_DIR / "vapid_private.pem"
VAPID_SUBJECT = os.getenv("VAPID_SUBJECT", "mailto:admin@example.com")

# Opcionális ntfy.sh értesítés (pl. NTFY_TOPIC=kozlony-abc123)
NTFY_SERVER = os.getenv("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
NTFY_TOPIC = os.getenv("NTFY_TOPIC", "")
NTFY_TOKEN = os.getenv("NTFY_TOKEN", "")

# A push értesítésben megnyitandó cím (pl. https://kozlony.sajatdomain.hu)
PUBLIC_URL = os.getenv("PUBLIC_URL", "").rstrip("/")
# Ha meg van adva, a kézi ellenőrzés/újrafeldolgozás ehhez kötött
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "")

API_KEY_FILE = DATA_DIR / "anthropic_api_key"   # a felületen megadott kulcs (csak a szerveren)


def api_key() -> str:
    """Claude API-kulcs: környezeti változó, vagy a felületen megadott, elmentett kulcs."""
    if ANTHROPIC_API_KEY:
        return ANTHROPIC_API_KEY
    try:
        return API_KEY_FILE.read_text().strip()
    except OSError:
        return ""


def save_api_key(key: str) -> None:
    API_KEY_FILE.write_text(key.strip())
    API_KEY_FILE.chmod(0o600)


USER_AGENT = "KozlonyFigyelo/1.0 (+https://github.com/)"
