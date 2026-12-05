"""Értesítések: Web Push (PWA) és opcionálisan ntfy."""
import base64
import json
import logging

import httpx
from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid
from pywebpush import WebPushException, webpush

from . import config, db

log = logging.getLogger(__name__)
_vapid: Vapid | None = None


def vapid() -> Vapid:
    """VAPID kulcspár betöltése; első induláskor automatikusan generálja."""
    global _vapid
    if _vapid is None:
        if config.VAPID_KEY_PATH.exists():
            _vapid = Vapid.from_file(str(config.VAPID_KEY_PATH))
        else:
            _vapid = Vapid()
            _vapid.generate_keys()
            _vapid.save_key(str(config.VAPID_KEY_PATH))
            log.info("Új VAPID kulcs generálva: %s", config.VAPID_KEY_PATH)
    return _vapid


def public_key() -> str:
    raw = vapid().public_key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def send(title: str, body: str, url: str = "/") -> dict:
    payload = json.dumps({"title": title, "body": body, "url": url}, ensure_ascii=False)
    sent = failed = 0
    for sub in db.subscriptions():
        try:
            webpush(
                subscription_info=sub,
                data=payload,
                vapid_private_key=vapid(),
                vapid_claims={"sub": config.VAPID_SUBJECT},
                ttl=86400,
            )
            sent += 1
        except WebPushException as e:
            failed += 1
            status = getattr(e.response, "status_code", None)
            if status in (404, 410):  # lejárt feliratkozás
                db.remove_subscription(sub["endpoint"])
            log.warning("Web push hiba (%s): %s", status, e)
    ntfy_ok = _ntfy(title, body, url)
    return {"webpush_sent": sent, "webpush_failed": failed, "ntfy": ntfy_ok}


def _ntfy(title: str, body: str, url: str) -> bool | None:
    if not config.NTFY_TOPIC:
        return None
    click = url if url.startswith("http") else (config.PUBLIC_URL + url if config.PUBLIC_URL else None)
    msg = {"topic": config.NTFY_TOPIC, "title": title, "message": body, "tags": ["scroll"]}
    if click:
        msg["click"] = click
    headers = {"Authorization": f"Bearer {config.NTFY_TOKEN}"} if config.NTFY_TOKEN else {}
    try:
        r = httpx.post(config.NTFY_SERVER, json=msg, headers=headers, timeout=15)
        r.raise_for_status()
        return True
    except httpx.HTTPError as e:
        log.warning("ntfy hiba: %s", e)
        return False
