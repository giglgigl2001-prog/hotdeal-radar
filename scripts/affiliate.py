#!/usr/bin/env python3
"""Revenue-link expansion slot (optional).

No key is stored in this repository. To turn it on, add the following
repository secrets (Settings -> Secrets and variables -> Actions) and the
workflow already passes them to the collector as environment variables:

  Toss Shopping Sharelink (https://toss.im)
    TOSS_SHARELINK_ACCESS_KEY
    TOSS_SHARELINK_SECRET_KEY
    TOSS_SHARELINK_PUBLISHER_ID

  Coupang Partners Open API
    COUPANG_PARTNERS_ACCESS_KEY
    COUPANG_PARTNERS_SECRET_KEY

Until the keys exist this module is a no-op: every item keeps its original
`url` and `affiliate_url` stays null. When keys are present, matching store
links are converted into official affiliate short links, and the item gets:

  affiliate_url          the converted link
  affiliate_kind         "toss" | "coupang"
  affiliate_disclosure   disclosure text that must be shown with the link

Only store URLs (item["store_url"]) are converted. Community post links are
never rewritten. Errors are isolated per item and never raise.
"""

import base64
import hashlib
import hmac
import json
import os
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

TOSS_DISCLOSURE = (
    "이 콘텐츠는 토스쇼핑 쉐어링크 활동의 일환으로, "
    "링크를 통한 구매가 발생하면 일정 수수료를 지급받습니다."
)
COUPANG_DISCLOSURE = (
    "이 포스팅은 쿠팡 파트너스 활동의 일환으로, "
    "이에 따른 일정액의 수수료를 제공받습니다."
)

_TOSS_TOKEN = {"value": None, "expires_at": 0.0}
_TOSS_LINKS = {}   # tacaId -> shortUrl (in-process cache; one run = one batch)


def _env(name):
    return os.environ.get(name, "").strip()


def toss_enabled():
    return bool(
        _env("TOSS_SHARELINK_ACCESS_KEY")
        and _env("TOSS_SHARELINK_SECRET_KEY")
        and _env("TOSS_SHARELINK_PUBLISHER_ID")
    )


def coupang_enabled():
    return bool(_env("COUPANG_PARTNERS_ACCESS_KEY") and _env("COUPANG_PARTNERS_SECRET_KEY"))


def _post(url, data, headers, timeout=15):
    request = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


# ---------- Toss Shopping Sharelink ----------

def _toss_token():
    now = time.time()
    if _TOSS_TOKEN["value"] and _TOSS_TOKEN["expires_at"] > now + 30:
        return _TOSS_TOKEN["value"]
    body = urllib.parse.urlencode({
        "grant_type": "client_credentials",
        "client_id": _env("TOSS_SHARELINK_ACCESS_KEY"),
        "client_secret": _env("TOSS_SHARELINK_SECRET_KEY"),
        "scope": "sharelink:read sharelink:write",
    }).encode("utf-8")
    payload = _post(
        "https://oauth2.cert.toss.im/token",
        body,
        {"Content-Type": "application/x-www-form-urlencoded"},
    )
    token = payload.get("access_token")
    if not token:
        raise ValueError("toss token response missing access_token")
    _TOSS_TOKEN["value"] = token
    _TOSS_TOKEN["expires_at"] = now + int(payload.get("expires_in") or 3600)
    return token


def _toss_short_link(url):
    """Return a https://toss.shopping/_m/... short link for a Toss product URL."""
    match = re.search(r"/t/(\d+)", url)
    if not match:
        return None
    taca_id = int(match.group(1))
    if taca_id in _TOSS_LINKS:
        return _TOSS_LINKS[taca_id]
    token = _toss_token()
    payload = _post(
        "https://sharelink.toss.im/openapi/links",
        json.dumps({
            "landingType": "PRODUCT",
            "tacaId": taca_id,
            "publisherId": _env("TOSS_SHARELINK_PUBLISHER_ID"),
        }).encode("utf-8"),
        {"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    if payload.get("resultType") != "SUCCESS":
        raise ValueError(f"toss sharelink error: {payload.get('error') or payload.get('resultType')}")
    short_url = (payload.get("success") or {}).get("shortUrl")
    if not short_url:
        raise ValueError("toss sharelink response missing shortUrl")
    _TOSS_LINKS[taca_id] = short_url
    return short_url


# ---------- Coupang Partners ----------

def _coupang_authorization(method, path, query):
    access_key = _env("COUPANG_PARTNERS_ACCESS_KEY")
    secret_key = _env("COUPANG_PARTNERS_SECRET_KEY")
    signed_date = datetime.now(timezone.utc).strftime("%y%m%dT%H%M%SZ")
    message = f"{signed_date}{method}{path}{query}"
    signature = hmac.new(secret_key.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).hexdigest()
    return (
        f"CEA algorithm=HmacSHA256, access-key={access_key}, "
        f"signed-date={signed_date}, signature={signature}"
    )


def _coupang_short_link(url):
    """Return a https://link.coupang.com/a/... short link for a Coupang product URL."""
    path = "/v2/providers/affiliate_open_api/apis/openapi/v1/deeplink"
    query = ""
    body = json.dumps({"coupangUrls": [url], "subId": _env("COUPANG_PARTNERS_SUB_ID") or None}).encode("utf-8")
    payload = _post(
        "https://api-gateway.coupang.com" + path + query,
        body,
        {
            "Authorization": _coupang_authorization("POST", path, query),
            "Content-Type": "application/json;charset=UTF-8",
        },
    )
    data = payload.get("data") or []
    if not data or not data[0].get("shortenUrl"):
        raise ValueError(f"coupang deeplink error: {payload.get('rMessage') or payload.get('rCode')}")
    return data[0]["shortenUrl"]


# ---------- public entry ----------

def expand_items(items):
    """Fill affiliate_url / affiliate_kind / affiliate_disclosure on items in place."""
    toss_on = toss_enabled()
    coupang_on = coupang_enabled()
    if not (toss_on or coupang_on):
        return {"toss": False, "coupang": False, "converted": 0}
    converted = 0
    for item in items:
        store_url = item.get("store_url")
        if not store_url:
            continue
        host = urllib.parse.urlparse(store_url).netloc.lower()
        try:
            if toss_on and host.endswith("toss.shopping"):
                short = _toss_short_link(store_url)
                if short:
                    item["affiliate_url"] = short
                    item["affiliate_kind"] = "toss"
                    item["affiliate_disclosure"] = TOSS_DISCLOSURE
                    converted += 1
            elif coupang_on and (host.endswith("coupang.com") or host.endswith("coupang.com.kr")):
                short = _coupang_short_link(store_url)
                if short:
                    item["affiliate_url"] = short
                    item["affiliate_kind"] = "coupang"
                    item["affiliate_disclosure"] = COUPANG_DISCLOSURE
                    converted += 1
        except Exception as error:  # noqa: BLE001 - one bad link must not stop the batch
            print(f"[affiliate] skipped {item.get('id')}: {type(error).__name__}: {error}", flush=True)
    return {"toss": toss_on, "coupang": coupang_on, "converted": converted}
