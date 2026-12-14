# SenseTrack – Real-Time IoT Device Monitoring System

SenseTrack is a Flask application for monitoring IoT devices. It accepts temperature, humidity, light, and smoke/CO sensor telemetry, stores readings in SQLite, streams updates to the browser with Socket.IO, and lets signed-in users manage devices, thresholds, reading history, and alerts.

> **Important:** The dashboard never invents sensor values. The optional simulator intentionally sends clearly marked synthetic data for local software testing only. It is not a substitute for measurements from an ESP32 or other physical hardware.

## Objectives

- Make incoming device readings and connection status easy to understand.
- Keep device settings and reading history in a small local SQLite database.
- Demonstrate a simple Flask, HTTP, Socket.IO, and ESP32 data flow.
- Provide an opt-in simulator when hardware is not available.

## Features

- Account signup, sign-in, and session-based dashboard access.
- Device creation, removal, and per-device threshold configuration.
- Temperature, humidity, light, and relative smoke/CO sensor levels.
- Device online status based on the time of its most recent reading.
- Real-time browser updates through Flask-SocketIO.
- Stored sensor history and CSV export (latest 10,000 readings).
- Threshold alerts recorded in SQLite and sent live to the dashboard.
- Optional ESP32 buzzer control when an ESP32 URL is configured.
- Input bounds checking and a device-token check for telemetry submissions.

## Technology

- Python 3.10 or newer (tested locally with Python 3.12)
- Flask, Flask-SocketIO, Flask-SQLAlchemy, SQLAlchemy
- SQLite
- HTML, CSS, JavaScript
- ESP32 Arduino firmware in `project/esp/combined.ino`

## Architecture and data flow

```text
ESP32 firmware or explicitly enabled simulator
              │ HTTP POST /api/readings (device token)
              ▼
       Flask + SQLAlchemy ───── SQLite (devices, readings, alerts)
              │
              └──── Socket.IO ─── Browser dashboard
```

1. A user creates a device in the dashboard and sets its threshold values.
2. The physical device posts JSON readings to `/api/readings`, or the user starts the clearly labelled simulator.
3. Flask validates the device token, device ID, and value ranges, then saves the reading and any threshold alerts.
4. Flask emits the saved reading through Socket.IO to that device owner's dashboard.
5. The dashboard calculates online status from the last saved reading. A device is considered online for 60 seconds after its most recent reading by default.

The ESP32 firmware's MQ-7 output is currently a **relative sensor level**, not calibrated parts per million (ppm). Do not use it as a safety or certified gas measurement.

## Project structure

```text
.
├── .gitignore
├── README.md
└── project/
    ├── app.py                    # Flask routes, database models, and Socket.IO handlers
    ├── backup_app.py             # Original legacy snapshot; not used to start SenseTrack
    ├── debug_mode_setup.txt      # Legacy Unix-shell note; use the PowerShell steps below
    ├── requirements.txt
    ├── esp/combined.ino          # ESP32 sample firmware
    ├── instance/                 # Local SQLite database files (not committed)
    ├── misc/
    │   ├── sensor_simulator.py   # Opt-in synthetic telemetry sender used by this README
    │   ├── websocket_server.py   # Compatibility launcher for sensor_simulator.py
    │   └── dashboard_o.*         # Original dashboard drafts
    ├── static/
    │   ├── css/                  # Dashboard and page styles
    │   ├── images/               # Existing project image assets
    │   └── js/                   # Dashboard and device-history behavior
    ├── templates/                # Flask/Jinja pages
    └── tests/test_app.py         # Isolated backend/API tests
```

## Windows 11 installation

Open PowerShell in the cloned repository folder. The source and dependency file are inside `project`.

```powershell
cd .\project
py -3.12 --version
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

`py -3 --version` checks your Python 3 installation. The virtual environment keeps this app's packages separate from other Python projects. If PowerShell blocks activation, allow it only in the current terminal:

```powershell
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope Process
.\.venv\Scripts\Activate.ps1
```

## Configure and run

Set a private Flask session key and a device token in the same PowerShell window before starting the server. Use your own random values; do not commit them or share them publicly.

```powershell
$env:SENSETRACK_SECRET_KEY = [guid]::NewGuid().ToString("N") + [guid]::NewGuid().ToString("N")
$env:SENSETRACK_DEVICE_TOKEN = [guid]::NewGuid().ToString("N")
python .\app.py
```

The app listens on `http://127.0.0.1:5000`. It creates a new local database at `project/instance/sensetrack.db`; any existing upstream SQLite files are left untouched and ignored by Git. To accept traffic from an ESP32 on your private LAN, set `$env:SENSETRACK_HOST = "0.0.0.0"` before starting the server, then point the firmware at the computer's private LAN IP. Do not expose this development server directly to the public internet.

Open `http://127.0.0.1:5000`, create an account, sign in, and add a device. The device ID is shown next to its name in the dashboard.

### Run the optional simulator

Keep Flask running. In a **second** PowerShell window, activate the same environment and set the same token value that you set for Flask:

```powershell
cd .\project
.\.venv\Scripts\Activate.ps1
$env:SENSETRACK_DEVICE_TOKEN = "<the same token used by Flask>"
python .\misc\sensor_simulator.py --device-id 1
```

Replace `1` with the device ID shown in your dashboard. The simulator prints that it is producing synthetic data; the dashboard and history label simulator readings accordingly. Stop it with **Ctrl+C**. It is not started automatically.

## Configure an ESP32

1. Install the Arduino libraries used in the sketch (`DHT`, `ArduinoJson`, and the ESP32 core).
2. Edit the Wi-Fi placeholders and the `FLASK_SERVER` address in `project/esp/combined.ino`.
3. Set `DEVICE_ID` to the device ID you created in the SenseTrack dashboard.
4. Put the same `SENSETRACK_DEVICE_TOKEN` value into the sketch's `DEVICE_TOKEN` field.
5. Upload the firmware and verify that the Flask terminal receives accepted telemetry.

The device must reach the Flask computer over a trusted local network. The sample uses plain HTTP, so the device token is not encrypted in transit; do not use it over an untrusted network.

## Using the dashboard

- **Sensor readings:** the four cards show the latest stored measurement for the selected device. Values remain blank until that device submits telemetry.
- **Connection status:** a device is online if its latest reading is newer than the configured timeout (60 seconds by default); otherwise it is offline.
- **Device management:** add or remove devices on the dashboard.
- **Device configuration:** select **Configure** beside a device to set limits, inspect the latest 100 readings, and export CSV.
- **Alerts:** an alert is recorded when an incoming value is equal to or above a configured limit. Alerts appear on the dashboard and are stored in the database.
- **Buzzer controls:** these require `SENSETRACK_ESP32_URL` to point to the ESP32 host, for example `http://192.168.1.25`. The hardware must expose `/buzzer` and `/buzzer/deactivate`.

## Database details

SenseTrack retains the upstream SQLite approach. SQLAlchemy creates `user`, `device`, `sensor_reading`, and `sensor_alert` tables in `project/instance/sensetrack.db` at first run. The database is local application data and must not be committed. Existing `users.db` and `iot_dashboard.db` files from the original checkout remain on disk but are excluded from Git.

To use a different local database file, set `SENSETRACK_DATABASE_URI`, for example:

```powershell
$env:SENSETRACK_DATABASE_URI = "sqlite:///sensetrack-local.db"
```

## API and Socket.IO

### HTTP API

| Route | Method | Access | Purpose |
|---|---|---|---|
| `/api/readings` | POST | `X-Device-Token` header | Validate and store device telemetry; returns `201` |
| `/api/devices/<device_id>/readings?limit=100` | GET | Signed-in user, own device | Return recent readings as JSON |
| `/api/readings.csv?device_id=<id>` | GET | Signed-in user, own device | Download CSV (maximum 10,000 rows) |
| `/get_devices` | GET | Signed-in user | Return device status, thresholds, and latest reading |
| `/add_device` | POST | Signed-in user | Create a device |
| `/modify_device` | POST | Signed-in user, own device | Save sensor thresholds |
| `/remove_device` | POST | Signed-in user, own device | Remove a device and its readings |

Example telemetry body:

```json
{
  "device_id": 1,
  "temperature": 23.8,
  "humidity": 48.5,
  "light": 62,
  "smoke": 1.24
}
```

Send the JSON body with the `X-Device-Token` header. The optional `"source": "simulator"` property is reserved for the included simulator; hardware submissions default to `"device"`. Valid ranges are temperature -50 to 100 °C, humidity 0–100%, light 0–100%, and smoke/CO relative level 0–10,000.

### Socket.IO events

- Browser → server: `request_sensor_data` with `{"device_id": 1}`.
- Server → browser: `sensor_data` for the latest stored reading, and `sensor_status` for current status.
- Server → browser: `sensor_alert` when an incoming reading crosses a configured limit.

## Tests

From `project` with the virtual environment active:

```powershell
python -m unittest discover -s tests -v
```

Tests use an in-memory SQLite database and synthetic test values; they do not contact ESP32 hardware or alter the local application database.

## Screenshots

![SenseTrack dashboard running locally with explicitly labelled simulator telemetry](docs/screenshots/dashboard.png)

Captured from the running local Flask application. The displayed values are synthetic simulator data, not physical sensor measurements. No screenshot was present in the upstream repository.

## Limitations

- No physical ESP32 was available during this implementation; hardware integration is documented but not claimed as tested.
- The simulator creates synthetic measurements for development and must not be presented as real sensor output.
- The included firmware's MQ-7 value is not calibrated to ppm and is not suitable for safety decisions.
- This is a local development project: it does not yet include CSRF protection, production-grade account recovery, HTTPS, or a production deployment configuration.
- The ESP32 device token is sent over plain HTTP in the included local-network example.
- Threshold alerts are recorded on every reading that meets a threshold; alert deduplication and acknowledgement are not implemented.

## Original Project Attribution

SenseTrack is a customized and enhanced version of [arnav0418/flask-iot-dashboard](https://github.com/arnav0418/flask-iot-dashboard). The original project provided the Flask dashboard, device-management foundations, Socket.IO usage, and ESP32 example firmware. Its original authorship and notices should remain credited; this repository does not claim that the original project was independently created by the SenseTrack maintainer.

The upstream repository and the cloned source tree contain no `LICENSE` file (the upstream `LICENSE` URL returns 404). Therefore, no MIT license text is reproduced or newly asserted here. Confirm the original project's licensing and redistribution rights with its author before publishing or redistributing the source.

**Maintainer:** Ankit Tiwari

