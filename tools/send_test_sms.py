"""ফোন ছাড়াই ডিভাইসের মতো SMS পাঠিয়ে সার্ভার টেস্ট করুন।

  python tools/send_test_sms.py --url http://127.0.0.1:8000 --token dv_xxx --secret xxx \
      --sender bKash --body "You have received Tk 500.00 from 01712345678. Fee Tk 0.00. Balance Tk 1,500.00. TrxID 9K3L2M1ZXQ at 02/12/2026 14:30"
"""
import argparse
import hashlib
import hmac
import json
import time
import urllib.request

ap = argparse.ArgumentParser()
ap.add_argument("--url", default="http://127.0.0.1:8000")
ap.add_argument("--token", required=True)
ap.add_argument("--secret", required=True)
ap.add_argument("--sender", default="bKash")
ap.add_argument("--body", required=True)
a = ap.parse_args()

body = json.dumps({"sender": a.sender, "body": a.body}).encode()
ts = str(int(time.time()))
sig = hmac.new(a.secret.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()
req = urllib.request.Request(a.url + "/api/device/sms", data=body, headers={
    "Content-Type": "application/json", "X-Device-Token": a.token, "X-Timestamp": ts, "X-Signature": sig})
print(urllib.request.urlopen(req).read().decode())
