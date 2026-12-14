const thresholdForm = document.getElementById("threshold-form");
const formMessage = document.getElementById("form-message");
const historyBody = document.getElementById("history-body");
const deviceId = thresholdForm.elements.device_id.value;

thresholdForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  formMessage.textContent = "";
  try {
    const response = await fetch("/modify_device", {
      method: "POST",
      body: new FormData(thresholdForm),
    });
    const result = await response.json();
    formMessage.textContent = result.message;
    formMessage.style.color = response.ok ? "#42d6b0" : "#ff7b78";
  } catch (error) {
    formMessage.textContent = "Could not save configuration. Check your connection.";
    formMessage.style.color = "#ff7b78";
  }
});

function cell(value, unit) {
  const element = document.createElement("td");
  element.textContent = `${value}${unit}`;
  return element;
}

async function loadHistory() {
  try {
    const response = await fetch(`/api/devices/${deviceId}/readings?limit=100`);
    const result = await response.json();
    if (!response.ok) throw new Error(result.message || "History could not be loaded.");
    historyBody.replaceChildren();
    if (result.readings.length === 0) {
      const row = document.createElement("tr");
      const message = document.createElement("td");
      message.colSpan = 6;
      message.textContent = "No readings have been received for this device.";
      row.append(message);
      historyBody.append(row);
      return;
    }
    result.readings.forEach((reading) => {
      const row = document.createElement("tr");
      const timestamp = document.createElement("td");
      timestamp.textContent = new Date(reading.timestamp).toLocaleString();
      const source = document.createElement("td");
      source.textContent = reading.source === "simulator" ? "Simulator" : "Device";
      row.append(
        timestamp,
        source,
        cell(`${Number(reading.temperature).toFixed(1)}`, " °C"),
        cell(`${Number(reading.humidity).toFixed(1)}`, " %"),
        cell(`${Number(reading.light).toFixed(1)}`, " %"),
        cell(`${Number(reading.smoke).toFixed(2)}`, ""),
      );
      historyBody.append(row);
    });
  } catch (error) {
    historyBody.replaceChildren();
    const row = document.createElement("tr");
    const message = document.createElement("td");
    message.colSpan = 6;
    message.textContent = error.message || "History could not be loaded.";
    row.append(message);
    historyBody.append(row);
  }
}

loadHistory();
