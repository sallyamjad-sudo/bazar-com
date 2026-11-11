
const SERVICES = ["frontend", "catalog", "order"];
const REFRESH_INTERVAL = 10000;

const refreshButton = document.getElementById("refresh-button");
const overallDot = document.getElementById("overall-dot");
const overallStatus = document.getElementById("overall-status");

let refreshing = false;

function updateServiceCard(name, result) {
    const badge = document.getElementById(`${name}-badge`);
    const latency = document.getElementById(`${name}-latency`);

    const online = result.status === "online";

    badge.textContent = online ? "● Online" : "● Offline";
    badge.className = `service-badge ${online ? "online" : "offline"}`;

    latency.textContent = (
        online && Number.isFinite(result.latency_ms)
    )
        ? `${Math.round(result.latency_ms)} ms`
        : "--";
}

function updateOverview(services) {
    const onlineServices = services.filter(
        service => service.status === "online"
    );

    const healthyCount = onlineServices.length;

    document.getElementById("healthy-count").textContent =
        `${healthyCount}/3`;

    document.getElementById("healthy-caption").textContent =
        healthyCount === 3
            ? "All services operational"
            : `${3 - healthyCount} service(s) unavailable`;

    const latencies = onlineServices
        .map(service => service.latency_ms)
        .filter(value => Number.isFinite(value));

    const average = latencies.length > 0
        ? latencies.reduce((sum, value) => sum + value, 0) / latencies.length
        : null;

    document.getElementById("average-latency").textContent =
        average !== null ? `${Math.round(average)} ms` : "--";

    overallDot.className = `status-dot ${
        healthyCount === 3 ? "online" : "offline"
    }`;

    overallStatus.textContent =
        healthyCount === 3
            ? "All Systems Operational"
            : healthyCount === 0
                ? "Services Unavailable"
                : "Partial Service Outage";
}

async function refreshStatus() {
    if (refreshing) return;

    refreshing = true;
    refreshButton.disabled = true;
    refreshButton.textContent = "Checking...";

    try {
        const response = await fetch("/api/system-health", {
            cache: "no-store"
        });

        if (!response.ok) {
            throw new Error("Health endpoint unavailable");
        }

        const data = await response.json();

        const services = SERVICES.map(name => {
            const service = data.services?.[name] || {};

            return {
                name,
                status: service.status === "online"
                    ? "online"
                    : "offline",
                latency_ms: service.latency_ms
            };
        });

        services.forEach(service => {
            updateServiceCard(service.name, service);
        });

        updateOverview(services);

    } catch (error) {
        const offlineServices = SERVICES.map(name => ({
            name,
            status: "offline",
            latency_ms: null
        }));

        offlineServices.forEach(service => {
            updateServiceCard(service.name, service);
        });

        updateOverview(offlineServices);
        overallStatus.textContent = "Monitoring Unavailable";
    } finally {
        document.getElementById("last-updated").textContent =
            new Date().toLocaleTimeString();

        refreshButton.disabled = false;
        refreshButton.textContent = "↻ Refresh Status";
        refreshing = false;
    }
}

refreshButton.addEventListener("click", refreshStatus);

refreshStatus();
setInterval(refreshStatus, REFRESH_INTERVAL);
