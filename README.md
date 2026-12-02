# PayGate: নিজস্ব bKash / Nagad / Rocket গেটওয়ে

Django ব্যাকেন্ড + Flutter (Android) SMS ফরওয়ার্ডার।

```
ক্লায়েন্ট সাইট ──create──▶ Django ──▶ /pay/<invoice>/ (চেকআউট)
কাস্টমার Send Money করে, TrxID + নিজের নাম্বার দেয়
পেমেন্ট নাম্বারের ফোনে SMS ──▶ Flutter অ্যাপ ──▶ /api/device/sms
Django: TrxID + মেথড + অ্যামাউন্ট + সেন্ডার নাম্বার মিলায় ──▶ paid ──▶ সাইন করা webhook
```

## ১. ব্যাকেন্ড চালু করা (লোকাল)

```bash
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py seed_demo          # মার্চেন্ট + ডিভাইস + ডেমো নাম্বার, কী গুলো প্রিন্ট করে
python manage.py runserver
python manage.py run_worker --loop  # আলাদা টার্মিনালে: webhook retry + এক্সপায়ারি
python manage.py test payments      # ১৮টি টেস্ট
```

Admin (`/admin/`) থেকে **Payment numbers**-এ আপনার আসল bKash/Nagad/Rocket নাম্বার বসান।

## ২. ফোন ছাড়া টেস্ট

```bash
python tools/send_test_sms.py --token dv_xxx --secret xxx --sender bKash \
  --body "You have received Tk 500.00 from 01712345678. Fee Tk 0.00. Balance Tk 1,500.00. TrxID 9K3L2M1ZXQ at 02/12/2026 14:30"
```

## ৩. ক্লায়েন্ট সাইটে ইন্টিগ্রেশন

`sdk/gateway_client.py` কপি করে ব্যবহার করুন (ফাইলের মাথায় উদাহরণ আছে)। অন্য ভাষার জন্য রুল:

- **Request সাইন:** `X-API-Key: <api_key>`, `X-Signature: hex(HMAC_SHA256(api_secret, raw_body))`
- `POST /api/v1/payments/create` → `{order_ref, amount, redirect_url, customer_name, metadata}` → `{invoice_id, payment_url}`
- কাস্টমারকে `payment_url`-এ পাঠান। ফেরার পর URL-এর `status` বিশ্বাস না করে `POST /api/v1/payments/verify {invoice_id}` দিয়ে যাচাই করুন।
- **Webhook:** header `X-Gateway-Signature: t=<unix>,v1=<hex>`, যেখানে `v1 = HMAC_SHA256(api_secret, "<t>.<raw_body>")`। ৫ মিনিটের বেশি পুরনো `t` বাতিল করুন। অর্ডার আপডেট idempotent রাখুন (একই webhook দুইবার আসতে পারে)। ২xx রিটার্ন না করলে ১মি, ৫মি, ১৫মি, ১ঘ, ৩ঘ, ৬ঘ, ১২ঘ, ২৪ঘ ব্যবধানে retry হয়।

## ৪. Flutter অ্যাপ (Flutter SDK লাগবে)

```bash
cd flutter_app
flutter create --platforms=android --org com.yourcompany .   # android/ ফোল্ডার বানায়, lib/ ঠিক থাকে
python3 setup_android.py                                     # manifest পারমিশন + minSdk 23
flutter pub get
flutter build apk --release
```

APK সাইডলোড করে ইনস্টল করুন, অ্যাপে সার্ভার URL + Device Token + Secret দিয়ে **সংযোগ পরীক্ষা** তারপর **চালু করুন**।

ফোনে যা করতে হবে: ব্যাটারি অপ্টিমাইজেশন বন্ধ, Xiaomi/Oppo/Vivo/Realme-তে Auto-start চালু এবং অ্যাপ "Recent apps"-এ লক করা, মোবাইল ডাটা বা ওয়াইফাই সবসময় চালু। অ্যাপ প্রতি ৬০ সেকেন্ডে heartbeat পাঠায় আর ইনবক্স থেকে মিস হওয়া SMS তুলে আনে। Admin → Devices-এ `online` দেখে অফলাইন ধরতে পারবেন।

## ৫. প্রোডাকশন চেকলিস্ট

- `.env.example` অনুযায়ী `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=0`, `DJANGO_ALLOWED_HOSTS`, `SITE_URL` সেট করুন, HTTPS বাধ্যতামূলক।
- PostgreSQL ব্যবহার করুন (`DB_NAME` সেট করলেই হবে), `select_for_update` তখন সঠিকভাবে কাজ করে।
- `python manage.py collectstatic`, তারপর `gunicorn config.wsgi -w 3`, সাথে `python manage.py run_worker --loop` আলাদা প্রসেসে (systemd/supervisor)।
- একাধিক gunicorn worker হলে `CACHES` Redis/DB-তে নিন (IP rate limit সঠিক গোনার জন্য)।
- বড় অ্যামাউন্টে `MANUAL_REVIEW_ABOVE` সেট করুন (যেমন 5000): ওই পেমেন্ট `review` স্ট্যাটাসে থাকবে, Admin থেকে অনুমোদন দিলে webhook যাবে।
- **parser:** `payments/parser.py`-এর regex আনুমানিক ফরম্যাটের। প্রথমে নিজের নাম্বারে ছোট অ্যামাউন্টে আসল টেস্ট করুন, Admin → Sms logs-এ `parsed=False` থাকলে কাঁচা SMS দেখে regex ঠিক করুন।

## ফ্লো ও সিকিউরিটি যা আছে

TrxID `UNIQUE`; মেথড, অ্যামাউন্ট (কম হলে paid হয় না) আর সেন্ডার নাম্বার ম্যাচ; পেমেন্ট প্রতি ৮ বার আর IP প্রতি ২০ বার সাবমিট লিমিট; ৩০ মিনিটে এক্সপায়ার; ডিভাইস রিকোয়েস্টে HMAC + টাইমস্ট্যাম্প; তালিকার বাইরের sender-এর SMS সার্ভারে সেভই হয় না; webhook HMAC + টাইমস্ট্যাম্প + retry।
