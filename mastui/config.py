from pathlib import Path
from dotenv import dotenv_values
import json
import logging
import os
import re

from mastui.languages import (
    dedupe_language_codes,
    get_default_language_codes,
)
from mastui.utils import clean_host

log = logging.getLogger(__name__)

MAX_REMOTE_TIMELINES = 5
REMOTE_TIMELINE_SCOPES = ("local", "federated")
BUILTIN_TIMELINE_ORDER = ("home", "local", "notifications", "federated", "direct")
BUILTIN_TIMELINE_LABELS = {
    "home": "Home",
    "local": "Local",
    "notifications": "Notifications",
    "federated": "Federated",
    "direct": "Direct Messages",
}


def default_timeline_order(remote_timelines: list[dict] | None = None) -> list[str]:
    """Return the default column order for built-in and remote timelines."""
    remote_ids = []
    for entry in remote_timelines or []:
        if not isinstance(entry, dict):
            continue
        rid = entry.get("id")
        if not rid and entry.get("host"):
            rid = make_remote_timeline_id(
                str(entry["host"]), str(entry.get("scope", "local"))
            )
        if rid:
            remote_ids.append(rid)
    return ["home", "local", "notifications", "federated", *remote_ids, "direct"]


def normalize_timeline_order(
    raw_order: list[str] | None,
    remote_timelines: list[dict] | None = None,
) -> list[str]:
    """Normalize a stored timeline order against currently valid timeline IDs."""
    valid_defaults = default_timeline_order(remote_timelines)
    valid_set = set(valid_defaults)

    ordered: list[str] = []
    seen: set[str] = set()
    for item in raw_order or []:
        tid = str(item).strip()
        if tid and tid in valid_set and tid not in seen:
            ordered.append(tid)
            seen.add(tid)

    # Append any newly added or missing timelines in default relative order
    for tid in valid_defaults:
        if tid not in seen:
            if tid.startswith("remote-") and "direct" in ordered:
                direct_idx = ordered.index("direct")
                ordered.insert(direct_idx, tid)
            else:
                ordered.append(tid)
            seen.add(tid)

    return ordered


def make_remote_timeline_id(host: str, scope: str = "local") -> str:
    """Create a deterministic, Textual-safe widget ID for a remote timeline."""
    normalized_host = clean_host(host) or host.strip().lower()
    sanitized_host = re.sub(r"[^a-zA-Z0-9_-]", "_", normalized_host)
    normalized_scope = scope if scope in REMOTE_TIMELINE_SCOPES else "local"
    return f"remote-{sanitized_host}-{normalized_scope}"


def normalize_remote_timeline_entry(entry: dict) -> dict | None:
    """Normalize and validate a remote timeline configuration dictionary."""
    if not isinstance(entry, dict):
        return None
    host = clean_host(str(entry.get("host", "")))
    if not host:
        return None
    scope = str(entry.get("scope", "local")).lower()
    if scope not in REMOTE_TIMELINE_SCOPES:
        scope = "local"
    try:
        interval = round(float(entry.get("auto_refresh_interval", 2.0)), 2)
    except (TypeError, ValueError):
        interval = 2.0
    if interval <= 0:
        interval = 2.0

    return {
        "id": make_remote_timeline_id(host, scope),
        "host": host,
        "scope": scope,
        "enabled": bool(entry.get("enabled", True)),
        "auto_refresh": bool(entry.get("auto_refresh", True)),
        "auto_refresh_interval": interval,
    }


def _restrict_file_permissions(path: Path) -> None:
    """Best-effort permission hardening for secret-bearing files."""
    if os.name != "posix":
        return
    try:
        os.chmod(path, 0o600)
    except OSError as exc:
        log.debug("Could not set restrictive permissions on %s: %s", path, exc)


class Config:
    def __init__(self, profile_path: Path = None):
        if profile_path:
            self.profile_path = profile_path
        else:
            # Fallback for old single-profile structure
            self.profile_path = Path.home() / ".config" / "mastui"
        
        self.profile_name = self.profile_path.name

        self.image_cache_dir = self.profile_path / "image_cache"
        self.image_cache_dir.mkdir(parents=True, exist_ok=True)
        self.env_file = self.profile_path / ".env"
        
        config_values = {}
        if self.env_file.exists():
            config_values = dotenv_values(self.env_file)
            log.debug(f"Loaded config from {self.env_file}")
        else:
            log.warning(f"Config file not found: {self.env_file}")


        self.mastodon_host = config_values.get("MASTODON_HOST")
        self.mastodon_client_id = config_values.get("MASTODON_CLIENT_ID")
        self.mastodon_client_secret = config_values.get("MASTODON_CLIENT_SECRET")
        self.mastodon_access_token = config_values.get("MASTODON_ACCESS_TOKEN")
        self.ssl_verify = True
        
        self.theme = config_values.get("THEME", "textual-dark")
        self.preferred_dark_theme = config_values.get("PREFERRED_DARK_THEME", "textual-dark")
        self.preferred_light_theme = config_values.get("PREFERRED_LIGHT_THEME", "textual-light")

        # Auto-refresh settings
        self.home_auto_refresh = config_values.get("HOME_AUTO_REFRESH", "on") == "on"
        self.home_auto_refresh_interval = float(config_values.get("HOME_AUTO_REFRESH_INTERVAL", "2"))
        self.local_auto_refresh = config_values.get("LOCAL_AUTO_REFRESH", "on") == "on"
        self.local_auto_refresh_interval = float(config_values.get("LOCAL_AUTO_REFRESH_INTERVAL", "2"))
        self.notifications_auto_refresh = config_values.get("NOTIFICATIONS_AUTO_REFRESH", "on") == "on"
        self.notifications_auto_refresh_interval = float(config_values.get("NOTIFICATIONS_AUTO_REFRESH_INTERVAL", "10"))
        self.federated_auto_refresh = config_values.get("FEDERATED_AUTO_REFRESH", "on") == "on"
        self.federated_auto_refresh_interval = float(config_values.get("FEDERATED_AUTO_REFRESH_INTERVAL", "2"))

        # Image settings
        self.image_support = config_values.get("IMAGE_SUPPORT", "off") == "on"
        self.image_renderer = config_values.get("IMAGE_RENDERER", "ansi")
        self.auto_prune_cache = config_values.get("AUTO_PRUNE_CACHE", "on") == "on"

        # Timeline settings
        self.home_timeline_enabled = config_values.get("HOME_TIMELINE_ENABLED", "on") == "on"
        self.local_timeline_enabled = config_values.get("LOCAL_TIMELINE_ENABLED", "off") == "on"
        self.notifications_timeline_enabled = config_values.get("NOTIFICATIONS_TIMELINE_ENABLED", "on") == "on"
        self.federated_timeline_enabled = config_values.get("FEDERATED_TIMELINE_ENABLED", "on") == "on"
        self.direct_timeline_enabled = config_values.get("DIRECT_TIMELINE_ENABLED", "on") == "on"
        self.force_single_column = config_values.get("FORCE_SINGLE_COLUMN", "off") == "on"

        # Notification settings
        self.notifications_popups_mentions = config_values.get("NOTIFICATIONS_POPUPS_MENTIONS", "off") == "on"
        self.notifications_popups_follows = config_values.get("NOTIFICATIONS_POPUPS_FOLLOWS", "off") == "on"
        self.notifications_popups_reblogs = config_values.get("NOTIFICATIONS_POPUPS_REBLOGS", "off") == "on"
        self.notifications_popups_favourites = config_values.get("NOTIFICATIONS_POPUPS_FAVOURITES", "off") == "on"

        # Language preferences for composer
        stored_languages = config_values.get("POST_LANGUAGES", "")
        if stored_languages:
            parsed_languages = dedupe_language_codes(stored_languages.split(","))
        else:
            parsed_languages = []
        if not parsed_languages:
            parsed_languages = get_default_language_codes()
        self.post_languages = parsed_languages

        self.remote_timelines_file = self.profile_path / "remote_timelines.json"
        self.remote_timelines: list[dict] = self._load_remote_timelines()

        stored_order = config_values.get("TIMELINE_ORDER", "")
        raw_order = [part.strip() for part in stored_order.split(",") if part.strip()] if stored_order else None
        self.timeline_order: list[str] = normalize_timeline_order(
            raw_order, self.remote_timelines
        )

    def _load_remote_timelines(self) -> list[dict]:
        """Load configured remote timelines from the profile directory."""
        if not self.remote_timelines_file.exists():
            return []
        try:
            with open(self.remote_timelines_file, "r", encoding="utf-8") as f:
                raw = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            log.warning(
                "Could not read remote timelines from %s: %s",
                self.remote_timelines_file,
                e,
            )
            return []
        if not isinstance(raw, list):
            return []
        result: list[dict] = []
        seen_ids: set[str] = set()
        for entry in raw:
            normalized = normalize_remote_timeline_entry(entry)
            if not normalized:
                continue
            if normalized["id"] in seen_ids:
                continue
            seen_ids.add(normalized["id"])
            result.append(normalized)
            if len(result) >= MAX_REMOTE_TIMELINES:
                break
        return result

    def save_remote_timelines(self) -> None:
        """Persist configured remote timelines to the profile directory."""
        normalized: list[dict] = []
        seen_ids: set[str] = set()
        for entry in self.remote_timelines:
            item = normalize_remote_timeline_entry(entry)
            if not item or item["id"] in seen_ids:
                continue
            seen_ids.add(item["id"])
            normalized.append(item)
            if len(normalized) >= MAX_REMOTE_TIMELINES:
                break
        self.remote_timelines = normalized
        try:
            self.profile_path.mkdir(parents=True, exist_ok=True)
            with open(self.remote_timelines_file, "w", encoding="utf-8") as f:
                json.dump(self.remote_timelines, f, indent=2)
        except OSError as e:
            log.error(
                "Could not save remote timelines to %s: %s",
                self.remote_timelines_file,
                e,
            )

    def get_remote_timeline(self, timeline_id: str) -> dict | None:
        """Look up a configured remote timeline by its timeline ID."""
        for entry in self.remote_timelines:
            if entry.get("id") == timeline_id:
                return entry
        return None

    def get_ordered_timeline_ids(self) -> list[str]:
        """Return the normalized, persistent order of all known timeline IDs."""
        self.timeline_order = normalize_timeline_order(
            self.timeline_order, self.remote_timelines
        )
        return list(self.timeline_order)


    def save_config(self):
        self.save_remote_timelines()
        ordered_ids = self.get_ordered_timeline_ids()
        with open(self.env_file, "w") as f:
            if self.mastodon_host:
                f.write(f"MASTODON_HOST={self.mastodon_host}\n")
            if self.mastodon_client_id:
                f.write(f"MASTODON_CLIENT_ID={self.mastodon_client_id}\n")
            if self.mastodon_client_secret:
                f.write(f"MASTODON_CLIENT_SECRET={self.mastodon_client_secret}\n")
            if self.mastodon_access_token:
                f.write(f"MASTODON_ACCESS_TOKEN={self.mastodon_access_token}\n")
            if self.theme:
                f.write(f"THEME={self.theme}\n")
            if self.preferred_dark_theme:
                f.write(f"PREFERRED_DARK_THEME={self.preferred_dark_theme}\n")
            if self.preferred_light_theme:
                f.write(f"PREFERRED_LIGHT_THEME={self.preferred_light_theme}\n")
            
            f.write(f"HOME_AUTO_REFRESH={'on' if self.home_auto_refresh else 'off'}\n")
            f.write(f"HOME_AUTO_REFRESH_INTERVAL={self.home_auto_refresh_interval}\n")
            f.write(f"LOCAL_AUTO_REFRESH={'on' if self.local_auto_refresh else 'off'}\n")
            f.write(f"LOCAL_AUTO_REFRESH_INTERVAL={self.local_auto_refresh_interval}\n")
            f.write(f"NOTIFICATIONS_AUTO_REFRESH={'on' if self.notifications_auto_refresh else 'off'}\n")
            f.write(f"NOTIFICATIONS_AUTO_REFRESH_INTERVAL={self.notifications_auto_refresh_interval}\n")
            f.write(f"FEDERATED_AUTO_REFRESH={'on' if self.federated_auto_refresh else 'off'}\n")
            f.write(f"FEDERATED_AUTO_REFRESH_INTERVAL={self.federated_auto_refresh_interval}\n")
            f.write(f"IMAGE_SUPPORT={'on' if self.image_support else 'off'}\n")
            f.write(f"IMAGE_RENDERER={self.image_renderer}\n")
            f.write(f"AUTO_PRUNE_CACHE={'on' if self.auto_prune_cache else 'off'}\n")
            f.write(f"HOME_TIMELINE_ENABLED={'on' if self.home_timeline_enabled else 'off'}\n")
            f.write(f"LOCAL_TIMELINE_ENABLED={'on' if self.local_timeline_enabled else 'off'}\n")
            f.write(f"NOTIFICATIONS_TIMELINE_ENABLED={'on' if self.notifications_timeline_enabled else 'off'}\n")
            f.write(f"FEDERATED_TIMELINE_ENABLED={'on' if self.federated_timeline_enabled else 'off'}\n")
            f.write(f"DIRECT_TIMELINE_ENABLED={'on' if self.direct_timeline_enabled else 'off'}\n")
            f.write(f"FORCE_SINGLE_COLUMN={'on' if self.force_single_column else 'off'}\n")
            f.write(f"NOTIFICATIONS_POPUPS_MENTIONS={'on' if self.notifications_popups_mentions else 'off'}\n")
            f.write(f"NOTIFICATIONS_POPUPS_FOLLOWS={'on' if self.notifications_popups_follows else 'off'}\n")
            f.write(f"NOTIFICATIONS_POPUPS_REBLOGS={'on' if self.notifications_popups_reblogs else 'off'}\n")
            f.write(f"NOTIFICATIONS_POPUPS_FAVOURITES={'on' if self.notifications_popups_favourites else 'off'}\n")
            f.write(f"POST_LANGUAGES={','.join(self.post_languages)}\n")
            f.write(f"TIMELINE_ORDER={','.join(ordered_ids)}\n")
        _restrict_file_permissions(self.env_file)

    def save_credentials(self, host, client_id, client_secret, access_token):
        self.mastodon_host = host
        self.mastodon_client_id = client_id
        self.mastodon_client_secret = client_secret
        self.mastodon_access_token = access_token
        self.save_config()
