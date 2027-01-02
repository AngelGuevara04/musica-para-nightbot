from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

TWITCH_VALIDATE_URL = "https://id.twitch.tv/oauth2/validate"
TWITCH_HELIX_BASE = "https://api.twitch.tv/helix"
USER_AGENT = "MusicaParaNightbot/1.4.0"

RECOMMENDED_MOD_SCOPES = [
    "chat:read",
    "chat:edit",
    "moderator:manage:banned_users",
    "moderator:manage:chat_messages",
    "moderator:manage:chat_settings",
    "moderator:manage:announcements",
    "moderator:manage:shield_mode",
]


@dataclass
class TokenInfo:
    client_id: str
    user_id: str
    login: str
    scopes: set[str]

    def has_scope(self, scope: str) -> bool:
        return scope in self.scopes


class TwitchHelixError(RuntimeError):
    def __init__(self, status_code: int, message: str) -> None:
        self.status_code = status_code
        super().__init__(f"Twitch API ({status_code}): {message}")


class TwitchHelixClient:
    """Official Twitch Helix moderation client using the user's OAuth token."""

    def __init__(self) -> None:
        self._token_info: TokenInfo | None = None
        self._raw_token: str = ""
        self._user_id_cache: dict[str, str] = {}

    @staticmethod
    def _clean_token(oauth_token: str) -> str:
        tok = oauth_token.strip()
        if tok.lower().startswith("oauth:"):
            tok = tok[6:]
        return tok.strip()

    @property
    def token_info(self) -> TokenInfo | None:
        return self._token_info

    def reset(self) -> None:
        self._token_info = None
        self._raw_token = ""
        self._user_id_cache.clear()

    def validate_token(self, oauth_token: str, force: bool = False) -> TokenInfo:
        clean = self._clean_token(oauth_token)
        if not clean:
            raise ValueError("No hay un token OAuth de Twitch configurado.")
        if not force and self._token_info is not None and self._raw_token == clean:
            return self._token_info

        req = urllib.request.Request(
            TWITCH_VALIDATE_URL,
            headers={"Authorization": f"OAuth {clean}", "User-Agent": USER_AGENT},
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        except urllib.error.HTTPError as exc:
            raise TwitchHelixError(exc.code, "Token inválido o expirado.") from exc

        info = TokenInfo(
            client_id=str(data.get("client_id") or ""),
            user_id=str(data.get("user_id") or ""),
            login=str(data.get("login") or "").lower(),
            scopes=set(data.get("scopes") or []),
        )
        if not info.client_id or not info.user_id:
            raise RuntimeError("Twitch no devolvió client_id/user_id válidos.")
        self._raw_token = clean
        self._token_info = info
        if info.login:
            self._user_id_cache[info.login] = info.user_id
        return info

    def _helix(
        self,
        oauth_token: str,
        path: str,
        method: str = "GET",
        params: dict[str, str] | None = None,
        json_body: dict | None = None,
    ) -> dict:
        info = self.validate_token(oauth_token)
        url = f"{TWITCH_HELIX_BASE}{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params)

        headers = {
            "Authorization": f"Bearer {self._raw_token}",
            "Client-Id": info.client_id,
            "User-Agent": USER_AGENT,
        }
        data_bytes: bytes | None = None
        if json_body is not None:
            data_bytes = json.dumps(json_body).encode("utf-8")
            headers["Content-Type"] = "application/json"

        req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                raw = resp.read().decode("utf-8", errors="ignore").strip()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            err_raw = exc.read().decode("utf-8", errors="ignore")
            detail = err_raw
            try:
                parsed = json.loads(err_raw)
                detail = str(parsed.get("message") or parsed.get("error") or err_raw)
            except Exception:
                pass
            raise TwitchHelixError(exc.code, detail.strip() or str(exc)) from exc

    def resolve_user_id(self, oauth_token: str, login: str) -> str:
        clean = login.strip().lstrip("@#").lower()
        if not clean:
            raise ValueError("Escribe un nombre de usuario válido.")
        if clean in self._user_id_cache:
            return self._user_id_cache[clean]
        data = self._helix(oauth_token, "/users", params={"login": clean})
        items = data.get("data") or []
        if not items:
            raise ValueError(f"No se encontró el usuario de Twitch '{clean}'.")
        uid = str(items[0]["id"])
        self._user_id_cache[clean] = uid
        return uid

    def _require_scope(self, oauth_token: str, scope: str) -> TokenInfo:
        info = self.validate_token(oauth_token)
        if not info.has_scope(scope):
            raise PermissionError(
                f"Tu token actual no tiene el permiso '{scope}'.\n"
                "Genera un token nuevo en twitchtokengenerator.com activando los permisos de Moderador."
            )
        return info

    # ------------------------------------------------------------------
    # Moderation Actions
    # ------------------------------------------------------------------
    def timeout_or_ban(
        self,
        oauth_token: str,
        channel_login: str,
        target_login: str,
        duration_seconds: int | None = None,
        reason: str = "",
    ) -> None:
        info = self._require_scope(oauth_token, "moderator:manage:banned_users")
        broadcaster_id = self.resolve_user_id(oauth_token, channel_login)
        target_id = self.resolve_user_id(oauth_token, target_login)
        payload: dict[str, object] = {"user_id": target_id}
        if duration_seconds is not None and duration_seconds > 0:
            payload["duration"] = int(duration_seconds)
        if reason.strip():
            payload["reason"] = reason.strip()[:500]
        self._helix(
            oauth_token,
            "/moderation/bans",
            method="POST",
            params={"broadcaster_id": broadcaster_id, "moderator_id": info.user_id},
            json_body={"data": payload},
        )

    def unban(self, oauth_token: str, channel_login: str, target_login: str) -> None:
        info = self._require_scope(oauth_token, "moderator:manage:banned_users")
        broadcaster_id = self.resolve_user_id(oauth_token, channel_login)
        target_id = self.resolve_user_id(oauth_token, target_login)
        self._helix(
            oauth_token,
            "/moderation/bans",
            method="DELETE",
            params={
                "broadcaster_id": broadcaster_id,
                "moderator_id": info.user_id,
                "user_id": target_id,
            },
        )

    def clear_chat(self, oauth_token: str, channel_login: str) -> None:
        info = self._require_scope(oauth_token, "moderator:manage:chat_messages")
        broadcaster_id = self.resolve_user_id(oauth_token, channel_login)
        self._helix(
            oauth_token,
            "/moderation/chat",
            method="DELETE",
            params={"broadcaster_id": broadcaster_id, "moderator_id": info.user_id},
        )

    def update_chat_settings(
        self,
        oauth_token: str,
        channel_login: str,
        settings: dict[str, object],
    ) -> dict:
        info = self._require_scope(oauth_token, "moderator:manage:chat_settings")
        broadcaster_id = self.resolve_user_id(oauth_token, channel_login)
        return self._helix(
            oauth_token,
            "/chat/settings",
            method="PATCH",
            params={"broadcaster_id": broadcaster_id, "moderator_id": info.user_id},
            json_body=settings,
        )

    def get_chat_settings(self, oauth_token: str, channel_login: str) -> dict:
        info = self.validate_token(oauth_token)
        broadcaster_id = self.resolve_user_id(oauth_token, channel_login)
        data = self._helix(
            oauth_token,
            "/chat/settings",
            method="GET",
            params={"broadcaster_id": broadcaster_id, "moderator_id": info.user_id},
        )
        items = data.get("data") or []
        return items[0] if items else {}

    def send_announcement(
        self,
        oauth_token: str,
        channel_login: str,
        message: str,
        color: str = "primary",
    ) -> None:
        info = self._require_scope(oauth_token, "moderator:manage:announcements")
        broadcaster_id = self.resolve_user_id(oauth_token, channel_login)
        self._helix(
            oauth_token,
            "/chat/announcements",
            method="POST",
            params={"broadcaster_id": broadcaster_id, "moderator_id": info.user_id},
            json_body={"message": message.strip()[:500], "color": color},
        )

    def get_shield_mode(self, oauth_token: str, channel_login: str) -> bool:
        info = self._require_scope(oauth_token, "moderator:manage:shield_mode")
        broadcaster_id = self.resolve_user_id(oauth_token, channel_login)
        data = self._helix(
            oauth_token,
            "/moderation/shield_mode",
            method="GET",
            params={"broadcaster_id": broadcaster_id, "moderator_id": info.user_id},
        )
        items = data.get("data") or []
        return bool(items[0].get("is_active")) if items else False

    def set_shield_mode(self, oauth_token: str, channel_login: str, is_active: bool) -> None:
        info = self._require_scope(oauth_token, "moderator:manage:shield_mode")
        broadcaster_id = self.resolve_user_id(oauth_token, channel_login)
        self._helix(
            oauth_token,
            "/moderation/shield_mode",
            method="PUT",
            params={"broadcaster_id": broadcaster_id, "moderator_id": info.user_id},
            json_body={"is_active": bool(is_active)},
        )

    def get_channel_live_status(self, oauth_token: str, channel_login: str) -> dict[str, object]:
        """Fetch live status, viewer count, uptime start, title, and game for a channel."""
        broadcaster_id = self.resolve_user_id(oauth_token, channel_login)
        title = ""
        game_name = ""
        is_live = False
        viewer_count = 0
        started_at = ""

        try:
            ch_data = self._helix(
                oauth_token,
                "/channels",
                method="GET",
                params={"broadcaster_id": broadcaster_id},
            )
            ch_items = ch_data.get("data") or []
            if ch_items:
                title = str(ch_items[0].get("title") or "").strip()
                game_name = str(ch_items[0].get("game_name") or "").strip()
        except Exception:
            pass

        try:
            st_data = self._helix(
                oauth_token,
                "/streams",
                method="GET",
                params={"user_id": broadcaster_id},
            )
            st_items = st_data.get("data") or []
            if st_items:
                st = st_items[0]
                is_live = str(st.get("type") or "").lower() == "live"
                viewer_count = int(st.get("viewer_count") or 0)
                started_at = str(st.get("started_at") or "").strip()
                if st.get("title"):
                    title = str(st.get("title") or "").strip()
                if st.get("game_name"):
                    game_name = str(st.get("game_name") or "").strip()
        except Exception:
            pass

        return {
            "is_live": is_live,
            "viewer_count": viewer_count,
            "started_at": started_at,
            "title": title,
            "game_name": game_name,
        }

    def search_categories(self, oauth_token: str, query: str, limit: int = 6) -> list[dict[str, str]]:
        """Search official Twitch game/category names via GET /helix/search/categories."""
        clean = query.strip()
        if len(clean) < 2:
            return []
        data = self._helix(
            oauth_token,
            "/search/categories",
            method="GET",
            params={"query": clean, "first": str(max(1, min(limit, 10)))},
        )
        items = data.get("data") or []
        results: list[dict[str, str]] = []
        for item in items:
            name = str(item.get("name") or "").strip()
            if name:
                results.append(
                    {
                        "id": str(item.get("id") or ""),
                        "name": name,
                        "box_art_url": str(item.get("box_art_url") or ""),
                    }
                )
        return results
