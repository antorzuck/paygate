import 'dart:async';
import 'dart:convert';

import 'package:another_telephony/telephony.dart';
import 'package:crypto/crypto.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

/// শুধু এই sender-এর SMS সার্ভারে যায়। বাকি কোনো SMS ফোন থেকে বের হয় না।
const allowedSenders = ['bkash', 'nagad', '16216', 'rocket'];

const _kUrl = 'server_url', _kToken = 'device_token', _kSecret = 'device_secret';
const _kQueue = 'queue', _kLog = 'log', _kSeen = 'seen';

/// অ্যাপ বন্ধ/ব্যাকগ্রাউন্ডে থাকলেও Android এই ফাংশন চালায়।
@pragma('vm:entry-point')
Future<void> smsBackgroundHandler(SmsMessage m) async {
  await Forwarder.handleSms(m.address, m.body);
}

class Config {
  final String url, token, secret;
  const Config(this.url, this.token, this.secret);
  bool get ok => url.isNotEmpty && token.isNotEmpty && secret.isNotEmpty;
}

class Forwarder {
  static bool _flushing = false;

  static Future<SharedPreferences> _prefs() async {
    final p = await SharedPreferences.getInstance();
    await p.reload(); // অন্য isolate-এর লেখা ডাটা পড়ার জন্য
    return p;
  }

  // ---------- কনফিগ ----------
  static Future<Config> loadConfig() async {
    final p = await _prefs();
    return Config(p.getString(_kUrl) ?? '', p.getString(_kToken) ?? '', p.getString(_kSecret) ?? '');
  }

  static Future<void> saveConfig(String url, String token, String secret) async {
    final p = await _prefs();
    await p.setString(_kUrl, url.trim().replaceAll(RegExp(r'/+$'), ''));
    await p.setString(_kToken, token.trim());
    await p.setString(_kSecret, secret.trim());
  }

  // ---------- লগ ----------
  static Future<void> _log(String line) async {
    final p = await _prefs();
    final list = p.getStringList(_kLog) ?? [];
    final t = DateTime.now().toIso8601String().substring(5, 19).replaceFirst('T', ' ');
    list.insert(0, '$t  $line');
    await p.setStringList(_kLog, list.take(60).toList());
  }

  static Future<List<String>> logs() async => (await _prefs()).getStringList(_kLog) ?? [];
  static Future<int> queueLength() async => ((await _prefs()).getStringList(_kQueue) ?? []).length;

  // ---------- সাইন করা রিকোয়েস্ট ----------
  static Future<http.Response> _post(Config c, String path, Map<String, dynamic> payload) {
    final body = utf8.encode(jsonEncode(payload));
    final ts = (DateTime.now().millisecondsSinceEpoch ~/ 1000).toString();
    final sig = Hmac(sha256, utf8.encode(c.secret)).convert([...utf8.encode('$ts.'), ...body]).toString();
    return http
        .post(Uri.parse('${c.url}$path'),
            headers: {
              'Content-Type': 'application/json',
              'X-Device-Token': c.token,
              'X-Timestamp': ts,
              'X-Signature': sig,
            },
            body: body)
        .timeout(const Duration(seconds: 15));
  }

  /// সার্ভার পর্যন্ত পৌঁছানো আর সাইন ঠিক আছে কি না টেস্ট।
  static Future<String> testConnection() async {
    final c = await loadConfig();
    if (!c.ok) return 'আগে সার্ভার URL, Token আর Secret সেভ করুন';
    try {
      final r = await _post(c, '/api/device/heartbeat', {});
      if (r.statusCode == 200) return 'সংযোগ ঠিক আছে';
      if (r.statusCode == 401) return 'Token/Secret ভুল অথবা ফোনের সময় ভুল';
      return 'সার্ভার সাড়া দিয়েছে: ${r.statusCode}';
    } catch (e) {
      return 'সার্ভারে পৌঁছানো যায়নি: $e';
    }
  }

  static Future<void> heartbeat() async {
    final c = await loadConfig();
    if (!c.ok) return;
    try {
      await _post(c, '/api/device/heartbeat', {});
    } catch (_) {}
  }

  // ---------- SMS হ্যান্ডলিং ----------
  static Future<void> handleSms(String? sender, String? body) async {
    if (sender == null || body == null) return;
    if (!allowedSenders.contains(sender.trim().toLowerCase())) return;
    await _enqueue({'sender': sender, 'body': body});
    await flush();
  }

  static Future<void> _enqueue(Map<String, String> item) async {
    final p = await _prefs();
    final q = p.getStringList(_kQueue) ?? [];
    q.add(jsonEncode(item));
    await p.setStringList(_kQueue, q);
  }

  /// কিউ থেকে একটা একটা করে পাঠায়। নেটওয়ার্ক না থাকলে কিউতে থাকে, পরে আবার চেষ্টা হয়।
  static Future<void> flush() async {
    if (_flushing) return;
    _flushing = true;
    try {
      final c = await loadConfig();
      if (!c.ok) return;
      final p = await _prefs();
      var q = p.getStringList(_kQueue) ?? [];
      while (q.isNotEmpty) {
        final item = jsonDecode(q.first) as Map<String, dynamic>;
        try {
          final r = await _post(c, '/api/device/sms', {'sender': item['sender'], 'body': item['body']});
          if (r.statusCode == 200) {
            final d = jsonDecode(r.body);
            await _log('${item['sender']}  ${d['matched'] == true ? 'ম্যাচ হয়েছে' : d['parsed'] == false ? 'পার্স হয়নি' : 'পাঠানো হয়েছে'}');
            q.removeAt(0);
            await p.setStringList(_kQueue, q);
          } else {
            await _log('সার্ভার ${r.statusCode} — পরে আবার চেষ্টা হবে');
            break;
          }
        } catch (e) {
          await _log('অফলাইন — কিউতে আছে (${q.length})');
          break;
        }
      }
    } finally {
      _flushing = false;
    }
  }

  /// SMS রিসিভার যদি OS মেরে ফেলে, ইনবক্স থেকে মিস হওয়া SMS তুলে আনে।
  /// সার্ভার TrxID দিয়ে ডুপ্লিকেট ফেলে দেয়, তাই দুইবার গেলেও সমস্যা নেই।
  static Future<void> syncRecent(Duration window) async {
    try {
      final since = DateTime.now().subtract(window).millisecondsSinceEpoch;
      final msgs = await Telephony.instance.getInboxSms(
        columns: [SmsColumn.ADDRESS, SmsColumn.BODY, SmsColumn.DATE],
        filter: SmsFilter.where(SmsColumn.DATE).greaterThan(since.toString()),
      );
      final p = await _prefs();
      final seen = (p.getStringList(_kSeen) ?? []).toSet();
      for (final m in msgs) {
        final key = '${m.address}|${m.date}';
        if (seen.contains(key)) continue;
        seen.add(key);
        if (m.address != null && allowedSenders.contains(m.address!.trim().toLowerCase()) && m.body != null) {
          await _enqueue({'sender': m.address!, 'body': m.body!});
        }
      }
      await p.setStringList(_kSeen, seen.toList().reversed.take(300).toList());
      await flush();
    } catch (_) {}
  }
}
