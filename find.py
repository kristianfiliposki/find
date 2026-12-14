import os
import re
import subprocess
from datetime import datetime
from flask import Flask, jsonify
from flask_sqlalchemy import SQLAlchemy

app = Flask(__name__)

db_url = os.environ.get("DATABASE_URL", "sqlite:///dispositivi.db")
if db_url.startswith("postgres://"):
    db_url = db_url.replace("postgres://", "postgresql://", 1)

app.config["SQLALCHEMY_DATABASE_URI"] = db_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
db = SQLAlchemy(app)


class Dispositivo(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    serial = db.Column(db.String(100), nullable=False, unique=True)
    model = db.Column(db.String(50))
    manufacturer = db.Column(db.String(50))
    brand = db.Column(db.String(50))
    android_version = db.Column(db.String(20))
    sdk = db.Column(db.String(10))
    device_name = db.Column(db.String(50))
    build_id = db.Column(db.String(100))
    ip_address = db.Column(db.String(45))
    ipv6_address = db.Column(db.String(64))
    network_interface = db.Column(db.String(32))
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "serial": self.serial,
            "model": self.model,
            "manufacturer": self.manufacturer,
            "brand": self.brand,
            "android_version": self.android_version,
            "sdk": self.sdk,
            "device_name": self.device_name,
            "build_id": self.build_id,
            "ip_address": self.ip_address,
            "ipv6_address": self.ipv6_address,
            "network_interface": self.network_interface,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
        }


def run_adb(args: list[str]) -> str:
    try:
        result = subprocess.run(
            ["adb"] + args,
            capture_output=True,
            text=True,
            check=True,
            timeout=8,
        )
        return result.stdout.strip()
    except subprocess.CalledProcessError as e:
        raise RuntimeError(f"ADB error: {e.stderr.strip() or str(e)}") from e
    except FileNotFoundError:
        raise RuntimeError("adb non trovato nel PATH") from None


def get_serial() -> str:
    out = run_adb(["devices"])
    lines = [l.strip() for l in out.splitlines() if l.strip() and "List of" not in l]
    devices = [l.split()[0] for l in lines if "\tdevice" in l or l.endswith("device")]
    if not devices:
        raise RuntimeError("Nessun dispositivo autorizzato collegato")
    if len(devices) > 1:
        raise RuntimeError(f"Più dispositivi collegati: {devices}")
    return devices[0]


def get_prop(prop: str) -> str | None:
    try:
        val = run_adb(["shell", "getprop", prop])
        return val if val else None
    except RuntimeError:
        return None


def _list_interfaces() -> list[str]:
    """Restituisce le interfacce attive dando priorità a wlan0 e poi alle rmnet*."""
    candidates: list[str] = []
    try:
        out = run_adb(["shell", "ip", "-o", "link", "show", "up"])
        names: list[str] = []
        for line in out.splitlines():
            m = re.match(r"^\d+:\s+([^:@]+)", line.strip())
            if m:
                iface = m.group(1).strip()
                if iface != "lo" and iface not in names:
                    names.append(iface)

        if "wlan0" in names:
            candidates.append("wlan0")
        for iface in names:
            if iface.startswith("rmnet") and iface not in candidates:
                candidates.append(iface)
        for iface in names:
            if iface not in candidates:
                candidates.append(iface)
    except RuntimeError:
        pass
    return candidates


def get_ip_info() -> dict[str, str | None]:
    ipv4: str | None = None
    ipv6: str | None = None
    active_iface: str | None = None

    try:
        for iface in _list_interfaces():
            iface_v4: str | None = None
            iface_v6: str | None = None

            try:
                out4 = run_adb(["shell", "ip", "-f", "inet", "addr", "show", iface])
                m4 = re.search(r"inet\s+(\d+\.\d+\.\d+\.\d+)", out4)
                if m4:
                    iface_v4 = m4.group(1)
            except RuntimeError:
                pass

            try:
                out6 = run_adb(["shell", "ip", "-f", "inet6", "addr", "show", iface])
                for line in out6.splitlines():
                    if "scope global" in line:
                        m6 = re.search(r"inet6\s+([0-9a-fA-F:]+)", line)
                        if m6 and not m6.group(1).lower().startswith("fe80:"):
                            iface_v6 = m6.group(1)
                            break
            except RuntimeError:
                pass

            if iface_v4 or iface_v6:
                if not active_iface:
                    active_iface = iface
                if not ipv4 and iface_v4:
                    ipv4 = iface_v4
                if not ipv6 and iface_v6:
                    ipv6 = iface_v6
                if ipv4 and ipv6:
                    break

        if not ipv4:
            try:
                route4 = run_adb(["shell", "ip", "-4", "route", "get", "1.1.1.1"])
                m_src4 = re.search(r"\bsrc\s+(\d+\.\d+\.\d+\.\d+)", route4)
                if m_src4:
                    ipv4 = m_src4.group(1)
                m_dev4 = re.search(r"\bdev\s+(\S+)", route4)
                if m_dev4 and not active_iface:
                    active_iface = m_dev4.group(1)
            except RuntimeError:
                pass

        if not ipv6:
            try:
                route6 = run_adb(["shell", "ip", "-6", "route", "get", "2606:4700:4700::1111"])
                m_src6 = re.search(r"\bsrc\s+([0-9a-fA-F:]+)", route6)
                if m_src6 and not m_src6.group(1).lower().startswith("fe80:"):
                    ipv6 = m_src6.group(1)
                m_dev6 = re.search(r"\bdev\s+(\S+)", route6)
                if m_dev6 and not active_iface:
                    active_iface = m_dev6.group(1)
            except RuntimeError:
                pass

    except RuntimeError:
        pass

    return {
        "ip_address": ipv4,
        "ipv6_address": ipv6,
        "network_interface": active_iface,
    }


with app.app_context():
    db.create_all()


@app.route("/dispositivo", methods=["GET"])
def dispositivo():
    """
    Unico endpoint (GET).
    - Se il dispositivo non esiste -> lo crea e lo restituisce (201)
    - Se esiste già -> lo sovrascrive e lo restituisce (200)
    """
    try:
        serial = get_serial()
        ip_info = get_ip_info()
        props = {
            "model": get_prop("ro.product.model"),
            "manufacturer": get_prop("ro.product.manufacturer"),
            "brand": get_prop("ro.product.brand"),
            "android_version": get_prop("ro.build.version.release"),
            "sdk": get_prop("ro.build.version.sdk"),
            "device_name": get_prop("ro.product.device"),
            "build_id": get_prop("ro.build.display.id"),
            "ip_address": ip_info["ip_address"],
            "ipv6_address": ip_info["ipv6_address"],
            "network_interface": ip_info["network_interface"],
            "timestamp": datetime.utcnow(),
        }

        existing = Dispositivo.query.filter_by(serial=serial).first()
        if existing:
            for field, value in props.items():
                setattr(existing, field, value)
            db.session.commit()
            return jsonify({
                "message": "Dispositivo aggiornato",
                "dispositivo": existing.to_dict(),
            }), 200

        nuovo = Dispositivo(serial=serial, **props)
        db.session.add(nuovo)
        db.session.commit()

        return jsonify({
            "message": "Dispositivo registrato",
            "dispositivo": nuovo.to_dict(),
        }), 201

    except RuntimeError as e:
        return jsonify({"error": str(e)}), 503
    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "Errore interno", "detail": str(e)}), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)