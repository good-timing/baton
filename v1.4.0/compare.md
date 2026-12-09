## python: 1.3.6 published vs 1.4.0 checkout

The numbers compare two versions of one SDK on one machine. They are not what a vendor sees in production: the collector is local and the client is in the same process. The exception is a measure's 'limits': over 'repeats' runs of that measure alone, each named metric's median must be under its limit. scripts/check_bench_limit.py runs and checks them. A measure's 'noise_floor' gives, per metric and SDK, the change between runs of one version that is still noise. Median (lowest–highest) of 5, 5 runs.

CPU: 1.3.6 published: AMD EPYC 7763 64-Core Processor (5); 1.4.0 checkout: AMD EPYC 7763 64-Core Processor (5)

| measure | metric | 1.3.6 published | 1.4.0 checkout | change |
|---|---|---|---|---|
| overhead | plain_p50_ms | 0.534 (0.506–0.546) | 0.538 (0.527–0.562) | +1% (noise) |
| overhead | plain_p99_ms | 0.61 (0.57–0.627) | 0.606 (0.601–0.635) | -1% (noise) |
| overhead | baton_p50_ms | 0.995 (0.989–1.01) | 0.995 (0.968–1.02) | -0% (noise) |
| overhead | baton_p99_ms | 1.63 (1.57–1.68) | 1.63 (1.55–1.66) | -0% (noise) |
| overhead | added_p50_ms | 0.464 (0.443–0.503) | 0.445 (0.423–0.478) | -4% (noise) |
| overhead | added_p99_ms | 1.02 (0.953–1.07) | 1.02 (0.948–1.06) | -0% (noise) |
| burst | plain_wall_ms | 5,571 (5,436–5,736) | 5,557 (5,412–5,584) | -0% (noise) |
| burst | plain_call_p50_ms | 5.09 (4.92–5.24) | 5.07 (4.94–5.18) | -0% (noise) |
| burst | plain_call_p99_ms | 14.8 (14–15.1) | 14.2 (13.9–14.9) | -4% (noise) |
| burst | wall_ms | 9,800 (9,543–9,862) | 9,788 (9,694–9,912) | -0% (noise) |
| burst | call_p50_ms | 9.61 (9.35–9.65) | 9.61 (9.48–9.72) | +0% (noise) |
| burst | call_p99_ms | 13.9 (13.6–14.1) | 13.9 (13.7–14.1) | +0% (noise) |
| burst | added_call_p50_ms | 4.5 (4.33–4.56) | 4.54 (4.42–4.62) | +1% (noise) |
| burst | added_call_p99_ms | -0.716 (-1.48–-0.107) | -0.149 (-1.14–-0.0487) | +79% (noise) |
| burst | close_ms | 2.64 (2.39–2.88) | 2.85 (2.04–3.63) | +8% (noise) |
| burst | emitted | 20,400 (20,400–20,400) | 20,400 (20,400–20,400) | same |
| burst | delivered | 20,400 (20,400–20,400) | 20,400 (20,400–20,400) | same |
| burst | lost | 0 (0–0) | 0 (0–0) | same |
| outage_hang | plain_wall_ms | 5,528 (5,423–5,623) | 5,557 (5,390–5,746) | +1% (noise) |
| outage_hang | plain_call_p50_ms | 5.03 (4.93–5.16) | 5.09 (4.88–5.23) | +1% (noise) |
| outage_hang | plain_call_p99_ms | 14.8 (14.3–14.9) | 14.4 (14–15) | -2% (noise) |
| outage_hang | wall_ms | 8,466 (8,379–8,640) | 8,493 (8,308–8,528) | +0% (noise) |
| outage_hang | call_p50_ms | 8.34 (8.25–8.49) | 8.3 (8.17–8.4) | -1% (noise) |
| outage_hang | call_p99_ms | 12.1 (12–12.3) | 12.1 (11.8–12.2) | -0% (noise) |
| outage_hang | added_call_p50_ms | 3.33 (3.3–3.35) | 3.27 (3.17–3.32) | -2% |
| outage_hang | added_call_p99_ms | -2.62 (-2.92–-2.02) | -2.33 (-2.94–-2.03) | +11% (noise) |
| outage_hang | close_ms | 3,005 (3,005–3,005) | 3,005 (3,005–3,005) | +0% (noise) |
| outage_hang | emitted | 20,400 (20,400–20,400) | 20,400 (20,400–20,400) | same |
| outage_hang | delivered | 0 (0–0) | 0 (0–0) | same |
| outage_hang | lost | 20,400 (20,400–20,400) | 20,400 (20,400–20,400) | same |
| outage_down | plain_wall_ms | 5,542 (5,439–5,628) | 5,550 (5,385–5,712) | +0% (noise) |
| outage_down | plain_call_p50_ms | 5.03 (4.96–5.16) | 5.08 (4.89–5.28) | +1% (noise) |
| outage_down | plain_call_p99_ms | 14.4 (14.2–14.4) | 14.4 (14.2–14.9) | +0% (noise) |
| outage_down | wall_ms | 8,723 (8,625–8,963) | 8,750 (8,673–8,855) | +0% (noise) |
| outage_down | call_p50_ms | 8.62 (8.53–8.85) | 8.63 (8.58–8.74) | +0% (noise) |
| outage_down | call_p99_ms | 12.3 (12.2–12.5) | 12.2 (12–12.5) | -1% (noise) |
| outage_down | added_call_p50_ms | 3.59 (3.57–3.7) | 3.62 (3.46–3.69) | +1% (noise) |
| outage_down | added_call_p99_ms | -2.08 (-2.26–-1.83) | -2.21 (-2.69–-1.78) | -6% (noise) |
| outage_down | close_ms | 706 (706–706) | 706 (706–707) | +0% (noise) |
| outage_down | emitted | 20,400 (20,400–20,400) | 20,400 (20,400–20,400) | same |
| outage_down | delivered | 0 (0–0) | 0 (0–0) | same |
| outage_down | lost | 20,400 (20,400–20,400) | 20,400 (20,400–20,400) | same |
| memory | heap_after_warmup_bytes | 617,877 (608,200–621,045) | 614,866 (605,067–621,535) | -0% (noise) |
| memory | heap_at_half_bytes | 633,268 (627,962–643,885) | 632,357 (558,020–635,684) | -0% (noise) |
| memory | heap_at_end_bytes | 632,311 (578,002–646,438) | 642,326 (631,370–648,906) | +2% (noise) |
| memory | growth_per_call_bytes | 0.0271 (-6.59–1.32) | 0.997 (-0.332–9.09) | +0.97 (noise) |
| memory_outage | heap_after_warmup_bytes | 1,508,984 (1,504,804–1,511,711) | 1,500,851 (1,499,255–1,509,020) | -1% |
| memory_outage | heap_at_half_bytes | 3,622,203 (3,621,081–3,630,022) | 3,636,223 (3,623,488–3,640,765) | +0% |
| memory_outage | heap_at_end_bytes | 3,543,612 (3,542,940–3,545,401) | 3,545,602 (3,545,160–3,550,246) | +0% |
| memory_outage | growth_per_call_bytes | -7.81 (-8.64–-7.8) | -9.05 (-9.14–-7.82) | -1.24 (noise) |
| large_result | plain_p50_ms | 0.474 (0.453–0.506) | 0.465 (0.458–0.492) | -2% (noise) |
| large_result | plain_p99_ms | 0.564 (0.542–0.747) | 0.542 (0.529–0.62) | -4% (noise) |
| large_result | baton_p50_ms | 1.01 (1–1.05) | 1.01 (1.01–1.04) | -0% (noise) |
| large_result | baton_p99_ms | 2.83 (2.77–2.96) | 2.9 (2.77–2.94) | +2% (noise) |
| large_result | added_p50_ms | 0.545 (0.498–0.572) | 0.548 (0.521–0.577) | +1% (noise) |
| large_result | added_p99_ms | 2.22 (2.2–2.42) | 2.37 (2.15–2.4) | +7% (noise) |
| large_result | heap_growth_bytes | 2,153,718 (2,150,063–2,160,282) | 2,152,945 (2,150,511–2,160,511) | -0% (noise) |
| large_result | emitted | 2,200 (2,200–2,200) | 2,200 (2,200–2,200) | same |
| large_result | delivered | 2,200 (2,200–2,200) | 2,200 (2,200–2,200) | same |
| large_result | lost | 0 (0–0) | 0 (0–0) | same |
| serve_overhead | plain_p50_ms | 0.000371 (0.00037–0.000381) | 0.000371 (0.000371–0.000391) | +0% (noise) |
| serve_overhead | plain_p99_ms | 0.000501 (0.000471–0.000592) | 0.000521 (0.000461–0.000601) | +4% (noise) |
| serve_overhead | baton_p50_ms | 0.547 (0.543–0.559) | 0.557 (0.547–0.569) | +2% (noise) |
| serve_overhead | baton_p99_ms | 1.23 (1.19–1.3) | 1.22 (1.14–1.29) | -1% (noise) |
| serve_overhead | added_p50_ms | 0.546 (0.543–0.559) | 0.557 (0.547–0.569) | +2% (noise) |
| serve_overhead | added_p99_ms | 1.23 (1.19–1.3) | 1.22 (1.14–1.29) | -1% (noise) |
| process | max_rss_bytes | 90,480,640 (90,247,168–95,694,848) | 90,673,152 (90,230,784–94,494,720) | +0% (noise) |
