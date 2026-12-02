"""flutter create করার পর একবার চালান:  python3 setup_android.py
Android manifest-এ SMS/ফোরগ্রাউন্ড সার্ভিস পারমিশন বসায় আর minSdk 23 করে।"""
import pathlib
import re
import sys

root = pathlib.Path(__file__).parent / "android" / "app"
mf = root / "src" / "main" / "AndroidManifest.xml"
if not mf.exists():
    sys.exit("android/ ফোল্ডার নেই। আগে চালান: flutter create --platforms=android --org com.yourcompany .")

s = mf.read_text()
if "READ_SMS" not in s:
    if "xmlns:tools" not in s:
        s = s.replace("<manifest ", '<manifest xmlns:tools="http://schemas.android.com/tools" ', 1)
    perms = """
    <uses-permission android:name="android.permission.READ_SMS"/>
    <uses-permission android:name="android.permission.RECEIVE_SMS"/>
    <uses-permission android:name="android.permission.INTERNET"/>
    <uses-permission android:name="android.permission.POST_NOTIFICATIONS"/>
    <uses-permission android:name="android.permission.FOREGROUND_SERVICE"/>
    <uses-permission android:name="android.permission.FOREGROUND_SERVICE_DATA_SYNC"/>
    <uses-permission android:name="android.permission.WAKE_LOCK"/>
    <uses-permission android:name="android.permission.RECEIVE_BOOT_COMPLETED"/>
    <uses-permission android:name="android.permission.REQUEST_IGNORE_BATTERY_OPTIMIZATIONS"/>
"""
    s = re.sub(r"(<manifest[^>]*>)", r"\1" + perms, s, count=1)
    extra = """
        <receiver android:name="com.shounakmulay.telephony.sms.IncomingSmsReceiver"
            android:permission="android.permission.BROADCAST_SMS" android:exported="true">
            <intent-filter><action android:name="android.provider.Telephony.SMS_RECEIVED"/></intent-filter>
        </receiver>
        <service android:name="id.flutter.flutter_background_service.BackgroundService"
            android:foregroundServiceType="dataSync"
            tools:replace="android:exported,android:foregroundServiceType"
            android:exported="true"/>
"""
    s = s.replace("</application>", extra + "    </application>", 1)
    mf.write_text(s)
    print("AndroidManifest.xml আপডেট হয়েছে")
else:
    print("AndroidManifest.xml আগেই আপডেট করা")

for name in ("build.gradle.kts", "build.gradle"):
    g = root / name
    if g.exists():
        t = g.read_text()
        t2 = re.sub(r"minSdk(Version)?\s*=?\s*flutter\.minSdkVersion", lambda m: "minSdk = 23" if name.endswith("kts") else "minSdkVersion 23", t)
        if t2 != t:
            g.write_text(t2)
            print(f"{name}: minSdk 23 করা হয়েছে")
