import 'dart:convert';
import 'package:http/http.dart' as http;
import 'models.dart';

class NightbotService {
  static const _base = 'https://api.nightbot.tv/1';
  final Map<String, String> _channelIdCache = {};

  void clearCache() => _channelIdCache.clear();

  Future<String> resolveChannelId(String channelName) async {
    final clean = channelName.trim().replaceFirst(RegExp(r'^#'), '').toLowerCase();
    if (clean.isEmpty) throw Exception('Sin canal configurado.');
    if (_channelIdCache.containsKey(clean)) return _channelIdCache[clean]!;

    final res = await http.get(
      Uri.parse('$_base/channels/t/${Uri.encodeComponent(clean)}'),
      headers: {'User-Agent': 'MusicaParaNightbot-Android/2.0.0'},
    ).timeout(const Duration(seconds: 10));

    if (res.statusCode != 200) throw Exception('Nightbot HTTP ${res.statusCode}');
    final data = jsonDecode(res.body) as Map<String, dynamic>;
    final ch = (data['channel'] as Map<String, dynamic>?) ?? {};
    final id = (ch['_id'] ?? '').toString().trim();
    if (id.isEmpty) throw Exception('No se encontró #$clean en Nightbot.');
    _channelIdCache[clean] = id;
    return id;
  }

  NightbotTrack? _parseTrack(dynamic raw) {
    if (raw is! Map<String, dynamic>) return null;
    final track = raw['track'];
    if (track is! Map<String, dynamic>) return null;
    final user = (raw['user'] is Map<String, dynamic>) ? raw['user'] as Map<String, dynamic> : <String, dynamic>{};
    final tsRaw = (raw['updatedAt'] ?? raw['createdAt'] ?? '').toString();
    return NightbotTrack(
      videoId: (track['providerId'] ?? '').toString(),
      title: (track['title'] ?? 'Sin título').toString().trim(),
      artist: (track['artist'] ?? '').toString().trim(),
      durationSeconds: (track['duration'] is num) ? (track['duration'] as num).toInt() : null,
      requester: (user['displayName'] ?? user['name'] ?? 'AutoDJ').toString().trim(),
      itemId: (raw['_id'] ?? '').toString(),
      startedAt: tsRaw.isNotEmpty ? DateTime.tryParse(tsRaw) : null,
    );
  }

  Future<NightbotQueueState> fetchQueue(String channelName) async {
    final clean = channelName.trim().replaceFirst(RegExp(r'^#'), '').toLowerCase();
    final chId = await resolveChannelId(clean);

    final res = await http.get(
      Uri.parse('$_base/song_requests/queue'),
      headers: {
        'Nightbot-Channel': chId,
        'User-Agent': 'MusicaParaNightbot-Android/2.0.0',
      },
    ).timeout(const Duration(seconds: 10));

    if (res.statusCode != 200) throw Exception('Cola Nightbot HTTP ${res.statusCode}');
    final data = jsonDecode(res.body) as Map<String, dynamic>;
    final cur = _parseTrack(data['_currentSong']);
    final rawList = (data['queue'] as List?) ?? [];
    final upcoming = rawList.map(_parseTrack).whereType<NightbotTrack>().toList();

    return NightbotQueueState(
      channelName: clean,
      requestsEnabled: data['_requestsEnabled'] != false,
      currentSong: cur,
      upcoming: upcoming,
      fetchedAt: DateTime.now(),
    );
  }
}
