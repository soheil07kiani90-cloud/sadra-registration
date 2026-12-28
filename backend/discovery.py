"""معرفی خودکار سرور در شبکه‌ی محلی.

دو روش هم‌زمان فعال می‌شود تا اپ کاتلین بدون IP دستی سرور را پیدا کند:
1. mDNS (DNS-SD) روی سرویس `_sadra._tcp.local.` — با NsdManager اندروید.
2. UDP broadcast responder روی پورت 45678 — کلاینت `SADRA_DISCOVER_V1` می‌فرستد و سرور JSON پاسخ می‌دهد.
"""

from __future__ import annotations

import json
import logging
import re
import socket
import threading

import config

log = logging.getLogger("sadra.discovery")


def get_lan_ips() -> list[str]:
    """آدرس‌های IPv4 غیرلوپ‌بک این دستگاه، با اولویت آدرس‌های LAN واقعی."""
    ips: set[str] = set()

    # آدرس اینترفیس اصلی (مسیر پیش‌فرض) بدون ارسال بسته
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("10.255.255.255", 1))
            ip = probe.getsockname()[0]
            if ip and not ip.startswith("127."):
                ips.add(ip)
        finally:
            probe.close()
    except OSError:
        pass

    # آدرس‌های نام میزبان
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127."):
                ips.add(ip)
    except OSError:
        pass

    def sort_key(ip: str) -> tuple[int, str]:
        if ip.startswith("192.168."):
            return (0, ip)
        if ip.startswith("10."):
            return (1, ip)
        if ip.startswith("172."):
            return (2, ip)
        if ip.startswith("169.254."):
            return (4, ip)
        return (3, ip)

    return sorted(ips, key=sort_key)


class UdpDiscoveryResponder(threading.Thread):
    def __init__(
        self,
        listen_port: int,
        service_port: int,
        school_name: str,
        service_id: str,
        api_version: int,
        mdns_service_type: str,
    ) -> None:
        super().__init__(name="sadra-udp-discovery", daemon=True)
        self.listen_port = listen_port
        self.service_port = service_port
        self.school_name = school_name
        self.service_id = service_id
        self.api_version = api_version
        self.mdns_service_type = mdns_service_type
        self._stop_event = threading.Event()

        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        except OSError:
            pass
        sock.bind(("0.0.0.0", listen_port))
        sock.settimeout(1.0)
        self.sock = sock

    def run(self) -> None:
        while not self._stop_event.is_set():
            try:
                data, addr = self.sock.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                break
            text = data.decode("utf-8", "ignore").strip().upper()
            if text != config.UDP_DISCOVERY_MAGIC.upper():
                continue
            payload = {
                "service": self.service_id,
                "version": self.api_version,
                "name": self.school_name,
                "port": self.service_port,
                "path": "/api",
                "mdns": self.mdns_service_type,
            }
            try:
                self.sock.sendto(json.dumps(payload, ensure_ascii=False).encode("utf-8"), addr)
            except OSError:
                pass

    def stop(self) -> None:
        self._stop_event.set()
        try:
            self.sock.close()
        except OSError:
            pass


class MdnsAdvertiser:
    def __init__(
        self,
        port: int,
        hostname: str,
        instance_name: str,
        ip_addresses: list[str],
        properties: dict[str, str],
    ) -> None:
        self.port = port
        self.hostname = hostname
        self.instance_name = instance_name
        self.ip_addresses = [ip for ip in ip_addresses if ip]
        self.properties = properties
        self.zc = None
        self.info = None

    def start(self) -> None:
        from zeroconf import ServiceInfo, Zeroconf

        safe_hostname = re.sub(r"[^a-zA-Z0-9-]", "-", self.hostname).strip("-").lower() or "sadra"
        server = f"{safe_hostname}.local."
        full_name = f"{self.instance_name}.{config.MDNS_SERVICE_TYPE}"

        try:
            info = ServiceInfo(
                config.MDNS_SERVICE_TYPE,
                full_name,
                port=self.port,
                properties=self.properties,
                server=server,
                parsed_addresses=self.ip_addresses or None,
            )
        except TypeError:
            # سازگاری با نسخه‌های قدیمی‌تر zeroconf
            info = ServiceInfo(
                config.MDNS_SERVICE_TYPE,
                full_name,
                port=self.port,
                properties=self.properties,
                server=server,
            )
            if self.ip_addresses:
                info.addresses = [socket.inet_aton(ip) for ip in self.ip_addresses]

        zc = Zeroconf()
        try:
            zc.register_service(info)
        except Exception:
            zc.close()
            raise
        self.zc = zc
        self.info = info

    def stop(self) -> None:
        if self.zc is None:
            return
        try:
            if self.info is not None:
                self.zc.unregister_service(self.info)
        except Exception:
            pass
        try:
            self.zc.close()
        except Exception:
            pass
        self.zc = None
        self.info = None


class DiscoveryService:
    def __init__(self, service_port: int) -> None:
        self.service_port = service_port
        self.ips: list[str] = []
        self.udp: UdpDiscoveryResponder | None = None
        self.mdns: MdnsAdvertiser | None = None

    def start(self) -> list[str]:
        self.ips = get_lan_ips()

        try:
            self.udp = UdpDiscoveryResponder(
                config.UDP_DISCOVERY_PORT,
                self.service_port,
                config.SCHOOL_NAME,
                config.SERVICE_ID,
                config.API_VERSION,
                config.MDNS_SERVICE_TYPE,
            )
            self.udp.start()
            log.info("UDP discovery listening on 0.0.0.0:%s", config.UDP_DISCOVERY_PORT)
        except OSError as exc:
            log.warning("UDP discovery could not start: %s", exc)
            self.udp = None

        try:
            self.mdns = MdnsAdvertiser(
                self.service_port,
                config.MDNS_HOSTNAME,
                config.MDNS_INSTANCE_NAME,
                self.ips,
                {
                    "path": "/api",
                    "ver": str(config.API_VERSION),
                    "service": config.SERVICE_ID,
                },
            )
            self.mdns.start()
            log.info(
                "mDNS service registered: %s (%s.local)",
                f"{config.MDNS_INSTANCE_NAME}.{config.MDNS_SERVICE_TYPE}",
                config.MDNS_HOSTNAME,
            )
        except Exception as exc:
            log.warning("mDNS could not start: %s", exc)
            self.mdns = None

        return self.ips

    def stop(self) -> None:
        if self.udp is not None:
            self.udp.stop()
            self.udp = None
        if self.mdns is not None:
            self.mdns.stop()
            self.mdns = None
