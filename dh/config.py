import os
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("DH_DATA", ROOT / "data"))
DB_PATH = DATA / "hunter.db"
DOSSIERS = DATA / "dossiers"
TOKEN_FILE = Path.home() / ".config" / "drupal-hunter" / "gitlab_token"


def load_projects() -> dict:
    """Return {"pool": {...}, "filters": {...}, "ai": {...}, "projects": {machine_name: {...}}}."""
    raw = tomllib.loads((ROOT / "projects.toml").read_text())
    projects = {}
    for group, spec in raw.get("groups", {}).items():
        for name, nid in spec.get("drupalorg", {}).items():
            projects[name] = {"group": group, "source": "drupalorg", "nid": nid}
        for name in spec.get("gitlab", []):
            projects[name] = {"group": group, "source": "gitlab"}
    pool = {"size": 100, "statuses": ["active", "needs_work", "needs_review"], **raw.get("pool", {})}
    ai = {"model": "claude-opus-5-5", "effort": "medium", "hunt_size": 5, **raw.get("ai", {})}
    return {"pool": pool, "filters": raw.get("filters", {}), "ai": ai, "projects": projects}


def load_profile() -> dict:
    path = ROOT / "profile.toml"
    return tomllib.loads(path.read_text()) if path.exists() else {}


def gitlab_token() -> str | None:
    """A read_api token for git.drupalcode.org; needed to read GitLab comments."""
    if token := os.environ.get("DH_GITLAB_TOKEN"):
        return token.strip()
    if TOKEN_FILE.exists():
        return TOKEN_FILE.read_text().strip() or None
    return None
