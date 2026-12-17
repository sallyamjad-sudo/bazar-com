# Bazar.com - Lab 2 Performance Evaluation

## 1. Experimental methodology

The system was evaluated using two isolated Docker Compose projects, one with caching disabled and one with caching enabled.

Both experiments used the same application implementation, seven books, ten copies per book, and equivalent request workloads.

- 7 initial book lookups for warm-up.
- 140 repeated book lookups.
- 28 successful purchases.
- 7 price updates.
- Post-write lookups to verify cache consistency.

Latency was measured using Python's `time.perf_counter()` and represents end-to-end HTTP response time.

## 2. Performance results

| Operation | Samples per mode | Cache OFF (ms) | Cache ON (ms) | Latency change |
|---|---:|---:|---:|---:|
| Cold lookup | 7 | 16.223 | 13.755 | -15.21% |
| Book lookup | 140 | 8.875 | 5.970 | -32.73% |
| Purchase | 28 | 217.208 | 182.759 | -15.86% |
| Lookup after purchase | 28 | 13.288 | 9.471 | -28.73% |
| Price update | 7 | 41.701 | 65.711 | +57.58% |
| Lookup after price update | 7 | 7.204 | 10.209 | +41.71% |

Negative changes indicate lower latency.

## 3. Performance charts

![Book lookup performance](lab2-performance-lookups.svg)

![Purchase and update performance](lab2-performance-writes.svg)

## 4. Cache behavior and consistency

| Metric | Cache OFF | Cache ON |
|---|---:|---:|
| Cache hits | 0 | 182 |
| Cache misses | 0 | 42 |
| Cache bypasses | 224 | 0 |
| Invalidations | 0 | 35 |
| Cache entries | 0 | 7 |
| Overall hit rate (%) | 0.0 | 81.25 |

Both experiments passed Catalog consistency checks. The Catalog primary and replica contained identical book records at the end of each experiment.

Both experiments started with 70 copies and finished with 42 copies after 28 successful purchases.

All post-write lookups returned the updated price or stock. With caching enabled, these lookups were cache misses, confirming successful invalidation.

## 5. Load balancing results

| Mode | Catalog primary | Catalog replica | Cache | Order primary | Order replica |
|---|---:|---:|---:|---:|---:|
| OFF | 70 | 70 | 0 | 14 | 14 |
| ON | 0 | 0 | 140 | 14 | 14 |

Catalog counts represent the 140 measured repeated lookups. Order counts represent the 28 measured purchases.

## 6. Analysis and trade-offs

Caching reduced the observed average latency of repeated book lookups by 32.73%. Repeated cache hits avoided contacting a Catalog server.

Price updates exhibited a 57.58% increase in measured latency with caching enabled. Cache invalidation adds communication before and after database writes, contributing potential overhead.

Purchases also exhibited lower latency in the cache-enabled run. However, the cache serves book lookups, not purchase processing directly, so this difference cannot be attributed solely to caching.

## 7. Limitations

- Only one benchmark run per mode was performed.
- All services ran on the same Docker host.
- Requests were executed sequentially.
- Operating system scheduling and container activity may influence measured latency.
- Future work should repeat experiments and evaluate concurrent workloads across multiple hosts.

## 8. Raw measurements

- [Cache OFF results](lab2-performance-off.json)
- [Cache ON results](lab2-performance-on.json)
- [Benchmark source](../tests/performance_benchmark.py)
