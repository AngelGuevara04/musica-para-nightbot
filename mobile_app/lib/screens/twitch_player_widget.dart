import 'package:flutter/material.dart';
import 'package:webview_flutter/webview_flutter.dart';
import 'package:webview_flutter_android/webview_flutter_android.dart';
import 'theme.dart';

class TwitchPlayerWidget extends StatefulWidget {
  final String channel;
  final VoidCallback onClose;

  const TwitchPlayerWidget({
    super.key,
    required this.channel,
    required this.onClose,
  });

  @override
  State<TwitchPlayerWidget> createState() => _TwitchPlayerWidgetState();
}

class _TwitchPlayerWidgetState extends State<TwitchPlayerWidget> {
  late final WebViewController _web;
  bool _loading = true;

  @override
  void initState() {
    super.initState();
    final url =
        'https://player.twitch.tv/?channel=${Uri.encodeComponent(widget.channel)}&parent=angelguevara04.github.io&muted=false&autoplay=true';

    final controller = WebViewController()
      ..setJavaScriptMode(JavaScriptMode.unrestricted)
      ..setBackgroundColor(Colors.black)
      ..setNavigationDelegate(NavigationDelegate(
        onPageFinished: (_) {
          if (mounted) setState(() => _loading = false);
        },
      ))
      ..loadRequest(
        Uri.parse(url),
        headers: {'Referer': 'https://angelguevara04.github.io/'},
      );

    final platform = controller.platform;
    if (platform is AndroidWebViewController) {
      platform.setMediaPlaybackRequiresUserGesture(false);
    }
    _web = controller;
  }

  @override
  Widget build(BuildContext context) {
    return AspectRatio(
      aspectRatio: 16 / 9,
      child: Stack(
        children: [
          Container(
            color: Colors.black,
            child: WebViewWidget(controller: _web),
          ),
          if (_loading)
            const Center(
              child: CircularProgressIndicator(color: AppColors.purple),
            ),
          Positioned(
            top: 8,
            right: 8,
            child: InkWell(
              onTap: widget.onClose,
              child: Container(
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
                decoration: BoxDecoration(
                  color: AppColors.bg.withValues(alpha: 0.82),
                  borderRadius: BorderRadius.circular(8),
                  border: Border.all(color: AppColors.border),
                ),
                child: const Text(
                  '✕ Ocultar',
                  style: TextStyle(color: Colors.white, fontSize: 11, fontWeight: FontWeight.bold),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}
