import csv
import io
import math
import os
import secrets
from datetime import datetime, timedelta, timezone

import requests
from flask import (
    Flask,
    Response,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_socketio import SocketIO, emit, join_room
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.security import check_password_hash, generate_password_hash


app = Flask(__name__, instance_relative_config=True)
app.config["SECRET_KEY"] = os.environ.get("SENSETRACK_SECRET_KEY") or secrets.token_hex(32)
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get(
    "SENSETRACK_DATABASE_URI", "sqlite:///sensetrack.db"
)
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SENSETRACK_DEVICE_TOKEN"] = os.environ.get("SENSETRACK_DEVICE_TOKEN")
app.config["SENSETRACK_ONLINE_TIMEOUT"] = int(
    os.environ.get("SENSETRACK_ONLINE_TIMEOUT", "60")
)

db = SQLAlchemy(app)
socketio = SocketIO(app)


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password = db.Column(db.String(255), nullable=False)
    theme = db.Column(db.String(20), default="dark")


class Device(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_email = db.Column(db.String(120), db.ForeignKey("user.email"), nullable=False)
    device_name = db.Column(db.String(80), nullable=False)
    device_type = db.Column(db.String(80), nullable=False)
    light_level = db.Column(db.Float)
    humidity_level = db.Column(db.Float)
    temperature = db.Column(db.Float)
    smoke_level = db.Column(db.Float)
    readings = db.relationship(
        "SensorReading", backref="device", cascade="all, delete-orphan"
    )
    alerts = db.relationship(
        "SensorAlert", backref="device", cascade="all, delete-orphan"
    )


class SensorReading(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    device_id = db.Column(db.Integer, db.ForeignKey("device.id"), nullable=False, index=True)
    temperature = db.Column(db.Float, nullable=False)
    humidity = db.Column(db.Float, nullable=False)
    light = db.Column(db.Float, nullable=False)
    smoke = db.Column(db.Float, nullable=False)
    source = db.Column(db.String(16), nullable=False, default="device")
    recorded_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)


class SensorAlert(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    device_id = db.Column(db.Integer, db.ForeignKey("device.id"), nullable=False, index=True)
    metric = db.Column(db.String(32), nullable=False)
    value = db.Column(db.Float, nullable=False)
    threshold = db.Column(db.Float, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)


with app.app_context():
    db.create_all()


SENSOR_LIMITS = {
    "temperature": (-50, 100),
    "humidity": (0, 100),
    "light": (0, 100),
    "smoke": (0, 10000),
}
DEVICE_THRESHOLDS = {
    "temperature": "temperature",
    "humidity": "humidity_level",
    "light": "light_level",
    "smoke": "smoke_level",
}


def logged_in_user():
    username = session.get("username")
    return User.query.filter_by(username=username).first() if username else None


def owned_device(device_id, user):
    if user is None:
        return None
    return Device.query.filter_by(id=device_id, user_email=user.email).first()


def json_error(message, status=400):
    return jsonify({"success": False, "message": message}), status


def is_online(reading):
    if reading is None:
        return False
    age = utcnow() - reading.recorded_at
    return age <= timedelta(seconds=app.config["SENSETRACK_ONLINE_TIMEOUT"])


def device_payload(device):
    latest = (
        SensorReading.query.filter_by(device_id=device.id)
        .order_by(SensorReading.recorded_at.desc(), SensorReading.id.desc())
        .first()
    )
    return {
        "id": device.id,
        "name": device.device_name,
        "type": device.device_type,
        "online": is_online(latest),
        "last_seen": latest.recorded_at.isoformat() + "Z" if latest else None,
        "latest": reading_payload(latest) if latest else None,
        "thresholds": {
            "temperature": device.temperature,
            "humidity": device.humidity_level,
            "light": device.light_level,
            "smoke": device.smoke_level,
        },
    }


def reading_payload(reading):
    return {
        "temperature": reading.temperature,
        "humidity": reading.humidity,
        "light": reading.light,
        "smoke": reading.smoke,
        "source": reading.source,
        "timestamp": reading.recorded_at.isoformat() + "Z",
    }


def validate_threshold(name, value):
    if value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name.title()} threshold must be a number.")
    if not math.isfinite(number):
        raise ValueError(f"{name.title()} threshold must be finite.")
    low, high = SENSOR_LIMITS[name]
    if not low <= number <= high:
        raise ValueError(f"{name.title()} threshold must be between {low} and {high}.")
    return int(number) if number.is_integer() else number


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        login_id = request.form.get("login_id", "").strip()
        password = request.form.get("password", "")
        user = (
            User.query.filter_by(email=login_id.lower()).first()
            if "@" in login_id
            else User.query.filter_by(username=login_id).first()
        )
        if user and check_password_hash(user.password, password):
            session.clear()
            session["username"] = user.username
            flash("Welcome back.")
            return redirect(url_for("dashboard"))
        flash("Login unsuccessful. Check your username/email and password.")
    return render_template("login.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not 3 <= len(username) <= 40 or not all(
            character.isalnum() or character in "._-" for character in username
        ):
            flash("Username must be 3–40 characters using letters, numbers, dot, _ or -.")
        elif len(email) > 120 or "@" not in email:
            flash("Enter a valid email address.")
        elif len(password) < 8:
            flash("Password must contain at least 8 characters.")
        elif password != confirm_password:
            flash("The passwords do not match.")
        elif User.query.filter_by(username=username).first():
            flash("Username already exists. Choose another one.")
        elif User.query.filter_by(email=email).first():
            flash("Email already exists. Choose another one.")
        else:
            try:
                db.session.add(
                    User(
                        username=username,
                        email=email,
                        password=generate_password_hash(password),
                    )
                )
                db.session.commit()
            except SQLAlchemyError:
                db.session.rollback()
                app.logger.exception("Unable to create account")
                flash("Account could not be created. Please try again.")
            else:
                flash("Account created. You can now log in.")
                return redirect(url_for("login"))
    return render_template("signup.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.")
    return redirect(url_for("index"))


@app.route("/about")
def about():
    return render_template("about.html")


@app.route("/contact", methods=["GET", "POST"])
def contact():
    if request.method == "POST":
        flash("Your message has been received.")
        return redirect(url_for("contact"))
    return render_template("contact.html")


@app.route("/support")
def support():
    return render_template("support.html")


@app.route("/dashboard")
def dashboard():
    user = logged_in_user()
    if user is None:
        flash("Please log in to access the dashboard.")
        return redirect(url_for("login"))
    devices = Device.query.filter_by(user_email=user.email).order_by(Device.id).all()
    alerts = (
        SensorAlert.query.join(Device)
        .filter(Device.user_email == user.email)
        .order_by(SensorAlert.created_at.desc())
        .limit(10)
        .all()
    )
    return render_template(
        "dashboard.html", user=user, devices=devices, device_payload=device_payload,
        alerts=alerts
    )


@app.route("/add_device", methods=["POST"])
def add_device():
    user = logged_in_user()
    if user is None:
        return json_error("Please log in first.", 401)
    name = request.form.get("device_name", "").strip()
    device_type = request.form.get("device_type", "").strip()
    if not 1 <= len(name) <= 80:
        return json_error("Device name must be between 1 and 80 characters.")
    if device_type not in {"sensor", "controller", "sensor-controller"}:
        return json_error("Choose a supported device type.")
    try:
        device = Device(user_email=user.email, device_name=name, device_type=device_type)
        db.session.add(device)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        app.logger.exception("Unable to add device")
        return json_error("Device could not be added.", 500)
    return jsonify({"success": True, "message": "Device added.", "device": device_payload(device)})


@app.route("/modify_device", methods=["POST"])
def modify_device():
    user = logged_in_user()
    if user is None:
        return json_error("Please log in first.", 401)
    try:
        device_id = int(request.form.get("device_id", ""))
    except ValueError:
        return json_error("Select a valid device.")
    device = owned_device(device_id, user)
    if device is None:
        return json_error("Device not found.", 404)

    fields = {
        "light_limit": ("light", "light_level"),
        "humidity_limit": ("humidity", "humidity_level"),
        "temperature_limit": ("temperature", "temperature"),
        "smoke_limit": ("smoke", "smoke_level"),
    }
    try:
        for form_name, (metric, model_field) in fields.items():
            if form_name in request.form:
                setattr(
                    device,
                    model_field,
                    validate_threshold(metric, request.form[form_name]),
                )
    except ValueError as error:
        return json_error(str(error))
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        app.logger.exception("Unable to save device thresholds")
        return json_error("Thresholds could not be saved.", 500)
    return jsonify({"success": True, "message": "Device configuration saved."})


@app.route("/remove_device", methods=["POST"])
def remove_device():
    user = logged_in_user()
    if user is None:
        return json_error("Please log in first.", 401)
    try:
        device_id = int(request.form.get("device_id", ""))
    except ValueError:
        return json_error("Select a valid device.")
    device = owned_device(device_id, user)
    if device is None:
        return json_error("Device not found.", 404)
    try:
        db.session.delete(device)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        app.logger.exception("Unable to remove device")
        return json_error("Device could not be removed.", 500)
    return jsonify({"success": True, "message": "Device removed."})


@app.route("/get_devices")
def get_devices():
    user = logged_in_user()
    if user is None:
        return json_error("Please log in first.", 401)
    devices = Device.query.filter_by(user_email=user.email).order_by(Device.id).all()
    return jsonify({"success": True, "devices": [device_payload(item) for item in devices]})


@app.route("/device/<int:device_id>")
def device_configuration(device_id):
    user = logged_in_user()
    if user is None:
        flash("Please log in to configure devices.")
        return redirect(url_for("login"))
    device = owned_device(device_id, user)
    if device is None:
        flash("Device not found.")
        return redirect(url_for("dashboard"))
    return render_template("device.html", device=device)


@app.route("/api/readings", methods=["POST"])
def ingest_reading():
    expected_token = app.config.get("SENSETRACK_DEVICE_TOKEN")
    if not expected_token:
        return json_error("Telemetry ingestion is disabled until a device token is configured.", 503)
    if request.headers.get("X-Device-Token") != expected_token:
        return json_error("Invalid device token.", 401)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return json_error("Send a JSON object with sensor values.")

    try:
        device_id = int(data.get("device_id"))
    except (TypeError, ValueError):
        return json_error("device_id must be a positive integer.")
    if device_id < 1:
        return json_error("device_id must be a positive integer.")

    values = {}
    for metric, bounds in SENSOR_LIMITS.items():
        try:
            value = float(data[metric])
        except (KeyError, TypeError, ValueError):
            return json_error(f"{metric} must be a number.")
        if not math.isfinite(value) or not bounds[0] <= value <= bounds[1]:
            return json_error(
                f"{metric} must be a finite value between {bounds[0]} and {bounds[1]}."
            )
        values[metric] = value
    source = data.get("source", "device")
    if source not in {"device", "simulator"}:
        return json_error("source must be device or simulator.")

    device = db.session.get(Device, device_id)
    if device is None:
        return json_error("Device not found.", 404)
    reading = SensorReading(device_id=device.id, source=source, **values)
    alerts = []
    for metric, model_field in DEVICE_THRESHOLDS.items():
        threshold = getattr(device, model_field)
        if threshold is not None and values[metric] >= threshold:
            alert = SensorAlert(
                device_id=device.id,
                metric=metric,
                value=values[metric],
                threshold=threshold,
            )
            db.session.add(alert)
            alerts.append(alert)
    db.session.add(reading)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        app.logger.exception("Unable to store sensor reading")
        return json_error("Reading could not be stored.", 500)

    payload = reading_payload(reading)
    payload.update({"device_id": device.id, "device_name": device.device_name, "online": True})
    room = f"user_{device.user_email}"
    socketio.emit("sensor_data", payload, to=room)
    for alert in alerts:
        alert_payload = {
            "device_id": device.id,
            "device_name": device.device_name,
            "metric": alert.metric,
            "value": alert.value,
            "threshold": alert.threshold,
            "timestamp": alert.created_at.isoformat() + "Z",
        }
        socketio.emit("sensor_alert", alert_payload, to=room)
    return jsonify({"success": True, "reading": payload, "alerts": len(alerts)}), 201


@app.route("/api/devices/<int:device_id>/readings")
def device_readings(device_id):
    user = logged_in_user()
    if user is None:
        return json_error("Please log in first.", 401)
    device = owned_device(device_id, user)
    if device is None:
        return json_error("Device not found.", 404)
    try:
        limit = min(max(int(request.args.get("limit", 100)), 1), 1000)
    except ValueError:
        return json_error("limit must be an integer between 1 and 1000.")
    readings = (
        SensorReading.query.filter_by(device_id=device.id)
        .order_by(SensorReading.recorded_at.desc(), SensorReading.id.desc())
        .limit(limit)
        .all()
    )
    return jsonify({"success": True, "readings": [reading_payload(r) for r in readings]})


@app.route("/api/readings.csv")
def export_readings():
    user = logged_in_user()
    if user is None:
        return json_error("Please log in first.", 401)
    query = SensorReading.query.join(Device).filter(Device.user_email == user.email)
    device_id = request.args.get("device_id")
    if device_id:
        try:
            parsed_id = int(device_id)
        except ValueError:
            return json_error("device_id must be an integer.")
        if owned_device(parsed_id, user) is None:
            return json_error("Device not found.", 404)
        query = query.filter(SensorReading.device_id == parsed_id)
    readings = query.order_by(SensorReading.recorded_at.desc()).limit(10000).all()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["timestamp_utc", "device_id", "device_name", "source", "temperature_c", "humidity_percent", "light_percent", "smoke_level_relative"])
    for reading in reversed(readings):
        writer.writerow(
            [
                reading.recorded_at.isoformat() + "Z",
                reading.device_id,
                reading.device.device_name,
                reading.source,
                reading.temperature,
                reading.humidity,
                reading.light,
                reading.smoke,
            ]
        )
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=sensetrack-readings.csv"},
    )


@app.route("/get_thresholds")
def get_thresholds():
    user = logged_in_user()
    if user is None:
        return json_error("Please log in first.", 401)
    try:
        device_id = int(request.args.get("device_id", ""))
    except ValueError:
        return json_error("device_id must be an integer.")
    device = owned_device(device_id, user)
    if device is None:
        return json_error("Device not found.", 404)
    return jsonify(device_payload(device)["thresholds"])


@app.route("/activate_buzzer", methods=["POST"])
def activate_buzzer():
    return control_buzzer("activate")


@app.route("/deactivate_buzzer", methods=["POST"])
def deactivate_buzzer():
    return control_buzzer("deactivate")


def control_buzzer(action):
    user = logged_in_user()
    if user is None:
        return json_error("Please log in first.", 401)
    device_url = os.environ.get("SENSETRACK_ESP32_URL")
    if not device_url:
        return json_error("ESP32 control is not configured.", 503)
    url = device_url.rstrip("/") + ("/buzzer" if action == "activate" else "/buzzer/deactivate")
    try:
        response = requests.post(url, timeout=3)
        response.raise_for_status()
    except requests.RequestException:
        app.logger.exception("ESP32 buzzer request failed")
        return json_error("Could not reach the ESP32 buzzer endpoint.", 502)
    return jsonify({"success": True, "status": f"Buzzer {action}d."})


@socketio.on("connect")
def handle_connect(auth=None):
    user = logged_in_user()
    if user:
        join_room(f"user_{user.email}")


@socketio.on("request_sensor_data")
def handle_sensor_request(data=None):
    user = logged_in_user()
    if user is None:
        emit("sensor_status", {"online": False, "message": "Please log in to view sensor data."})
        return
    device_id = data.get("device_id") if isinstance(data, dict) else None
    query = SensorReading.query.join(Device).filter(Device.user_email == user.email)
    if device_id is not None:
        try:
            parsed_id = int(device_id)
        except (TypeError, ValueError):
            emit("sensor_status", {"online": False, "message": "Invalid device selection."})
            return
        if owned_device(parsed_id, user) is None:
            emit("sensor_status", {"online": False, "message": "Device not found."})
            return
        query = query.filter(SensorReading.device_id == parsed_id)
    reading = query.order_by(SensorReading.recorded_at.desc(), SensorReading.id.desc()).first()
    if reading is None:
        emit("sensor_status", {"online": False, "message": "No readings received yet."})
        return
    payload = reading_payload(reading)
    payload.update(
        {
            "device_id": reading.device_id,
            "device_name": reading.device.device_name,
            "online": is_online(reading),
        }
    )
    emit("sensor_data", payload)
    emit(
        "sensor_status",
        {
            "online": payload["online"],
            "message": "Device online" if payload["online"] else "No recent telemetry",
        },
    )


@app.route("/settings", methods=["GET", "POST"])
def settings():
    user = logged_in_user()
    if user is None:
        flash("Please log in to access settings.")
        return redirect(url_for("login"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        theme = request.form.get("theme", "dark")
        if not 3 <= len(username) <= 40 or not all(
            character.isalnum() or character in "._-" for character in username
        ):
            flash("Choose a valid username (3–40 letters, numbers, dot, _ or -).")
        elif not email or len(email) > 120 or "@" not in email:
            flash("Enter a valid email address.")
        elif theme not in {"light", "dark"}:
            flash("Choose a supported theme.")
        elif password and len(password) < 8:
            flash("New password must contain at least 8 characters.")
        elif User.query.filter(User.username == username, User.id != user.id).first():
            flash("Username already exists.")
        elif User.query.filter(User.email == email, User.id != user.id).first():
            flash("Email already exists.")
        else:
            previous_email = user.email
            user.username = username
            user.email = email
            if email != previous_email:
                Device.query.filter_by(user_email=previous_email).update(
                    {"user_email": email}, synchronize_session=False
                )
            user.theme = theme
            if password:
                user.password = generate_password_hash(password)
            try:
                db.session.commit()
            except SQLAlchemyError:
                db.session.rollback()
                app.logger.exception("Unable to update account settings")
                flash("Settings could not be saved. Please try again.")
                return render_template("settings.html", user=user)
            session["username"] = username
            flash("Settings updated.")
            return redirect(url_for("settings"))
    return render_template("settings.html", user=user)


@app.route("/update_theme", methods=["POST"])
def update_theme():
    user = logged_in_user()
    if user is None:
        return json_error("Please log in first.", 401)
    data = request.get_json(silent=True) or {}
    theme = data.get("theme")
    if theme not in {"light", "dark"}:
        return json_error("Theme must be light or dark.")
    user.theme = theme
    db.session.commit()
    return jsonify({"success": True})


if __name__ == "__main__":
    socketio.run(
        app,
        host=os.environ.get("SENSETRACK_HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG") == "1",
    )
