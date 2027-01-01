import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';
import '../services/app_controller.dart';
import '../services/models.dart';
import '../services/native_bridge.dart';
import 'theme.dart';

class ConfigTab extends StatefulWidget {
  final AppController ctrl;
  final VoidCallback onOpenQrScanner;

  const ConfigTab({super.key, required this.ctrl, required this.onOpenQrScanner});

  @override
  State<ConfigTab> createState() => _ConfigTabState();
}

class _ConfigTabState extends State<ConfigTab> {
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
  String _lastLoadedSig = '';

  @override
  void initState() {
    super.initState();
    _syncFromController();
  }

  void _syncFromController() {
    final s = widget.ctrl.settings;
    final sig = '${s.channel}|${s.username}|${s.oauthToken}|${s.autoDj}|${s.autoRecommendEnabled}|${s.autoRecommendEveryN}|${s.intervalSeconds}|${s.maxDurationMinutes}|${s.avoidLiveVersions}';
    if (sig == _lastLoadedSig) return;
    _lastLoadedSig = sig;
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

  @override
  void dispose() {
    _chCtrl.dispose();
    _userCtrl.dispose();
    _tokCtrl.dispose();
    _prefCtrl.dispose();
    _ivCtrl.dispose();
    _mdCtrl.dispose();
    _arnCtrl.dispose();
    super.dispose();
  }

  Future<void> _save() async {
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
    _syncFromController();
    final c = widget.ctrl;
    final upd = c.updateInfo;

    return ListView(
      padding: const EdgeInsets.fromLTRB(10, 10, 10, 24),
      children: [
        // 1. Primary QR Import Card
        studioCard(
          bg: const Color(0xFF1A1429),
          border: AppColors.purple,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text('📷 Importar desde tu computadora con QR', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 14, color: Colors.white)),
              const SizedBox(height: 6),
              const Text(
                'Abre la pestaña 📱 Móvil en tu PC → pulsa "Mostrar QR de configuración" y escanéalo aquí.\nCopia automáticamente tu canal, usuario, token de Moderador, Auto-DJ y cada 2 canciones.',
                style: TextStyle(color: AppColors.muted, fontSize: 12),
              ),
              const SizedBox(height: 10),
              SizedBox(
                width: double.infinity,
                child: FilledButton.icon(
                  style: FilledButton.styleFrom(
                    backgroundColor: AppColors.purple,
                    padding: const EdgeInsets.symmetric(vertical: 13),
                    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                  ),
                  onPressed: widget.onOpenQrScanner,
                  icon: const Icon(Icons.qr_code_scanner),
                  label: const Text('Escanear QR de mi PC', style: TextStyle(fontSize: 14, fontWeight: FontWeight.bold)),
                ),
              ),
            ],
          ),
        ),
        const SizedBox(height: 10),

        // 2. Manual Credentials & Automation Settings
        studioCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  const Text('🔑 Credenciales y ajustes', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 13)),
                  const Spacer(),
                  TextButton(
                    onPressed: () => launchUrl(Uri.parse('https://twitchtokengenerator.com/'), mode: LaunchMode.externalApplication),
                    child: const Text('Generar token', style: TextStyle(fontSize: 12, color: AppColors.purple)),
                  ),
                ],
              ),
              TextField(controller: _chCtrl, decoration: const InputDecoration(labelText: 'Canal de Twitch (ej: prynz77mx)')),
              const SizedBox(height: 8),
              TextField(controller: _userCtrl, decoration: const InputDecoration(labelText: 'Tu usuario de Twitch')),
              const SizedBox(height: 8),
              TextField(
                controller: _tokCtrl,
                obscureText: !_showToken,
                decoration: InputDecoration(
                  labelText: 'Token OAuth de Twitch (con permisos Mod)',
                  suffixIcon: IconButton(
                    icon: Icon(_showToken ? Icons.visibility_off : Icons.visibility, size: 18),
                    onPressed: () => setState(() => _showToken = !_showToken),
                  ),
                ),
              ),
              const SizedBox(height: 8),
              TextField(controller: _prefCtrl, decoration: const InputDecoration(labelText: 'Comando Nightbot (!songs request)')),
              const SizedBox(height: 8),
              Row(
                children: [
                  Expanded(child: TextField(controller: _ivCtrl, keyboardType: TextInputType.number, decoration: const InputDecoration(labelText: 'Intervalo (seg)'))),
                  const SizedBox(width: 6),
                  Expanded(child: TextField(controller: _mdCtrl, keyboardType: TextInputType.number, decoration: const InputDecoration(labelText: 'Dur. máx (min)'))),
                  const SizedBox(width: 6),
                  Expanded(child: TextField(controller: _arnCtrl, keyboardType: TextInputType.number, decoration: const InputDecoration(labelText: 'Cada N canc.'))),
                ],
              ),
              const SizedBox(height: 6),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('🤖 Auto-DJ (nunca quedar en silencio)', style: TextStyle(fontSize: 13)),
                activeThumbColor: AppColors.green,
                value: _autoDj,
                onChanged: (v) => setState(() => _autoDj = v),
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('✨ Enviar 1 recomendación cada N canciones', style: TextStyle(fontSize: 13)),
                activeThumbColor: AppColors.green,
                value: _autoReco,
                onChanged: (v) => setState(() => _autoReco = v),
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('🎧 Evitar conciertos / versiones en vivo', style: TextStyle(fontSize: 13)),
                activeThumbColor: AppColors.purple,
                value: _avoidLive,
                onChanged: (v) => setState(() => _avoidLive = v),
              ),
              const SizedBox(height: 6),
              Row(
                children: [
                  Expanded(
                    child: FilledButton(
                      style: FilledButton.styleFrom(backgroundColor: AppColors.purple, padding: const EdgeInsets.symmetric(vertical: 12)),
                      onPressed: _save,
                      child: const Text('💾 Guardar y Conectar', style: TextStyle(fontWeight: FontWeight.bold)),
                    ),
                  ),
                  const SizedBox(width: 8),
                  FilledButton(
                    style: FilledButton.styleFrom(backgroundColor: const Color(0xFF6E1E24), padding: const EdgeInsets.symmetric(vertical: 12, horizontal: 14)),
                    onPressed: () async {
                      final ok = await showDialog<bool>(
                        context: context,
                        builder: (ctx) => AlertDialog(
                          backgroundColor: AppColors.panel,
                          title: const Text('Borrar credenciales'),
                          content: const Text('¿Seguro que quieres borrar tus tokens guardados en este celular?'),
                          actions: [
                            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancelar')),
                            FilledButton(
                              style: FilledButton.styleFrom(backgroundColor: AppColors.redBg),
                              onPressed: () => Navigator.pop(ctx, true),
                              child: const Text('Borrar'),
                            ),
                          ],
                        ),
                      );
                      if (ok == true) {
                        await c.clearAllCredentials();
                        _lastLoadedSig = '';
                        setState(_syncFromController);
                      }
                    },
                    child: const Text('🗑'),
                  ),
                ],
              ),
            ],
          ),
        ),
        const SizedBox(height: 10),

        // 3. Remote GitHub Auto-Updater
        studioCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  const Text('📦 Actualizaciones desde GitHub', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 13)),
                  const Spacer(),
                  statusPill('v${NativeBridge.appVersion}', bg: AppColors.item, fg: AppColors.text),
                ],
              ),
              const SizedBox(height: 6),
              Text(
                c.updateStatusText.isEmpty
                    ? 'Se actualiza remotamente desde GitHub Releases sin volver a escanear nada.'
                    : c.updateStatusText,
                style: const TextStyle(color: AppColors.muted, fontSize: 12),
              ),
              if (c.downloadingUpdate) ...[
                const SizedBox(height: 8),
                LinearProgressIndicator(
                  value: c.updateProgress > 0 ? c.updateProgress / 100.0 : null,
                  color: AppColors.green,
                  backgroundColor: AppColors.bg,
                ),
              ],
              const SizedBox(height: 8),
              Row(
                children: [
                  Expanded(
                    child: FilledButton(
                      style: FilledButton.styleFrom(backgroundColor: const Color(0xFF2B2B3F)),
                      onPressed: c.checkingUpdate ? null : () => c.checkUpdates(manual: true),
                      child: Text(c.checkingUpdate ? 'Buscando...' : '🔄 Buscar actualizaciones'),
                    ),
                  ),
                  if (upd != null && upd.hasUpdate) ...[
                    const SizedBox(width: 8),
                    FilledButton(
                      style: FilledButton.styleFrom(backgroundColor: AppColors.greenBg),
                      onPressed: c.downloadingUpdate ? null : c.startUpdateDownload,
                      child: Text('⬇ Instalar v${upd.latestVersion}', style: const TextStyle(fontWeight: FontWeight.bold)),
                    ),
                  ],
                ],
              ),
            ],
          ),
        ),
      ],
    );
  }
}
