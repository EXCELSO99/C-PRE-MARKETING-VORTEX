"""C-PRE Marketing Vortex - Etapa 2: cuentas y sesiones."""
import os
import re
import sqlite3
import time
from datetime import timedelta

from flask import Flask, g, jsonify, request, send_from_directory, session
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__, static_folder="static", static_url_path="/static")
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "cambia-esto-en-render"),
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=bool(os.environ.get("RENDER")),
    MAX_CONTENT_LENGTH=64 * 1024,
)

DB_PATH = os.environ.get("DB_PATH", "cpre.db")
TERMS_VERSION = "2026-12"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ---------- Base de datos ----------
def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_):
    conn = g.pop("db", None)
    if conn:
        conn.close()


def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS users(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                pw_hash TEXT NOT NULL,
                terms_version TEXT NOT NULL,
                created_at INTEGER NOT NULL)"""
        )


init_db()


# ---------- Utilidades ----------
_hits = {}


def too_many(key, max_hits=8, window=300):
    """Limite simple de intentos por IP (en memoria)."""
    now = time.time()
    hits = [t for t in _hits.get(key, []) if now - t < window]
    hits.append(now)
    _hits[key] = hits
    return len(hits) > max_hits


def client_ip():
    return request.headers.get("X-Forwarded-For", request.remote_addr or "").split(",")[0].strip()


def err(msg, code=400):
    return jsonify({"ok": False, "error": msg}), code


def public_user(row):
    return {"id": row["id"], "name": row["name"], "email": row["email"]}


def body():
    return request.get_json(silent=True) or {}


# ---------- Paginas ----------
@app.route("/")
def home():
    return send_from_directory(app.static_folder, "index.html")


@app.route("/api/health")
def health():
    return jsonify({"status": "healthy", "service": "C-PRE Marketing Vortex", "stage": 2}), 200


# ---------- Cuentas ----------
@app.post("/api/register")
def register():
    if not request.is_json:
        return err("Solicitud no válida.")
    if too_many("reg:" + client_ip()):
        return err("Demasiados intentos. Espera unos minutos.", 429)
    d = body()
    name = str(d.get("name", "")).strip()
    email = str(d.get("email", "")).strip().lower()
    password = str(d.get("password", ""))
    if not 2 <= len(name) <= 40:
        return err("El nombre debe tener entre 2 y 40 letras.")
    if not EMAIL_RE.match(email) or len(email) > 120:
        return err("Escribe un correo válido.")
    if not 8 <= len(password) <= 100:
        return err("La contraseña debe tener al menos 8 caracteres.")
    if d.get("accepted") is not True:
        return err("Debes aceptar los términos y la política de datos.")
    try:
        cur = db().execute(
            "INSERT INTO users(email,name,pw_hash,terms_version,created_at) VALUES(?,?,?,?,?)",
            (email, name, generate_password_hash(password), TERMS_VERSION, int(time.time())),
        )
        db().commit()
    except sqlite3.IntegrityError:
        return err("Ese correo ya tiene una cuenta. Inicia sesión.", 409)
    session.clear()
    session.permanent = True
    session["uid"] = cur.lastrowid
    return jsonify({"ok": True, "user": {"id": cur.lastrowid, "name": name, "email": email}}), 201


@app.post("/api/login")
def login():
    if not request.is_json:
        return err("Solicitud no válida.")
    if too_many("log:" + client_ip()):
        return err("Demasiados intentos. Espera unos minutos.", 429)
    d = body()
    email = str(d.get("email", "")).strip().lower()
    row = db().execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if not row or not check_password_hash(row["pw_hash"], str(d.get("password", ""))):
        return err("Correo o contraseña incorrectos.", 401)
    session.clear()
    session.permanent = True
    session["uid"] = row["id"]
    return jsonify({"ok": True, "user": public_user(row)})


@app.post("/api/logout")
def logout():
    session.clear()
    return jsonify({"ok": True})


@app.get("/api/me")
def me():
    uid = session.get("uid")
    row = db().execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone() if uid else None
    if not row:
        return jsonify({"ok": False, "user": None}), 401
    return jsonify({"ok": True, "user": public_user(row)})


@app.after_request
def headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)
