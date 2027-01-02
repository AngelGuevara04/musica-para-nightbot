import 'dart:async';
import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';
import '../services/app_controller.dart';
import '../services/models.dart';
import '../services/native_bridge.dart';
import 'theme.dart';

/// Unified single-screen Control Center where ONLY ONE accordion section stays expanded at a time.
class ControlPanelTab extends StatefulWidget {
  final AppController ctrl;
  final VoidCallback onOpenQrScanner;

  const ControlPanelTab({
    super.key,
    required this.ctrl,
    required this.onOpenQrScanner,
  });

  @override
  State<ControlPanelTab> createState() => _ControlPanelTabState();
}

class _ControlPanelTabState extends State<ControlPanelTab> {
  // Section keys: 'user', 'modes', 'stream', 'chat', 'config' (or '' if all collapsed)
  String _openSection = 'modes';

  // Moderation controllers
  final _targetCtrl = TextEditingController();
  final _reasonCtrl = TextEditingController();
  final _announceCtrl = TextEditingController();
  final _titleCtrl = TextEditingController();
  final _gameCtrl = TextEditingController();
  final _pollCtrl = TextEditingController();
  final _chatCtrl = TextEditingController();
  final _chatScroll = ScrollController();

  // Live title/game auto-sync + Twitch category search autocomplete
  String _lastLiveTitle = '';
  String _lastLiveGame = '';
  List<String> _gameSuggestions = [];
  bool _searchingGames = false;
  Timer? _gameDebounce;

  // Config controllers
  final _chCtrl = TextEditingController();
  final _userCtrl = TextEditingController();
  final _tokCtrl = TextEditingController();
  final _prefCtrl = TextEditingController();
  final _ivCtrl = TextEditingController();
  final _mdCtrl = TextEditingController();
  final _arnCtrl = TextEditingController();
  bool _showToken = false;
  bool _autoDj = true;
  bool _autoReco = true;
  bool _avoidLive = true;
  String _lastCfgSig = '';

  @override
  void initState() {
    super.initState();
    _syncCfg();
    if (!widget.ctrl.settings.hasCredentials) {
      _openSection = 'config';
    }
  }

  void _syncCfg() {
    final s = widget.ctrl.settings;
    final sig = '${s.channel}|${s.username}|${s.oauthToken}|${s.autoDj}|${s.autoRecommendEnabled}|${s.autoRecommendEveryN}|${s.intervalSeconds}|${s.maxDurationMinutes}|${s.avoidLiveVersions}';
    if (sig == _lastCfgSig) return;
    _lastCfgSig = sig;
    _chCtrl.text = s.channel;
    _userCtrl.text = s.username;
    _tokCtrl.text = s.oauthToken;
    _prefCtrl.text = s.commandPrefix;
    _ivCtrl.text = '${s.intervalSeconds}';
    _mdCtrl.text = '${s.maxDurationMinutes}';
    _arnCtrl.text = '${s.autoRecommendEveryN}';
    _autoDj = s.autoDj;
    _autoReco = s.autoRecommendEnabled;
    _avoidLive = s.avoidLiveVersions;
  }

  void _syncLiveFields() {
    final live = widget.ctrl.liveStatus;
    if (live.title.isNotEmpty && live.title != _lastLiveTitle) {
      if (_titleCtrl.text.trim().isEmpty || _titleCtrl.text.trim() == _lastLiveTitle) {
        _titleCtrl.text = live.title;
      }
      _lastLiveTitle = live.title;
    }
    if (live.gameName.isNotEmpty && live.gameName != _lastLiveGame) {
      if (_gameCtrl.text.trim().isEmpty || _gameCtrl.text.trim() == _lastLiveGame) {
        _gameCtrl.text = live.gameName;
      }
      _lastLiveGame = live.gameName;
    }
  }

  void _onGameTextChanged(String val) {
    _gameDebounce?.cancel();
    final q = val.trim();
    if (q.length < 2 || q == _lastLiveGame) {
      if (_gameSuggestions.isNotEmpty || _searchingGames) {
        setState(() {
          _gameSuggestions = [];
          _searchingGames = false;
        });
      }
      return;
    }
    _gameDebounce = Timer(const Duration(milliseconds: 350), () async {
      if (!mounted) return;
      setState(() => _searchingGames = true);
      final hits = await widget.ctrl.searchTwitchGames(q);
      if (!mounted) return;
      setState(() {
        _searchingGames = false;
        _gameSuggestions = hits;
      });
    });
  }

  @override
  void dispose() {
    _gameDebounce?.cancel();
    _targetCtrl.dispose();
    _reasonCtrl.dispose();
    _announceCtrl.dispose();
    _titleCtrl.dispose();
    _gameCtrl.dispose();
    _pollCtrl.dispose();
    _chatCtrl.dispose();
    _chatScroll.dispose();
    _chCtrl.dispose();
    _userCtrl.dispose();
    _tokCtrl.dispose();
    _prefCtrl.dispose();
    _ivCtrl.dispose();
    _mdCtrl.dispose();
    _arnCtrl.dispose();
    super.dispose();
  }

  void _toggle(String key) {
    setState(() {
      _openSection = (_openSection == key) ? '' : key;
    });
  }

  Future<bool> _confirm(String title, String body) async {
    final res = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: AppColors.panel,
        title: Text(title, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
        content: Text(body, style: const TextStyle(fontSize: 13)),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancelar')),
          FilledButton(
            style: FilledButton.styleFrom(backgroundColor: AppColors.redBg),
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Confirmar'),
          ),
        ],
      ),
    );
    return res == true;
  }

  Widget _btn(String label, Color bg, VoidCallback onTap) {
    return Expanded(
      child: FilledButton(
        style: FilledButton.styleFrom(
          backgroundColor: bg,
          foregroundColor: Colors.white,
          padding: const EdgeInsets.symmetric(vertical: 9, horizontal: 6),
          minimumSize: const Size(0, 36),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(8)),
        ),
        onPressed: onTap,
        child: Text(label, style: const TextStyle(fontSize: 12, fontWeight: FontWeight.bold), overflow: TextOverflow.ellipsis),
      ),
    );
  }

  Widget _modeBtn(String label, bool active, VoidCallback onTap, {bool shield = false}) {
    final bg = shield ? AppColors.redBg : AppColors.greenBg;
    final brd = shield ? AppColors.red : AppColors.green;
    return Expanded(
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(9),
        child: Container(
          padding: const EdgeInsets.symmetric(vertical: 10, horizontal: 6),
          decoration: BoxDecoration(
            color: active ? bg : AppColors.item,
            borderRadius: BorderRadius.circular(9),
            border: Border.all(color: active ? brd : AppColors.border),
            boxShadow: active ? [BoxShadow(color: brd.withValues(alpha: 0.32), blurRadius: 10)] : null,
          ),
          alignment: Alignment.center,
          child: Text(
            label,
            style: TextStyle(
              color: active ? Colors.white : AppColors.muted,
              fontSize: 11.5,
              fontWeight: FontWeight.bold,
            ),
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
          ),
        ),
      ),
    );
  }

  void _safeCmd(String cmd) {
    try {
      widget.ctrl.sendRawChat(cmd);
      widget.ctrl.onToast?.call('✅ Enviado: $cmd');
    } catch (e) {
      widget.ctrl.onToast?.call('⚠️ $e');
    }
  }

  Future<void> _saveCfg() async {
    final next = AppSettings(
      channel: _chCtrl.text,
      username: _userCtrl.text,
      oauthToken: _tokCtrl.text,
      commandPrefix: _prefCtrl.text.trim().isEmpty ? '!songs request' : _prefCtrl.text.trim(),
      autoDj: _autoDj,
      autoRecommendEnabled: _autoReco,
      autoRecommendEveryN: (int.tryParse(_arnCtrl.text.trim()) ?? 2).clamp(1, 20),
      intervalSeconds: (int.tryParse(_ivCtrl.text.trim()) ?? 180).clamp(15, 3600),
      maxDurationMinutes: (int.tryParse(_mdCtrl.text.trim()) ?? 8).clamp(2, 60),
      avoidLiveVersions: _avoidLive,
    );
    await widget.ctrl.updateSettingsAndReconnect(next);
    widget.ctrl.onToast?.call('💾 Configuración guardada y conectando...');
  }

  @override
  Widget build(BuildContext context) {
    _syncCfg();
    _syncLiveFields();
    final c = widget.ctrl;
    final live = c.liveStatus;
    final m = c.chatModes;
    final ti = c.tokenInfo;
    final upd = c.updateInfo;
    final activeModes = m.activeLabels;
    final lastChat = c.chatLines.isNotEmpty ? '${c.chatLines.last.sender}: ${c.chatLines.last.text}' : 'Sin mensajes';

    return ListView(
      padding: const EdgeInsets.fromLTRB(10, 10, 10, 20),
      children: [
        // Compact Live Stream Status Header (always visible, zero scroll!)
        studioCard(
          bg: live.isLive ? const Color(0xFF231218) : const Color(0xFF121A26),
          border: live.isLive ? const Color(0xFF7F1D1D) : const Color(0xFF253852),
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Text(
                      live.isLive
                          ? '🔴 EN VIVO • 👁️ ${live.viewerCount}${live.uptimeLabel.isEmpty ? '' : ' • ${live.uptimeLabel}'}'
                          : '⚫ Stream offline',
                      style: TextStyle(
                        color: live.isLive ? const Color(0xFFFCA5A5) : AppColors.muted,
                        fontWeight: FontWeight.bold,
                        fontSize: 13,
                      ),
                    ),
                  ),
                  statusPill(
                    c.nightbotVolume != null ? '🔊 ${c.nightbotVolume}%' : '🔊 --%',
                    bg: c.nightbotVolume != null ? const Color(0xFF12281D) : AppColors.item,
                    fg: c.nightbotVolume != null ? AppColors.green : AppColors.muted,
                  ),
                ],
              ),
              if (live.title.isNotEmpty || live.gameName.isNotEmpty) ...[
                const SizedBox(height: 4),
                Text(
                  '${live.title.isEmpty ? 'Sin título' : live.title}${live.gameName.isEmpty ? '' : '  •  🎮 ${live.gameName}'}',
                  style: const TextStyle(color: AppColors.muted, fontSize: 11.5),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ],
            ],
          ),
        ),
        const SizedBox(height: 10),

        // 1. Moderar usuario
        AccordionSection(
          title: '👤 Moderar usuario',
          accentColor: AppColors.green,
          badgeText: _targetCtrl.text.trim().isNotEmpty
              ? '@${_targetCtrl.text.trim()}'
              : (c.recentChatters.isNotEmpty ? '${c.recentChatters.length} activos' : null),
          expanded: _openSection == 'user',
          onToggle: () => _toggle('user'),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              if (c.recentChatters.isNotEmpty) ...[
                Wrap(
                  spacing: 6,
                  runSpacing: 6,
                  children: c.recentChatters
                      .map((u) => InkWell(
                            onTap: () => setState(() => _targetCtrl.text = u),
                            child: statusPill('@$u', bg: AppColors.item, fg: AppColors.text),
                          ))
                      .toList(),
                ),
                const SizedBox(height: 8),
              ],
              Row(
                children: [
                  Expanded(child: TextField(controller: _targetCtrl, decoration: const InputDecoration(hintText: 'Usuario (ej: viewer123)'))),
                  const SizedBox(width: 6),
                  Expanded(child: TextField(controller: _reasonCtrl, decoration: const InputDecoration(hintText: 'Motivo (opcional)'))),
                ],
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  _btn('🔗 Permit', AppColors.purple, () {
                    final u = _targetCtrl.text.trim().replaceFirst(RegExp(r'^@'), '');
                    if (u.isEmpty) return;
                    _safeCmd('!permit $u');
                  }),
                  const SizedBox(width: 6),
                  _btn('⏱ 1m', AppColors.amberBg, () => c.modTimeoutOrBan(_targetCtrl.text, durationSeconds: 60, reason: _reasonCtrl.text)),
                  const SizedBox(width: 6),
                  _btn('⏱ 5m', AppColors.amberBg, () => c.modTimeoutOrBan(_targetCtrl.text, durationSeconds: 300, reason: _reasonCtrl.text)),
                ],
              ),
              const SizedBox(height: 6),
              Row(
                children: [
                  _btn('⏱ 10m', AppColors.amberBg, () => c.modTimeoutOrBan(_targetCtrl.text, durationSeconds: 600, reason: _reasonCtrl.text)),
                  const SizedBox(width: 6),
                  _btn('🔨 Ban', const Color(0xFF7F1D1D), () async {
                    final u = _targetCtrl.text.trim().replaceFirst(RegExp(r'^@'), '');
                    if (u.isEmpty) return;
                    if (await _confirm('Confirmar Ban', '¿Seguro que quieres BANEAR permanentemente a @$u?')) {
                      c.modTimeoutOrBan(u, reason: _reasonCtrl.text);
                    }
                  }),
                  const SizedBox(width: 6),
                  _btn('✅ Unban', const Color(0xFF1E6B47), () => c.modUnban(_targetCtrl.text)),
                ],
              ),
            ],
          ),
        ),

        // 2. Modos del chat y Anuncios
        AccordionSection(
          title: '💬 Modos del chat y Anuncios',
          accentColor: AppColors.purple,
          badgeText: activeModes.isEmpty ? '● Normal' : '● ${activeModes.join(' • ')}',
          badgeBg: activeModes.isEmpty
              ? AppColors.item
              : (m.shieldMode ? const Color(0xFF3B1117) : const Color(0xFF12281D)),
          badgeFg: activeModes.isEmpty
              ? AppColors.muted
              : (m.shieldMode ? const Color(0xFFFCA5A5) : const Color(0xFF86EFAC)),
          expanded: _openSection == 'modes',
          onToggle: () => _toggle('modes'),
          child: Column(
            children: [
              Row(
                children: [
                  _modeBtn(m.slowMode ? '○ Lento OFF' : '● Lento: OFF', !m.slowMode, () => c.modPatchChatMode({'slow_mode': false})),
                  const SizedBox(width: 6),
                  _modeBtn(
                    m.slowMode && m.slowWaitSeconds > 0 && m.slowWaitSeconds <= 15 ? '● Lento ${m.slowWaitSeconds}s' : '○ Lento 10s',
                    m.slowMode && m.slowWaitSeconds > 0 && m.slowWaitSeconds <= 15,
                    () => c.modPatchChatMode({'slow_mode': true, 'slow_mode_wait_time': 10}),
                  ),
                  const SizedBox(width: 6),
                  _modeBtn(
                    m.slowMode && m.slowWaitSeconds > 15 ? '● Lento ${m.slowWaitSeconds}s' : '○ Lento 30s',
                    m.slowMode && m.slowWaitSeconds > 15,
                    () => c.modPatchChatMode({'slow_mode': true, 'slow_mode_wait_time': 30}),
                  ),
                ],
              ),
              const SizedBox(height: 6),
              Row(
                children: [
                  _modeBtn(
                    m.followerMode ? '● Seguidores: ON' : '○ Seguidores',
                    m.followerMode,
                    () => c.modPatchChatMode(m.followerMode ? {'follower_mode': false} : {'follower_mode': true, 'follower_mode_duration': 10}),
                  ),
                  const SizedBox(width: 6),
                  _modeBtn(
                    m.subscriberMode ? '● Subs: ON' : '○ Solo Subs',
                    m.subscriberMode,
                    () => c.modPatchChatMode({'subscriber_mode': !m.subscriberMode}),
                  ),
                  const SizedBox(width: 6),
                  _modeBtn(
                    m.emoteMode ? '● Emotes: ON' : '○ Emotes',
                    m.emoteMode,
                    () => c.modPatchChatMode({'emote_mode': !m.emoteMode}),
                  ),
                ],
              ),
              const SizedBox(height: 6),
              Row(
                children: [
                  _btn('🧹 Limpiar chat', const Color(0xFF6E1E24), () async {
                    if (await _confirm('Limpiar chat', '¿Borrar todos los mensajes del chat?')) {
                      c.modClearChat();
                    }
                  }),
                  const SizedBox(width: 6),
                  _modeBtn(
                    m.shieldMode ? '● ESCUDO: ON' : '○ ESCUDO: OFF',
                    m.shieldMode,
                    () async {
                      if (!m.shieldMode && !await _confirm('Modo Escudo', '¿Activar protección anti-raid?')) return;
                      c.modToggleShield();
                    },
                    shield: true,
                  ),
                ],
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  Expanded(child: TextField(controller: _announceCtrl, decoration: const InputDecoration(hintText: '📢 Anuncio destacado...'))),
                  const SizedBox(width: 6),
                  FilledButton(
                    style: FilledButton.styleFrom(backgroundColor: AppColors.purple, shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10))),
                    onPressed: () {
                      final msg = _announceCtrl.text.trim();
                      if (msg.isEmpty) return;
                      c.modAnnounce(msg);
                      _announceCtrl.clear();
                    },
                    child: const Text('Anunciar', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 12)),
                  ),
                ],
              ),
            ],
          ),
        ),

        // 3. Título, Juego, Encuestas y Filtros
        AccordionSection(
          title: '📺 Título, Juego y Filtros',
          accentColor: AppColors.amber,
          badgeText: live.gameName.isNotEmpty ? live.gameName : null,
          expanded: _openSection == 'stream',
          onToggle: () => _toggle('stream'),
          child: Column(
            children: [
              Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: _titleCtrl,
                      decoration: const InputDecoration(labelText: 'Título actual / nuevo del stream'),
                    ),
                  ),
                  const SizedBox(width: 6),
                  FilledButton(
                    style: FilledButton.styleFrom(backgroundColor: AppColors.purple, shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(9))),
                    onPressed: () {
                      final t = _titleCtrl.text.trim();
                      if (t.isEmpty) return;
                      _safeCmd('!title $t');
                      _lastLiveTitle = t;
                      Future.delayed(const Duration(seconds: 3), () => c.refreshLiveAndModes());
                    },
                    child: const Text('Título', style: TextStyle(fontSize: 12, fontWeight: FontWeight.bold)),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: _gameCtrl,
                      onChanged: _onGameTextChanged,
                      decoration: InputDecoration(
                        labelText: 'Juego / Categoría (escribe para buscar)',
                        suffixIcon: _searchingGames
                            ? const Padding(
                                padding: EdgeInsets.all(10),
                                child: SizedBox(width: 14, height: 14, child: CircularProgressIndicator(strokeWidth: 2, color: AppColors.purple)),
                              )
                            : (_gameCtrl.text.isNotEmpty
                                ? IconButton(
                                    icon: const Icon(Icons.clear, size: 16),
                                    onPressed: () {
                                      setState(() {
                                        _gameCtrl.clear();
                                        _gameSuggestions = [];
                                      });
                                    },
                                  )
                                : null),
                      ),
                    ),
                  ),
                  const SizedBox(width: 6),
                  FilledButton(
                    style: FilledButton.styleFrom(backgroundColor: AppColors.purple, shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(9))),
                    onPressed: () {
                      final g = _gameCtrl.text.trim();
                      if (g.isEmpty) return;
                      _safeCmd('!game $g');
                      _lastLiveGame = g;
                      setState(() => _gameSuggestions = []);
                      Future.delayed(const Duration(seconds: 3), () => c.refreshLiveAndModes());
                    },
                    child: const Text('Juego', style: TextStyle(fontSize: 12, fontWeight: FontWeight.bold)),
                  ),
                ],
              ),
              if (_gameSuggestions.isNotEmpty) ...[
                const SizedBox(height: 6),
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.all(6),
                  decoration: BoxDecoration(
                    color: AppColors.bg,
                    borderRadius: BorderRadius.circular(9),
                    border: Border.all(color: AppColors.purple.withValues(alpha: 0.6)),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      for (final cat in _gameSuggestions)
                        InkWell(
                          onTap: () {
                            setState(() {
                              _gameCtrl.text = cat;
                              _gameSuggestions = [];
                            });
                          },
                          borderRadius: BorderRadius.circular(7),
                          child: Padding(
                            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 7),
                            child: Row(
                              children: [
                                const Icon(Icons.sports_esports, size: 15, color: AppColors.purple),
                                const SizedBox(width: 7),
                                Expanded(
                                  child: Text(cat, style: const TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600), maxLines: 1, overflow: TextOverflow.ellipsis),
                                ),
                              ],
                            ),
                          ),
                        ),
                    ],
                  ),
                ),
              ],
              const SizedBox(height: 8),
              Row(
                children: [
                  Expanded(child: TextField(controller: _pollCtrl, decoration: const InputDecoration(hintText: 'Encuesta: Pregunta | Op1 | Op2'))),
                  const SizedBox(width: 6),
                  FilledButton(
                    style: FilledButton.styleFrom(backgroundColor: const Color(0xFF2B2B3F), shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(9))),
                    onPressed: () {
                      if (_pollCtrl.text.trim().isEmpty) return;
                      _safeCmd('!poll new ${_pollCtrl.text.trim()}');
                      _pollCtrl.clear();
                    },
                    child: const Text('Crear', style: TextStyle(fontSize: 12, fontWeight: FontWeight.bold)),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  _btn('🔗 Links ON', AppColors.item, () => _safeCmd('!filters links enable')),
                  const SizedBox(width: 5),
                  _btn('Links OFF', AppColors.item, () => _safeCmd('!filters links disable')),
                  const SizedBox(width: 5),
                  _btn('🔠 Mayús ON', AppColors.item, () => _safeCmd('!filters caps enable')),
                  const SizedBox(width: 5),
                  _btn('Mayús OFF', AppColors.item, () => _safeCmd('!filters caps disable')),
                ],
              ),
            ],
          ),
        ),

        // 4. Chat en vivo
        AccordionSection(
          title: '💬 Chat en vivo',
          badgeText: lastChat,
          expanded: _openSection == 'chat',
          onToggle: () => _toggle('chat'),
          child: Column(
            children: [
              Container(
                height: 220,
                width: double.infinity,
                padding: const EdgeInsets.all(8),
                decoration: BoxDecoration(
                  color: AppColors.bg,
                  borderRadius: BorderRadius.circular(10),
                  border: Border.all(color: AppColors.border),
                ),
                child: c.chatLines.isEmpty
                    ? const Center(child: Text('Esperando mensajes del chat...', style: TextStyle(color: AppColors.muted, fontSize: 12)))
                    : ListView.builder(
                        controller: _chatScroll,
                        itemCount: c.chatLines.length,
                        itemBuilder: (_, i) {
                          final line = c.chatLines[i];
                          return Padding(
                            padding: const EdgeInsets.only(bottom: 5),
                            child: InkWell(
                              onTap: () {
                                if (!line.isBot) {
                                  setState(() {
                                    _targetCtrl.text = line.sender;
                                    _openSection = 'user';
                                  });
                                  c.onToast?.call('👤 @${line.sender} seleccionado para moderar');
                                }
                              },
                              child: RichText(
                                text: TextSpan(
                                  style: const TextStyle(fontSize: 12.5, height: 1.35, color: AppColors.text),
                                  children: [
                                    TextSpan(text: '[${line.timeLabel}] ', style: const TextStyle(color: AppColors.muted, fontSize: 10.5)),
                                    if (line.isMod) const TextSpan(text: '🛡️ '),
                                    TextSpan(
                                      text: '${line.sender}: ',
                                      style: TextStyle(
                                        fontWeight: FontWeight.bold,
                                        color: line.isBot
                                            ? AppColors.amber
                                            : (line.isMod ? AppColors.green : const Color(0xFFC084FC)),
                                      ),
                                    ),
                                    TextSpan(text: line.text),
                                  ],
                                ),
                              ),
                            ),
                          );
                        },
                      ),
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: _chatCtrl,
                      onSubmitted: (_) {
                        if (_chatCtrl.text.trim().isEmpty) return;
                        _safeCmd(_chatCtrl.text.trim());
                        _chatCtrl.clear();
                      },
                      decoration: const InputDecoration(hintText: 'Enviar mensaje o comando al chat...'),
                    ),
                  ),
                  const SizedBox(width: 6),
                  FilledButton(
                    style: FilledButton.styleFrom(backgroundColor: AppColors.purple, shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10))),
                    onPressed: () {
                      if (_chatCtrl.text.trim().isEmpty) return;
                      _safeCmd(_chatCtrl.text.trim());
                      _chatCtrl.clear();
                    },
                    child: const Text('Enviar', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 12)),
                  ),
                ],
              ),
            ],
          ),
        ),

        // 5. Configuración, QR y Actualizaciones
        AccordionSection(
          title: '⚙️ Config, QR y Actualizaciones',
          badgeText: ti != null ? '✅ Mod ${ti.grantedModCount}/5' : '⚠️ Escanear QR',
          badgeBg: ti != null && ti.grantedModCount == 5 ? const Color(0xFF12281D) : const Color(0xFF2A2112),
          badgeFg: ti != null && ti.grantedModCount == 5 ? const Color(0xFF86EFAC) : const Color(0xFFFCD34D),
          expanded: _openSection == 'config',
          onToggle: () => _toggle('config'),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              SizedBox(
                width: double.infinity,
                child: FilledButton.icon(
                  style: FilledButton.styleFrom(
                    backgroundColor: AppColors.purple,
                    padding: const EdgeInsets.symmetric(vertical: 12),
                    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                  ),
                  onPressed: widget.onOpenQrScanner,
                  icon: const Icon(Icons.qr_code_scanner, size: 20),
                  label: const Text('Escanear QR de mi PC (tokens y permisos)', style: TextStyle(fontWeight: FontWeight.bold)),
                ),
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  _btn('🔄 Validar Mod', const Color(0xFF2B2B3F), () => c.validatePermissions(announce: true)),
                  const SizedBox(width: 6),
                  _btn('🔑 Generar token', AppColors.item, () => launchUrl(Uri.parse('https://twitchtokengenerator.com/'), mode: LaunchMode.externalApplication)),
                ],
              ),
              const SizedBox(height: 10),
              TextField(controller: _chCtrl, decoration: const InputDecoration(labelText: 'Canal de Twitch')),
              const SizedBox(height: 7),
              TextField(controller: _userCtrl, decoration: const InputDecoration(labelText: 'Tu usuario de Twitch')),
              const SizedBox(height: 7),
              TextField(
                controller: _tokCtrl,
                obscureText: !_showToken,
                decoration: InputDecoration(
                  labelText: 'Token OAuth de Twitch',
                  suffixIcon: IconButton(
                    icon: Icon(_showToken ? Icons.visibility_off : Icons.visibility, size: 18),
                    onPressed: () => setState(() => _showToken = !_showToken),
                  ),
                ),
              ),
              const SizedBox(height: 7),
              Row(
                children: [
                  Expanded(child: TextField(controller: _ivCtrl, keyboardType: TextInputType.number, decoration: const InputDecoration(labelText: 'Intervalo (s)'))),
                  const SizedBox(width: 6),
                  Expanded(child: TextField(controller: _mdCtrl, keyboardType: TextInputType.number, decoration: const InputDecoration(labelText: 'Máx (min)'))),
                  const SizedBox(width: 6),
                  Expanded(child: TextField(controller: _arnCtrl, keyboardType: TextInputType.number, decoration: const InputDecoration(labelText: 'Cada N'))),
                ],
              ),
              SwitchListTile(
                dense: true,
                contentPadding: EdgeInsets.zero,
                title: const Text('🤖 Auto-DJ (nunca quedar en silencio)', style: TextStyle(fontSize: 12.5)),
                activeThumbColor: AppColors.green,
                value: _autoDj,
                onChanged: (v) => setState(() => _autoDj = v),
              ),
              SwitchListTile(
                dense: true,
                contentPadding: EdgeInsets.zero,
                title: const Text('✨ Recomendar cada N canciones', style: TextStyle(fontSize: 12.5)),
                activeThumbColor: AppColors.green,
                value: _autoReco,
                onChanged: (v) => setState(() => _autoReco = v),
              ),
              SwitchListTile(
                dense: true,
                contentPadding: EdgeInsets.zero,
                title: const Text('🎧 Evitar conciertos / en vivo', style: TextStyle(fontSize: 12.5)),
                activeThumbColor: AppColors.purple,
                value: _avoidLive,
                onChanged: (v) => setState(() => _avoidLive = v),
              ),
              const SizedBox(height: 4),
              Row(
                children: [
                  Expanded(
                    child: FilledButton(
                      style: FilledButton.styleFrom(backgroundColor: AppColors.purple),
                      onPressed: _saveCfg,
                      child: const Text('💾 Guardar y Conectar', style: TextStyle(fontWeight: FontWeight.bold)),
                    ),
                  ),
                  const SizedBox(width: 6),
                  FilledButton(
                    style: FilledButton.styleFrom(backgroundColor: const Color(0xFF6E1E24)),
                    onPressed: () async {
                      if (await _confirm('Borrar datos', '¿Borrar tus credenciales guardadas en este celular?')) {
                        await c.clearAllCredentials();
                        _lastCfgSig = '';
                        setState(_syncCfg);
                      }
                    },
                    child: const Text('🗑'),
                  ),
                ],
              ),
              const Divider(height: 20, color: AppColors.border),
              Row(
                children: [
                  Expanded(
                    child: Text(
                      c.updateStatusText.isEmpty ? 'Versión instalada: v${NativeBridge.appVersion}' : c.updateStatusText,
                      style: const TextStyle(color: AppColors.muted, fontSize: 11.5),
                    ),
                  ),
                  FilledButton(
                    style: FilledButton.styleFrom(
                      backgroundColor: (upd != null && upd.hasUpdate) ? AppColors.greenBg : const Color(0xFF2B2B3F),
                      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                      minimumSize: const Size(0, 32),
                    ),
                    onPressed: c.checkingUpdate || c.downloadingUpdate
                        ? null
                        : ((upd != null && upd.hasUpdate) ? c.startUpdateDownload : () => c.checkUpdates(manual: true)),
                    child: Text(
                      c.downloadingUpdate
                          ? '${c.updateProgress}%'
                          : ((upd != null && upd.hasUpdate) ? '⬇ Instalar v${upd.latestVersion}' : '🔄 Buscar update'),
                      style: const TextStyle(fontSize: 11.5, fontWeight: FontWeight.bold),
                    ),
                  ),
                ],
              ),
              if (c.downloadingUpdate) ...[
                const SizedBox(height: 6),
                LinearProgressIndicator(
                  value: c.updateProgress > 0 ? c.updateProgress / 100.0 : null,
                  color: AppColors.green,
                  backgroundColor: AppColors.bg,
                ),
              ],
            ],
          ),
        ),
      ],
    );
  }
}
