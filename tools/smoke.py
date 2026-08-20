"""Quick check: does a stdlib urllib client get JSON from the live API?"""
import json
import datetime as dt
import http.cookiejar
import urllib.request

BASE = "https://migri.vihta.com/public/migri/api"
OFFICE = "08d44a6b-af37-4a30-8462-1d6f5fc5cd61"
SERVICE = "3e03034d-a44b-4771-b1e5-2c4a6f581b7d"
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")


def main():
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    headers = {"Content-Type": "application/json", "User-Agent": UA,
               "Origin": "https://migri.vihta.com",
               "Referer": "https://migri.vihta.com/public/migri/"}

    req = urllib.request.Request(BASE + "/sessions", data=b"{}", headers=headers, method="POST")
    opener.open(req, timeout=20).read()

    start = dt.date.today().isoformat()
    url = (f"{BASE}/upcoming/services?mode=FAMILY&office_id={OFFICE}"
           f"&start_date={start}&start_hours=0&end_hours=24&max_amount=24")
    body = json.dumps({
        "serviceSelections": [{"values": [SERVICE]}] * 3,
        "extraServices": [],
    }).encode()
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    raw = opener.open(req, timeout=20).read().decode()

    print("first 200 chars:", raw[:200])
    parsed = json.loads(raw)  # raises if HTML
    n = len(parsed.get("availabilities", []))
    print(f"OK: parsed JSON, {n} availabilities")


if __name__ == "__main__":
    main()
