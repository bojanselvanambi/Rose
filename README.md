# Rose · Kotak Neo market research

On Windows with Ubuntu WSL, double-click Connect.cmd to check HDFCBANK and RELIANCE. Enter the Kotak Neo Trade API consumer key in the hidden local prompt. The program also accepts KOTAK_CONSUMER_KEY in the WSL process environment. Only HTTPS GET requests to the Neo quotes and historical market-data endpoints are used.

Run these from the Rose repository root in PowerShell. Python 3.12+ on Ubuntu is sufficient.

    wsl --exec python3 mad.py quotes --tokens 1333 2885 --samples 900
    wsl --exec python3 mad.py history --tokens 1333 2885 --start 2025-01-01 --end 2025-01-31
    wsl --exec python3 mad.py replay --file data/india/RUN/candles.csv --cost-bp 10
    wsl --exec python3 -m unittest discover -s . -v

Replace RUN with the printed history folder name. Each invocation uses a fresh directory. The example cost is illustrative, in basis points per round trip. Confirm symbol-token mappings for your dates. Use a universe fixed before testing. The default pair is a connectivity example.

Quotes are REST snapshots targeted once per second, subject to latency. Keep receipt and exchange update times separate. Reject stale or crossed books for signal research. Day volume and VWAP are cumulative. The history endpoint supplies minute bars. Reconstructing the original encoder inputs requires additional observations including historical depth and trade counts.

The baseline ranks the watchlist by completed 15-minute returns starting at 09:15 IST. It selects the weakest stock, allows one minute for processing, then measures the next 15-minute open-to-close move against an equal-weight basket. Missing or zero-volume bars invalidate a window. The report shows paired average returns after the supplied costs. This is a candle-based research diagnostic with no portfolio sizing, live orders or trained weights.

[Quotes](https://github.com/Kotak-Neo/kotak-neo-python/blob/main/docs/functions/market_data/quotes.md) · [Historical candles](https://github.com/Kotak-Neo/kotak-neo-python/blob/main/docs/functions/market_data/historical_data.md)
