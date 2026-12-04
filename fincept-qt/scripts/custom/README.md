# Fincept Quant Intelligence — custom modules

Personal-use fork of Fincept Terminal (AGPL-3.0). This tree holds the new
modules that turn the terminal into an SMC/ICT trading workstation.

**Location:** `fincept-qt/scripts/custom/`. `PythonRunner` resolves scripts as
`<app>/scripts/<script>`, so every path passed from C++ starts with `custom/`
(for example `custom/data_providers/mt5/mt5_provider.py`). Keeping the tree
inside `fincept-qt/scripts/` is what makes it ship with the build output.

## Layout

```
fincept-qt/scripts/custom/
├── data_providers/        # MT5, BRVM, GDELT, provider manager
├── trading_engines/
│   ├── smc/               # deterministic SMC engine, MTF, validator, tests
│   ├── risk/              # position sizing + account limits
│   ├── journal/           # journal entries + R-multiple statistics
│   ├── backtesting/       # future-masked replay, walk-forward, Monte Carlo
│   └── strategies/        # strategy autopsy
├── ai_agents/             # 8-agent team, local orchestrator, knowledge base
├── strategies/            # reusable SMC strategy presets
├── integrations/          # ntfy, n8n, global intel aggregator
└── tests/                 # smoke tests for the non-network modules
```

## Data contract (candle)

Every engine consumes the same normalized candle, published on the DataHub
topic `smc:candle:<SYMBOL>:<TIMEFRAME>`:

```json
{
  "symbol": "EURUSD",
  "timeframe": "M1",
  "timestamp": "2026-11-30T10:00:00Z",
  "open": 1.052,
  "high": 1.053,
  "low": 1.051,
  "close": 1.0525,
  "volume": 125,
  "source": "MT5",
  "is_closed": true,
  "quality": { "stale": false, "spread_valid": true }
}
```

The producer also publishes:

| Topic | Payload |
|---|---|
| `smc:analysis:<SYMBOL>:<TF>` | swings, structure, order blocks, FVGs, liquidity, premium/discount, displacement, session |
| `smc:mtf:<SYMBOL>` | bias, confirmation timeframe, alignment, per-timeframe summary, verdict |
| `smc:account:<ACCOUNT>` | read-only MT5 account snapshot |

## Integration (C++)

- `src/datahub/Mt5Producer.{h,cpp}` — DataHub producer; registered in
  `src/app/main.cpp` with `register_producer(new Mt5Producer())`.
- `src/screens/smc/SmcLabScreen.{h,cpp}` — SMC Lab screen; registered in
  `src/app/WindowFrame_Setup.cpp` as `smc_lab`.
- `CMakeLists.txt` — `Mt5Producer.cpp` in `DATAHUB_SOURCES`,
  `SmcLabScreen.cpp` in `SCREEN_SOURCES`.
- `DockScreenRouter.cpp` title, `CommandSeed.cpp` palette entry and
  `DockInstanceGuard.h` multi-instance list are wired.

## Tests

```powershell
# Deterministic engine, MTF, validator, replay: 12 tests
python fincept-qt/scripts/custom/trading_engines/smc/test_smc.py

# All non-network modules: imports + assertions
python fincept-qt/scripts/custom/tests/smoke.py

# Byte-compile the whole tree
python -m compileall -q fincept-qt/scripts/custom
```

## Built-in bot access

The terminal's chat/agent can run any script under `scripts/` that exposes an
`if __name__ == "__main__"` block, through the `python` core MCP tool
(policy allows `custom/`; `tests/` and `test_*` are blocked). `analyst.py` is
the entry point for the analytics engines:

```
python(action="search", query="analyst risk position size")
python(action="run", script="analyst", args=["risk-size","--equity","10000",
       "--entry","1.1000","--stop","1.0950"])
python(action="run", script="analyst", args=["journal-stats","--trades","-"],
       stdin="[...journal entries...]")
```

Subcommands: `list`, `risk-size`, `risk-check`, `journal-stats`,
`r-multiple`, `autopsy`, `monte-carlo`, `walk-forward`, `orchestrate`.
Everything is read-only: no order, no account write.

## Data sources and limits

- **MT5** — requires the `MetaTrader5` Python package and a running terminal
  logged into the user's own account. Read-only: candles, symbol info, account
  snapshot. No order sending.
- **BRVM** — parses the official `www.brvm.org` HTML tables with the standard
  library. Live check: 48 equities and 12 indices. The former
  `brvmdata.org` host does not resolve and was removed.
- **GDELT** — public DOC 2.0 API, no key. Shared IPs can receive HTTP 429;
  the provider returns `{"error": ...}` instead of raising, and the UI keeps
  the last good value.
- **ntfy / n8n** — optional outbound webhooks; disabled unless the user
  supplies a topic or webhook URL.

## Build

The Python modules are separate processes launched by `PythonRunner`. The C++
core only gained the producer, the screen and the registration lines; no
business logic was added to the terminal's existing classes.

## License

AGPL-3.0 — same as upstream. Personal, non-distributed use carries no
obligations. Distributing a modified build or running it as a network service
requires publishing the source under AGPL.
