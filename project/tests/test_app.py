import os
import unittest

os.environ["SENSETRACK_DATABASE_URI"] = "sqlite://"
os.environ["SENSETRACK_DEVICE_TOKEN"] = "test-device-token"

from werkzeug.security import generate_password_hash

from app import Device, SensorAlert, SensorReading, User, app, db, socketio


class SenseTrackTestCase(unittest.TestCase):
    def setUp(self):
        self.app_context = app.app_context()
        self.app_context.push()
        app.config.update(
            TESTING=True,
            SECRET_KEY="test-session-key",
            SENSETRACK_DEVICE_TOKEN="test-device-token",
            SENSETRACK_ONLINE_TIMEOUT=60,
        )
        db.drop_all()
        db.create_all()
        user = User(
            username="operator",
            email="operator@example.test",
            password=generate_password_hash("test-password-123"),
        )
        db.session.add(user)
        db.session.flush()
        device = Device(
            user_email=user.email,
            device_name="Boiler room",
            device_type="sensor",
            temperature=30,
            humidity_level=80,
            light_level=70,
            smoke_level=10,
        )
        db.session.add(device)
        db.session.commit()
        self.user_id = user.id
        self.device_id = device.id
        db.session.remove()
        self.client = app.test_client()
        self.client.post(
            "/login",
            data={"login_id": "operator", "password": "test-password-123"},
            follow_redirects=True,
        )

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.session.remove()
        db.engine.dispose()
        self.app_context.pop()

    def test_telemetry_is_stored_alerted_streamed_and_exportable(self):
        socket_client = socketio.test_client(app, flask_test_client=self.client)
        payload = {
            "device_id": self.device_id,
            "temperature": 32.5,
            "humidity": 55,
            "light": 40,
            "smoke": 1.2,
        }
        response = self.client.post(
            "/api/readings",
            json=payload,
            headers={"X-Device-Token": "test-device-token"},
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["alerts"], 1)

        received = socket_client.get_received()
        streamed = [event for event in received if event["name"] == "sensor_data"]
        alerts = [event for event in received if event["name"] == "sensor_alert"]
        self.assertEqual(len(streamed), 1)
        self.assertEqual(streamed[0]["args"][0]["temperature"], 32.5)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["args"][0]["metric"], "temperature")

        history = self.client.get(
            f"/api/devices/{self.device_id}/readings?limit=10"
        ).get_json()["readings"]
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["source"], "device")
        self.assertEqual(
            SensorReading.query.filter_by(device_id=self.device_id).count(), 1
        )
        self.assertEqual(SensorAlert.query.filter_by(device_id=self.device_id).count(), 1)

        devices = self.client.get("/get_devices").get_json()["devices"]
        self.assertTrue(devices[0]["online"])
        export = self.client.get(f"/api/readings.csv?device_id={self.device_id}")
        self.assertEqual(export.status_code, 200)
        self.assertIn("text/csv", export.content_type)
        self.assertIn("32.5", export.get_data(as_text=True))
        socket_client.disconnect()

    def test_telemetry_rejects_bad_token_and_out_of_range_values(self):
        payload = {
            "device_id": self.device_id,
            "temperature": 22,
            "humidity": 45,
            "light": 50,
            "smoke": 1,
        }
        denied = self.client.post("/api/readings", json=payload)
        invalid = dict(payload, humidity=101)
        rejected = self.client.post(
            "/api/readings",
            json=invalid,
            headers={"X-Device-Token": "test-device-token"},
        )
        self.assertEqual(denied.status_code, 401)
        self.assertEqual(rejected.status_code, 400)
        self.assertEqual(SensorReading.query.count(), 0)

    def test_device_thresholds_are_validated_and_user_scoped(self):
        invalid = self.client.post(
            "/modify_device",
            data={"device_id": self.device_id, "temperature_limit": "101"},
        )
        self.assertEqual(invalid.status_code, 400)

        other = User(
            username="another",
            email="another@example.test",
            password=generate_password_hash("another-password"),
        )
        db.session.add(other)
        db.session.commit()
        other_device = Device(
            user_email=other.email,
            device_name="Private sensor",
            device_type="sensor",
        )
        db.session.add(other_device)
        db.session.commit()
        response = self.client.get(f"/api/devices/{other_device.id}/readings")
        self.assertEqual(response.status_code, 404)

    def test_simulator_reading_is_marked_as_synthetic(self):
        response = self.client.post(
            "/api/readings",
            json={
                "device_id": self.device_id,
                "source": "simulator",
                "temperature": 24.5,
                "humidity": 45,
                "light": 50,
                "smoke": 0.8,
            },
            headers={"X-Device-Token": "test-device-token"},
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["reading"]["source"], "simulator")


if __name__ == "__main__":
    unittest.main()
