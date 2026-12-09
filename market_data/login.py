"""
Backup daily Kite login, for when the phone login page (kite_login/) is not
available. Run in Cloud Shell:

    python3 login.py

1. It prints a Zerodha login link. Open it, sign in to Zerodha as usual.
2. Zerodha sends your browser to your app's redirect page. Copy the full
   address from the browser's address bar and paste it here.
3. It swaps that for today's access token and saves it in Secret Manager
   (secret "kite-access-token"). Nothing is shown on screen or saved on disk.

Needs two secrets already in Secret Manager: kite-api-key and kite-api-secret.
The token stops working around 6 AM the next day, so this is done once a day.
"""

import hashlib
import os
import sys
from urllib.parse import parse_qs, urlparse

import requests

PROJECT_ID = os.environ.get("GCP_PROJECT", "damnal-wealth")


def secret_client():
    from google.cloud import secretmanager
    return secretmanager.SecretManagerServiceClient()


def read_secret(client, name):
    path = f"projects/{PROJECT_ID}/secrets/{name}/versions/latest"
    return client.access_secret_version(name=path).payload.data.decode().strip()


def save_secret(client, name, value):
    """Add today's value as a new version and switch off the older ones."""
    from google.cloud import secretmanager
    parent = f"projects/{PROJECT_ID}/secrets/{name}"
    try:
        client.get_secret(name=parent)
    except Exception:  # noqa: BLE001 - first time: create the secret
        client.create_secret(parent=f"projects/{PROJECT_ID}", secret_id=name,
                             secret={"replication": {"automatic": {}}})
    new = client.add_secret_version(parent=parent, payload={"data": value.encode()})
    for v in client.list_secret_versions(parent=parent):
        if v.name != new.name and v.state == secretmanager.SecretVersion.State.ENABLED:
            client.destroy_secret_version(name=v.name)


def request_token_from(text):
    text = text.strip()
    if "request_token=" not in text:
        return text  # they pasted just the token
    return parse_qs(urlparse(text).query).get("request_token", [""])[0]


def checksum(api_key, request_token, api_secret):
    return hashlib.sha256(f"{api_key}{request_token}{api_secret}".encode()).hexdigest()


def main():
    client = secret_client()
    api_key = read_secret(client, "kite-api-key")
    api_secret = read_secret(client, "kite-api-secret")

    print("\n1. Open this link and sign in to Zerodha:\n")
    print(f"   https://kite.zerodha.com/connect/login?v=3&api_key={api_key}\n")
    pasted = input("2. Paste the full address your browser lands on: ")
    request_token = request_token_from(pasted)
    if not request_token:
        sys.exit("No request_token found in what you pasted. Please try again.")

    r = requests.post("https://api.kite.trade/session/token",
                      headers={"X-Kite-Version": "3"},
                      data={"api_key": api_key, "request_token": request_token,
                            "checksum": checksum(api_key, request_token, api_secret)},
                      timeout=30)
    if r.status_code != 200:
        sys.exit(f"Kite did not accept the login (HTTP {r.status_code}). "
                 "The pasted address works only once and for a few minutes; log in again.")
    save_secret(client, "kite-access-token", r.json()["data"]["access_token"])
    print("\n3. Done. Today's Kite login is saved. The market data jobs can run until ~6 AM tomorrow.")


if __name__ == "__main__":
    main()
