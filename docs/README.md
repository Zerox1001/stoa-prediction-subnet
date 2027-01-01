# GitHub Pages round dashboard

`docs/index.html` is a static page that reads `docs/public_rounds.jsonl` (a verbatim copy
of the repository-root `public_rounds.jsonl`). Publish the `docs/` directory from the
`main` branch in the repository's GitHub Pages settings.

When the repository-root record changes, refresh the Pages copy before publishing:

```bash
cp public_rounds.jsonl docs/public_rounds.jsonl
```

## What the page shows

- **Current model** (default view): `horizon_gap_hours == 1` and
  `cutoff_ts >= 1798581987` — the aligned v4 cutoff with the 9-feature OHLCV miner
  live since 2026-12-29 22:06 UTC.
- **Earlier aligned-cutoff**: `horizon_gap_hours == 1` and `cutoff_ts < 1798581987` —
  the same aligned cutoff before the 9-feature deploy (5-feature model).
- **Pre-v4 legacy**: rounds without `horizon_gap_hours == 1` — kept for history and not
  comparable with the current scoring window.

Miners are labelled by role: Mine (UID 1), Constant-0.5 camper (UID 2), and
Fexx's swap miner (UID 3). Results are mean normalized Brier skill against the validator
baseline and against constant 0.50, with the sample size and t-statistic; the page also
states that the edge against 0.50 is not proven and that BTC/ETH/SOL move together in
the same hour (so the three asset rounds of an hour are not independent).

The update time uses the data file's HTTP `Last-Modified` header when available;
otherwise it falls back to the latest resolved round timestamp.
