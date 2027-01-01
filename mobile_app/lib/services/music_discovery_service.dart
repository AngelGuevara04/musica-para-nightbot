import 'dart:convert';
import 'dart:math';
import 'package:http/http.dart' as http;
import 'models.dart';

class MusicDiscoveryService {
  static final _liveRe = RegExp(
    r'\b(en vivo|en directo|concierto|festival|unplugged|tiny desk|live\s+(at|from|in|on|session|performance|version|concert)|official\s+live)\b|\(\s*live\b',
    caseSensitive: false,
  );
  static final youtubeUrlRe = RegExp(
    r'(https?://)?(www\.|m\.|music\.)?(youtube\.com|youtu\.be)/',
    caseSensitive: false,
  );

  static const _fallbackSeeds = [
    'Soda Stereo De Musica Ligera',
    'Caifanes Afuera',
    'Daft Punk Instant Crush',
    'Bad Bunny Titi Me Pregunto',
    'The Weeknd Blinding Lights',
    'Arctic Monkeys Do I Wanna Know',
    'Enanitos Verdes Lamento Boliviano',
    'Willie Colon El Gran Varon',
  ];

  Future<List<SongItem>> searchStudioSongs(
    String query, {
    int limit = 10,
    int maxDurationMinutes = 8,
    bool avoidLiveVersions = true,
  }) async {
    final uri = Uri.parse('https://itunes.apple.com/search').replace(queryParameters: {
      'term': query.trim(),
      'media': 'music',
      'entity': 'song',
      'limit': '${limit + 8}',
      'country': 'MX',
    });

    final res = await http.get(uri).timeout(const Duration(seconds: 10));
    if (res.statusCode != 200) throw Exception('Error buscando canciones (HTTP ${res.statusCode})');

    final data = jsonDecode(res.body) as Map<String, dynamic>;
    final results = (data['results'] as List?) ?? [];
    final maxSec = maxDurationMinutes * 60;
    final seen = <String>{};
    final out = <SongItem>[];

    for (final raw in results) {
      if (raw is! Map<String, dynamic>) continue;
      final track = (raw['trackName'] ?? '').toString().trim();
      final artist = (raw['artistName'] ?? '').toString().trim();
      if (track.isEmpty || artist.isEmpty) continue;
      final durMs = raw['trackTimeMillis'];
      final durSec = (durMs is num) ? (durMs / 1000).round() : null;
      if (durSec != null && (durSec < 45 || durSec > maxSec)) continue;
      final fullTitle = '$artist - $track';
      if (avoidLiveVersions && _liveRe.hasMatch(fullTitle)) continue;
      final key = normalizeSongKey(fullTitle);
      if (seen.contains(key)) continue;
      seen.add(key);

      out.add(SongItem(
        id: (raw['trackId'] ?? key).toString(),
        title: fullTitle,
        artist: artist,
        genre: (raw['primaryGenreName'] ?? '').toString(),
        durationSeconds: durSec,
        requestQuery: '$artist $track official audio',
        previewUrl: (raw['previewUrl'] ?? '').toString(),
      ));
      if (out.length >= limit) break;
    }
    return out;
  }

  Future<List<SongItem>> recommendFromStream({
    required List<String> seedTitles,
    required Set<String> excludeKeys,
    int limit = 8,
    int maxDurationMinutes = 8,
    bool avoidLiveVersions = true,
  }) async {
    final uniqueSeeds = seedTitles.map(cleanTrackTitle).where((e) => e.isNotEmpty).toSet().take(3).toList();
    final candidates = <SongItem>[];
    final artists = <String>{};
    final genres = <String>{};

    for (final seed in uniqueSeeds) {
      try {
        final hits = await searchStudioSongs(
          seed,
          limit: 5,
          maxDurationMinutes: maxDurationMinutes,
          avoidLiveVersions: avoidLiveVersions,
        );
        if (hits.isNotEmpty) {
          if (hits.first.artist.isNotEmpty) artists.add(hits.first.artist);
          if (hits.first.genre.isNotEmpty) genres.add(hits.first.genre);
        }
        candidates.addAll(hits);
      } catch (_) {}
    }

    for (final art in artists.take(2)) {
      try {
        candidates.addAll(await searchStudioSongs(
          art,
          limit: 8,
          maxDurationMinutes: maxDurationMinutes,
          avoidLiveVersions: avoidLiveVersions,
        ));
      } catch (_) {}
    }

    for (final g in genres.take(2)) {
      try {
        candidates.addAll(await searchStudioSongs(
          '$g exitos',
          limit: 12,
          maxDurationMinutes: maxDurationMinutes,
          avoidLiveVersions: avoidLiveVersions,
        ));
      } catch (_) {}
    }

    if (candidates.isEmpty) {
      final pick = _fallbackSeeds[Random().nextInt(_fallbackSeeds.length)];
      try {
        candidates.addAll(await searchStudioSongs(
          pick,
          limit: 10,
          maxDurationMinutes: maxDurationMinutes,
          avoidLiveVersions: avoidLiveVersions,
        ));
      } catch (_) {}
    }

    final seen = Set<String>.from(excludeKeys);
    final artistCounts = <String, int>{};
    final filtered = <SongItem>[];

    for (final c in candidates) {
      final key = normalizeSongKey(c.title);
      if (seen.contains(key)) continue;
      final aKey = normalizeSongKey(c.artist);
      if (aKey.isNotEmpty && (artistCounts[aKey] ?? 0) >= 2) continue;
      seen.add(key);
      if (aKey.isNotEmpty) artistCounts[aKey] = (artistCounts[aKey] ?? 0) + 1;
      filtered.add(c);
      if (filtered.length >= limit) break;
    }
    return filtered;
  }
}
