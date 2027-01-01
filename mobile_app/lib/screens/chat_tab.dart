import 'package:flutter/material.dart';
import '../services/app_controller.dart';
import 'theme.dart';

class ChatTab extends StatefulWidget {
  final AppController ctrl;
  final void Function(String username) onPickUserForMod;

  const ChatTab({super.key, required this.ctrl, required this.onPickUserForMod});

  @override
  State<ChatTab> createState() => _ChatTabState();
}

class _ChatTabState extends State<ChatTab> {
  final _msgCtrl = TextEditingController();
  final _scrollCtrl = ScrollController();

  @override
  void dispose() {
    _msgCtrl.dispose();
    _scrollCtrl.dispose();
    super.dispose();
  }

  void _send() {
    final txt = _msgCtrl.text.trim();
    if (txt.isEmpty) return;
    try {
      widget.ctrl.sendRawChat(txt);
      _msgCtrl.clear();
      Future.delayed(const Duration(milliseconds: 80), () {
        if (_scrollCtrl.hasClients) {
          _scrollCtrl.jumpTo(_scrollCtrl.position.maxScrollExtent);
        }
      });
    } catch (e) {
      widget.ctrl.onToast?.call('⚠️ $e');
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = widget.ctrl;
    return Padding(
      padding: const EdgeInsets.all(10),
      child: Column(
        children: [
          studioCard(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
            child: Row(
              children: [
                const Text('💬 Chat en vivo', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 13)),
                const Spacer(),
                statusPill(
                  c.ircConnected ? '● En línea' : 'Desconectado',
                  bg: c.ircConnected ? const Color(0xFF12281D) : const Color(0xFF2A2112),
                  fg: c.ircConnected ? const Color(0xFF86EFAC) : const Color(0xFFFCD34D),
                ),
              ],
            ),
          ),
          const SizedBox(height: 8),
          Expanded(
            child: Container(
              width: double.infinity,
              padding: const EdgeInsets.all(10),
              decoration: BoxDecoration(
                color: AppColors.panel,
                borderRadius: BorderRadius.circular(12),
                border: Border.all(color: AppColors.border),
              ),
              child: c.chatLines.isEmpty
                  ? const Center(
                      child: Text(
                        'Aquí aparecerán los mensajes del chat en vivo.\nToca cualquier nombre para moderar rápido.',
                        textAlign: TextAlign.center,
                        style: TextStyle(color: AppColors.muted, fontSize: 12),
                      ),
                    )
                  : ListView.builder(
                      controller: _scrollCtrl,
                      itemCount: c.chatLines.length,
                      itemBuilder: (_, i) {
                        final line = c.chatLines[i];
                        return Padding(
                          padding: const EdgeInsets.only(bottom: 6),
                          child: InkWell(
                            onTap: () {
                              if (!line.isBot) widget.onPickUserForMod(line.sender);
                            },
                            child: RichText(
                              text: TextSpan(
                                style: const TextStyle(fontSize: 13, height: 1.35, color: AppColors.text),
                                children: [
                                  TextSpan(
                                    text: '[${line.timeLabel}] ',
                                    style: const TextStyle(color: AppColors.muted, fontSize: 11),
                                  ),
                                  if (line.isMod)
                                    const TextSpan(
                                      text: '🛡️ ',
                                      style: TextStyle(fontSize: 12),
                                    ),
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
          ),
          const SizedBox(height: 8),
          Row(
            children: [
              Expanded(
                child: TextField(
                  controller: _msgCtrl,
                  onSubmitted: (_) => _send(),
                  decoration: const InputDecoration(hintText: 'Escribe un mensaje o comando (!songs...)'),
                ),
              ),
              const SizedBox(width: 8),
              FilledButton(
                style: FilledButton.styleFrom(
                  backgroundColor: AppColors.purple,
                  padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                ),
                onPressed: _send,
                child: const Text('Enviar', style: TextStyle(fontWeight: FontWeight.bold)),
              ),
            ],
          ),
        ],
      ),
    );
  }
}
