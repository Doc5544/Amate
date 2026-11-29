# Code audit (November 2026)

Method: read every file; static scan; line-coverage measurement of the test suite; hostile-input probes against
each module; then fix, add a regression test per finding, and re-run the probes.
Result: 115 tests pass (was 62). Passing tests prove only what the tests check.

## Defects found and fixed (all confirmed by running them before fixing)
| Area | Defect | Severity |
|---|---|---|
| risk/limits | NaN data age passed as "fresh" (fail-open) | High |
| risk/limits | Zero/negative/NaN new-trade risk accepted; zero or negative reference equity disabled a loss limit | High |
| risk/approval | Order size 0 or negative verified OK | High |
| risk/approval | NaN expiry never expired; empty signing key accepted | High |
| risk/approval | Non-ASCII signature crashed instead of rejecting | Medium |
| risk/approval | Fill price was not bound to the approved entry (added optional slippage guard) | Medium |
| risk/sizing | Raised on zero tick size / step / NaN / bad spec instead of rejecting; confusing reasons | Medium |
| config | `live` mode accepted with no confirmation; negative risk limits accepted; short/placeholder secrets accepted | High |
| watchdog | Future-dated or NaN heartbeat counted as healthy; would write an alert every 5 s | Medium |
| messages | Bad JSON / timestamp / payload raised non-MessageError exceptions | Low |
| data/binance | Empty, multi-file or non-UTF-8 zip crashed the parser; no size cap | Medium |
| data/quality | Bid/ask consistency checked at close only (now open/high/low/close) | Low |
| data/store | Temp file could be left behind on a failed write | Low |
| data/http (earlier) | Truncated downloads were not retried and crashed the run | High |
| data/cli (earlier) | `update` never retried failed days, leaving permanent gaps | High |
| data/dukascopy+cli (real run) | A day was discarded if ANY of its 24 hourly files failed; the source fails ~1 hour in 25, so most days were lost. Now: partial days are saved with a `.missing` list and only the missing hours are re-fetched; one request at a time; cool-down and abort on throttling; newest days first | High |
| data/cli (real run #9) | One run hit the 2-hour job limit: failed hours were retried 5x with 30 s timeouts (~13 min/day), and the three instruments ran one after another so EURUSD starved the others. Now: 1 retry / 15 s timeout, 30-minute budget per instrument, Binance first | High |
| data/dukascopy (real run #9) | Dukascopy answers 503 (not 404) for some hours with no data (forex closed Sat/Sun morning); these were treated as failures and could never heal. Closed-market hours are no longer requested and old entries are cleaned up | Medium |
| data/cli (real run #9) | Progress lines were buffered and lost when a run was cancelled; output is now line-buffered | Low |
| data/cli (found in testing) | Exit-code rule measured "old problems" from `--end` instead of from today | Low |
| workflow | Daily full-data artifact would exhaust free storage; inputs interpolated into shell | Medium |

## Not verified (cannot be, from where this was written)
- `queue.py`, `api.py`, `watchdog.run`, `sql/*.sql`: never executed (no PostgreSQL, psycopg or FastAPI available).
  Reviewed by reading only. First task on any server: apply the SQL and write integration tests.
- GitHub workflow behaviour beyond YAML validity and the runs you have shown.
- Real data quality: only one real log has been seen. The gold (XAUUSD) price scale is checked against a wide range
  (100-20000), which would NOT catch a 10x error that lands inside it. Compare a gold close in the data to the live
  price once, by eye.
- Possible noisy gaps on gold (daily break, thin minutes): wait for a real quality report before tuning.

## Known design gaps (not bugs, not built yet)
- Kill switch only sets a database flag; no consumer enforces it (execution agent not built).
- Expired messages are never marked `expired`; `audit_log` can be bypassed by TRUNCATE or a superuser.
- No rate limiting on the API; no stop-distance sanity check against ATR/spread in Risk; no currency conversion helper.
- Backtester does not exist yet. 1-minute bars understate scalping costs.
- Workflow actions are pinned to major versions, not commit hashes.
