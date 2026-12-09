"""Where the Kite access token and API secret live.

- In the cloud we use Google Secret Manager, so no secret is ever in code or chat.
- On your laptop you can use TOKEN_STORE=file for quick tests (token saved to a
  local file that is git-ignored). The API secret can then come from the
  KITE_API_SECRET environment variable.
"""
import os
from pathlib import Path

from .settings import Settings


def _sm_client():
    from google.cloud import secretmanager  # imported lazily so tests don't need it
    return secretmanager.SecretManagerServiceClient()


def _read_secret(project: str, name: str) -> str:
    client = _sm_client()
    path = f"projects/{project}/secrets/{name}/versions/latest"
    return client.access_secret_version(name=path).payload.data.decode("utf-8").strip()


def _write_secret(project: str, name: str, value: str) -> None:
    """Add a new version and destroy older ones (keeps Secret Manager tidy and cheap)."""
    from google.cloud import secretmanager
    client = _sm_client()
    parent = f"projects/{project}/secrets/{name}"
    new_version = client.add_secret_version(parent=parent, payload={"data": value.encode("utf-8")})
    for version in client.list_secret_versions(request={"parent": parent, "filter": "state:ENABLED"}):
        if version.name != new_version.name:
            client.destroy_secret_version(request={"name": version.name})
    _ = secretmanager  # keep import explicit for readers


def get_api_secret(s: Settings) -> str:
    if os.environ.get("KITE_API_SECRET"):
        return os.environ["KITE_API_SECRET"]
    return _read_secret(s.gcp_project, s.api_secret_name)


def save_access_token(s: Settings, token: str) -> None:
    if s.token_store == "file":
        path = Path(s.token_file)
        path.write_text(token)
        path.chmod(0o600)
    else:
        _write_secret(s.gcp_project, s.token_secret_name, token)


def load_access_token(s: Settings) -> str:
    if s.token_store == "file":
        path = Path(s.token_file)
        if not path.exists():
            raise SystemExit("No Kite token found. Run `./kite login` first.")
        return path.read_text().strip()
    return _read_secret(s.gcp_project, s.token_secret_name)
