from __future__ import annotations

import datetime
import os
import random
import re
import subprocess
import threading
import time
import webbrowser
from collections import deque
from pathlib import Path
from tkinter import Canvas, filedialog, messagebox

import customtkinter as ctk

from audio_preview import AudioPreviewPlayer
from config import (
    AppConfig,
    load_config,
    load_queue_backup,
    load_stream_history,
    save_config,
    save_queue_backup,
    save_stream_history,
)
from mobile_server import (
    ANDROID_APK_DOWNLOAD_URL,
    MOBILE_PWA_URL,
    MobileBridgeServer,
    build_credentials_qr_url,
    render_qr_to_canvas,
)
from nightbot_service import (
    NIGHTBOT_REDIRECT_URI,
    NightbotAPIError,
    NightbotQueueState,
    NightbotService,
    NightbotTokenBundle,
)
from twitch_client import TwitchIRCClient
from twitch_helix import RECOMMENDED_MOD_SCOPES, TokenInfo, TwitchHelixClient
from updater import (
    APP_VERSION,
    UpdateInfo,
    check_for_updates,
    download_and_launch_updater,
    is_frozen_exe,
)
from youtube_service import MOOD_PRESETS, SongItem, YouTubeService

# Modern low-glare dark studio palette (flat native rendering, zero image overhead)
APP_BG = "#0E0E14"
HEADER_BG = "#14141F"
PANEL_BG = "#151520"
CARD_BORDER = "#252538"
ITEM_BG = "#1C1C2B"
ITEM_HOVER = "#26263A"
STREAM_ITEM_BG = "#172030"
NOW_PLAYING_BG = "#22183A"
AUTO_DJ_BG = "#2A2115"
PILL_BG = "#1D1D2C"
BTN_SECONDARY = "#2B2B3F"
BTN_SECONDARY_HOVER = "#393954"

TWITCH_PURPLE = "#9146FF"
TWITCH_PURPLE_HOVER = "#772CE8"
SUCCESS_GREEN = "#22C55E"
WARN_AMBER = "#F59E0B"
DANGER_RED = "#EF4444"
TEXT_PRIMARY = "#F3F4F6"
TEXT_MUTED = "#9898B0"

AUTO_DJ_LEAD_SECONDS = 10
AUTO_DJ_PREFETCH_SECONDS = 22
NIGHTBOT_POLL_FAST = 5.0
NIGHTBOT_POLL_ACTIVE = 12.0
NIGHTBOT_POLL_IDLE = 25.0
AUTO_DJ_POST_SEND_GUARD = 15.0
SCHEDULER_TICK_MS = 1000
MAX_LOG_LINES = 200
MAX_HISTORY_IDS = 500


class SongRequesterApp(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title(f"StreamMod v{APP_VERSION} • Control de Stream, Moderador & Nightbot")
        self.geometry("1160x740")
        self.minsize(980, 620)
        self.configure(fg_color=APP_BG)

        # Shared font cache (reused across all cards to prevent Tk font allocations/leaks)
        self.f_brand = ctk.CTkFont(size=18, weight="bold")
        self.f_h2 = ctk.CTkFont(size=14, weight="bold")
        self.f_bold_13 = ctk.CTkFont(size=13, weight="bold")
        self.f_bold_12 = ctk.CTkFont(size=12, weight="bold")
        self.f_reg_12 = ctk.CTkFont(size=12)
        self.f_bold_11 = ctk.CTkFont(size=11, weight="bold")
        self.f_reg_11 = ctk.CTkFont(size=11)
        self.f_tiny = ctk.CTkFont(size=10, weight="bold")

        self.config_data: AppConfig = load_config()
        self.yt = YouTubeService()
        self.nightbot = NightbotService()
        self.helix = TwitchHelixClient()
        self.preview = AudioPreviewPlayer(
            on_state=lambda st, song, detail: self.after(0, self._on_preview_state, st, song, detail),
            on_progress=lambda pos, dur: self.after(0, self._on_preview_progress, pos, dur),
        )
        self._preview_duration: float = 0.0
        self._preview_seeking: bool = False
        self._recent_chatters: deque[str] = deque(maxlen=6)
        self._chat_line_count: int = 0
        self._chat_mode_state: dict[str, object] = {
            "slow_mode": False,
            "slow_mode_wait_time": 0,
            "follower_mode": False,
            "subscriber_mode": False,
            "emote_mode": False,
            "shield_mode": False,
        }
        self.irc = TwitchIRCClient(
            on_log=lambda msg: self.after(0, self.log, msg),
            on_status=lambda connected, text: self.after(0, self._update_connection_ui, connected, text),
            on_bot_feedback=lambda kind, text: self.after(0, self._handle_bot_feedback, kind, text),
            on_mod_status=lambda is_mod: self.after(0, self._on_irc_mod_detected, is_mod),
            on_chat_message=lambda sender, text: self.after(0, self._on_live_chat_message, sender, text),
        )
        self._irc_is_mod: bool = False

        self.queue: list[SongItem] = [
            SongItem.from_dict(item) for item in load_queue_backup() if item.get("url")
        ]
        self.stream_song_history: list[SongItem] = [
            SongItem.from_dict(item) for item in load_stream_history() if item.get("video_id")
        ]
        self._fallback_song_history: list[SongItem] = []
        self._auto_dj_sent_ids: set[str] = set()
        self._reco_mode: str = "stream"
        self._last_reco_seed_sig: tuple[str, ...] = ()
        self._reco_fetching: bool = False
        self._history_deque: deque[str] = deque(maxlen=MAX_HISTORY_IDS)
        self.history_ids: set[str] = set()
        self.last_sent_song: SongItem | None = None
        self.last_sent_time: float = 0.0
        self.current_recommendations: list[SongItem] = []

        self.stream_queue_state: NightbotQueueState | None = None
        self._nightbot_fetching: bool = False
        self._last_nightbot_poll: float = 0.0
        self._nightbot_last_error: str = ""
        self._last_queue_render_sig: tuple | None = None
        self._last_timer_display: tuple[str, str] | None = None
        self._log_line_count: int = 0
        self._available_update: UpdateInfo | None = None
        self._checking_updates: bool = False
        self._nightbot_logging_in: bool = False

        self.auto_running: bool = False
        self.next_send_at: float | None = None
        self._auto_dj_send_at: float | None = None
        self._busy_refill: bool = False
        self._auto_dj_token: int = 0
        self._last_auto_dj_attempt: float = 0.0
        self._retry_requeued_for_ts: float = 0.0
        self._songs_since_last_reco: int = 0
        self._last_counted_nb_video_id: str = ""
        self._pending_periodic_reco: bool = False
        self._busy_periodic_reco: bool = False
        self._nb_volume: int | None = None
        self._live_status_data: dict[str, object] = {}
        self._last_live_status_poll: float = 0.0
        self._live_status_fetching: bool = False
        self._recent_chat_lines: deque[dict[str, str]] = deque(maxlen=40)
        self._creds_qr_visible: bool = False
        self._creds_qr_hide_job: str | None = None
        self._last_live_title: str = ""
        self._last_live_game: str = ""
        self._game_search_job: str | None = None
        self._game_search_seq: int = 0
        self.mobile_bridge = MobileBridgeServer(api_handler=self._handle_mobile_api)

        self._build_ui()
        self._load_config_into_form()
        self._update_channel_pill()
        self._sync_mod_ui()
        self._update_reco_vibe_banner()
        self._update_every_n_btn()
        self._refresh_queue_ui(force=True)
        self._sync_header_status()

        # First-time setup helper: jump straight to guided Settings if not configured yet
        if not self.config_data.normalized_channel() or (
            not self.config_data.owner_mode and not self.config_data.oauth_token and not self.config_data.dry_run
        ) or (
            self.config_data.owner_mode and not self.config_data.nightbot_access_token and not self.config_data.dry_run
        ):
            self.tabs.set("⚙️ Configuración")

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(SCHEDULER_TICK_MS, self._tick_scheduler)
        if self.config_data.normalized_channel() and self.config_data.sync_nightbot_queue:
            self.after(600, lambda: self._refresh_nightbot_async(force=True))
        if self.config_data.owner_mode:
            if self.config_data.auto_start and self._has_nightbot_session():
                self.after(1100, self._on_twitch_connected)
        elif self.config_data.auto_connect and self._has_twitch_credentials():
            self.after(900, self._auto_connect_on_startup)
        self.after(4500, lambda: self._check_updates_async(manual=False))

        self.log("Aplicación lista. Busca canciones por nombre o explora Recomendaciones.")
        if not self.config_data.channel:
            self.log("👋 Bienvenido: elige si eres espectador o dueño del stream en ⚙️ Configuración.")

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=13)
        self.grid_columnconfigure(1, weight=10)
        self.grid_rowconfigure(1, weight=1)

        # Top header bar
        header = ctk.CTkFrame(
            self,
            fg_color=HEADER_BG,
            corner_radius=0,
            height=60,
            border_width=0,
        )
        header.grid(row=0, column=0, columnspan=2, sticky="ew")
        header.grid_columnconfigure(2, weight=1)

        brand_badge = ctk.CTkLabel(
            header,
            text="🎵",
            width=34,
            height=34,
            corner_radius=9,
            fg_color=TWITCH_PURPLE,
            text_color="#FFFFFF",
            font=ctk.CTkFont(size=16),
        )
        brand_badge.grid(row=0, column=0, padx=(16, 10), pady=13)

        brand_box = ctk.CTkFrame(header, fg_color="transparent")
        brand_box.grid(row=0, column=1, pady=10, sticky="w")

        ctk.CTkLabel(
            brand_box,
            text="StreamMod",
            font=self.f_brand,
            text_color=TEXT_PRIMARY,
            anchor="w",
        ).pack(side="left")

        ctk.CTkLabel(
            brand_box,
            text=f"v{APP_VERSION}",
            font=self.f_tiny,
            fg_color=PILL_BG,
            text_color=TEXT_MUTED,
            corner_radius=6,
            padx=6,
            pady=2,
        ).pack(side="left", padx=(8, 0))

        self.channel_pill = ctk.CTkLabel(
            brand_box,
            text="",
            font=self.f_bold_11,
            fg_color=PILL_BG,
            text_color=TWITCH_PURPLE,
            corner_radius=8,
            padx=8,
            pady=2,
        )
        self.channel_pill.pack(side="left", padx=(8, 0))

        self.live_header_pill = ctk.CTkLabel(
            brand_box,
            text="",
            font=self.f_bold_11,
            fg_color="#3B1117",
            text_color="#FCA5A5",
            corner_radius=8,
            padx=8,
            pady=2,
        )
        self.live_header_pill.pack_forget()

        self.mod_pill = ctk.CTkLabel(
            brand_box,
            text="🛡️ MOD",
            font=self.f_tiny,
            fg_color="#12281D",
            text_color=SUCCESS_GREEN,
            corner_radius=6,
            padx=7,
            pady=2,
        )

        # Hidden update banner button (shown automatically when a GitHub Release is available)
        self.update_btn = ctk.CTkButton(
            header,
            text="⬇ Actualizar",
            fg_color="#1E6B47",
            hover_color="#228B5A",
            font=self.f_bold_11,
            height=30,
            width=128,
            corner_radius=8,
            command=self._open_update_dialog,
        )

        # Right side of header: status pill + connect button
        self.status_badge = ctk.CTkLabel(
            header,
            text="● Desconectado",
            fg_color=PILL_BG,
            text_color=TEXT_MUTED,
            font=self.f_bold_12,
            corner_radius=12,
            padx=12,
            pady=5,
        )
        self.status_badge.grid(row=0, column=3, padx=8, pady=13, sticky="e")

        self.connect_btn = ctk.CTkButton(
            header,
            text="Conectar a Twitch",
            fg_color=TWITCH_PURPLE,
            hover_color=TWITCH_PURPLE_HOVER,
            font=self.f_bold_12,
            height=34,
            width=148,
            corner_radius=8,
            command=self._toggle_connection,
        )
        self.connect_btn.grid(row=0, column=4, padx=(4, 16), pady=13, sticky="e")

        # Subtle header bottom divider
        ctk.CTkFrame(header, fg_color=CARD_BORDER, height=1, corner_radius=0).grid(
            row=1, column=0, columnspan=5, sticky="ew"
        )

        # Left panel: Tabview + collapsible Audio Preview Mini-Player
        left_panel = ctk.CTkFrame(self, fg_color="transparent")
        left_panel.grid(row=1, column=0, padx=(14, 7), pady=12, sticky="nsew")
        left_panel.grid_columnconfigure(0, weight=1)
        left_panel.grid_rowconfigure(0, weight=1)
        left_panel.grid_rowconfigure(1, weight=0)

        self.tabs = ctk.CTkTabview(
            left_panel,
            fg_color=PANEL_BG,
            border_width=1,
            border_color=CARD_BORDER,
            corner_radius=12,
            segmented_button_fg_color=APP_BG,
            segmented_button_unselected_color=APP_BG,
            segmented_button_unselected_hover_color=ITEM_BG,
            segmented_button_selected_color=TWITCH_PURPLE,
            segmented_button_selected_hover_color=TWITCH_PURPLE_HOVER,
            command=self._on_tab_changed,
        )
        self.tabs.grid(row=0, column=0, sticky="nsew")

        self.tab_search = self.tabs.add("🔍 Buscar canción")
        self.tab_reco = self.tabs.add("✨ Recomendaciones")
        self.tab_mod = self.tabs.add("🛡️ Moderador")
        self.tab_mobile = self.tabs.add("📱 Móvil")
        self.tab_config = self.tabs.add("⚙️ Configuración")

        self._build_search_tab()
        self._build_reco_tab()
        self._build_mod_tab()
        self._build_mobile_tab()
        self._build_config_tab()
        self._build_preview_bar(left_panel)

        # Right panel: Unified Queue + Moderator Bar + Auto Controls + Collapsible Log
        self.right_panel = ctk.CTkFrame(self, fg_color="transparent")
        self.right_panel.grid(row=1, column=1, padx=(7, 14), pady=12, sticky="nsew")
        self.right_panel.grid_columnconfigure(0, weight=1)
        self.right_panel.grid_rowconfigure(0, weight=1)
        self.right_panel.grid_rowconfigure(1, weight=0)
        self.right_panel.grid_rowconfigure(2, weight=0)
        self.right_panel.grid_rowconfigure(3, weight=0)

        self._build_queue_panel(self.right_panel)
        self._build_mod_panel(self.right_panel)
        self._build_controls_panel(self.right_panel)
        self._build_log_panel(self.right_panel)

    def _build_search_tab(self) -> None:
        self.tab_search.grid_columnconfigure(0, weight=1)
        self.tab_search.grid_rowconfigure(2, weight=1)

        ctk.CTkLabel(
            self.tab_search,
            text="Escribe el nombre, artista, parte de la letra o pega un enlace/playlist de YouTube:",
            font=self.f_reg_12,
            text_color=TEXT_MUTED,
            anchor="w",
        ).grid(row=0, column=0, padx=10, pady=(8, 6), sticky="ew")

        search_bar = ctk.CTkFrame(self.tab_search, fg_color="transparent")
        search_bar.grid(row=1, column=0, padx=10, pady=(0, 8), sticky="ew")
        search_bar.grid_columnconfigure(0, weight=1)

        self.search_entry = ctk.CTkEntry(
            search_bar,
            placeholder_text="Ej: Soda Stereo De Musica Ligera  o  https://youtu.be/...",
            height=40,
            corner_radius=9,
            fg_color=APP_BG,
            border_color=CARD_BORDER,
            font=self.f_reg_12,
        )
        self.search_entry.grid(row=0, column=0, padx=(0, 8), sticky="ew")
        self.search_entry.bind("<Return>", lambda _e: self._on_search())

        self.search_btn = ctk.CTkButton(
            search_bar,
            text="Buscar",
            width=102,
            height=40,
            corner_radius=9,
            font=self.f_bold_12,
            fg_color=TWITCH_PURPLE,
            hover_color=TWITCH_PURPLE_HOVER,
            command=self._on_search,
        )
        self.search_btn.grid(row=0, column=1)

        self.search_results_frame = ctk.CTkScrollableFrame(
            self.tab_search,
            fg_color=APP_BG,
            corner_radius=10,
            label_text="Resultados de YouTube",
            label_fg_color=PANEL_BG,
            label_font=self.f_bold_12,
        )
        self.search_results_frame.grid(row=2, column=0, padx=10, pady=(2, 10), sticky="nsew")
        self.search_results_frame.grid_columnconfigure(0, weight=1)

        self._show_placeholder(
            self.search_results_frame,
            "Busca una canción arriba para agregarla a tu cola con un clic.",
        )

    def _build_reco_tab(self) -> None:
        self.tab_reco.grid_columnconfigure(0, weight=1)
        self.tab_reco.grid_rowconfigure(3, weight=1)

        # Row 0: Live Stream-Based Recommendations Banner + Primary Controls
        self.reco_vibe_card = ctk.CTkFrame(
            self.tab_reco,
            fg_color="#12261C",
            border_width=1,
            border_color="#1E6B47",
            corner_radius=10,
        )
        self.reco_vibe_card.grid(row=0, column=0, padx=10, pady=(8, 6), sticky="ew")
        self.reco_vibe_card.grid_columnconfigure(0, weight=1)

        self.reco_vibe_lbl = ctk.CTkLabel(
            self.reco_vibe_card,
            text="🎯 Basadas en lo que mandan en el stream (esperando canciones...)",
            font=self.f_bold_11,
            text_color="#86EFAC",
            anchor="w",
            justify="left",
            wraplength=460,
        )
        self.reco_vibe_lbl.grid(row=0, column=0, columnspan=2, padx=10, pady=(7, 4), sticky="ew")

        self.similar_seed_btn = ctk.CTkButton(
            self.reco_vibe_card,
            text="🎯 Recomendar según el stream",
            fg_color="#16A34A",
            hover_color="#15803D",
            text_color="#FFFFFF",
            font=self.f_bold_12,
            height=31,
            corner_radius=8,
            command=lambda: self._recommend_from_stream_history(force=True),
        )
        self.similar_seed_btn.grid(row=1, column=0, padx=(10, 6), pady=(0, 8), sticky="ew")

        self.add_all_reco_btn = ctk.CTkButton(
            self.reco_vibe_card,
            text="+ Agregar todas",
            width=136,
            height=31,
            corner_radius=8,
            font=self.f_bold_12,
            fg_color="#1E6B47",
            hover_color="#228B5A",
            state="disabled",
            command=self._add_all_recommendations,
        )
        self.add_all_reco_btn.grid(row=1, column=1, padx=(0, 10), pady=(0, 8))

        # Row 1: Optional custom prompt
        prompt_row = ctk.CTkFrame(self.tab_reco, fg_color="transparent")
        prompt_row.grid(row=1, column=0, padx=10, pady=(0, 6), sticky="ew")
        prompt_row.grid_columnconfigure(0, weight=1)

        self.reco_entry = ctk.CTkEntry(
            prompt_row,
            placeholder_text="¿O buscas otro estilo/artista? Ej: parecido a Daft Punk, rock 2000s...",
            height=34,
            corner_radius=9,
            fg_color=APP_BG,
            border_color=CARD_BORDER,
            font=self.f_reg_12,
        )
        self.reco_entry.grid(row=0, column=0, padx=(0, 8), sticky="ew")
        self.reco_entry.bind("<Return>", lambda _e: self._on_recommend_prompt())

        self.reco_btn = ctk.CTkButton(
            prompt_row,
            text="Buscar estilo",
            width=112,
            height=34,
            corner_radius=9,
            font=self.f_bold_12,
            fg_color=TWITCH_PURPLE,
            hover_color=TWITCH_PURPLE_HOVER,
            command=self._on_recommend_prompt,
        )
        self.reco_btn.grid(row=0, column=1)

        # Row 2: Optional manual mood presets
        chips_frame = ctk.CTkFrame(
            self.tab_reco,
            fg_color=APP_BG,
            border_width=1,
            border_color=CARD_BORDER,
            corner_radius=10,
        )
        chips_frame.grid(row=2, column=0, padx=10, pady=(0, 6), sticky="ew")

        preset_names = list(MOOD_PRESETS.keys())
        cols = 5
        for c in range(cols):
            chips_frame.grid_columnconfigure(c, weight=1)

        for idx, mood in enumerate(preset_names):
            r, c = divmod(idx, cols)
            ctk.CTkButton(
                chips_frame,
                text=mood,
                height=26,
                corner_radius=7,
                font=self.f_reg_11,
                fg_color=ITEM_BG,
                hover_color=TWITCH_PURPLE,
                command=lambda m=mood: self._fetch_mood_recommendations(m),
            ).grid(row=r, column=c, padx=4, pady=3, sticky="ew")

        # Row 3: Recommended songs list
        self.reco_results_frame = ctk.CTkScrollableFrame(
            self.tab_reco,
            fg_color=APP_BG,
            corner_radius=10,
            label_text="Canciones recomendadas según lo que mandan (estudio)",
            label_fg_color=PANEL_BG,
            label_font=self.f_bold_12,
        )
        self.reco_results_frame.grid(row=3, column=0, padx=10, pady=(2, 10), sticky="nsew")
        self.reco_results_frame.grid_columnconfigure(0, weight=1)

        self._show_placeholder(
            self.reco_results_frame,
            "Las recomendaciones se ajustan automáticamente a las canciones que van mandando en el stream.",
        )

    def _build_mod_tab(self) -> None:
        scroll = ctk.CTkScrollableFrame(self.tab_mod, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=6, pady=6)
        scroll.grid_columnconfigure(0, weight=1)

        def mk_entry(parent: ctk.CTkBaseClass, placeholder: str) -> ctk.CTkEntry:
            return ctk.CTkEntry(
                parent,
                placeholder_text=placeholder,
                height=32,
                corner_radius=8,
                fg_color=PANEL_BG,
                border_color=CARD_BORDER,
                font=self.f_reg_12,
            )

        # ---- Top Bar: Twitch Mod Permissions Status ----
        perm_card = ctk.CTkFrame(
            scroll,
            fg_color=APP_BG,
            border_width=1,
            border_color=CARD_BORDER,
            corner_radius=10,
        )
        perm_card.grid(row=0, column=0, padx=6, pady=(2, 8), sticky="ew")
        perm_card.grid_columnconfigure(0, weight=1)

        self.mod_perm_lbl = ctk.CTkLabel(
            perm_card,
            text="🛡️ Panel completo de Moderador (Nightbot + Twitch)",
            font=self.f_bold_11,
            text_color=TEXT_MUTED,
            anchor="w",
            wraplength=360,
            justify="left",
        )
        self.mod_perm_lbl.grid(row=0, column=0, padx=(10, 6), pady=8, sticky="ew")

        perm_btns = ctk.CTkFrame(perm_card, fg_color="transparent")
        perm_btns.grid(row=0, column=1, padx=(4, 10), pady=6, sticky="e")

        ctk.CTkButton(
            perm_btns,
            text="🔄 Validar",
            width=74,
            height=26,
            corner_radius=6,
            font=self.f_reg_11,
            fg_color=BTN_SECONDARY,
            hover_color=BTN_SECONDARY_HOVER,
            command=lambda: self._validate_helix_scopes_async(announce=True),
        ).pack(side="left", padx=(0, 4))

        ctk.CTkButton(
            perm_btns,
            text="🔑 Permisos Mod",
            width=114,
            height=26,
            corner_radius=6,
            font=self.f_bold_11,
            fg_color=TWITCH_PURPLE,
            hover_color=TWITCH_PURPLE_HOVER,
            command=self._show_token_help,
        ).pack(side="left")

        # ---- Card 0.5: Live Stream Dashboard (Live Status, Viewers, Uptime, Title, Game & Nightbot Volume) ----
        self.live_dash_card = ctk.CTkFrame(
            scroll,
            fg_color="#121A26",
            border_width=1,
            border_color="#253852",
            corner_radius=10,
        )
        self.live_dash_card.grid(row=1, column=0, padx=6, pady=(0, 8), sticky="ew")
        self.live_dash_card.grid_columnconfigure(0, weight=1)

        dash_top = ctk.CTkFrame(self.live_dash_card, fg_color="transparent")
        dash_top.grid(row=0, column=0, padx=10, pady=(8, 4), sticky="ew")
        dash_top.grid_columnconfigure(0, weight=1)

        self.dash_live_lbl = ctk.CTkLabel(
            dash_top,
            text="⚫ Estado del stream: consultando...",
            font=self.f_bold_12,
            text_color=TEXT_MUTED,
            anchor="w",
        )
        self.dash_live_lbl.grid(row=0, column=0, sticky="w")

        self.dash_vol_badge = ctk.CTkLabel(
            dash_top,
            text="🔊 Vol: --%",
            font=self.f_bold_11,
            fg_color=ITEM_BG,
            text_color=TEXT_MUTED,
            corner_radius=7,
            padx=8,
            pady=2,
        )
        self.dash_vol_badge.grid(row=0, column=1, padx=(6, 6), sticky="e")

        ctk.CTkButton(
            dash_top,
            text="📺 Ver Stream",
            width=90,
            height=24,
            corner_radius=6,
            font=self.f_bold_11,
            fg_color=TWITCH_PURPLE,
            hover_color=TWITCH_PURPLE_HOVER,
            command=self._open_mini_stream_window,
        ).grid(row=0, column=2, padx=(0, 5), sticky="e")

        ctk.CTkButton(
            dash_top,
            text="🔄 Todo",
            width=64,
            height=24,
            corner_radius=6,
            font=self.f_bold_11,
            fg_color=BTN_SECONDARY,
            hover_color=TWITCH_PURPLE,
            command=lambda: self._refresh_all_live_dashboard_async(announce=True),
        ).grid(row=0, column=3, sticky="e")

        self.dash_title_lbl = ctk.CTkLabel(
            self.live_dash_card,
            text="📝 Título: —",
            font=self.f_reg_11,
            text_color=TEXT_PRIMARY,
            anchor="w",
            justify="left",
            wraplength=500,
        )
        self.dash_title_lbl.grid(row=1, column=0, padx=10, pady=(0, 2), sticky="ew")

        self.dash_game_lbl = ctk.CTkLabel(
            self.live_dash_card,
            text="🎮 Juego / Categoría: —",
            font=self.f_reg_11,
            text_color=TEXT_MUTED,
            anchor="w",
        )
        self.dash_game_lbl.grid(row=2, column=0, padx=10, pady=(0, 8), sticky="ew")

        # ---- Card 1: User Moderation (Timeout, Ban, Unban, Permit) ----
        user_card = ctk.CTkFrame(
            scroll,
            fg_color=APP_BG,
            border_width=1,
            border_color=CARD_BORDER,
            corner_radius=10,
        )
        user_card.grid(row=2, column=0, padx=6, pady=(0, 8), sticky="ew")
        user_card.grid_columnconfigure(0, weight=1)
        user_card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            user_card,
            text="👤 Moderar usuario (toca un nombre reciente o escríbelo)",
            font=self.f_bold_12,
            text_color=SUCCESS_GREEN,
            anchor="w",
        ).grid(row=0, column=0, columnspan=2, padx=10, pady=(8, 4), sticky="ew")

        self.recent_chatters_frame = ctk.CTkFrame(user_card, fg_color="transparent")
        self.recent_chatters_frame.grid(row=1, column=0, columnspan=2, padx=10, pady=(0, 4), sticky="ew")
        ctk.CTkLabel(
            self.recent_chatters_frame,
            text="Aquí aparecerán los usuarios activos del chat para seleccionarlos con 1 clic.",
            font=self.f_reg_11,
            text_color=TEXT_MUTED,
        ).pack(side="left")

        self.mod_target_entry = mk_entry(user_card, "Usuario (ej: viewer123)")
        self.mod_target_entry.grid(row=2, column=0, padx=(10, 4), pady=4, sticky="ew")

        self.mod_reason_entry = mk_entry(user_card, "Motivo (opcional)")
        self.mod_reason_entry.grid(row=2, column=1, padx=(4, 10), pady=4, sticky="ew")

        u_btns = ctk.CTkFrame(user_card, fg_color="transparent")
        u_btns.grid(row=3, column=0, columnspan=2, padx=10, pady=(4, 10), sticky="ew")
        for c in range(6):
            u_btns.grid_columnconfigure(c, weight=1)

        ctk.CTkButton(
            u_btns,
            text="🔗 Permit",
            height=28,
            corner_radius=7,
            font=self.f_bold_11,
            fg_color=TWITCH_PURPLE,
            hover_color=TWITCH_PURPLE_HOVER,
            command=self._mod_permit_user,
        ).grid(row=0, column=0, padx=(0, 3), sticky="ew")

        ctk.CTkButton(
            u_btns,
            text="⏱ 1m",
            height=28,
            corner_radius=7,
            font=self.f_bold_11,
            fg_color="#8A4B08",
            hover_color="#B45309",
            command=lambda: self._helix_timeout_ban(60),
        ).grid(row=0, column=1, padx=2, sticky="ew")

        ctk.CTkButton(
            u_btns,
            text="⏱ 5m",
            height=28,
            corner_radius=7,
            font=self.f_bold_11,
            fg_color="#8A4B08",
            hover_color="#B45309",
            command=lambda: self._helix_timeout_ban(300),
        ).grid(row=0, column=2, padx=2, sticky="ew")

        ctk.CTkButton(
            u_btns,
            text="⏱ 10m",
            height=28,
            corner_radius=7,
            font=self.f_bold_11,
            fg_color="#8A4B08",
            hover_color="#B45309",
            command=lambda: self._helix_timeout_ban(600),
        ).grid(row=0, column=3, padx=2, sticky="ew")

        ctk.CTkButton(
            u_btns,
            text="🔨 Ban",
            height=28,
            corner_radius=7,
            font=self.f_bold_11,
            fg_color="#7F1D1D",
            hover_color=DANGER_RED,
            command=lambda: self._helix_timeout_ban(None),
        ).grid(row=0, column=4, padx=2, sticky="ew")

        ctk.CTkButton(
            u_btns,
            text="✅ Unban",
            height=28,
            corner_radius=7,
            font=self.f_bold_11,
            fg_color="#1E6B47",
            hover_color="#228B5A",
            command=self._helix_unban,
        ).grid(row=0, column=5, padx=(3, 0), sticky="ew")

        # ---- Card 2: Twitch Chat Controls (Live-Synced Glowing Toggles) ----
        chat_card = ctk.CTkFrame(
            scroll,
            fg_color=APP_BG,
            border_width=1,
            border_color=CARD_BORDER,
            corner_radius=10,
        )
        chat_card.grid(row=3, column=0, padx=6, pady=(0, 8), sticky="ew")
        chat_card.grid_columnconfigure(0, weight=1)

        chat_hdr = ctk.CTkFrame(chat_card, fg_color="transparent")
        chat_hdr.grid(row=0, column=0, padx=10, pady=(8, 6), sticky="ew")
        chat_hdr.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            chat_hdr,
            text="💬 Modos del chat y anuncios (Twitch)",
            font=self.f_bold_12,
            text_color=TWITCH_PURPLE,
            anchor="w",
        ).grid(row=0, column=0, sticky="w")

        self.chat_modes_summary_lbl = ctk.CTkLabel(
            chat_hdr,
            text="● Chat normal",
            font=self.f_tiny,
            fg_color=PANEL_BG,
            text_color=TEXT_MUTED,
            corner_radius=7,
            padx=8,
            pady=2,
        )
        self.chat_modes_summary_lbl.grid(row=0, column=1, padx=(6, 4))

        ctk.CTkButton(
            chat_hdr,
            text="🔄",
            width=26,
            height=22,
            corner_radius=6,
            font=self.f_tiny,
            fg_color=BTN_SECONDARY,
            hover_color=TWITCH_PURPLE,
            command=lambda: self._refresh_chat_modes_async(announce=True),
        ).grid(row=0, column=2)

        # Row 1: Slow mode 3-option highlight + Clear chat
        modes1 = ctk.CTkFrame(chat_card, fg_color="transparent")
        modes1.grid(row=1, column=0, padx=10, pady=(0, 5), sticky="ew")
        for c in range(4):
            modes1.grid_columnconfigure(c, weight=1)

        self.btn_slow_off = ctk.CTkButton(
            modes1,
            text="🐢 Lento: OFF",
            height=30,
            corner_radius=7,
            border_width=1,
            font=self.f_bold_11,
            command=lambda: self._helix_chat_setting({"slow_mode": False}, "Modo lento OFF"),
        )
        self.btn_slow_off.grid(row=0, column=0, padx=(0, 3), sticky="ew")

        self.btn_slow_10 = ctk.CTkButton(
            modes1,
            text="🐢 Lento 10s",
            height=30,
            corner_radius=7,
            border_width=1,
            font=self.f_bold_11,
            command=lambda: self._helix_chat_setting(
                {"slow_mode": True, "slow_mode_wait_time": 10}, "Modo lento 10s ON"
            ),
        )
        self.btn_slow_10.grid(row=0, column=1, padx=3, sticky="ew")

        self.btn_slow_30 = ctk.CTkButton(
            modes1,
            text="🐢 Lento 30s",
            height=30,
            corner_radius=7,
            border_width=1,
            font=self.f_bold_11,
            command=lambda: self._helix_chat_setting(
                {"slow_mode": True, "slow_mode_wait_time": 30}, "Modo lento 30s ON"
            ),
        )
        self.btn_slow_30.grid(row=0, column=2, padx=3, sticky="ew")

        ctk.CTkButton(
            modes1,
            text="🧹 Limpiar chat",
            height=30,
            corner_radius=7,
            font=self.f_bold_11,
            fg_color="#4C2026",
            hover_color=DANGER_RED,
            command=self._helix_clear_chat,
        ).grid(row=0, column=3, padx=(3, 0), sticky="ew")

        # Row 2: 1-click glowing toggles (Followers, Subs, Emotes, Shield)
        modes2 = ctk.CTkFrame(chat_card, fg_color="transparent")
        modes2.grid(row=2, column=0, padx=10, pady=(0, 6), sticky="ew")
        for c in range(4):
            modes2.grid_columnconfigure(c, weight=1)

        self.btn_followers = ctk.CTkButton(
            modes2,
            text="💜 Seguidores: OFF",
            height=32,
            corner_radius=7,
            border_width=1,
            font=self.f_bold_11,
            command=self._toggle_followers_mode,
        )
        self.btn_followers.grid(row=0, column=0, padx=(0, 3), sticky="ew")

        self.btn_subs = ctk.CTkButton(
            modes2,
            text="⭐ Subs: OFF",
            height=32,
            corner_radius=7,
            border_width=1,
            font=self.f_bold_11,
            command=self._toggle_subs_mode,
        )
        self.btn_subs.grid(row=0, column=1, padx=3, sticky="ew")

        self.btn_emotes = ctk.CTkButton(
            modes2,
            text="😀 Emotes: OFF",
            height=32,
            corner_radius=7,
            border_width=1,
            font=self.f_bold_11,
            command=self._toggle_emotes_mode,
        )
        self.btn_emotes.grid(row=0, column=2, padx=3, sticky="ew")

        self.btn_shield = ctk.CTkButton(
            modes2,
            text="🛡️ Escudo: OFF",
            height=32,
            corner_radius=7,
            border_width=1,
            font=self.f_bold_11,
            command=self._toggle_shield_mode,
        )
        self.btn_shield.grid(row=0, column=3, padx=(3, 0), sticky="ew")

        self._render_chat_mode_buttons()

        # Announcement row
        ann_row = ctk.CTkFrame(chat_card, fg_color="transparent")
        ann_row.grid(row=3, column=0, padx=10, pady=(2, 10), sticky="ew")
        ann_row.grid_columnconfigure(0, weight=1)

        self.mod_announce_entry = mk_entry(ann_row, "Anuncio destacado en el chat...")
        self.mod_announce_entry.grid(row=0, column=0, padx=(0, 6), sticky="ew")
        self.mod_announce_entry.bind("<Return>", lambda _e: self._helix_announcement())

        self.mod_announce_color = ctk.CTkOptionMenu(
            ann_row,
            values=["purple", "blue", "green", "orange", "primary"],
            width=86,
            height=32,
            fg_color=BTN_SECONDARY,
            button_color=TWITCH_PURPLE,
            font=self.f_reg_11,
        )
        self.mod_announce_color.set("purple")
        self.mod_announce_color.grid(row=0, column=1, padx=(0, 6))

        ctk.CTkButton(
            ann_row,
            text="📢 Anunciar",
            width=96,
            height=32,
            corner_radius=8,
            font=self.f_bold_11,
            fg_color=TWITCH_PURPLE,
            hover_color=TWITCH_PURPLE_HOVER,
            command=self._helix_announcement,
        ).grid(row=0, column=2)

        # ---- Card 3: Stream Info, Polls & Nightbot Commands/Filters ----
        nb_card = ctk.CTkFrame(
            scroll,
            fg_color=APP_BG,
            border_width=1,
            border_color=CARD_BORDER,
            corner_radius=10,
        )
        nb_card.grid(row=4, column=0, padx=6, pady=(0, 8), sticky="ew")
        nb_card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            nb_card,
            text="📺 Stream y Nightbot (Título, Juego, Encuestas y Comandos)",
            font=self.f_bold_12,
            text_color=WARN_AMBER,
            anchor="w",
        ).grid(row=0, column=0, padx=10, pady=(8, 6), sticky="ew")

        # Title (auto-prefilled with current live stream title)
        t_row = ctk.CTkFrame(nb_card, fg_color="transparent")
        t_row.grid(row=1, column=0, padx=10, pady=3, sticky="ew")
        t_row.grid_columnconfigure(0, weight=1)
        self.mod_title_entry = mk_entry(t_row, "Título actual / nuevo del stream...")
        self.mod_title_entry.grid(row=0, column=0, padx=(0, 6), sticky="ew")
        ctk.CTkButton(
            t_row,
            text="📝 Cambiar título",
            width=116,
            height=32,
            corner_radius=8,
            font=self.f_bold_11,
            fg_color=BTN_SECONDARY,
            hover_color=TWITCH_PURPLE,
            command=self._apply_stream_title_from_entry,
        ).grid(row=0, column=1)

        # Game (auto-prefilled + live Twitch category search suggestions)
        g_row = ctk.CTkFrame(nb_card, fg_color="transparent")
        g_row.grid(row=2, column=0, padx=10, pady=3, sticky="ew")
        g_row.grid_columnconfigure(0, weight=1)
        self.mod_game_entry = mk_entry(g_row, "Juego / categoría actual (escribe para buscar en Twitch)...")
        self.mod_game_entry.grid(row=0, column=0, padx=(0, 6), sticky="ew")
        self.mod_game_entry.bind("<KeyRelease>", self._on_mod_game_keyrelease)
        ctk.CTkButton(
            g_row,
            text="🎮 Cambiar juego",
            width=116,
            height=32,
            corner_radius=8,
            font=self.f_bold_11,
            fg_color=BTN_SECONDARY,
            hover_color=TWITCH_PURPLE,
            command=self._apply_stream_game_from_entry,
        ).grid(row=0, column=1)

        self.game_suggestions_frame = ctk.CTkFrame(
            g_row,
            fg_color=PANEL_BG,
            border_width=1,
            border_color=TWITCH_PURPLE,
            corner_radius=8,
        )
        self.game_suggestions_frame.grid(row=1, column=0, columnspan=2, pady=(4, 2), sticky="ew")
        self.game_suggestions_frame.grid_remove()

        # Poll
        p_row = ctk.CTkFrame(nb_card, fg_color="transparent")
        p_row.grid(row=3, column=0, padx=10, pady=3, sticky="ew")
        p_row.grid_columnconfigure(0, weight=1)
        self.mod_poll_entry = mk_entry(p_row, "Encuesta: Pregunta | Opción 1 | Opción 2")
        self.mod_poll_entry.grid(row=0, column=0, padx=(0, 6), sticky="ew")
        ctk.CTkButton(
            p_row,
            text="📊 Crear",
            width=66,
            height=32,
            corner_radius=8,
            font=self.f_bold_11,
            fg_color=BTN_SECONDARY,
            hover_color=TWITCH_PURPLE,
            command=lambda: self._send_raw_chat_cmd("!poll new", self.mod_poll_entry.get(), require_arg=True, clear_entry=self.mod_poll_entry),
        ).grid(row=0, column=1, padx=(0, 4))
        ctk.CTkButton(
            p_row,
            text="Resultados",
            width=76,
            height=32,
            corner_radius=8,
            font=self.f_reg_11,
            fg_color=ITEM_BG,
            hover_color=BTN_SECONDARY_HOVER,
            command=lambda: self._send_raw_chat_cmd("!poll results", ""),
        ).grid(row=0, column=2)

        # Custom commands
        c_row = ctk.CTkFrame(nb_card, fg_color="transparent")
        c_row.grid(row=4, column=0, padx=10, pady=(5, 4), sticky="ew")
        c_row.grid_columnconfigure(1, weight=1)
        self.mod_cmd_name = mk_entry(c_row, "!comando")
        self.mod_cmd_name.configure(width=105)
        self.mod_cmd_name.grid(row=0, column=0, padx=(0, 6))
        self.mod_cmd_resp = mk_entry(c_row, "Respuesta del comando...")
        self.mod_cmd_resp.grid(row=0, column=1, sticky="ew")

        c_btns = ctk.CTkFrame(nb_card, fg_color="transparent")
        c_btns.grid(row=5, column=0, padx=10, pady=(0, 6), sticky="ew")
        for col in range(4):
            c_btns.grid_columnconfigure(col, weight=1)

        ctk.CTkButton(
            c_btns,
            text="+ Crear cmd",
            height=26,
            corner_radius=6,
            font=self.f_bold_11,
            fg_color="#1E6B47",
            hover_color="#228B5A",
            command=lambda: self._mod_nightbot_command("add"),
        ).grid(row=0, column=0, padx=(0, 2), sticky="ew")

        ctk.CTkButton(
            c_btns,
            text="✏️ Editar cmd",
            height=26,
            corner_radius=6,
            font=self.f_reg_11,
            fg_color=BTN_SECONDARY,
            hover_color=TWITCH_PURPLE,
            command=lambda: self._mod_nightbot_command("edit"),
        ).grid(row=0, column=1, padx=2, sticky="ew")

        ctk.CTkButton(
            c_btns,
            text="🗑 Borrar cmd",
            height=26,
            corner_radius=6,
            font=self.f_reg_11,
            fg_color="#4C2026",
            hover_color=DANGER_RED,
            command=lambda: self._mod_nightbot_command("delete"),
        ).grid(row=0, column=2, padx=2, sticky="ew")

        ctk.CTkButton(
            c_btns,
            text="📋 Ver lista",
            height=26,
            corner_radius=6,
            font=self.f_reg_11,
            fg_color=ITEM_BG,
            hover_color=BTN_SECONDARY_HOVER,
            command=lambda: self._send_raw_chat_cmd("!commands", ""),
        ).grid(row=0, column=3, padx=(2, 0), sticky="ew")

        # Nightbot anti-spam filters quick toggles
        f_row = ctk.CTkFrame(nb_card, fg_color="transparent")
        f_row.grid(row=6, column=0, padx=10, pady=(2, 10), sticky="ew")
        for col in range(4):
            f_row.grid_columnconfigure(col, weight=1)

        for col, (txt, cmd_str) in enumerate(
            [
                ("🔗 Links ON", "!filters links enable"),
                ("Links OFF", "!filters links disable"),
                ("🔠 Mayús ON", "!filters caps enable"),
                ("Mayús OFF", "!filters caps disable"),
            ]
        ):
            ctk.CTkButton(
                f_row,
                text=txt,
                height=24,
                corner_radius=6,
                font=self.f_reg_11,
                fg_color=ITEM_BG,
                hover_color=BTN_SECONDARY_HOVER,
                command=lambda c=cmd_str: self._send_raw_chat_cmd(c, ""),
            ).grid(row=0, column=col, padx=(0 if col == 0 else 2, 0 if col == 3 else 2), sticky="ew")

        # ---- Card 4: Live Compact Chat Feed + Quick Reply ----
        live_card = ctk.CTkFrame(
            scroll,
            fg_color=APP_BG,
            border_width=1,
            border_color=CARD_BORDER,
            corner_radius=10,
        )
        live_card.grid(row=5, column=0, padx=6, pady=(0, 8), sticky="ew")
        live_card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            live_card,
            text="💬 Chat en vivo del canal",
            font=self.f_bold_12,
            text_color=TEXT_PRIMARY,
            anchor="w",
        ).grid(row=0, column=0, padx=10, pady=(8, 4), sticky="ew")

        self.live_chat_box = ctk.CTkTextbox(
            live_card,
            height=135,
            state="disabled",
            wrap="word",
            fg_color=PANEL_BG,
            font=self.f_reg_11,
            corner_radius=8,
        )
        self.live_chat_box.grid(row=1, column=0, padx=10, pady=(0, 6), sticky="ew")

        say_row = ctk.CTkFrame(live_card, fg_color="transparent")
        say_row.grid(row=2, column=0, padx=10, pady=(0, 10), sticky="ew")
        say_row.grid_columnconfigure(0, weight=1)

        self.mod_chat_entry = mk_entry(say_row, "Enviar mensaje o comando al chat...")
        self.mod_chat_entry.grid(row=0, column=0, padx=(0, 6), sticky="ew")
        self.mod_chat_entry.bind("<Return>", lambda _e: self._mod_send_free_chat())

        ctk.CTkButton(
            say_row,
            text="Enviar",
            width=78,
            height=32,
            corner_radius=8,
            font=self.f_bold_11,
            fg_color=TWITCH_PURPLE,
            hover_color=TWITCH_PURPLE_HOVER,
            command=self._mod_send_free_chat,
        ).grid(row=0, column=1)

    def _build_mobile_tab(self) -> None:
        scroll = ctk.CTkScrollableFrame(self.tab_mobile, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=6, pady=6)
        scroll.grid_columnconfigure(0, weight=1)

        # ---- Card 1: Public QR to Download Android APK (.apk) for the first time ----
        app_card = ctk.CTkFrame(
            scroll,
            fg_color=APP_BG,
            border_width=1,
            border_color=CARD_BORDER,
            corner_radius=10,
        )
        app_card.grid(row=0, column=0, padx=6, pady=(2, 10), sticky="ew")
        app_card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            app_card,
            text="📲 1. Descargar App Android (.apk) — solo la primera vez",
            font=self.f_bold_12,
            text_color=TWITCH_PURPLE,
            anchor="w",
        ).grid(row=0, column=0, columnspan=2, padx=12, pady=(10, 4), sticky="ew")

        qr1_wrap = ctk.CTkFrame(app_card, fg_color="#FFFFFF", corner_radius=8)
        qr1_wrap.grid(row=1, column=0, rowspan=2, padx=(12, 12), pady=(4, 12), sticky="n")
        self.qr_app_canvas = Canvas(qr1_wrap, width=180, height=180, bg="#FFFFFF", highlightthickness=0)
        self.qr_app_canvas.pack(padx=4, pady=4)
        render_qr_to_canvas(self.qr_app_canvas, ANDROID_APK_DOWNLOAD_URL, size=180)

        ctk.CTkLabel(
            app_card,
            text=(
                "Escanea este QR con tu Android para abrir el último Release en GitHub y tocar 'MusicaParaNightbot.apk' (en Assets).\n\n"
                "• Se actualiza remotamente desde GitHub dentro de la app: solo la descargas una vez.\n"
                "• Funciona con tu PC apagada (2do plano para Auto-DJ, cada 2 canciones, stream en vivo, Nightbot y Moderador)."
            ),
            font=self.f_reg_11,
            text_color=TEXT_PRIMARY,
            justify="left",
            anchor="w",
            wraplength=310,
        ).grid(row=1, column=1, padx=(0, 12), pady=(4, 6), sticky="nw")

        app_btns = ctk.CTkFrame(app_card, fg_color="transparent")
        app_btns.grid(row=2, column=1, padx=(0, 12), pady=(0, 12), sticky="sw")
        ctk.CTkButton(
            app_btns,
            text="📋 Copiar link .apk",
            height=28,
            corner_radius=7,
            font=self.f_bold_11,
            fg_color=BTN_SECONDARY,
            hover_color=TWITCH_PURPLE,
            command=lambda: self._copy_text_with_toast(ANDROID_APK_DOWNLOAD_URL, "Enlace APK copiado"),
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            app_btns,
            text="⬇ Abrir",
            height=28,
            width=76,
            corner_radius=7,
            font=self.f_reg_11,
            fg_color=ITEM_BG,
            hover_color=BTN_SECONDARY_HOVER,
            command=lambda: webbrowser.open(ANDROID_APK_DOWNLOAD_URL),
        ).pack(side="left")

        # ---- Card 2: Private QR to Transfer ALL PC Configuration & Tokens ----
        cred_card = ctk.CTkFrame(
            scroll,
            fg_color="#1D1418",
            border_width=1,
            border_color="#5C2230",
            corner_radius=10,
        )
        cred_card.grid(row=1, column=0, padx=6, pady=(0, 10), sticky="ew")
        cred_card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            cred_card,
            text="🔑 2. Cargar TODA tu configuración de esta PC al celular (QR PRIVADO)",
            font=self.f_bold_12,
            text_color="#FCA5A5",
            anchor="w",
        ).grid(row=0, column=0, columnspan=2, padx=12, pady=(10, 4), sticky="ew")

        self.qr_creds_wrap = ctk.CTkFrame(cred_card, fg_color="#12121A", corner_radius=8, width=188, height=188)
        self.qr_creds_wrap.grid(row=1, column=0, rowspan=2, padx=(12, 12), pady=(4, 12), sticky="n")
        self.qr_creds_wrap.grid_propagate(False)
        self.qr_creds_hidden_lbl = ctk.CTkLabel(
            self.qr_creds_wrap,
            text="🔒 Oculto por\nseguridad\n\n(No mostrar\nen stream)",
            font=self.f_bold_11,
            text_color=TEXT_MUTED,
            justify="center",
        )
        self.qr_creds_hidden_lbl.place(relx=0.5, rely=0.5, anchor="center")
        self.qr_creds_canvas = Canvas(self.qr_creds_wrap, width=180, height=180, bg="#FFFFFF", highlightthickness=0)

        ctk.CTkLabel(
            cred_card,
            text=(
                "⚠️ Contiene tu token OAuth de Twitch, canal, usuario, Auto-DJ, cada 2 canciones y tiempos. Nunca lo muestres en stream.\n\n"
                "1. Abre la app en tu Android → ⚙️ Config → toca '📷 Escanear QR de mi computadora' (o escanéalo con tu cámara).\n"
                "2. Todo se importa en 1 segundo sin escribir nada y queda guardado solo en tu celular.\n"
                "Se oculta automáticamente a los 60s."
            ),
            font=self.f_reg_11,
            text_color=TEXT_PRIMARY,
            justify="left",
            anchor="w",
            wraplength=310,
        ).grid(row=1, column=1, padx=(0, 12), pady=(4, 6), sticky="nw")

        self.toggle_creds_qr_btn = ctk.CTkButton(
            cred_card,
            text="👁️ Mostrar QR de configuración",
            height=32,
            corner_radius=7,
            font=self.f_bold_11,
            fg_color="#991B1B",
            hover_color="#B91C1C",
            command=self._toggle_creds_qr,
        )
        self.toggle_creds_qr_btn.grid(row=2, column=1, padx=(0, 12), pady=(0, 12), sticky="sw")

    def _build_config_tab(self) -> None:
        scroll = ctk.CTkScrollableFrame(self.tab_config, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=6, pady=6)
        scroll.grid_columnconfigure(0, weight=1)

        def mk_entry(parent: ctk.CTkBaseClass, placeholder: str, show: str = "") -> ctk.CTkEntry:
            return ctk.CTkEntry(
                parent,
                placeholder_text=placeholder,
                show=show,
                height=34,
                corner_radius=8,
                fg_color=PANEL_BG,
                border_color=CARD_BORDER,
                font=self.f_reg_12,
            )

        # ---- CARD 0: Dynamic Mode Selector ("¿Eres el dueño del stream?") ----
        mode_card = ctk.CTkFrame(
            scroll,
            fg_color=APP_BG,
            border_width=1,
            border_color=TWITCH_PURPLE,
            corner_radius=10,
        )
        mode_card.grid(row=0, column=0, padx=8, pady=(4, 8), sticky="ew")
        mode_card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            mode_card,
            text="¿Cómo vas a usar la app?  (¿Eres el dueño del stream?)",
            font=self.f_bold_13,
            text_color=TEXT_PRIMARY,
            anchor="w",
        ).grid(row=0, column=0, padx=12, pady=(10, 6), sticky="ew")

        self._mode_viewer_label = "💬 Soy espectador (chat)"
        self._mode_owner_label = "👑 Dueño del stream (sin chat)"
        self.mode_selector = ctk.CTkSegmentedButton(
            mode_card,
            values=[self._mode_viewer_label, self._mode_owner_label],
            selected_color=TWITCH_PURPLE,
            selected_hover_color=TWITCH_PURPLE_HOVER,
            unselected_color=PANEL_BG,
            unselected_hover_color=ITEM_BG,
            font=self.f_bold_12,
            height=34,
            command=self._on_mode_changed,
        )
        self.mode_selector.grid(row=1, column=0, padx=12, pady=(0, 6), sticky="ew")

        self.mode_desc_lbl = ctk.CTkLabel(
            mode_card,
            text="",
            font=self.f_reg_11,
            text_color=TEXT_MUTED,
            anchor="w",
            wraplength=520,
            justify="left",
        )
        self.mode_desc_lbl.grid(row=2, column=0, padx=12, pady=(0, 10), sticky="ew")

        # ---- STEP 1: Twitch Channel (common to both modes) ----
        ch_card = ctk.CTkFrame(
            scroll,
            fg_color=APP_BG,
            border_width=1,
            border_color=CARD_BORDER,
            corner_radius=10,
        )
        ch_card.grid(row=1, column=0, padx=8, pady=(0, 8), sticky="ew")
        ch_card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            ch_card,
            text="Paso 1 • Canal de Twitch",
            font=self.f_bold_12,
            text_color=TWITCH_PURPLE,
            anchor="w",
        ).grid(row=0, column=0, columnspan=2, padx=12, pady=(8, 4), sticky="ew")

        ctk.CTkLabel(ch_card, text="Nombre del canal:", font=self.f_reg_12, anchor="w").grid(
            row=1, column=0, padx=(12, 10), pady=(0, 10), sticky="w"
        )
        self.cfg_channel = mk_entry(ch_card, "ej: prynz77mx  (sin # ni enlaces)")
        self.cfg_channel.grid(row=1, column=1, padx=(0, 12), pady=(0, 10), sticky="ew")

        # ---- STEP 2A: Viewer Mode Card (Twitch Chat) ----
        self.viewer_card = ctk.CTkFrame(
            scroll,
            fg_color=APP_BG,
            border_width=1,
            border_color=CARD_BORDER,
            corner_radius=10,
        )
        self.viewer_card.grid(row=2, column=0, padx=8, pady=(0, 8), sticky="ew")
        self.viewer_card.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            self.viewer_card,
            text="Paso 2 • Tu cuenta de Twitch (para mandar !songs request en el chat)",
            font=self.f_bold_12,
            text_color=TWITCH_PURPLE,
            anchor="w",
        ).grid(row=0, column=0, columnspan=2, padx=12, pady=(8, 6), sticky="ew")

        ctk.CTkLabel(self.viewer_card, text="Tu usuario de Twitch:", font=self.f_reg_12, anchor="w").grid(
            row=1, column=0, padx=(12, 10), pady=5, sticky="w"
        )
        self.cfg_username = mk_entry(self.viewer_card, "ej: tu_usuario")
        self.cfg_username.grid(row=1, column=1, padx=(0, 12), pady=5, sticky="ew")

        ctk.CTkLabel(self.viewer_card, text="Token de chat:", font=self.f_reg_12, anchor="w").grid(
            row=2, column=0, padx=(12, 10), pady=5, sticky="w"
        )
        token_box = ctk.CTkFrame(self.viewer_card, fg_color="transparent")
        token_box.grid(row=2, column=1, padx=(0, 12), pady=5, sticky="ew")
        token_box.grid_columnconfigure(0, weight=1)

        self.cfg_token = mk_entry(token_box, "oauth:xxxxxxxx...", show="*")
        self.cfg_token.grid(row=0, column=0, padx=(0, 6), sticky="ew")

        self._token_visible = False
        self.toggle_token_btn = ctk.CTkButton(
            token_box,
            text="Ver",
            width=48,
            height=34,
            corner_radius=8,
            font=self.f_reg_11,
            fg_color=BTN_SECONDARY,
            hover_color=BTN_SECONDARY_HOVER,
            command=self._toggle_token_visibility,
        )
        self.toggle_token_btn.grid(row=0, column=1, padx=(0, 6))

        ctk.CTkButton(
            token_box,
            text="🔑 Conseguir token",
            width=128,
            height=34,
            corner_radius=8,
            font=self.f_bold_11,
            fg_color=TWITCH_PURPLE,
            hover_color=TWITCH_PURPLE_HOVER,
            command=self._show_token_help,
        ).grid(row=0, column=2)

        ctk.CTkLabel(self.viewer_card, text="Comando del bot:", font=self.f_reg_12, anchor="w").grid(
            row=3, column=0, padx=(12, 10), pady=(5, 10), sticky="w"
        )
        self.cfg_command = mk_entry(self.viewer_card, "!songs request")
        self.cfg_command.grid(row=3, column=1, padx=(0, 12), pady=(5, 10), sticky="ew")

        # ---- STEP 2B: Owner Mode Card (Direct Nightbot OAuth2 - Silent!) ----
        self.owner_card = ctk.CTkFrame(
            scroll,
            fg_color=APP_BG,
            border_width=1,
            border_color=SUCCESS_GREEN,
            corner_radius=10,
        )
        self.owner_card.grid(row=3, column=0, padx=8, pady=(0, 8), sticky="ew")
        self.owner_card.grid_columnconfigure(1, weight=1)

        owner_top = ctk.CTkFrame(self.owner_card, fg_color="transparent")
        owner_top.grid(row=0, column=0, columnspan=2, padx=12, pady=(8, 4), sticky="ew")
        owner_top.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            owner_top,
            text="Paso 2 • Conecta directo con Nightbot (sin mandar mensajes al chat)",
            font=self.f_bold_12,
            text_color=SUCCESS_GREEN,
            anchor="w",
        ).grid(row=0, column=0, sticky="w")

        self.nb_logout_btn = ctk.CTkButton(
            owner_top,
            text="Cerrar sesión",
            width=96,
            height=24,
            corner_radius=6,
            font=self.f_reg_11,
            fg_color="#4C2026",
            hover_color=DANGER_RED,
            command=self._nightbot_logout,
        )

        self.nb_auth_status_lbl = ctk.CTkLabel(
            self.owner_card,
            text="⚪ Aún no has iniciado sesión en Nightbot",
            font=self.f_bold_11,
            text_color=TEXT_MUTED,
            fg_color=PANEL_BG,
            corner_radius=7,
            padx=10,
            pady=5,
            anchor="w",
        )
        self.nb_auth_status_lbl.grid(row=1, column=0, columnspan=2, padx=12, pady=(2, 8), sticky="ew")

        # Super-simple 3-step guide box
        guide = ctk.CTkFrame(self.owner_card, fg_color=PANEL_BG, corner_radius=8)
        guide.grid(row=2, column=0, columnspan=2, padx=12, pady=(0, 8), sticky="ew")
        guide.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            guide,
            text=(
                "Solo se hace 1 vez (toma 30 segundos):\n"
                "1) Pulsa '🌐 Abrir Nightbot' y dale a '+ New Application' (ponle cualquier nombre).\n"
                "2) En el campo 'Redirect URIs' pega este enlace exacto y guarda:"
            ),
            font=self.f_reg_11,
            text_color=TEXT_PRIMARY,
            anchor="w",
            justify="left",
            wraplength=500,
        ).grid(row=0, column=0, columnspan=2, padx=10, pady=(8, 4), sticky="ew")

        redir_row = ctk.CTkFrame(guide, fg_color="transparent")
        redir_row.grid(row=1, column=0, columnspan=2, padx=10, pady=(0, 6), sticky="ew")
        redir_row.grid_columnconfigure(0, weight=1)

        redir_entry = ctk.CTkEntry(
            redir_row,
            height=28,
            fg_color=APP_BG,
            border_color=CARD_BORDER,
            font=self.f_bold_11,
        )
        redir_entry.insert(0, NIGHTBOT_REDIRECT_URI)
        redir_entry.configure(state="readonly")
        redir_entry.grid(row=0, column=0, padx=(0, 6), sticky="ew")

        self.copy_redir_btn = ctk.CTkButton(
            redir_row,
            text="📋 Copiar enlace",
            width=112,
            height=28,
            corner_radius=7,
            font=self.f_bold_11,
            fg_color=BTN_SECONDARY,
            hover_color=TWITCH_PURPLE,
            command=self._copy_redirect_uri,
        )
        self.copy_redir_btn.grid(row=0, column=1, padx=(0, 6))

        ctk.CTkButton(
            redir_row,
            text="🌐 Abrir Nightbot",
            width=118,
            height=28,
            corner_radius=7,
            font=self.f_bold_11,
            fg_color=TWITCH_PURPLE,
            hover_color=TWITCH_PURPLE_HOVER,
            command=lambda: webbrowser.open("https://nightbot.tv/account/applications"),
        ).grid(row=0, column=2)

        ctk.CTkLabel(
            guide,
            text="3) Copia el Client ID y Client Secret que te da Nightbot, pégalos abajo y pulsa 'Iniciar sesión':",
            font=self.f_reg_11,
            text_color=TEXT_MUTED,
            anchor="w",
            wraplength=500,
            justify="left",
        ).grid(row=2, column=0, columnspan=2, padx=10, pady=(0, 8), sticky="ew")

        ctk.CTkLabel(self.owner_card, text="Client ID:", font=self.f_reg_12, anchor="w").grid(
            row=3, column=0, padx=(12, 10), pady=4, sticky="w"
        )
        self.cfg_nb_client_id = mk_entry(self.owner_card, "Pega aquí tu Client ID de Nightbot")
        self.cfg_nb_client_id.grid(row=3, column=1, padx=(0, 12), pady=4, sticky="ew")

        ctk.CTkLabel(self.owner_card, text="Client Secret:", font=self.f_reg_12, anchor="w").grid(
            row=4, column=0, padx=(12, 10), pady=4, sticky="w"
        )
        secret_row = ctk.CTkFrame(self.owner_card, fg_color="transparent")
        secret_row.grid(row=4, column=1, padx=(0, 12), pady=4, sticky="ew")
        secret_row.grid_columnconfigure(0, weight=1)

        self.cfg_nb_client_secret = mk_entry(secret_row, "Pega aquí tu Client Secret de Nightbot", show="*")
        self.cfg_nb_client_secret.grid(row=0, column=0, padx=(0, 6), sticky="ew")

        self._nb_secret_visible = False
        self.toggle_nb_secret_btn = ctk.CTkButton(
            secret_row,
            text="Ver",
            width=48,
            height=34,
            corner_radius=8,
            font=self.f_reg_11,
            fg_color=BTN_SECONDARY,
            hover_color=BTN_SECONDARY_HOVER,
            command=self._toggle_nb_secret_visibility,
        )
        self.toggle_nb_secret_btn.grid(row=0, column=1)

        self.nb_login_btn = ctk.CTkButton(
            self.owner_card,
            text="🚀 Iniciar sesión con Nightbot (en el navegador)",
            height=38,
            corner_radius=9,
            font=self.f_bold_13,
            fg_color="#1E6B47",
            hover_color="#228B5A",
            command=self._start_nightbot_oauth,
        )
        self.nb_login_btn.grid(row=5, column=0, columnspan=2, padx=12, pady=(8, 12), sticky="ew")

        # ---- STEP 3: Timings & Smart Options ----
        timing_card = ctk.CTkFrame(
            scroll,
            fg_color=APP_BG,
            border_width=1,
            border_color=CARD_BORDER,
            corner_radius=10,
        )
        timing_card.grid(row=4, column=0, padx=8, pady=(0, 8), sticky="ew")
        for col in range(3):
            timing_card.grid_columnconfigure(col, weight=1)

        ctk.CTkLabel(
            timing_card,
            text="Paso 3 • Tiempos y preferencias",
            font=self.f_bold_12,
            text_color=TWITCH_PURPLE,
            anchor="w",
        ).grid(row=0, column=0, columnspan=3, padx=12, pady=(8, 4), sticky="ew")

        ctk.CTkLabel(timing_card, text="Intervalo (seg):", font=self.f_reg_11, text_color=TEXT_MUTED).grid(
            row=1, column=0, padx=12, sticky="w"
        )
        ctk.CTkLabel(timing_card, text="Reintento cola llena (seg):", font=self.f_reg_11, text_color=TEXT_MUTED).grid(
            row=1, column=1, padx=8, sticky="w"
        )
        ctk.CTkLabel(timing_card, text="Duración máx. (min):", font=self.f_reg_11, text_color=TEXT_MUTED).grid(
            row=1, column=2, padx=12, sticky="w"
        )

        self.cfg_interval = mk_entry(timing_card, "180")
        self.cfg_interval.grid(row=2, column=0, padx=(12, 6), pady=(2, 10), sticky="ew")

        self.cfg_retry = mk_entry(timing_card, "45")
        self.cfg_retry.grid(row=2, column=1, padx=6, pady=(2, 10), sticky="ew")

        self.cfg_max_dur = mk_entry(timing_card, "8")
        self.cfg_max_dur.grid(row=2, column=2, padx=(6, 12), pady=(2, 10), sticky="ew")

        # Smart switches card
        opts_card = ctk.CTkFrame(
            scroll,
            fg_color=APP_BG,
            border_width=1,
            border_color=CARD_BORDER,
            corner_radius=10,
        )
        opts_card.grid(row=5, column=0, padx=8, pady=(0, 8), sticky="ew")

        self.cfg_auto_dj = ctk.CTkSwitch(
            opts_card,
            text="🤖 Auto-DJ siempre activo: si el stream llega a 0 en espera, agrega 1 canción aunque el automático esté detenido",
            font=self.f_reg_12,
            progress_color=TWITCH_PURPLE,
        )
        self.cfg_auto_dj.pack(anchor="w", padx=12, pady=(10, 6))

        self.cfg_auto_reco = ctk.CTkSwitch(
            opts_card,
            text="✨ Enviar 1 recomendación automáticamente cada 2 canciones del stream",
            font=self.f_reg_12,
            progress_color=SUCCESS_GREEN,
        )
        self.cfg_auto_reco.pack(anchor="w", padx=12, pady=6)

        self.cfg_sync_nightbot = ctk.CTkSwitch(
            opts_card,
            text="📻 Ver y sincronizar la cola de Nightbot del stream (Auto-DJ solo actúa si llega a 0)",
            font=self.f_reg_12,
            progress_color=TWITCH_PURPLE,
        )
        self.cfg_sync_nightbot.pack(anchor="w", padx=12, pady=6)

        self.cfg_avoid_live = ctk.CTkSwitch(
            opts_card,
            text="🎧 Evitar conciertos / versiones en vivo (prioriza grabaciones de estudio sin tiempos muertos)",
            font=self.f_reg_12,
            progress_color=TWITCH_PURPLE,
        )
        self.cfg_avoid_live.pack(anchor="w", padx=12, pady=6)

        self.cfg_auto_connect = ctk.CTkSwitch(
            opts_card,
            text="⚡ Conectar automáticamente a Twitch al abrir la aplicación",
            font=self.f_reg_12,
            progress_color=TWITCH_PURPLE,
        )
        self.cfg_auto_connect.pack(anchor="w", padx=12, pady=6)

        self.cfg_auto_start = ctk.CTkSwitch(
            opts_card,
            text="▶ Iniciar modo automático / Auto-DJ automáticamente al abrir o conectar",
            font=self.f_reg_12,
            progress_color=TWITCH_PURPLE,
        )
        self.cfg_auto_start.pack(anchor="w", padx=12, pady=6)

        self.cfg_mod_mode = ctk.CTkSwitch(
            opts_card,
            text="🛡️ Modo Moderador (Play, Pausa, Saltar, Volumen, Guardar, Subir #1 y Borrar de Nightbot)",
            font=self.f_reg_12,
            progress_color=SUCCESS_GREEN,
        )
        self.cfg_mod_mode.pack(anchor="w", padx=12, pady=6)

        self.cfg_dry_run = ctk.CTkSwitch(
            opts_card,
            text="🧪 Modo simulación (probar tiempos y cola sin enviar canciones reales)",
            font=self.f_reg_12,
            progress_color=TWITCH_PURPLE,
        )
        self.cfg_dry_run.pack(anchor="w", padx=12, pady=(6, 10))

        btn_bar = ctk.CTkFrame(scroll, fg_color="transparent")
        btn_bar.grid(row=6, column=0, padx=8, pady=(4, 12), sticky="ew")
        btn_bar.grid_columnconfigure(0, weight=2)
        btn_bar.grid_columnconfigure(1, weight=1)

        ctk.CTkButton(
            btn_bar,
            text="💾 Guardar configuración",
            height=40,
            corner_radius=9,
            font=self.f_bold_13,
            fg_color=TWITCH_PURPLE,
            hover_color=TWITCH_PURPLE_HOVER,
            command=self._save_config_from_form,
        ).grid(row=0, column=0, padx=(0, 8), sticky="ew")

        self.check_update_btn = ctk.CTkButton(
            btn_bar,
            text=f"🔄 Buscar actualizaciones (v{APP_VERSION})",
            height=40,
            corner_radius=9,
            font=self.f_bold_11,
            fg_color=BTN_SECONDARY,
            hover_color=BTN_SECONDARY_HOVER,
            command=lambda: self._check_updates_async(manual=True),
        )
        self.check_update_btn.grid(row=0, column=1, sticky="ew")

    def _build_preview_bar(self, parent: ctk.CTkFrame) -> None:
        self.preview_bar = ctk.CTkFrame(
            parent,
            fg_color=NOW_PLAYING_BG,
            border_width=1,
            border_color=TWITCH_PURPLE,
            corner_radius=12,
        )
        self.preview_bar.grid(row=1, column=0, pady=(8, 0), sticky="ew")
        self.preview_bar.grid_columnconfigure(1, weight=1)

        # Row 0: Play/Pause + Title + Jump to Chorus + Add to Queue + Close
        self.prev_play_btn = ctk.CTkButton(
            self.preview_bar,
            text="⏸",
            width=34,
            height=32,
            corner_radius=8,
            font=self.f_bold_13,
            fg_color=TWITCH_PURPLE,
            hover_color=TWITCH_PURPLE_HOVER,
            command=self.preview.toggle_play_pause,
        )
        self.prev_play_btn.grid(row=0, column=0, padx=(10, 8), pady=(8, 4))

        self.prev_title_lbl = ctk.CTkLabel(
            self.preview_bar,
            text="🎧 Vista previa",
            font=self.f_bold_12,
            text_color=TEXT_PRIMARY,
            anchor="w",
        )
        self.prev_title_lbl.grid(row=0, column=1, padx=2, pady=(8, 4), sticky="ew")

        self.prev_chorus_btn = ctk.CTkButton(
            self.preview_bar,
            text="⏩ Coro",
            width=68,
            height=28,
            corner_radius=7,
            font=self.f_bold_11,
            fg_color=BTN_SECONDARY,
            hover_color=TWITCH_PURPLE,
            command=self._preview_jump_chorus,
        )
        self.prev_chorus_btn.grid(row=0, column=2, padx=3, pady=(8, 4))

        self.prev_add_btn = ctk.CTkButton(
            self.preview_bar,
            text="+ Cola",
            width=66,
            height=28,
            corner_radius=7,
            font=self.f_bold_11,
            fg_color="#1E6B47",
            hover_color="#228B5A",
            command=self._preview_add_current_to_queue,
        )
        self.prev_add_btn.grid(row=0, column=3, padx=3, pady=(8, 4))

        ctk.CTkButton(
            self.preview_bar,
            text="✕",
            width=28,
            height=28,
            corner_radius=7,
            font=self.f_bold_11,
            fg_color="transparent",
            hover_color=DANGER_RED,
            command=self.preview.stop,
        ).grid(row=0, column=4, padx=(2, 10), pady=(8, 4))

        # Row 1: Time + Seek slider + Volume
        ctrl_row = ctk.CTkFrame(self.preview_bar, fg_color="transparent")
        ctrl_row.grid(row=1, column=0, columnspan=5, padx=10, pady=(0, 8), sticky="ew")
        ctrl_row.grid_columnconfigure(1, weight=1)

        self.prev_time_lbl = ctk.CTkLabel(
            ctrl_row,
            text="0:00 / 0:00",
            width=74,
            font=self.f_reg_11,
            text_color=TEXT_MUTED,
            anchor="w",
        )
        self.prev_time_lbl.grid(row=0, column=0, padx=(2, 6))

        self.prev_seek_slider = ctk.CTkSlider(
            ctrl_row,
            from_=0,
            to=100,
            height=14,
            progress_color=TWITCH_PURPLE,
            button_color="#FFFFFF",
            button_hover_color=TWITCH_PURPLE,
            command=self._on_preview_slider_move,
        )
        self.prev_seek_slider.set(0)
        self.prev_seek_slider.grid(row=0, column=1, padx=(0, 10), sticky="ew")

        ctk.CTkLabel(ctrl_row, text="🔊", font=self.f_reg_11).grid(row=0, column=2, padx=(0, 3))

        self.prev_vol_slider = ctk.CTkSlider(
            ctrl_row,
            from_=0,
            to=100,
            width=82,
            height=14,
            progress_color=SUCCESS_GREEN,
            command=lambda v: self.preview.set_volume(float(v) / 100.0),
        )
        self.prev_vol_slider.set(55)
        self.prev_vol_slider.grid(row=0, column=3)

        # Hidden until user previews a song
        self.preview_bar.grid_remove()

    def _start_preview(self, song: SongItem) -> None:
        # Clicking ▶ on the currently playing song toggles pause/play
        if self.preview.current_song and self.preview.current_song.video_id == song.video_id:
            self.preview.toggle_play_pause()
            return
        self._preview_duration = float(song.duration or 0)
        self.preview_bar.grid()
        self.preview.preview_song(song)

    def _on_preview_state(self, state: str, song: SongItem | None, detail: str) -> None:
        if state == "closed":
            self.preview_bar.grid_remove()
            return

        title = song.title if song else "Vista previa"
        short = title if len(title) <= 44 else title[:41] + "..."

        if state == "loading":
            self.preview_bar.grid()
            self.prev_title_lbl.configure(text=f"⏳ Cargando audio: {short}", text_color=WARN_AMBER)
            self.prev_play_btn.configure(text="…", state="disabled")
            self.prev_time_lbl.configure(text="0:00 / --:--")
            self.prev_seek_slider.set(0)
        elif state == "playing":
            self.prev_title_lbl.configure(text=f"🎧 {short}", text_color=TEXT_PRIMARY)
            self.prev_play_btn.configure(text="⏸", state="normal")
        elif state == "paused":
            self.prev_title_lbl.configure(text=f"⏸ {short}", text_color=TEXT_MUTED)
            self.prev_play_btn.configure(text="▶", state="normal")
        elif state == "stopped":
            self.prev_title_lbl.configure(text=f"✓ {short}", text_color=TEXT_MUTED)
            self.prev_play_btn.configure(text="▶", state="normal")
            self.prev_seek_slider.set(0)
        elif state == "error":
            self.prev_title_lbl.configure(text=f"⚠️ No se pudo reproducir: {short}", text_color=DANGER_RED)
            self.prev_play_btn.configure(text="▶", state="normal")
            self.log(f"⚠️ Error en vista previa de audio: {detail}")

    def _on_preview_progress(self, pos: float, dur: float) -> None:
        if dur > 0:
            self._preview_duration = dur
        if self._preview_seeking:
            return
        total = self._preview_duration
        pm, ps = divmod(int(pos), 60)
        dm, ds = divmod(int(total), 60)
        self.prev_time_lbl.configure(text=f"{pm}:{ps:02d} / {dm}:{ds:02d}")
        if total > 0:
            self.prev_seek_slider.set(min(100.0, (pos / total) * 100.0))

    def _on_preview_slider_move(self, value: float) -> None:
        if self._preview_duration <= 0:
            return
        target_sec = (float(value) / 100.0) * self._preview_duration
        self.preview.seek(target_sec)
        pm, ps = divmod(int(target_sec), 60)
        dm, ds = divmod(int(self._preview_duration), 60)
        self.prev_time_lbl.configure(text=f"{pm}:{ps:02d} / {dm}:{ds:02d}")

    def _preview_jump_chorus(self) -> None:
        if self._preview_duration > 15:
            target = self._preview_duration * 0.32
            self.preview.seek(target)
            self.prev_seek_slider.set(32.0)

    def _preview_add_current_to_queue(self) -> None:
        if self.preview.current_song is not None:
            self._add_to_queue(self.preview.current_song)

    def _build_queue_panel(self, parent: ctk.CTkFrame) -> None:
        container = ctk.CTkFrame(
            parent,
            fg_color=PANEL_BG,
            border_width=1,
            border_color=CARD_BORDER,
            corner_radius=12,
        )
        container.grid(row=0, column=0, sticky="nsew", pady=(0, 8))
        container.grid_columnconfigure(0, weight=1)
        container.grid_rowconfigure(2, weight=1)

        # Row 0: Unified title + Nightbot refresh/web icon buttons
        top = ctk.CTkFrame(container, fg_color="transparent")
        top.grid(row=0, column=0, padx=12, pady=(10, 2), sticky="ew")
        top.grid_columnconfigure(0, weight=1)

        self.queue_title_lbl = ctk.CTkLabel(
            top,
            text="📋 Cola de reproducción",
            font=self.f_h2,
            text_color=TEXT_PRIMARY,
            anchor="w",
        )
        self.queue_title_lbl.grid(row=0, column=0, sticky="w")

        ctk.CTkButton(
            top,
            text="🔄",
            width=30,
            height=26,
            corner_radius=7,
            font=self.f_reg_12,
            fg_color=BTN_SECONDARY,
            hover_color=TWITCH_PURPLE,
            command=lambda: self._refresh_nightbot_async(force=True, announce=True),
        ).grid(row=0, column=1, padx=2)

        ctk.CTkButton(
            top,
            text="🌐",
            width=30,
            height=26,
            corner_radius=7,
            font=self.f_reg_12,
            fg_color=BTN_SECONDARY,
            hover_color=TWITCH_PURPLE,
            command=self._open_nightbot_web,
        ).grid(row=0, column=2, padx=(2, 0))

        # Row 1: Nightbot sync status + local queue action buttons
        sub = ctk.CTkFrame(container, fg_color="transparent")
        sub.grid(row=1, column=0, padx=12, pady=(0, 6), sticky="ew")
        sub.grid_columnconfigure(0, weight=1)

        self.stream_status_lbl = ctk.CTkLabel(
            sub,
            text="Nightbot: esperando canal...",
            font=self.f_reg_11,
            text_color=TEXT_MUTED,
            anchor="w",
        )
        self.stream_status_lbl.grid(row=0, column=0, sticky="w")

        ctk.CTkButton(
            sub,
            text=".txt",
            width=42,
            height=24,
            corner_radius=6,
            font=self.f_reg_11,
            fg_color=BTN_SECONDARY,
            hover_color=BTN_SECONDARY_HOVER,
            command=self._import_txt,
        ).grid(row=0, column=1, padx=2)

        ctk.CTkButton(
            sub,
            text="Mezclar",
            width=58,
            height=24,
            corner_radius=6,
            font=self.f_reg_11,
            fg_color=BTN_SECONDARY,
            hover_color=BTN_SECONDARY_HOVER,
            command=self._shuffle_queue,
        ).grid(row=0, column=2, padx=2)

        ctk.CTkButton(
            sub,
            text="Limpiar",
            width=56,
            height=24,
            corner_radius=6,
            font=self.f_reg_11,
            fg_color="#4C2026",
            hover_color=DANGER_RED,
            command=self._clear_queue,
        ).grid(row=0, column=3, padx=(2, 0))

        self.queue_scroll = ctk.CTkScrollableFrame(
            container,
            fg_color=APP_BG,
            corner_radius=9,
        )
        self.queue_scroll.grid(row=2, column=0, padx=10, pady=(0, 10), sticky="nsew")
        self.queue_scroll.grid_columnconfigure(0, weight=1)

    def _build_mod_panel(self, parent: ctk.CTkFrame) -> None:
        self._mod_collapsed = False
        self.mod_card = ctk.CTkFrame(
            parent,
            fg_color=PANEL_BG,
            border_width=1,
            border_color="#1F4D36",
            corner_radius=12,
        )
        self.mod_card.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        self.mod_card.grid_columnconfigure(0, weight=1)

        # Header row with collapse toggle
        hdr = ctk.CTkFrame(self.mod_card, fg_color="transparent")
        hdr.grid(row=0, column=0, padx=10, pady=(7, 4), sticky="ew")
        hdr.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            hdr,
            text="🛡️ Controles de Moderador (Nightbot)",
            font=self.f_bold_11,
            text_color=SUCCESS_GREEN,
            anchor="w",
        ).grid(row=0, column=0, sticky="w")

        self.mod_vol_badge = ctk.CTkLabel(
            hdr,
            text="🔊 --%",
            font=self.f_bold_11,
            fg_color=ITEM_BG,
            text_color=TEXT_MUTED,
            corner_radius=6,
            padx=7,
            pady=1,
        )
        self.mod_vol_badge.grid(row=0, column=1, padx=(4, 6), sticky="e")

        self.mod_collapse_btn = ctk.CTkButton(
            hdr,
            text="▼ Ocultar",
            width=74,
            height=22,
            corner_radius=6,
            font=self.f_tiny,
            fg_color=BTN_SECONDARY,
            hover_color=BTN_SECONDARY_HOVER,
            command=self._toggle_mod_card_collapse,
        )
        self.mod_collapse_btn.grid(row=0, column=2, sticky="e")

        self.mod_body = ctk.CTkFrame(self.mod_card, fg_color="transparent")
        self.mod_body.grid(row=1, column=0, padx=10, pady=(0, 8), sticky="ew")
        self.mod_body.grid_columnconfigure(0, weight=1)

        # Row 0: Playback actions (Play, Pause, Skip, Save to Playlist)
        pb_row = ctk.CTkFrame(self.mod_body, fg_color="transparent")
        pb_row.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        for c in range(4):
            pb_row.grid_columnconfigure(c, weight=1)

        ctk.CTkButton(
            pb_row,
            text="▶ Play",
            height=28,
            corner_radius=7,
            font=self.f_bold_11,
            fg_color="#1E6B47",
            hover_color="#228B5A",
            command=lambda: self._send_mod_command("play", label="Reanudar reproductor"),
        ).grid(row=0, column=0, padx=(0, 3), sticky="ew")

        ctk.CTkButton(
            pb_row,
            text="⏸ Pausa",
            height=28,
            corner_radius=7,
            font=self.f_bold_11,
            fg_color=BTN_SECONDARY,
            hover_color=BTN_SECONDARY_HOVER,
            command=lambda: self._send_mod_command("pause", label="Pausar reproductor"),
        ).grid(row=0, column=1, padx=3, sticky="ew")

        ctk.CTkButton(
            pb_row,
            text="⏭ Saltar",
            height=28,
            corner_radius=7,
            font=self.f_bold_11,
            fg_color="#8A4B08",
            hover_color="#B45309",
            command=lambda: self._send_mod_command("skip", label="Saltar canción actual"),
        ).grid(row=0, column=2, padx=3, sticky="ew")

        ctk.CTkButton(
            pb_row,
            text="💾 Guardar",
            height=28,
            corner_radius=7,
            font=self.f_bold_11,
            fg_color=TWITCH_PURPLE,
            hover_color=TWITCH_PURPLE_HOVER,
            command=lambda: self._send_mod_command("save", label="Guardar canción en playlist"),
        ).grid(row=0, column=3, padx=(3, 0), sticky="ew")

        # Row 1: Nightbot Volume control (!songs volume 0-100)
        vol_row = ctk.CTkFrame(self.mod_body, fg_color=APP_BG, corner_radius=7)
        vol_row.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        vol_row.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(vol_row, text="🔊 Vol:", font=self.f_reg_11, text_color=TEXT_MUTED).grid(
            row=0, column=0, padx=(8, 4), pady=5
        )

        self.mod_vol_slider = ctk.CTkSlider(
            vol_row,
            from_=0,
            to=100,
            number_of_steps=20,
            height=14,
            progress_color=SUCCESS_GREEN,
            command=lambda v: self.mod_vol_lbl.configure(text=f"{int(round(float(v)))}%"),
        )
        self.mod_vol_slider.set(50)
        self.mod_vol_slider.grid(row=0, column=1, padx=4, pady=5, sticky="ew")

        self.mod_vol_lbl = ctk.CTkLabel(vol_row, text="50%", width=34, font=self.f_bold_11, text_color=TEXT_PRIMARY)
        self.mod_vol_lbl.grid(row=0, column=2, padx=2, pady=5)

        ctk.CTkButton(
            vol_row,
            text="Aplicar",
            width=58,
            height=24,
            corner_radius=6,
            font=self.f_bold_11,
            fg_color=BTN_SECONDARY,
            hover_color=TWITCH_PURPLE,
            command=self._apply_mod_volume_from_slider,
        ).grid(row=0, column=3, padx=(4, 3), pady=4)

        ctk.CTkButton(
            vol_row,
            text="🔄",
            width=28,
            height=24,
            corner_radius=6,
            font=self.f_reg_11,
            fg_color=ITEM_BG,
            hover_color=TWITCH_PURPLE,
            command=self._query_nightbot_volume,
        ).grid(row=0, column=4, padx=(0, 6), pady=4)

        # Row 2: Quick chat info commands
        info_row = ctk.CTkFrame(self.mod_body, fg_color="transparent")
        info_row.grid(row=2, column=0, sticky="ew")
        for c in range(4):
            info_row.grid_columnconfigure(c, weight=1)

        for col, (txt, subcmd, desc) in enumerate(
            [
                ("🎵 Actual", "current", "Mostrar canción actual"),
                ("⏭ Siguiente", "next", "Mostrar siguiente canción"),
                ("📋 Lista", "list", "Enviar link de cola"),
                ("📂 Playlist", "playlist", "Enviar link de playlist"),
            ]
        ):
            ctk.CTkButton(
                info_row,
                text=txt,
                height=24,
                corner_radius=6,
                font=self.f_reg_11,
                fg_color=ITEM_BG,
                hover_color=BTN_SECONDARY_HOVER,
                command=lambda sc=subcmd, d=desc: self._send_mod_command(sc, label=d),
            ).grid(row=0, column=col, padx=(0 if col == 0 else 2, 0 if col == 3 else 2), sticky="ew")

        # Hidden until Moderator / Owner mode is enabled
        self.mod_card.grid_remove()

    def _toggle_mod_card_collapse(self) -> None:
        self._mod_collapsed = not self._mod_collapsed
        if self._mod_collapsed:
            self.mod_body.grid_remove()
            self.mod_collapse_btn.configure(text="▲ Abrir")
        else:
            self.mod_body.grid()
            self.mod_collapse_btn.configure(text="▼ Ocultar")

    def _build_controls_panel(self, parent: ctk.CTkFrame) -> None:
        card = ctk.CTkFrame(
            parent,
            fg_color=PANEL_BG,
            border_width=1,
            border_color=CARD_BORDER,
            corner_radius=12,
        )
        card.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        card.grid_columnconfigure(0, weight=1)
        card.grid_columnconfigure(1, weight=1)

        timer_wrap = ctk.CTkFrame(card, fg_color=APP_BG, corner_radius=8)
        timer_wrap.grid(row=0, column=0, columnspan=2, padx=10, pady=(10, 8), sticky="ew")
        timer_wrap.grid_columnconfigure(0, weight=1)

        self.timer_lbl = ctk.CTkLabel(
            timer_wrap,
            text="Automático detenido",
            font=self.f_bold_12,
            text_color=TEXT_MUTED,
        )
        self.timer_lbl.grid(row=0, column=0, padx=10, pady=7)

        self.auto_btn = ctk.CTkButton(
            card,
            text="▶ Iniciar automático",
            height=40,
            corner_radius=9,
            font=self.f_bold_13,
            fg_color=TWITCH_PURPLE,
            hover_color=TWITCH_PURPLE_HOVER,
            command=self._toggle_auto,
        )
        self.auto_btn.grid(row=1, column=0, padx=(10, 5), pady=(0, 10), sticky="ew")

        self.send_now_btn = ctk.CTkButton(
            card,
            text="⏭ Pedir siguiente ahora",
            height=40,
            corner_radius=9,
            font=self.f_bold_12,
            fg_color=BTN_SECONDARY,
            hover_color=BTN_SECONDARY_HOVER,
            command=self._send_next_now,
        )
        self.send_now_btn.grid(row=1, column=1, padx=(5, 10), pady=(0, 8), sticky="ew")

        self.every_n_btn = ctk.CTkButton(
            card,
            text="● Auto-reco cada 2 canciones: 0/2",
            height=28,
            corner_radius=7,
            font=self.f_bold_11,
            fg_color="#16A34A",
            hover_color="#15803D",
            text_color="#FFFFFF",
            command=self._toggle_auto_recommend,
        )
        self.every_n_btn.grid(row=2, column=0, columnspan=2, padx=10, pady=(0, 10), sticky="ew")

    def _build_log_panel(self, parent: ctk.CTkFrame) -> None:
        self._log_collapsed = True
        self.log_card = ctk.CTkFrame(
            parent,
            fg_color=PANEL_BG,
            border_width=1,
            border_color=CARD_BORDER,
            corner_radius=12,
        )
        self.log_card.grid(row=3, column=0, sticky="ew")
        self.log_card.grid_columnconfigure(0, weight=1)
        self.log_card.grid_rowconfigure(1, weight=1)

        header = ctk.CTkFrame(self.log_card, fg_color="transparent")
        header.grid(row=0, column=0, padx=10, pady=7, sticky="ew")
        header.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            header,
            text="📜 Registro",
            font=self.f_bold_12,
            text_color=TEXT_PRIMARY,
            anchor="w",
        ).grid(row=0, column=0, padx=(2, 8), sticky="w")

        self.log_preview_lbl = ctk.CTkLabel(
            header,
            text="",
            font=self.f_reg_11,
            text_color=TEXT_MUTED,
            anchor="w",
        )
        self.log_preview_lbl.grid(row=0, column=1, padx=(0, 6), sticky="ew")

        self.log_toggle_btn = ctk.CTkButton(
            header,
            text="▲ Mostrar",
            width=84,
            height=24,
            corner_radius=6,
            font=self.f_reg_11,
            fg_color=BTN_SECONDARY,
            hover_color=TWITCH_PURPLE,
            command=self._toggle_log_panel,
        )
        self.log_toggle_btn.grid(row=0, column=2, sticky="e")

        self.log_box = ctk.CTkTextbox(
            self.log_card,
            state="disabled",
            wrap="word",
            fg_color=APP_BG,
            font=self.f_reg_11,
            corner_radius=8,
        )
        self.log_box.grid(row=1, column=0, padx=10, pady=(0, 10), sticky="nsew")
        self.log_box.grid_remove()

    def _toggle_log_panel(self) -> None:
        self._log_collapsed = not self._log_collapsed
        if self._log_collapsed:
            self.log_box.grid_remove()
            self.log_card.grid_configure(sticky="ew")
            self.right_panel.grid_rowconfigure(0, weight=1)
            self.right_panel.grid_rowconfigure(3, weight=0)
            self.log_toggle_btn.configure(text="▲ Mostrar")
        else:
            self.log_box.grid()
            self.log_card.grid_configure(sticky="nsew")
            self.right_panel.grid_rowconfigure(0, weight=3)
            self.right_panel.grid_rowconfigure(3, weight=2)
            self.log_toggle_btn.configure(text="▼ Minimizar")
            self.log_box.see("end")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _set_timer_display(self, text: str, color: str) -> None:
        key = (text, color)
        if key == self._last_timer_display:
            return
        self._last_timer_display = key
        self.timer_lbl.configure(text=text, text_color=color)

    def _update_channel_pill(self) -> None:
        ch = self.config_data.normalized_channel()
        if ch:
            self.channel_pill.configure(text=f"#{ch}")
            self.channel_pill.pack(side="left", padx=(10, 0))
        else:
            self.channel_pill.pack_forget()

    def _record_history(self, video_id: str) -> None:
        if not video_id or video_id in self.history_ids:
            return
        if len(self._history_deque) == MAX_HISTORY_IDS:
            oldest = self._history_deque.popleft()
            self.history_ids.discard(oldest)
        self._history_deque.append(video_id)
        self.history_ids.add(video_id)

    def log(self, message: str) -> None:
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self.log_box.configure(state="normal")
        self.log_box.insert("end", f"[{ts}] {message}\n")
        self._log_line_count += 1
        if self._log_line_count > MAX_LOG_LINES:
            self.log_box.delete("1.0", "2.0")
            self._log_line_count = MAX_LOG_LINES
        if not self._log_collapsed:
            self.log_box.see("end")
        self.log_box.configure(state="disabled")
        short = message if len(message) <= 44 else message[:41] + "..."
        self.log_preview_lbl.configure(text=short)

    @staticmethod
    def _clear_frame(frame: ctk.CTkScrollableFrame) -> None:
        for widget in frame.winfo_children():
            widget.destroy()

    def _show_placeholder(self, frame: ctk.CTkScrollableFrame, text: str) -> None:
        self._clear_frame(frame)
        ctk.CTkLabel(
            frame,
            text=text,
            font=self.f_reg_12,
            text_color=TEXT_MUTED,
            wraplength=440,
            justify="center",
        ).grid(row=0, column=0, padx=16, pady=26)

    def _all_known_ids(self) -> set[str]:
        ids = self.history_ids | {s.video_id for s in self.queue}
        if self.stream_queue_state is not None:
            ids |= self.stream_queue_state.all_video_ids()
        return ids

    def _max_duration_seconds(self) -> int:
        return max(60, int(self.config_data.max_song_duration_minutes) * 60)

    # ------------------------------------------------------------------
    # Config Form & Dynamic Mode Switching
    # ------------------------------------------------------------------
    def _on_mode_changed(self, value: str) -> None:
        is_owner = value == self._mode_owner_label
        self.config_data.owner_mode = is_owner
        self._apply_mode_visibility()
        self._sync_mod_ui()
        self._update_every_n_btn()
        self._sync_header_status()

    def _apply_mode_visibility(self) -> None:
        is_owner = self.config_data.owner_mode
        self.mode_selector.set(self._mode_owner_label if is_owner else self._mode_viewer_label)
        if is_owner:
            self.viewer_card.grid_remove()
            self.owner_card.grid()
            self.mode_desc_lbl.configure(
                text="👑 Modo dueño del stream: evita pedir música por el chat. Las canciones entran directo a Nightbot en silencio.",
                text_color=SUCCESS_GREEN,
            )
            self.cfg_auto_connect.pack_forget()
        else:
            self.owner_card.grid_remove()
            self.viewer_card.grid()
            self.mode_desc_lbl.configure(
                text="💬 Modo espectador / amigo: envía el comando !songs request en el chat de Twitch del canal.",
                text_color=TEXT_MUTED,
            )
            self.cfg_auto_connect.pack(anchor="w", padx=12, pady=6, before=self.cfg_auto_start)
        self._refresh_nightbot_auth_badge()

    def _refresh_nightbot_auth_badge(self) -> None:
        if self._has_nightbot_session():
            self.nb_auth_status_lbl.configure(
                text="✅ Sesión activa en Nightbot — listo para enviar canciones directo sin usar el chat",
                text_color=SUCCESS_GREEN,
            )
            self.nb_logout_btn.grid(row=0, column=1, sticky="e")
            self.nb_login_btn.configure(text="🔄 Volver a iniciar sesión con Nightbot")
        else:
            self.nb_auth_status_lbl.configure(
                text="⚪ Aún no has iniciado sesión en Nightbot (sigue los 3 pasos de abajo)",
                text_color=WARN_AMBER,
            )
            self.nb_logout_btn.grid_forget()
            self.nb_login_btn.configure(text="🚀 Iniciar sesión con Nightbot (en el navegador)")

    def _copy_redirect_uri(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(NIGHTBOT_REDIRECT_URI)
        self.copy_redir_btn.configure(text="✅ ¡Copiado!")
        self.after(2000, lambda: self.copy_redir_btn.configure(text="📋 Copiar enlace"))

    def _toggle_nb_secret_visibility(self) -> None:
        self._nb_secret_visible = not self._nb_secret_visible
        self.cfg_nb_client_secret.configure(show="" if self._nb_secret_visible else "*")
        self.toggle_nb_secret_btn.configure(text="Ocultar" if self._nb_secret_visible else "Ver")

    def _has_nightbot_session(self) -> bool:
        return bool(self.config_data.nightbot_access_token.strip())

    def _start_nightbot_oauth(self) -> None:
        if self._nightbot_logging_in:
            return
        client_id = self.cfg_nb_client_id.get().strip()
        client_secret = self.cfg_nb_client_secret.get().strip()
        if not client_id or not client_secret:
            messagebox.showwarning(
                "Faltan datos de Nightbot",
                "Primero pega tu Client ID y Client Secret de nightbot.tv/account/applications.",
            )
            return

        # Persist channel & client credentials before starting login
        self.config_data.owner_mode = True
        self.config_data.channel = self.cfg_channel.get().strip().lstrip("#")
        self.config_data.nightbot_client_id = client_id
        self.config_data.nightbot_client_secret = client_secret
        save_config(self.config_data)
        self._update_channel_pill()

        self._nightbot_logging_in = True
        self.nb_login_btn.configure(state="disabled", text="⏳ Esperando autorización en tu navegador...")
        self.log("Abriendo navegador para autorizar Nightbot...")

        def worker() -> None:
            try:
                bundle = self.nightbot.run_oauth_login(
                    client_id=client_id,
                    client_secret=client_secret,
                    open_browser_cb=webbrowser.open,
                )
                self.after(0, self._on_nightbot_login_success, bundle)
            except Exception as exc:
                self.after(0, self._on_nightbot_login_error, str(exc))
            finally:
                self.after(0, lambda: setattr(self, "_nightbot_logging_in", False))

        threading.Thread(target=worker, daemon=True).start()

    def _on_nightbot_login_success(self, bundle: NightbotTokenBundle) -> None:
        self.config_data.nightbot_access_token = bundle.access_token
        self.config_data.nightbot_refresh_token = bundle.refresh_token
        self.config_data.nightbot_token_expires_at = bundle.expires_at
        save_config(self.config_data)
        self.nb_login_btn.configure(state="normal")
        self._refresh_nightbot_auth_badge()
        self._sync_header_status()
        self.log("✅ ¡Sesión iniciada en Nightbot! Ahora tus canciones se agregan directo sin pasar por el chat.")
        messagebox.showinfo(
            "¡Listo!",
            "Nightbot quedó conectado en modo silencioso.\n\nLas canciones se agregarán directo a tu reproductor sin mandar mensajes al chat.",
        )
        if self.config_data.auto_start and not self.auto_running and (self.queue or self.config_data.auto_dj):
            self._toggle_auto()

    def _on_nightbot_login_error(self, error_text: str) -> None:
        self.nb_login_btn.configure(state="normal")
        self._refresh_nightbot_auth_badge()
        self.log(f"⚠️ Error al iniciar sesión con Nightbot: {error_text}")
        messagebox.showerror(
            "No se pudo conectar Nightbot",
            f"Ocurrió un problema al iniciar sesión:\n{error_text}\n\n"
            f"Verifica que en Nightbot hayas puesto exactamente este Redirect URI:\n{NIGHTBOT_REDIRECT_URI}",
        )

    def _nightbot_logout(self) -> None:
        if not messagebox.askyesno("Cerrar sesión de Nightbot", "¿Quieres desconectar tu cuenta de Nightbot?"):
            return
        self.config_data.nightbot_access_token = ""
        self.config_data.nightbot_refresh_token = ""
        self.config_data.nightbot_token_expires_at = 0.0
        save_config(self.config_data)
        self._refresh_nightbot_auth_badge()
        self._sync_header_status()
        self.log("Sesión de Nightbot cerrada.")

    def _load_config_into_form(self) -> None:
        self.cfg_channel.delete(0, "end")
        self.cfg_channel.insert(0, self.config_data.channel)

        self.cfg_username.delete(0, "end")
        self.cfg_username.insert(0, self.config_data.username)

        self.cfg_token.delete(0, "end")
        self.cfg_token.insert(0, self.config_data.oauth_token)

        self.cfg_command.delete(0, "end")
        self.cfg_command.insert(0, self.config_data.command_prefix or "!songs request")

        self.cfg_nb_client_id.delete(0, "end")
        self.cfg_nb_client_id.insert(0, self.config_data.nightbot_client_id)

        self.cfg_nb_client_secret.delete(0, "end")
        self.cfg_nb_client_secret.insert(0, self.config_data.nightbot_client_secret)

        self.cfg_interval.delete(0, "end")
        self.cfg_interval.insert(0, str(self.config_data.interval_seconds))

        self.cfg_retry.delete(0, "end")
        self.cfg_retry.insert(0, str(self.config_data.retry_delay_seconds))

        self.cfg_max_dur.delete(0, "end")
        self.cfg_max_dur.insert(0, str(self.config_data.max_song_duration_minutes))

        (self.cfg_dry_run.select if self.config_data.dry_run else self.cfg_dry_run.deselect)()
        (self.cfg_auto_dj.select if self.config_data.auto_dj else self.cfg_auto_dj.deselect)()
        (
            self.cfg_auto_reco.select
            if self.config_data.auto_recommend_enabled
            else self.cfg_auto_reco.deselect
        )()
        (
            self.cfg_sync_nightbot.select
            if self.config_data.sync_nightbot_queue
            else self.cfg_sync_nightbot.deselect
        )()
        (
            self.cfg_avoid_live.select
            if self.config_data.avoid_live_versions
            else self.cfg_avoid_live.deselect
        )()
        (
            self.cfg_auto_connect.select
            if self.config_data.auto_connect
            else self.cfg_auto_connect.deselect
        )()
        (
            self.cfg_auto_start.select
            if self.config_data.auto_start
            else self.cfg_auto_start.deselect
        )()
        (
            self.cfg_mod_mode.select
            if self.config_data.moderator_mode
            else self.cfg_mod_mode.deselect
        )()
        self._apply_mode_visibility()

    def _save_config_from_form(self) -> None:
        try:
            interval = max(15, int(self.cfg_interval.get().strip() or "180"))
            retry = max(10, int(self.cfg_retry.get().strip() or "45"))
            max_dur = max(2, int(self.cfg_max_dur.get().strip() or "8"))
        except ValueError:
            messagebox.showerror(
                "Valores inválidos",
                "Intervalo, reintento y duración máxima deben ser números enteros.",
            )
            return

        self.config_data.owner_mode = self.mode_selector.get() == self._mode_owner_label
        self.config_data.channel = self.cfg_channel.get().strip().lstrip("#")
        self.config_data.username = self.cfg_username.get().strip().lstrip("@")
        self.config_data.oauth_token = self.cfg_token.get().strip()
        self.config_data.command_prefix = self.cfg_command.get().strip() or "!songs request"
        self.config_data.nightbot_client_id = self.cfg_nb_client_id.get().strip()
        self.config_data.nightbot_client_secret = self.cfg_nb_client_secret.get().strip()
        self.config_data.interval_seconds = interval
        self.config_data.retry_delay_seconds = retry
        self.config_data.max_song_duration_minutes = max_dur
        self.config_data.dry_run = bool(self.cfg_dry_run.get())
        self.config_data.auto_dj = bool(self.cfg_auto_dj.get())
        self.config_data.auto_recommend_enabled = bool(self.cfg_auto_reco.get())
        self.config_data.sync_nightbot_queue = bool(self.cfg_sync_nightbot.get())
        self.config_data.avoid_live_versions = bool(self.cfg_avoid_live.get())
        self.config_data.auto_connect = bool(self.cfg_auto_connect.get())
        self.config_data.auto_start = bool(self.cfg_auto_start.get())
        self.config_data.moderator_mode = bool(self.cfg_mod_mode.get())

        save_config(self.config_data)
        self.helix.reset()
        self._update_channel_pill()
        self._apply_mode_visibility()
        self._sync_mod_ui()
        self._update_every_n_btn()
        self._sync_header_status()
        self.log("Configuración guardada.")
        self._refresh_queue_ui(force=True)
        if self.config_data.normalized_channel() and self.config_data.sync_nightbot_queue:
            self._refresh_nightbot_async(force=True)
        if self.config_data.oauth_token.strip():
            self._validate_helix_scopes_async(announce=False)

    def _toggle_token_visibility(self) -> None:
        self._token_visible = not self._token_visible
        self.cfg_token.configure(show="" if self._token_visible else "*")
        self.toggle_token_btn.configure(text="Ocultar" if self._token_visible else "Ver")

    def _show_token_help(self) -> None:
        win = ctk.CTkToplevel(self)
        win.title("Cómo obtener tu token OAuth de Twitch")
        win.geometry("580x440")
        win.configure(fg_color=APP_BG)
        win.transient(self)
        win.grab_set()

        text = (
            "1. Abre twitchtokengenerator.com y elige 'Custom Scope Token'.\n\n"
            "2. Permisos BÁSICOS (para pedir canciones y usar comandos de Nightbot):\n"
            "   • chat:read\n"
            "   • chat:edit\n\n"
            "3. Permisos EXTRA DE MODERADOR (actívalos también si quieres usar Timeout, Ban,\n"
            "   Limpiar chat, Modo lento, Solo seguidores/subs/emotes, Anuncios y Escudo):\n"
            "   • moderator:manage:banned_users\n"
            "   • moderator:manage:chat_messages\n"
            "   • moderator:manage:chat_settings\n"
            "   • moderator:manage:announcements\n"
            "   • moderator:manage:shield_mode\n\n"
            "4. Inicia sesión con tu cuenta de Twitch, autoriza y copia el 'Access Token'.\n"
            "5. Pégalo en ⚙️ Configuración → 'Token de chat' y pulsa Guardar.\n\n"
            "Seguridad: Nunca compartas tu token. Puedes revocarlo cuando quieras desde Twitch."
        )

        box = ctk.CTkTextbox(win, wrap="word", font=self.f_reg_12, fg_color=PANEL_BG)
        box.pack(fill="both", expand=True, padx=16, pady=(16, 10))
        box.insert("1.0", text)
        box.configure(state="disabled")

        btn_row = ctk.CTkFrame(win, fg_color="transparent")
        btn_row.pack(fill="x", padx=16, pady=(0, 14))

        ctk.CTkButton(
            btn_row,
            text="Abrir twitchtokengenerator.com",
            fg_color=TWITCH_PURPLE,
            hover_color=TWITCH_PURPLE_HOVER,
            font=self.f_bold_12,
            command=lambda: webbrowser.open("https://twitchtokengenerator.com/"),
        ).pack(side="left")

        ctk.CTkButton(
            btn_row,
            text="Cerrar",
            fg_color=BTN_SECONDARY,
            hover_color=BTN_SECONDARY_HOVER,
            font=self.f_reg_12,
            command=win.destroy,
        ).pack(side="right")

    # ------------------------------------------------------------------
    # Twitch / Nightbot Connection Header
    # ------------------------------------------------------------------
    def _sync_header_status(self) -> None:
        if self.config_data.owner_mode:
            if self._has_nightbot_session():
                ch = self.config_data.normalized_channel()
                label = f"● Nightbot Directo (#{ch})" if ch else "● Nightbot Directo (Sin chat)"
                self.status_badge.configure(
                    text=label,
                    text_color=SUCCESS_GREEN,
                    fg_color="#12281D",
                )
                self.connect_btn.configure(
                    text="👑 Cuenta Nightbot",
                    fg_color=BTN_SECONDARY,
                    hover_color=BTN_SECONDARY_HOVER,
                )
            elif self.config_data.dry_run:
                self.status_badge.configure(
                    text="● Modo simulación",
                    text_color=WARN_AMBER,
                    fg_color="#2A2112",
                )
                self.connect_btn.configure(
                    text="👑 Conectar Nightbot",
                    fg_color="#1E6B47",
                    hover_color="#228B5A",
                )
            else:
                self.status_badge.configure(
                    text="● Falta iniciar sesión Nightbot",
                    text_color=WARN_AMBER,
                    fg_color="#2A2112",
                )
                self.connect_btn.configure(
                    text="👑 Conectar Nightbot",
                    fg_color="#1E6B47",
                    hover_color="#228B5A",
                )
            return

        if self.irc.is_connected:
            self._update_connection_ui(True, f"Conectado a #{self.irc.channel}")
        elif self.config_data.dry_run:
            self._update_connection_ui(False, "Modo simulación")
        else:
            self._update_connection_ui(False, "Desconectado")

    def _update_connection_ui(self, connected: bool, status_text: str) -> None:
        if self.config_data.owner_mode:
            self._sync_header_status()
            return
        if connected:
            self.status_badge.configure(
                text=f"● {status_text}",
                text_color=SUCCESS_GREEN,
                fg_color="#12281D",
            )
            self.connect_btn.configure(text="Desconectar", fg_color="#5A242B", hover_color=DANGER_RED)
        elif self.config_data.dry_run:
            self.status_badge.configure(
                text="● Modo simulación",
                text_color=WARN_AMBER,
                fg_color="#2A2112",
            )
            self.connect_btn.configure(
                text="Conectar a Twitch",
                fg_color=TWITCH_PURPLE,
                hover_color=TWITCH_PURPLE_HOVER,
            )
        else:
            self.status_badge.configure(
                text=f"● {status_text}",
                text_color=TEXT_MUTED,
                fg_color=PILL_BG,
            )
            self.connect_btn.configure(
                text="Conectar a Twitch",
                fg_color=TWITCH_PURPLE,
                hover_color=TWITCH_PURPLE_HOVER,
            )

    def _has_twitch_credentials(self) -> bool:
        return bool(
            self.config_data.normalized_channel()
            and self.config_data.normalized_username()
            and self.config_data.normalized_token()
        )

    def _auto_connect_on_startup(self) -> None:
        if self.config_data.owner_mode or self.irc.is_connected or not self._has_twitch_credentials():
            return
        self.log("Conectando automáticamente a Twitch...")
        self._connect_twitch(silent_errors=True)

    def _toggle_connection(self) -> None:
        if self.config_data.owner_mode:
            self.tabs.set("⚙️ Configuración")
            if not self._has_nightbot_session() and self.cfg_nb_client_id.get().strip() and self.cfg_nb_client_secret.get().strip():
                self._start_nightbot_oauth()
            return

        if self.irc.is_connected:
            self.irc.disconnect()
            return

        self._save_config_from_form()

        if not self._has_twitch_credentials():
            self.tabs.set("⚙️ Configuración")
            messagebox.showwarning(
                "Datos incompletos",
                "Completa el canal de Twitch, tu usuario y tu token OAuth en ⚙️ Configuración.",
            )
            return

        self._connect_twitch(silent_errors=False)

    def _connect_twitch(self, silent_errors: bool = False) -> None:
        self.connect_btn.configure(state="disabled")

        def worker() -> None:
            try:
                self.irc.connect(
                    username=self.config_data.username,
                    oauth_token=self.config_data.oauth_token,
                    channel=self.config_data.channel,
                    bot_usernames=self.config_data.bot_usernames,
                )
                self.after(0, self._on_twitch_connected)
            except Exception as exc:
                self.after(0, self.log, f"Error al conectar: {exc}")
                self.after(0, self._update_connection_ui, False, "Error de conexión")
                if not silent_errors:
                    self.after(0, lambda e=exc: messagebox.showerror("Error de conexión", str(e)))
            finally:
                self.after(0, lambda: self.connect_btn.configure(state="normal"))

        threading.Thread(target=worker, daemon=True).start()

    def _on_twitch_connected(self) -> None:
        if self.config_data.oauth_token.strip():
            self._validate_helix_scopes_async(announce=False)
        if (
            self.config_data.auto_start
            and not self.auto_running
            and (self.queue or self.config_data.auto_dj)
        ):
            self._toggle_auto()

    # ------------------------------------------------------------------
    # YouTube Search & Recommendations
    # ------------------------------------------------------------------
    def _on_search(self) -> None:
        query = self.search_entry.get().strip()
        if not query:
            return

        self.search_btn.configure(state="disabled", text="Buscando...")
        self._show_placeholder(self.search_results_frame, f"Buscando '{query}' en YouTube...")

        def worker() -> None:
            try:
                results = self.yt.search_or_load(
                    query,
                    limit=10,
                    max_duration_seconds=self._max_duration_seconds(),
                    avoid_live_versions=self.config_data.avoid_live_versions,
                )
                self.after(0, self._render_song_list, self.search_results_frame, results)
            except Exception as exc:
                self.after(0, self._show_placeholder, self.search_results_frame, f"Error buscando: {exc}")
                self.after(0, self.log, f"Error en búsqueda de YouTube: {exc}")
            finally:
                self.after(0, lambda: self.search_btn.configure(state="normal", text="Buscar"))

        threading.Thread(target=worker, daemon=True).start()

    def _on_tab_changed(self) -> None:
        current_tab = self.tabs.get()
        if current_tab != "📱 Móvil" and self._creds_qr_visible:
            self._hide_creds_qr()
        if current_tab == "✨ Recomendaciones":
            self._update_reco_vibe_banner()
            seeds = self._get_stream_seed_songs(max_seeds=3)
            sig = tuple(s.video_id for s in seeds)
            if (
                self._reco_mode == "stream"
                and seeds
                and (not self.current_recommendations or sig != self._last_reco_seed_sig)
                and not self._reco_fetching
            ):
                self._recommend_from_stream_history(silent_if_empty=True)
        elif current_tab == "🛡️ Moderador":
            if (time.time() - self._last_live_status_poll) >= 15.0:
                self._refresh_all_live_dashboard_async(announce=False)

    def _remember_stream_song(self, song: SongItem | None, is_human: bool = True) -> bool:
        """Record a song seen/sent in the stream so recommendations follow the stream's vibe."""
        if song is None or not song.video_id or len(song.video_id) != 11:
            return False

        target = self.stream_song_history if is_human else self._fallback_song_history
        if target and target[0].video_id == song.video_id:
            return False

        # Move existing entry to the front or insert newest at front
        existing_idx = next((i for i, s in enumerate(target) if s.video_id == song.video_id), None)
        clean_song = SongItem(
            video_id=song.video_id,
            title=song.title,
            channel=song.channel,
            duration=song.duration,
            url=song.url or f"https://youtu.be/{song.video_id}",
            is_auto_dj=not is_human,
        )
        if existing_idx is not None:
            target.pop(existing_idx)
        target.insert(0, clean_song)
        del target[20:]

        if is_human:
            save_stream_history([s.to_dict() for s in self.stream_song_history])
            self._update_reco_vibe_banner()
        return True

    def _get_stream_seed_songs(self, max_seeds: int = 5) -> list[SongItem]:
        """Collect the most recent real songs sent/playing in the stream (human requests first)."""
        seeds: list[SongItem] = []
        seen: set[str] = set()

        def _push(item: SongItem | None) -> None:
            if (
                item is not None
                and item.video_id
                and len(item.video_id) == 11
                and item.video_id not in seen
            ):
                seen.add(item.video_id)
                seeds.append(item)

        # 1. Human songs currently playing or queued in Nightbot (newest requests first)
        nb = self.stream_queue_state
        if nb is not None:
            cur = nb.current_song
            if (
                cur is not None
                and cur.provider == "youtube"
                and cur.video_id not in self._auto_dj_sent_ids
                and cur.requester.strip().lower() != "autodj"
            ):
                _push(cur.to_song_item())
            for tr in reversed(nb.upcoming):
                if (
                    tr.provider == "youtube"
                    and tr.video_id not in self._auto_dj_sent_ids
                    and tr.requester.strip().lower() != "autodj"
                ):
                    _push(tr.to_song_item())

        # 2. Rolling stream history of songs sent/played
        for s in self.stream_song_history:
            _push(s)

        # 3. User's own queued songs (non-Auto-DJ)
        for s in self.queue:
            if not s.is_auto_dj:
                _push(s)

        # 4. Fallback to Auto-DJ/current track ONLY if zero human songs exist yet
        if not seeds:
            if nb is not None and nb.current_song is not None and nb.current_song.provider == "youtube":
                _push(nb.current_song.to_song_item())
            if self.last_sent_song is not None:
                _push(self.last_sent_song)
            for s in self._fallback_song_history:
                _push(s)

        return seeds[:max_seeds]

    def _update_reco_vibe_banner(self) -> None:
        if not hasattr(self, "reco_vibe_lbl"):
            return
        seeds = self._get_stream_seed_songs(max_seeds=5)
        is_stream_mode = self._reco_mode == "stream"

        if seeds:
            top_names = [
                (s.title if len(s.title) <= 28 else s.title[:25] + "...")
                for s in seeds[:3]
            ]
            extra = f" (+{len(seeds) - 3})" if len(seeds) > 3 else ""
            prefix = "● EN VIVO • Basadas en: " if is_stream_mode else "○ Stream (" + str(len(seeds)) + "): "
            self.reco_vibe_lbl.configure(
                text=f"{prefix}{' • '.join(top_names)}{extra}",
                text_color="#86EFAC" if is_stream_mode else TEXT_MUTED,
            )
            self.similar_seed_btn.configure(
                text=f"🎯 Recomendar según el stream ({len(seeds)})"
                if not is_stream_mode
                else f"🔄 Actualizar según el stream ({len(seeds)})",
                fg_color="#16A34A" if is_stream_mode else TWITCH_PURPLE,
                hover_color="#15803D" if is_stream_mode else TWITCH_PURPLE_HOVER,
            )
            self.reco_vibe_card.configure(
                fg_color="#12261C" if is_stream_mode else APP_BG,
                border_color="#1E6B47" if is_stream_mode else CARD_BORDER,
            )
        else:
            self.reco_vibe_lbl.configure(
                text="🎯 En cuanto manden canciones al stream, aquí te recomendaré similares automáticamente.",
                text_color=TEXT_MUTED,
            )
            self.similar_seed_btn.configure(
                text="🎯 Recomendar según el stream",
                fg_color=BTN_SECONDARY,
                hover_color=TWITCH_PURPLE,
            )
            self.reco_vibe_card.configure(fg_color=APP_BG, border_color=CARD_BORDER)

    def _on_recommend_prompt(self) -> None:
        prompt = self.reco_entry.get().strip()
        if not prompt:
            self._recommend_from_stream_history(force=True)
            return
        self._fetch_mood_recommendations(prompt)

    def _fetch_mood_recommendations(self, mood_or_prompt: str) -> None:
        self._reco_mode = "mood"
        self._update_reco_vibe_banner()
        self._reco_fetching = True
        self.reco_btn.configure(state="disabled", text="Buscando...")
        self.add_all_reco_btn.configure(state="disabled")
        self._show_placeholder(self.reco_results_frame, f"Buscando recomendaciones para '{mood_or_prompt}'...")

        excludes = self._all_known_ids()

        def worker() -> None:
            try:
                songs = self.yt.recommend_by_mood(
                    mood_or_prompt,
                    limit=10,
                    max_duration_seconds=self._max_duration_seconds(),
                    exclude_ids=excludes,
                    avoid_live_versions=self.config_data.avoid_live_versions,
                )
                self.after(0, self._display_recommendations, songs, f"Estilo: {mood_or_prompt}")
            except Exception as exc:
                self.after(0, self._show_placeholder, self.reco_results_frame, f"Error: {exc}")
                self.after(0, self.log, f"Error obteniendo recomendaciones: {exc}")
            finally:
                def _done() -> None:
                    self._reco_fetching = False
                    self.reco_btn.configure(state="normal", text="Buscar estilo")

                self.after(0, _done)

        threading.Thread(target=worker, daemon=True).start()

    def _recommend_from_current_seed(self) -> None:
        self._recommend_from_stream_history(force=True)

    def _recommend_from_stream_history(self, force: bool = False, silent_if_empty: bool = False) -> None:
        seeds = self._get_stream_seed_songs(max_seeds=4)
        self._reco_mode = "stream"
        self._update_reco_vibe_banner()

        if not seeds:
            if not silent_if_empty:
                self._fetch_mood_recommendations("Sorpréndeme")
            return

        sig = tuple(s.video_id for s in seeds[:3])
        if self._reco_fetching and not force:
            return
        self._reco_fetching = True
        self._last_reco_seed_sig = sig

        self.similar_seed_btn.configure(state="disabled", text="Analizando stream...")
        self.add_all_reco_btn.configure(state="disabled")
        seed_preview = ", ".join(
            (s.title if len(s.title) <= 30 else s.title[:27] + "...")
            for s in seeds[:3]
        )
        self._show_placeholder(
            self.reco_results_frame,
            f"Buscando canciones que combinen con lo que están mandando:\n{seed_preview}...",
        )

        excludes = self._all_known_ids()

        def worker() -> None:
            try:
                songs = self.yt.recommend_from_history(
                    seeds,
                    limit=10,
                    max_duration_seconds=self._max_duration_seconds(),
                    exclude_ids=excludes,
                    avoid_live_versions=self.config_data.avoid_live_versions,
                    max_seeds=3,
                )
                header = (
                    f"🎯 Basadas en {len(seeds[:3])} canciones del stream (estudio)"
                    if len(seeds) > 1
                    else f"🎯 Similares a: {seeds[0].title[:38]}"
                )
                self.after(0, self._display_recommendations, songs, header)
            except Exception as exc:
                self.after(0, self._show_placeholder, self.reco_results_frame, f"Error: {exc}")
                self.after(0, self.log, f"Error generando recomendaciones del stream: {exc}")
            finally:
                def _done() -> None:
                    self._reco_fetching = False
                    self.similar_seed_btn.configure(state="normal")
                    self._update_reco_vibe_banner()

                self.after(0, _done)

        threading.Thread(target=worker, daemon=True).start()

    def _fetch_similar_to_song(self, seed_song: SongItem) -> None:
        self._reco_mode = "single_seed"
        self._update_reco_vibe_banner()
        self.tabs.set("✨ Recomendaciones")
        self._reco_fetching = True
        self.add_all_reco_btn.configure(state="disabled")
        self._show_placeholder(
            self.reco_results_frame,
            f"Buscando canciones similares a:\n'{seed_song.title}'...",
        )

        excludes = self._all_known_ids()

        def worker() -> None:
            try:
                songs = self.yt.recommend_similar(
                    seed_song,
                    limit=10,
                    max_duration_seconds=self._max_duration_seconds(),
                    exclude_ids=excludes,
                    avoid_live_versions=self.config_data.avoid_live_versions,
                )
                self.after(0, self._display_recommendations, songs, f"Similares a: {seed_song.title[:42]}")
            except Exception as exc:
                self.after(0, self._show_placeholder, self.reco_results_frame, f"Error: {exc}")
                self.after(0, self.log, f"Error buscando similares: {exc}")
            finally:
                self.after(0, lambda: setattr(self, "_reco_fetching", False))

        threading.Thread(target=worker, daemon=True).start()

    def _display_recommendations(self, songs: list[SongItem], header_label: str) -> None:
        self.current_recommendations = songs
        self.reco_results_frame.configure(label_text=header_label)
        self._render_song_list(self.reco_results_frame, songs)
        if songs:
            self.add_all_reco_btn.configure(state="normal", text=f"+ Agregar todas ({len(songs)})")
        else:
            self.add_all_reco_btn.configure(state="disabled", text="+ Agregar todas")

    def _render_song_list(
        self,
        container: ctk.CTkScrollableFrame,
        songs: list[SongItem],
    ) -> None:
        self._clear_frame(container)
        if not songs:
            self._show_placeholder(container, "No se encontraron canciones. Prueba con otro nombre o artista.")
            return

        for idx, song in enumerate(songs):
            row_card = ctk.CTkFrame(
                container,
                fg_color=ITEM_BG,
                border_width=1,
                border_color=CARD_BORDER,
                corner_radius=9,
            )
            row_card.grid(row=idx, column=0, padx=3, pady=4, sticky="ew")
            row_card.grid_columnconfigure(0, weight=1)

            info_frame = ctk.CTkFrame(row_card, fg_color="transparent")
            info_frame.grid(row=0, column=0, padx=(11, 6), pady=8, sticky="ew")

            ctk.CTkLabel(
                info_frame,
                text=song.title,
                font=self.f_bold_12,
                text_color=TEXT_PRIMARY,
                anchor="w",
                justify="left",
                wraplength=340,
            ).pack(fill="x")

            meta_row = ctk.CTkFrame(info_frame, fg_color="transparent")
            meta_row.pack(fill="x", pady=(3, 0))

            ctk.CTkLabel(
                meta_row,
                text=song.formatted_duration(),
                font=self.f_tiny,
                fg_color=APP_BG,
                text_color=TWITCH_PURPLE,
                corner_radius=5,
                padx=6,
                pady=1,
            ).pack(side="left", padx=(0, 6))

            ctk.CTkLabel(
                meta_row,
                text=song.channel or "YouTube",
                font=self.f_reg_11,
                text_color=TEXT_MUTED,
                anchor="w",
            ).pack(side="left")

            btn_col = ctk.CTkFrame(row_card, fg_color="transparent")
            btn_col.grid(row=0, column=1, padx=(4, 10), pady=6, sticky="e")

            ctk.CTkButton(
                btn_col,
                text="▶",
                width=32,
                height=30,
                corner_radius=7,
                font=self.f_bold_11,
                fg_color=BTN_SECONDARY,
                hover_color="#1E6B47",
                command=lambda s=song: self._start_preview(s),
            ).pack(side="left", padx=(0, 5))

            ctk.CTkButton(
                btn_col,
                text="+ Cola",
                width=68,
                height=30,
                corner_radius=7,
                font=self.f_bold_11,
                fg_color=TWITCH_PURPLE,
                hover_color=TWITCH_PURPLE_HOVER,
                command=lambda s=song: self._add_to_queue(s),
            ).pack(side="left", padx=(0, 5))

            ctk.CTkButton(
                btn_col,
                text="✨ Similares",
                width=84,
                height=30,
                corner_radius=7,
                font=self.f_reg_11,
                fg_color=BTN_SECONDARY,
                hover_color=TWITCH_PURPLE,
                command=lambda s=song: self._fetch_similar_to_song(s),
            ).pack(side="left")

    # ------------------------------------------------------------------
    # Nightbot Stream Queue Sync
    # ------------------------------------------------------------------
    def _open_nightbot_web(self) -> None:
        channel = self.config_data.normalized_channel() or self.cfg_channel.get().strip().lstrip("#")
        if not channel:
            messagebox.showinfo("Sin canal", "Configura primero el canal de tu amigo en ⚙️ Configuración.")
            return
        webbrowser.open(self.nightbot.public_url(channel))

    def _refresh_nightbot_async(self, force: bool = False, announce: bool = False) -> None:
        channel = self.config_data.normalized_channel()
        if not channel:
            self.stream_status_lbl.configure(
                text="Nightbot: configura el canal en ⚙️",
                text_color=TEXT_MUTED,
            )
            return
        if self._nightbot_fetching and not force:
            return

        self._nightbot_fetching = True
        self._last_nightbot_poll = time.time()

        def worker() -> None:
            try:
                state = self.nightbot.fetch_queue(channel)
                self.after(0, self._apply_nightbot_state, state, announce)
            except Exception as exc:
                self.after(0, self._handle_nightbot_error, str(exc), announce)
            finally:
                self.after(0, lambda: setattr(self, "_nightbot_fetching", False))

        threading.Thread(target=worker, daemon=True).start()

    def _handle_nightbot_error(self, error_text: str, announce: bool) -> None:
        self.stream_status_lbl.configure(
            text=f"Nightbot: sin conexión ({error_text[:34]})",
            text_color=DANGER_RED,
        )
        if announce or error_text != self._nightbot_last_error:
            self._nightbot_last_error = error_text
            self.log(f"⚠️ No se pudo leer la cola de Nightbot: {error_text}")

    def _apply_nightbot_state(self, state: NightbotQueueState, announce: bool = False) -> None:
        self._nightbot_last_error = ""
        self.stream_queue_state = state

        # Record real songs being played/requested in the stream so recommendations stay aligned
        seen_new_human = False
        cur_is_human = False
        if state.current_song is not None and state.current_song.provider == "youtube":
            cur = state.current_song
            self._record_history(cur.video_id)
            cur_is_human = (
                cur.video_id not in self._auto_dj_sent_ids
                and cur.requester.strip().lower() != "autodj"
            )
            if self._remember_stream_song(cur.to_song_item(), is_human=cur_is_human) and cur_is_human:
                seen_new_human = True

        for tr in state.upcoming:
            if tr.provider == "youtube":
                is_human = (
                    tr.video_id not in self._auto_dj_sent_ids
                    and tr.requester.strip().lower() != "autodj"
                )
                if self._remember_stream_song(tr.to_song_item(), is_human=is_human) and is_human:
                    seen_new_human = True

        self._update_reco_vibe_banner()

        # Count real songs played on Nightbot to send 1 recommendation every N songs
        if state.current_song is not None and state.current_song.video_id:
            self._count_stream_song_played(
                state.current_song.video_id,
                is_human=cur_is_human,
                requests_enabled=state.requests_enabled,
            )

        ts = datetime.datetime.fromtimestamp(state.fetched_at).strftime("%H:%M:%S")
        if state.requests_enabled:
            self.stream_status_lbl.configure(
                text=f"● Nightbot #{state.channel_name} • {ts}",
                text_color=SUCCESS_GREEN,
            )
        else:
            self.stream_status_lbl.configure(
                text=f"● Nightbot #{state.channel_name} (off) • {ts}",
                text_color=WARN_AMBER,
            )
        self._refresh_queue_ui()
        if announce:
            self.log(
                f"📻 Cola de Nightbot (#{state.channel_name}) actualizada: {len(state.upcoming)} en espera."
            )

        # Auto-refresh Recommendations tab live when new songs arrive in the stream
        if seen_new_human and self._reco_mode == "stream" and not self._reco_fetching:
            seeds = self._get_stream_seed_songs(max_seeds=3)
            sig = tuple(s.video_id for s in seeds)
            if seeds and sig != self._last_reco_seed_sig and self.tabs.get() == "✨ Recomendaciones":
                self._recommend_from_stream_history(silent_if_empty=True)

    def _clear_pending_auto_dj_song(self) -> bool:
        if any(s.is_auto_dj for s in self.queue):
            self.queue = [s for s in self.queue if not s.is_auto_dj]
            self._save_queue()
            self._refresh_queue_ui()
            return True
        return False

    # ------------------------------------------------------------------
    # Queue Management
    # ------------------------------------------------------------------
    def _add_to_queue(self, song: SongItem, silent: bool = False, from_auto_dj: bool = False) -> bool:
        if from_auto_dj:
            if self.queue:
                return False
            auto_song = SongItem(
                video_id=song.video_id,
                title=song.title,
                channel=song.channel,
                duration=song.duration,
                url=song.url,
                is_auto_dj=True,
            )
            self.queue.append(auto_song)
            self._save_queue()
            self._refresh_queue_ui()
            return True

        # User-added song always cancels any pending Auto-DJ fetch and replaces Auto-DJ fallback
        self._auto_dj_token += 1
        if self.auto_running:
            self._auto_dj_send_at = None
        had_auto_dj = any(s.is_auto_dj for s in self.queue)
        if had_auto_dj:
            self.queue = [s for s in self.queue if not s.is_auto_dj]

        if any(s.video_id == song.video_id for s in self.queue):
            if had_auto_dj:
                self._save_queue()
                self._refresh_queue_ui()
            if not silent:
                self.log(f"'{song.title}' ya está en la cola.")
            return False

        user_song = SongItem(
            video_id=song.video_id,
            title=song.title,
            channel=song.channel,
            duration=song.duration,
            url=song.url,
            is_auto_dj=False,
        )
        self.queue.append(user_song)
        self._save_queue()
        self._refresh_queue_ui()
        self._update_reco_vibe_banner()
        if not silent:
            if had_auto_dj:
                self.log(f"⭐ Prioridad para tu canción (reemplazó Auto-DJ): {song.title} ({song.formatted_duration()})")
            else:
                self.log(f"Agregada a la cola: {song.title} ({song.formatted_duration()})")
        return True

    def _add_all_recommendations(self) -> None:
        added = 0
        for song in self.current_recommendations:
            if self._add_to_queue(song, silent=True):
                added += 1
        self.log(f"Se agregaron {added} canciones recomendadas a la cola.")

    def _remove_from_queue(self, index: int) -> None:
        if 0 <= index < len(self.queue):
            removed = self.queue.pop(index)
            self._save_queue()
            self._refresh_queue_ui()
            self.log(f"Quitada de la cola: {removed.title}")

    def _move_in_queue(self, index: int, delta: int) -> None:
        target = index + delta
        if 0 <= index < len(self.queue) and 0 <= target < len(self.queue):
            self.queue[index], self.queue[target] = self.queue[target], self.queue[index]
            self._save_queue()
            self._refresh_queue_ui()

    def _shuffle_queue(self) -> None:
        if len(self.queue) > 1:
            random.shuffle(self.queue)
            self._save_queue()
            self._refresh_queue_ui()
            self.log("Cola mezclada aleatoriamente.")

    def _clear_queue(self) -> None:
        if not self.queue:
            return
        if messagebox.askyesno(
            "Limpiar cola",
            f"¿Seguro que quieres quitar tus {len(self.queue)} canciones pendientes?",
        ):
            self.queue.clear()
            self._save_queue()
            self._refresh_queue_ui()
            self.log("Cola local vaciada.")

    def _import_txt(self) -> None:
        file_path = filedialog.askopenfilename(
            title="Importar lista de canciones (.txt)",
            filetypes=[("Archivos de texto", "*.txt"), ("Todos los archivos", "*.*")],
        )
        if not file_path:
            return

        lines = [
            line.strip()
            for line in Path(file_path).read_text(encoding="utf-8", errors="ignore").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        if not lines:
            self.log("El archivo está vacío.")
            return

        self.log(f"Importando {len(lines)} entradas desde {Path(file_path).name}...")

        def worker() -> None:
            added = 0
            for entry in lines:
                try:
                    found = self.yt.search_or_load(
                        entry,
                        limit=1,
                        max_duration_seconds=self._max_duration_seconds(),
                        avoid_live_versions=self.config_data.avoid_live_versions,
                    )
                    if found:
                        for song in found:
                            self.after(0, self._add_to_queue, song, True)
                            added += 1
                except Exception as exc:
                    self.after(0, self.log, f"No se pudo importar '{entry}': {exc}")
            self.after(0, self.log, f"Importación terminada: {added} canciones agregadas.")

        threading.Thread(target=worker, daemon=True).start()

    def _save_queue(self) -> None:
        save_queue_backup([s.to_dict() for s in self.queue])

    def _refresh_queue_ui(self, force: bool = False) -> None:
        nb = self.stream_queue_state if self.config_data.sync_nightbot_queue else None
        nb_current = nb.current_song if nb else None
        nb_upcoming = nb.upcoming if nb else []

        sig = (
            nb_current.video_id if nb_current else None,
            tuple(t.video_id for t in nb_upcoming),
            tuple((s.video_id, s.is_auto_dj) for s in self.queue),
            bool(self.config_data.auto_dj),
            bool(self.config_data.sync_nightbot_queue),
            self._is_mod_enabled(),
        )
        total_upcoming = len(nb_upcoming) + len(self.queue)
        self.queue_title_lbl.configure(
            text=f"📋 Cola ({total_upcoming})"
            if not nb
            else f"📋 Cola (Stream: {len(nb_upcoming)} • Tuyas: {len(self.queue)})"
        )
        if not force and sig == self._last_queue_render_sig:
            return
        self._last_queue_render_sig = sig

        self._clear_frame(self.queue_scroll)

        if not nb_current and not nb_upcoming and not self.queue:
            self._show_placeholder(
                self.queue_scroll,
                "La cola está vacía.\nBusca canciones o agrega recomendaciones.",
            )
            return

        row_idx = 0

        # 1. TOP: Currently playing on Nightbot
        if nb_current is not None:
            now_card = ctk.CTkFrame(
                self.queue_scroll,
                fg_color=NOW_PLAYING_BG,
                border_width=1,
                border_color=TWITCH_PURPLE,
                corner_radius=9,
            )
            now_card.grid(row=row_idx, column=0, padx=2, pady=(3, 6), sticky="ew")
            now_card.grid_columnconfigure(1, weight=1)
            row_idx += 1

            ctk.CTkLabel(
                now_card,
                text="▶",
                width=26,
                height=26,
                corner_radius=7,
                fg_color=TWITCH_PURPLE,
                text_color="#FFFFFF",
                font=self.f_bold_11,
            ).grid(row=0, column=0, padx=(8, 6), pady=7)

            cur_title = nb_current.title if len(nb_current.title) <= 42 else nb_current.title[:39] + "..."
            ctk.CTkLabel(
                now_card,
                text=f"{cur_title}\nSonando ahora • {nb_current.formatted_duration()} • {nb_current.requester}",
                font=self.f_reg_11,
                text_color=TEXT_PRIMARY,
                anchor="w",
                justify="left",
            ).grid(row=0, column=1, padx=2, pady=6, sticky="ew")

            cur_btns = ctk.CTkFrame(now_card, fg_color="transparent")
            cur_btns.grid(row=0, column=2, padx=(2, 6), pady=4)

            if self._is_mod_enabled():
                ctk.CTkButton(
                    cur_btns,
                    text="⏭",
                    width=26,
                    height=24,
                    corner_radius=6,
                    fg_color="transparent",
                    hover_color="#B45309",
                    command=lambda: self._send_mod_command("skip", label="Saltar canción actual"),
                ).pack(side="left", padx=1)

                ctk.CTkButton(
                    cur_btns,
                    text="💾",
                    width=26,
                    height=24,
                    corner_radius=6,
                    fg_color="transparent",
                    hover_color=TWITCH_PURPLE,
                    command=lambda: self._send_mod_command("save", label="Guardar canción en playlist"),
                ).pack(side="left", padx=1)

            ctk.CTkButton(
                cur_btns,
                text="✨",
                width=26,
                height=24,
                corner_radius=6,
                fg_color="transparent",
                hover_color=TWITCH_PURPLE,
                command=lambda t=nb_current: self._fetch_similar_to_song(t.to_song_item()),
            ).pack(side="left", padx=1)

        # 2. UPPER SECTION: Already scheduled in the stream's Nightbot queue
        if nb is not None:
            ctk.CTkLabel(
                self.queue_scroll,
                text=f"📻 Ya programadas en el stream ({len(nb_upcoming)})",
                font=self.f_bold_11,
                text_color=TEXT_MUTED,
                anchor="w",
            ).grid(row=row_idx, column=0, padx=4, pady=(2, 3), sticky="ew")
            row_idx += 1

            if not nb_upcoming:
                ctk.CTkLabel(
                    self.queue_scroll,
                    text="  Sin canciones en espera en Nightbot.",
                    font=self.f_reg_11,
                    text_color=TEXT_MUTED,
                    anchor="w",
                ).grid(row=row_idx, column=0, padx=6, pady=(0, 4), sticky="ew")
                row_idx += 1
            else:
                for s_idx, track in enumerate(nb_upcoming):
                    s_item = ctk.CTkFrame(
                        self.queue_scroll,
                        fg_color=STREAM_ITEM_BG,
                        corner_radius=8,
                    )
                    s_item.grid(row=row_idx, column=0, padx=2, pady=2, sticky="ew")
                    s_item.grid_columnconfigure(1, weight=1)
                    row_idx += 1

                    ctk.CTkLabel(
                        s_item,
                        text=f"#{s_idx + 1}",
                        width=30,
                        font=self.f_bold_11,
                        text_color=SUCCESS_GREEN if s_idx == 0 else TEXT_MUTED,
                    ).grid(row=0, column=0, padx=(8, 4), pady=5)

                    t_short = track.title if len(track.title) <= 42 else track.title[:39] + "..."
                    ctk.CTkLabel(
                        s_item,
                        text=f"{t_short}\n📻 En stream • {track.formatted_duration()} • {track.requester}",
                        font=self.f_reg_11,
                        text_color=TEXT_PRIMARY,
                        anchor="w",
                        justify="left",
                    ).grid(row=0, column=1, padx=4, pady=5, sticky="ew")

                    s_btns = ctk.CTkFrame(s_item, fg_color="transparent")
                    s_btns.grid(row=0, column=2, padx=(2, 6), pady=4)

                    if self._is_mod_enabled():
                        pos_num = s_idx + 1
                        if pos_num > 1:
                            ctk.CTkButton(
                                s_btns,
                                text="⬆",
                                width=24,
                                height=24,
                                corner_radius=6,
                                fg_color="transparent",
                                hover_color="#1E6B47",
                                command=lambda p=pos_num, t=track: self._send_mod_command(
                                    "promote",
                                    arg=str(p),
                                    item_id=t.item_id,
                                    label=f"Subir #{p} ({t.title[:28]}) al #1",
                                ),
                            ).pack(side="left", padx=1)

                        ctk.CTkButton(
                            s_btns,
                            text="🗑",
                            width=24,
                            height=24,
                            corner_radius=6,
                            fg_color="transparent",
                            hover_color=DANGER_RED,
                            command=lambda p=pos_num, t=track: self._send_mod_command(
                                "delete",
                                arg=str(p),
                                item_id=t.item_id,
                                label=f"Quitar #{p} ({t.title[:28]}) de Nightbot",
                            ),
                        ).pack(side="left", padx=1)

                    ctk.CTkButton(
                        s_btns,
                        text="✨",
                        width=26,
                        height=24,
                        corner_radius=6,
                        fg_color="transparent",
                        hover_color=TWITCH_PURPLE,
                        command=lambda t=track: self._fetch_similar_to_song(t.to_song_item()),
                    ).pack(side="left", padx=1)

            # Subtle divider between stream queue and user pending queue
            ctk.CTkFrame(self.queue_scroll, fg_color=CARD_BORDER, height=1).grid(
                row=row_idx, column=0, padx=6, pady=(8, 4), sticky="ew"
            )
            row_idx += 1

        # 3. LOWER SECTION: Your songs waiting to be sent (or 1 Auto-DJ fallback)
        ctk.CTkLabel(
            self.queue_scroll,
            text=f"⏳ Tus canciones por enviar ({len(self.queue)})",
            font=self.f_bold_11,
            text_color=TWITCH_PURPLE,
            anchor="w",
        ).grid(row=row_idx, column=0, padx=4, pady=(2, 3), sticky="ew")
        row_idx += 1

        if not self.queue:
            if self.config_data.auto_dj:
                hint_txt = (
                    "  🤖 Auto-DJ en espera: agregará 1 canción cuando se vacíe el stream."
                    if nb_upcoming
                    else "  🤖 Auto-DJ preparará 1 sugerencia si no agregas una en los últimos 10s."
                )
            else:
                hint_txt = "  Agrega canciones desde Buscar o Recomendaciones."
            ctk.CTkLabel(
                self.queue_scroll,
                text=hint_txt,
                font=self.f_reg_11,
                text_color=TEXT_MUTED,
                anchor="w",
                wraplength=380,
                justify="left",
            ).grid(row=row_idx, column=0, padx=6, pady=(2, 6), sticky="ew")
            return

        base_pos = len(nb_upcoming)
        for idx, song in enumerate(self.queue):
            pos = base_pos + idx + 1
            item = ctk.CTkFrame(
                self.queue_scroll,
                fg_color=AUTO_DJ_BG if song.is_auto_dj else ITEM_BG,
                border_width=1,
                border_color=WARN_AMBER if song.is_auto_dj else CARD_BORDER,
                corner_radius=8,
            )
            item.grid(row=row_idx, column=0, padx=2, pady=3, sticky="ew")
            item.grid_columnconfigure(1, weight=1)
            row_idx += 1

            ctk.CTkLabel(
                item,
                text=f"#{pos}",
                width=30,
                font=self.f_bold_12,
                text_color=WARN_AMBER if song.is_auto_dj else (TWITCH_PURPLE if idx == 0 else TEXT_MUTED),
            ).grid(row=0, column=0, padx=(8, 4), pady=6)

            title_short = song.title if len(song.title) <= 40 else song.title[:37] + "..."
            sub_meta = (
                f"🤖 Auto-DJ • {song.formatted_duration()} (tu canción la reemplaza)"
                if song.is_auto_dj
                else f"⏳ Por enviar • {song.formatted_duration()}"
            )
            ctk.CTkLabel(
                item,
                text=f"{title_short}\n{sub_meta}",
                font=self.f_reg_11,
                text_color=TEXT_PRIMARY,
                anchor="w",
                justify="left",
            ).grid(row=0, column=1, padx=4, pady=5, sticky="ew")

            btns = ctk.CTkFrame(item, fg_color="transparent")
            btns.grid(row=0, column=2, padx=(4, 6), pady=4)

            ctk.CTkButton(
                btns,
                text="▶",
                width=24,
                height=24,
                corner_radius=6,
                fg_color="transparent",
                hover_color="#1E6B47",
                command=lambda s=song: self._start_preview(s),
            ).pack(side="left", padx=1)

            if not song.is_auto_dj:
                ctk.CTkButton(
                    btns,
                    text="↑",
                    width=24,
                    height=24,
                    corner_radius=6,
                    fg_color="transparent",
                    hover_color=BTN_SECONDARY,
                    command=lambda i=idx: self._move_in_queue(i, -1),
                ).pack(side="left", padx=1)

                ctk.CTkButton(
                    btns,
                    text="↓",
                    width=24,
                    height=24,
                    corner_radius=6,
                    fg_color="transparent",
                    hover_color=BTN_SECONDARY,
                    command=lambda i=idx: self._move_in_queue(i, 1),
                ).pack(side="left", padx=1)

            ctk.CTkButton(
                btns,
                text="✨",
                width=26,
                height=24,
                corner_radius=6,
                fg_color="transparent",
                hover_color=TWITCH_PURPLE,
                command=lambda s=song: self._fetch_similar_to_song(s),
            ).pack(side="left", padx=1)

            ctk.CTkButton(
                btns,
                text="✕",
                width=24,
                height=24,
                corner_radius=6,
                fg_color="transparent",
                hover_color=DANGER_RED,
                command=lambda i=idx: self._remove_from_queue(i),
            ).pack(side="left", padx=1)

    # ------------------------------------------------------------------
    # Moderator Controls (Nightbot !songs mod commands + Owner API actions)
    # ------------------------------------------------------------------
    def _is_mod_enabled(self) -> bool:
        return bool(self._irc_is_mod or self.config_data.moderator_mode or self.config_data.owner_mode)

    def _on_irc_mod_detected(self, is_mod: bool) -> None:
        self._irc_is_mod = is_mod
        if is_mod:
            if not self.config_data.moderator_mode:
                self.config_data.moderator_mode = True
                self.cfg_mod_mode.select()
                save_config(self.config_data)
            self.log(f"🛡️ Permisos de Moderador detectados en #{self.irc.channel}. Controles desbloqueados.")
        self._sync_mod_ui()

    def _sync_mod_ui(self) -> None:
        enabled = self._is_mod_enabled()
        if enabled:
            self.mod_pill.pack(side="left", padx=(6, 0))
            self.mod_card.grid()
        else:
            self.mod_pill.pack_forget()
            self.mod_card.grid_remove()
        self._refresh_queue_ui()

    def _nightbot_base_command(self) -> str:
        prefix = (self.config_data.command_prefix or "!songs request").strip()
        first_word = prefix.split()[0] if prefix else "!songs"
        if first_word.lower() in ("!songs", "!song", "!sr", "!songrequest"):
            return "!songs" if first_word.lower() in ("!sr", "!songrequest") else first_word
        return "!songs"

    def _send_mod_command(
        self,
        action: str,
        arg: str = "",
        item_id: str = "",
        label: str = "",
    ) -> None:
        if not self._can_send():
            messagebox.showwarning("Sin conexión", self._not_connected_message())
            return

        # In Owner Mode with Nightbot API, run queue playback/edit actions silently without chat
        api_supported = action in ("play", "pause", "skip") or (
            action in ("promote", "delete") and bool(item_id)
        )
        if self.config_data.owner_mode and api_supported:
            if self.config_data.dry_run and not self._has_nightbot_session():
                self.log(f"[SIMULACIÓN MOD SIN CHAT] {label or action}")
                return
            self._run_nightbot_mod_api(action, item_id, label or action)
            return

        base = self._nightbot_base_command()
        cmd = f"{base} {action} {arg}".strip() if arg else f"{base} {action}"

        if self.config_data.dry_run and not self.irc.is_connected:
            self.log(f"[SIMULACIÓN MOD] Enviaría: {cmd}  ({label or action})")
        elif self.irc.is_connected:
            try:
                self.irc.send_chat_message(cmd)
                self.log(f"🛡️ Mod enviado: {cmd}  ({label or action})")
            except Exception as exc:
                self.log(f"⚠️ Error enviando comando mod '{cmd}': {exc}")
                return
        else:
            messagebox.showwarning(
                "Solo disponible por chat",
                f"El comando '{cmd}' requiere estar conectado al chat de Twitch.",
            )
            return

        if action in ("play", "pause", "skip", "promote", "delete"):
            if self.config_data.sync_nightbot_queue and self.config_data.normalized_channel():
                self.after(1800, lambda: self._refresh_nightbot_async(force=True))

    def _run_nightbot_mod_api(self, action: str, item_id: str, label: str) -> None:
        cfg = self.config_data
        token = cfg.nightbot_access_token
        refresh_tok = cfg.nightbot_refresh_token
        client_id = cfg.nightbot_client_id
        client_secret = cfg.nightbot_client_secret
        expires_at = cfg.nightbot_token_expires_at

        def worker() -> None:
            nonlocal token
            try:
                if (
                    expires_at > 0
                    and time.time() >= expires_at
                    and refresh_tok
                    and client_id
                    and client_secret
                ):
                    bundle = self.nightbot.refresh_access_token(client_id, client_secret, refresh_tok)
                    token = bundle.access_token
                    self.after(0, self._store_refreshed_nightbot_token, bundle)
                try:
                    self.nightbot.queue_action(action, token, item_id=item_id)
                except NightbotAPIError as api_err:
                    if api_err.status_code == 401 and refresh_tok and client_id and client_secret:
                        bundle = self.nightbot.refresh_access_token(client_id, client_secret, refresh_tok)
                        token = bundle.access_token
                        self.after(0, self._store_refreshed_nightbot_token, bundle)
                        self.nightbot.queue_action(action, token, item_id=item_id)
                    else:
                        raise
                self.after(0, self.log, f"🔇🛡️ [Nightbot Directo] {label}")
                if self.config_data.sync_nightbot_queue and self.config_data.normalized_channel():
                    self.after(1000, lambda: self._refresh_nightbot_async(force=True))
            except Exception as exc:
                self.after(0, self.log, f"⚠️ Error en acción Nightbot ({action}): {exc}")

        threading.Thread(target=worker, daemon=True).start()

    # ------------------------------------------------------------------
    # Full Moderator Tab: Live Chat Picker, Nightbot Channel Tools & Twitch Helix
    # ------------------------------------------------------------------
    def _on_live_chat_message(self, sender: str, text: str) -> None:
        ts = datetime.datetime.now().strftime("%H:%M")
        self._recent_chat_lines.append({"ts": ts, "sender": sender, "text": text})
        self.live_chat_box.configure(state="normal")
        self.live_chat_box.insert("end", f"[{ts}] {sender}: {text}\n")
        self._chat_line_count += 1
        if self._chat_line_count > 80:
            self.live_chat_box.delete("1.0", "2.0")
            self._chat_line_count = 80
        self.live_chat_box.see("end")
        self.live_chat_box.configure(state="disabled")

        # Track recent non-bot human chatters for 1-click user moderation
        low = sender.lower()
        if low == "nightbot":
            vol = self._parse_nightbot_volume_text(text)
            if vol is not None:
                self._set_nightbot_volume_ui(vol)

        bots = {b.lower() for b in self.config_data.bot_usernames}
        if low and low not in bots and low != self.config_data.normalized_username():
            if low in self._recent_chatters:
                self._recent_chatters.remove(low)
            self._recent_chatters.appendleft(low)
            self._refresh_recent_chatters()

    @staticmethod
    def _parse_nightbot_volume_text(text: str) -> int | None:
        """Extract Nightbot's reported volume (0-100) from its chat responses."""
        m = re.search(
            r"(?:current\s+volume\s+is|volume\s+(?:has\s+been\s+set\s+to|is\s+now|set\s+to|is|:)|"
            r"volumen\s+(?:actual\s+es|cambiado\s+a|es|:))\s*(\d{1,3})\s*%?",
            text,
            re.IGNORECASE,
        )
        if not m:
            return None
        val = int(m.group(1))
        return max(0, min(100, val))

    def _set_nightbot_volume_ui(self, vol: int) -> None:
        clamped = max(0, min(100, int(vol)))
        self._nb_volume = clamped
        if hasattr(self, "mod_vol_slider"):
            self.mod_vol_slider.set(clamped)
        if hasattr(self, "mod_vol_lbl"):
            self.mod_vol_lbl.configure(text=f"{clamped}%")
        if hasattr(self, "mod_vol_badge"):
            self.mod_vol_badge.configure(
                text=f"🔊 {clamped}%",
                fg_color="#12281D",
                text_color=SUCCESS_GREEN,
            )
        if hasattr(self, "dash_vol_badge"):
            self.dash_vol_badge.configure(
                text=f"🔊 Vol: {clamped}%",
                fg_color="#12281D",
                text_color=SUCCESS_GREEN,
            )

    def _apply_mod_volume_from_slider(self) -> None:
        vol = int(round(self.mod_vol_slider.get()))
        self._send_mod_command("volume", arg=str(vol), label=f"Cambiar volumen a {vol}%")
        self._set_nightbot_volume_ui(vol)

    def _query_nightbot_volume(self) -> None:
        if self.config_data.owner_mode and self._has_nightbot_session():
            self._refresh_owner_nightbot_volume_async()
            return
        self._send_mod_command("volume", arg="", label="Consultar volumen actual de Nightbot")

    def _refresh_owner_nightbot_volume_async(self) -> None:
        if not (self.config_data.owner_mode and self._has_nightbot_session()):
            return
        token = self.config_data.nightbot_access_token

        def worker() -> None:
            try:
                vol = self.nightbot.fetch_settings_volume(token)
                if vol is not None:
                    self.after(0, self._set_nightbot_volume_ui, vol)
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _refresh_live_status_async(self, announce: bool = False) -> None:
        token = self.config_data.oauth_token.strip()
        channel = self.config_data.normalized_channel()
        if not token or not channel or self._live_status_fetching:
            return
        self._live_status_fetching = True
        self._last_live_status_poll = time.time()

        def worker() -> None:
            try:
                data = self.helix.get_channel_live_status(token, channel)
                self.after(0, self._apply_live_status, data, announce)
            except Exception:
                pass
            finally:
                self.after(0, lambda: setattr(self, "_live_status_fetching", False))

        threading.Thread(target=worker, daemon=True).start()

    def _apply_live_status(self, data: dict[str, object], announce: bool = False) -> None:
        self._live_status_data = data
        is_live = bool(data.get("is_live"))
        viewers = int(data.get("viewer_count") or 0)
        title = str(data.get("title") or "").strip()
        game = str(data.get("game_name") or "").strip()
        started_raw = str(data.get("started_at") or "").strip()

        uptime_txt = ""
        if is_live and started_raw:
            try:
                dt = datetime.datetime.fromisoformat(started_raw.replace("Z", "+00:00"))
                secs = max(0, int((datetime.datetime.now(datetime.timezone.utc) - dt).total_seconds()))
                hrs, rem = divmod(secs, 3600)
                mins = rem // 60
                uptime_txt = f" • {hrs}h {mins:02d}m" if hrs else f" • {mins}m"
            except Exception:
                uptime_txt = ""

        if is_live:
            self.dash_live_lbl.configure(
                text=f"🔴 EN VIVO • 👁️ {viewers}{uptime_txt}",
                text_color="#FCA5A5",
            )
            self.live_dash_card.configure(fg_color="#231218", border_color="#7F1D1D")
            self.live_header_pill.configure(
                text=f"🔴 {viewers}",
                fg_color="#3B1117",
                text_color="#FCA5A5",
            )
            self.live_header_pill.pack(side="left", padx=(6, 0))
        else:
            self.dash_live_lbl.configure(
                text="⚫ Stream offline",
                text_color=TEXT_MUTED,
            )
            self.live_dash_card.configure(fg_color="#121A26", border_color="#253852")
            self.live_header_pill.pack_forget()

        self.dash_title_lbl.configure(text=f"📝 Título: {title or '—'}")
        self.dash_game_lbl.configure(text=f"🎮 Juego / Categoría: {game or '—'}")

        # Auto-prefill live title & game in Moderator inputs if empty or still showing previous live value
        if title and title != self._last_live_title:
            cur_t = self.mod_title_entry.get().strip()
            if not cur_t or cur_t == self._last_live_title:
                self.mod_title_entry.delete(0, "end")
                self.mod_title_entry.insert(0, title)
            self._last_live_title = title
        if game and game != self._last_live_game:
            cur_g = self.mod_game_entry.get().strip()
            if not cur_g or cur_g == self._last_live_game:
                self.mod_game_entry.delete(0, "end")
                self.mod_game_entry.insert(0, game)
            self._last_live_game = game

        if announce:
            st = f"EN VIVO ({viewers} espectadores)" if is_live else "Offline"
            self.log(f"📺 Estado del stream actualizado: {st} • {game or 'Sin categoría'}")

    def _apply_stream_title_from_entry(self) -> None:
        t = self.mod_title_entry.get().strip()
        if not t:
            return
        self._last_live_title = t
        self._send_raw_chat_cmd("!title", t)

    def _apply_stream_game_from_entry(self) -> None:
        g = self.mod_game_entry.get().strip()
        if not g:
            return
        self._last_live_game = g
        self.game_suggestions_frame.grid_remove()
        self._send_raw_chat_cmd("!game", g)

    def _on_mod_game_keyrelease(self, _event=None) -> None:
        if self._game_search_job is not None:
            try:
                self.after_cancel(self._game_search_job)
            except Exception:
                pass
            self._game_search_job = None

        q = self.mod_game_entry.get().strip()
        if len(q) < 2 or q == self._last_live_game or not self.config_data.oauth_token.strip():
            self.game_suggestions_frame.grid_remove()
            return

        self._game_search_seq += 1
        seq = self._game_search_seq
        self._game_search_job = self.after(350, lambda: self._search_twitch_games_async(q, seq))

    def _search_twitch_games_async(self, query: str, seq: int) -> None:
        token = self.config_data.oauth_token.strip()
        if not token:
            return

        def worker() -> None:
            try:
                hits = self.helix.search_categories(token, query, limit=6)
                self.after(0, self._render_game_suggestions, hits, seq)
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _render_game_suggestions(self, hits: list[dict[str, str]], seq: int) -> None:
        if seq != self._game_search_seq:
            return
        for w in self.game_suggestions_frame.winfo_children():
            w.destroy()
        if not hits:
            self.game_suggestions_frame.grid_remove()
            return
        self.game_suggestions_frame.grid()
        for item in hits[:6]:
            name = item.get("name", "")
            if not name:
                continue
            ctk.CTkButton(
                self.game_suggestions_frame,
                text=f"🎮 {name}",
                height=26,
                corner_radius=6,
                anchor="w",
                font=self.f_reg_11,
                fg_color="transparent",
                hover_color=TWITCH_PURPLE,
                text_color=TEXT_PRIMARY,
                command=lambda n=name: self._pick_game_suggestion(n),
            ).pack(fill="x", padx=4, pady=1)

    def _pick_game_suggestion(self, game_name: str) -> None:
        self.mod_game_entry.delete(0, "end")
        self.mod_game_entry.insert(0, game_name)
        self.game_suggestions_frame.grid_remove()

    def _refresh_all_live_dashboard_async(self, announce: bool = False) -> None:
        self._refresh_live_status_async(announce=announce)
        self._refresh_chat_modes_async(announce=False)
        if self.config_data.sync_nightbot_queue and self.config_data.normalized_channel():
            self._refresh_nightbot_async(force=announce)
        if self.config_data.owner_mode and self._has_nightbot_session():
            self._refresh_owner_nightbot_volume_async()

    def _refresh_recent_chatters(self) -> None:
        for w in self.recent_chatters_frame.winfo_children():
            w.destroy()
        if not self._recent_chatters:
            return
        for user in list(self._recent_chatters)[:6]:
            ctk.CTkButton(
                self.recent_chatters_frame,
                text=f"@{user}",
                height=22,
                width=10,
                corner_radius=10,
                font=self.f_tiny,
                fg_color=ITEM_BG,
                hover_color=TWITCH_PURPLE,
                command=lambda u=user: self._select_mod_target(u),
            ).pack(side="left", padx=(0, 4))

    def _select_mod_target(self, username: str) -> None:
        self.mod_target_entry.delete(0, "end")
        self.mod_target_entry.insert(0, username)

    def _validate_helix_scopes_async(self, announce: bool = False) -> None:
        token = self.config_data.oauth_token.strip()
        if not token:
            self.mod_perm_lbl.configure(
                text="⚠️ Falta tu token OAuth de Twitch en ⚙️ Configuración.",
                text_color=WARN_AMBER,
            )
            return

        def worker() -> None:
            try:
                info = self.helix.validate_token(token, force=True)
                self.after(0, self._apply_helix_perm_status, info, announce, None)
            except Exception as exc:
                self.after(0, self._apply_helix_perm_status, None, announce, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _apply_helix_perm_status(
        self,
        info: TokenInfo | None,
        announce: bool,
        error: str | None,
    ) -> None:
        if error or info is None:
            self.mod_perm_lbl.configure(
                text=f"⚠️ No se pudieron validar permisos de Twitch: {error}",
                text_color=DANGER_RED,
            )
            if announce:
                self.log(f"⚠️ Error validando token Twitch: {error}")
            return

        mod_scopes = [s for s in RECOMMENDED_MOD_SCOPES if s.startswith("moderator:")]
        granted = [s for s in mod_scopes if info.has_scope(s)]
        if len(granted) == len(mod_scopes):
            self.mod_perm_lbl.configure(
                text=f"✅ Permisos completos de Moderador activos ({info.login})",
                text_color=SUCCESS_GREEN,
            )
        elif granted:
            self.mod_perm_lbl.configure(
                text=f"⚠️ Permisos Mod parciales ({len(granted)}/{len(mod_scopes)}) • Pulsa '🔑 Permisos Mod' para todos",
                text_color=WARN_AMBER,
            )
        else:
            self.mod_perm_lbl.configure(
                text="ℹ️ Nightbot listo • Para Timeout/Ban/Modos de chat activa '🔑 Permisos Mod' en tu token",
                text_color=WARN_AMBER,
            )
        if announce:
            self.log(f"🛡️ Permisos Twitch validados ({info.login}): {len(granted)}/{len(mod_scopes)} permisos Mod.")
        if self.config_data.normalized_channel():
            self._refresh_chat_modes_async(announce=False)
            self._refresh_live_status_async(announce=False)

    def _render_chat_mode_buttons(self) -> None:
        st = self._chat_mode_state
        slow_on = bool(st.get("slow_mode"))
        slow_sec = int(st.get("slow_mode_wait_time") or 0) if slow_on else 0
        foll_on = bool(st.get("follower_mode"))
        subs_on = bool(st.get("subscriber_mode"))
        emote_on = bool(st.get("emote_mode"))
        shield_on = bool(st.get("shield_mode"))

        # Helper styles: bright glowing active vs muted inactive
        def style_btn(btn: ctk.CTkButton, active: bool, text: str, danger: bool = False) -> None:
            if active:
                if danger:
                    btn.configure(
                        text=text,
                        fg_color="#B91C1C",
                        hover_color=DANGER_RED,
                        border_color="#FCA5A5",
                        text_color="#FFFFFF",
                    )
                else:
                    btn.configure(
                        text=text,
                        fg_color="#166534",
                        hover_color="#15803D",
                        border_color=SUCCESS_GREEN,
                        text_color="#FFFFFF",
                    )
            else:
                btn.configure(
                    text=text,
                    fg_color=ITEM_BG,
                    hover_color=BTN_SECONDARY_HOVER,
                    border_color=CARD_BORDER,
                    text_color=TEXT_MUTED,
                )

        # Slow mode 3-button group
        if not slow_on:
            self.btn_slow_off.configure(
                text="🐢 Lento: OFF ●",
                fg_color=BTN_SECONDARY,
                hover_color=BTN_SECONDARY_HOVER,
                border_color=TWITCH_PURPLE,
                text_color=TEXT_PRIMARY,
            )
            style_btn(self.btn_slow_10, False, "🐢 Lento 10s")
            style_btn(self.btn_slow_30, False, "🐢 Lento 30s")
        else:
            style_btn(self.btn_slow_off, False, "Lento OFF")
            is_30 = slow_sec >= 20
            style_btn(self.btn_slow_10, not is_30, f"🐢 {slow_sec}s ●" if not is_30 else "🐢 Lento 10s")
            style_btn(self.btn_slow_30, is_30, f"🐢 {slow_sec}s ●" if is_30 else "🐢 Lento 30s")

        style_btn(
            self.btn_followers,
            foll_on,
            "💜 Seguidores: ON ●" if foll_on else "💜 Seguidores: OFF",
        )
        style_btn(
            self.btn_subs,
            subs_on,
            "⭐ Subs: ON ●" if subs_on else "⭐ Subs: OFF",
        )
        style_btn(
            self.btn_emotes,
            emote_on,
            "😀 Emotes: ON ●" if emote_on else "😀 Emotes: OFF",
        )
        style_btn(
            self.btn_shield,
            shield_on,
            "🛡️ ESCUDO: ON ●" if shield_on else "🛡️ Escudo: OFF",
            danger=True,
        )

        # Live summary badge in the card header
        active_labels: list[str] = []
        if slow_on:
            active_labels.append(f"Lento {slow_sec}s")
        if foll_on:
            active_labels.append("Seguidores")
        if subs_on:
            active_labels.append("Subs")
        if emote_on:
            active_labels.append("Emotes")
        if shield_on:
            active_labels.append("ESCUDO")

        if not active_labels:
            self.chat_modes_summary_lbl.configure(
                text="● Chat normal",
                fg_color=PANEL_BG,
                text_color=TEXT_MUTED,
            )
        elif shield_on:
            self.chat_modes_summary_lbl.configure(
                text="● Activos: " + " • ".join(active_labels),
                fg_color="#4C1D1D",
                text_color="#FCA5A5",
            )
        else:
            self.chat_modes_summary_lbl.configure(
                text="● Activos: " + " • ".join(active_labels),
                fg_color="#12281D",
                text_color=SUCCESS_GREEN,
            )

    def _refresh_chat_modes_async(self, announce: bool = False) -> None:
        token = self.config_data.oauth_token.strip()
        channel = self.config_data.normalized_channel()
        if not token or not channel:
            return

        def worker() -> None:
            try:
                settings = self.helix.get_chat_settings(token, channel)
                shield = False
                info = self.helix.token_info
                if info and info.has_scope("moderator:manage:shield_mode"):
                    try:
                        shield = self.helix.get_shield_mode(token, channel)
                    except Exception:
                        shield = bool(self._chat_mode_state.get("shield_mode"))

                new_state = {
                    "slow_mode": bool(settings.get("slow_mode", False)),
                    "slow_mode_wait_time": int(settings.get("slow_mode_wait_time") or 0),
                    "follower_mode": bool(settings.get("follower_mode", False)),
                    "subscriber_mode": bool(settings.get("subscriber_mode", False)),
                    "emote_mode": bool(settings.get("emote_mode", False)),
                    "shield_mode": shield,
                }
                self.after(0, self._apply_chat_mode_state, new_state, announce)
            except Exception as exc:
                if announce:
                    self.after(0, self.log, f"⚠️ No se pudo leer el estado del chat: {exc}")

        threading.Thread(target=worker, daemon=True).start()

    def _apply_chat_mode_state(self, state: dict[str, object], announce: bool = False) -> None:
        self._chat_mode_state.update(state)
        self._render_chat_mode_buttons()
        if announce:
            self.log("🔄 Estado actual de los modos del chat actualizado.")

    def _toggle_followers_mode(self) -> None:
        new_val = not bool(self._chat_mode_state.get("follower_mode"))
        payload = {"follower_mode": True, "follower_mode_duration": 0} if new_val else {"follower_mode": False}
        self._helix_chat_setting(payload, f"Solo seguidores {'ON' if new_val else 'OFF'}")

    def _toggle_subs_mode(self) -> None:
        new_val = not bool(self._chat_mode_state.get("subscriber_mode"))
        self._helix_chat_setting({"subscriber_mode": new_val}, f"Solo suscriptores {'ON' if new_val else 'OFF'}")

    def _toggle_emotes_mode(self) -> None:
        new_val = not bool(self._chat_mode_state.get("emote_mode"))
        self._helix_chat_setting({"emote_mode": new_val}, f"Solo emotes {'ON' if new_val else 'OFF'}")

    def _toggle_shield_mode(self) -> None:
        new_val = not bool(self._chat_mode_state.get("shield_mode"))
        self._helix_shield_mode(new_val)

    def _send_raw_chat_cmd(
        self,
        command: str,
        arg: str = "",
        require_arg: bool = False,
        clear_entry: ctk.CTkEntry | None = None,
    ) -> None:
        clean_arg = arg.strip()
        if require_arg and not clean_arg:
            messagebox.showinfo("Falta texto", "Escribe el texto antes de enviar este comando.")
            return
        full_cmd = f"{command} {clean_arg}".strip() if clean_arg else command.strip()

        if self.config_data.dry_run and not self.irc.is_connected:
            self.log(f"[SIMULACIÓN CHAT] Enviaría: {full_cmd}")
        elif self.irc.is_connected:
            try:
                self.irc.send_chat_message(full_cmd)
                self.log(f"💬 Enviado al chat: {full_cmd}")
            except Exception as exc:
                self.log(f"⚠️ Error al enviar '{full_cmd}': {exc}")
                return
        else:
            messagebox.showwarning("Sin conexión", "Conéctate al chat de Twitch primero (botón superior derecho).")
            return

        if clear_entry is not None:
            clear_entry.delete(0, "end")

        low_cmd = cmd.strip().lower()
        if low_cmd in ("!title", "!game"):
            self.after(2500, lambda: self._refresh_live_status_async(announce=False))

    def _mod_permit_user(self) -> None:
        target = self.mod_target_entry.get().strip().lstrip("@")
        if not target:
            messagebox.showinfo("Falta usuario", "Escribe o selecciona un usuario primero.")
            return
        self._send_raw_chat_cmd("!permit", target)

    def _mod_nightbot_command(self, action: str) -> None:
        name = self.mod_cmd_name.get().strip()
        resp = self.mod_cmd_resp.get().strip()
        if not name:
            messagebox.showinfo("Falta nombre", "Escribe el nombre del comando (ej: !redes).")
            return
        if not name.startswith("!"):
            name = "!" + name
        if action in ("add", "edit") and not resp:
            messagebox.showinfo("Falta respuesta", "Escribe la respuesta del comando.")
            return
        if action == "delete":
            if not messagebox.askyesno("Borrar comando", f"¿Seguro que quieres borrar el comando {name}?"):
                return
            self._send_raw_chat_cmd(f"!commands delete {name}", "")
        else:
            self._send_raw_chat_cmd(f"!commands {action} {name}", resp)
            self.mod_cmd_name.delete(0, "end")
            self.mod_cmd_resp.delete(0, "end")

    def _mod_send_free_chat(self) -> None:
        msg = self.mod_chat_entry.get().strip()
        if not msg:
            return
        self._send_raw_chat_cmd(msg, "", clear_entry=self.mod_chat_entry)

    def _run_helix_action(self, label: str, fn: callable) -> None:
        token = self.config_data.oauth_token.strip()
        channel = self.config_data.normalized_channel()
        if not channel:
            messagebox.showwarning("Falta canal", "Configura el canal en ⚙️ Configuración.")
            return
        if self.config_data.dry_run and not self.irc.is_connected:
            self.log(f"[SIMULACIÓN TWITCH MOD] {label}")
            return
        if not token:
            messagebox.showwarning("Falta token", "Configura tu token OAuth de Twitch en ⚙️ Configuración.")
            return

        def worker() -> None:
            try:
                fn(token, channel)
                self.after(0, self.log, f"🛡️ [Twitch Mod] {label} — ¡Listo!")
            except PermissionError as perm_err:
                self.after(0, self.log, f"⚠️ {perm_err}")
                self.after(0, lambda e=perm_err: messagebox.showwarning("Falta permiso en el token", str(e)))
            except Exception as exc:
                self.after(0, self.log, f"⚠️ Error en '{label}': {exc}")
                self.after(0, lambda e=exc: messagebox.showerror("Error de moderación", str(e)))

        threading.Thread(target=worker, daemon=True).start()

    def _helix_timeout_ban(self, duration_seconds: int | None) -> None:
        target = self.mod_target_entry.get().strip().lstrip("@")
        reason = self.mod_reason_entry.get().strip()
        if not target:
            messagebox.showinfo("Falta usuario", "Escribe o selecciona un usuario primero.")
            return
        if duration_seconds is None:
            if not messagebox.askyesno("Confirmar Ban", f"¿Seguro que quieres BANEAR permanentemente a @{target}?"):
                return
            label = f"Banear a @{target}"
        else:
            label = f"Timeout {duration_seconds // 60}m a @{target}"
        self._run_helix_action(
            label,
            lambda tok, ch: self.helix.timeout_or_ban(tok, ch, target, duration_seconds, reason),
        )

    def _helix_unban(self) -> None:
        target = self.mod_target_entry.get().strip().lstrip("@")
        if not target:
            messagebox.showinfo("Falta usuario", "Escribe el usuario que quieres desbanear.")
            return
        self._run_helix_action(
            f"Desbanear a @{target}",
            lambda tok, ch: self.helix.unban(tok, ch, target),
        )

    def _helix_clear_chat(self) -> None:
        if not messagebox.askyesno("Limpiar chat", "¿Seguro que quieres borrar todos los mensajes del chat?"):
            return
        self._run_helix_action("Limpiar chat", lambda tok, ch: self.helix.clear_chat(tok, ch))

    def _helix_chat_setting(self, settings: dict[str, object], label: str) -> None:
        def action(tok: str, ch: str) -> None:
            resp = self.helix.update_chat_settings(tok, ch, settings)
            items = resp.get("data") or []
            if items:
                s = items[0]
                self.after(
                    0,
                    self._apply_chat_mode_state,
                    {
                        "slow_mode": bool(s.get("slow_mode", False)),
                        "slow_mode_wait_time": int(s.get("slow_mode_wait_time") or 0),
                        "follower_mode": bool(s.get("follower_mode", False)),
                        "subscriber_mode": bool(s.get("subscriber_mode", False)),
                        "emote_mode": bool(s.get("emote_mode", False)),
                    },
                    False,
                )
            else:
                self.after(0, self._apply_chat_mode_state, settings, False)

        if self.config_data.dry_run and not self.irc.is_connected:
            self._apply_chat_mode_state(settings, False)
            self.log(f"[SIMULACIÓN TWITCH MOD] {label}")
            return
        self._run_helix_action(label, action)

    def _helix_announcement(self) -> None:
        msg = self.mod_announce_entry.get().strip()
        if not msg:
            messagebox.showinfo("Falta mensaje", "Escribe el texto del anuncio primero.")
            return
        color = self.mod_announce_color.get() or "purple"
        self.mod_announce_entry.delete(0, "end")
        self._run_helix_action(
            f"Anuncio ({color}): {msg[:35]}",
            lambda tok, ch: self.helix.send_announcement(tok, ch, msg, color=color),
        )

    def _helix_shield_mode(self, active: bool) -> None:
        label = "Activar Modo Escudo (anti-raid)" if active else "Desactivar Modo Escudo"
        if active and not messagebox.askyesno("Modo Escudo", "¿Activar el Modo Escudo de emergencia en el canal?"):
            return

        def action(tok: str, ch: str) -> None:
            self.helix.set_shield_mode(tok, ch, active)
            self.after(0, self._apply_chat_mode_state, {"shield_mode": active}, False)

        if self.config_data.dry_run and not self.irc.is_connected:
            self._apply_chat_mode_state({"shield_mode": active}, False)
            self.log(f"[SIMULACIÓN TWITCH MOD] {label}")
            return
        self._run_helix_action(label, action)

    # ------------------------------------------------------------------
    # Auto-Sender & Bot Feedback
    # ------------------------------------------------------------------
    def _can_send(self) -> bool:
        if self.config_data.dry_run:
            return True
        if self.config_data.owner_mode:
            return self._has_nightbot_session()
        return self.irc.is_connected

    def _not_connected_message(self) -> str:
        if self.config_data.owner_mode:
            return "Inicia sesión con Nightbot en ⚙️ Configuración (Paso 2) o activa el Modo simulación."
        return "Conéctate a Twitch primero (botón superior derecho) o activa el Modo simulación en ⚙️ Configuración."

    def _toggle_auto(self) -> None:
        if self.auto_running:
            self.auto_running = False
            self.next_send_at = None
            if not self.config_data.auto_dj:
                self._auto_dj_send_at = None
                self._auto_dj_token += 1
            self.auto_btn.configure(
                text="▶ Iniciar automático",
                fg_color=TWITCH_PURPLE,
                hover_color=TWITCH_PURPLE_HOVER,
            )
            if self.config_data.auto_dj and self._can_send():
                self._set_timer_display("🤖 Auto-DJ activo (vigilando cola del stream)", SUCCESS_GREEN)
                self.log("Envío automático pausado (Auto-DJ sigue vigilando para que no pare la música).")
            else:
                self._set_timer_display("Automático pausado", TEXT_MUTED)
                self.log("Envío automático pausado.")
            return

        if not self._can_send():
            messagebox.showwarning("Sin conexión", self._not_connected_message())
            return

        if not self.queue and not self.config_data.auto_dj:
            messagebox.showinfo(
                "Cola vacía",
                "Agrega al menos una canción a la cola (o activa Auto-DJ en Configuración).",
            )
            return

        self.auto_running = True
        self._auto_dj_send_at = None
        if any(not s.is_auto_dj for s in self.queue):
            self.next_send_at = time.time()
        else:
            self.next_send_at = time.time() + AUTO_DJ_LEAD_SECONDS
        if self.config_data.sync_nightbot_queue and self.config_data.normalized_channel():
            self._refresh_nightbot_async(force=True)
        self.auto_btn.configure(
            text="⏸ Pausar automático",
            fg_color="#B45309",
            hover_color="#D97706",
        )
        mode_tag = "modo silencioso Nightbot" if self.config_data.owner_mode else "chat de Twitch"
        self.log(f"Envío automático iniciado ({mode_tag}, cada {self.config_data.interval_seconds}s).")

    def _send_next_now(self) -> None:
        if not self._can_send():
            messagebox.showwarning("Sin conexión", self._not_connected_message())
            return
        if not self.queue:
            if self.config_data.auto_dj:
                self._trigger_auto_dj_refill(send_after=True)
            else:
                self.log("No hay canciones en la cola.")
            return

        self._dispatch_next_song()
        if self.auto_running:
            self.next_send_at = time.time() + self.config_data.interval_seconds

    def _dispatch_next_song(self) -> None:
        if not self.queue:
            return
        song = self.queue.pop(0)
        self._save_queue()
        self._refresh_queue_ui()

        # Owner Mode: silent direct Nightbot API (ZERO Twitch chat messages!)
        if self.config_data.owner_mode:
            if song.is_auto_dj:
                self._auto_dj_sent_ids.add(song.video_id)
                self._remember_stream_song(song, is_human=False)
                self._songs_since_last_reco = 0
                self._pending_periodic_reco = False
            else:
                self._remember_stream_song(song, is_human=True)
            if self.config_data.dry_run and not self._has_nightbot_session():
                self.log(f"[SIMULACIÓN SIN CHAT] Agregaría directo a Nightbot: {song.title} ({song.url})")
                self.last_sent_song = song
                self.last_sent_time = time.time()
                self._record_history(song.video_id)
                self._after_local_song_dispatched(song)
                return

            self.last_sent_song = song
            self.last_sent_time = time.time()
            self._record_history(song.video_id)
            self._dispatch_via_nightbot_api(song)
            self._after_local_song_dispatched(song)
            return

        prefix = (self.config_data.command_prefix or "!songs request").strip()
        cmd = f"{prefix} {song.url}"

        if self.config_data.dry_run and not self.irc.is_connected:
            self.log(f"[SIMULACIÓN] Enviaría: {cmd}  ({song.title})")
        else:
            try:
                self.irc.send_chat_message(cmd)
                self.log(f"Enviado: {cmd}  ({song.title})")
            except Exception as exc:
                self.queue.insert(0, song)
                self._save_queue()
                self._refresh_queue_ui()
                self.log(f"Error al enviar: {exc}")
                return

        self.last_sent_song = song
        self.last_sent_time = time.time()
        self._record_history(song.video_id)
        if song.is_auto_dj:
            self._auto_dj_sent_ids.add(song.video_id)
            self._remember_stream_song(song, is_human=False)
            self._songs_since_last_reco = 0
            self._pending_periodic_reco = False
        else:
            self._remember_stream_song(song, is_human=True)
        self._after_local_song_dispatched(song)
        if self.config_data.sync_nightbot_queue and self.config_data.normalized_channel():
            self.after(3500, lambda: self._refresh_nightbot_async(force=True))

    def _toggle_auto_recommend(self) -> None:
        self.config_data.auto_recommend_enabled = not self.config_data.auto_recommend_enabled
        if self.config_data.auto_recommend_enabled:
            self.cfg_auto_reco.select()
        else:
            self.cfg_auto_reco.deselect()
            self._pending_periodic_reco = False
        save_config(self.config_data)
        self._update_every_n_btn()
        n = max(1, int(self.config_data.auto_recommend_every_n))
        if self.config_data.auto_recommend_enabled:
            self.log(f"✨ Auto-recomendación activada: enviará 1 canción cada {n} canciones del stream.")
        else:
            self.log("✨ Auto-recomendación periódica desactivada.")

    def _update_every_n_btn(self) -> None:
        if not hasattr(self, "every_n_btn"):
            return
        n = max(1, int(self.config_data.auto_recommend_every_n))
        enabled = bool(self.config_data.auto_recommend_enabled)
        if not enabled:
            self.every_n_btn.configure(
                text=f"○ Auto-reco cada {n} canciones: OFF",
                fg_color=ITEM_BG,
                hover_color=BTN_SECONDARY_HOVER,
                text_color=TEXT_MUTED,
            )
        elif self._busy_periodic_reco:
            self.every_n_btn.configure(
                text=f"⏳ Auto-reco cada {n}: enviando recomendación...",
                fg_color="#B45309",
                hover_color="#D97706",
                text_color="#FFFFFF",
            )
        elif self._pending_periodic_reco:
            self.every_n_btn.configure(
                text=f"● Auto-reco cada {n}: lista para enviar ({n}/{n})",
                fg_color="#16A34A",
                hover_color="#15803D",
                text_color="#FFFFFF",
            )
        else:
            count_disp = min(self._songs_since_last_reco, n)
            self.every_n_btn.configure(
                text=f"● Auto-reco cada {n} canciones: {count_disp}/{n}",
                fg_color="#16A34A",
                hover_color="#15803D",
                text_color="#FFFFFF",
            )

    def _count_stream_song_played(
        self,
        video_id: str,
        is_human: bool,
        requests_enabled: bool = True,
    ) -> None:
        if not video_id or video_id == self._last_counted_nb_video_id:
            return
        self._last_counted_nb_video_id = video_id
        if not is_human:
            # Our own recommendation started playing; do not count it toward the next trigger
            self._update_every_n_btn()
            return

        n = max(1, int(self.config_data.auto_recommend_every_n))
        self._songs_since_last_reco += 1
        if self._songs_since_last_reco >= n:
            if self.config_data.auto_recommend_enabled:
                self._songs_since_last_reco = 0
                if (
                    requests_enabled
                    and self._can_send()
                    and not self._busy_periodic_reco
                    and (time.time() - self.last_sent_time) >= AUTO_DJ_POST_SEND_GUARD
                ):
                    self._trigger_periodic_recommendation()
                else:
                    self._pending_periodic_reco = True
            else:
                self._songs_since_last_reco = n
        self._update_every_n_btn()

    def _after_local_song_dispatched(self, song: SongItem) -> None:
        # When Nightbot sync is disabled or unavailable, count locally dispatched human songs
        if not song.is_auto_dj and (
            not self.config_data.sync_nightbot_queue or self.stream_queue_state is None
        ):
            n = max(1, int(self.config_data.auto_recommend_every_n))
            self._songs_since_last_reco += 1
            if self._songs_since_last_reco >= n and self.config_data.auto_recommend_enabled:
                self._songs_since_last_reco = 0
                self._pending_periodic_reco = True
        self._update_every_n_btn()

    def _send_song_direct(self, song: SongItem, source_label: str) -> bool:
        """Send a single song directly without touching the user's local queue."""
        if not self._can_send():
            return False

        self._auto_dj_sent_ids.add(song.video_id)
        self._remember_stream_song(song, is_human=False)
        self._record_history(song.video_id)

        if self.config_data.owner_mode:
            self.last_sent_song = song
            self.last_sent_time = time.time()
            if self.config_data.dry_run and not self._has_nightbot_session():
                self.log(f"[SIMULACIÓN SIN CHAT] {source_label}: {song.title} ({song.url})")
                return True
            self.log(f"🔇 {source_label}: {song.title}")
            self._dispatch_via_nightbot_api(song)
            return True

        prefix = (self.config_data.command_prefix or "!songs request").strip()
        cmd = f"{prefix} {song.url}"
        if self.config_data.dry_run and not self.irc.is_connected:
            self.log(f"[SIMULACIÓN] {source_label}: {cmd} ({song.title})")
        else:
            try:
                self.irc.send_chat_message(cmd)
                self.log(f"{source_label}: {song.title} ({cmd})")
            except Exception as exc:
                self.log(f"⚠️ Error enviando recomendación automática: {exc}")
                return False

        self.last_sent_song = song
        self.last_sent_time = time.time()
        if self.config_data.sync_nightbot_queue and self.config_data.normalized_channel():
            self.after(3500, lambda: self._refresh_nightbot_async(force=True))
        return True

    def _trigger_periodic_recommendation(self) -> None:
        if self._busy_periodic_reco or not self.config_data.auto_recommend_enabled:
            return
        if not self._can_send():
            self._pending_periodic_reco = True
            self._update_every_n_btn()
            return

        self._pending_periodic_reco = False
        self._busy_periodic_reco = True
        self._update_every_n_btn()

        n = max(1, int(self.config_data.auto_recommend_every_n))
        seeds = self._get_stream_seed_songs(max_seeds=4)
        excludes = self._all_known_ids()
        self.log(f"✨ Pasaron {n} canciones — buscando 1 recomendación basada en el stream...")

        def worker() -> None:
            try:
                if seeds:
                    picks = self.yt.recommend_from_history(
                        seeds,
                        limit=3,
                        max_duration_seconds=self._max_duration_seconds(),
                        exclude_ids=excludes,
                        avoid_live_versions=self.config_data.avoid_live_versions,
                        max_seeds=3,
                    )
                else:
                    picks = self.yt.recommend_by_mood(
                        "Sorpréndeme",
                        limit=1,
                        max_duration_seconds=self._max_duration_seconds(),
                        exclude_ids=excludes,
                        avoid_live_versions=self.config_data.avoid_live_versions,
                    )

                def finish() -> None:
                    self._busy_periodic_reco = False
                    if not self.config_data.auto_recommend_enabled:
                        self._update_every_n_btn()
                        return
                    if not picks:
                        self.log("✨ No se encontró una recomendación nueva esta vez.")
                        self._update_every_n_btn()
                        return
                    pick = SongItem(
                        video_id=picks[0].video_id,
                        title=picks[0].title,
                        channel=picks[0].channel,
                        duration=picks[0].duration,
                        url=picks[0].url,
                        is_auto_dj=True,
                    )
                    self._send_song_direct(
                        pick,
                        source_label=f"✨ Recomendación automática (cada {n} canciones)",
                    )
                    self._update_every_n_btn()

                self.after(0, finish)
            except Exception as exc:
                def on_err() -> None:
                    self._busy_periodic_reco = False
                    self.log(f"⚠️ Error buscando recomendación automática: {exc}")
                    self._update_every_n_btn()

                self.after(0, on_err)

        threading.Thread(target=worker, daemon=True).start()

    def _dispatch_via_nightbot_api(self, song: SongItem) -> None:
        """Send song directly to Nightbot queue on a background thread with automatic token refresh."""
        cfg = self.config_data
        token = cfg.nightbot_access_token
        refresh_tok = cfg.nightbot_refresh_token
        client_id = cfg.nightbot_client_id
        client_secret = cfg.nightbot_client_secret
        expires_at = cfg.nightbot_token_expires_at

        def worker() -> None:
            nonlocal token
            try:
                # Auto-refresh proactively if token is expired or near expiration
                if (
                    expires_at > 0
                    and time.time() >= expires_at
                    and refresh_tok
                    and client_id
                    and client_secret
                ):
                    bundle = self.nightbot.refresh_access_token(client_id, client_secret, refresh_tok)
                    token = bundle.access_token
                    self.after(0, self._store_refreshed_nightbot_token, bundle)

                try:
                    self.nightbot.add_song_to_queue(song.url, token)
                except NightbotAPIError as api_err:
                    if api_err.status_code == 401 and refresh_tok and client_id and client_secret:
                        bundle = self.nightbot.refresh_access_token(client_id, client_secret, refresh_tok)
                        token = bundle.access_token
                        self.after(0, self._store_refreshed_nightbot_token, bundle)
                        self.nightbot.add_song_to_queue(song.url, token)
                    else:
                        raise

                self.after(0, self.log, f"🔇 [Directo a Nightbot] Agregada sin chat: {song.title}")
                if self.config_data.sync_nightbot_queue and self.config_data.normalized_channel():
                    self.after(1500, lambda: self._refresh_nightbot_async(force=True))
            except NightbotAPIError as api_err:
                if api_err.status_code == 401:
                    self.after(
                        0,
                        self.log,
                        "⚠️ Tu sesión de Nightbot expiró. Vuelve a iniciar sesión en ⚙️ Configuración.",
                    )
                else:
                    self.after(0, self.log, f"⚠️ Nightbot rechazó '{song.title}': {api_err}")
            except Exception as exc:
                # Put song back at front on network error
                def requeue() -> None:
                    self.queue.insert(0, song)
                    self._save_queue()
                    self._refresh_queue_ui()
                    self.log(f"⚠️ Error de red enviando a Nightbot (se reintentará): {exc}")

                self.after(0, requeue)

        threading.Thread(target=worker, daemon=True).start()

    def _store_refreshed_nightbot_token(self, bundle: NightbotTokenBundle) -> None:
        self.config_data.nightbot_access_token = bundle.access_token
        self.config_data.nightbot_refresh_token = bundle.refresh_token
        self.config_data.nightbot_token_expires_at = bundle.expires_at
        save_config(self.config_data)
        self.log("🔄 Token de Nightbot renovado automáticamente.")

    def _handle_bot_feedback(self, kind: str, text: str) -> None:
        if kind == "success":
            self.log(f"✅ Bot confirmó: {text}")
            return

        if kind == "reject":
            self.log(f"⚠️ Bot rechazó la canción (se omite): {text}")
            return

        if kind == "retry":
            self.log(f"⏳ Bot indicó límite/cooldown: {text}")
            if (
                self.last_sent_song is not None
                and self._retry_requeued_for_ts != self.last_sent_time
                and (time.time() - self.last_sent_time) <= 25.0
            ):
                self._retry_requeued_for_ts = self.last_sent_time
                if not any(s.video_id == self.last_sent_song.video_id for s in self.queue):
                    self.queue.insert(0, self.last_sent_song)
                    self._save_queue()
                    self._refresh_queue_ui()
                delay = max(15, int(self.config_data.retry_delay_seconds))
                if self.auto_running:
                    self.next_send_at = time.time() + delay
                self.log(
                    f"↩️ '{self.last_sent_song.title}' regresó al inicio de la cola. Reintento en {delay}s."
                )

    def _trigger_auto_dj_refill(self, send_after: bool = False) -> None:
        if self._busy_refill:
            return
        self._busy_refill = True
        self._last_auto_dj_attempt = time.time()
        token = self._auto_dj_token
        self.log("🤖 Auto-DJ: cola sin canciones en espera, preparando 1 sugerencia según el stream...")

        seeds = self._get_stream_seed_songs(max_seeds=4)
        excludes = self._all_known_ids()

        def worker() -> None:
            try:
                if seeds:
                    picks = self.yt.recommend_from_history(
                        seeds,
                        limit=3,
                        max_duration_seconds=self._max_duration_seconds(),
                        exclude_ids=excludes,
                        avoid_live_versions=self.config_data.avoid_live_versions,
                        max_seeds=3,
                    )
                else:
                    picks = self.yt.recommend_by_mood(
                        "Sorpréndeme",
                        limit=1,
                        max_duration_seconds=self._max_duration_seconds(),
                        exclude_ids=excludes,
                        avoid_live_versions=self.config_data.avoid_live_versions,
                    )

                def finish() -> None:
                    self._busy_refill = False
                    if token != self._auto_dj_token:
                        return
                    if not send_after:
                        if (not self.auto_running and not self.config_data.auto_dj) or self.queue:
                            return
                        if (
                            self.config_data.sync_nightbot_queue
                            and self.stream_queue_state is not None
                            and len(self.stream_queue_state.upcoming) > 0
                        ):
                            return
                    if not picks:
                        self.log("🤖 Auto-DJ no encontró una canción nueva.")
                        return

                    pick = picks[0]
                    if self._add_to_queue(pick, silent=True, from_auto_dj=True):
                        basis = (
                            f"según {len(seeds[:3])} canciones del stream"
                            if seeds
                            else "modo aleatorio"
                        )
                        self.log(
                            f"🤖 Auto-DJ preparó 1 sugerencia ({basis}): {pick.title} (tu canción tiene prioridad)."
                        )
                    if send_after and self.queue:
                        self._dispatch_next_song()
                        self._auto_dj_send_at = None
                        if self.auto_running:
                            self.next_send_at = time.time() + max(15, int(self.config_data.interval_seconds))

                self.after(0, finish)
            except Exception as exc:
                self.after(0, self.log, f"🤖 Error en Auto-DJ: {exc}")
                self.after(0, lambda: setattr(self, "_busy_refill", False))

        threading.Thread(target=worker, daemon=True).start()

    def _tick_auto_dj(self, now: float) -> None:
        """Keep music playing independently whenever Auto-DJ is enabled and connected."""
        if self.config_data.sync_nightbot_queue:
            if self.stream_queue_state is None:
                self._set_timer_display("📻 Auto-DJ consultando cola de Nightbot...", WARN_AMBER)
                if not self._nightbot_fetching:
                    self._refresh_nightbot_async()
                return

            nb = self.stream_queue_state
            if not nb.requests_enabled:
                self._auto_dj_send_at = None
                self._clear_pending_auto_dj_song()
                self._set_timer_display("⚠️ Pedidos desactivados en Nightbot", DANGER_RED)
                return

            if len(nb.upcoming) > 0:
                cleared = self._clear_pending_auto_dj_song()
                if self._auto_dj_send_at is not None or cleared:
                    self._auto_dj_token += 1
                    self._auto_dj_send_at = None
                self._set_timer_display(
                    f"🤖 Auto-DJ vigilando • Stream: {len(nb.upcoming)} en espera",
                    SUCCESS_GREEN,
                )
                return

            # Stream's upcoming queue is EMPTY (0 upcoming)!
            since_send = now - self.last_sent_time
            if since_send < AUTO_DJ_POST_SEND_GUARD:
                wait_s = max(1, int(AUTO_DJ_POST_SEND_GUARD - since_send))
                self._auto_dj_send_at = None
                self._set_timer_display(f"📻 Verificando cola del stream... ({wait_s}s)", WARN_AMBER)
                return

            # Compute exact remaining seconds on the currently playing Nightbot track
            song_rem = nb.current_song.remaining_seconds(now) if nb.current_song else 0.0

            if song_rem is None:
                # Track duration unknown -> fallback to 10s priority window
                if self._auto_dj_send_at is None:
                    self._auto_dj_send_at = now + AUTO_DJ_LEAD_SECONDS
                time_to_send = max(0.0, self._auto_dj_send_at - now)
                should_prefetch = time_to_send <= AUTO_DJ_LEAD_SECONDS
                should_send = time_to_send <= 0.0
                status_prefix = "🤖 Stream sin cola"
            else:
                # Zero-silence exact timing:
                # - Prefetch 1 suggestion when <= 22s remain in current song
                # - Send 10s BEFORE current song finishes (or IMMEDIATELY if silent / <= 10s left!)
                self._auto_dj_send_at = None
                time_to_send = max(0.0, song_rem - AUTO_DJ_LEAD_SECONDS)
                should_prefetch = song_rem <= AUTO_DJ_PREFETCH_SECONDS
                should_send = song_rem <= AUTO_DJ_LEAD_SECONDS
                rem_m, rem_s = divmod(int(song_rem), 60)
                status_prefix = (
                    "🤖 Sin música sonando"
                    if nb.current_song is None
                    else f"🤖 Faltan {rem_m}:{rem_s:02d} de canción"
                )

            if should_send:
                if self.queue:
                    self._dispatch_next_song()
                    self._auto_dj_send_at = None
                    self.next_send_at = time.time() + max(15, int(self.config_data.interval_seconds))
                else:
                    if not self._busy_refill and (now - self._last_auto_dj_attempt >= 6.0):
                        self._trigger_auto_dj_refill(send_after=True)
                    self._set_timer_display(
                        f"{status_prefix} • Enviando 1 canción ahora...",
                        WARN_AMBER,
                    )
            elif should_prefetch:
                wait_s = max(1, int(time_to_send))
                if not self.queue:
                    if not self._busy_refill and (now - self._last_auto_dj_attempt >= 6.0):
                        self._trigger_auto_dj_refill(send_after=False)
                    self._set_timer_display(
                        f"{status_prefix} • Auto-DJ preparará 1 en {wait_s}s",
                        WARN_AMBER,
                    )
                elif self.queue[0].is_auto_dj:
                    self._set_timer_display(
                        f"{status_prefix} • Auto-DJ enviará en {wait_s}s (tu canción la reemplaza)",
                        WARN_AMBER,
                    )
                else:
                    self._set_timer_display(
                        f"⭐ {status_prefix} • Tu canción se enviará en {wait_s}s",
                        SUCCESS_GREEN,
                    )
            else:
                # Plenty of time left in the current song: let user & viewers request freely!
                wait_m, wait_s = divmod(int(time_to_send), 60)
                if self.queue and not self.queue[0].is_auto_dj:
                    self._set_timer_display(
                        f"⭐ {status_prefix} • Tu canción entrará en {wait_m}:{wait_s:02d}",
                        SUCCESS_GREEN,
                    )
                else:
                    self._set_timer_display(
                        f"{status_prefix} • Auto-DJ en {wait_m}:{wait_s:02d} (tienes prioridad)",
                        SUCCESS_GREEN,
                    )
            return

        # Timer-only Auto-DJ fallback (when Nightbot sync is disabled)
        if self.next_send_at is None:
            self.next_send_at = now + max(15, int(self.config_data.interval_seconds))
        remaining = max(0, int(self.next_send_at - now))
        mins, secs = divmod(remaining, 60)

        if not self.queue:
            if remaining <= AUTO_DJ_LEAD_SECONDS:
                if not self._busy_refill and (now - self._last_auto_dj_attempt >= 8.0):
                    self._trigger_auto_dj_refill(send_after=(remaining == 0))
                self._set_timer_display(
                    f"🤖 Auto-DJ en {mins:02d}:{secs:02d} (preparando 1 sugerencia...)",
                    WARN_AMBER,
                )
            else:
                self._set_timer_display(
                    f"⏱ Auto-DJ en {mins:02d}:{secs:02d} (agrega una canción para prioridad)",
                    WARN_AMBER,
                )
        else:
            if now >= self.next_send_at:
                self._dispatch_next_song()
                self.next_send_at = time.time() + max(15, int(self.config_data.interval_seconds))
            else:
                self._set_timer_display(
                    f"🤖 Auto-DJ enviará en {mins:02d}:{secs:02d} (agrega una para reemplazar)",
                    WARN_AMBER,
                )

    def _tick_scheduler(self) -> None:
        try:
            now = time.time()
            auto_dj_watching = self.config_data.auto_dj and self._can_send()
            periodic_reco_watching = self.config_data.auto_recommend_enabled and self._can_send()

            # Adaptive Nightbot polling (5s when stream queue is empty & ending soon, 12s active, 25s idle)
            if self.config_data.sync_nightbot_queue and self.config_data.normalized_channel():
                is_minimized = self.state() == "iconic"
                active_watch = self.auto_running or auto_dj_watching or periodic_reco_watching
                if active_watch or not is_minimized:
                    urgent = False
                    if active_watch and self.stream_queue_state is not None and len(self.stream_queue_state.upcoming) == 0:
                        cur = self.stream_queue_state.current_song
                        rem = cur.remaining_seconds(now) if cur else 0.0
                        urgent = rem is None or rem <= 35.0
                    poll_every = (
                        NIGHTBOT_POLL_FAST
                        if urgent
                        else (NIGHTBOT_POLL_ACTIVE if active_watch else NIGHTBOT_POLL_IDLE)
                    )
                    if not self._nightbot_fetching and (now - self._last_nightbot_poll >= poll_every):
                        self._refresh_nightbot_async()

            # Auto-refresh live Twitch stream status + chat modes every 30s while visible
            if (
                self.config_data.oauth_token.strip()
                and self.config_data.normalized_channel()
                and self.state() != "iconic"
                and not self._live_status_fetching
                and (now - self._last_live_status_poll >= 30.0)
            ):
                self._refresh_live_status_async(announce=False)
                self._refresh_chat_modes_async(announce=False)
                if self.config_data.owner_mode and self._has_nightbot_session():
                    self._refresh_owner_nightbot_volume_async()

            # Dispatch pending periodic recommendation (every N songs) as soon as ready
            if (
                self._pending_periodic_reco
                and self.config_data.auto_recommend_enabled
                and not self._busy_periodic_reco
                and self._can_send()
                and (now - self.last_sent_time) >= AUTO_DJ_POST_SEND_GUARD
            ):
                nb_ok = (
                    not self.config_data.sync_nightbot_queue
                    or self.stream_queue_state is None
                    or self.stream_queue_state.requests_enabled
                )
                if nb_ok:
                    self._trigger_periodic_recommendation()

            if self.auto_running:
                if not self._can_send():
                    self.auto_running = False
                    self.next_send_at = None
                    self._auto_dj_send_at = None
                    self._auto_dj_token += 1
                    self.auto_btn.configure(
                        text="▶ Iniciar automático",
                        fg_color=TWITCH_PURPLE,
                        hover_color=TWITCH_PURPLE_HOVER,
                    )
                    self._set_timer_display("Pausado (desconectado)", DANGER_RED)
                    self.log("Automático pausado porque se perdió la conexión.")
                else:
                    has_user_songs = any(not s.is_auto_dj for s in self.queue)
                    if has_user_songs:
                        self._auto_dj_send_at = None
                        if self.next_send_at is None or now >= self.next_send_at:
                            self._dispatch_next_song()
                            self.next_send_at = time.time() + max(15, int(self.config_data.interval_seconds))

                        remaining = max(0, int((self.next_send_at or now) - time.time()))
                        mins, secs = divmod(remaining, 60)
                        self._set_timer_display(f"⏱ Próximo pedido en: {mins:02d}:{secs:02d}", SUCCESS_GREEN)
                    elif self.config_data.auto_dj:
                        self._tick_auto_dj(now)
                    else:
                        self._set_timer_display("Esperando canciones en la cola...", WARN_AMBER)
            elif self.config_data.auto_dj:
                # Auto-DJ works independently even when "Iniciar automático" is stopped!
                if self._can_send():
                    self._tick_auto_dj(now)
                else:
                    self._auto_dj_send_at = None
                    self._set_timer_display("🤖 Auto-DJ en espera (conéctate primero)", TEXT_MUTED)
            else:
                self._auto_dj_send_at = None
                self._set_timer_display("Automático detenido", TEXT_MUTED)
        finally:
            self.after(SCHEDULER_TICK_MS, self._tick_scheduler)

    def _on_close(self) -> None:
        self._save_queue()
        self.mobile_bridge.stop()
        self.preview.shutdown()
        self.irc.disconnect()
        self.destroy()

    # ------------------------------------------------------------------
    # Mobile PWA QR & Local Wi-Fi Bridge
    # ------------------------------------------------------------------
    def _open_mini_stream_window(self) -> None:
        ch = self.config_data.normalized_channel()
        if not ch:
            messagebox.showinfo("Sin canal", "Configura primero el canal de Twitch en ⚙️ Configuración.")
            return
        player_url = f"https://player.twitch.tv/?channel={ch}&parent=twitch.tv&muted=false"
        candidates = [
            Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
            Path(os.environ.get("ProgramFiles", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
            Path(os.environ.get("ProgramFiles", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(os.environ.get("ProgramFiles(x86)", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        ]
        for exe in candidates:
            if exe.exists():
                try:
                    subprocess.Popen(
                        [str(exe), f"--app={player_url}", "--window-size=480,300"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    self.log(f"📺 Mini Stream abierto para #{ch}.")
                    return
                except Exception:
                    pass
        webbrowser.open(f"https://www.twitch.tv/{ch}")

    def _copy_text_with_toast(self, text: str, label: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(text)
        self.log(f"📋 {label}: {text}")

    def _toggle_creds_qr(self) -> None:
        if self._creds_qr_visible:
            self._hide_creds_qr()
            return

        if not self.config_data.normalized_channel() or not self.config_data.oauth_token.strip():
            messagebox.showinfo(
                "Faltan credenciales",
                "Primero guarda tu canal, usuario y token OAuth de Twitch en ⚙️ Configuración.",
            )
            return

        pc_url = self.mobile_bridge.local_url() if self.mobile_bridge.is_running else ""
        qr_url = build_credentials_qr_url(
            channel=self.config_data.channel,
            username=self.config_data.username,
            oauth_token=self.config_data.oauth_token,
            command_prefix=self.config_data.command_prefix,
            pc_url=pc_url,
            auto_dj=self.config_data.auto_dj,
            auto_recommend_enabled=self.config_data.auto_recommend_enabled,
            auto_recommend_every_n=self.config_data.auto_recommend_every_n,
            interval_seconds=self.config_data.interval_seconds,
            max_song_duration_minutes=self.config_data.max_song_duration_minutes,
            avoid_live_versions=self.config_data.avoid_live_versions,
        )
        self.qr_creds_hidden_lbl.place_forget()
        self.qr_creds_wrap.configure(fg_color="#FFFFFF")
        self.qr_creds_canvas.pack(padx=4, pady=4)
        render_qr_to_canvas(self.qr_creds_canvas, qr_url, size=180)
        self._creds_qr_visible = True
        self.toggle_creds_qr_btn.configure(
            text="🙈 Ocultar QR ahora",
            fg_color=BTN_SECONDARY,
            hover_color=BTN_SECONDARY_HOVER,
        )
        if self._creds_qr_hide_job is not None:
            try:
                self.after_cancel(self._creds_qr_hide_job)
            except Exception:
                pass
        self._creds_qr_hide_job = self.after(60000, self._hide_creds_qr)

    def _hide_creds_qr(self) -> None:
        self._creds_qr_visible = False
        if self._creds_qr_hide_job is not None:
            try:
                self.after_cancel(self._creds_qr_hide_job)
            except Exception:
                pass
            self._creds_qr_hide_job = None
        self.qr_creds_canvas.delete("all")
        self.qr_creds_canvas.pack_forget()
        self.qr_creds_wrap.configure(fg_color="#12121A")
        self.qr_creds_hidden_lbl.place(relx=0.5, rely=0.5, anchor="center")
        self.toggle_creds_qr_btn.configure(
            text="👁️ Mostrar QR de configuración",
            fg_color="#991B1B",
            hover_color="#B91C1C",
        )

    def _toggle_mobile_wifi_server(self) -> None:
        if self.mobile_bridge.is_running:
            self.mobile_bridge.stop()
            self.qr_wifi_canvas.delete("all")
            self.qr_wifi_canvas.pack_forget()
            self.qr_wifi_wrap.configure(fg_color="#12121A")
            self.qr_wifi_placeholder.place(relx=0.5, rely=0.5, anchor="center")
            self.wifi_toggle_btn.configure(
                text="○ Servidor Wi-Fi: OFF",
                fg_color=ITEM_BG,
                hover_color=BTN_SECONDARY_HOVER,
                text_color=TEXT_MUTED,
            )
            self.wifi_url_lbl.configure(text="Servidor apagado", text_color=TEXT_MUTED)
            self.log("📱 Servidor Wi-Fi móvil detenido.")
            return

        try:
            url = self.mobile_bridge.start()
        except Exception as exc:
            messagebox.showerror("Error servidor Wi-Fi", f"No se pudo iniciar el servidor local:\n{exc}")
            return

        self.qr_wifi_placeholder.place_forget()
        self.qr_wifi_wrap.configure(fg_color="#FFFFFF")
        self.qr_wifi_canvas.pack(padx=4, pady=4)
        render_qr_to_canvas(self.qr_wifi_canvas, url, size=164)
        self.wifi_toggle_btn.configure(
            text="● Servidor Wi-Fi: ON",
            fg_color="#16A34A",
            hover_color="#15803D",
            text_color="#FFFFFF",
        )
        self.wifi_url_lbl.configure(text=f"● Activo: {url}", text_color="#86EFAC")
        self.log(f"📱 Control remoto Wi-Fi activo en: {url}")

    def _handle_mobile_api(self, method: str, path: str, data: dict) -> tuple[int, dict]:
        """Thread-safe API backing the local Wi-Fi Android remote control."""
        if method == "GET" and path == "/api/state":
            nb = self.stream_queue_state
            nb_dict = None
            if nb is not None:
                nb_dict = {
                    "requests_enabled": nb.requests_enabled,
                    "current_song": (
                        {
                            "video_id": nb.current_song.video_id,
                            "title": nb.current_song.title,
                            "artist": nb.current_song.artist,
                            "duration": nb.current_song.duration,
                            "requester": nb.current_song.requester,
                            "item_id": nb.current_song.item_id,
                        }
                        if nb.current_song
                        else None
                    ),
                    "upcoming": [
                        {
                            "video_id": t.video_id,
                            "title": t.title,
                            "artist": t.artist,
                            "duration": t.duration,
                            "requester": t.requester,
                            "item_id": t.item_id,
                        }
                        for t in list(nb.upcoming)
                    ],
                }
            return 200, {
                "channel": self.config_data.normalized_channel(),
                "connected": self._can_send(),
                "is_mod": self._is_mod_enabled(),
                "live_status": dict(self._live_status_data),
                "nb_volume": self._nb_volume,
                "nightbot": nb_dict,
                "queue": [s.to_dict() for s in list(self.queue)],
                "auto_running": self.auto_running,
                "auto_dj": bool(self.config_data.auto_dj),
                "auto_reco_enabled": bool(self.config_data.auto_recommend_enabled),
                "songs_since_reco": int(self._songs_since_last_reco),
                "auto_reco_n": int(self.config_data.auto_recommend_every_n),
                "chat_modes": dict(self._chat_mode_state),
                "recent_chatters": list(self._recent_chatters)[:6],
                "recent_chat": list(self._recent_chat_lines)[-35:],
            }

        if method == "GET" and path == "/api/search":
            q = str(data.get("q") or "").strip()
            if not q:
                return 200, {"songs": []}
            songs = self.yt.search_or_load(
                q,
                limit=8,
                max_duration_seconds=self._max_duration_seconds(),
                avoid_live_versions=self.config_data.avoid_live_versions,
            )
            return 200, {"songs": [s.to_dict() for s in songs]}

        if method == "GET" and path == "/api/recommend":
            seeds = self._get_stream_seed_songs(max_seeds=4)
            excludes = self._all_known_ids()
            if seeds:
                songs = self.yt.recommend_from_history(
                    seeds,
                    limit=8,
                    max_duration_seconds=self._max_duration_seconds(),
                    exclude_ids=excludes,
                    avoid_live_versions=self.config_data.avoid_live_versions,
                    max_seeds=3,
                )
            else:
                songs = self.yt.recommend_by_mood(
                    "Sorpréndeme",
                    limit=8,
                    max_duration_seconds=self._max_duration_seconds(),
                    exclude_ids=excludes,
                    avoid_live_versions=self.config_data.avoid_live_versions,
                )
            return 200, {"songs": [s.to_dict() for s in songs]}

        if method == "POST" and path == "/api/queue/add":
            raw_song = data.get("song") or {}
            song = SongItem.from_dict(raw_song)
            if not song.url:
                return 400, {"error": "Canción inválida."}
            send_now = bool(data.get("send_now"))
            if send_now:
                self.after(0, lambda s=song: self._send_song_direct(s, source_label="📱 Pedido desde celular"))
            else:
                self.after(0, lambda s=song: self._add_to_queue(s))
            return 200, {"ok": True}

        if method == "POST" and path == "/api/queue/remove":
            idx = int(data.get("index", -1))
            self.after(0, lambda i=idx: self._remove_from_queue(i))
            return 200, {"ok": True}

        if method == "POST" and path == "/api/queue/send_next":
            self.after(0, self._send_next_now)
            return 200, {"ok": True}

        if method == "POST" and path == "/api/toggle/auto":
            self.after(0, self._toggle_auto)
            return 200, {"ok": True}

        if method == "POST" and path == "/api/toggle/auto_reco":
            self.after(0, self._toggle_auto_recommend)
            return 200, {"ok": True}

        if method == "POST" and path == "/api/nightbot/action":
            action = str(data.get("action") or "").strip()
            arg = str(data.get("arg") or "").strip()
            item_id = str(data.get("item_id") or "").strip()
            if action == "query_volume":
                self.after(0, self._query_nightbot_volume)
            elif action == "volume" and arg.isdigit():
                vol = max(0, min(100, int(arg)))
                self.after(0, lambda v=vol: (
                    self._send_mod_command("volume", arg=str(v), label=f"📱 Volumen {v}%"),
                    self._set_nightbot_volume_ui(v),
                ))
            elif action in ("play", "pause", "skip", "save", "promote", "delete"):
                self.after(0, lambda a=action, ar=arg, iid=item_id: self._send_mod_command(a, arg=ar, item_id=iid, label=f"📱 {a}"))
            else:
                return 400, {"error": f"Acción desconocida: {action}"}
            return 200, {"ok": True}

        if method == "POST" and path == "/api/mod/action":
            action = str(data.get("action") or "").strip()
            token = self.config_data.oauth_token.strip()
            channel = self.config_data.normalized_channel()
            if action == "chat_cmd":
                txt = str(data.get("text") or "").strip()
                if txt:
                    self.after(0, lambda t=txt: self._send_raw_chat_cmd(t, ""))
                return 200, {"ok": True}
            if action == "permit":
                target = str(data.get("target") or "").strip().lstrip("@")
                if not target:
                    return 400, {"error": "Falta usuario."}
                self.after(0, lambda t=target: self._send_raw_chat_cmd("!permit", t))
                return 200, {"ok": True}
            if not token or not channel:
                return 400, {"error": "Falta canal o token de Twitch en la PC."}
            if action in ("timeout", "ban"):
                target = str(data.get("target") or "").strip().lstrip("@")
                dur = int(data.get("duration") or 0) if action == "timeout" else None
                reason = str(data.get("reason") or "")
                self.helix.timeout_or_ban(token, channel, target, dur, reason)
                self.after(0, self.log, f"📱🛡️ [{action}] @{target}")
                return 200, {"ok": True}
            if action == "unban":
                target = str(data.get("target") or "").strip().lstrip("@")
                self.helix.unban(token, channel, target)
                self.after(0, self.log, f"📱🛡️ Desbaneado @{target}")
                return 200, {"ok": True}
            if action == "clear_chat":
                self.helix.clear_chat(token, channel)
                self.after(0, self.log, "📱🛡️ Chat limpiado desde celular")
                return 200, {"ok": True}
            if action == "chat_mode":
                settings = data.get("settings") or {}
                res = self.helix.update_chat_settings(token, channel, settings)
                applied = (res.get("data") or [{}])[0] or settings
                self.after(0, lambda a=applied: self._apply_chat_mode_state(a, None, announce=False))
                return 200, {"ok": True}
            if action == "shield":
                is_active = bool(data.get("is_active"))
                self.helix.set_shield_mode(token, channel, is_active)
                self.after(0, lambda act=is_active: self._apply_chat_mode_state(None, act, announce=False))
                return 200, {"ok": True}
            if action == "announce":
                msg = str(data.get("message") or "").strip()
                if not msg:
                    return 400, {"error": "Mensaje vacío."}
                self.helix.send_announcement(token, channel, msg, color="purple")
                self.after(0, self.log, f"📱📢 Anuncio: {msg}")
                return 200, {"ok": True}
            return 400, {"error": f"Acción de mod desconocida: {action}"}

        return 404, {"error": "Ruta no encontrada"}

    # ------------------------------------------------------------------
    # Auto-Update (GitHub Releases)
    # ------------------------------------------------------------------
    def _check_updates_async(self, manual: bool = False) -> None:
        if self._checking_updates:
            return
        self._checking_updates = True
        if manual:
            self.check_update_btn.configure(state="disabled", text="Buscando...")

        def worker() -> None:
            try:
                info = check_for_updates()
                self.after(0, self._on_update_check_done, info, manual, None)
            except Exception as exc:
                self.after(0, self._on_update_check_done, None, manual, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _on_update_check_done(
        self,
        info: UpdateInfo | None,
        manual: bool,
        error: str | None,
    ) -> None:
        self._checking_updates = False
        self.check_update_btn.configure(
            state="normal",
            text=f"🔄 Buscar actualizaciones (v{APP_VERSION})",
        )
        if error:
            if manual:
                self.log(f"⚠️ No se pudo comprobar actualizaciones: {error}")
                messagebox.showwarning(
                    "Actualizaciones",
                    f"No se pudo conectar con GitHub para buscar actualizaciones:\n{error}",
                )
            return

        if info is None:
            if manual:
                self.log(f"✅ Ya tienes la última versión (v{APP_VERSION}).")
                messagebox.showinfo(
                    "Actualizado",
                    f"Ya tienes la versión más reciente (v{APP_VERSION}).",
                )
            return

        self._available_update = info
        self.update_btn.configure(text=f"⬇ Actualizar v{info.latest_version}")
        self.update_btn.grid(row=0, column=2, padx=6, pady=13, sticky="e")
        self.log(f"🆕 Nueva versión disponible en GitHub: v{info.latest_version}")
        if manual:
            self._open_update_dialog()

    def _open_update_dialog(self) -> None:
        info = self._available_update
        if info is None:
            self._check_updates_async(manual=True)
            return

        win = ctk.CTkToplevel(self)
        win.title(f"Actualización disponible — v{info.latest_version}")
        win.geometry("480x320")
        win.configure(fg_color=APP_BG)
        win.transient(self)
        win.grab_set()

        ctk.CTkLabel(
            win,
            text=f"🆕 Nueva versión disponible: v{info.latest_version}",
            font=self.f_h2,
            text_color=SUCCESS_GREEN,
            anchor="w",
        ).pack(fill="x", padx=16, pady=(14, 4))

        ctk.CTkLabel(
            win,
            text=f"Versión actual: v{APP_VERSION}",
            font=self.f_reg_11,
            text_color=TEXT_MUTED,
            anchor="w",
        ).pack(fill="x", padx=16, pady=(0, 8))

        notes_box = ctk.CTkTextbox(win, wrap="word", font=self.f_reg_12, fg_color=PANEL_BG, height=130)
        notes_box.pack(fill="both", expand=True, padx=16, pady=(0, 10))
        notes_box.insert("1.0", info.notes)
        notes_box.configure(state="disabled")

        progress_lbl = ctk.CTkLabel(win, text="", font=self.f_reg_11, text_color=TEXT_MUTED)
        progress_lbl.pack(fill="x", padx=16)

        progress_bar = ctk.CTkProgressBar(win, progress_color=TWITCH_PURPLE)
        progress_bar.set(0)

        btn_row = ctk.CTkFrame(win, fg_color="transparent")
        btn_row.pack(fill="x", padx=16, pady=(6, 14))

        def start_download() -> None:
            if not is_frozen_exe() or not info.download_url:
                webbrowser.open(info.release_url)
                win.destroy()
                return

            install_btn.configure(state="disabled", text="Descargando...")
            progress_bar.pack(fill="x", padx=16, pady=(2, 6))
            progress_lbl.configure(text="Descargando nueva versión...")

            def dl_worker() -> None:
                try:
                    download_and_launch_updater(
                        info,
                        on_progress=lambda pct: self.after(
                            0,
                            lambda p=pct: (
                                progress_bar.set(p / 100.0),
                                progress_lbl.configure(text=f"Descargando... {p}%"),
                            ),
                        ),
                    )
                    self.after(0, lambda: progress_lbl.configure(text="Instalando y reiniciando..."))
                    self.after(400, self._on_close)
                except Exception as exc:
                    self.after(
                        0,
                        lambda e=exc: (
                            install_btn.configure(state="normal", text="⬇ Descargar e instalar"),
                            progress_lbl.configure(text=f"Error: {e}", text_color=DANGER_RED),
                        ),
                    )

            threading.Thread(target=dl_worker, daemon=True).start()

        btn_text = (
            "⬇ Descargar e instalar ahora"
            if (is_frozen_exe() and info.download_url)
            else "🌐 Abrir descarga en GitHub"
        )
        install_btn = ctk.CTkButton(
            btn_row,
            text=btn_text,
            fg_color=TWITCH_PURPLE,
            hover_color=TWITCH_PURPLE_HOVER,
            font=self.f_bold_12,
            command=start_download,
        )
        install_btn.pack(side="left")

        ctk.CTkButton(
            btn_row,
            text="Más tarde",
            fg_color=BTN_SECONDARY,
            hover_color=BTN_SECONDARY_HOVER,
            font=self.f_reg_12,
            command=win.destroy,
        ).pack(side="right")
