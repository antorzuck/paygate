import 'dart:async';

import 'package:another_telephony/telephony.dart';
import 'package:flutter/material.dart';
import 'package:flutter_background_service/flutter_background_service.dart';
import 'package:permission_handler/permission_handler.dart';

import 'forwarder.dart';
import 'service.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await configureService();
  runApp(const App());
}

class App extends StatelessWidget {
  const App({super.key});
  @override
  Widget build(BuildContext context) => MaterialApp(
        title: 'PayGate Device',
        debugShowCheckedModeBanner: false,
        theme: ThemeData(colorSchemeSeed: const Color(0xFF1F6F5C), useMaterial3: true),
        home: const Home(),
      );
}

class Home extends StatefulWidget {
  const Home({super.key});
  @override
  State<Home> createState() => _HomeState();
}

class _HomeState extends State<Home> {
  final _url = TextEditingController();
  final _token = TextEditingController();
  final _secret = TextEditingController();
  bool _running = false;
  int _queue = 0;
  List<String> _logs = [];
  String _msg = '';
  Timer? _timer;

  @override
  void initState() {
    super.initState();
    _load();
    _timer = Timer.periodic(const Duration(seconds: 3), (_) => _refresh());
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _load() async {
    final c = await Forwarder.loadConfig();
    _url.text = c.url;
    _token.text = c.token;
    _secret.text = c.secret;
    await _refresh();
    if (c.ok && await Permission.sms.isGranted) _listen();
  }

  Future<void> _refresh() async {
    final running = await FlutterBackgroundService().isRunning();
    final q = await Forwarder.queueLength();
    final l = await Forwarder.logs();
    if (mounted) setState(() { _running = running; _queue = q; _logs = l; });
  }

  void _listen() {
    try {
      Telephony.instance.listenIncomingSms(
        onNewMessage: (m) => Forwarder.handleSms(m.address, m.body),
        onBackgroundMessage: smsBackgroundHandler,
        listenInBackground: true,
      );
    } catch (_) {}
  }

  void _say(String s) => setState(() => _msg = s);

  Future<void> _save() async {
    await Forwarder.saveConfig(_url.text, _token.text, _secret.text);
    _say('সেভ হয়েছে');
  }

  Future<void> _test() async {
    await _save();
    _say('পরীক্ষা চলছে…');
    _say(await Forwarder.testConnection());
  }

  Future<void> _start() async {
    await _save();
    final sms = await Permission.sms.request();
    if (!sms.isGranted) return _say('SMS পারমিশন ছাড়া অ্যাপ কাজ করবে না');
    await Permission.notification.request();
    await Permission.ignoreBatteryOptimizations.request();
    _listen();
    await FlutterBackgroundService().startService();
    _say('সার্ভিস চালু হয়েছে');
    await _refresh();
  }

  Future<void> _stop() async {
    FlutterBackgroundService().invoke('stop');
    _say('সার্ভিস বন্ধ করা হয়েছে');
    await Future.delayed(const Duration(milliseconds: 500));
    await _refresh();
  }

  Future<void> _sync() async {
    _say('গত ২৪ ঘণ্টার SMS সিঙ্ক হচ্ছে…');
    await Forwarder.syncRecent(const Duration(hours: 24));
    _say('সিঙ্ক শেষ');
    await _refresh();
  }

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    return Scaffold(
      appBar: AppBar(title: const Text('PayGate Device')),
      body: ListView(padding: const EdgeInsets.all(16), children: [
        Card(
          color: _running ? cs.primaryContainer : cs.errorContainer,
          child: ListTile(
            leading: Icon(_running ? Icons.check_circle : Icons.error_outline),
            title: Text(_running ? 'চালু আছে' : 'বন্ধ আছে'),
            subtitle: Text('কিউতে অপেক্ষমাণ SMS: $_queue'),
          ),
        ),
        const SizedBox(height: 12),
        TextField(controller: _url, keyboardType: TextInputType.url,
            decoration: const InputDecoration(labelText: 'সার্ভার URL', hintText: 'https://pay.yourdomain.com', border: OutlineInputBorder())),
        const SizedBox(height: 10),
        TextField(controller: _token,
            decoration: const InputDecoration(labelText: 'Device Token', border: OutlineInputBorder())),
        const SizedBox(height: 10),
        TextField(controller: _secret, obscureText: true,
            decoration: const InputDecoration(labelText: 'Device Secret', border: OutlineInputBorder())),
        const SizedBox(height: 14),
        Wrap(spacing: 10, runSpacing: 10, children: [
          FilledButton(onPressed: _running ? null : _start, child: const Text('চালু করুন')),
          OutlinedButton(onPressed: _running ? _stop : null, child: const Text('বন্ধ করুন')),
          OutlinedButton(onPressed: _test, child: const Text('সংযোগ পরীক্ষা')),
          OutlinedButton(onPressed: _sync, child: const Text('গত ২৪ ঘণ্টা সিঙ্ক')),
        ]),
        if (_msg.isNotEmpty) Padding(padding: const EdgeInsets.only(top: 12), child: Text(_msg)),
        const SizedBox(height: 18),
        Text('সাম্প্রতিক কার্যক্রম', style: Theme.of(context).textTheme.titleSmall),
        const Divider(),
        if (_logs.isEmpty) const Text('এখনও কিছু নেই'),
        for (final l in _logs) Padding(padding: const EdgeInsets.symmetric(vertical: 3), child: Text(l, style: const TextStyle(fontSize: 13))),
      ]),
    );
  }
}
