import 'dart:async';
import 'dart:convert';
import 'dart:io';

class TwitchIrcService {
  static const _host = 'irc.chat.twitch.tv';
  static const _port = 6697;

  SecureSocket? _socket;
  StreamSubscription<String>? _sub;
  Timer? _reconnectTimer;
  bool _manualDisconnect = false;
  bool _connected = false;
  String _channel = '';
  String _username = '';
  String _token = '';

  final void Function(bool connected, String status) onConnectionChanged;
  final void Function(String sender, String text, bool isMod) onChatMessage;
  final void Function(bool isMod) onSelfModDetected;

  TwitchIrcService({
    required this.onConnectionChanged,
    required this.onChatMessage,
    required this.onSelfModDetected,
  });

  bool get isConnected => _connected;
  String get channel => _channel;

  Future<void> connect({
    required String channel,
    required String username,
    required String oauthToken,
  }) async {
    _manualDisconnect = false;
    _reconnectTimer?.cancel();
    _channel = channel.trim().replaceFirst(RegExp(r'^#'), '').toLowerCase();
    _username = username.trim().replaceFirst(RegExp(r'^@'), '').toLowerCase();
    _token = oauthToken.trim().replaceFirst(RegExp(r'^oauth:', caseSensitive: false), '').trim();

    if (_channel.isEmpty || _username.isEmpty || _token.isEmpty) {
      onConnectionChanged(false, 'Faltan credenciales (escanea el QR de tu PC)');
      return;
    }

    await _closeSocket();
    onConnectionChanged(false, 'Conectando a #$_channel...');

    try {
      final sock = await SecureSocket.connect(_host, _port, timeout: const Duration(seconds: 12));
      _socket = sock;
      _sendRaw('CAP REQ :twitch.tv/tags twitch.tv/commands');
      _sendRaw('PASS oauth:$_token');
      _sendRaw('NICK $_username');
      _sendRaw('JOIN #$_channel');

      _connected = true;
      onConnectionChanged(true, 'Conectado a #$_channel');

      _sub = sock
          .cast<List<int>>()
          .transform(const Utf8Decoder(allowMalformed: true))
          .transform(const LineSplitter())
          .listen(
            _handleLine,
            onError: (_) => _handleDrop('Conexión interrumpida'),
            onDone: () => _handleDrop('Conexión cerrada'),
            cancelOnError: false,
          );
    } catch (e) {
      _handleDrop('Error de red: $e');
    }
  }

  void sendChatMessage(String text) {
    if (!_connected || _socket == null || _channel.isEmpty) {
      throw StateError('No estás conectado al chat de Twitch.');
    }
    final clean = text.replaceAll(RegExp(r'[\r\n]+'), ' ').trim();
    if (clean.isEmpty) return;
    _sendRaw('PRIVMSG #$_channel :$clean');
  }

  Future<void> disconnect() async {
    _manualDisconnect = true;
    _reconnectTimer?.cancel();
    await _closeSocket();
    _connected = false;
    onConnectionChanged(false, 'Desconectado');
  }

  void _sendRaw(String line) {
    _socket?.write('$line\r\n');
  }

  Future<void> _closeSocket() async {
    try {
      await _sub?.cancel();
    } catch (_) {}
    _sub = null;
    try {
      await _socket?.close();
    } catch (_) {}
    _socket = null;
  }

  void _handleDrop(String reason) {
    _connected = false;
    _closeSocket();
    if (_manualDisconnect) return;
    onConnectionChanged(false, '$reason • Reintentando...');
    _reconnectTimer?.cancel();
    _reconnectTimer = Timer(const Duration(seconds: 5), () {
      if (!_manualDisconnect && _channel.isNotEmpty && _token.isNotEmpty) {
        connect(channel: _channel, username: _username, oauthToken: _token);
      }
    });
  }

  void _handleLine(String raw) {
    if (raw.isEmpty) return;
    if (raw.startsWith('PING')) {
      _sendRaw(raw.replaceFirst('PING', 'PONG'));
      return;
    }

    String tagsPart = '';
    String body = raw;
    if (raw.startsWith('@')) {
      final sp = raw.indexOf(' ');
      if (sp > 0) {
        tagsPart = raw.substring(1, sp);
        body = raw.substring(sp + 1);
      }
    }

    final tags = <String, String>{};
    if (tagsPart.isNotEmpty) {
      for (final pair in tagsPart.split(';')) {
        final eq = pair.indexOf('=');
        if (eq > 0) {
          tags[pair.substring(0, eq)] = pair.substring(eq + 1);
        }
      }
    }

    if (body.contains(' USERSTATE ')) {
      final badges = tags['badges'] ?? '';
      final isMod = tags['mod'] == '1' || badges.contains('moderator/') || badges.contains('broadcaster/');
      onSelfModDetected(isMod);
      return;
    }

    if (body.contains(' NOTICE ') && body.toLowerCase().contains('login authentication failed')) {
      _manualDisconnect = true;
      _connected = false;
      _closeSocket();
      onConnectionChanged(false, 'Token de Twitch inválido o expirado');
      return;
    }

    final m = RegExp(r'^:([^!]+)!\S+\s+PRIVMSG\s+#\S+\s+:(.*)$').firstMatch(body);
    if (m != null) {
      final sender = (tags['display-name']?.isNotEmpty == true) ? tags['display-name']! : m.group(1)!;
      final text = m.group(2) ?? '';
      final badges = tags['badges'] ?? '';
      final isMod = tags['mod'] == '1' || badges.contains('moderator/') || badges.contains('broadcaster/');
      onChatMessage(sender, text, isMod);
    }
  }
}
