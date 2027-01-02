import 'dart:async';
import 'dart:convert';
import 'package:audioplayers/audioplayers.dart';
import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'models.dart';
import 'music_discovery_service.dart';
import 'native_bridge.dart';
import 'nightbot_service.dart';
import 'twitch_helix_service.dart';
import 'twitch_irc_service.dart';

class AppController extends ChangeNotifier {
  static const _settingsKey = 'nb_settings_v2';
  static const _queueKey = 'nb_queue_v2';
  static const _historyKey = 'nb_history_v2';

  final NativeBridge native = NativeBridge();
  final TwitchHelixService helix = TwitchHelixService();
  final NightbotService nightbot = NightbotService();
  final MusicDiscoveryService discovery = MusicDiscoveryService();
  final AudioPlayer _previewPlayer = AudioPlayer();
  late final TwitchIrcService irc;

  AppSettings settings = AppSettings();
  TokenInfo? tokenInfo;
  String? tokenError;
  bool ircConnected = false;
  String ircStatus = 'Sin conectar';
  bool isMod = false;

  NightbotQueueState? nightbotState;
  int? nightbotVolume;
  LiveStreamStatus liveStatus = const LiveStreamStatus();
  ChatModesState chatModes = ChatModesState();

  final List<SongItem> localQueue = [];
  final List<String> streamHistory = [];
  final Set<String> _playedKeys = {};
  final Set<String> _autoSentKeys = {};

  final List<ChatLine> chatLines = [];
  final List<String> recentChatters = [];

  List<SongItem> searchResults = [];
  bool searching = false;
  String searchMessage = '';
  String playingPreviewUrl = '';

  bool autoRunning = false;
  DateTime? nextSendAt;
  DateTime? lastSentTime;
  DateTime? _lastNbPoll;
  DateTime? _lastLivePoll;
  bool _nbFetching = false;
  bool _liveFetching = false;
  String _lastCountedVideoId = '';
  int songsSinceReco = 0;
  bool pendingPeriodicReco = false;
  bool busyAutoFetch = false;
  String timerText = 'Automatización en espera';
  bool timerHighlight = false;
  bool keepAliveActive = false;

  // Updater state
  UpdateInfo? updateInfo;
  bool checkingUpdate = false;
  bool downloadingUpdate = false;
  int updateProgress = 0;
  String updateStatusText = '';

  Timer? _scheduler;
  void Function(String message)? onToast;

  AppController() {
    irc = TwitchIrcService(
      onConnectionChanged: _onIrcConnectionChanged,
      onChatMessage: _onIrcChatMessage,
      onSelfModDetected: (mod) {
        if (isMod != mod) {
          isMod = mod;
          notifyListeners();
        }
      },
    );

    native.onSetupDeepLink = (b64) {
      importFromQrText('nightbotmod://setup?d=$b64');
    };
    native.onUpdateProgress = (pct, msg) {
      downloadingUpdate = true;
      updateProgress = pct;
      updateStatusText = msg;
      notifyListeners();
    };
    native.onUpdateError = (err) {
      downloadingUpdate = false;
      updateStatusText = err;
      onToast?.call(err);
      notifyListeners();
    };
    native.onUpdateDone = () {
      downloadingUpdate = false;
      updateStatusText = 'Instalador abierto';
      notifyListeners();
    };

    _previewPlayer.onPlayerComplete.listen((_) {
      playingPreviewUrl = '';
      notifyListeners();
    });
  }

  Future<void> init() async {
    await _loadStorage();
    keepAliveActive = await native.isKeepAliveActive();

    final pending = await native.consumePendingSetup();
    if (pending != null && pending.isNotEmpty) {
      await importFromQrText('nightbotmod://setup?d=$pending');
    } else if (settings.hasCredentials) {
      await connectAll();
    }

    _scheduler?.cancel();
    _scheduler = Timer.periodic(const Duration(seconds: 1), (_) => _tickScheduler());
    Future.delayed(const Duration(seconds: 3), () => checkUpdates(manual: false));
    notifyListeners();
  }

  Future<void> _loadStorage() async {
    final prefs = await SharedPreferences.getInstance();
    final rawSet = prefs.getString(_settingsKey);
    if (rawSet != null && rawSet.isNotEmpty) {
      try {
        settings = AppSettings.fromJson(jsonDecode(rawSet) as Map<String, dynamic>);
      } catch (_) {}
    }
    final rawQ = prefs.getString(_queueKey);
    if (rawQ != null && rawQ.isNotEmpty) {
      try {
        final list = jsonDecode(rawQ) as List;
        localQueue
          ..clear()
          ..addAll(list.whereType<Map<String, dynamic>>().map(SongItem.fromJson));
      } catch (_) {}
    }
    final rawH = prefs.getString(_historyKey);
    if (rawH != null && rawH.isNotEmpty) {
      try {
        final list = jsonDecode(rawH) as List;
        streamHistory
          ..clear()
          ..addAll(list.map((e) => e.toString()));
      } catch (_) {}
    }
  }

  Future<void> saveSettings() async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_settingsKey, jsonEncode(settings.toJson()));
  }

  Future<void> _saveQueue() async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_queueKey, jsonEncode(localQueue.take(40).map((e) => e.toJson()).toList()));
  }

  Future<void> _saveHistory() async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_historyKey, jsonEncode(streamHistory.take(20).toList()));
  }

  /// Imports ALL PC credentials & automation settings from a QR code string.
  Future<bool> importFromQrText(String raw) async {
    final text = raw.trim();
    String b64 = '';
    final hashIdx = text.indexOf('#setup=');
    if (hashIdx >= 0) {
      b64 = text.substring(hashIdx + 7).trim();
    } else {
      final uri = Uri.tryParse(text);
      if (uri != null && uri.queryParameters['d'] != null) {
        b64 = uri.queryParameters['d']!.trim();
      }
    }
    if (b64.isEmpty) return false;

    try {
      var normalized = b64.replaceAll('-', '+').replaceAll('_', '/');
      while (normalized.length % 4 != 0) {
        normalized += '=';
      }
      final decoded = utf8.decode(base64Decode(normalized));
      final jsonMap = jsonDecode(decoded) as Map<String, dynamic>;
      settings = AppSettings.fromJson(jsonMap);
      await saveSettings();
      helix.reset();
      nightbot.clearCache();
      onToast?.call('✅ ¡Configuración y tokens cargados desde tu PC!');
      await connectAll();
      return true;
    } catch (e) {
      onToast?.call('⚠️ QR inválido: $e');
      return false;
    }
  }

  Future<void> updateSettingsAndReconnect(AppSettings next) async {
    settings = next;
    await saveSettings();
    helix.reset();
    nightbot.clearCache();
    await connectAll();
  }

  Future<void> clearAllCredentials() async {
    await irc.disconnect();
    await setKeepAlive(false);
    settings = AppSettings();
    tokenInfo = null;
    tokenError = null;
    isMod = false;
    nightbotState = null;
    liveStatus = const LiveStreamStatus();
    helix.reset();
    nightbot.clearCache();
    await saveSettings();
    onToast?.call('Datos borrados del celular.');
    notifyListeners();
  }

  Future<void> connectAll() async {
    if (!settings.hasCredentials) {
      ircStatus = 'Faltan credenciales (escanea el QR de tu PC)';
      notifyListeners();
      return;
    }

    if (settings.autoDj || settings.autoRecommendEnabled) {
      await setKeepAlive(true);
    }

    await irc.connect(
      channel: settings.normalizedChannel,
      username: settings.normalizedUsername,
      oauthToken: settings.cleanToken,
    );

    await Future.wait([
      validatePermissions(announce: false),
      refreshNightbot(force: true),
      refreshLiveAndModes(announce: false),
    ]);
  }

  Future<void> setKeepAlive(bool enabled) async {
    final label = settings.normalizedChannel.isNotEmpty
        ? 'Auto-DJ y Mod activos en #${settings.normalizedChannel}'
        : 'Auto-DJ y Moderador activos';
    await native.setKeepAlive(enabled, label);
    keepAliveActive = enabled;
    notifyListeners();
  }

  Future<void> validatePermissions({bool announce = false}) async {
    if (settings.cleanToken.isEmpty) {
      tokenInfo = null;
      tokenError = 'Falta token OAuth de Twitch';
      notifyListeners();
      return;
    }
    try {
      tokenInfo = await helix.validateToken(settings.cleanToken, force: true);
      tokenError = null;
      if (announce) {
        onToast?.call('✅ Token válido (${tokenInfo!.login}) • ${tokenInfo!.grantedModCount}/5 permisos Mod');
      }
    } catch (e) {
      tokenInfo = null;
      tokenError = e.toString();
      if (announce) onToast?.call('⚠️ $e');
    }
    notifyListeners();
  }

  Future<void> refreshAll({bool announce = false}) async {
    await Future.wait([
      refreshNightbot(force: true),
      refreshLiveAndModes(announce: false),
    ]);
    if (announce) onToast?.call('🔄 Todo actualizado');
  }

  Future<void> refreshNightbot({bool force = false}) async {
    if (settings.normalizedChannel.isEmpty) return;
    if (_nbFetching && !force) return;
    _nbFetching = true;
    _lastNbPoll = DateTime.now();

    try {
      final st = await nightbot.fetchQueue(settings.normalizedChannel);
      nightbotState = st;

      final cur = st.currentSong;
      if (cur != null && cur.videoId.isNotEmpty) {
        final key = normalizeSongKey(cur.title);
        final isHuman = !_autoSentKeys.contains(key) && cur.requester.toLowerCase() != 'autodj';
        _rememberSong(cur.title, isHuman: isHuman);
        if (cur.videoId != _lastCountedVideoId) {
          _lastCountedVideoId = cur.videoId;
          if (isHuman) {
            songsSinceReco += 1;
            final n = settings.autoRecommendEveryN.clamp(1, 20);
            if (songsSinceReco >= n) {
              if (settings.autoRecommendEnabled) {
                songsSinceReco = 0;
                pendingPeriodicReco = true;
              } else {
                songsSinceReco = n;
              }
            }
          }
        }
      }
      for (final up in st.upcoming) {
        final key = normalizeSongKey(up.title);
        final isHuman = !_autoSentKeys.contains(key) && up.requester.toLowerCase() != 'autodj';
        _rememberSong(up.title, isHuman: isHuman);
      }
      notifyListeners();
    } catch (_) {
    } finally {
      _nbFetching = false;
    }
  }

  Future<void> refreshLiveAndModes({bool announce = false}) async {
    if (settings.cleanToken.isEmpty || settings.normalizedChannel.isEmpty || _liveFetching) return;
    _liveFetching = true;
    _lastLivePoll = DateTime.now();
    try {
      final results = await Future.wait([
        helix.getLiveStatus(settings.cleanToken, settings.normalizedChannel),
        helix.getChatModes(settings.cleanToken, settings.normalizedChannel),
      ]);
      liveStatus = results[0] as LiveStreamStatus;
      chatModes = results[1] as ChatModesState;
      if (announce) onToast?.call('📺 Estado del stream actualizado');
      notifyListeners();
    } catch (_) {
    } finally {
      _liveFetching = false;
    }
  }

  void _rememberSong(String title, {required bool isHuman}) {
    final clean = cleanTrackTitle(title);
    if (clean.isEmpty) return;
    final key = normalizeSongKey(clean);
    _playedKeys.add(key);
    if (!isHuman) return;
    streamHistory.removeWhere((t) => normalizeSongKey(t) == key);
    streamHistory.insert(0, clean);
    if (streamHistory.length > 20) streamHistory.removeRange(20, streamHistory.length);
    _saveHistory();
  }

  Set<String> _allKnownKeys() {
    final keys = Set<String>.from(_playedKeys);
    for (final s in localQueue) {
      keys.add(normalizeSongKey(s.title));
    }
    final nb = nightbotState;
    if (nb != null) {
      if (nb.currentSong != null) keys.add(normalizeSongKey(nb.currentSong!.title));
      for (final u in nb.upcoming) {
        keys.add(normalizeSongKey(u.title));
      }
    }
    return keys;
  }

  List<String> _seedTitles() {
    final seeds = <String>[];
    final nb = nightbotState;
    if (nb?.currentSong != null && !_autoSentKeys.contains(normalizeSongKey(nb!.currentSong!.title))) {
      seeds.add(nb.currentSong!.title);
    }
    if (nb != null) {
      for (final u in nb.upcoming.reversed) {
        if (!_autoSentKeys.contains(normalizeSongKey(u.title))) {
          seeds.add(u.title);
        }
      }
    }
    seeds.addAll(streamHistory);
    return seeds;
  }

  void _onIrcConnectionChanged(bool connected, String status) {
    ircConnected = connected;
    ircStatus = status;
    notifyListeners();
  }

  static final _volRe = RegExp(
    r'(?:current\s+volume\s+is|volume\s+(?:has\s+been\s+set\s+to|is\s+now|set\s+to|is|:)|volumen\s+(?:actual\s+es|cambiado\s+a|es|:))\s*(\d{1,3})',
    caseSensitive: false,
  );

  void _onIrcChatMessage(String sender, String text, bool senderMod) {
    final now = DateTime.now();
    final ts = '${now.hour.toString().padLeft(2, '0')}:${now.minute.toString().padLeft(2, '0')}';
    final low = sender.toLowerCase();
    const bots = {'nightbot', 'streamelements', 'moobot', 'fossabot', 'wizebot', 'streamlabs'};
    final isBot = bots.contains(low);

    chatLines.add(ChatLine(timeLabel: ts, sender: sender, text: text, isMod: senderMod, isBot: isBot));
    if (chatLines.length > 90) chatLines.removeAt(0);

    if (low == 'nightbot') {
      final vm = _volRe.firstMatch(text);
      if (vm != null) {
        final parsed = int.tryParse(vm.group(1) ?? '');
        if (parsed != null) {
          nightbotVolume = parsed.clamp(0, 100);
        }
      }
    }

    if (!isBot && low != settings.normalizedUsername && low.isNotEmpty) {
      recentChatters.remove(low);
      recentChatters.insert(0, low);
      if (recentChatters.length > 8) recentChatters.removeLast();
    }
    notifyListeners();
  }

  // ------------------------------------------------------------------
  // Scheduler: Adaptive Nightbot Polling + Auto-DJ + Every-2-Songs + 30s Live Sync
  // ------------------------------------------------------------------
  void _tickScheduler() {
    final now = DateTime.now();

    // Adaptive Nightbot poll (5s when queue empty & <=35s left, 12s normally)
    if (settings.normalizedChannel.isNotEmpty) {
      int pollSec = 12;
      final nb = nightbotState;
      if (nb != null && nb.upcoming.isEmpty && (settings.autoDj || autoRunning)) {
        final rem = nb.currentSong?.remainingSeconds(now);
        if (rem == null || rem <= 35.0) pollSec = 5;
      }
      if (_lastNbPoll == null || now.difference(_lastNbPoll!).inSeconds >= pollSec) {
        refreshNightbot();
      }
    }

    // 30s live Twitch status & chat modes sync
    if (settings.hasCredentials && (_lastLivePoll == null || now.difference(_lastLivePoll!).inSeconds >= 30)) {
      refreshLiveAndModes();
    }

    // Pending Every-N-Songs recommendation
    final sinceLastSend = lastSentTime == null ? 999 : now.difference(lastSentTime!).inSeconds;
    if (pendingPeriodicReco &&
        settings.autoRecommendEnabled &&
        ircConnected &&
        !busyAutoFetch &&
        sinceLastSend >= 18) {
      if (nightbotState == null || nightbotState!.requestsEnabled) {
        pendingPeriodicReco = false;
        _triggerAutoRecommendation('✨ Reco cada ${settings.autoRecommendEveryN}');
        return;
      }
    }

    if (!ircConnected) {
      _setTimer(settings.hasCredentials ? ircStatus : 'Escanea el QR de tu PC en ⚙️ Config', false);
      return;
    }

    // 1. User local queue when Auto is ON
    if (autoRunning && localQueue.isNotEmpty) {
      if (nextSendAt == null || !now.isBefore(nextSendAt!)) {
        final next = localQueue.removeAt(0);
        _saveQueue();
        sendSongToChat(next, isAuto: false, label: '🎵 Tu cola');
        nextSendAt = now.add(Duration(seconds: settings.intervalSeconds.clamp(15, 3600)));
      }
      final left = nextSendAt!.difference(now).inSeconds.clamp(0, 99999);
      _setTimer('⏱ Próximo pedido de tu cola en ${formatSeconds(left)}', true);
      return;
    }

    // 2. Auto-DJ (guards Nightbot so music NEVER stops)
    if (settings.autoDj) {
      final nb = nightbotState;
      if (nb == null) {
        _setTimer('📻 Auto-DJ consultando cola de Nightbot...', false);
        return;
      }
      if (!nb.requestsEnabled) {
        _setTimer('⚠️ Pedidos desactivados en Nightbot', false);
        return;
      }
      if (nb.upcoming.isNotEmpty) {
        _setTimer('🤖 Auto-DJ vigilando • Stream: ${nb.upcoming.length} en espera', true);
        return;
      }
      if (sinceLastSend < 18) {
        _setTimer('📻 Verificando cola del stream... (${18 - sinceLastSend}s)', false);
        return;
      }
      final rem = nb.currentSong == null ? 0.0 : nb.currentSong!.remainingSeconds(now);
      final shouldSend = rem == null || rem <= 10.0;
      if (shouldSend) {
        if (localQueue.isNotEmpty) {
          final next = localQueue.removeAt(0);
          _saveQueue();
          sendSongToChat(next, isAuto: false, label: '⭐ Tu cola (Auto-DJ)');
          songsSinceReco = 0;
        } else if (!busyAutoFetch) {
          songsSinceReco = 0;
          _triggerAutoRecommendation('🤖 Auto-DJ');
        }
        _setTimer('🤖 Auto-DJ enviando canción antes del silencio...', true);
      } else {
        _setTimer('🤖 Auto-DJ listo • Faltan ${formatSeconds(rem.ceil())} (envía a los 0:10)', true);
      }
      return;
    }

    _setTimer(
      settings.autoRecommendEnabled
          ? '✨ Auto-reco cada ${settings.autoRecommendEveryN} activa ($songsSinceReco/${settings.autoRecommendEveryN})'
          : 'Automatización detenida',
      settings.autoRecommendEnabled,
    );
  }

  void _setTimer(String text, bool hi) {
    if (timerText == text && timerHighlight == hi) return;
    timerText = text;
    timerHighlight = hi;
    notifyListeners();
  }

  Future<void> _triggerAutoRecommendation(String label) async {
    if (busyAutoFetch || !ircConnected) return;
    busyAutoFetch = true;
    notifyListeners();
    try {
      final picks = await discovery.recommendFromStream(
        seedTitles: _seedTitles(),
        excludeKeys: _allKnownKeys(),
        limit: 4,
        maxDurationMinutes: settings.maxDurationMinutes,
        avoidLiveVersions: settings.avoidLiveVersions,
      );
      if (picks.isEmpty) {
        onToast?.call('⚠️ No se encontró una recomendación nueva');
        return;
      }
      sendSongToChat(picks.first, isAuto: true, label: label);
    } catch (e) {
      onToast?.call('⚠️ Error Auto-DJ: $e');
    } finally {
      busyAutoFetch = false;
      notifyListeners();
    }
  }

  // ------------------------------------------------------------------
  // User Actions: Music, Queue, Search, Preview, Nightbot, Twitch Mod
  // ------------------------------------------------------------------
  void sendRawChat(String msg, {bool echo = true}) {
    irc.sendChatMessage(msg);
    if (echo) {
      final now = DateTime.now();
      final ts = '${now.hour.toString().padLeft(2, '0')}:${now.minute.toString().padLeft(2, '0')}';
      chatLines.add(ChatLine(
        timeLabel: ts,
        sender: settings.normalizedUsername.isEmpty ? 'yo' : settings.normalizedUsername,
        text: msg,
        isMod: isMod,
      ));
      if (chatLines.length > 90) chatLines.removeAt(0);
      notifyListeners();
    }
  }

  void sendSongToChat(SongItem song, {bool isAuto = false, String label = '🎵 Enviada'}) {
    final prefix = settings.commandPrefix.trim().isEmpty ? '!songs request' : settings.commandPrefix.trim();
    sendRawChat('$prefix ${song.requestQuery}');
    lastSentTime = DateTime.now();
    final key = normalizeSongKey(song.title);
    _playedKeys.add(key);
    if (isAuto) {
      _autoSentKeys.add(key);
    } else {
      _rememberSong(song.title, isHuman: true);
    }
    onToast?.call('$label: ${song.title}');
    Future.delayed(const Duration(seconds: 3), () => refreshNightbot(force: true));
    notifyListeners();
  }

  Future<void> searchSongs(String query) async {
    final q = query.trim();
    if (q.isEmpty) return;
    if (MusicDiscoveryService.youtubeUrlRe.hasMatch(q)) {
      try {
        sendSongToChat(SongItem(id: q, title: q, artist: 'YouTube', requestQuery: q));
      } catch (e) {
        onToast?.call('⚠️ $e');
      }
      return;
    }

    searching = true;
    searchMessage = 'Buscando "$q" (estudio)...';
    searchResults = [];
    notifyListeners();
    try {
      searchResults = await discovery.searchStudioSongs(
        q,
        limit: 10,
        maxDurationMinutes: settings.maxDurationMinutes,
        avoidLiveVersions: settings.avoidLiveVersions,
      );
      searchMessage = searchResults.isEmpty ? 'No se encontraron canciones.' : '';
    } catch (e) {
      searchMessage = 'Error: $e';
    } finally {
      searching = false;
      notifyListeners();
    }
  }

  Future<void> loadStreamRecommendations() async {
    searching = true;
    searchMessage = '🎯 Analizando lo que mandan en el stream...';
    searchResults = [];
    notifyListeners();
    try {
      searchResults = await discovery.recommendFromStream(
        seedTitles: _seedTitles(),
        excludeKeys: _allKnownKeys(),
        limit: 10,
        maxDurationMinutes: settings.maxDurationMinutes,
        avoidLiveVersions: settings.avoidLiveVersions,
      );
      searchMessage = searchResults.isEmpty ? 'Sin recomendaciones nuevas.' : '';
    } catch (e) {
      searchMessage = 'Error: $e';
    } finally {
      searching = false;
      notifyListeners();
    }
  }

  Future<void> togglePreview(String url) async {
    if (url.isEmpty) return;
    if (playingPreviewUrl == url) {
      await _previewPlayer.stop();
      playingPreviewUrl = '';
      notifyListeners();
      return;
    }
    try {
      await _previewPlayer.stop();
      playingPreviewUrl = url;
      notifyListeners();
      await _previewPlayer.play(UrlSource(url));
    } catch (_) {
      playingPreviewUrl = '';
      onToast?.call('No se pudo reproducir el preview');
      notifyListeners();
    }
  }

  void addToLocalQueue(SongItem song) {
    localQueue.add(song);
    _saveQueue();
    onToast?.call('✅ Agregada a tu cola: ${song.title}');
    notifyListeners();
  }

  void removeFromLocalQueue(int index) {
    if (index < 0 || index >= localQueue.length) return;
    localQueue.removeAt(index);
    _saveQueue();
    notifyListeners();
  }

  void sendNextFromQueue() {
    if (!ircConnected) {
      onToast?.call('⚠️ Conéctate a Twitch primero');
      return;
    }
    if (localQueue.isEmpty) {
      if (settings.autoDj) {
        _triggerAutoRecommendation('🤖 Auto-DJ');
      } else {
        onToast?.call('Tu cola está vacía');
      }
      return;
    }
    final next = localQueue.removeAt(0);
    _saveQueue();
    sendSongToChat(next, isAuto: false, label: '⏭ Enviada');
    notifyListeners();
  }

  void toggleAutoRunning() {
    autoRunning = !autoRunning;
    nextSendAt = autoRunning ? DateTime.now() : null;
    onToast?.call(autoRunning ? '▶ Envío automático iniciado' : '⏸ Automático pausado');
    notifyListeners();
  }

  Future<void> toggleAutoDj() async {
    settings.autoDj = !settings.autoDj;
    await saveSettings();
    if (settings.autoDj) await setKeepAlive(true);
    onToast?.call(settings.autoDj ? '🤖 Auto-DJ ACTIVADO' : '🤖 Auto-DJ apagado');
    notifyListeners();
  }

  Future<void> toggleAutoRecoEvery() async {
    settings.autoRecommendEnabled = !settings.autoRecommendEnabled;
    if (!settings.autoRecommendEnabled) pendingPeriodicReco = false;
    await saveSettings();
    if (settings.autoRecommendEnabled) await setKeepAlive(true);
    onToast?.call(
      settings.autoRecommendEnabled
          ? '✨ Auto-reco cada ${settings.autoRecommendEveryN} ACTIVADA'
          : '✨ Auto-reco apagada',
    );
    notifyListeners();
  }

  void nightbotCommand(String subcmd, {String arg = ''}) {
    try {
      final full = arg.trim().isEmpty ? '!songs $subcmd' : '!songs $subcmd ${arg.trim()}';
      sendRawChat(full);
      if (subcmd == 'volume' && int.tryParse(arg.trim()) != null) {
        nightbotVolume = int.parse(arg.trim()).clamp(0, 100);
      }
      onToast?.call('✅ Nightbot: $full');
      if (subcmd != 'volume') {
        Future.delayed(const Duration(seconds: 2), () => refreshNightbot(force: true));
      }
      notifyListeners();
    } catch (e) {
      onToast?.call('⚠️ $e');
    }
  }

  Future<void> modTimeoutOrBan(String target, {int? durationSeconds, String reason = ''}) async {
    final clean = target.trim().replaceFirst(RegExp(r'^@'), '');
    if (clean.isEmpty) {
      onToast?.call('Escribe o toca un usuario primero');
      return;
    }
    try {
      await helix.timeoutOrBan(
        settings.cleanToken,
        settings.normalizedChannel,
        clean,
        durationSeconds: durationSeconds,
        reason: reason,
      );
      onToast?.call(durationSeconds == null ? '🔨 @$clean baneado' : '⏱ Timeout ${durationSeconds ~/ 60}m a @$clean');
    } catch (e) {
      onToast?.call('⚠️ $e');
    }
  }

  Future<void> modUnban(String target) async {
    final clean = target.trim().replaceFirst(RegExp(r'^@'), '');
    if (clean.isEmpty) return;
    try {
      await helix.unban(settings.cleanToken, settings.normalizedChannel, clean);
      onToast?.call('✅ @$clean desbaneado');
    } catch (e) {
      onToast?.call('⚠️ $e');
    }
  }

  Future<void> modClearChat() async {
    try {
      await helix.clearChat(settings.cleanToken, settings.normalizedChannel);
      onToast?.call('🧹 Chat limpiado');
    } catch (e) {
      onToast?.call('⚠️ $e');
    }
  }

  Future<void> modPatchChatMode(Map<String, dynamic> patch) async {
    try {
      chatModes = await helix.updateChatSettings(
        settings.cleanToken,
        settings.normalizedChannel,
        patch,
        chatModes,
      );
      notifyListeners();
      onToast?.call('💬 Modo de chat actualizado');
    } catch (e) {
      onToast?.call('⚠️ $e');
    }
  }

  Future<void> modToggleShield() async {
    final next = !chatModes.shieldMode;
    try {
      await helix.setShieldMode(settings.cleanToken, settings.normalizedChannel, next);
      chatModes.shieldMode = next;
      notifyListeners();
      onToast?.call(next ? '🛡️ Modo Escudo ACTIVADO' : '🛡️ Modo Escudo apagado');
    } catch (e) {
      onToast?.call('⚠️ $e');
    }
  }

  Future<void> modAnnounce(String msg) async {
    if (msg.trim().isEmpty) return;
    try {
      await helix.sendAnnouncement(settings.cleanToken, settings.normalizedChannel, msg.trim());
      onToast?.call('📢 Anuncio enviado');
    } catch (e) {
      onToast?.call('⚠️ $e');
    }
  }

  Future<List<String>> searchTwitchGames(String query) async {
    if (settings.cleanToken.isEmpty || query.trim().length < 2) return [];
    try {
      return await helix.searchCategories(settings.cleanToken, query.trim(), limit: 6);
    } catch (_) {
      return [];
    }
  }

  Future<void> checkUpdates({bool manual = false}) async {
    if (checkingUpdate) return;
    checkingUpdate = true;
    if (manual) updateStatusText = 'Consultando GitHub Releases...';
    notifyListeners();
    try {
      final info = await native.checkForGitHubUpdate();
      updateInfo = info;
      if (info.hasUpdate) {
        updateStatusText = '✨ Nueva versión v${info.latestVersion} disponible';
      } else if (manual) {
        updateStatusText = '✅ Ya tienes la última versión (v${info.currentVersion})';
        onToast?.call('✅ Ya tienes la última versión (v${info.currentVersion})');
      }
    } catch (e) {
      if (manual) {
        updateStatusText = '⚠️ Error buscando actualizaciones: $e';
        onToast?.call('⚠️ $e');
      }
    } finally {
      checkingUpdate = false;
      notifyListeners();
    }
  }

  Future<void> startUpdateDownload() async {
    final url = updateInfo?.apkUrl ?? '';
    if (url.isEmpty || downloadingUpdate) return;
    downloadingUpdate = true;
    updateProgress = 5;
    updateStatusText = 'Iniciando descarga...';
    notifyListeners();
    await native.downloadAndInstallApk(url);
  }

  @override
  void dispose() {
    _scheduler?.cancel();
    _previewPlayer.dispose();
    irc.disconnect();
    super.dispose();
  }
}
