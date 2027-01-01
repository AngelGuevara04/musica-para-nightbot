import 'package:flutter/material.dart';
import '../services/app_controller.dart';
import '../services/models.dart';
import 'theme.dart';

/// Dedicated Nightbot & Music tab with always-visible player + single-open accordion for Queue / Search.
class MusicTab extends StatefulWidget {
  final AppController ctrl;

  const MusicTab({super.key, required this.ctrl});

  @override
  State<MusicTab> createState() => _MusicTabState();
}

class _MusicTabState extends State<MusicTab> {
  final _searchCtrl = TextEditingController();
  double? _draggingVol;
  // Single-open accordion: 'queue' or 'search' (or '')
  String _openSection = 'queue';

  @override
  void dispose() {
    _searchCtrl.dispose();
    super.dispose();
  }

  void _toggle(String key) {
    setState(() {
      _openSection = (_openSection == key) ? '' : key;
    });
  }

  Widget _actionBtn(String label, Color bg, VoidCallback onTap) {
    return Expanded(
      child: FilledButton(
        style: FilledButton.styleFrom(
          backgroundColor: bg,
          foregroundColor: Colors.white,
          padding: const EdgeInsets.symmetric(vertical: 9, horizontal: 4),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(8)),
          minimumSize: const Size(0, 36),
        ),
        onPressed: onTap,
        child: Text(label, style: const TextStyle(fontSize: 12, fontWeight: FontWeight.bold), overflow: TextOverflow.ellipsis),
      ),
    );
  }

  Widget _glowToggle(String label, bool active, VoidCallback onTap) {
    return Expanded(
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(9),
        child: Container(
          padding: const EdgeInsets.symmetric(vertical: 9, horizontal: 6),
          decoration: BoxDecoration(
            color: active ? AppColors.greenBg : AppColors.item,
            borderRadius: BorderRadius.circular(9),
            border: Border.all(color: active ? AppColors.green : AppColors.border),
            boxShadow: active ? [BoxShadow(color: AppColors.green.withValues(alpha: 0.28), blurRadius: 10)] : null,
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

  @override
  Widget build(BuildContext context) {
    final c = widget.ctrl;
    final nb = c.nightbotState;
    final curVol = _draggingVol ?? (c.nightbotVolume?.toDouble() ?? 50.0);
    final n = c.settings.autoRecommendEveryN;

    return ListView(
      padding: const EdgeInsets.fromLTRB(10, 10, 10, 20),
      children: [
        // Always-visible Nightbot Player + Volume + Automation strip
        studioCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  const Text('📻 Nightbot', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 13.5)),
                  const Spacer(),
                  if (nb != null)
                    statusPill(
                      nb.requestsEnabled ? '● Pedidos ON' : '● Pedidos OFF',
                      bg: nb.requestsEnabled ? const Color(0xFF12281D) : const Color(0xFF2A2112),
                      fg: nb.requestsEnabled ? const Color(0xFF86EFAC) : const Color(0xFFFCD34D),
                    ),
                  const SizedBox(width: 6),
                  InkWell(
                    onTap: () => c.setKeepAlive(!c.keepAliveActive),
                    borderRadius: BorderRadius.circular(999),
                    child: statusPill(
                      c.keepAliveActive ? '🔋 2do plano' : '○ 2do plano',
                      bg: c.keepAliveActive ? AppColors.greenBg : AppColors.item,
                      fg: c.keepAliveActive ? Colors.white : AppColors.muted,
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              if (nb?.currentSong != null)
                Container(
                  padding: const EdgeInsets.all(9),
                  decoration: BoxDecoration(
                    color: AppColors.nowPlaying,
                    borderRadius: BorderRadius.circular(10),
                    border: Border.all(color: AppColors.purple),
                  ),
                  child: Row(
                    children: [
                      const Icon(Icons.play_arrow_rounded, color: AppColors.purple, size: 20),
                      const SizedBox(width: 6),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(nb!.currentSong!.title, style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 12.5), maxLines: 1, overflow: TextOverflow.ellipsis),
                            Text('${nb.currentSong!.formattedDuration} • ${nb.currentSong!.requester}', style: const TextStyle(color: AppColors.muted, fontSize: 11)),
                          ],
                        ),
                      ),
                    ],
                  ),
                )
              else
                const Text('Sin canción sonando en Nightbot.', style: TextStyle(color: AppColors.muted, fontSize: 12)),
              const SizedBox(height: 8),
              Row(
                children: [
                  _actionBtn('▶ Play', const Color(0xFF1E6B47), () => c.nightbotCommand('play')),
                  const SizedBox(width: 5),
                  _actionBtn('⏸ Pausa', const Color(0xFF2B2B3F), () => c.nightbotCommand('pause')),
                  const SizedBox(width: 5),
                  _actionBtn('⏭ Saltar', AppColors.amberBg, () => c.nightbotCommand('skip')),
                  const SizedBox(width: 5),
                  _actionBtn('💾 Guardar', AppColors.purple, () => c.nightbotCommand('save')),
                ],
              ),
              const SizedBox(height: 4),
              Row(
                children: [
                  Text('🔊 ${curVol.round()}%', style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 12)),
                  Expanded(
                    child: Slider(
                      value: curVol.clamp(0, 100),
                      min: 0,
                      max: 100,
                      divisions: 20,
                      activeColor: AppColors.green,
                      onChanged: (v) => setState(() => _draggingVol = v),
                      onChangeEnd: (v) => setState(() => _draggingVol = v),
                    ),
                  ),
                  FilledButton(
                    style: FilledButton.styleFrom(
                      backgroundColor: AppColors.purple,
                      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                      minimumSize: const Size(0, 28),
                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(7)),
                    ),
                    onPressed: () {
                      final v = curVol.round();
                      setState(() => _draggingVol = null);
                      c.nightbotCommand('volume', arg: '$v');
                    },
                    child: const Text('Aplicar', style: TextStyle(fontSize: 11, fontWeight: FontWeight.bold)),
                  ),
                  const SizedBox(width: 4),
                  InkWell(
                    onTap: () => c.nightbotCommand('volume'),
                    child: Container(
                      padding: const EdgeInsets.all(5),
                      decoration: BoxDecoration(color: AppColors.item, borderRadius: BorderRadius.circular(7), border: Border.all(color: AppColors.border)),
                      child: const Icon(Icons.refresh, size: 15, color: AppColors.text),
                    ),
                  ),
                ],
              ),
              Container(
                width: double.infinity,
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                decoration: BoxDecoration(
                  color: AppColors.bg,
                  borderRadius: BorderRadius.circular(8),
                  border: Border.all(color: c.timerHighlight ? const Color(0xFF1E6B47) : AppColors.border),
                ),
                child: Text(
                  c.timerText,
                  textAlign: TextAlign.center,
                  style: TextStyle(
                    color: c.timerHighlight ? const Color(0xFF86EFAC) : AppColors.muted,
                    fontSize: 11.5,
                    fontWeight: FontWeight.bold,
                  ),
                ),
              ),
              const SizedBox(height: 7),
              Row(
                children: [
                  _actionBtn(c.autoRunning ? '⏸ Pausar' : '▶ Auto', c.autoRunning ? AppColors.amberBg : AppColors.purple, c.toggleAutoRunning),
                  const SizedBox(width: 6),
                  _glowToggle(c.settings.autoDj ? '● Auto-DJ: ON' : '○ Auto-DJ', c.settings.autoDj, c.toggleAutoDj),
                  const SizedBox(width: 6),
                  _glowToggle(
                    c.busyAutoFetch ? '⏳ Enviando...' : (c.settings.autoRecommendEnabled ? '● Cada $n: ${c.songsSinceReco}/$n' : '○ Cada $n'),
                    c.settings.autoRecommendEnabled,
                    c.toggleAutoRecoEvery,
                  ),
                ],
              ),
            ],
          ),
        ),
        const SizedBox(height: 10),

        // Accordion 1: Cola del stream + tu cola
        AccordionSection(
          title: '📋 Cola de canciones',
          badgeText: 'Stream: ${nb?.upcoming.length ?? 0} • Tuya: ${c.localQueue.length}',
          expanded: _openSection == 'queue',
          onToggle: () => _toggle('queue'),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  const Text('Canciones en espera', style: TextStyle(color: AppColors.muted, fontSize: 11.5)),
                  const Spacer(),
                  FilledButton(
                    style: FilledButton.styleFrom(
                      backgroundColor: AppColors.purple,
                      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
                      minimumSize: const Size(0, 28),
                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(7)),
                    ),
                    onPressed: c.sendNextFromQueue,
                    child: const Text('⏭ Pedir sig.', style: TextStyle(fontSize: 11, fontWeight: FontWeight.bold)),
                  ),
                ],
              ),
              if ((nb?.upcoming.isEmpty ?? true) && c.localQueue.isEmpty)
                const Padding(
                  padding: EdgeInsets.only(top: 6),
                  child: Text('No hay canciones en espera.', style: TextStyle(color: AppColors.muted, fontSize: 12)),
                ),
              if (nb != null)
                for (int i = 0; i < nb.upcoming.length; i++)
                  Container(
                    margin: const EdgeInsets.only(top: 6),
                    padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 7),
                    decoration: BoxDecoration(
                      color: AppColors.streamItem,
                      borderRadius: BorderRadius.circular(10),
                      border: Border.all(color: const Color(0xFF24354F)),
                    ),
                    child: Row(
                      children: [
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text('#${i + 1} ${nb.upcoming[i].title}', style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 12.5), maxLines: 1, overflow: TextOverflow.ellipsis),
                              Text('Stream • ${nb.upcoming[i].formattedDuration} • ${nb.upcoming[i].requester}', style: const TextStyle(color: AppColors.muted, fontSize: 11)),
                            ],
                          ),
                        ),
                        if (i > 0)
                          IconButton(
                            icon: const Icon(Icons.arrow_upward, size: 18, color: AppColors.purple),
                            onPressed: () => c.nightbotCommand('promote', arg: '${i + 1}'),
                            visualDensity: VisualDensity.compact,
                          ),
                        IconButton(
                          icon: const Icon(Icons.delete_outline, size: 18, color: AppColors.red),
                          onPressed: () => c.nightbotCommand('delete', arg: '${i + 1}'),
                          visualDensity: VisualDensity.compact,
                        ),
                      ],
                    ),
                  ),
              for (int i = 0; i < c.localQueue.length; i++)
                Container(
                  margin: const EdgeInsets.only(top: 6),
                  padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 7),
                  decoration: BoxDecoration(
                    color: AppColors.item,
                    borderRadius: BorderRadius.circular(10),
                    border: Border.all(color: AppColors.border),
                  ),
                  child: Row(
                    children: [
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(c.localQueue[i].title, style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 12.5), maxLines: 1, overflow: TextOverflow.ellipsis),
                            Text('Tu cola • ${c.localQueue[i].formattedDuration}', style: const TextStyle(color: AppColors.muted, fontSize: 11)),
                          ],
                        ),
                      ),
                      IconButton(
                        icon: const Icon(Icons.close, size: 18, color: AppColors.red),
                        onPressed: () => c.removeFromLocalQueue(i),
                        visualDensity: VisualDensity.compact,
                      ),
                    ],
                  ),
                ),
            ],
          ),
        ),

        // Accordion 2: Buscar canciones y Recomendaciones del stream
        AccordionSection(
          title: '🔍 Buscar y 🎯 Recomendadas',
          accentColor: AppColors.green,
          badgeText: c.searchResults.isNotEmpty ? '${c.searchResults.length} resultados' : null,
          expanded: _openSection == 'search',
          onToggle: () => _toggle('search'),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: _searchCtrl,
                      onSubmitted: (v) => c.searchSongs(v),
                      decoration: const InputDecoration(hintText: 'Canción, artista o link YouTube...'),
                    ),
                  ),
                  const SizedBox(width: 6),
                  FilledButton(
                    style: FilledButton.styleFrom(backgroundColor: AppColors.purple, shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10))),
                    onPressed: c.searching ? null : () => c.searchSongs(_searchCtrl.text),
                    child: Text(c.searching ? '...' : 'Buscar', style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 12)),
                  ),
                ],
              ),
              const SizedBox(height: 6),
              SizedBox(
                width: double.infinity,
                child: FilledButton(
                  style: FilledButton.styleFrom(
                    backgroundColor: const Color(0xFF1E6B47),
                    padding: const EdgeInsets.symmetric(vertical: 8),
                    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(9)),
                  ),
                  onPressed: c.searching ? null : c.loadStreamRecommendations,
                  child: const Text('🎯 Recomendaciones basadas en el stream', style: TextStyle(fontSize: 12, fontWeight: FontWeight.bold)),
                ),
              ),
              if (c.searchMessage.isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: 8),
                  child: Text(c.searchMessage, style: const TextStyle(color: AppColors.muted, fontSize: 12)),
                ),
              for (final SongItem s in c.searchResults)
                Container(
                  margin: const EdgeInsets.only(top: 6),
                  padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 7),
                  decoration: BoxDecoration(
                    color: AppColors.item,
                    borderRadius: BorderRadius.circular(10),
                    border: Border.all(color: AppColors.border),
                  ),
                  child: Row(
                    children: [
                      if (s.previewUrl.isNotEmpty) ...[
                        InkWell(
                          onTap: () => c.togglePreview(s.previewUrl),
                          child: CircleAvatar(
                            radius: 14,
                            backgroundColor: c.playingPreviewUrl == s.previewUrl ? AppColors.greenBg : AppColors.bg,
                            child: Icon(
                              c.playingPreviewUrl == s.previewUrl ? Icons.stop : Icons.play_arrow,
                              size: 15,
                              color: Colors.white,
                            ),
                          ),
                        ),
                        const SizedBox(width: 7),
                      ],
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(s.title, style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 12.5), maxLines: 1, overflow: TextOverflow.ellipsis),
                            Text('${s.formattedDuration} • ${s.artist}', style: const TextStyle(color: AppColors.muted, fontSize: 11), maxLines: 1, overflow: TextOverflow.ellipsis),
                          ],
                        ),
                      ),
                      const SizedBox(width: 4),
                      InkWell(
                        onTap: () => c.addToLocalQueue(s),
                        child: Container(
                          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 6),
                          decoration: BoxDecoration(color: AppColors.purple, borderRadius: BorderRadius.circular(7)),
                          child: const Text('+Cola', style: TextStyle(fontSize: 11, fontWeight: FontWeight.bold)),
                        ),
                      ),
                      const SizedBox(width: 4),
                      InkWell(
                        onTap: () {
                          try {
                            c.sendSongToChat(s, label: '🎵 Pedida');
                          } catch (e) {
                            c.onToast?.call('⚠️ $e');
                          }
                        },
                        child: Container(
                          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 6),
                          decoration: BoxDecoration(color: const Color(0xFF1E6B47), borderRadius: BorderRadius.circular(7)),
                          child: const Text('Pedir', style: TextStyle(fontSize: 11, fontWeight: FontWeight.bold)),
                        ),
                      ),
                    ],
                  ),
                ),
            ],
          ),
        ),
      ],
    );
  }
}
