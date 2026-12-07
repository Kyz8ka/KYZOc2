from __future__ import annotations

import json
import platform
import shutil
import socket
import struct
import subprocess
import time
from pathlib import Path

import psutil

# Per-interface snapshot: recv_bytes, sent_bytes, recv_packets, sent_packets, monotonic_ts
_network_previous: dict[str, tuple[int, int, int, int, float]] = {}
# Disk I/O snapshot: read_bytes, write_bytes, read_count, write_count, monotonic_ts
_disk_previous: tuple[int, int, int, int, float] | None = None

SERVICE_CATALOG = (
    ("nginx", "nginx.service", ("nginx",)),
    ("ssh", "ssh.service", ("sshd", "ssh")),
    ("tailscale", "tailscaled.service", ("tailscale",)),
    ("docker", "docker.service", ("docker",)),
    ("cockpit", "cockpit.socket", ("cockpit-ws",)),
    ("filebrowser", "filebrowser.service", ("filebrowser",)),
    ("uptime-kuma", "uptime-kuma.service", ()),
)

# Virtual/container/tunnel ifaces excluded from primary uplink throughput
_VIRTUAL_IFACE_PREFIXES = (
    "docker",
    "br-",
    "veth",
    "virbr",
    "cni-",
    "flannel",
    "kube-",
    "nerdctl",
    "tailscale",
    "tun",
    "tap",
    "wg",
)


def _cpu_temp() -> float | None:
    try:
        sensors = psutil.sensors_temperatures()
    except Exception:
        return None
    for key in ("coretemp", "k10temp", "cpu_thermal", "soc_thermal", "acpitz"):
        entries = sensors.get(key)
        if entries:
            return entries[0].current
    for entries in sensors.values():
        if entries:
            return entries[0].current
    return None


def _os_release() -> dict:
    target = Path("/etc/os-release")
    if not target.exists():
        return {}
    fields = {}
    for line in target.read_text("utf-8").splitlines():
        if "=" in line:
            key, _, value = line.partition("=")
            fields[key] = value.strip().strip('"')
    return fields


def overview() -> dict:
    vm = psutil.virtual_memory()
    sw = psutil.swap_memory()
    du = psutil.disk_usage("/")
    freq = psutil.cpu_freq()
    per_core = psutil.cpu_percent(interval=None, percpu=True) or []
    overall_cpu = round(sum(per_core) / len(per_core), 1) if per_core else 0.0
    times = psutil.cpu_times_percent(interval=None)
    return {
        "cpu_percent": overall_cpu,
        "cpu_count": psutil.cpu_count() or 0,
        "cpu_freq": round(freq.current, 0) if freq else 0,
        "cpu_per_core": [round(value, 1) for value in per_core],
        "cpu_times": {
            "user": getattr(times, "user", None),
            "system": getattr(times, "system", None),
            "idle": getattr(times, "idle", None),
            "iowait": getattr(times, "iowait", None),
            "irq": getattr(times, "irq", None),
            "softirq": getattr(times, "softirq", None),
        },
        "ram": {"total": vm.total, "used": vm.used, "available": vm.available, "percent": vm.percent},
        "swap": {"total": sw.total, "used": sw.used, "percent": sw.percent},
        "disk": {"total": du.total, "used": du.used, "free": du.free, "percent": du.percent},
        "disk_io": _disk_io(),
        "top_cpu": _top_processes(by="cpu"),
        "uptime": int(time.time() - psutil.boot_time()),
        "load": list(psutil.getloadavg()),
        "temp": _cpu_temp(),
        "collected_at": time.time(),
    }


def _disk_io() -> dict:
    global _disk_previous
    now = time.monotonic()
    try:
        counters = psutil.disk_io_counters()
    except Exception:
        return {
            "available": False,
            "error": "Disk I/O counters unavailable",
            "read_bytes": None,
            "write_bytes": None,
            "read_bytes_rate": None,
            "write_bytes_rate": None,
            "read_count": None,
            "write_count": None,
            "read_count_rate": None,
            "write_count_rate": None,
        }
    if counters is None:
        return {
            "available": False,
            "error": "Kernel does not expose disk I/O counters",
            "read_bytes": None,
            "write_bytes": None,
            "read_bytes_rate": None,
            "write_bytes_rate": None,
            "read_count": None,
            "write_count": None,
            "read_count_rate": None,
            "write_count_rate": None,
        }

    previous = _disk_previous
    elapsed = (now - previous[4]) if previous else 0.0
    read_rate = _rate(counters.read_bytes, previous[0] if previous else None, elapsed)
    write_rate = _rate(counters.write_bytes, previous[1] if previous else None, elapsed)
    read_ops = _rate(counters.read_count, previous[2] if previous else None, elapsed)
    write_ops = _rate(counters.write_count, previous[3] if previous else None, elapsed)
    _disk_previous = (
        counters.read_bytes,
        counters.write_bytes,
        counters.read_count,
        counters.write_count,
        now,
    )
    return {
        "available": True,
        "error": None,
        "read_bytes": counters.read_bytes,
        "write_bytes": counters.write_bytes,
        "read_count": counters.read_count,
        "write_count": counters.write_count,
        "read_bytes_rate": read_rate,
        "write_bytes_rate": write_rate,
        "read_count_rate": read_ops,
        "write_count_rate": write_ops,
        "sample_seconds": round(elapsed, 3) if previous and elapsed else None,
    }


def _top_processes(by: str = "cpu", limit: int = 5) -> list[dict]:
    rows: list[dict] = []
    try:
        processes = list(psutil.process_iter(["pid", "name", "username", "memory_percent"]))
    except Exception:
        return rows
    for process in processes:
        try:
            info = process.info
            rows.append({
                "pid": info.get("pid"),
                "name": info.get("name") or "unknown",
                "user": info.get("username"),
                "cpu_percent": round(float(process.cpu_percent(interval=None)), 1),
                "memory_percent": round(float(info.get("memory_percent") or 0), 1),
            })
        except (psutil.Error, OSError):
            continue
    key = "cpu_percent" if by == "cpu" else "memory_percent"
    rows.sort(key=lambda item: item[key], reverse=True)
    return rows[:limit]


def processes(limit: int = 40) -> dict:
    limit = max(1, min(int(limit), 100))
    rows = []
    try:
        running = list(psutil.process_iter(["pid", "name", "username", "memory_percent"]))
    except psutil.Error as error:
        return {"available": False, "error": str(error), "processes": [], "collected_at": time.time()}

    for process in running:
        try:
            info = process.info
            rows.append({
                "pid": info["pid"],
                "name": info.get("name") or "unknown",
                "user": info.get("username"),
                "cpu_percent": round(float(process.cpu_percent(interval=None)), 1),
                "memory_percent": round(float(info.get("memory_percent") or 0), 1),
                "started_at": process.create_time(),
            })
        except (psutil.Error, OSError):
            continue
    rows.sort(key=lambda item: (item["cpu_percent"], item["memory_percent"]), reverse=True)
    return {
        "available": True,
        "error": None,
        "processes": rows[:limit],
        "total": len(rows),
        "collected_at": time.time(),
    }


def system() -> dict:
    uname = platform.uname()
    release = _os_release()
    freq = psutil.cpu_freq()
    return {
        "hostname": uname.node,
        "os": release.get("PRETTY_NAME", uname.system + " " + uname.release),
        "kernel": uname.release,
        "arch": uname.machine,
        "cpu_model": _cpu_model(),
        "cpu_cores": psutil.cpu_count(logical=True) or 0,
        "cpu_freq": round(freq.current, 0) if freq else 0,
        "boot_time": psutil.boot_time(),
        "collected_at": time.time(),
    }


def storage() -> dict:
    volumes = []
    for partition in psutil.disk_partitions(all=False):
        try:
            usage = psutil.disk_usage(partition.mountpoint)
        except OSError as error:
            volumes.append({
                "device": partition.device,
                "mountpoint": partition.mountpoint,
                "filesystem": partition.fstype,
                "error": str(error),
            })
            continue
        volumes.append({
            "device": partition.device,
            "mountpoint": partition.mountpoint,
            "filesystem": partition.fstype,
            "total": usage.total,
            "used": usage.used,
            "free": usage.free,
            "percent": usage.percent,
        })
    return {"volumes": volumes, "collected_at": time.time()}


def _is_virtual_iface(name: str) -> bool:
    lowered = name.lower()
    if lowered == "lo":
        return True
    return any(lowered.startswith(prefix) for prefix in _VIRTUAL_IFACE_PREFIXES)


def _rate(current: int, previous: int | None, elapsed: float) -> float | None:
    if previous is None or elapsed <= 0:
        return None
    return max(0.0, (current - previous) / elapsed)


def _address_family_name(family: int) -> str | None:
    if family == socket.AF_INET:
        return "ipv4"
    if family == socket.AF_INET6:
        return "ipv6"
    link = getattr(psutil, "AF_LINK", None)
    packet = getattr(socket, "AF_PACKET", None)
    if family in {value for value in (link, packet) if value is not None}:
        return "mac"
    return None


def _prefix_length(netmask: str | None, family: int) -> int | None:
    if not netmask:
        return None
    try:
        if family == socket.AF_INET:
            packed = socket.inet_pton(socket.AF_INET, netmask)
            return bin(int.from_bytes(packed, "big")).count("1")
        if family == socket.AF_INET6:
            packed = socket.inet_pton(socket.AF_INET6, netmask)
            return bin(int.from_bytes(packed, "big")).count("1")
    except OSError:
        return None
    return None


def _interface_addresses(name: str, addresses: dict) -> tuple[list[dict], list[str], str | None]:
    structured: list[dict] = []
    legacy: list[str] = []
    mac: str | None = None

    for entry in addresses.get(name, []):
        kind = _address_family_name(entry.family)
        if kind is None or not entry.address:
            continue
        address = entry.address.split("%", 1)[0]
        if kind == "mac":
            mac = address
            continue
        item = {
            "family": kind,
            "address": address,
            "netmask": entry.netmask,
            "prefix": _prefix_length(entry.netmask, entry.family),
            "broadcast": entry.broadcast if getattr(entry, "broadcast", None) else None,
        }
        structured.append(item)
        legacy.append(address)
    return structured, legacy, mac


def _hex_ip(value: str) -> str | None:
    try:
        raw = int(value, 16)
    except ValueError:
        return None
    return socket.inet_ntoa(struct.pack("<L", raw))


def _default_gateway() -> dict | None:
    route = Path("/proc/net/route")
    if not route.exists():
        return None
    try:
        lines = route.read_text("utf-8").splitlines()[1:]
    except OSError:
        return None
    for line in lines:
        parts = line.split()
        if len(parts) < 8:
            continue
        iface, destination, gateway, flags = parts[0], parts[1], parts[2], parts[3]
        try:
            flag_value = int(flags, 16)
        except ValueError:
            continue
        if destination != "00000000" or not (flag_value & 0x2):
            continue
        address = _hex_ip(gateway)
        if not address or address == "0.0.0.0":
            continue
        return {"interface": iface, "gateway": address, "family": "ipv4"}
    return None


def _dns_servers() -> dict:
    resolv = Path("/etc/resolv.conf")
    nameservers: list[str] = []
    search: list[str] = []
    if resolv.exists():
        try:
            for line in resolv.read_text("utf-8").splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                if stripped.startswith("nameserver "):
                    server = stripped.split(None, 1)[1].strip()
                    if server and server not in nameservers:
                        nameservers.append(server)
                elif stripped.startswith("search ") or stripped.startswith("domain "):
                    for item in stripped.split()[1:]:
                        if item and item not in search:
                            search.append(item)
        except OSError:
            pass
    return {"nameservers": nameservers, "search": search}


def _connection_summary() -> dict:
    summary = {
        "total": 0,
        "tcp": 0,
        "udp": 0,
        "listening": 0,
        "established": 0,
        "time_wait": 0,
        "close_wait": 0,
        "other": 0,
        "by_state": {},
        "available": True,
        "error": None,
    }
    try:
        connections = psutil.net_connections(kind="inet")
    except (psutil.AccessDenied, PermissionError) as error:
        summary["available"] = False
        summary["error"] = f"Нет доступа к таблице соединений: {error}"
        return summary
    except Exception as error:
        summary["available"] = False
        summary["error"] = str(error)
        return summary

    for connection in connections:
        summary["total"] += 1
        if connection.type == socket.SOCK_STREAM:
            summary["tcp"] += 1
        elif connection.type == socket.SOCK_DGRAM:
            summary["udp"] += 1

        status = connection.status or "NONE"
        summary["by_state"][status] = summary["by_state"].get(status, 0) + 1
        if status == "LISTEN":
            summary["listening"] += 1
        elif status == "ESTABLISHED":
            summary["established"] += 1
        elif status == "TIME_WAIT":
            summary["time_wait"] += 1
        elif status == "CLOSE_WAIT":
            summary["close_wait"] += 1
        elif status not in {"NONE"}:
            summary["other"] += 1
    return summary


def _process_name(pid: int | None) -> str | None:
    if not pid:
        return None
    try:
        return psutil.Process(pid).name()
    except (psutil.Error, ValueError):
        return None


def connections(
    limit: int = 200,
    state: str | None = None,
    protocol: str | None = None,
    process: str | None = None,
    destination: str | None = None,
) -> dict:
    """Active inet connections from the host. Process names may be unavailable without privileges."""
    limit = max(1, min(int(limit), 500))
    rows: list[dict] = []
    truncated = False
    error = None
    available = True

    try:
        raw = psutil.net_connections(kind="inet")
    except (psutil.AccessDenied, PermissionError) as exc:
        return {
            "available": False,
            "error": f"Нет доступа к таблице соединений: {exc}",
            "connections": [],
            "truncated": False,
            "collected_at": time.time(),
        }
    except Exception as exc:
        return {
            "available": False,
            "error": str(exc),
            "connections": [],
            "truncated": False,
            "collected_at": time.time(),
        }

    proto_filter = (protocol or "").strip().lower() or None
    state_filter = (state or "").strip().upper() or None
    process_filter = (process or "").strip().lower() or None
    destination_filter = (destination or "").strip().lower() or None

    for connection in raw:
        proto = "tcp" if connection.type == socket.SOCK_STREAM else "udp" if connection.type == socket.SOCK_DGRAM else "other"
        status = connection.status or "NONE"
        if proto_filter and proto != proto_filter:
            continue
        if state_filter and status != state_filter:
            continue

        local = connection.laddr
        remote = connection.raddr
        process_name = _process_name(connection.pid)
        destination_address = getattr(remote, "ip", None) if remote else None
        destination_port = getattr(remote, "port", None) if remote else None

        if process_filter:
            haystack = f"{process_name or ''} {connection.pid or ''}".lower()
            if process_filter not in haystack:
                continue
        if destination_filter:
            dest_hay = f"{destination_address or ''}:{destination_port or ''}".lower()
            if destination_filter not in dest_hay:
                continue

        rows.append({
            "protocol": proto,
            "state": status,
            "source_address": getattr(local, "ip", None),
            "source_port": getattr(local, "port", None),
            "destination_address": destination_address,
            "destination_port": destination_port,
            "pid": connection.pid,
            "process": process_name,
            "container": None,
            "domain": None,
            "domain_confidence": "none",
        })
        if len(rows) >= limit:
            truncated = True
            break

    return {
        "available": available,
        "error": error,
        "connections": rows,
        "truncated": truncated,
        "limit": limit,
        "filters": {
            "protocol": proto_filter,
            "state": state_filter,
            "process": process_filter,
            "destination": destination_filter,
        },
        "collected_at": time.time(),
    }


def network() -> dict:
    """Live interface counters, rates, addresses, DNS/gateway and connection summary from this host."""
    global _network_previous

    now_mono = time.monotonic()
    collected_at = time.time()
    counters = psutil.net_io_counters(pernic=True) or {}
    addresses = psutil.net_if_addrs()
    interface_stats = psutil.net_if_stats()
    interfaces: list[dict] = []
    current: dict[str, tuple[int, int, int, int, float]] = {}

    totals = {
        "received_bytes": 0,
        "sent_bytes": 0,
        "received_packets": 0,
        "sent_packets": 0,
        "receive_rate": 0.0,
        "send_rate": 0.0,
        "receive_packets_rate": 0.0,
        "send_packets_rate": 0.0,
        "rates_ready": False,
    }
    primary_rx = primary_tx = primary_rx_pps = primary_tx_pps = 0.0
    primary_ready = False

    for name, counter in counters.items():
        if name == "lo":
            continue

        previous = _network_previous.get(name)
        elapsed = (now_mono - previous[4]) if previous else 0.0
        receive_rate = _rate(counter.bytes_recv, previous[0] if previous else None, elapsed)
        send_rate = _rate(counter.bytes_sent, previous[1] if previous else None, elapsed)
        receive_packets_rate = _rate(counter.packets_recv, previous[2] if previous else None, elapsed)
        send_packets_rate = _rate(counter.packets_sent, previous[3] if previous else None, elapsed)
        current[name] = (
            counter.bytes_recv,
            counter.bytes_sent,
            counter.packets_recv,
            counter.packets_sent,
            now_mono,
        )

        stats = interface_stats.get(name)
        structured, legacy_addresses, mac = _interface_addresses(name, addresses)
        is_up = bool(stats and stats.isup)
        virtual = _is_virtual_iface(name)

        interfaces.append({
            "name": name,
            "is_up": is_up,
            "virtual": virtual,
            "mtu": stats.mtu if stats else None,
            "speed_mbps": stats.speed if stats else 0,
            "duplex": str(getattr(stats, "duplex", None)) if stats else None,
            "mac": mac,
            "addresses": legacy_addresses,
            "address_details": structured,
            "ipv4": [item["address"] for item in structured if item["family"] == "ipv4"],
            "ipv6": [item["address"] for item in structured if item["family"] == "ipv6"],
            "received_bytes": counter.bytes_recv,
            "sent_bytes": counter.bytes_sent,
            "received_packets": counter.packets_recv,
            "sent_packets": counter.packets_sent,
            "errors_in": counter.errin,
            "errors_out": counter.errout,
            "drops_in": counter.dropin,
            "drops_out": counter.dropout,
            "receive_rate": receive_rate,
            "send_rate": send_rate,
            "receive_bits_rate": None if receive_rate is None else receive_rate * 8,
            "send_bits_rate": None if send_rate is None else send_rate * 8,
            "receive_packets_rate": receive_packets_rate,
            "send_packets_rate": send_packets_rate,
            "sample_seconds": round(elapsed, 3) if previous and elapsed else None,
        })

        totals["received_bytes"] += counter.bytes_recv
        totals["sent_bytes"] += counter.bytes_sent
        totals["received_packets"] += counter.packets_recv
        totals["sent_packets"] += counter.packets_sent

        if receive_rate is not None and send_rate is not None:
            totals["rates_ready"] = True
            totals["receive_rate"] += receive_rate
            totals["send_rate"] += send_rate
            totals["receive_packets_rate"] += receive_packets_rate or 0.0
            totals["send_packets_rate"] += send_packets_rate or 0.0
            if is_up and not virtual:
                primary_ready = True
                primary_rx += receive_rate
                primary_tx += send_rate
                primary_rx_pps += receive_packets_rate or 0.0
                primary_tx_pps += send_packets_rate or 0.0

    _network_previous = current

    if not totals["rates_ready"]:
        totals["receive_rate"] = None
        totals["send_rate"] = None
        totals["receive_packets_rate"] = None
        totals["send_packets_rate"] = None

    primary = {
        "receive_rate": primary_rx if primary_ready else None,
        "send_rate": primary_tx if primary_ready else None,
        "receive_bits_rate": primary_rx * 8 if primary_ready else None,
        "send_bits_rate": primary_tx * 8 if primary_ready else None,
        "receive_packets_rate": primary_rx_pps if primary_ready else None,
        "send_packets_rate": primary_tx_pps if primary_ready else None,
        "rates_ready": primary_ready,
    }

    gateway = _default_gateway()
    dns = _dns_servers()
    hostname = platform.node()
    try:
        host_ip = socket.gethostbyname(hostname)
    except OSError:
        host_ip = None

    return {
        "interfaces": interfaces,
        "totals": {
            **totals,
            "receive_bits_rate": None if totals["receive_rate"] is None else totals["receive_rate"] * 8,
            "send_bits_rate": None if totals["send_rate"] is None else totals["send_rate"] * 8,
        },
        "primary": primary,
        "gateway": gateway,
        "dns": dns,
        "hostname": hostname,
        "host_ip": host_ip,
        "connections": _connection_summary(),
        "tailscale": _tailscale_status(),
        "collected_at": collected_at,
        "stale": False,
    }


def services() -> dict:
    executable = shutil.which("systemctl")
    if not executable:
        return {"available": False, "error": "systemctl не найден", "services": [], "collected_at": time.time()}

    result = []
    for service_id, unit, _ in SERVICE_CATALOG:
        try:
            completed = subprocess.run(
                [
                    executable,
                    "show",
                    "--property=LoadState",
                    "--property=ActiveState",
                    "--property=SubState",
                    "--property=ActiveEnterTimestampMonotonic",
                    "--value",
                    unit,
                ],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
        except subprocess.TimeoutExpired:
            result.append({"id": service_id, "unit": unit, "state": "unknown", "error": "Превышено время ожидания"})
            continue

        values = completed.stdout.splitlines()
        if completed.returncode != 0 or len(values) < 4:
            result.append({
                "id": service_id,
                "unit": unit,
                "state": "unknown",
                "error": completed.stderr.strip() or "Не удалось получить состояние службы",
            })
            continue

        load_state, active_state, sub_state, active_since = values[:4]
        uptime = None
        if active_state == "active" and active_since.isdigit() and int(active_since) > 0:
            uptime = max(0, int(time.monotonic() - int(active_since) / 1_000_000))
        result.append({
            "id": service_id,
            "unit": unit,
            "installed": load_state == "loaded",
            "state": active_state if load_state == "loaded" else "not-found",
            "sub_state": sub_state,
            "uptime": uptime,
        })
    return {"available": True, "services": result, "collected_at": time.time()}


def applications() -> dict:
    service_data = services()
    service_index = {service["id"]: service for service in service_data["services"]}
    applications_list = []
    for app_id, unit_id, executables in SERVICE_CATALOG:
        service = service_index.get(app_id, {})
        binary = next((name for name in executables if shutil.which(name)), None)
        installed = bool(binary or service.get("installed"))
        applications_list.append({
            "id": app_id,
            "installed": installed,
            "active": service.get("state") == "active",
            "unit": unit_id,
            "binary": binary,
        })
    return {"available": service_data["available"], "applications": applications_list, "collected_at": time.time()}


def _tailscale_status() -> dict:
    executable = shutil.which("tailscale")
    if not executable:
        return {"available": False, "error": "Tailscale не установлен", "self": None, "peers": []}
    try:
        completed = subprocess.run(
            [executable, "status", "--json"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"available": False, "error": "Tailscale не ответил вовремя", "self": None, "peers": []}
    if completed.returncode != 0:
        message = completed.stderr.strip() or "Не удалось получить состояние Tailscale"
        return {"available": False, "error": message, "self": None, "peers": []}
    try:
        data = json.loads(completed.stdout)
    except json.JSONDecodeError:
        return {"available": False, "error": "Tailscale вернул некорректный ответ", "self": None, "peers": []}

    def device(peer: dict, online: bool | None = None) -> dict:
        return {
            "name": peer.get("HostName") or peer.get("DNSName", "").rstrip(".") or "Без имени",
            "ips": peer.get("TailscaleIPs", []),
            "online": peer.get("Online", online),
            "os": peer.get("OS"),
            "relay": peer.get("Relay") or None,
            "direct": peer.get("CurAddr") not in (None, "", "offline") if "CurAddr" in peer else None,
            "last_seen": peer.get("LastSeen") or None,
        }

    self_peer = data.get("Self")
    peer_data = data.get("Peer")
    peers = [device(peer) for peer in peer_data.values()] if isinstance(peer_data, dict) else []
    return {
        "available": True,
        "backend_state": data.get("BackendState"),
        "self": device(self_peer) if isinstance(self_peer, dict) else None,
        "peers": peers,
    }


def _cpu_model() -> str:
    try:
        with open("/proc/cpuinfo", "r", encoding="utf-8", errors="ignore") as handle:
            for line in handle:
                if line.lower().startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except Exception:
        pass
    return platform.processor() or "unknown"
