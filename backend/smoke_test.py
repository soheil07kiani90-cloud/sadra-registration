"""تست سریع سراسری بک‌اند (با سرور در حال اجرا).

    python smoke_test.py
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("SADRA_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "sadra-admin")
UDP_PORT = int(os.environ.get("UDP_DISCOVERY_PORT", "45678"))

PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")

failures: list[str] = []


def check(name: str, condition: bool, extra: str = "") -> None:
    if condition:
        print(f"[PASS] {name}")
    else:
        print(f"[FAIL] {name} {extra}")
        failures.append(name)


def make_valid_nid(seed: int) -> str:
    digits = f"{seed:09d}"[-9:]
    total = sum(int(digits[i]) * (10 - i) for i in range(9))
    remainder = total % 11
    check_digit = remainder if remainder < 2 else 11 - remainder
    return digits + str(check_digit)


def request(method: str, path: str, *, body: bytes | None = None, headers: dict | None = None, timeout: float = 15):
    req = urllib.request.Request(BASE + path, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


def jreq(method: str, path: str, payload: dict | None = None, token: str | None = None):
    headers = {}
    body = None
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    status, resp_headers, raw = request(method, path, body=body, headers=headers)
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        data = {"_raw": raw}
    return status, data, resp_headers, raw


def multipart(fields: dict, files: dict) -> tuple[bytes, str]:
    boundary = "----sadra" + secrets.token_hex(12)
    body = bytearray()
    for key, value in fields.items():
        body += f"--{boundary}\r\n".encode()
        body += f'Content-Disposition: form-data; name="{key}"\r\n\r\n'.encode("utf-8")
        body += str(value).encode("utf-8") + b"\r\n"
    for key, (filename, content, content_type) in files.items():
        body += f"--{boundary}\r\n".encode()
        body += f'Content-Disposition: form-data; name="{key}"; filename="{filename}"\r\n'.encode("utf-8")
        body += f"Content-Type: {content_type}\r\n\r\n".encode("utf-8")
        body += content + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    return bytes(body), f"multipart/form-data; boundary={boundary}"


def base_fields(nid: str) -> dict:
    return {
        "student_name": "امیرحسین رضایی",
        "national_id": nid,
        "father_name": "محمدرضا",
        "mother_name": "فاطمه کریمی",
        "father_phone": "۰۹۱۲۳۴۵۶۷۸۹",
        "mother_phone": "0912-987-6543",
        "eitaa_phone": "09123456789",
        "address": "تهران، خیابان شریعتی، کوچه بهار، پلاک ۱۴، واحد ۳",
        "primary_school": "دبستان شهید مطهری",
        "weak_subjects": json.dumps(["ریاضی", "علوم تجربی"], ensure_ascii=False),
    }


def check_http_endpoints() -> None:
    status, data, _, _ = jreq("GET", "/api/health")
    check("health 200", status == 200 and data.get("status") == "ok", str(data))

    status, data, _, _ = jreq("GET", "/api/config")
    check(
        "config 200 + school name",
        status == 200 and data.get("school", {}).get("name") == "دبیرستان صدرا" and len(data.get("subjects", [])) == 6,
        str(data)[:200],
    )

    # validation errors
    status, data, _, _ = jreq("POST", "/api/registrations")
    check(
        "empty registration -> 422 with field errors",
        status == 422 and data.get("code") == "validation_error" and "student_name" in data.get("errors", {}),
        str(data)[:200],
    )

    nid = make_valid_nid(123456789)
    fields = base_fields(nid)
    body, ctype = multipart(
        fields,
        {
            "student_photo": ("photo.png", PNG_1X1, "image/png"),
            "report_card": ("report.png", PNG_1X1, "image/png"),
        },
    )
    status, _, raw = request("POST", "/api/registrations", body=body, headers={"Content-Type": ctype})
    data = json.loads(raw.decode("utf-8"))
    reg = data.get("registration", {})
    code = reg.get("tracking_code", "")
    check(
        "create registration 201",
        status == 201 and reg.get("student_name") == "امیرحسین رضایی" and reg.get("national_id") == nid,
        str(data)[:300],
    )
    check(
        "tracking code format + card exam info",
        bool(code) and code.count("-") == 1 and data.get("exam", {}).get("title", "").startswith("آزمون ورودی"),
        str(data)[:200],
    )
    # duplicate
    status, _, raw = request("POST", "/api/registrations", body=body, headers={"Content-Type": ctype})
    dup = json.loads(raw.decode("utf-8"))
    check("duplicate national id -> 409", status == 409 and dup.get("code") == "duplicate_national_id", str(dup)[:200])

    # track
    status, data, _, _ = jreq("GET", f"/api/track/{code}")
    check("track by code 200", status == 200 and data.get("registration", {}).get("tracking_code") == code, str(data)[:200])
    persian_code = code.translate(PERSIAN_DIGITS)
    status, data, _, _ = jreq("GET", f"/api/track/{urllib.parse.quote(persian_code)}")
    check("track by Persian-digit code 200", status == 200 and data.get("registration", {}).get("tracking_code") == code, str(data)[:200])
    status, data, _, _ = jreq("GET", "/api/track/1405-99999")
    check("track unknown -> 404", status == 404 and data.get("code") == "not_found", str(data)[:200])

    status, headers, raw = request("GET", f"/api/track/{code}/photo")
    check("track photo 200 PNG", status == 200 and raw == PNG_1X1 and "image/png" in headers.get("content-type", ""), headers.get("content-type", ""))

    # bad image
    bad_fields = base_fields(make_valid_nid(987654321))
    body2, ctype2 = multipart(
        bad_fields,
        {
            "student_photo": ("photo.txt", b"not an image", "text/plain"),
            "report_card": ("report.png", PNG_1X1, "image/png"),
        },
    )
    status, _, raw = request("POST", "/api/registrations", body=body2, headers={"Content-Type": ctype2})
    bad = json.loads(raw.decode("utf-8"))
    check(
        "invalid image -> 422 student_photo error",
        status == 422 and bad.get("code") == "validation_error" and "student_photo" in bad.get("errors", {}),
        str(bad)[:200],
    )

    # admin auth
    status, data, _, _ = jreq("POST", "/api/admin/login", {"password": "wrong-password"})
    check("admin wrong password -> 401", status == 401 and data.get("code") == "invalid_password", str(data)[:200])
    status, data, _, _ = jreq("GET", "/api/admin/registrations")
    check("admin list without token -> 401", status == 401 and data.get("code") == "unauthorized", str(data)[:200])
    status, data, _, _ = jreq("POST", "/api/admin/login", {"password": ADMIN_PASSWORD})
    token = data.get("token", "")
    check("admin login -> token", status == 200 and bool(token), str(data)[:200])

    status, data, _, _ = jreq("GET", "/api/admin/registrations", token=token)
    check(
        "admin list -> 1 registration with card fields",
        status == 200 and data.get("total", 0) >= 1 and data["items"][0]["tracking_code"] == code
        and data["items"][0]["weak_subjects"] == ["ریاضی", "علوم تجربی"],
        str(data)[:300],
    )
    status, data, _, _ = jreq("GET", "/api/admin/registrations?q=" + urllib.parse.quote("رضایی"), token=token)
    check("admin search by name", status == 200 and data.get("total", 0) >= 1, str(data)[:200])
    status, data, _, _ = jreq("GET", "/api/admin/registrations?q=" + urllib.parse.quote(nid.translate(PERSIAN_DIGITS)), token=token)
    check("admin search by Persian digits national id", status == 200 and data.get("total", 0) >= 1, str(data)[:200])

    status, listing, _, _ = jreq("GET", "/api/admin/registrations", token=token)
    reg_id = listing["items"][0]["id"]
    status, detail, _, _ = jreq("GET", f"/api/admin/registrations/{reg_id}", token=token)
    check(
        "admin detail full fields",
        status == 200 and detail.get("mother_name") == "فاطمه کریمی" and detail.get("address", "").startswith("تهران")
        and detail.get("father_phone") == "09123456789" and detail.get("mother_phone") == "09129876543",
        str(detail)[:300],
    )
    status, headers, raw = request("GET", detail["student_photo_url"])
    check("admin photo URL (token query) 200 PNG", status == 200 and raw == PNG_1X1, str(headers)[:100])
    status, headers, raw = request("GET", detail["report_card_url"])
    check("admin report-card URL 200 PNG", status == 200 and raw == PNG_1X1, str(headers)[:100])

    # CSV export
    status, headers, raw = request("GET", f"/api/admin/export.csv?token={token}")
    csv_text = raw.decode("utf-8-sig")
    check(
        "export.csv BOM + headers + row",
        status == 200 and raw.startswith(b"\xef\xbb\xbf") and "text/csv" in headers.get("content-type", "")
        and csv_text.splitlines()[0].startswith("ردیف,") and code in csv_text and "attachment" in headers.get("content-disposition", ""),
        f"{status} {headers.get('content-type', '')}",
    )

    # logout
    status, data, _, _ = jreq("POST", "/api/admin/logout", token=token)
    check("admin logout", status == 200 and data.get("ok") is True, str(data))
    status, data, _, _ = jreq("GET", "/api/admin/registrations", token=token)
    check("token revoked after logout -> 401", status == 401, str(data)[:200])


def check_udp_discovery() -> None:
    payload = b"SADRA_DISCOVER_V1"
    targets = [("127.0.0.1", UDP_PORT), ("255.255.255.255", UDP_PORT)]
    found = None
    for target in targets:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(2.0)
        try:
            sock.sendto(payload, target)
            data, addr = sock.recvfrom(2048)
            found = (json.loads(data.decode("utf-8")), addr)
            break
        except (OSError, json.JSONDecodeError):
            continue
        finally:
            sock.close()
    check(
        "UDP discovery responds on 45678",
        found is not None and found[0].get("service") == "sadra-registration" and found[0].get("port") == 8000,
        str(found),
    )
    if found:
        print(f"       UDP reply from {found[1][0]} -> {found[0]}")


def check_mdns() -> None:
    try:
        from zeroconf import ServiceBrowser, ServiceListener, Zeroconf
    except Exception as exc:
        check("mDNS discovery (zeroconf installed)", False, str(exc))
        return

    class Listener(ServiceListener):
        def __init__(self) -> None:
            self.names: list[str] = []

        def add_service(self, zc, type_, name):
            self.names.append(name)

        def update_service(self, zc, type_, name):
            pass

        def remove_service(self, zc, type_, name):
            pass

    zc = Zeroconf()
    listener = Listener()
    ServiceBrowser(zc, "_sadra._tcp.local.", listener)
    deadline = time.time() + 4
    while time.time() < deadline and not listener.names:
        time.sleep(0.2)
    info = None
    if listener.names:
        info = zc.get_service_info("_sadra._tcp.local.", listener.names[0], timeout=3000)
    zc.close()
    ok = bool(info) and info.port == 8000 and bool(info.parsed_addresses())
    check(
        "mDNS service discovered + resolved",
        ok,
        f"names={listener.names} port={getattr(info, 'port', None)} addrs={getattr(info, 'parsed_addresses', lambda: [])() if info else []}",
    )
    if info:
        print(f"       mDNS name={listener.names[0]} server={info.server} addresses={info.parsed_addresses()} port={info.port}")


def main() -> int:
    print(f"Base URL: {BASE}")
    check_http_endpoints()
    check_udp_discovery()
    check_mdns()
    print()
    if failures:
        print(f"FAILED: {len(failures)} check(s): {', '.join(failures)}")
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
