"""
Daily Kite login page, made for a phone.

Bookmark the page. Each trading morning:
  1. Open the bookmark and tap "Log in with Zerodha".
  2. Sign in on Zerodha's own page (password and app code stay with Zerodha).
  3. Zerodha sends you back to /callback. This page swaps the one-time
     request_token for today's access token, saves it in Secret Manager
     (secret "kite-access-token") and shows "Logged in for today".

Safety:
  - The access token is never shown on screen or written to the logs.
  - A login is accepted only if Zerodha says it belongs to ALLOWED_USER_ID
    (your Zerodha client ID). Anyone else's login is refused and not saved.
  - Nothing here stores your password or app code.

Secrets read: kite-api-key, kite-api-secret. Secret written: kite-access-token.
"""

import hashlib
import html
import os
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from flask import Flask, request

IST = ZoneInfo("Asia/Kolkata")
PROJECT_ID = os.environ.get("GCP_PROJECT", "damnal-wealth")
ALLOWED_USER_ID = os.environ.get("ALLOWED_USER_ID", "").strip().upper()
API_KEY_SECRET = os.environ.get("KITE_API_KEY_SECRET", "kite-api-key")
API_SECRET_SECRET = os.environ.get("KITE_API_SECRET_SECRET", "kite-api-secret")
ACCESS_TOKEN_SECRET = os.environ.get("KITE_ACCESS_TOKEN_SECRET", "kite-access-token")

app = Flask(__name__)


# ---------------------------------------------------------------------------
# Secret Manager
# ---------------------------------------------------------------------------

def secrets():
    from google.cloud import secretmanager
    return secretmanager.SecretManagerServiceClient()


def read_secret(name):
    path = f"projects/{PROJECT_ID}/secrets/{name}/versions/latest"
    return secrets().access_secret_version(name=path).payload.data.decode().strip()


def save_token(value):
    """Add today's token as a new version, then switch off older versions."""
    from google.cloud import secretmanager
    client = secrets()
    parent = f"projects/{PROJECT_ID}/secrets/{ACCESS_TOKEN_SECRET}"
    new = client.add_secret_version(parent=parent, payload={"data": value.encode()})
    for v in client.list_secret_versions(parent=parent):
        if v.name != new.name and v.state == secretmanager.SecretVersion.State.ENABLED:
            client.destroy_secret_version(name=v.name)


# ---------------------------------------------------------------------------
# Kite
# ---------------------------------------------------------------------------

def checksum(api_key, request_token, api_secret):
    return hashlib.sha256(f"{api_key}{request_token}{api_secret}".encode()).hexdigest()


def exchange(api_key, api_secret, request_token):
    """request_token -> Kite session data (includes user_id and access_token)."""
    r = requests.post("https://api.kite.trade/session/token",
                      headers={"X-Kite-Version": "3"},
                      data={"api_key": api_key, "request_token": request_token,
                            "checksum": checksum(api_key, request_token, api_secret)},
                      timeout=30)
    if r.status_code != 200:
        return None
    return r.json().get("data")


def token_works(api_key):
    """Is the saved token still good? Returns the Zerodha user ID, or None."""
    try:
        token = read_secret(ACCESS_TOKEN_SECRET)
        r = requests.get("https://api.kite.trade/user/profile",
                         headers={"X-Kite-Version": "3",
                                  "Authorization": f"token {api_key}:{token}"},
                         timeout=15)
        return r.json()["data"]["user_id"] if r.status_code == 200 else None
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------

PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Dhamnal Wealth: Kite login</title>
<style>
body{{margin:0;font:18px/1.5 system-ui,sans-serif;background:#fff;color:#111;display:grid;place-items:center;min-height:100vh}}
main{{max-width:420px;padding:24px;text-align:center}}
h1{{font-size:26px;margin:0 0 12px}}
.ok{{color:#00804a}} .bad{{color:#c4271c}}
a.btn{{display:block;margin-top:20px;padding:16px;border-radius:12px;background:#0a5cff;color:#fff;text-decoration:none;font-weight:700}}
small{{color:#666;display:block;margin-top:16px}}
@media(prefers-color-scheme:dark){{body{{background:#0e1116;color:#eee}} small{{color:#9aa}}}}
</style></head><body><main>{body}</main></body></html>"""


def page(body, status=200):
    return PAGE.format(body=body), status, {"Cache-Control": "no-store",
                                            "Content-Type": "text/html; charset=utf-8"}


def login_url(api_key):
    return f"https://kite.zerodha.com/connect/login?v=3&api_key={html.escape(api_key)}"


def now_text():
    return datetime.now(IST).strftime("%d %b %Y, %I:%M %p IST")


@app.route("/")
def home():
    api_key = read_secret(API_KEY_SECRET)
    user = token_works(api_key)
    if user:
        status = '<h1 class="ok">Logged in for today</h1><p>Kite is connected. Nothing to do.</p>'
    else:
        status = '<h1>Kite login needed</h1><p>Tap below and sign in to Zerodha.</p>'
    return page(f'{status}<a class="btn" href="{login_url(api_key)}">Log in with Zerodha</a>'
                f'<small>Checked {now_text()}</small>')


@app.route("/callback")
def callback():
    request_token = request.args.get("request_token", "")
    if request.args.get("status") != "success" or not request_token.isalnum():
        return page('<h1 class="bad">Login not completed</h1><p>Please try again.</p>'
                    '<a class="btn" href="/">Back</a>', 400)
    if not ALLOWED_USER_ID:
        return page('<h1 class="bad">Not set up yet</h1><p>ALLOWED_USER_ID is missing.</p>', 500)

    api_key = read_secret(API_KEY_SECRET)
    session = exchange(api_key, read_secret(API_SECRET_SECRET), request_token)
    if not session or not session.get("access_token"):
        return page('<h1 class="bad">Zerodha did not accept this login</h1>'
                    '<p>The link works once and only for a few minutes. Please log in again.</p>'
                    '<a class="btn" href="/">Back</a>', 400)
    if str(session.get("user_id", "")).upper() != ALLOWED_USER_ID:
        print("Refused a login from a different Zerodha account.")
        return page('<h1 class="bad">This Zerodha account is not allowed</h1>', 403)

    save_token(session["access_token"])
    print(f"Kite login saved for {ALLOWED_USER_ID} at {now_text()}.")
    return page('<h1 class="ok">Logged in for today</h1>'
                '<p>Saved. The data jobs can use Kite until about 6 AM tomorrow.</p>'
                f'<small>{now_text()}</small>')


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)))
