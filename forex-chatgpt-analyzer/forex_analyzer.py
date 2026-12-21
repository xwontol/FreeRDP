#!/usr/bin/env python3
"""Read-only Forex analysis API and dashboard using Alpha Vantage."""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import urlopen

BASE_DIR = Path(__file__).resolve().parent
ALPHA_VANTAGE_URL = "https://www.alphavantage.co/query"
CACHE_TTL_SECONDS = 60
MAX_CACHE_ENTRIES = 128
SUPPORTED_INTERVALS = {"1min", "5min", "15min", "30min", "60min"}
API_TOKEN = os.environ.get("APP_API_TOKEN", "").strip()
_cache: OrderedDict[tuple[str, str, str], tuple[float, dict[str, Any]]] = OrderedDict()
_cache_lock = threading.Lock()
CURRENCY_CODE = re.compile(r"^[A-Z]{3}$")


class AnalysisError(Exception):
    """An expected input, data-provider, or analysis error."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def _read_market_data(from_symbol: str, to_symbol: str, interval: str) -> list[dict[str, Any]]:
    api_key = os.environ.get("ALPHA_VANTAGE_API_KEY", "").strip()
    if not api_key:
        raise AnalysisError("Server configuration is missing ALPHA_VANTAGE_API_KEY.", 503)

    params = urlencode(
        {
            "function": "FX_INTRADAY",
            "from_symbol": from_symbol,
            "to_symbol": to_symbol,
            "interval": interval,
            "outputsize": "compact",
            "apikey": api_key,
        }
    )
    try:
        with urlopen(f"{ALPHA_VANTAGE_URL}?{params}", timeout=15) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise AnalysisError("Could not retrieve Forex data from Alpha Vantage.", 502) from exc

    if "Error Message" in payload:
        raise AnalysisError("Alpha Vantage rejected the requested currency pair or interval.", 502)
    if "Note" in payload or "Information" in payload:
        raise AnalysisError(
            "Alpha Vantage rate limit or access notice: " + str(payload.get("Note") or payload["Information"]),
            429,
        )

    series_key = f"Time Series FX ({interval})"
    series = payload.get(series_key)
    if not isinstance(series, dict) or not series:
        raise AnalysisError("Alpha Vantage returned no time-series data.", 502)

    candles = []
    try:
        for timestamp, values in series.items():
            candles.append(
                {
                    "timestamp": timestamp,
                    "open": float(values["1. open"]),
                    "high": float(values["2. high"]),
                    "low": float(values["3. low"]),
                    "close": float(values["4. close"]),
                }
            )
    except (KeyError, TypeError, ValueError) as exc:
        raise AnalysisError("Alpha Vantage returned malformed time-series data.", 502) from exc
    return sorted(candles, key=lambda candle: candle["timestamp"])


def _ema(values: list[float], period: int) -> list[float]:
    if not values:
        return []
    multiplier = 2 / (period + 1)
    result = [values[0]]
    for value in values[1:]:
        result.append((value - result[-1]) * multiplier + result[-1])
    return result


def _rsi(values: list[float], period: int = 14) -> float | None:
    if len(values) <= period:
        return None
    changes = [current - previous for previous, current in zip(values, values[1:])]
    average_gain = sum(max(change, 0) for change in changes[:period]) / period
    average_loss = sum(max(-change, 0) for change in changes[:period]) / period
    for change in changes[period:]:
        average_gain = (average_gain * (period - 1) + max(change, 0)) / period
        average_loss = (average_loss * (period - 1) + max(-change, 0)) / period
    if average_loss == 0:
        return 100.0 if average_gain > 0 else 50.0
    return 100 - 100 / (1 + average_gain / average_loss)


def analyze_candles(
    candles: list[dict[str, Any]], from_symbol: str, to_symbol: str, interval: str
) -> dict[str, Any]:
    closes = [candle["close"] for candle in candles]
    if len(closes) < 35:
        raise AnalysisError("At least 35 candles are required for indicator analysis.", 422)

    sma20 = sum(closes[-20:]) / 20
    ema12 = _ema(closes, 12)
    ema26 = _ema(closes, 26)
    macd_values = [short - long for short, long in zip(ema12, ema26)]
    macd_signal = _ema(macd_values, 9)
    rsi = _rsi(closes)
    latest = candles[-1]
    macd_bullish = macd_values[-1] > macd_signal[-1]
    above_sma = latest["close"] > sma20

    if rsi is None:
        raise AnalysisError("Unable to calculate RSI from the received candles.", 422)
    if rsi < 30 and macd_bullish:
        signal = "POTENTIAL_BULLISH"
        rationale = "RSI is below 30 and MACD is above its signal line."
    elif rsi > 70 and not macd_bullish:
        signal = "POTENTIAL_BEARISH"
        rationale = "RSI is above 70 and MACD is below its signal line."
    elif macd_bullish and above_sma:
        signal = "BULLISH_MOMENTUM"
        rationale = "MACD is above its signal line and price is above the 20-candle SMA."
    elif not macd_bullish and not above_sma:
        signal = "BEARISH_MOMENTUM"
        rationale = "MACD is below its signal line and price is below the 20-candle SMA."
    else:
        signal = "MIXED"
        rationale = "The selected momentum indicators do not agree."

    recent = candles[-20:]
    return {
        "pair": f"{from_symbol}/{to_symbol}",
        "interval": interval,
        "as_of": latest["timestamp"],
        "latest_price": latest["close"],
        "indicators": {
            "rsi_14": round(rsi, 2),
            "sma_20": round(sma20, 6),
            "macd": round(macd_values[-1], 6),
            "macd_signal": round(macd_signal[-1], 6),
        },
        "levels": {
            "recent_support": min(candle["low"] for candle in recent),
            "recent_resistance": max(candle["high"] for candle in recent),
        },
        "signal": signal,
        "rationale": rationale,
        "candles": candles[-100:],
        "disclaimer": (
            "Informational technical analysis only, not financial advice or a guarantee. "
            "Past price data does not predict future results. This service does not place trades."
        ),
    }


def get_analysis(from_symbol: str, to_symbol: str, interval: str = "5min") -> dict[str, Any]:
    from_symbol, to_symbol = from_symbol.upper(), to_symbol.upper()
    if not CURRENCY_CODE.fullmatch(from_symbol) or not CURRENCY_CODE.fullmatch(to_symbol):
        raise AnalysisError("from and to must be three-letter currency codes, for example EUR and USD.")
    if from_symbol == to_symbol:
        raise AnalysisError("from and to currencies must be different.")
    if interval not in SUPPORTED_INTERVALS:
        raise AnalysisError("interval must be one of: " + ", ".join(sorted(SUPPORTED_INTERVALS)))

    key = (from_symbol, to_symbol, interval)
    now = time.monotonic()
    with _cache_lock:
        cached = _cache.get(key)
        if cached and now - cached[0] < CACHE_TTL_SECONDS:
            _cache.move_to_end(key)
            return cached[1]

    candles = _read_market_data(*key)
    result = analyze_candles(candles, *key)
    result["retrieved_at"] = datetime.now(timezone.utc).isoformat()
    with _cache_lock:
        _cache[key] = (time.monotonic(), result)
        _cache.move_to_end(key)
        while len(_cache) > MAX_CACHE_ENTRIES:
            _cache.popitem(last=False)
    return result


class RequestHandler(BaseHTTPRequestHandler):
    server_version = "ForexAnalyzer/1.0"

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/":
            try:
                body = (BASE_DIR / "dashboard.html").read_bytes()
            except OSError:
                self._send_json(500, {"error": "Dashboard file is unavailable."})
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path == "/health":
            self._send_json(200, {"status": "ok"})
            return

        if parsed.path != "/api/analyze":
            self._send_json(404, {"error": "Not found."})
            return

        if API_TOKEN and self.headers.get("Authorization") != f"Bearer {API_TOKEN}":
            self._send_json(401, {"error": "A valid bearer token is required."})
            return

        params = parse_qs(parsed.query)
        try:
            from_symbol = params.get("from", ["EUR"])[0]
            to_symbol = params.get("to", ["USD"])[0]
            interval = params.get("interval", ["5min"])[0]
            self._send_json(200, get_analysis(from_symbol, to_symbol, interval))
        except AnalysisError as exc:
            self._send_json(exc.status, {"error": str(exc)})
        except Exception:
            self.log_error("Unexpected analysis failure")
            self._send_json(500, {"error": "Unexpected server error."})

    def log_message(self, fmt: str, *args: Any) -> None:
        super().log_message(fmt, *args)


def main() -> None:
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    if host not in {"127.0.0.1", "localhost", "::1"} and not API_TOKEN:
        raise SystemExit("Set APP_API_TOKEN before binding to a non-localhost address.")
    server = ThreadingHTTPServer((host, port), RequestHandler)
    print(f"Forex analyzer listening on http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
