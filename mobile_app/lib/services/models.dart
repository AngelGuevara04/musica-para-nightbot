class AppSettings {
  String channel;
  String username;
  String oauthToken;
  String commandPrefix;
  bool autoDj;
  bool autoRecommendEnabled;
  int autoRecommendEveryN;
  int intervalSeconds;
  int maxDurationMinutes;
  bool avoidLiveVersions;

  AppSettings({
    this.channel = '',
    this.username = '',
    this.oauthToken = '',
    this.commandPrefix = '!songs request',
    this.autoDj = true,
    this.autoRecommendEnabled = true,
    this.autoRecommendEveryN = 2,
    this.intervalSeconds = 180,
    this.maxDurationMinutes = 8,
    this.avoidLiveVersions = true,
  });

  String get normalizedChannel => channel.trim().replaceFirst(RegExp(r'^#'), '').toLowerCase();
  String get normalizedUsername => username.trim().replaceFirst(RegExp(r'^@'), '').toLowerCase();
  String get cleanToken => oauthToken.trim().replaceFirst(RegExp(r'^oauth:', caseSensitive: false), '').trim();
  bool get hasCredentials => normalizedChannel.isNotEmpty && normalizedUsername.isNotEmpty && cleanToken.isNotEmpty;

  Map<String, dynamic> toJson() => {
        'ch': normalizedChannel,
        'u': normalizedUsername,
        't': cleanToken,
        'p': commandPrefix.trim().isEmpty ? '!songs request' : commandPrefix.trim(),
        'adj': autoDj,
        'ar': autoRecommendEnabled,
        'arn': autoRecommendEveryN,
        'iv': intervalSeconds,
        'md': maxDurationMinutes,
        'nl': avoidLiveVersions,
      };

  factory AppSettings.fromJson(Map<String, dynamic> j) {
    bool parseBool(dynamic v, bool fallback) {
      if (v is bool) return v;
      if (v is num) return v != 0;
      return fallback;
    }

    int parseInt(dynamic v, int fallback, int minVal) {
      final parsed = v is num ? v.toInt() : int.tryParse(v?.toString() ?? '');
      if (parsed == null) return fallback;
      return parsed < minVal ? minVal : parsed;
    }

    return AppSettings(
      channel: (j['ch'] ?? '').toString().trim().replaceFirst(RegExp(r'^#'), '').toLowerCase(),
      username: (j['u'] ?? '').toString().trim().replaceFirst(RegExp(r'^@'), '').toLowerCase(),
      oauthToken: (j['t'] ?? '').toString().trim().replaceFirst(RegExp(r'^oauth:', caseSensitive: false), '').trim(),
      commandPrefix: (j['p'] ?? '!songs request').toString().trim().isEmpty
          ? '!songs request'
          : (j['p'] ?? '!songs request').toString().trim(),
      autoDj: parseBool(j['adj'], true),
      autoRecommendEnabled: parseBool(j['ar'], true),
      autoRecommendEveryN: parseInt(j['arn'], 2, 1),
      intervalSeconds: parseInt(j['iv'], 180, 15),
      maxDurationMinutes: parseInt(j['md'], 8, 2),
      avoidLiveVersions: parseBool(j['nl'], true),
    );
  }
}

class SongItem {
  final String id;
  final String title;
  final String artist;
  final String genre;
  final int? durationSeconds;
  final String requestQuery;
  final String previewUrl;
  final bool isAutoDj;

  const SongItem({
    required this.id,
    required this.title,
    required this.artist,
    this.genre = '',
    this.durationSeconds,
    required this.requestQuery,
    this.previewUrl = '',
    this.isAutoDj = false,
  });

  String get formattedDuration => formatSeconds(durationSeconds);

  Map<String, dynamic> toJson() => {
        'id': id,
        'title': title,
        'artist': artist,
        'genre': genre,
        'duration': durationSeconds,
        'query': requestQuery,
        'preview': previewUrl,
        'auto': isAutoDj,
      };

  factory SongItem.fromJson(Map<String, dynamic> j) => SongItem(
        id: (j['id'] ?? '').toString(),
        title: (j['title'] ?? 'Sin título').toString(),
        artist: (j['artist'] ?? '').toString(),
        genre: (j['genre'] ?? '').toString(),
        durationSeconds: j['duration'] is num ? (j['duration'] as num).toInt() : null,
        requestQuery: (j['query'] ?? j['title'] ?? '').toString(),
        previewUrl: (j['preview'] ?? '').toString(),
        isAutoDj: j['auto'] == true,
      );
}

class NightbotTrack {
  final String videoId;
  final String title;
  final String artist;
  final int? durationSeconds;
  final String requester;
  final String itemId;
  final DateTime? startedAt;

  const NightbotTrack({
    required this.videoId,
    required this.title,
    required this.artist,
    required this.durationSeconds,
    required this.requester,
    required this.itemId,
    required this.startedAt,
  });

  double? remainingSeconds(DateTime now) {
    if (durationSeconds == null || durationSeconds! <= 0 || startedAt == null) return null;
    final elapsed = now.difference(startedAt!).inMilliseconds / 1000.0;
    final rem = durationSeconds! - (elapsed < 0 ? 0.0 : elapsed);
    return rem < 0 ? 0.0 : rem;
  }

  String get formattedDuration => formatSeconds(durationSeconds);
}

class NightbotQueueState {
  final String channelName;
  final bool requestsEnabled;
  final NightbotTrack? currentSong;
  final List<NightbotTrack> upcoming;
  final DateTime fetchedAt;

  const NightbotQueueState({
    required this.channelName,
    required this.requestsEnabled,
    required this.currentSong,
    required this.upcoming,
    required this.fetchedAt,
  });
}

class LiveStreamStatus {
  final bool isLive;
  final int viewerCount;
  final DateTime? startedAt;
  final String title;
  final String gameName;

  const LiveStreamStatus({
    this.isLive = false,
    this.viewerCount = 0,
    this.startedAt,
    this.title = '',
    this.gameName = '',
  });

  String get uptimeLabel {
    if (!isLive || startedAt == null) return '';
    final secs = DateTime.now().toUtc().difference(startedAt!.toUtc()).inSeconds;
    if (secs < 0) return '';
    final h = secs ~/ 3600;
    final m = (secs % 3600) ~/ 60;
    return h > 0 ? '${h}h ${m.toString().padLeft(2, '0')}m' : '${m}m';
  }
}

class ChatModesState {
  bool slowMode;
  int slowWaitSeconds;
  bool followerMode;
  bool subscriberMode;
  bool emoteMode;
  bool shieldMode;

  ChatModesState({
    this.slowMode = false,
    this.slowWaitSeconds = 0,
    this.followerMode = false,
    this.subscriberMode = false,
    this.emoteMode = false,
    this.shieldMode = false,
  });

  List<String> get activeLabels {
    final items = <String>[];
    if (slowMode) items.add('Lento ${slowWaitSeconds > 0 ? slowWaitSeconds : 10}s');
    if (followerMode) items.add('Seguidores');
    if (subscriberMode) items.add('Subs');
    if (emoteMode) items.add('Emotes');
    if (shieldMode) items.add('ESCUDO');
    return items;
  }
}

class TokenInfo {
  final String clientId;
  final String userId;
  final String login;
  final Set<String> scopes;

  const TokenInfo({
    required this.clientId,
    required this.userId,
    required this.login,
    required this.scopes,
  });

  static const recommendedModScopes = [
    'moderator:manage:banned_users',
    'moderator:manage:chat_messages',
    'moderator:manage:chat_settings',
    'moderator:manage:announcements',
    'moderator:manage:shield_mode',
  ];

  int get grantedModCount => recommendedModScopes.where(scopes.contains).length;
  bool hasScope(String scope) => scopes.contains(scope);
}

class ChatLine {
  final String timeLabel;
  final String sender;
  final String text;
  final bool isMod;
  final bool isBot;

  const ChatLine({
    required this.timeLabel,
    required this.sender,
    required this.text,
    this.isMod = false,
    this.isBot = false,
  });
}

class UpdateInfo {
  final String currentVersion;
  final String latestVersion;
  final bool hasUpdate;
  final String apkUrl;
  final String notes;

  const UpdateInfo({
    required this.currentVersion,
    required this.latestVersion,
    required this.hasUpdate,
    required this.apkUrl,
    required this.notes,
  });
}

String formatSeconds(int? totalSeconds) {
  if (totalSeconds == null || totalSeconds <= 0) return '--:--';
  final h = totalSeconds ~/ 3600;
  final m = (totalSeconds % 3600) ~/ 60;
  final s = totalSeconds % 60;
  if (h > 0) {
    return '$h:${m.toString().padLeft(2, '0')}:${s.toString().padLeft(2, '0')}';
  }
  return '$m:${s.toString().padLeft(2, '0')}';
}

String normalizeSongKey(String raw) {
  return raw
      .toLowerCase()
      .replaceAll(RegExp(r'\([^)]*\)|\[[^\]]*\]'), '')
      .replaceAll(RegExp(r'[^a-z0-9áéíóúñ]+'), ' ')
      .trim();
}

String cleanTrackTitle(String raw) {
  return raw
      .replaceAll(RegExp(r'\([^)]*(official|video|audio|letra|lyrics|hd|4k|remaster|visualizer)[^)]*\)', caseSensitive: false), '')
      .replaceAll(RegExp(r'\[[^\]]*(official|video|audio|letra|lyrics|hd|4k|remaster|visualizer)[^\]]*\]', caseSensitive: false), '')
      .replaceAll(RegExp(r'\s+'), ' ')
      .trim();
}
