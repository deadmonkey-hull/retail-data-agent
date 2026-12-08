from dataclasses import dataclass, field
from pathlib import Path

import yaml

ACCESS_FILE = Path(__file__).resolve().parent.parent / "config" / "access.yaml"


class AccessError(Exception):
    pass


@dataclass
class UserAccess:
    user_id: str
    name: str
    role: str
    brands: list[str] = field(default_factory=list)

    @property
    def sees_all(self) -> bool:
        return self.role == "admin"


def load_users(path: Path = ACCESS_FILE) -> dict[str, UserAccess]:
    data = yaml.safe_load(path.read_text()) or {}
    users = {}
    for user_id, cfg in (data.get("users") or {}).items():
        role = cfg.get("role", "manager")
        brands = cfg.get("brands") or []
        if role != "admin" and not brands:
            raise AccessError(f"user {user_id} has no brands configured")
        users[user_id] = UserAccess(user_id, cfg.get("name", user_id), role, list(brands))
    return users


def get_user(user_id: str, path: Path = ACCESS_FILE) -> UserAccess:
    users = load_users(path)
    if user_id not in users:
        raise AccessError(f"unknown user '{user_id}', check config/access.yaml")
    return users[user_id]
