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
    model = db.Column(db.String(80))
    ip_address = db.Column(db.String(64))
    forwarded_chain = db.Column(db.String(255))
    latitude = db.Column(db.String(32))
    longitude = db.Column(db.String(32))
    luogo = db.Column(db.String(150))
    contatto_ritrovatore = db.Column(db.String(120))
    note = db.Column(db.String(255))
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
            "ip_address": self.ip_address,
            "forwarded_chain": self.forwarded_chain,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "maps_url": maps_url,
            "luogo": self.luogo,
            "contatto_ritrovatore": self.contatto_ritrovatore,
            "note": self.note,
            "user_agent": self.user_agent,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
        }


def get_client_ips() -> tuple[str | None, str | None]:
    forwarded = request.headers.get("X-Forwarded-For", "").strip()
    if forwarded:
        first_ip = forwarded.split(",")[0].strip()
        return first_ip, forwarded
    return request.remote_addr, request.remote_addr


FORM_HTML = """<!doctype html>
<html lang="it">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Segnala Telefono Smarrito</title>
  <style>
    body { font-family: system-ui, -apple-system, sans-serif; max-width: 480px; margin: 24px auto; padding: 0 16px; color: #111; }
    h1 { font-size: 1.35rem; margin-bottom: 6px; }
    p { color: #444; font-size: 0.95rem; }
    label { display: block; font-weight: 600; margin-top: 14px; font-size: 0.9rem; }
    input, textarea, button { width: 100%; box-sizing: border-box; padding: 10px; margin-top: 5px; border-radius: 8px; border: 1px solid #ccc; font-size: 1rem; }
    button { background: #111; color: #fff; border: none; font-weight: 600; margin-top: 18px; cursor: pointer; }
    button.secondary { background: #eef2ff; color: #1e3a8a; border: 1px solid #c7d2fe; margin-top: 10px; }
    .status { font-size: 0.85rem; color: #065f46; margin-top: 6px; }
  </style>
</head>
<body>
  <h1>Hai trovato questo telefono?</h1>
  <p>Compila i dati per avvisare il proprietario e accordarvi sulla restituzione.</p>

  <form method="GET" action="/dispositivo" onsubmit="return prepareSubmit()">
    <label for="serial">Codice o seriale dispositivo</label>
    <input id="serial" name="serial" placeholder="Es. SN123456 (opzionale)">

    <label for="contatto">Tuo telefono o email per accordarci *</label>
    <input id="contatto" name="contatto" required placeholder="Es. 333 1234567 o nome@email.it">

    <label for="luogo">Dove ti trovi / luogo di ritrovamento</label>
    <input id="luogo" name="luogo" placeholder="Es. Piazza Centrale, Bar Roma">

    <label for="model">Modello telefono (opzionale)</label>
    <input id="model" name="model" placeholder="Es. Samsung Galaxy, iPhone, Pixel">

    <label for="note">Note per trovarci</label>
    <textarea id="note" name="note" rows="2" placeholder="Es. Disponibile fino alle 19:00"></textarea>

    <input type="hidden" id="lat" name="lat">
    <input type="hidden" id="lon" name="lon">
    <input type="hidden" id="submit_flag" name="invio" value="1">

    <button type="button" class="secondary" onclick="getLocation()">Allega posizione GPS attuale (facoltativo)</button>
    <div id="geo-status" class="status"></div>

    <button type="submit">Invia segnalazione</button>
  </form>

  <script>
    function getLocation() {
      const status = document.getElementById('geo-status');
      if (!navigator.geolocation) {
        status.textContent = 'Geolocalizzazione non supportata dal browser.';
        return;
      }
      status.textContent = 'Rilevamento posizione...';
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          document.getElementById('lat').value = pos.coords.latitude.toFixed(6);
          document.getElementById('lon').value = pos.coords.longitude.toFixed(6);
          status.textContent = 'Posizione GPS allegata (' + pos.coords.latitude.toFixed(5) + ', ' + pos.coords.longitude.toFixed(5) + ')';
        },
        () => {
          status.textContent = 'Posizione GPS non autorizzata (puoi comunque inviare il modulo).';
        },
        { enableHighAccuracy: true, timeout: 8000 }
      );
    }

    function prepareSubmit() {
      // Rimuove eventuali campi vuoti dall'URL così resta pulito
      const form = document.querySelector('form');
      Array.from(form.elements).forEach((el) => {
        if (el.name && el.value.trim() === '') {
          el.disabled = true;
        }
      });
      return true;
    }
  </script>
</body>
</html>"""


with app.app_context():
    db.create_all()


@app.route("/dispositivo", methods=["GET"])
def dispositivo():
    """
    Unico endpoint GET (senza path param):
    - Se aperto per visualizzare il form: mostra FORM_HTML.
    - Se inviato con dati: crea o sovrascrive il record e restituisce JSON con IP, posizione e dettagli.
    """
    try:
        is_submit = request.args.get("invio") == "1" or any(
            request.args.get(k) for k in ("serial", "contatto", "luogo", "model", "note", "lat", "lon")
        )
        if not is_submit:
            return render_template_string(FORM_HTML), 200

        serial = (request.args.get("serial") or "").strip()
        if not serial:
            serial = f"RITROVATO-{uuid.uuid4().hex[:8].upper()}"

        ip_address, forwarded_chain = get_client_ips()

        dati = {
            "model": (request.args.get("model") or "").strip() or None,
            "ip_address": ip_address,
            "forwarded_chain": forwarded_chain,
            "latitude": (request.args.get("lat") or "").strip() or None,
            "longitude": (request.args.get("lon") or "").strip() or None,
            "luogo": (request.args.get("luogo") or "").strip() or None,
            "contatto_ritrovatore": (request.args.get("contatto") or "").strip() or None,
            "note": (request.args.get("note") or "").strip() or None,
            "user_agent": request.headers.get("User-Agent"),
            "timestamp": datetime.utcnow(),
        }

        existing = Dispositivo.query.filter_by(serial=serial).first()
        if existing:
            for field, value in dati.items():
                if value is not None or field in ("ip_address", "forwarded_chain", "user_agent", "timestamp"):
                    setattr(existing, field, value)
            db.session.commit()
            return jsonify({
                "message": "Segnalazione aggiornata. Grazie!",
                "dispositivo": existing.to_dict(),
            }), 200

        nuovo = Dispositivo(serial=serial, **dati)
        db.session.add(nuovo)
        db.session.commit()

        return jsonify({
            "message": "Segnalazione registrata. Grazie!",
            "dispositivo": nuovo.to_dict(),
        }), 201

    except Exception as e:
        db.session.rollback()
        return jsonify({"error": "Errore interno", "detail": str(e)}), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)