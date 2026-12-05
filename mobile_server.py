from __future__ import annotations

import base64
import json
import secrets
import socket
import sys
import threading
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

import segno

MOBILE_PWA_URL = "https://angelguevara04.github.io/musica-para-nightbot/"
ANDROID_APK_DOWNLOAD_URL = "https://github.com/AngelGuevara04/musica-para-nightbot/releases/latest/download/MusicaParaNightbot.apk"
DEFAULT_MOBILE_PORT = 8765


def get_docs_dir() -> Path:
    """Locate bundled mobile web assets in both dev and PyInstaller --onefile builds."""
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidate = Path(meipass) / "docs"
            if candidate.exists():
                return candidate
    return Path(__file__).resolve().parent / "docs"


def get_lan_ip() -> str:
    """Best-effort discovery of this PC's LAN IPv4 address for local Wi-Fi pairing."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    finally:
        sock.close()
    return "127.0.0.1"


def build_credentials_qr_url(
    channel: str,
    username: str,
    oauth_token: str,
    command_prefix: str = "!songs request",
    pc_url: str = "",
    auto_dj: bool = False,
    auto_recommend_enabled: bool = True,
    auto_recommend_every_n: int = 2,
    interval_seconds: int = 180,
    max_song_duration_minutes: int = 8,
    avoid_live_versions: bool = True,
) -> str:
    """Encode Twitch credentials + PC automation settings into a client-side #setup URL fragment.

    URL fragments (#...) are NEVER sent to GitHub Pages servers; the phone browser
    reads them locally, saves them in localStorage, and strips them from the URL.
    """
    payload: dict[str, Any] = {}
    if channel.strip():
        payload["ch"] = channel.strip().lstrip("#").lower()
    if username.strip():
        payload["u"] = username.strip().lstrip("@").lower()
    if oauth_token.strip():
        tok = oauth_token.strip()
        if tok.lower().startswith("oauth:"):
            tok = tok[6:]
        payload["t"] = tok.strip()
    if command_prefix.strip() and command_prefix.strip() != "!songs request":
        payload["p"] = command_prefix.strip()
    if pc_url.strip():
        payload["pc"] = pc_url.strip()

    # Sync PC automation preferences directly to the phone
    payload["adj"] = 1 if auto_dj else 0
    payload["ar"] = 1 if auto_recommend_enabled else 0
    payload["arn"] = max(1, int(auto_recommend_every_n))
    payload["iv"] = max(15, int(interval_seconds))
    payload["md"] = max(2, int(max_song_duration_minutes))
    payload["nl"] = 1 if avoid_live_versions else 0

    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    return f"{MOBILE_PWA_URL}#setup={b64}"


def render_qr_to_canvas(canvas: Any, payload: str, size: int = 210) -> None:
    """Render a crisp scannable QR code directly onto a Tkinter Canvas using segno."""
    canvas.delete("all")
    canvas.configure(width=size, height=size, bg="#FFFFFF", highlightthickness=0)
    if not payload:
        return

    err = "l" if len(payload) > 120 else "m"
    qr = segno.make(payload, error=err)
    matrix = qr.matrix
    rows = len(matrix)
    border = 3
    total_modules = rows + border * 2
    cell = max(2, size // total_modules)
    used = cell * total_modules
    offset = max(0, (size - used) // 2)

    canvas.create_rectangle(0, 0, size, size, fill="#FFFFFF", outline="")
    for r, row in enumerate(matrix):
        y0 = offset + (r + border) * cell
        y1 = y0 + cell
        for c, bit in enumerate(row):
            if bit:
                x0 = offset + (c + border) * cell
                canvas.create_rectangle(x0, y0, x0 + cell, y1, fill="#000000", outline="")


class MobileBridgeServer:
    """Lightweight local Wi-Fi HTTP server so the Android PWA can remote-control this PC app."""

    def __init__(
        self,
        api_handler: Callable[[str, str, dict[str, Any]], tuple[int, dict[str, Any]]],
        port: int = DEFAULT_MOBILE_PORT,
    ) -> None:
        self._api_handler = api_handler
        self._desired_port = port
        self.pin: str = secrets.token_urlsafe(6)
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int = port

    @property
    def is_running(self) -> bool:
        return self._server is not None

    def local_url(self) -> str:
        ip = get_lan_ip()
        return f"http://{ip}:{self.port}/?pin={self.pin}"

    def start(self) -> str:
        if self._server is not None:
            return self.local_url()

        docs_dir = get_docs_dir()
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def _send_json(self, code: int, body: dict[str, Any]) -> None:
                raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _send_file(self, file_path: Path, content_type: str) -> None:
                if not file_path.exists() or not file_path.is_file():
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
                raw = file_path.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", content_type)
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _check_pin(self, parsed: urllib.parse.ParseResult) -> bool:
                qs = urllib.parse.parse_qs(parsed.query)
                q_pin = (qs.get("pin") or [""])[0]
                h_pin = self.headers.get("X-Pin") or ""
                return secrets.compare_digest(q_pin, bridge.pin) or secrets.compare_digest(h_pin, bridge.pin)

            def do_GET(self) -> None:  # noqa: N802
                parsed = urllib.parse.urlparse(self.path)
                path = parsed.path

                if path.startswith("/api/"):
                    if not self._check_pin(parsed):
                        self._send_json(401, {"error": "PIN inválido o vencido. Escanea el QR de la PC otra vez."})
                        return
                    qs = {k: v[0] for k, v in urllib.parse.parse_qs(parsed.query).items() if v}
                    try:
                        code, data = bridge._api_handler("GET", path, qs)
                        self._send_json(code, data)
                    except Exception as exc:
                        self._send_json(500, {"error": str(exc)})
                    return

                static_map = {
                    "/": ("index.html", "text/html; charset=utf-8"),
                    "/index.html": ("index.html", "text/html; charset=utf-8"),
                    "/manifest.json": ("manifest.json", "application/manifest+json; charset=utf-8"),
                    "/sw.js": ("sw.js", "application/javascript; charset=utf-8"),
                    "/icon.svg": ("icon.svg", "image/svg+xml"),
                }
                if path in static_map:
                    fname, ctype = static_map[path]
                    self._send_file(docs_dir / fname, ctype)
                    return

                self.send_error(HTTPStatus.NOT_FOUND)

            def do_POST(self) -> None:  # noqa: N802
                parsed = urllib.parse.urlparse(self.path)
                path = parsed.path
                if not path.startswith("/api/"):
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
                if not self._check_pin(parsed):
                    self._send_json(401, {"error": "PIN inválido o vencido. Escanea el QR de la PC otra vez."})
                    return

                length = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(min(length, 65536)) if length > 0 else b"{}"
                try:
                    payload = json.loads(raw.decode("utf-8", errors="ignore") or "{}")
                    if not isinstance(payload, dict):
                        payload = {}
                except Exception:
                    payload = {}

                try:
                    code, data = bridge._api_handler("POST", path, payload)
                    self._send_json(code, data)
                except Exception as exc:
                    self._send_json(500, {"error": str(exc)})

        try:
            server = ThreadingHTTPServer(("0.0.0.0", self._desired_port), Handler)
        except OSError:
            server = ThreadingHTTPServer(("0.0.0.0", 0), Handler)

        self.port = int(server.server_address[1])
        self._server = server
        self._thread = threading.Thread(target=server.serve_forever, daemon=True)
        self._thread.start()
        return self.local_url()

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None
            self._thread = None
