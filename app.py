import os
import sqlite3
import uuid
from datetime import datetime
from werkzeug.utils import secure_filename
from flask import (
    Flask, render_template, request, redirect,
    url_for, flash, send_from_directory
)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "microcalc-dev-secret-2024")

# ── Config ────────────────────────────────────────────────────────────────────
BASE_DIR      = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
DB_PATH       = os.path.join(BASE_DIR, "microscope.db")
ALLOWED_EXT   = {"png", "jpg", "jpeg", "gif", "bmp", "tiff", "tif"}
MAX_MB        = 16
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = MAX_MB * 1024 * 1024

os.makedirs(UPLOAD_FOLDER, exist_ok=True)


# ── Database ──────────────────────────────────────────────────────────────────
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS calculations (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                filename      TEXT,
                image_size    REAL    NOT NULL,
                image_size_unit TEXT  NOT NULL,
                magnification REAL    NOT NULL,
                actual_size   REAL    NOT NULL,
                actual_size_unit TEXT NOT NULL,
                notes         TEXT,
                timestamp     TEXT    NOT NULL
            )
        """)
        conn.commit()


init_db()


# ── Helpers ───────────────────────────────────────────────────────────────────
def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXT


def compute_actual_size(image_size: float, unit: str, magnification: float):
    """
    Returns (value, unit_str) with smart unit selection.
    Input unit is 'mm' or 'cm'. Output is mm, µm, or scientific µm.
    """
    # Normalise to mm first
    size_mm = image_size if unit == "mm" else image_size * 10.0
    actual_mm = size_mm / magnification

    if actual_mm >= 1.0:
        return actual_mm, "mm"

    actual_um = actual_mm * 1000.0          # convert to µm
    if actual_um >= 0.001:
        return actual_um, "µm"

    # Extremely small → scientific notation µm
    formatted = f"{actual_um:.3e}"
    return formatted, "µm (sci)"


def format_value(value, unit: str) -> str:
    if unit == "µm (sci)":
        return str(value)          # already formatted string
    if unit == "mm":
        return f"{value:.4f}"
    return f"{value:.4f}"          # µm


# ── Routes ────────────────────────────────────────────────────────────────────
@app.route("/", methods=["GET", "POST"])
def index():
    result = None

    if request.method == "POST":
        # ── Validate inputs ───────────────────────────────────────────────
        raw_size  = request.form.get("image_size", "").strip()
        unit      = request.form.get("image_size_unit", "mm")
        raw_mag   = request.form.get("magnification", "").strip()
        notes     = request.form.get("notes", "").strip()
        file      = request.files.get("image")

        errors = []

        try:
            image_size = float(raw_size)
            if image_size <= 0:
                raise ValueError
        except ValueError:
            errors.append("Image size must be a positive number.")

        try:
            magnification = float(raw_mag)
            if magnification <= 0:
                raise ValueError
        except ValueError:
            errors.append("Magnification must be a positive number.")

        if unit not in ("mm", "cm"):
            errors.append("Unit must be mm or cm.")

        filename = None
        if file and file.filename:
            if not allowed_file(file.filename):
                errors.append("Unsupported file type. Allowed: PNG, JPG, GIF, BMP, TIFF.")
            else:
                safe      = secure_filename(file.filename)
                filename  = f"{uuid.uuid4().hex}_{safe}"

        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("index.html", result=None)

        # ── Save file ─────────────────────────────────────────────────────
        if filename:
            file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))

        # ── Calculate ─────────────────────────────────────────────────────
        actual_val, actual_unit = compute_actual_size(image_size, unit, magnification)
        display_val = format_value(actual_val, actual_unit)

        # ── Persist ───────────────────────────────────────────────────────
        ts = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
        stored_val = actual_val if actual_unit != "µm (sci)" else float(actual_val)

        with get_db() as conn:
            conn.execute(
                """INSERT INTO calculations
                   (filename, image_size, image_size_unit, magnification,
                    actual_size, actual_size_unit, notes, timestamp)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (filename, image_size, unit, magnification,
                 stored_val, actual_unit, notes or None, ts)
            )
            conn.commit()

        result = {
            "image_size":     image_size,
            "unit":           unit,
            "magnification":  magnification,
            "actual_size":    display_val,
            "actual_unit":    actual_unit,
            "notes":          notes,
            "filename":       filename,
        }

    return render_template("index.html", result=result)


@app.route("/history")
def history():
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM calculations ORDER BY id DESC"
        ).fetchall()
    return render_template("history.html", rows=rows)


@app.route("/delete/<int:record_id>", methods=["POST"])
def delete(record_id):
    with get_db() as conn:
        row = conn.execute(
            "SELECT filename FROM calculations WHERE id=?", (record_id,)
        ).fetchone()
        if row:
            if row["filename"]:
                fp = os.path.join(app.config["UPLOAD_FOLDER"], row["filename"])
                if os.path.exists(fp):
                    os.remove(fp)
            conn.execute("DELETE FROM calculations WHERE id=?", (record_id,))
            conn.commit()
    flash("Record deleted.", "success")
    return redirect(url_for("history"))


@app.route("/uploads/<filename>")
def uploaded_file(filename):
    return send_from_directory(app.config["UPLOAD_FOLDER"], filename)


if __name__ == "__main__":
    app.run(debug=True)
