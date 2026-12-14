import os
import uuid
from datetime import datetime
from flask import Flask, jsonify, render_template_string, request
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
    model = db.Column(db.String(120))
    platform = db.Column(db.String(80))
    language = db.Column(db.String(40))
    ip_address = db.Column(db.String(64))
    forwarded_chain = db.Column(db.String(255))
    latitude = db.Column(db.String(32))
    longitude = db.Column(db.String(32))
    accuracy_m = db.Column(db.String(32))
    user_agent = db.Column(db.String(255))
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        maps_url = None
        if self.latitude and self.longitude:
            maps_url = f"https://www.google.com/maps?q={self.latitude},{self.longitude}"
        return {
            "id": self.id,
            "serial": self.serial,
            "model": self.model,
            "platform": self.platform,
            "language": self.language,
            "ip_address": self.ip_address,
            "forwarded_chain": self.forwarded_chain,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "accuracy_m": self.accuracy_m,
            "maps_url": maps_url,
            "user_agent": self.user_agent,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
        }


def get_client_ips() -> tuple[str | None, str | None]:
    forwarded = request.headers.get("X-Forwarded-For", "").strip()
    if forwarded:
        first_ip = forwarded.split(",")[0].strip()
        return first_ip, forwarded
    return request.remote_addr, request.remote_addr


AUTO_COLLECT_HTML = """<!doctype html>
<html lang="it">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Raccolta dati in corso...</title>
  <style>
    body { font-family: system-ui, -apple-system, sans-serif; max-width: 440px; margin: 48px auto; padding: 0 16px; color: #111; }
    h1 { font-size: 1.25rem; margin-bottom: 8px; }
    p { color: #475569; font-size: 0.95rem; line-height: 1.45; }
  </style>
</head>
<body>
  <h1>Rilevamento dati dispositivo...</h1>
  <p id="stato">Raccolta automatica delle informazioni disponibili e invio in corso.</p>

  <script>
    (async function () {
      const ua = navigator.userAgent || '';
      const lang = navigator.language || (navigator.languages && navigator.languages[0]) || '';
      let platform = navigator.platform || '';
      let model = 'Dispositivo web';

      if (navigator.userAgentData && navigator.userAgentData.getHighEntropyValues) {
        try {
          const hi = await navigator.userAgentData.getHighEntropyValues(['model', 'platform', 'platformVersion']);
          if (hi.platform) platform = hi.platform + (hi.platformVersion ? ' ' + hi.platformVersion : '');
          if (hi.model) model = hi.model;
        } catch (e) {}
      }

      if (model === 'Dispositivo web') {
        if (/iPhone/i.test(ua)) model = 'iPhone';
        else if (/iPad/i.test(ua)) model = 'iPad';
        else if (/Android/i.test(ua)) {
          const m = ua.match(/Android[^;)]*;\s*([^;)]+)\s+Build/i);
          model = m ? m[1].trim() : 'Android';
        }
      }

      let lat = '';
      let lon = '';
      let acc = '';

      if (navigator.geolocation) {
        await new Promise((resolve) => {
          navigator.geolocation.getCurrentPosition(
            (pos) => {
              lat = pos.coords.latitude.toFixed(6);
              lon = pos.coords.longitude.toFixed(6);
              acc = pos.coords.accuracy ? Math.round(pos.coords.accuracy).toString() : '';
              resolve();
            },
            () => resolve(),
            { enableHighAccuracy: true, timeout: 4500, maximumAge: 0 }
          );
        });
      }

      const params = new URLSearchParams({ auto: '1' });
      if (model) params.set('model', model);
      if (platform) params.set('platform', platform);
      if (lang) params.set('lang', lang);
      if (lat) params.set('lat', lat);
      if (lon) params.set('lon', lon);
      if (acc) params.set('acc', acc);

      // Ricarica lo stesso endpoint GET /dispositivo con i dati raccolti
      window.location.replace('/dispositivo?' + params.toString());
    })();
  </script>
</body>
</html>"""


with app.app_context():
    db.create_all()


@app.route("/dispositivo", methods=["GET"])
def dispositivo():
    """
    Unico endpoint GET:
    - Prima apertura (senza 'auto=1'): esegue lo script di rilevamento automatico e invia i dati.
    - Chiamata automatica ('auto=1'): salva o sovrascrive nel DB IP, modello/UA, lingua, coordinate GPS e restituisce JSON.
    """
    try:
        if request.args.get("auto") != "1":
            return render_template_string(AUTO_COLLECT_HTML), 200

        ip_address, forwarded_chain = get_client_ips()
        model = (request.args.get("model") or "").strip() or None
        platform = (request.args.get("platform") or "").strip() or None
        lang = (request.args.get("lang") or "").strip() or None
        lat = (request.args.get("lat") or "").strip() or None
        lon = (request.args.get("lon") or "").strip() or None
        acc = (request.args.get("acc") or "").strip() or None
        ua = request.headers.get("User-Agent")

        # Chiave univoca basata sull'IP rilevato (o ID casuale se IP assente) per sovrascrivere lo stesso dispositivo/rete
        serial = f"IP-{ip_address}" if ip_address else f"DISP-{uuid.uuid4().hex[:8].upper()}"

        dati = {
            "model": model,
            "platform": platform,
            "language": lang,
            "ip_address": ip_address,
            "forwarded_chain": forwarded_chain,
            "latitude": lat,
            "longitude": lon,
            "accuracy_m": acc,
            "user_agent": ua,
            "timestamp": datetime.utcnow(),
        }

        existing = Dispositivo.query.filter_by(serial=serial).first()
        if existing:
            for field, value in dati.items():
                setattr(existing, field, value)
            db.session.commit()
            return jsonify({
                "message": "Segnalazione aggiornata automaticamente",
                "dispositivo": existing.to_dict(),
            }), 200

        nuovo = Dispositivo(serial=serial, **dati)
        db.session.add(nuovo)
        db.session.commit()

        return jsonify({
            "message": "Segnalazione registrata automaticamente",
            "dispositivo": nuovo.to_dict(),
        }), 201

    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "Errore interno", "detail": str(e)}), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)