const socket = io();
const activeDevice = document.getElementById("active-device");
const connectionStatus = document.getElementById("connection-status");
const statusDot = document.getElementById("device-status-dot");
const statusText = document.getElementById("device-status-text");

function showStatus(online, message) {
  statusDot.classList.toggle("online", online);
  statusDot.classList.toggle("offline", !online);
  statusText.textContent = message;
  const row = document.querySelector(`[data-device-id="${activeDevice.value}"] .device-state`);
  if (row) {
    row.classList.toggle("online", online);
    row.classList.toggle("offline", !online);
    row.lastChild.textContent = online ? "Online" : "Offline";
  }
}

function requestReadings() {
  if (activeDevice && activeDevice.value) {
    socket.emit("request_sensor_data", { device_id: activeDevice.value });
  }
}

function renderReading(data) {
  if (String(data.device_id) !== activeDevice.value) return;
  document.getElementById("temperature-value").innerHTML = `${Number(data.temperature).toFixed(1)}<small> °C</small>`;
  document.getElementById("humidity-value").innerHTML = `${Number(data.humidity).toFixed(1)}<small> %</small>`;
  document.getElementById("light-value").innerHTML = `${Number(data.light).toFixed(1)}<small> %</small>`;
  document.getElementById("smoke-value").innerHTML = `${Number(data.smoke).toFixed(2)}<small> relative</small>`;
  document.getElementById("last-updated").textContent = new Date(data.timestamp).toLocaleTimeString();
  showStatus(Boolean(data.online), data.online ? "Device online" : "No recent telemetry");
  document.getElementById("data-message").textContent = data.source === "simulator"
    ? "Displaying explicitly generated simulator data for testing; these are not physical sensor measurements."
    : "Displaying the latest physical-device reading received and stored by SenseTrack.";
}

function addAlert(alert) {
  if (String(alert.device_id) !== activeDevice.value) return;
  const empty = document.getElementById("empty-alerts");
  if (empty) empty.remove();
  const item = document.createElement("article");
  item.className = "alert-item";
  const symbol = document.createElement("span");
  symbol.className = "alert-symbol";
  symbol.textContent = "!";
  const detail = document.createElement("div");
  const title = document.createElement("strong");
  title.textContent = `${alert.device_name} · ${alert.metric}`;
  const description = document.createElement("p");
  description.textContent = `${alert.value} reached a threshold of ${alert.threshold}`;
  const time = document.createElement("time");
  time.textContent = new Date(alert.timestamp).toLocaleString();
  detail.append(title, description, time);
  item.append(symbol, detail);
  document.getElementById("alert-list").prepend(item);
  const badge = document.getElementById("alert-count");
  badge.textContent = String(Number(badge.textContent) + 1);
}

socket.on("connect", () => {
  connectionStatus.classList.add("connected");
  connectionStatus.innerHTML = "<i></i> Connected";
  requestReadings();
});

socket.on("disconnect", () => {
  connectionStatus.classList.remove("connected");
  connectionStatus.innerHTML = "<i></i> Disconnected";
  if (activeDevice && activeDevice.value) showStatus(false, "Connection lost");
});

socket.on("sensor_data", renderReading);
socket.on("sensor_alert", addAlert);
socket.on("sensor_status", (data) => showStatus(Boolean(data.online), data.message));

if (activeDevice) activeDevice.addEventListener("change", requestReadings);
if (activeDevice && activeDevice.value) {
  window.setInterval(requestReadings, 15000);
}

document.getElementById("current-time").textContent = new Date().toLocaleDateString(undefined, {
  weekday: "short", year: "numeric", month: "short", day: "numeric",
});

document.getElementById("add-device-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const response = await fetch("/add_device", { method: "POST", body: new FormData(form) });
  const result = await response.json();
  if (result.success) {
    window.location.reload();
  } else {
    window.alert(result.message || "Device could not be added.");
  }
});

document.getElementById("device-list").addEventListener("click", async (event) => {
  const button = event.target.closest("[data-remove-device]");
  if (!button || !window.confirm("Remove this device and its stored readings?")) return;
  const form = new FormData();
  form.set("device_id", button.dataset.removeDevice);
  const response = await fetch("/remove_device", { method: "POST", body: form });
  const result = await response.json();
  if (result.success) {
    window.location.reload();
  } else {
    window.alert(result.message || "Device could not be removed.");
  }
});

async function setBuzzer(action) {
  const message = document.getElementById("action-message");
  try {
    const response = await fetch(`/${action}_buzzer`, { method: "POST" });
    const result = await response.json();
    message.textContent = result.status || result.message;
    if (!response.ok) message.setAttribute("role", "alert");
  } catch (error) {
    message.textContent = "Could not contact the server.";
    message.setAttribute("role", "alert");
  }
}

document.getElementById("buzzer-on").addEventListener("click", () => setBuzzer("activate"));
document.getElementById("buzzer-off").addEventListener("click", () => setBuzzer("deactivate"));
