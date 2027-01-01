import 'package:flutter/material.dart';
import 'screens/chat_tab.dart';
import 'screens/config_tab.dart';
import 'screens/mod_tab.dart';
import 'screens/music_tab.dart';
import 'screens/qr_scanner_screen.dart';
import 'screens/theme.dart';
import 'screens/twitch_player_widget.dart';
import 'services/app_controller.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const NightbotModApp());
}

class NightbotModApp extends StatelessWidget {
  const NightbotModApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Música para Nightbot',
      debugShowCheckedModeBanner: false,
      theme: buildStudioTheme(),
      home: const HomeShell(),
    );
  }
}

class HomeShell extends StatefulWidget {
  const HomeShell({super.key});

  @override
  State<HomeShell> createState() => _HomeShellState();
}

class _HomeShellState extends State<HomeShell> {
  final AppController _ctrl = AppController();
  final TextEditingController _modTargetCtrl = TextEditingController();
  int _tabIndex = 0;
  bool _showStream = false;

  @override
  void initState() {
    super.initState();
    _ctrl.onToast = (msg) {
      if (!mounted) return;
      ScaffoldMessenger.of(context)
        ..hideCurrentSnackBar()
        ..showSnackBar(
          SnackBar(
            content: Text(msg, style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w600)),
            backgroundColor: const Color(0xFF1F2937),
            behavior: SnackBarBehavior.floating,
            duration: const Duration(seconds: 3),
          ),
        );
    };
    _ctrl.init().then((_) {
      if (mounted && !_ctrl.settings.hasCredentials) {
        setState(() => _tabIndex = 3);
      }
    });
  }

  @override
  void dispose() {
    _modTargetCtrl.dispose();
    _ctrl.dispose();
    super.dispose();
  }

  Future<void> _openQrScanner() async {
    final scanned = await Navigator.of(context).push<String>(
      MaterialPageRoute(builder: (_) => const QrScannerScreen()),
    );
    if (scanned != null && scanned.isNotEmpty) {
      final ok = await _ctrl.importFromQrText(scanned);
      if (ok && mounted) {
        setState(() => _tabIndex = 0);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: _ctrl,
      builder: (context, _) {
        final ch = _ctrl.settings.normalizedChannel;
        final live = _ctrl.liveStatus;
        final upd = _ctrl.updateInfo;

        return Scaffold(
          appBar: AppBar(
            toolbarHeight: 60,
            titleSpacing: 12,
            title: Row(
              children: [
                Container(
                  width: 34,
                  height: 34,
                  decoration: BoxDecoration(color: AppColors.purple, borderRadius: BorderRadius.circular(9)),
                  alignment: Alignment.center,
                  child: const Text('🎵', style: TextStyle(fontSize: 16)),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Wrap(
                        spacing: 5,
                        runSpacing: 2,
                        crossAxisAlignment: WrapCrossAlignment.center,
                        children: [
                          Text(
                            ch.isEmpty ? 'Nightbot Mod' : '#$ch',
                            style: const TextStyle(fontSize: 14, fontWeight: FontWeight.bold),
                          ),
                          if (live.isLive)
                            statusPill('🔴 ${live.viewerCount}', bg: const Color(0xFF3B1117), fg: const Color(0xFFFCA5A5)),
                          if (_ctrl.nightbotVolume != null)
                            statusPill('🔊 ${_ctrl.nightbotVolume}%', bg: const Color(0xFF12281D), fg: AppColors.green),
                          if (_ctrl.isMod)
                            statusPill('🛡️ MOD', bg: const Color(0xFF12281D), fg: AppColors.green),
                        ],
                      ),
                      Text(
                        _ctrl.ircStatus,
                        style: const TextStyle(color: AppColors.muted, fontSize: 11),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ],
                  ),
                ),
              ],
            ),
            actions: [
              IconButton(
                tooltip: _showStream ? 'Ocultar stream' : 'Ver stream en vivo',
                icon: Icon(
                  _showStream ? Icons.live_tv : Icons.tv,
                  color: _showStream ? AppColors.green : AppColors.purple,
                ),
                onPressed: () {
                  if (ch.isEmpty) {
                    _ctrl.onToast?.call('Primero carga tu canal con el QR en ⚙️ Config');
                    return;
                  }
                  setState(() => _showStream = !_showStream);
                },
              ),
              IconButton(
                tooltip: 'Actualizar todo',
                icon: const Icon(Icons.refresh),
                onPressed: () => _ctrl.refreshAll(announce: true),
              ),
            ],
          ),
          body: Column(
            children: [
              // Optional Docked Live Twitch Stream Player
              if (_showStream && ch.isNotEmpty)
                TwitchPlayerWidget(
                  channel: ch,
                  onClose: () => setState(() => _showStream = false),
                ),

              // Remote GitHub Update Banner
              if (upd != null && upd.hasUpdate)
                Container(
                  width: double.infinity,
                  margin: const EdgeInsets.fromLTRB(10, 8, 10, 0),
                  padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                  decoration: BoxDecoration(
                    color: const Color(0xFF14532D),
                    borderRadius: BorderRadius.circular(10),
                    border: Border.all(color: AppColors.green),
                  ),
                  child: Row(
                    children: [
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              '⬇ Actualización v${upd.latestVersion} disponible',
                              style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 12.5),
                            ),
                            Text(
                              _ctrl.downloadingUpdate ? _ctrl.updateStatusText : 'Descarga e instala directo desde GitHub',
                              style: const TextStyle(color: Color(0xFFBBF7D0), fontSize: 11),
                            ),
                          ],
                        ),
                      ),
                      FilledButton(
                        style: FilledButton.styleFrom(
                          backgroundColor: AppColors.greenBg,
                          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                          minimumSize: const Size(0, 30),
                        ),
                        onPressed: _ctrl.downloadingUpdate ? null : _ctrl.startUpdateDownload,
                        child: Text(_ctrl.downloadingUpdate ? '${_ctrl.updateProgress}%' : 'Actualizar'),
                      ),
                    ],
                  ),
                ),

              Expanded(
                child: IndexedStack(
                  index: _tabIndex,
                  children: [
                    MusicTab(ctrl: _ctrl),
                    ModTab(
                      ctrl: _ctrl,
                      targetUserCtrl: _modTargetCtrl,
                      onOpenQrScanner: _openQrScanner,
                    ),
                    ChatTab(
                      ctrl: _ctrl,
                      onPickUserForMod: (user) {
                        _modTargetCtrl.text = user;
                        setState(() => _tabIndex = 1);
                        _ctrl.onToast?.call('👤 @$user seleccionado en Moderador');
                      },
                    ),
                    ConfigTab(
                      ctrl: _ctrl,
                      onOpenQrScanner: _openQrScanner,
                    ),
                  ],
                ),
              ),
            ],
          ),
          bottomNavigationBar: NavigationBar(
            backgroundColor: AppColors.header,
            indicatorColor: AppColors.purple.withValues(alpha: 0.25),
            selectedIndex: _tabIndex,
            onDestinationSelected: (i) => setState(() => _tabIndex = i),
            destinations: const [
              NavigationDestination(icon: Icon(Icons.music_note_outlined), selectedIcon: Icon(Icons.music_note, color: AppColors.purple), label: 'Música'),
              NavigationDestination(icon: Icon(Icons.shield_outlined), selectedIcon: Icon(Icons.shield, color: AppColors.green), label: 'Moderador'),
              NavigationDestination(icon: Icon(Icons.chat_bubble_outline), selectedIcon: Icon(Icons.chat_bubble, color: AppColors.purple), label: 'Chat'),
              NavigationDestination(icon: Icon(Icons.settings_outlined), selectedIcon: Icon(Icons.settings, color: AppColors.purple), label: 'Config'),
            ],
          ),
        );
      },
    );
  }
}
