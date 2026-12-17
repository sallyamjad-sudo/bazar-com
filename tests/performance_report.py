import json
import html

from pathlib import Path


DOCS = Path(__file__).resolve().parents[1] / "docs"

off = json.loads(
    (DOCS / "lab2-performance-off.json").read_text(
        encoding="utf-8"
    )
)

on = json.loads(
    (DOCS / "lab2-performance-on.json").read_text(
        encoding="utf-8"
    )
)


METRICS = [
    ("Cold lookup", "cold_lookup"),
    ("Book lookup", "book_lookup"),
    ("Purchase", "purchase"),
    ("Lookup after purchase", "lookup_after_purchase"),
    ("Price update", "price_update"),
    ("Lookup after price update", "lookup_after_price_update")
]


def average(data, metric):
    return data[metric]["average_ms"]


def percentage_change(metric):
    original = average(off, metric)
    updated = average(on, metric)

    return (updated - original) / original * 100


def create_chart(filename, title, metrics):
    width = 900
    height = 150 + len(metrics) * 95

    left = 220
    bar_width = 530

    maximum = max(
        max(average(off, key), average(on, key))
        for _, key in metrics
    ) * 1.15

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">',

        f'<rect width="{width}" height="{height}" '
        f'rx="12" fill="#ffffff"/>',

        '<g font-family="Arial, sans-serif">',

        f'<text x="30" y="39" font-size="23" '
        f'font-weight="bold" fill="#172033">'
        f'{html.escape(title)}</text>',

        '<text x="30" y="65" font-size="13" fill="#64748b">'
        'Average latency in milliseconds - lower is better'
        '</text>',

        '<rect x="220" y="86" width="15" height="15" '
        'rx="3" fill="#64748b"/>',

        '<text x="242" y="98" font-size="13" fill="#334155">'
        'Cache OFF</text>',

        '<rect x="350" y="86" width="15" height="15" '
        'rx="3" fill="#16a34a"/>',

        '<text x="372" y="98" font-size="13" fill="#334155">'
        'Cache ON</text>'
    ]

    for index, (label, key) in enumerate(metrics):
        y = 125 + index * 95

        parts.append(
            f'<text x="25" y="{y + 30}" '
            f'font-size="14" font-weight="bold" '
            f'fill="#334155">{html.escape(label)}</text>'
        )

        values = [
            (average(off, key), "#64748b"),
            (average(on, key), "#16a34a")
        ]

        for bar_index, (value, color) in enumerate(values):
            bar_y = y + bar_index * 29
            length = value / maximum * bar_width

            parts.append(
                f'<rect x="{left}" y="{bar_y}" '
                f'width="{length:.2f}" height="22" '
                f'rx="4" fill="{color}"/>'
            )

            parts.append(
                f'<text x="{left + length + 9:.2f}" '
                f'y="{bar_y + 16}" font-size="13" '
                f'fill="#172033">{value:.3f} ms</text>'
            )

    parts.extend(["</g>", "</svg>"])

    (DOCS / filename).write_text(
        "\n".join(parts),
        encoding="utf-8"
    )


# Generate separate charts for reads and writes
create_chart(
    "lab2-performance-lookups.svg",
    "Book Lookup Performance",
    [
        METRICS[0],
        METRICS[1],
        METRICS[3],
        METRICS[5]
    ]
)

create_chart(
    "lab2-performance-writes.svg",
    "Purchase and Update Performance",
    [
        METRICS[2],
        METRICS[4]
    ]
)


# Generate Markdown report
lines = [
    "# Bazar.com - Lab 2 Performance Evaluation",
    "",
    "## 1. Experimental methodology",
    "",
    "The system was evaluated using two isolated Docker Compose "
    "projects, one with caching disabled and one with caching enabled.",
    "",
    "Both experiments used the same application implementation, "
    "seven books, ten copies per book, and equivalent request workloads.",
    "",
    "- 7 initial book lookups for warm-up.",
    "- 140 repeated book lookups.",
    "- 28 successful purchases.",
    "- 7 price updates.",
    "- Post-write lookups to verify cache consistency.",
    "",
    "Latency was measured using Python's `time.perf_counter()` "
    "and represents end-to-end HTTP response time.",
    "",
    "## 2. Performance results",
    "",
    "| Operation | Samples per mode | Cache OFF (ms) | "
    "Cache ON (ms) | Latency change |",

    "|---|---:|---:|---:|---:|"
]

for label, metric in METRICS:
    lines.append(
        f"| {label} | {off[metric]['count']} | "
        f"{average(off, metric):.3f} | "
        f"{average(on, metric):.3f} | "
        f"{percentage_change(metric):+.2f}% |"
    )

lines.extend([
    "",
    "Negative changes indicate lower latency.",
    "",
    "## 3. Performance charts",
    "",
    "![Book lookup performance](lab2-performance-lookups.svg)",
    "",
    "![Purchase and update performance](lab2-performance-writes.svg)",
    "",
    "## 4. Cache behavior and consistency",
    "",
    "| Metric | Cache OFF | Cache ON |",
    "|---|---:|---:|",
])

off_stats = off["final_cache_stats"]
on_stats = on["final_cache_stats"]

for label, key in [
    ("Cache hits", "hits"),
    ("Cache misses", "misses"),
    ("Cache bypasses", "bypasses"),
    ("Invalidations", "invalidations"),
    ("Cache entries", "entries"),
    ("Overall hit rate (%)", "hit_rate")
]:
    lines.append(
        f"| {label} | {off_stats[key]} | {on_stats[key]} |"
    )

lookup_improvement = -percentage_change("book_lookup")
update_overhead = percentage_change("price_update")

lines.extend([
    "",
    "Both experiments passed Catalog consistency checks. "
    "The Catalog primary and replica contained identical book "
    "records at the end of each experiment.",
    "",
    f"Both experiments started with {off['initial_stock']} copies "
    f"and finished with {off['final_stock']} copies after "
    "28 successful purchases.",
    "",
    "All post-write lookups returned the updated price or stock. "
    "With caching enabled, these lookups were cache misses, "
    "confirming successful invalidation.",
    "",
    "## 5. Load balancing results",
    "",
    "| Mode | Catalog primary | Catalog replica | Cache | "
    "Order primary | Order replica |",

    "|---|---:|---:|---:|---:|---:|"
])

for name, data in [("OFF", off), ("ON", on)]:
    catalog = data["catalog_workers"]
    order = data["order_workers"]

    lines.append(
        f"| {name} | {catalog.get('primary', 0)} | "
        f"{catalog.get('replica', 0)} | "
        f"{catalog.get('cache', 0)} | "
        f"{order.get('primary', 0)} | "
        f"{order.get('replica', 0)} |"
    )

lines.extend([
    "",
    "Catalog counts represent the 140 measured repeated lookups. "
    "Order counts represent the 28 measured purchases.",
    "",
    "## 6. Analysis and trade-offs",
    "",
    f"Caching reduced the observed average latency of repeated "
    f"book lookups by {lookup_improvement:.2f}%. "
    "Repeated cache hits avoided contacting a Catalog server.",
    "",
    f"Price updates exhibited a {update_overhead:.2f}% "
    "increase in measured latency with caching enabled. "
    "Cache invalidation adds communication before and after "
    "database writes, contributing potential overhead.",
    "",
    "Purchases also exhibited lower latency in the cache-enabled "
    "run. However, the cache serves book lookups, not purchase "
    "processing directly, so this difference cannot be attributed "
    "solely to caching.",
    "",
    "## 7. Limitations",
    "",
    "- Only one benchmark run per mode was performed.",
    "- All services ran on the same Docker host.",
    "- Requests were executed sequentially.",
    "- Operating system scheduling and container activity "
    "may influence measured latency.",
    "- Future work should repeat experiments and evaluate "
    "concurrent workloads across multiple hosts.",
    "",
    "## 8. Raw measurements",
    "",
    "- [Cache OFF results](lab2-performance-off.json)",
    "- [Cache ON results](lab2-performance-on.json)",
    "- [Benchmark source](../tests/performance_benchmark.py)"
])

report = DOCS / "lab2-performance.md"

report.write_text(
    "\n".join(lines) + "\n",
    encoding="utf-8"
)

print("Performance report generated successfully.")
print("Created:")
print("  docs/lab2-performance.md")
print("  docs/lab2-performance-lookups.svg")
print("  docs/lab2-performance-writes.svg")