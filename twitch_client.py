from __future__ import annotations

import re
import socket
import ssl
import threading
import time
from dataclasses import dataclass
from typing import Callable

IRC_HOST = "irc.chat.twitch.tv"
IRC_PORT = 6697

# Patterns to classify common StreamElements / Nightbot song request responses
RETRY_PATTERNS = [
    r"queue is full",
    r"cola.*llena",
    r"maximum.*songs",
    r"max.*requests",
    r"reached the limit",
    r"límite.*canciones",
    r"limite.*canciones",
    r"cooldown",
    r"too fast",
    r"wait \d+",
    r"espera \d+",
    r"slow mode",
    r"modo lento",
    r"user limit",
    r"too many songs",
]

REJECT_PATTERNS = [
    r"already in the queue",
    r"ya está en la cola",
    r"ya esta en la cola",
    r"already requested",
    r"is too long",
    r"demasiado larga",
    r"exceeds.*length",
    r"blacklisted",
    r"blocked",
    r"bloqueada",
    r"not found",
    r"no se encontr",
    r"unable to find",
    r"cannot be played",
    r"unavailable",
    r"private video",
    r"age restricted",
    r"livestream",
    r"disabled",
    r"desactivad",
]

SUCCESS_PATTERNS = [
    r"has been added",
    r"added to the queue",
    r"agregad[ao] a la cola",
    r"añadid[ao] a la cola",
    r"position #\d+",
    r"posición #\d+",
    r"posicion #\d+",
]


@dataclass
class ChatMessage:
    sender: str
    channel: str
    text: str


class TwitchIRCClient:
    """Lightweight Twitch IRC client over TLS (port 6697)."""

    def __init__(
        self,
        on_log: Callable[[str], None] | None = None,
        on_status: Callable[[bool, str], None] | None = None,
        on_bot_feedback: Callable[[str, str], None] | None = None,
        on_mod_status: Callable[[bool], None] | None = None,
        on_chat_message: Callable[[str, str], None] | None = None,
    ) -> None:
        self.on_log = on_log or (lambda msg: None)
        self.on_status = on_status or (lambda connected, text: None)
        self.on_bot_feedback = on_bot_feedback or (lambda kind, text: None)
        self.on_mod_status = on_mod_status or (lambda is_mod: None)
        self.on_chat_message = on_chat_message or (lambda sender, text: None)

        self._sock: ssl.SSLSocket | None = None
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._send_lock = threading.Lock()
        self._connected = False
        self._detected_mod = False

        self.channel = ""
        self.username = ""
        self.bot_usernames: set[str] = set()
        self._last_request_time: float = 0.0

    @property
    def is_connected(self) -> bool:
        return self._connected

    def connect(
        self,
        username: str,
        oauth_token: str,
        channel: str,
        bot_usernames: list[str] | None = None,
    ) -> None:
        self.disconnect()

        self.username = username.strip().lstrip("@").lower()
        self.channel = channel.strip().lstrip("#").lower()
        token = oauth_token.strip()
        if token and not token.startswith("oauth:"):
            token = f"oauth:{token}"

        self.bot_usernames = {b.strip().lower() for b in (bot_usernames or []) if b.strip()}

        if not self.username or not token or not self.channel:
            raise ValueError("Falta usuario de Twitch, token OAuth o nombre del canal.")

        self._stop_event.clear()
        self.on_status(False, f"Conectando a #{self.channel}...")

        context = ssl.create_default_context()
        raw_sock = socket.create_connection((IRC_HOST, IRC_PORT), timeout=15)
        sock = context.wrap_socket(raw_sock, server_hostname=IRC_HOST)
        sock.settimeout(5.0)
        self._sock = sock

        self._send_raw(f"PASS {token}")
        self._send_raw(f"NICK {self.username}")
        self._send_raw("CAP REQ :twitch.tv/commands twitch.tv/tags")

        # Verify login before declaring connected
        auth_deadline = time.time() + 10.0
        buffer = ""
        authed = False
        while time.time() < auth_deadline and not self._stop_event.is_set():
            try:
                chunk = sock.recv(4096).decode("utf-8", errors="ignore")
                if not chunk:
                    raise ConnectionError("Twitch cerró la conexión durante la autenticación.")
                buffer += chunk
                while "\r\n" in buffer:
                    line, buffer = buffer.split("\r\n", 1)
                    if "Login authentication failed" in line or "Improperly formatted auth" in line:
                        self.disconnect()
                        raise PermissionError(
                            "Autenticación fallida. Verifica tu usuario de Twitch y tu token OAuth."
                        )
                    if " 001 " in line or "Welcome, GLHF!" in line:
                        authed = True
                        break
                if authed:
                    break
            except socket.timeout:
                continue

        if not authed:
            self.disconnect()
            raise TimeoutError("Tiempo de espera agotado al autenticar con Twitch.")

        self._send_raw(f"JOIN #{self.channel}")
        self._connected = True
        self.on_status(True, f"Conectado a #{self.channel}")
        self.on_log(f"Conectado al chat de #{self.channel} como {self.username}.")

        self._thread = threading.Thread(target=self._listen_loop, args=(buffer,), daemon=True)
        self._thread.start()

    def disconnect(self) -> None:
        self._stop_event.set()
        was_connected = self._connected
        self._connected = False
        self._detected_mod = False
        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass
        if was_connected:
            self.on_status(False, "Desconectado")
            self.on_log("Desconectado de Twitch.")

    def send_chat_message(self, message: str) -> None:
        if not self._connected or self._sock is None:
            raise ConnectionError("No estás conectado al chat de Twitch.")
        clean_msg = message.replace("\r", " ").replace("\n", " ").strip()
        if not clean_msg:
            return
        self._last_request_time = time.time()
        self._send_raw(f"PRIVMSG #{self.channel} :{clean_msg}")

    def _send_raw(self, raw_line: str) -> None:
        with self._send_lock:
            if self._sock is None:
                raise ConnectionError("Socket no disponible.")
            self._sock.sendall((raw_line + "\r\n").encode("utf-8"))

    def _listen_loop(self, initial_buffer: str = "") -> None:
        buffer = initial_buffer
        while not self._stop_event.is_set() and self._sock is not None:
            try:
                chunk = self._sock.recv(4096).decode("utf-8", errors="ignore")
                if not chunk:
                    if not self._stop_event.is_set():
                        self.on_log("La conexión con Twitch se cerró inesperadamente.")
                    break
                buffer += chunk
                while "\r\n" in buffer:
                    line, buffer = buffer.split("\r\n", 1)
                    self._handle_line(line)
            except socket.timeout:
                continue
            except OSError:
                break
            except Exception as exc:
                self.on_log(f"Error en lector IRC: {exc}")
                break

        if not self._stop_event.is_set():
            self._connected = False
            self.on_status(False, "Desconectado")

    def _handle_line(self, line: str) -> None:
        if not line:
            return
        if line.startswith("PING"):
            payload = line.split(" ", 1)[1] if " " in line else ":tmi.twitch.tv"
            try:
                self._send_raw(f"PONG {payload}")
            except Exception:
                pass
            return

        if "RECONNECT" in line and "PRIVMSG" not in line:
            self.on_log("Twitch solicitó reconexión. Reconecta desde la app si deja de enviar.")
            return

        if " USERSTATE #" in line:
            self._inspect_userstate(line)
            return

        msg = self._parse_privmsg(line)
        if msg is None:
            return

        self.on_chat_message(msg.sender, msg.text)
        self._inspect_bot_reply(msg)

    def _inspect_userstate(self, line: str) -> None:
        """Detect moderator/broadcaster privileges from Twitch IRCv3 USERSTATE tags."""
        if not line.startswith("@"):
            return
        tag_part = line.split(" ", 1)[0][1:]
        tags: dict[str, str] = {}
        for kv in tag_part.split(";"):
            if "=" in kv:
                k, v = kv.split("=", 1)
                tags[k] = v

        badges = tags.get("badges", "")
        is_mod = (
            tags.get("mod") == "1"
            or "moderator/" in badges
            or "broadcaster/" in badges
            or tags.get("user-type") in ("mod", "global_mod", "admin", "staff")
        )
        if is_mod != self._detected_mod:
            self._detected_mod = is_mod
            self.on_mod_status(is_mod)

    @staticmethod
    def _parse_privmsg(line: str) -> ChatMessage | None:
        # Format with optional IRCv3 tags: [@tags] :user!user@user.tmi.twitch.tv PRIVMSG #channel :text
        rest = line
        if rest.startswith("@"):
            parts = rest.split(" ", 1)
            if len(parts) < 2:
                return None
            rest = parts[1]

        match = re.match(r"^:([^!]+)![^ ]+ PRIVMSG #([^ ]+) :(.*)$", rest)
        if not match:
            return None
        return ChatMessage(
            sender=match.group(1).lower(),
            channel=match.group(2).lower(),
            text=match.group(3).strip(),
        )

    def _inspect_bot_reply(self, msg: ChatMessage) -> None:
        # Only care about messages near a recent song request (within 20s)
        if time.time() - self._last_request_time > 20.0:
            return

        text_lower = msg.text.lower()
        is_known_bot = msg.sender in self.bot_usernames or "bot" in msg.sender
        mentions_user = self.username and (
            f"@{self.username}" in text_lower or self.username in text_lower
        )

        if not (is_known_bot and (mentions_user or "song" in text_lower or "queue" in text_lower or "cola" in text_lower)):
            return

        if any(re.search(pat, text_lower) for pat in RETRY_PATTERNS):
            self.on_bot_feedback("retry", f"[{msg.sender}] {msg.text}")
        elif any(re.search(pat, text_lower) for pat in REJECT_PATTERNS):
            self.on_bot_feedback("reject", f"[{msg.sender}] {msg.text}")
        elif any(re.search(pat, text_lower) for pat in SUCCESS_PATTERNS):
            self.on_bot_feedback("success", f"[{msg.sender}] {msg.text}")
