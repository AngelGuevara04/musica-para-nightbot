from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from youtube_service import SongItem

NIGHTBOT_API_BASE = "https://api.nightbot.tv/1"
USER_AGENT = "TwitchSongRequester/1.0"


@dataclass
class NightbotTrack:
    video_id: str
    title: str
    artist: str
    duration: int | None
    requester: str
    provider: str
    url: str

    def formatted_duration(self) -> str:
        if not self.duration or self.duration <= 0:
            return "--:--"
        total = int(self.duration)
        hours, rem = divmod(total, 3600)
        minutes, seconds = divmod(rem, 60)
        if hours:
            return f"{hours}:{minutes:02d}:{seconds:02d}"
        return f"{minutes}:{seconds:02d}"

    def to_song_item(self) -> SongItem:
        return SongItem(
            video_id=self.video_id,
            title=self.title,
            channel=self.artist,
            duration=self.duration,
            url=self.url,
        )


@dataclass
class NightbotQueueState:
    channel_name: str
    requests_enabled: bool
    current_song: NightbotTrack | None
    upcoming: list[NightbotTrack]
    fetched_at: float

    def all_video_ids(self) -> set[str]:
        ids: set[str] = set()
        if self.current_song and self.current_song.video_id:
            ids.add(self.current_song.video_id)
        for item in self.upcoming:
            if item.video_id:
                ids.add(item.video_id)
        return ids


def _parse_nightbot_entry(entry: dict | None) -> NightbotTrack | None:
    if not isinstance(entry, dict):
        return None
    track = entry.get("track") or {}
    if not isinstance(track, dict):
        return None

    provider = str(track.get("provider") or "youtube").lower()
    provider_id = str(track.get("providerId") or "").strip()
    title = str(track.get("title") or "Sin título").strip()
    artist = str(track.get("artist") or "").strip()
    duration_raw = track.get("duration")
    duration = int(duration_raw) if isinstance(duration_raw, (int, float)) else None

    user = entry.get("user") or {}
    requester = str(user.get("displayName") or user.get("name") or "AutoDJ").strip()

    url = str(track.get("url") or "").strip()
    if not url and provider == "youtube" and provider_id:
        url = f"https://youtu.be/{provider_id}"

    return NightbotTrack(
        video_id=provider_id,
        title=title,
        artist=artist,
        duration=duration,
        requester=requester,
        provider=provider,
        url=url,
    )


class NightbotService:
    """Reads a streamer's public Nightbot song request queue."""

    def __init__(self) -> None:
        self._channel_id_cache: dict[str, str] = {}

    @staticmethod
    def public_url(channel_name: str) -> str:
        clean = channel_name.strip().lstrip("#").lower()
        return f"https://nightbot.tv/t/{urllib.parse.quote(clean)}/song_requests"

    def _get_json(self, url: str, headers: dict[str, str] | None = None) -> dict:
        req_headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if headers:
            req_headers.update(headers)
        req = urllib.request.Request(url, headers=req_headers)
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8", errors="ignore"))

    def resolve_channel_id(self, channel_name: str) -> str:
        clean = channel_name.strip().lstrip("#").lower()
        if not clean:
            raise ValueError("No hay un canal de Twitch configurado.")
        if clean in self._channel_id_cache:
            return self._channel_id_cache[clean]

        url = f"{NIGHTBOT_API_BASE}/channels/t/{urllib.parse.quote(clean)}"
        data = self._get_json(url)
        ch = data.get("channel") or {}
        ch_id = str(ch.get("_id") or "").strip()
        if not ch_id:
            raise ValueError(f"No se encontró el canal '{clean}' en Nightbot.")
        self._channel_id_cache[clean] = ch_id
        return ch_id

    def fetch_queue(self, channel_name: str) -> NightbotQueueState:
        clean = channel_name.strip().lstrip("#").lower()
        ch_id = self.resolve_channel_id(clean)

        url = f"{NIGHTBOT_API_BASE}/song_requests/queue"
        data = self._get_json(url, headers={"Nightbot-Channel": ch_id})

        current = _parse_nightbot_entry(data.get("_currentSong"))
        raw_queue = data.get("queue") or []
        upcoming = [
            parsed
            for item in raw_queue
            if (parsed := _parse_nightbot_entry(item)) is not None
        ]
        requests_enabled = bool(data.get("_requestsEnabled", True))

        return NightbotQueueState(
            channel_name=clean,
            requests_enabled=requests_enabled,
            current_song=current,
            upcoming=upcoming,
            fetched_at=time.time(),
        )
