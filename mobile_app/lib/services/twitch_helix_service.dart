import 'dart:convert';
import 'package:http/http.dart' as http;
import 'models.dart';

class TwitchHelixService {
  static const _validateUrl = 'https://id.twitch.tv/oauth2/validate';
  static const _helixBase = 'https://api.twitch.tv/helix';

  TokenInfo? _tokenInfo;
  String _cachedToken = '';
  final Map<String, String> _userIdCache = {};

  TokenInfo? get tokenInfo => _tokenInfo;

  void reset() {
    _tokenInfo = null;
    _cachedToken = '';
    _userIdCache.clear();
  }

  String _clean(String raw) =>
      raw.trim().replaceFirst(RegExp(r'^oauth:', caseSensitive: false), '').trim();

  Future<TokenInfo> validateToken(String oauthToken, {bool force = false}) async {
    final tok = _clean(oauthToken);
    if (tok.isEmpty) throw Exception('Falta el token OAuth de Twitch.');
    if (!force && _tokenInfo != null && _cachedToken == tok) return _tokenInfo!;

    final res = await http.get(
      Uri.parse(_validateUrl),
      headers: {'Authorization': 'OAuth $tok'},
    ).timeout(const Duration(seconds: 10));

    if (res.statusCode != 200) {
      throw Exception('Token inválido o expirado (HTTP ${res.statusCode}).');
    }

    final data = jsonDecode(res.body) as Map<String, dynamic>;
    final info = TokenInfo(
      clientId: (data['client_id'] ?? '').toString(),
      userId: (data['user_id'] ?? '').toString(),
      login: (data['login'] ?? '').toString().toLowerCase(),
      scopes: ((data['scopes'] as List?) ?? []).map((e) => e.toString()).toSet(),
    );
    if (info.clientId.isEmpty || info.userId.isEmpty) {
      throw Exception('Twitch no devolvió client_id/user_id válidos.');
    }
    _cachedToken = tok;
    _tokenInfo = info;
    if (info.login.isNotEmpty) _userIdCache[info.login] = info.userId;
    return info;
  }

  Future<Map<String, dynamic>> _request(
    String oauthToken,
    String path, {
    String method = 'GET',
    Map<String, String>? query,
    Map<String, dynamic>? body,
  }) async {
    final info = await validateToken(oauthToken);
    final uri = Uri.parse('$_helixBase$path').replace(queryParameters: query);
    final headers = <String, String>{
      'Authorization': 'Bearer $_cachedToken',
      'Client-Id': info.clientId,
    };
    String? encoded;
    if (body != null) {
      headers['Content-Type'] = 'application/json';
      encoded = jsonEncode(body);
    }

    late http.Response res;
    switch (method) {
      case 'POST':
        res = await http.post(uri, headers: headers, body: encoded).timeout(const Duration(seconds: 12));
        break;
      case 'PATCH':
        res = await http.patch(uri, headers: headers, body: encoded).timeout(const Duration(seconds: 12));
        break;
      case 'PUT':
        res = await http.put(uri, headers: headers, body: encoded).timeout(const Duration(seconds: 12));
        break;
      case 'DELETE':
        res = await http.delete(uri, headers: headers).timeout(const Duration(seconds: 12));
        break;
      default:
        res = await http.get(uri, headers: headers).timeout(const Duration(seconds: 12));
    }

    final parsed = res.body.trim().isEmpty
        ? <String, dynamic>{}
        : (jsonDecode(res.body) as Map<String, dynamic>);

    if (res.statusCode < 200 || res.statusCode >= 300) {
      final msg = (parsed['message'] ?? parsed['error'] ?? 'HTTP ${res.statusCode}').toString();
      throw Exception('Twitch (${res.statusCode}): $msg');
    }
    return parsed;
  }

  Future<String> resolveUserId(String oauthToken, String login) async {
    final clean = login.trim().replaceFirst(RegExp(r'^[@#]'), '').toLowerCase();
    if (clean.isEmpty) throw Exception('Escribe un usuario válido.');
    if (_userIdCache.containsKey(clean)) return _userIdCache[clean]!;
    final data = await _request(oauthToken, '/users', query: {'login': clean});
    final list = (data['data'] as List?) ?? [];
    if (list.isEmpty) throw Exception('No se encontró el usuario "$clean" en Twitch.');
    final id = (list.first['id'] ?? '').toString();
    _userIdCache[clean] = id;
    return id;
  }

  Future<LiveStreamStatus> getLiveStatus(String oauthToken, String channelLogin) async {
    final bid = await resolveUserId(oauthToken, channelLogin);
    String title = '';
    String game = '';
    bool isLive = false;
    int viewers = 0;
    DateTime? startedAt;

    try {
      final chRes = await _request(oauthToken, '/channels', query: {'broadcaster_id': bid});
      final items = (chRes['data'] as List?) ?? [];
      if (items.isNotEmpty) {
        title = (items.first['title'] ?? '').toString().trim();
        game = (items.first['game_name'] ?? '').toString().trim();
      }
    } catch (_) {}

    try {
      final stRes = await _request(oauthToken, '/streams', query: {'user_id': bid});
      final items = (stRes['data'] as List?) ?? [];
      if (items.isNotEmpty) {
        final st = items.first as Map<String, dynamic>;
        isLive = (st['type'] ?? '').toString().toLowerCase() == 'live';
        viewers = (st['viewer_count'] is num) ? (st['viewer_count'] as num).toInt() : 0;
        final rawStart = (st['started_at'] ?? '').toString();
        if (rawStart.isNotEmpty) startedAt = DateTime.tryParse(rawStart);
        if ((st['title'] ?? '').toString().isNotEmpty) title = st['title'].toString().trim();
        if ((st['game_name'] ?? '').toString().isNotEmpty) game = st['game_name'].toString().trim();
      }
    } catch (_) {}

    return LiveStreamStatus(
      isLive: isLive,
      viewerCount: viewers,
      startedAt: startedAt,
      title: title,
      gameName: game,
    );
  }

  Future<ChatModesState> getChatModes(String oauthToken, String channelLogin) async {
    final info = await validateToken(oauthToken);
    final bid = await resolveUserId(oauthToken, channelLogin);
    final mode = ChatModesState();

    final csRes = await _request(oauthToken, '/chat/settings', query: {
      'broadcaster_id': bid,
      'moderator_id': info.userId,
    });
    final list = (csRes['data'] as List?) ?? [];
    if (list.isNotEmpty) {
      final d = list.first as Map<String, dynamic>;
      mode.slowMode = d['slow_mode'] == true;
      mode.slowWaitSeconds = (d['slow_mode_wait_time'] is num) ? (d['slow_mode_wait_time'] as num).toInt() : 0;
      mode.followerMode = d['follower_mode'] == true;
      mode.subscriberMode = d['subscriber_mode'] == true;
      mode.emoteMode = d['emote_mode'] == true;
    }

    if (info.hasScope('moderator:manage:shield_mode')) {
      try {
        final shRes = await _request(oauthToken, '/moderation/shield_mode', query: {
          'broadcaster_id': bid,
          'moderator_id': info.userId,
        });
        final shList = (shRes['data'] as List?) ?? [];
        if (shList.isNotEmpty) {
          mode.shieldMode = shList.first['is_active'] == true;
        }
      } catch (_) {}
    }

    return mode;
  }

  Future<void> timeoutOrBan(
    String oauthToken,
    String channelLogin,
    String targetLogin, {
    int? durationSeconds,
    String reason = '',
  }) async {
    final info = await validateToken(oauthToken);
    final bid = await resolveUserId(oauthToken, channelLogin);
    final tid = await resolveUserId(oauthToken, targetLogin);
    final payload = <String, dynamic>{'user_id': tid};
    if (durationSeconds != null && durationSeconds > 0) payload['duration'] = durationSeconds;
    if (reason.trim().isNotEmpty) payload['reason'] = reason.trim();
    await _request(
      oauthToken,
      '/moderation/bans',
      method: 'POST',
      query: {'broadcaster_id': bid, 'moderator_id': info.userId},
      body: {'data': payload},
    );
  }

  Future<void> unban(String oauthToken, String channelLogin, String targetLogin) async {
    final info = await validateToken(oauthToken);
    final bid = await resolveUserId(oauthToken, channelLogin);
    final tid = await resolveUserId(oauthToken, targetLogin);
    await _request(
      oauthToken,
      '/moderation/bans',
      method: 'DELETE',
      query: {'broadcaster_id': bid, 'moderator_id': info.userId, 'user_id': tid},
    );
  }

  Future<void> clearChat(String oauthToken, String channelLogin) async {
    final info = await validateToken(oauthToken);
    final bid = await resolveUserId(oauthToken, channelLogin);
    await _request(
      oauthToken,
      '/moderation/chat',
      method: 'DELETE',
      query: {'broadcaster_id': bid, 'moderator_id': info.userId},
    );
  }

  Future<ChatModesState> updateChatSettings(
    String oauthToken,
    String channelLogin,
    Map<String, dynamic> patch,
    ChatModesState current,
  ) async {
    final info = await validateToken(oauthToken);
    final bid = await resolveUserId(oauthToken, channelLogin);
    final res = await _request(
      oauthToken,
      '/chat/settings',
      method: 'PATCH',
      query: {'broadcaster_id': bid, 'moderator_id': info.userId},
      body: patch,
    );
    final list = (res['data'] as List?) ?? [];
    final d = list.isNotEmpty ? (list.first as Map<String, dynamic>) : patch;
    return ChatModesState(
      slowMode: d['slow_mode'] ?? current.slowMode,
      slowWaitSeconds: (d['slow_mode_wait_time'] is num)
          ? (d['slow_mode_wait_time'] as num).toInt()
          : current.slowWaitSeconds,
      followerMode: d['follower_mode'] ?? current.followerMode,
      subscriberMode: d['subscriber_mode'] ?? current.subscriberMode,
      emoteMode: d['emote_mode'] ?? current.emoteMode,
      shieldMode: current.shieldMode,
    );
  }

  Future<void> setShieldMode(String oauthToken, String channelLogin, bool active) async {
    final info = await validateToken(oauthToken);
    final bid = await resolveUserId(oauthToken, channelLogin);
    await _request(
      oauthToken,
      '/moderation/shield_mode',
      method: 'PUT',
      query: {'broadcaster_id': bid, 'moderator_id': info.userId},
      body: {'is_active': active},
    );
  }

  Future<void> sendAnnouncement(String oauthToken, String channelLogin, String message, {String color = 'purple'}) async {
    final info = await validateToken(oauthToken);
    final bid = await resolveUserId(oauthToken, channelLogin);
    await _request(
      oauthToken,
      '/chat/announcements',
      method: 'POST',
      query: {'broadcaster_id': bid, 'moderator_id': info.userId},
      body: {'message': message.trim(), 'color': color},
    );
  }

  Future<List<String>> searchCategories(String oauthToken, String query, {int limit = 6}) async {
    final clean = query.trim();
    if (clean.length < 2) return [];
    final data = await _request(
      oauthToken,
      '/search/categories',
      query: {'query': clean, 'first': '${limit.clamp(1, 10)}'},
    );
    final list = (data['data'] as List?) ?? [];
    return list
        .whereType<Map<String, dynamic>>()
        .map((e) => (e['name'] ?? '').toString().trim())
        .where((name) => name.isNotEmpty)
        .toList();
  }
}
