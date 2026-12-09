import importlib.util
import pathlib
from unittest import mock

spec = importlib.util.spec_from_file_location(
    "kite_login_main", pathlib.Path(__file__).resolve().parents[1] / "kite_login" / "main.py")
kl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(kl)


def client(allowed="AB1234"):
    kl.ALLOWED_USER_ID = allowed
    return kl.app.test_client()


def secret(name):
    return {"kite-api-key": "key1", "kite-api-secret": "sec1"}[name]


def test_callback_saves_token_for_the_allowed_account_only():
    with mock.patch.object(kl, "read_secret", side_effect=secret), \
         mock.patch.object(kl, "exchange", return_value={"user_id": "ab1234", "access_token": "TOKEN123"}), \
         mock.patch.object(kl, "save_token") as save:
        r = client().get("/callback?status=success&request_token=abc123")
    assert r.status_code == 200 and b"Logged in for today" in r.data
    assert b"TOKEN123" not in r.data
    save.assert_called_once_with("TOKEN123")


def test_callback_refuses_another_account():
    with mock.patch.object(kl, "read_secret", side_effect=secret), \
         mock.patch.object(kl, "exchange", return_value={"user_id": "ZZ9999", "access_token": "X"}), \
         mock.patch.object(kl, "save_token") as save:
        r = client().get("/callback?status=success&request_token=abc123")
    assert r.status_code == 403 and not save.called


def test_callback_rejects_bad_or_failed_logins():
    with mock.patch.object(kl, "read_secret", side_effect=secret), \
         mock.patch.object(kl, "exchange", return_value=None), \
         mock.patch.object(kl, "save_token") as save:
        c = client()
        assert c.get("/callback?status=cancelled&request_token=abc").status_code == 400
        assert c.get("/callback?status=success&request_token=a%3Cb").status_code == 400
        assert c.get("/callback?status=success&request_token=abc").status_code == 400
    assert not save.called


def test_callback_needs_allowed_user_set():
    with mock.patch.object(kl, "save_token") as save:
        assert client("").get("/callback?status=success&request_token=abc").status_code == 500
    assert not save.called


def test_home_shows_login_button():
    with mock.patch.object(kl, "read_secret", side_effect=secret), \
         mock.patch.object(kl, "token_works", return_value=None):
        r = client().get("/")
    assert b"Log in with Zerodha" in r.data and b"api_key=key1" in r.data
    assert r.headers["Cache-Control"] == "no-store"
