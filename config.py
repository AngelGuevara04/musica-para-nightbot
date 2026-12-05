from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

SOURCE_DIR = Path(__file__).resolve().parent


def get_data_dir() -> Path:
    """Return persistent directory for config and queue files.

    When running as a compiled .exe (PyInstaller), stores data in
    %APPDATA%/MusicaParaNightbot so updates and moving the .exe preserve settings
    without accidentally sharing personal tokens when copying the .exe.
    """
    if getattr(sys, "frozen", False):
        base = Path(os.environ.get("APPDATA") or Path.home()) / "MusicaParaNightbot"
        base.mkdir(parents=True, exist_ok=True)
        return base
    return SOURCE_DIR


APP_DIR = get_data_dir()
CONFIG_FILE = APP_DIR / "config.json"
QUEUE_FILE = APP_DIR / "queue_backup.json"
HISTORY_FILE = APP_DIR / "stream_history.json"


@dataclass
class AppConfig:
    channel: str = ""
    username: str = ""
    oauth_token: str = ""
    command_prefix: str = "!songs request"
    interval_seconds: int = 180
    retry_delay_seconds: int = 45
    max_song_duration_minutes: int = 8
    dry_run: bool = False
    auto_dj: bool = False
    auto_recommend_enabled: bool = True
    auto_recommend_every_n: int = 2
    sync_nightbot_queue: bool = True
    avoid_live_versions: bool = True
    auto_connect: bool = False
    auto_start: bool = False
    moderator_mode: bool = False
    owner_mode: bool = False
    nightbot_client_id: str = ""
    nightbot_client_secret: str = ""
    nightbot_access_token: str = ""
    nightbot_refresh_token: str = ""
    nightbot_token_expires_at: float = 0.0
    bot_usernames: list[str] = field(
        default_factory=lambda: [
            "streamelements",
            "nightbot",
            "moobot",
            "fossabot",
            "wizebot",
            "streamlabs",
        ]
    )

    def normalized_channel(self) -> str:
        return self.channel.strip().lstrip("#").lower()

    def normalized_username(self) -> str:
        return self.username.strip().lstrip("@").lower()

    def normalized_token(self) -> str:
        token = self.oauth_token.strip()
        if token and not token.startswith("oauth:"):
            return f"oauth:{token}"
        return token


def load_config() -> AppConfig:
    if not CONFIG_FILE.exists():
        return AppConfig()
    try:
        raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        valid_fields = {f.name for f in AppConfig.__dataclass_fields__.values()}
        filtered = {k: v for k, v in raw.items() if k in valid_fields}
        return AppConfig(**filtered)
    except Exception:
        return AppConfig()


def save_config(config: AppConfig) -> None:
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(
        json.dumps(asdict(config), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def save_queue_backup(songs: list[dict]) -> None:
    try:
        QUEUE_FILE.parent.mkdir(parents=True, exist_ok=True)
        QUEUE_FILE.write_text(
            json.dumps(songs, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception:
        pass


def load_queue_backup() -> list[dict]:
    if not QUEUE_FILE.exists():
        return []
    try:
        data = json.loads(QUEUE_FILE.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return data
    except Exception:
        pass
    return []


def save_stream_history(songs: list[dict]) -> None:
    try:
        HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        HISTORY_FILE.write_text(
            json.dumps(songs[:20], indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception:
        pass


def load_stream_history() -> list[dict]:
    if not HISTORY_FILE.exists():
        return []
    try:
        data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return data[:20]
    except Exception:
        pass
    return []
