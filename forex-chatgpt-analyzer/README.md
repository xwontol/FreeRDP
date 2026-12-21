# Forex ChatGPT Analyzer

A standalone, read-only Python service for Forex technical analysis with Alpha Vantage. It includes a browser dashboard, a GPT Actions-compatible OpenAPI document, simple indicator-based summaries, and optional automatic dashboard refresh. It never submits or manages trades.

## Requirements

- Python 3.10+
- Alpha Vantage API key with access to the Forex intraday endpoint

No third-party Python packages are required.

## Run locally

Set the Alpha Vantage key in your shell:

```sh
export ALPHA_VANTAGE_API_KEY="your-key"
python3 forex_analyzer.py
```

Open <http://127.0.0.1:8000>. The dashboard defaults to EUR/USD at 5-minute intervals and can refresh every 60 seconds. Supported intervals are `1min`, `5min`, `15min`, `30min`, and `60min`. Data is cached in memory for 60 seconds to reduce upstream requests.

For API use:

```sh
curl 'http://127.0.0.1:8000/api/analyze?from=EUR&to=USD&interval=5min'
```

## GPT Actions

Deploy this service behind HTTPS at a publicly reachable host. Configure `APP_API_TOKEN` to a strong secret and `HOST=0.0.0.0` on the server. The server refuses non-local binding if the token is not configured. Keep `ALPHA_VANTAGE_API_KEY` on the server; never put it in the GPT configuration.

In the GPT editor, add an Action by importing [`openapi.yaml`](openapi.yaml), replace `https://YOUR_PUBLIC_HOST` with the deployed HTTPS origin, then configure API-key authentication as Bearer using the same `APP_API_TOKEN`. Keep the Alpha Vantage key server-side.

The API responds to `GET /api/analyze` with the pair, recent candles, RSI(14), SMA(20), MACD, recent 20-candle support/resistance range, an indicator-based summary, and a disclaimer. Inputs are `from`, `to`, and optional `interval`.

## Security and interpretation

- The service binds to localhost by default.
- For non-local binding, a bearer token is mandatory. Use HTTPS at the deployment layer.
- Dashboard tokens are only held in the current page; do not use a shared or untrusted browser to enter them.
- Signals are mechanical summaries of historical indicators, not forecasts or personalized recommendations. Forex trading carries substantial risk. The service does not execute trades.
- Alpha Vantage usage limits depend on the account and plan. A provider rate-limit response is returned as HTTP 429.

## Tests

```sh
python3 -m unittest -v
```
