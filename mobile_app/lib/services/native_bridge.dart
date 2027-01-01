import 'dart:convert';
import 'package:flutter/services.dart';
import 'package:http/http.dart' as http;
import 'models.dart';

class NativeBridge {
  static const appVersion = '2.1.0';
  static const _channel = MethodChannel('com.angelguevara.musicaparanightbot/native');
  static const _latestReleaseApi =
      'https://api.github.com/repos/AngelGuevara04/musica-para-nightbot/releases/latest';

  void Function(String b64)? onSetupDeepLink;
  void Function(int percent, String status)? onUpdateProgress;
  void Function(String error)? onUpdateError;
  void Function()? onUpdateDone;

  NativeBridge() {
    _channel.setMethodCallHandler((call) async {
      switch (call.method) {
        case 'onSetupDeepLink':
          final b64 = call.arguments?.toString() ?? '';
          if (b64.isNotEmpty) onSetupDeepLink?.call(b64);
          break;
        case 'onUpdateProgress':
          final args = Map<String, dynamic>.from(call.arguments as Map);
          onUpdateProgress?.call((args['percent'] as num?)?.toInt() ?? 0, (args['status'] ?? '').toString());
          break;
        case 'onUpdateError':
          final args = Map<String, dynamic>.from(call.arguments as Map);
          onUpdateError?.call((args['error'] ?? 'Error desconocido').toString());
          break;
        case 'onUpdateDone':
          onUpdateDone?.call();
          break;
      }
    });
  }

  Future<String?> consumePendingSetup() async {
    try {
      return await _channel.invokeMethod<String>('consumePendingSetup');
    } catch (_) {
      return null;
    }
  }

  Future<bool> isKeepAliveActive() async {
    try {
      return (await _channel.invokeMethod<bool>('isKeepAliveActive')) ?? false;
    } catch (_) {
      return false;
    }
  }

  Future<void> setKeepAlive(bool enabled, String status) async {
    try {
      await _channel.invokeMethod('setKeepAlive', {'enabled': enabled, 'status': status});
    } catch (_) {}
  }

  Future<void> downloadAndInstallApk(String apkUrl) async {
    await _channel.invokeMethod('downloadAndInstallApk', {'url': apkUrl});
  }

  static List<int> _parseVer(String raw) {
    final clean = raw.trim().replaceFirst(RegExp(r'^[vV]'), '');
    final parts = clean.split('.');
    return List.generate(3, (i) {
      if (i >= parts.length) return 0;
      return int.tryParse(parts[i].replaceAll(RegExp(r'[^0-9]'), '')) ?? 0;
    });
  }

  static bool isVersionNewer(String remote, String local) {
    final r = _parseVer(remote);
    final l = _parseVer(local);
    for (var i = 0; i < 3; i++) {
      if (r[i] != l[i]) return r[i] > l[i];
    }
    return false;
  }

  Future<UpdateInfo> checkForGitHubUpdate() async {
    final res = await http.get(
      Uri.parse(_latestReleaseApi),
      headers: {
        'Accept': 'application/vnd.github+json',
        'User-Agent': 'MusicaParaNightbot-Android/$appVersion',
      },
    ).timeout(const Duration(seconds: 12));

    if (res.statusCode != 200) {
      throw Exception('GitHub respondió HTTP ${res.statusCode}');
    }
    final data = jsonDecode(res.body) as Map<String, dynamic>;
    final tag = (data['tag_name'] ?? '').toString().replaceFirst(RegExp(r'^[vV]'), '');
    final notes = (data['body'] ?? '').toString();
    String apkUrl = '';
    for (final a in ((data['assets'] as List?) ?? [])) {
      if (a is Map<String, dynamic>) {
        final name = (a['name'] ?? '').toString().toLowerCase();
        if (name.endsWith('.apk')) {
          apkUrl = (a['browser_download_url'] ?? '').toString();
          break;
        }
      }
    }
    final hasUpdate = tag.isNotEmpty && apkUrl.isNotEmpty && isVersionNewer(tag, appVersion);
    return UpdateInfo(
      currentVersion: appVersion,
      latestVersion: tag,
      hasUpdate: hasUpdate,
      apkUrl: apkUrl,
      notes: notes,
    );
  }
}
