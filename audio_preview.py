from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

from youtube_service import SongItem, _get_yt_dlp

# Single-threaded STA PowerShell controller using real WPF Dispatcher pump + C# background stdin reader
_PS_PLAYER_SCRIPT = r"""
Add-Type -AssemblyName WindowsBase
Add-Type -AssemblyName PresentationCore
Add-Type -TypeDefinition @"
using System;
using System.Collections.Concurrent;
using System.Threading;
public static class PreviewStdin {
    public static ConcurrentQueue<string> Queue = new ConcurrentQueue<string>();
    public static void Start() {
        Thread t = new Thread(() => {
            try {
                string line;
                while ((line = Console.In.ReadLine()) != null) {
                    Queue.Enqueue(line);
                }
            } catch {}
            Queue.Enqueue("QUIT");
        });
        t.IsBackground = true;
        t.Start();
    }
}
"@

[PreviewStdin]::Start()

$script:mp = New-Object System.Windows.Media.MediaPlayer
$script:mp.Volume = 0.55
$script:playing = $false
$script:lastPosEmit = [DateTime]::UtcNow
$script:dispatcher = [System.Windows.Threading.Dispatcher]::CurrentDispatcher

$script:mp.add_MediaEnded({
    $script:playing = $false
    $script:mp.Stop()
    [Console]::Out.WriteLine('STATE|ENDED')
    [Console]::Out.Flush()
})

$script:mp.add_MediaFailed({
    param($s, $e)
    $script:playing = $false
    $msg = if ($e.ErrorException) { $e.ErrorException.Message } else { 'Error de audio' }
    [Console]::Out.WriteLine('ERROR|' + $msg)
    [Console]::Out.Flush()
})

$timer = New-Object System.Windows.Threading.DispatcherTimer
$timer.Interval = [TimeSpan]::FromMilliseconds(100)
$timer.add_Tick({
    $line = $null
    while ([PreviewStdin]::Queue.TryDequeue([ref]$line)) {
        $parts = $line.Split('|', 2)
        $cmd = $parts[0]
        $arg = if ($parts.Length -gt 1) { $parts[1] } else { '' }

        if ($cmd -eq 'QUIT') {
            $script:dispatcher.InvokeShutdown()
            return
        } elseif ($cmd -eq 'OPEN') {
            try {
                $script:mp.Stop()
                $script:mp.Close()
                $script:mp.Open((New-Object System.Uri($arg)))
                $script:mp.Play()
                $script:playing = $true
                [Console]::Out.WriteLine('STATE|PLAYING')
                [Console]::Out.Flush()
            } catch {
                $script:playing = $false
                [Console]::Out.WriteLine('ERROR|' + $_.Exception.Message)
                [Console]::Out.Flush()
            }
        } elseif ($cmd -eq 'PLAY') {
            $script:mp.Play()
            $script:playing = $true
            [Console]::Out.WriteLine('STATE|PLAYING')
            [Console]::Out.Flush()
        } elseif ($cmd -eq 'PAUSE') {
            $script:mp.Pause()
            $script:playing = $false
            [Console]::Out.WriteLine('STATE|PAUSED')
            [Console]::Out.Flush()
        } elseif ($cmd -eq 'STOP') {
            $script:mp.Stop()
            $script:mp.Close()
            $script:playing = $false
            [Console]::Out.WriteLine('STATE|STOPPED')
            [Console]::Out.Flush()
        } elseif ($cmd -eq 'SEEK') {
            try {
                $sec = [double]::Parse($arg, [System.Globalization.CultureInfo]::InvariantCulture)
                $script:mp.Position = [TimeSpan]::FromSeconds([Math]::Max(0.0, $sec))
            } catch {}
        } elseif ($cmd -eq 'VOL') {
            try {
                $vol = [double]::Parse($arg, [System.Globalization.CultureInfo]::InvariantCulture)
                $script:mp.Volume = [Math]::Max(0.0, [Math]::Min(1.0, $vol))
            } catch {}
        }
    }

    if ($script:playing -and (([DateTime]::UtcNow - $script:lastPosEmit).TotalMilliseconds -ge 450)) {
        $script:lastPosEmit = [DateTime]::UtcNow
        if ($script:mp.NaturalDuration.HasTimeSpan) {
            $dur = $script:mp.NaturalDuration.TimeSpan.TotalSeconds
            $pos = $script:mp.Position.TotalSeconds
            $msg = [string]::Format([System.Globalization.CultureInfo]::InvariantCulture, 'POS|{0:F1}|{1:F1}', $pos, $dur)
            [Console]::Out.WriteLine($msg)
            [Console]::Out.Flush()
        }
    }
})
$timer.Start()
[System.Windows.Threading.Dispatcher]::Run()
$timer.Stop()
try { $script:mp.Stop(); $script:mp.Close() } catch {}
"""


class AudioPreviewPlayer:
    """Lazy-loaded audio preview engine using yt-dlp (lightweight m4a) + native Windows MediaPlayer."""

    MAX_CACHED_FILES = 6

    def __init__(
        self,
        on_state: Callable[[str, SongItem | None, str], None] | None = None,
        on_progress: Callable[[float, float], None] | None = None,
    ) -> None:
        self.on_state = on_state or (lambda state, song, detail: None)
        self.on_progress = on_progress or (lambda pos, dur: None)

        self._temp_dir = Path(tempfile.gettempdir()) / f"musica_nightbot_preview_{os.getpid()}"
        self._proc: subprocess.Popen[str] | None = None
        self._proc_lock = threading.Lock()
        self._load_token: int = 0
        self._cached_files: list[Path] = []

        self.current_song: SongItem | None = None
        self.is_playing: bool = False
        self.volume: float = 0.55

    def _ensure_process(self) -> subprocess.Popen[str]:
        with self._proc_lock:
            if self._proc is not None and self._proc.poll() is None:
                return self._proc

            creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-STA", "-Command", _PS_PLAYER_SCRIPT],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="ignore",
                bufsize=1,
                creationflags=creation_flags,
            )
            self._proc = proc
            threading.Thread(target=self._read_stdout_loop, args=(proc,), daemon=True).start()
            # Apply current volume
            self._send_cmd_unlocked(proc, f"VOL|{self.volume:.2f}")
            return proc

    def _send_cmd_unlocked(self, proc: subprocess.Popen[str], line: str) -> None:
        if proc.stdin and proc.poll() is None:
            try:
                proc.stdin.write(line + "\n")
                proc.stdin.flush()
            except Exception:
                pass

    def _send_cmd(self, line: str) -> None:
        proc = self._ensure_process()
        with self._proc_lock:
            self._send_cmd_unlocked(proc, line)

    def _read_stdout_loop(self, proc: subprocess.Popen[str]) -> None:
        if not proc.stdout:
            return
        while True:
            raw = proc.stdout.readline()
            if not raw:
                break
            line = raw.strip()
            if not line:
                continue
            parts = line.split("|")
            kind = parts[0]
            if kind == "POS" and len(parts) >= 3:
                try:
                    self.on_progress(float(parts[1]), float(parts[2]))
                except ValueError:
                    pass
            elif kind == "STATE" and len(parts) >= 2:
                st = parts[1]
                if st == "PLAYING":
                    self.is_playing = True
                    self.on_state("playing", self.current_song, "")
                elif st == "PAUSED":
                    self.is_playing = False
                    self.on_state("paused", self.current_song, "")
                elif st in ("STOPPED", "ENDED"):
                    self.is_playing = False
                    self.on_state("stopped", self.current_song, "")
            elif kind == "ERROR":
                self.is_playing = False
                detail = parts[1] if len(parts) > 1 else "No se pudo reproducir el audio."
                self.on_state("error", self.current_song, detail)

    def preview_song(self, song: SongItem) -> None:
        """Download lightweight m4a preview (if not cached) and start playback."""
        self._load_token += 1
        token = self._load_token
        self.current_song = song
        self.is_playing = False
        self.on_state("loading", song, "")

        # Pause any currently playing track while loading the new one
        if self._proc is not None and self._proc.poll() is None:
            self._send_cmd("PAUSE")

        def worker() -> None:
            try:
                audio_path = self._download_preview_m4a(song)
                if token != self._load_token:
                    return
                self._send_cmd(f"OPEN|{audio_path}")
                self._send_cmd(f"VOL|{self.volume:.2f}")
            except Exception as exc:
                if token == self._load_token:
                    self.on_state("error", song, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _download_preview_m4a(self, song: SongItem) -> Path:
        self._temp_dir.mkdir(parents=True, exist_ok=True)
        target = self._temp_dir / f"{song.video_id}.m4a"
        if target.exists() and target.stat().st_size > 10_000:
            return target

        # Evict oldest cached preview files to keep disk usage tiny
        while len(self._cached_files) >= self.MAX_CACHED_FILES:
            old = self._cached_files.pop(0)
            if old != target:
                try:
                    old.unlink(missing_ok=True)
                except Exception:
                    pass

        yt_dlp = _get_yt_dlp()
        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "format": "worstaudio[ext=m4a]/bestaudio[ext=m4a]/bestaudio",
            "outtmpl": str(target),
            "cachedir": False,
            "overwrites": True,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([song.url])

        if not target.exists() or target.stat().st_size < 5_000:
            raise RuntimeError("No se pudo descargar el audio de vista previa.")

        self._cached_files.append(target)
        return target

    def toggle_play_pause(self) -> None:
        if self.current_song is None or self._proc is None:
            return
        self._send_cmd("PAUSE" if self.is_playing else "PLAY")

    def seek(self, seconds: float) -> None:
        if self._proc is not None and self._proc.poll() is None:
            self._send_cmd(f"SEEK|{max(0.0, seconds):.2f}")

    def set_volume(self, volume: float) -> None:
        self.volume = max(0.0, min(1.0, float(volume)))
        if self._proc is not None and self._proc.poll() is None:
            self._send_cmd(f"VOL|{self.volume:.2f}")

    def stop(self) -> None:
        self._load_token += 1
        self.is_playing = False
        self.current_song = None
        if self._proc is not None and self._proc.poll() is None:
            self._send_cmd("STOP")
        self.on_state("closed", None, "")

    def shutdown(self) -> None:
        self._load_token += 1
        with self._proc_lock:
            proc = self._proc
            self._proc = None
        if proc is not None and proc.poll() is None:
            try:
                self._send_cmd_unlocked(proc, "QUIT")
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        try:
            if self._temp_dir.exists():
                shutil.rmtree(self._temp_dir, ignore_errors=True)
        except Exception:
            pass
