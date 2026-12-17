const SERVICES = [
    "frontend",
    "catalog",
    "catalog-replica",
    "order",
    "order-replica"
];

const REPLICAS = [
    "catalog-replica",
    "order-replica"
];

const REFRESH_INTERVAL = 10000;

const refreshButton = document.getElementById("refresh-button");
const overallDot = document.getElementById("overall-dot");
const overallStatus = document.getElementById("overall-status");

let refreshing = false;


function setText(id, value) {
    const element = document.getElementById(id);

    if (element) {
        element.textContent = value;
    }
}


async function fetchJSON(url) {
    const response = await fetch(url, {
        cache: "no-store"
    });

    if (!response.ok) {
        throw new Error("Request failed");
    }

    return response.json();
}


function updateServiceCard(name, result) {
    const badge = document.getElementById(`${name}-badge`);
    const latency = document.getElementById(`${name}-latency`);

    const status = result?.status || "unknown";
    const online = status === "online";

    if (online) {
        badge.textContent = "● Online";
        badge.className = "service-badge online";
    } else if (status === "offline") {
        badge.textContent = "● Offline";
        badge.className = "service-badge offline";
    } else {
        badge.textContent = "Unknown";
        badge.className = "service-badge checking";
    }

    latency.textContent = (
        online && Number.isFinite(result.latency_ms)
    )
        ? `${Math.round(result.latency_ms)} ms`
        : "--";

    const sync = document.getElementById(`${name}-sync`);

    if (sync) {

        if (status === "offline") {
            sync.textContent = "Offline";
            sync.className = "error-text";

        } else if (online && result.replication_ready === true) {
            sync.textContent = "Synchronized";
            sync.className = "success-text";

        } else if (online && result.replication_ready === false) {
            sync.textContent = "Not Ready";
            sync.className = "warning-text";

        } else {
            sync.textContent = "Unknown";
            sync.className = "warning-text";
        }
    }
}


function updateOverview(services, available) {

    if (!available) {
        setText("healthy-count", "--");
        setText("healthy-caption", "Monitoring unavailable");
        setText("average-latency", "--");

        overallDot.className = "status-dot";
        overallStatus.textContent = "Monitoring Unavailable";

        return;
    }

    const onlineServices = services.filter(
        service => service.status === "online"
    );

    const healthyCount = onlineServices.length;

    const replicasReady = REPLICAS.every(name => {
        const service = services.find(item => item.name === name);

        return (
            service?.status === "online" &&
            service.replication_ready === true
        );
    });

    const allReady = (
        healthyCount === SERVICES.length &&
        replicasReady
    );

    setText(
        "healthy-count",
        `${healthyCount}/${SERVICES.length}`
    );

    if (allReady) {
        setText("healthy-caption", "All services operational");
    } else if (healthyCount === SERVICES.length) {
        setText("healthy-caption", "Replica synchronization pending");
    } else {
        setText(
            "healthy-caption",
            `${SERVICES.length - healthyCount} service(s) unavailable`
        );
    }

    const latencies = onlineServices
        .map(service => service.latency_ms)
        .filter(value => Number.isFinite(value));

    const average = latencies.length
        ? latencies.reduce((sum, value) => sum + value, 0)
            / latencies.length
        : null;

    setText(
        "average-latency",
        average !== null ? `${Math.round(average)} ms` : "--"
    );

    if (allReady) {
        overallDot.className = "status-dot online";
        overallStatus.textContent = "All Systems Operational";

    } else if (healthyCount === SERVICES.length) {
        overallDot.className = "status-dot";
        overallStatus.textContent = "Synchronization Pending";

    } else {
        overallDot.className = "status-dot offline";
        overallStatus.textContent = "Service Degraded";
    }
}


function updateCache(stats) {

    const badge = document.getElementById("cache-status");
    const progress = document.getElementById("cache-progress-fill");

    const fields = {
        "hits": "hits",
        "misses": "misses",
        "invalidations": "invalidations",
        "entries": "entries",
        "bypasses": "bypasses",
        "blocked-books": "blocked_books"
    };

    for (const [id, key] of Object.entries(fields)) {
        setText(`cache-${id}`, stats?.[key] ?? "--");
    }

    if (!stats) {
        badge.textContent = "Unavailable";
        badge.className = "service-badge offline";

        setText("cache-hit-rate", "--");
        progress.style.width = "0%";

        return;
    }

    const rate = Number.isFinite(stats.hit_rate)
        ? Math.min(100, Math.max(0, stats.hit_rate))
        : 0;

    setText("cache-hit-rate", `${rate.toFixed(1)}%`);

    progress.style.width = `${rate}%`;

    if (!stats.enabled) {
        badge.textContent = "Disabled";
        badge.className = "service-badge checking";

    } else if (stats.ready) {
        badge.textContent = "● Active";
        badge.className = "service-badge online";

    } else {
        badge.textContent = "Initializing";
        badge.className = "service-badge checking";
    }
}


function updateRouting(data) {

    for (const name of ["catalog", "order"]) {

        const stats = data?.[name];

        const primaryBar = document.getElementById(
            `routing-${name}-primary-bar`
        );

        const replicaBar = document.getElementById(
            `routing-${name}-replica-bar`
        );

        if (!stats) {
            setText(`routing-${name}-primary`, "--");
            setText(`routing-${name}-replica`, "--");
            setText(`routing-${name}-total`, "--");

            primaryBar.style.width = "0%";
            replicaBar.style.width = "0%";

            continue;
        }

        const primary = Number(stats.primary) || 0;
        const replica = Number(stats.replica) || 0;
        const total = primary + replica;

        setText(`routing-${name}-total`, total);

        setText(
            `routing-${name}-primary`,
            total ? `${primary} (${(primary / total * 100).toFixed(1)}%)`
                  : "0"
        );

        setText(
            `routing-${name}-replica`,
            total ? `${replica} (${(replica / total * 100).toFixed(1)}%)`
                  : "0"
        );

        primaryBar.style.width = total
            ? `${primary / total * 100}%`
            : "0%";

        replicaBar.style.width = total
            ? `${replica / total * 100}%`
            : "0%";
    }
}


async function refreshStatus() {

    if (refreshing) return;

    refreshing = true;
    refreshButton.disabled = true;
    refreshButton.textContent = "Checking...";

    try {

        const [health, cache, routing] = await Promise.allSettled([
            fetchJSON("/api/system-health"),
            fetchJSON("/api/cache/stats"),
            fetchJSON("/api/routing/stats")
        ]);

        const healthAvailable = health.status === "fulfilled";

        const services = SERVICES.map(name => ({
            name,
            ...(healthAvailable
                ? health.value.services?.[name]
                : { status: "unknown" })
        }));

        services.forEach(service => {
            updateServiceCard(service.name, service);
        });

        updateOverview(services, healthAvailable);

        updateCache(
            cache.status === "fulfilled"
                ? cache.value
                : null
        );

        updateRouting(
            routing.status === "fulfilled"
                ? routing.value
                : null
        );

    } finally {

        setText(
            "last-updated",
            new Date().toLocaleTimeString()
        );

        refreshButton.disabled = false;
        refreshButton.textContent = "↻ Refresh Status";

        refreshing = false;
    }
}


refreshButton.addEventListener("click", refreshStatus);

refreshStatus();

setInterval(refreshStatus, REFRESH_INTERVAL);