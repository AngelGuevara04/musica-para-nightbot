from __future__ import annotations

import datetime
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Callable

from youtube_service import SongItem

NIGHTBOT_API_BASE = "https://api.nightbot.tv/1"
NIGHTBOT_AUTH_URL = "https://api.nightbot.tv/oauth2/authorize"
NIGHTBOT_TOKEN_URL = "https://api.nightbot.tv/oauth2/token"
NIGHTBOT_REDIRECT_PORT = 18765
NIGHTBOT_REDIRECT_URI = f"http://localhost:{NIGHTBOT_REDIRECT_PORT}/callback"
NIGHTBOT_SCOPE = "song_requests_queue"
USER_AGENT = "MusicaParaNightbot/1.3.0"


@dataclass
class NightbotTrack:
    video_id: str
    title: str
    artist: str
    duration: int | None
    requester: str
    provider: str
    url: str
    started_at: float | None = None
    item_id: str = ""

    def formatted_duration(self) -> str:
        if not self.duration or self.duration <= 0:
            return "--:--"
        total = int(self.duration)
        hours, rem = divmod(total, 3600)
        minutes, seconds = divmod(rem, 60)
        if hours:
            return f"{hours}:{minutes:02d}:{seconds:02d}"
        return f"{minutes}:{seconds:02d}"

    def remaining_seconds(self, now: float | None = None) -> float | None:
        """Estimate seconds left in this track using Nightbot's updatedAt + duration."""
        if not self.duration or self.duration <= 0 or not self.started_at:
            return None
        ref = time.time() if now is None else now
        elapsed = max(0.0, ref - self.started_at)
        return max(0.0, float(self.duration) - elapsed)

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


@dataclass
class NightbotTokenBundle:
    access_token: str
    refresh_token: str
    expires_at: float


def _parse_iso_timestamp(value: object) -> float | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        return dt.timestamp()
    except Exception:
        return None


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

    started_at = _parse_iso_timestamp(entry.get("updatedAt") or entry.get("createdAt"))
    item_id = str(entry.get("_id") or "").strip()

    return NightbotTrack(
        video_id=provider_id,
        title=title,
        artist=artist,
        duration=duration,
        requester=requester,
        provider=provider,
        url=url,
        started_at=started_at,
        item_id=item_id,
    )


class NightbotService:
    """Reads public Nightbot queues and adds songs silently via official Nightbot OAuth2 API."""

    def __init__(self) -> None:
        self._channel_id_cache: dict[str, str] = {}

    @staticmethod
    def public_url(channel_name: str) -> str:
        clean = channel_name.strip().lstrip("#").lower()
        return f"https://nightbot.tv/t/{urllib.parse.quote(clean)}/song_requests"

    @staticmethod
    def build_authorize_url(client_id: str, redirect_uri: str = NIGHTBOT_REDIRECT_URI) -> str:
        params = urllib.parse.urlencode(
            {
                "response_type": "code",
                "client_id": client_id.strip(),
                "redirect_uri": redirect_uri,
                "scope": NIGHTBOT_SCOPE,
            }
        )
        return f"{NIGHTBOT_AUTH_URL}?{params}"

    def _request_json(
        self,
        url: str,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        form_data: dict[str, str] | None = None,
    ) -> dict:
        req_headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if headers:
            req_headers.update(headers)

        body: bytes | None = None
        if form_data is not None:
            body = urllib.parse.urlencode(form_data).encode("utf-8")
            req_headers["Content-Type"] = "application/x-www-form-urlencoded"

        req = urllib.request.Request(url, data=body, headers=req_headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                return json.loads(resp.read().decode("utf-8", errors="ignore"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="ignore")
            detail = err_body
            try:
                parsed = json.loads(err_body)
                detail = str(parsed.get("message") or parsed.get("error_description") or parsed.get("error") or err_body)
            except Exception:
                pass
            raise NightbotAPIError(exc.code, detail.strip() or str(exc)) from exc

    def resolve_channel_id(self, channel_name: str) -> str:
        clean = channel_name.strip().lstrip("#").lower()
        if not clean:
            raise ValueError("No hay un canal de Twitch configurado.")
        if clean in self._channel_id_cache:
            return self._channel_id_cache[clean]

        url = f"{NIGHTBOT_API_BASE}/channels/t/{urllib.parse.quote(clean)}"
        data = self._request_json(url)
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
        data = self._request_json(url, headers={"Nightbot-Channel": ch_id})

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

    # ------------------------------------------------------------------
    # OAuth2 & Silent Direct Queue Addition (Owner / Nightbot Manager)
    # ------------------------------------------------------------------
    def exchange_code_for_token(
        self,
        client_id: str,
        client_secret: str,
        code: str,
        redirect_uri: str = NIGHTBOT_REDIRECT_URI,
    ) -> NightbotTokenBundle:
        data = self._request_json(
            NIGHTBOT_TOKEN_URL,
            method="POST",
            form_data={
                "client_id": client_id.strip(),
                "client_secret": client_secret.strip(),
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri,
                "code": code.strip(),
            },
        )
        access = str(data.get("access_token") or "").strip()
        refresh = str(data.get("refresh_token") or "").strip()
        expires_in = int(data.get("expires_in") or 2592000)
        if not access:
            raise RuntimeError("Nightbot no devolvió un token de acceso válido.")
        return NightbotTokenBundle(
            access_token=access,
            refresh_token=refresh,
            expires_at=time.time() + max(60, expires_in - 120),
        )

    def refresh_access_token(
        self,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        redirect_uri: str = NIGHTBOT_REDIRECT_URI,
    ) -> NightbotTokenBundle:
        data = self._request_json(
            NIGHTBOT_TOKEN_URL,
            method="POST",
            form_data={
                "client_id": client_id.strip(),
                "client_secret": client_secret.strip(),
                "grant_type": "refresh_token",
                "redirect_uri": redirect_uri,
                "refresh_token": refresh_token.strip(),
            },
        )
        access = str(data.get("access_token") or "").strip()
        new_refresh = str(data.get("refresh_token") or refresh_token).strip()
        expires_in = int(data.get("expires_in") or 2592000)
        if not access:
            raise RuntimeError("No se pudo renovar el token de Nightbot.")
        return NightbotTokenBundle(
            access_token=access,
            refresh_token=new_refresh,
            expires_at=time.time() + max(60, expires_in - 120),
        )

    def add_song_to_queue(self, query_or_url: str, access_token: str) -> dict:
        """Silently add a song straight into Nightbot's queue (zero Twitch chat messages)."""
        if not access_token.strip():
            raise ValueError("No hay sesión iniciada en Nightbot.")
        return self._request_json(
            f"{NIGHTBOT_API_BASE}/song_requests/queue",
            method="POST",
            headers={"Authorization": f"Bearer {access_token.strip()}"},
            form_data={"q": query_or_url.strip()},
        )

    def fetch_settings_volume(self, access_token: str) -> int | None:
        """Read current Nightbot song request volume (0-100) using Owner OAuth token."""
        if not access_token.strip():
            return None
        data = self._request_json(
            f"{NIGHTBOT_API_BASE}/song_requests",
            method="GET",
            headers={"Authorization": f"Bearer {access_token.strip()}"},
        )
        settings = data.get("settings") or {}
        vol = settings.get("volume")
        if isinstance(vol, (int, float)):
            return max(0, min(100, int(round(vol))))
        return None

    def queue_action(self, action: str, access_token: str, item_id: str = "") -> dict:
        """Execute official Nightbot queue playback/moderation actions via API (play/pause/skip/promote/delete)."""
        if not access_token.strip():
            raise ValueError("No hay sesión iniciada en Nightbot.")
        headers = {"Authorization": f"Bearer {access_token.strip()}"}
        if action in ("play", "pause", "skip"):
            return self._request_json(
                f"{NIGHTBOT_API_BASE}/song_requests/queue/{action}",
                method="POST",
                headers=headers,
            )
        if action == "promote" and item_id:
            return self._request_json(
                f"{NIGHTBOT_API_BASE}/song_requests/queue/{urllib.parse.quote(item_id)}/promote",
                method="POST",
                headers=headers,
            )
        if action == "delete" and item_id:
            return self._request_json(
                f"{NIGHTBOT_API_BASE}/song_requests/queue/{urllib.parse.quote(item_id)}",
                method="DELETE",
                headers=headers,
            )
        raise ValueError(f"Acción de Nightbot no soportada: {action}")

    def run_oauth_login(
        self,
        client_id: str,
        client_secret: str,
        open_browser_cb: Callable[[str], None],
        timeout_seconds: int = 180,
    ) -> NightbotTokenBundle:
        """Start temporary localhost callback server, open browser for Nightbot login, and exchange code."""
        result: dict[str, str | None] = {"code": None, "error": None}
        done_event = threading.Event()

        class _CallbackHandler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path != "/callback":
                    self.send_response(404)
                    self.end_headers()
                    return

                qs = urllib.parse.parse_qs(parsed.query)
                if "code" in qs and qs["code"]:
                    result["code"] = qs["code"][0]
                    html = (
                        "<!doctype html><html><head><meta charset='utf-8'>"
                        "<title>Nightbot Conectado</title></head>"
                        "<body style='background:#0E0E14;color:#F3F4F6;font-family:Segoe UI,sans-serif;"
                        "display:flex;align-items:center;justify-content:center;height:100vh;margin:0'>"
                        "<div style='background:#151520;border:1px solid #22C55E;border-radius:14px;"
                        "padding:32px 40px;text-align:center;max-width:440px'>"
                        "<h2 style='color:#22C55E;margin-top:0'>&#10004; ¡Nightbot conectado!</h2>"
                        "<p>Ya puedes cerrar esta pestaña y volver a <b>Música para Nightbot</b>.</p>"
                        "</div></body></html>"
                    )
                    self.send_response(200)
                else:
                    result["error"] = (qs.get("error_description") or qs.get("error") or ["Autorización cancelada"])[0]
                    html = (
                        "<!doctype html><html><head><meta charset='utf-8'>"
                        "<title>Error de conexión</title></head>"
                        "<body style='background:#0E0E14;color:#F3F4F6;font-family:Segoe UI,sans-serif;"
                        "display:flex;align-items:center;justify-content:center;height:100vh;margin:0'>"
                        "<div style='background:#151520;border:1px solid #EF4444;border-radius:14px;"
                        "padding:32px 40px;text-align:center;max-width:440px'>"
                        "<h2 style='color:#EF4444;margin-top:0'>No se completó el inicio de sesión</h2>"
                        f"<p>{result['error']}</p>"
                        "</div></body></html>"
                    )
                    self.send_response(400)

                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(html.encode("utf-8"))
                done_event.set()

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

        server = HTTPServer(("127.0.0.1", NIGHTBOT_REDIRECT_PORT), _CallbackHandler)
        server.timeout = 1.0

        def serve_until_done() -> None:
            deadline = time.time() + timeout_seconds
            while not done_event.is_set() and time.time() < deadline:
                server.handle_request()
            server.server_close()

        t = threading.Thread(target=serve_until_done, daemon=True)
        t.start()

        auth_url = self.build_authorize_url(client_id, NIGHTBOT_REDIRECT_URI)
        open_browser_cb(auth_url)

        if not done_event.wait(timeout=timeout_seconds):
            done_event.set()
            raise TimeoutError("Tiempo agotado esperando que autorices en el navegador.")

        if result["error"]:
            raise PermissionError(f"Nightbot rechazó el inicio de sesión: {result['error']}")
        if not result["code"]:
            raise RuntimeError("No se recibió código de autorización de Nightbot.")

        return self.exchange_code_for_token(
            client_id=client_id,
            client_secret=client_secret,
            code=result["code"],
            redirect_uri=NIGHTBOT_REDIRECT_URI,
        )


class NightbotAPIError(RuntimeError):
    def __init__(self, status_code: int, message: str) -> None:
        self.status_code = status_code
        super().__init__(f"Nightbot API ({status_code}): {message}")
