from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

APP_VERSION = "1.4.0"
GITHUB_REPO = "AngelGuevara04/musica-para-nightbot"
EXE_ASSET_NAME = "MusicaParaNightbot.exe"
USER_AGENT = f"MusicaParaNightbot/{APP_VERSION}"


@dataclass
class UpdateInfo:
    latest_version: str
    release_url: str
    download_url: str | None
    notes: str


def parse_version(version_str: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", version_str)
    if not nums:
        return (0,)
    return tuple(int(n) for n in nums)


def is_newer_version(latest: str, current: str = APP_VERSION) -> bool:
    return parse_version(latest) > parse_version(current)


def is_frozen_exe() -> bool:
    return bool(getattr(sys, "frozen", False))


def check_for_updates(repo: str = GITHUB_REPO) -> UpdateInfo | None:
    """Check GitHub Releases for a newer version. Returns UpdateInfo if available, else None."""
    api_url = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(
        api_url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/vnd.github+json",
        },
    )
    with urllib.request.urlopen(req, timeout=8) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="ignore"))

    tag = str(data.get("tag_name") or "").strip()
    clean_latest = tag.lstrip("vV").strip()
    if not clean_latest or not is_newer_version(clean_latest, APP_VERSION):
        return None

    download_url: str | None = None
    for asset in data.get("assets") or []:
        name = str(asset.get("name") or "")
        url = str(asset.get("browser_download_url") or "")
        if name.lower() == EXE_ASSET_NAME.lower() and url:
            download_url = url
            break
    # Fallback to any .exe asset if renamed
    if not download_url:
        for asset in data.get("assets") or []:
            name = str(asset.get("name") or "")
            url = str(asset.get("browser_download_url") or "")
            if name.lower().endswith(".exe") and url:
                download_url = url
                break

    return UpdateInfo(
        latest_version=clean_latest,
        release_url=str(data.get("html_url") or f"https://github.com/{repo}/releases/latest"),
        download_url=download_url,
        notes=str(data.get("body") or "Nueva versión disponible.").strip(),
    )


def _build_clean_env() -> dict[str, str]:
    """Strip PyInstaller --onefile temporary env vars so the relaunched .exe starts cleanly."""
    meipass = getattr(sys, "_MEIPASS", None)
    clean: dict[str, str] = {}
    blocked_exact = {
        "_MEIPASS",
        "_MEIPASS2",
        "TCL_LIBRARY",
        "TK_LIBRARY",
        "PYTHONPATH",
        "PYTHONHOME",
    }
    for k, v in os.environ.items():
        ku = k.upper()
        if ku in blocked_exact or ku.startswith("_PYI_"):
            continue
        if ku == "PATH":
            parts = [
                p
                for p in v.split(os.pathsep)
                if p and (not meipass or meipass.lower() not in p.lower()) and "\\_mei" not in p.lower()
            ]
            clean[k] = os.pathsep.join(parts)
        else:
            clean[k] = v
    return clean


def download_and_launch_updater(
    info: UpdateInfo,
    on_progress: Callable[[int], None] | None = None,
) -> None:
    """Download the new .exe next to the running .exe and launch a self-replacing batch updater."""
    if not is_frozen_exe():
        raise RuntimeError("La auto-actualización directa solo aplica al archivo .exe compilado.")
    if not info.download_url:
        raise RuntimeError("Esta versión no incluye un archivo .exe descargable.")

    current_exe = Path(sys.executable).resolve()
    staged_exe = current_exe.with_suffix(".exe.new")

    req = urllib.request.Request(info.download_url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        downloaded = 0
        with staged_exe.open("wb") as out:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                out.write(chunk)
                downloaded += len(chunk)
                if on_progress and total > 0:
                    pct = min(100, int((downloaded * 100) / total))
                    on_progress(pct)

    if staged_exe.stat().st_size < 500_000:
        staged_exe.unlink(missing_ok=True)
        raise RuntimeError("La descarga parece incompleta. Intenta nuevamente.")

    # Write a detached helper script that waits for both PyInstaller parent & child to exit,
    # swaps the .exe, waits briefly for cleanup, and relaunches cleanly via Windows Explorer
    bat_path = Path(tempfile.gettempdir()) / f"actualizar_nightbot_{os.getpid()}.bat"
    bat_content = (
        "@echo off\r\n"
        "setlocal\r\n"
        'set "PYINSTALLER_RESET_ENVIRONMENT=1"\r\n'
        'set "_MEIPASS="\r\n'
        'set "_MEIPASS2="\r\n'
        'set "TCL_LIBRARY="\r\n'
        'set "TK_LIBRARY="\r\n'
        f'set "TARGET={current_exe}"\r\n'
        f'set "STAGED={staged_exe}"\r\n'
        "for /L %%i in (1,1,25) do (\r\n"
        "    timeout /t 1 /nobreak >nul\r\n"
        '    move /y "%STAGED%" "%TARGET%" >nul 2>&1\r\n'
        "    if not errorlevel 1 goto launch\r\n"
        ")\r\n"
        ":launch\r\n"
        "timeout /t 2 /nobreak >nul\r\n"
        'explorer.exe "%TARGET%"\r\n'
        'del "%~f0" >nul 2>&1\r\n'
    )
    bat_path.write_text(bat_content, encoding="utf-8")

    clean_env = _build_clean_env()
    clean_env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
        subprocess, "DETACHED_PROCESS", 0
    )
    subprocess.Popen(
        ["cmd", "/c", str(bat_path)],
        creationflags=creation_flags,
        env=clean_env,
        cwd=str(tempfile.gettempdir()),
        close_fds=True,
    )
