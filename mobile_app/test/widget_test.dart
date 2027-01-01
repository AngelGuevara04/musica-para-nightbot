import 'dart:convert';
import 'package:flutter_test/flutter_test.dart';
import 'package:musica_para_nightbot/services/models.dart';
import 'package:musica_para_nightbot/services/native_bridge.dart';

void main() {
  test('AppSettings parses PC QR payload cleanly', () {
    final payload = {
      'ch': '#Prynz77mx',
      'u': '@Angel',
      't': 'oauth:abc123token',
      'p': '!songs request',
      'adj': 1,
      'ar': 1,
      'arn': 2,
      'iv': 180,
      'md': 8,
      'nl': 1,
    };
    final s = AppSettings.fromJson(payload);
    expect(s.normalizedChannel, 'prynz77mx');
    expect(s.normalizedUsername, 'angel');
    expect(s.cleanToken, 'abc123token');
    expect(s.autoDj, isTrue);
    expect(s.autoRecommendEnabled, isTrue);
    expect(s.autoRecommendEveryN, 2);
    expect(s.hasCredentials, isTrue);

    final b64 = base64Url.encode(utf8.encode(jsonEncode(payload))).replaceAll('=', '');
    expect(b64.isNotEmpty, isTrue);
  });

  test('NativeBridge version comparison works', () {
    expect(NativeBridge.isVersionNewer('2.0.1', '2.0.0'), isTrue);
    expect(NativeBridge.isVersionNewer('v2.1.0', '2.0.0'), isTrue);
    expect(NativeBridge.isVersionNewer('2.0.0', '2.0.0'), isFalse);
    expect(NativeBridge.isVersionNewer('1.7.0', '2.0.0'), isFalse);
  });
}
