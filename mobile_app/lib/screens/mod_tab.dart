import 'package:flutter/material.dart';
import '../services/app_controller.dart';
import 'theme.dart';

class ModTab extends StatefulWidget {
  final AppController ctrl;
  final TextEditingController targetUserCtrl;
  final VoidCallback onOpenQrScanner;

  const ModTab({
    super.key,
    required this.ctrl,
    required this.targetUserCtrl,
    required this.onOpenQrScanner,
  });

  @override
  State<ModTab> createState() => _ModTabState();
}

class _ModTabState extends State<ModTab> {
  final _reasonCtrl = TextEditingController();
  final _announceCtrl = TextEditingController();
  final _titleCtrl = TextEditingController();
  final _gameCtrl = TextEditingController();
  final _pollCtrl = TextEditingController();

  @override
  void dispose() {
    _reasonCtrl.dispose();
    _announceCtrl.dispose();
    _titleCtrl.dispose();
    _gameCtrl.dispose();
    _pollCtrl.dispose();
    super.dispose();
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

  Widget _modeToggle(String text, bool active, VoidCallback onTap, {bool shield = false}) {
    final activeBg = shield ? AppColors.redBg : AppColors.greenBg;
    final activeBorder = shield ? AppColors.red : AppColors.green;
    return Expanded(
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(9),
        child: Container(
          padding: const EdgeInsets.symmetric(vertical: 10, horizontal: 6),
          decoration: BoxDecoration(
            color: active ? activeBg : AppColors.item,
            borderRadius: BorderRadius.circular(9),
            border: Border.all(color: active ? activeBorder : AppColors.border),
            boxShadow: active ? [BoxShadow(color: activeBorder.withValues(alpha: 0.35), blurRadius: 10)] : null,
          ),
          alignment: Alignment.center,
          child: Text(
            text,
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
        child: Text(label, style: const TextStyle(fontSize: 12, fontWeight: FontWeight.bold)),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final c = widget.ctrl;
    final ti = c.tokenInfo;
    final live = c.liveStatus;
    final m = c.chatModes;

    final permText = ti == null
        ? (c.tokenError ?? 'Escanea el QR de tu PC para cargar permisos Mod')
        : (ti.grantedModCount == 5
            ? '✅ Permisos Mod completos (${ti.login} • 5/5)'
            : '⚠️ Permisos Mod: ${ti.grantedModCount}/5 (${ti.login})');
    final permColor = ti == null
        ? AppColors.amber
        : (ti.grantedModCount == 5 ? AppColors.green : AppColors.amber);

    final activeModes = m.activeLabels;

    return ListView(
      padding: const EdgeInsets.fromLTRB(10, 10, 10, 24),
      children: [
        // 1. Moderator Permissions Bar
        studioCard(
          padding: const EdgeInsets.symmetric(horizontal: 11, vertical: 9),
          child: Row(
            children: [
              Expanded(
                child: Text(permText, style: TextStyle(color: permColor, fontSize: 12, fontWeight: FontWeight.bold)),
              ),
              const SizedBox(width: 6),
              InkWell(
                onTap: () => c.validatePermissions(announce: true),
                child: statusPill('🔄 Validar', bg: const Color(0xFF2B2B3F), fg: Colors.white),
              ),
              const SizedBox(width: 5),
              InkWell(
                onTap: widget.onOpenQrScanner,
                child: statusPill('📷 QR', bg: AppColors.purple, fg: Colors.white),
              ),
            ],
          ),
        ),
        const SizedBox(height: 10),

        // 2. Live Stream Dashboard
        studioCard(
          bg: live.isLive ? const Color(0xFF231218) : const Color(0xFF121A26),
          border: live.isLive ? const Color(0xFF7F1D1D) : const Color(0xFF253852),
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
                    c.nightbotVolume != null ? '🔊 Vol: ${c.nightbotVolume}%' : '🔊 Vol: --%',
                    bg: c.nightbotVolume != null ? const Color(0xFF12281D) : AppColors.item,
                    fg: c.nightbotVolume != null ? AppColors.green : AppColors.muted,
                  ),
                ],
              ),
              const SizedBox(height: 6),
              Text('📝 Título: ${live.title.isEmpty ? '—' : live.title}', style: const TextStyle(fontSize: 12)),
              const SizedBox(height: 2),
              Text('🎮 Juego: ${live.gameName.isEmpty ? '—' : live.gameName}', style: const TextStyle(color: AppColors.muted, fontSize: 12)),
            ],
          ),
        ),
        const SizedBox(height: 10),

        // 3. User Moderation
        studioCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text('👤 Moderar usuario', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 13, color: AppColors.green)),
              const SizedBox(height: 6),
              if (c.recentChatters.isEmpty)
                const Text('Aquí aparecerán los usuarios activos del chat para elegirlos con 1 toque.', style: TextStyle(color: AppColors.muted, fontSize: 11.5))
              else
                Wrap(
                  spacing: 6,
                  runSpacing: 6,
                  children: c.recentChatters
                      .map((u) => InkWell(
                            onTap: () => widget.targetUserCtrl.text = u,
                            child: statusPill('@$u', bg: AppColors.item, fg: AppColors.text),
                          ))
                      .toList(),
                ),
              const SizedBox(height: 8),
              Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: widget.targetUserCtrl,
                      decoration: const InputDecoration(hintText: 'Usuario (ej: viewer123)'),
                    ),
                  ),
                  const SizedBox(width: 6),
                  Expanded(
                    child: TextField(
                      controller: _reasonCtrl,
                      decoration: const InputDecoration(hintText: 'Motivo (opcional)'),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  _btn('🔗 Permit', AppColors.purple, () {
                    final u = widget.targetUserCtrl.text.trim().replaceFirst(RegExp(r'^@'), '');
                    if (u.isEmpty) return;
                    try {
                      c.sendRawChat('!permit $u');
                      c.onToast?.call('🔗 Permit enviado a @$u');
                    } catch (e) {
                      c.onToast?.call('⚠️ $e');
                    }
                  }),
                  const SizedBox(width: 6),
                  _btn('⏱ 1m', AppColors.amberBg, () => c.modTimeoutOrBan(widget.targetUserCtrl.text, durationSeconds: 60, reason: _reasonCtrl.text)),
                  const SizedBox(width: 6),
                  _btn('⏱ 5m', AppColors.amberBg, () => c.modTimeoutOrBan(widget.targetUserCtrl.text, durationSeconds: 300, reason: _reasonCtrl.text)),
                ],
              ),
              const SizedBox(height: 6),
              Row(
                children: [
                  _btn('⏱ 10m', AppColors.amberBg, () => c.modTimeoutOrBan(widget.targetUserCtrl.text, durationSeconds: 600, reason: _reasonCtrl.text)),
                  const SizedBox(width: 6),
                  _btn('🔨 Ban', const Color(0xFF7F1D1D), () async {
                    final u = widget.targetUserCtrl.text.trim().replaceFirst(RegExp(r'^@'), '');
                    if (u.isEmpty) return;
                    if (await _confirm('Confirmar Ban', '¿Seguro que quieres BANEAR permanentemente a @$u?')) {
                      c.modTimeoutOrBan(u, reason: _reasonCtrl.text);
                    }
                  }),
                  const SizedBox(width: 6),
                  _btn('✅ Unban', const Color(0xFF1E6B47), () => c.modUnban(widget.targetUserCtrl.text)),
                ],
              ),
            ],
          ),
        ),
        const SizedBox(height: 10),

        // 4. Glowing Chat Modes & Shield Mode & Announcements
        studioCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  const Text('💬 Modos del chat', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 13, color: AppColors.purple)),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Align(
                      alignment: Alignment.centerRight,
                      child: statusPill(
                        activeModes.isEmpty ? '● Chat normal' : '● ${activeModes.join(' • ')}',
                        bg: activeModes.isEmpty
                            ? AppColors.item
                            : (m.shieldMode ? const Color(0xFF3B1117) : const Color(0xFF12281D)),
                        fg: activeModes.isEmpty
                            ? AppColors.muted
                            : (m.shieldMode ? const Color(0xFFFCA5A5) : const Color(0xFF86EFAC)),
                      ),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  _modeToggle(m.slowMode ? '○ Lento OFF' : '● Lento: OFF', !m.slowMode, () => c.modPatchChatMode({'slow_mode': false})),
                  const SizedBox(width: 6),
                  _modeToggle(
                    m.slowMode && m.slowWaitSeconds > 0 && m.slowWaitSeconds <= 15 ? '● Lento ${m.slowWaitSeconds}s' : '○ Lento 10s',
                    m.slowMode && m.slowWaitSeconds > 0 && m.slowWaitSeconds <= 15,
                    () => c.modPatchChatMode({'slow_mode': true, 'slow_mode_wait_time': 10}),
                  ),
                  const SizedBox(width: 6),
                  _modeToggle(
                    m.slowMode && m.slowWaitSeconds > 15 ? '● Lento ${m.slowWaitSeconds}s' : '○ Lento 30s',
                    m.slowMode && m.slowWaitSeconds > 15,
                    () => c.modPatchChatMode({'slow_mode': true, 'slow_mode_wait_time': 30}),
                  ),
                ],
              ),
              const SizedBox(height: 6),
              Row(
                children: [
                  _modeToggle(
                    m.followerMode ? '● Seguidores: ON' : '○ Seguidores',
                    m.followerMode,
                    () => c.modPatchChatMode(m.followerMode ? {'follower_mode': false} : {'follower_mode': true, 'follower_mode_duration': 10}),
                  ),
                  const SizedBox(width: 6),
                  _modeToggle(
                    m.subscriberMode ? '● Subs: ON' : '○ Solo Subs',
                    m.subscriberMode,
                    () => c.modPatchChatMode({'subscriber_mode': !m.subscriberMode}),
                  ),
                  const SizedBox(width: 6),
                  _modeToggle(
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
                  _modeToggle(
                    m.shieldMode ? '● ESCUDO: ON' : '○ ESCUDO: OFF',
                    m.shieldMode,
                    () async {
                      if (!m.shieldMode) {
                        if (!await _confirm('Activar Modo Escudo', '¿Activar Modo Escudo (protección anti-raid)?')) return;
                      }
                      c.modToggleShield();
                    },
                    shield: true,
                  ),
                ],
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: _announceCtrl,
                      decoration: const InputDecoration(hintText: '📢 Mensaje de anuncio destacado...'),
                    ),
                  ),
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
        const SizedBox(height: 10),

        // 5. Nightbot Stream Tools (Title, Game, Poll, Filters)
        studioCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text('📺 Stream y Nightbot', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 13, color: AppColors.amber)),
              const SizedBox(height: 8),
              Row(
                children: [
                  Expanded(child: TextField(controller: _titleCtrl, decoration: const InputDecoration(hintText: 'Nuevo título del stream...'))),
                  const SizedBox(width: 6),
                  FilledButton(
                    style: FilledButton.styleFrom(backgroundColor: const Color(0xFF2B2B3F), shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(9))),
                    onPressed: () {
                      if (_titleCtrl.text.trim().isEmpty) return;
                      try {
                        c.sendRawChat('!title ${_titleCtrl.text.trim()}');
                        _titleCtrl.clear();
                        Future.delayed(const Duration(seconds: 3), () => c.refreshLiveAndModes());
                      } catch (e) {
                        c.onToast?.call('⚠️ $e');
                      }
                    },
                    child: const Text('Título', style: TextStyle(fontSize: 12, fontWeight: FontWeight.bold)),
                  ),
                ],
              ),
              const SizedBox(height: 6),
              Row(
                children: [
                  Expanded(child: TextField(controller: _gameCtrl, decoration: const InputDecoration(hintText: 'Nuevo juego / categoría...'))),
                  const SizedBox(width: 6),
                  FilledButton(
                    style: FilledButton.styleFrom(backgroundColor: const Color(0xFF2B2B3F), shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(9))),
                    onPressed: () {
                      if (_gameCtrl.text.trim().isEmpty) return;
                      try {
                        c.sendRawChat('!game ${_gameCtrl.text.trim()}');
                        _gameCtrl.clear();
                        Future.delayed(const Duration(seconds: 3), () => c.refreshLiveAndModes());
                      } catch (e) {
                        c.onToast?.call('⚠️ $e');
                      }
                    },
                    child: const Text('Juego', style: TextStyle(fontSize: 12, fontWeight: FontWeight.bold)),
                  ),
                ],
              ),
              const SizedBox(height: 6),
              Row(
                children: [
                  Expanded(child: TextField(controller: _pollCtrl, decoration: const InputDecoration(hintText: 'Encuesta: Pregunta | Op1 | Op2'))),
                  const SizedBox(width: 6),
                  FilledButton(
                    style: FilledButton.styleFrom(backgroundColor: const Color(0xFF2B2B3F), shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(9))),
                    onPressed: () {
                      if (_pollCtrl.text.trim().isEmpty) return;
                      try {
                        c.sendRawChat('!poll new ${_pollCtrl.text.trim()}');
                        _pollCtrl.clear();
                      } catch (e) {
                        c.onToast?.call('⚠️ $e');
                      }
                    },
                    child: const Text('Crear', style: TextStyle(fontSize: 12, fontWeight: FontWeight.bold)),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  _btn('🔗 Links ON', AppColors.item, () => _safeCmd(c, '!filters links enable')),
                  const SizedBox(width: 5),
                  _btn('Links OFF', AppColors.item, () => _safeCmd(c, '!filters links disable')),
                  const SizedBox(width: 5),
                  _btn('🔠 Mayús ON', AppColors.item, () => _safeCmd(c, '!filters caps enable')),
                  const SizedBox(width: 5),
                  _btn('Mayús OFF', AppColors.item, () => _safeCmd(c, '!filters caps disable')),
                ],
              ),
            ],
          ),
        ),
      ],
    );
  }

  void _safeCmd(AppController c, String cmd) {
    try {
      c.sendRawChat(cmd);
      c.onToast?.call('✅ Enviado: $cmd');
    } catch (e) {
      c.onToast?.call('⚠️ $e');
    }
  }
}
