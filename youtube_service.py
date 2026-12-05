from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import random
import re
import threading
import time
from dataclasses import asdict, dataclass
from typing import Any, Iterable

_yt_dlp_module: Any = None


def _get_yt_dlp() -> Any:
    """Lazy-load yt_dlp only when actually searching to keep startup fast and RAM low."""
    global _yt_dlp_module
    if _yt_dlp_module is None:
        import yt_dlp as _mod

        _yt_dlp_module = _mod
    return _yt_dlp_module


YOUTUBE_URL_RE = re.compile(
    r"(https?://)?(www\.|m\.|music\.)?(youtube\.com|youtu\.be)/",
    re.IGNORECASE,
)

# Detects live concert recordings / sessions with crowd noise & dead air
# (avoids false positives like "Alive" or "Live Forever")
LIVE_CONCERT_RE = re.compile(
    r"("
    r"\ben vivo\b|\ben directo\b|\bdirecto desde\b|\bvivo desde\b|"
    r"\bconcierto\b|\bconciertos\b|\brecital\b|\bfestival\b|"
    r"\bauditorio nacional\b|\bbellas artes\b|\bpalacio de los deportes\b|"
    r"\bforo sol\b|\bestadio\b|\bvi[ñn]a del mar\b|\bluna park\b|"
    r"\bunplugged\b|\btiny desk\b|\bcolors show\b|"
    r"\bsesi[oó]n en vivo\b|\bac[uú]stico en vivo\b|\bpresentaci[oó]n en vivo\b|"
    r"\blive\s+(at|from|in|on|session|performance|version|concert|aid|show|stream|recording|video)\b|"
    r"\bofficial\s+live\b|\blive\s+(19|20)\d{2}\b|\btour\s+(19|20)\d{2}\b|"
    r"[\(\[\|]\s*live(?:\s*[\)\]\|\-]|[^)\]]{0,40}[\)\]])"
    r")",
    re.IGNORECASE,
)

STUDIO_AUDIO_RE = re.compile(
    r"\b(official audio|audio oficial|album version|studio version|remastered|letra|lyrics|visualizer|visualizador)\b",
    re.IGNORECASE,
)

MUSIC_VIDEO_RE = re.compile(
    r"\b(official (music )?video|video oficial|videoclip)\b",
    re.IGNORECASE,
)

MOOD_PRESETS: dict[str, list[str]] = {
    "Rock en español": [
        "rock en español clasicos exitos",
        "soda stereo enanitos verdes caifanes exitos",
        "rock latino 90s 2000s mejores canciones",
    ],
    "Pop 2000s / 2010s": [
        "pop hits 2000s 2010s official audio",
        "best throwback pop songs 2010s",
        "exitos pop en ingles clasicos",
    ],
    "Lo-Fi / Chill": [
        "nujabes lofi hip hop song",
        "jinsang chillhop beat song",
        "home resonance synthwave song",
    ],
    "Anime Openings": [
        "best anime openings full official",
        "jrock anime opening hits",
        "iconic anime op song",
    ],
    "Reggaetón / Urbano": [
        "reggaeton clasico viejito exitos",
        "latin urban hits canciones",
        "bad bunny feid rauw alejandro exitos",
    ],
    "Electrónica / EDM": [
        "electronic dance music hits daft punk avicii",
        "house edm classics official audio",
        "future bass melodic edm tracks",
    ],
    "Indie / Alternativo": [
        "indie rock alternative hits arctic monkeys tame impala",
        "indie pop chill songs",
        "indie en español canciones",
    ],
    "Gaming OST": [
        "iconic video game soundtrack music track",
        "persona 5 hollow knight undertale ost",
        "epic gaming music soundtrack",
    ],
    "80s / 90s Clásicos": [
        "80s greatest hits rock pop songs",
        "90s classics rock pop music",
        "best retro songs 80s 90s",
    ],
    "Sorpréndeme": [
        "best songs everyone loves music",
        "underrated great songs music",
        "feel good songs playlist hits",
    ],
}


@dataclass
class SongItem:
    video_id: str
    title: str
    channel: str
    duration: int | None
    url: str
    is_auto_dj: bool = False

    def formatted_duration(self) -> str:
        if not self.duration or self.duration <= 0:
            return "--:--"
        total = int(self.duration)
        hours, rem = divmod(total, 3600)
        minutes, seconds = divmod(rem, 60)
        if hours:
            return f"{hours}:{minutes:02d}:{seconds:02d}"
        return f"{minutes}:{seconds:02d}"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "SongItem":
        return cls(
            video_id=str(data.get("video_id", "")),
            title=str(data.get("title", "Sin título")),
            channel=str(data.get("channel", "")),
            duration=data.get("duration"),
            url=str(data.get("url", "")),
            is_auto_dj=bool(data.get("is_auto_dj", False)),
        )


def _extract_entry_to_song(entry: dict) -> SongItem | None:
    if not entry:
        return None
    if entry.get("live_status") in ("is_live", "is_upcoming"):
        return None
    video_id = entry.get("id")
    if not video_id or len(str(video_id)) != 11:
        # Try parsing from url if present
        raw_url = entry.get("url") or entry.get("webpage_url") or ""
        m = re.search(r"(?:v=|youtu\.be/)([A-Za-z0-9_-]{11})", raw_url)
        if m:
            video_id = m.group(1)
        else:
            return None

    title = (entry.get("title") or "").strip()
    if not title or title in ("[Deleted video]", "[Private video]"):
        return None

    channel = (entry.get("channel") or entry.get("uploader") or "").strip()
    duration = entry.get("duration")
    if isinstance(duration, float):
        duration = int(duration)
    elif not isinstance(duration, int):
        duration = None

    return SongItem(
        video_id=str(video_id),
        title=title,
        channel=channel,
        duration=duration,
        url=f"https://youtu.be/{video_id}",
    )


def is_live_performance(song: SongItem) -> bool:
    return bool(LIVE_CONCERT_RE.search(song.title))


def studio_score(song: SongItem) -> int:
    """Higher score = cleaner studio recording with less dead air."""
    if is_live_performance(song):
        return -5
    score = 0
    if song.channel.endswith(" - Topic"):
        score += 3
    if STUDIO_AUDIO_RE.search(song.title):
        score += 2
    if MUSIC_VIDEO_RE.search(song.title):
        score -= 1
    return score


def _filter_songs(
    songs: list[SongItem],
    max_duration_seconds: int | None = None,
    exclude_ids: set[str] | None = None,
    require_known_duration: bool = False,
    avoid_live_versions: bool = True,
) -> list[SongItem]:
    seen = set(exclude_ids or set())
    result: list[SongItem] = []
    for song in songs:
        if song.video_id in seen:
            continue
        if avoid_live_versions and is_live_performance(song):
            continue
        if require_known_duration and song.duration is None:
            continue
        # Skip livestreams or ultra-long compilations if max_duration_seconds is set
        if max_duration_seconds and song.duration and song.duration > max_duration_seconds:
            continue
        # Skip very short clips (< 45s) unless duration unknown
        if song.duration is not None and song.duration < 45:
            continue
        seen.add(song.video_id)
        result.append(song)
    return result


class YouTubeService:
    """Searches YouTube, loads playlists, and generates recommendations using yt-dlp."""

    _CACHE_TTL_SECONDS = 300.0
    _CACHE_MAX_ENTRIES = 24

    def __init__(self) -> None:
        self._cache: dict[tuple, tuple[float, list[SongItem]]] = {}
        self._cache_lock = threading.Lock()

    def _cache_get(self, key: tuple) -> list[SongItem] | None:
        with self._cache_lock:
            item = self._cache.get(key)
            if item is None:
                return None
            ts, value = item
            if time.time() - ts > self._CACHE_TTL_SECONDS:
                self._cache.pop(key, None)
                return None
            return list(value)

    def _cache_set(self, key: tuple, value: list[SongItem]) -> None:
        with self._cache_lock:
            if len(self._cache) >= self._CACHE_MAX_ENTRIES:
                oldest_key = min(self._cache, key=lambda k: self._cache[k][0])
                self._cache.pop(oldest_key, None)
            self._cache[key] = (time.time(), list(value))

    @staticmethod
    def _base_ydl_opts(**extra: Any) -> dict[str, Any]:
        opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "extract_flat": "in_playlist",
            "skip_download": True,
            "ignoreerrors": True,
            "cachedir": False,
        }
        opts.update(extra)
        return opts

    @staticmethod
    def is_youtube_url(text: str) -> bool:
        return bool(YOUTUBE_URL_RE.search(text.strip()))

    def search_or_load(
        self,
        query: str,
        limit: int = 8,
        max_duration_seconds: int | None = None,
        avoid_live_versions: bool = True,
    ) -> list[SongItem]:
        text = query.strip()
        if not text:
            return []

        if self.is_youtube_url(text):
            return self.load_url(text, max_items=30)

        # If the user explicitly searches for a live version, honor their query
        explicit_live = bool(LIVE_CONCERT_RE.search(text) or re.search(r"\blive\b", text, re.IGNORECASE))
        return self.search_songs(
            text,
            limit=limit,
            max_duration_seconds=max_duration_seconds,
            avoid_live_versions=avoid_live_versions and not explicit_live,
        )

    def search_songs(
        self,
        query: str,
        limit: int = 8,
        max_duration_seconds: int | None = None,
        exclude_ids: Iterable[str] | None = None,
        avoid_live_versions: bool = True,
    ) -> list[SongItem]:
        cache_key = ("search", query.strip().lower(), limit, max_duration_seconds, avoid_live_versions)
        cached = self._cache_get(cache_key)
        if cached is not None:
            excludes = set(exclude_ids or [])
            return [s for s in cached if s.video_id not in excludes][:limit]

        fetch_count = max(limit * 2 + 4, 20)
        ydl_opts = self._base_ydl_opts()
        yt_dlp = _get_yt_dlp()
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(f"ytsearch{fetch_count}:{query}", download=False)

        entries = (info or {}).get("entries") or []
        songs = [s for e in entries if (s := _extract_entry_to_song(e)) is not None]
        # Cache unfiltered-by-excludes studio list for fast repeat queries
        clean_all = _filter_songs(
            songs,
            max_duration_seconds=max_duration_seconds,
            exclude_ids=None,
            require_known_duration=bool(max_duration_seconds),
            avoid_live_versions=avoid_live_versions,
        )
        if not clean_all and songs:
            clean_all = _filter_songs(
                songs,
                max_duration_seconds=None,
                exclude_ids=None,
                avoid_live_versions=False,
            )
        self._cache_set(cache_key, clean_all)

        excludes = set(exclude_ids or [])
        return [s for s in clean_all if s.video_id not in excludes][:limit]

    def load_url(self, url: str, max_items: int = 30) -> list[SongItem]:
        ydl_opts = self._base_ydl_opts(playlistend=max_items)
        yt_dlp = _get_yt_dlp()
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url.strip(), download=False)

        if not info:
            return []

        if "entries" in info and info["entries"]:
            songs = [s for e in info["entries"] if (s := _extract_entry_to_song(e)) is not None]
            return _filter_songs(songs, avoid_live_versions=False)

        song = _extract_entry_to_song(info)
        return [song] if song else []

    def recommend_similar(
        self,
        seed_song: SongItem,
        limit: int = 10,
        max_duration_seconds: int | None = 480,
        exclude_ids: Iterable[str] | None = None,
        avoid_live_versions: bool = True,
    ) -> list[SongItem]:
        """Get similar studio songs using YouTube's automatic Radio Mix (list=RD<video_id>)."""
        excludes = set(exclude_ids or [])
        excludes.add(seed_song.video_id)

        cache_key = ("similar", seed_song.video_id, max_duration_seconds, avoid_live_versions)
        cached = self._cache_get(cache_key)
        if cached is not None:
            return [s for s in cached if s.video_id not in excludes][:limit]

        mix_url = f"https://www.youtube.com/watch?v={seed_song.video_id}&list=RD{seed_song.video_id}"
        ydl_opts = self._base_ydl_opts(playlistend=max(limit + 18, 25))
        yt_dlp = _get_yt_dlp()

        songs: list[SongItem] = []
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(mix_url, download=False)
            entries = (info or {}).get("entries") or []
            songs = [s for e in entries if (s := _extract_entry_to_song(e)) is not None]
        except Exception:
            songs = []

        filtered_all = _filter_songs(
            songs,
            max_duration_seconds=max_duration_seconds,
            exclude_ids={seed_song.video_id},
            avoid_live_versions=avoid_live_versions,
        )

        # Fallback to artist/title similarity search if Radio Mix yielded too few studio songs
        if len(filtered_all) < max(3, limit):
            clean_seed = re.sub(r"\([^)]*\)|\[[^\]]*\]", "", seed_song.title).strip()
            artist_hint = seed_song.channel.replace(" - Topic", "").strip()
            fallback_query = f"{artist_hint} {clean_seed} official audio".strip()
            extra = self.search_songs(
                fallback_query,
                limit=max(limit, 10),
                max_duration_seconds=max_duration_seconds,
                exclude_ids={seed_song.video_id} | {s.video_id for s in filtered_all},
                avoid_live_versions=avoid_live_versions,
            )
            filtered_all.extend(extra)

        # Prioritize studio audio tracks (- Topic / Official Audio) over theatrical music videos
        if avoid_live_versions and filtered_all:
            filtered_all.sort(key=studio_score, reverse=True)

        self._cache_set(cache_key, filtered_all)
        return [s for s in filtered_all if s.video_id not in excludes][:limit]

    def recommend_from_history(
        self,
        seed_songs: list[SongItem],
        limit: int = 10,
        max_duration_seconds: int | None = 480,
        exclude_ids: Iterable[str] | None = None,
        avoid_live_versions: bool = True,
        max_seeds: int = 3,
    ) -> list[SongItem]:
        """Blend YouTube Radio Mixes from the most recent stream songs.

        Tracks that appear across multiple recent seeds get a strong relevance
        boost so recommendations match the actual vibe of songs being requested,
        while limiting consecutive tracks from the exact same channel/artist.
        """
        unique_seeds: list[SongItem] = []
        seen_seed_ids: set[str] = set()
        for s in seed_songs:
            if s and s.video_id and len(s.video_id) == 11 and s.video_id not in seen_seed_ids:
                seen_seed_ids.add(s.video_id)
                unique_seeds.append(s)
        if not unique_seeds:
            return []

        excludes = set(exclude_ids or []) | seen_seed_ids
        active_seeds = unique_seeds[: max(1, min(max_seeds, 4))]
        if len(active_seeds) == 1:
            return self.recommend_similar(
                active_seeds[0],
                limit=limit,
                max_duration_seconds=max_duration_seconds,
                exclude_ids=excludes,
                avoid_live_versions=avoid_live_versions,
            )

        per_seed_limit = max(limit + 8, 16)

        def _fetch_one(seed: SongItem) -> list[SongItem]:
            try:
                return self.recommend_similar(
                    seed,
                    limit=per_seed_limit,
                    max_duration_seconds=max_duration_seconds,
                    exclude_ids=excludes,
                    avoid_live_versions=avoid_live_versions,
                )
            except Exception:
                return []

        with ThreadPoolExecutor(max_workers=min(3, len(active_seeds))) as pool:
            seed_lists = list(pool.map(_fetch_one, active_seeds))

        scores: dict[str, float] = {}
        hit_counts: dict[str, int] = {}
        songs_by_id: dict[str, SongItem] = {}

        for seed_idx, candidates in enumerate(seed_lists):
            # Newer songs in the stream weigh more heavily
            base_weight = max(2.5, 6.0 - seed_idx * 1.3)
            for rank, song in enumerate(candidates):
                vid = song.video_id
                if vid in excludes:
                    continue
                songs_by_id.setdefault(vid, song)
                prev_hits = hit_counts.get(vid, 0)
                hit_counts[vid] = prev_hits + 1
                rank_score = max(0.5, base_weight - rank * 0.22)
                overlap_bonus = 9.5 if prev_hits >= 1 else 0.0
                scores[vid] = scores.get(vid, 0.0) + rank_score + overlap_bonus

        if not songs_by_id:
            return []

        if avoid_live_versions:
            for vid, song in songs_by_id.items():
                scores[vid] += studio_score(song) * 1.2

        ranked = sorted(songs_by_id.values(), key=lambda s: scores[s.video_id], reverse=True)

        # Gentle artist/channel diversity: prefer at most 2 per channel in first pass
        selected: list[SongItem] = []
        overflow: list[SongItem] = []
        channel_counts: dict[str, int] = {}
        for song in ranked:
            ch_key = song.channel.replace(" - Topic", "").strip().lower()
            if ch_key and channel_counts.get(ch_key, 0) >= 2:
                overflow.append(song)
                continue
            if ch_key:
                channel_counts[ch_key] = channel_counts.get(ch_key, 0) + 1
            selected.append(song)
            if len(selected) >= limit:
                break

        if len(selected) < limit:
            for song in overflow:
                selected.append(song)
                if len(selected) >= limit:
                    break

        return selected[:limit]

    def recommend_by_mood(
        self,
        mood_or_prompt: str,
        limit: int = 10,
        max_duration_seconds: int | None = 480,
        exclude_ids: Iterable[str] | None = None,
        avoid_live_versions: bool = True,
    ) -> list[SongItem]:
        """Discover diverse studio tracks by preset mood/genre or a freeform description."""
        excludes = set(exclude_ids or [])
        prompt = mood_or_prompt.strip()
        if prompt in MOOD_PRESETS:
            query = random.choice(MOOD_PRESETS[prompt])
        else:
            query = f"{prompt} official audio"

        seed_candidates = self.search_songs(
            query,
            limit=6,
            max_duration_seconds=max_duration_seconds,
            exclude_ids=excludes,
            avoid_live_versions=avoid_live_versions,
        )
        if not seed_candidates:
            return []

        # Use a studio seed track to pull a diverse YouTube Radio Mix
        seed = random.choice(seed_candidates[:3])
        mixed = self.recommend_similar(
            seed,
            limit=limit,
            max_duration_seconds=max_duration_seconds,
            exclude_ids=excludes,
            avoid_live_versions=avoid_live_versions,
        )

        combined: list[SongItem] = []
        seen = set(excludes)
        for song in [seed, *mixed, *seed_candidates]:
            if song.video_id not in seen:
                seen.add(song.video_id)
                combined.append(song)
            if len(combined) >= limit:
                break

        if avoid_live_versions and combined:
            combined.sort(key=studio_score, reverse=True)

        return combined[:limit]
