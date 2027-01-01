# GitHub Pages round dashboard

`docs/index.html` is a static page that reads `docs/public_rounds.jsonl` (a verbatim copy
of the repository-root `public_rounds.jsonl`). Publish the `docs/` directory from the
`main` branch in the repository's GitHub Pages settings.

After every sync that updates the repository-root round log, immediately refresh the Pages copy too, before committing or publishing the synced records:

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
baseline and against constant 0.50, with the sample size and t-statistic. t-statistics
use standard errors clustered by hour (`hour_start_ts`, with the G/(G-1) finite-sample
factor); the three asset rounds of an hour form one cluster. The page states that the
edge against 0.50 is not proven and that BTC/ETH/SOL move together in the same hour.
On phones both comparisons stack side by side below each miner without horizontal
scrolling.

The header's "Latest round" value is the most recent resolved-round timestamp read
from the data file (`resolved_ts`, falling back to `resolve_at` / `hour_start_ts`), not
the file modification time.
