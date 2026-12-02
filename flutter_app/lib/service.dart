import 'dart:async';
import 'dart:ui';

import 'package:flutter_background_service/flutter_background_service.dart';

import 'forwarder.dart';

Future<void> configureService() async {
  await FlutterBackgroundService().configure(
    androidConfiguration: AndroidConfiguration(
      onStart: onServiceStart,
      autoStart: false,
      isForegroundMode: true,
      initialNotificationTitle: 'PayGate Device',
      initialNotificationContent: 'SMS ফরওয়ার্ডার চালু আছে',
    ),
    iosConfiguration: IosConfiguration(autoStart: false),
  );
}

@pragma('vm:entry-point')
void onServiceStart(ServiceInstance service) async {
  DartPluginRegistrant.ensureInitialized();
  service.on('stop').listen((_) => service.stopSelf());

  Future<void> tick() async {
    await Forwarder.heartbeat();
    await Forwarder.syncRecent(const Duration(minutes: 20));
    await Forwarder.flush();
  }

  await tick();
  Timer.periodic(const Duration(seconds: 60), (_) => tick());
}
