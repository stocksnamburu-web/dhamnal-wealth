"""Daily Kite login. Run this once per trading day, on your own computer.

Kite access tokens expire every morning (around 6 AM IST), and Zerodha requires
a human to log in, so this step can't be skipped or automated.

  1. ./kite login
  2. Open the link it prints, log in to Kite as usual.
  3. Kite sends your browser to your redirect URL. Copy the FULL address from
     the browser bar and paste it here (in your terminal, never in a chat).
  4. The token is saved to Secret Manager, where the cloud job picks it up.
"""
from urllib.parse import parse_qs, urlparse

from kiteconnect import KiteConnect

from pipeline.credentials import get_api_secret, save_access_token
from pipeline.settings import load_settings


def extract_request_token(text: str) -> str:
    text = text.strip()
    if "request_token=" in text:
        return parse_qs(urlparse(text).query)["request_token"][0]
    return text  # they pasted just the token


def main():
    s = load_settings()
    kite = KiteConnect(api_key=s.kite_api_key)
    print("\n1) Open this link and log in to Kite:\n")
    print("   " + kite.login_url() + "\n")
    pasted = input("2) Paste the full address you were redirected to: ")
    session = kite.generate_session(extract_request_token(pasted), api_secret=get_api_secret(s))
    save_access_token(s, session["access_token"])
    where = "local file " + s.token_file if s.token_store == "file" else "Secret Manager"
    print(f"\nLogged in as {session.get('user_id')}. Token saved to {where}. Valid until ~6 AM tomorrow.")


if __name__ == "__main__":
    main()
