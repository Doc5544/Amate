# Phase 2: market data

Instruments: EURUSD and XAUUSD (Dukascopy ticks -> 1-minute bid/ask bars), BTCUSDT (Binance public 1-minute klines).

## How a flaky source is handled
Dukascopy sometimes answers HTTP 503 or times out for single hourly files, especially to GitHub's shared computers.
- A day with a few failed hours is **saved as partial**: the good hours are kept and a `<day>.missing` file lists the rest.
- Later runs fetch **only the missing hours** and merge them in. Complete days are never fetched again.
- Forex hours when the market is closed (all Saturday, Sunday before 20:00 UTC) are never requested.
- Each instrument gets a 30-minute time budget per run (BTCUSDT runs first); leftover days wait for the next run.
  On your own computer use `--budget-minutes 0` for no limit.
- Failed requests are retried once with a 15-second timeout; later runs retry again.
- Requests go one at a time. After 4 failures in a row the day is cut short; after 3 such days in a row the
  instrument stops (`ABORT`) and the run moves on. Newest days are fetched first.
- The run only turns red if problems older than 3 days remain. A partial recent day is expected to heal on its own.
- Simulation (not real data) suggests a source failing 1 hour in 12 fills 14 days in about 3-5 daily runs.
  If the source blocks GitHub's computers outright, run the download on your own computer instead.

## Limits you should know
- **Forex/gold source is unofficial.** Dukascopy's tick files are widely used by researchers, but the format is
  community-documented, not a guaranteed API. Check their terms for your use and keep the data private.
- **Crypto bars have no bid/ask.** They are trade prices. The backtester must add a spread and fee model.
- **1-minute bars understate scalping costs and path detail.** Results from these bars are optimistic until
  checked against tick data and forward paper trading.
- **Gold divisor and contract specs are assumptions.** The tool refuses data outside a sane price range, which
  catches a wrong divisor, but confirm against real data on first run.
- **Weekend rules are approximate** (daylight-saving shifts the forex open by an hour).

## First run (in GitHub, no coding)
1. Repository -> Actions tab. Enable workflows if asked.
2. Choose "Data update" -> "Run workflow" -> mode `backfill`, days `60` -> Run.
3. Wait (about 10-30 minutes). Open the run, read the "Fetch data" and "Quality check" steps.
4. The data is NOT added to the repository (it is public, and the data belongs to third parties). It is kept in
   GitHub's job cache for the next run, and a copy is attached to the run: open the finished run, scroll to
   **Artifacts**, download `amate-data` (manual runs only, kept 7 days).
5. Tell me what the log says, including any red/FAIL lines, and I will fix problems.
After that the workflow runs daily by itself. Each run re-checks the last 14 days and fills any missing day,
so temporary source errors (for example HTTP 503) heal on their own on a later run. A run can still show a red
cross if some day failed; check whether the next day's run fixed it. If the cache is ever lost (GitHub
deletes caches unused for 7 days), run `backfill` again; it skips days it already has and fills the gaps.
GitHub also pauses scheduled jobs in a public repository after 60 days without activity: if the Actions
tab says so, press the enable button.


## Run on your own computer (optional)
    python -m amate.data.cli backfill --days 60
    python -m amate.data.cli check --days 30
