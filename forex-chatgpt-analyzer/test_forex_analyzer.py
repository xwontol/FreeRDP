import unittest

from forex_analyzer import AnalysisError, _rsi, analyze_candles, get_analysis


def sample_candles(count=50):
    candles = []
    for index in range(count):
        close = 1.1 + index * 0.0001
        candles.append(
            {
                "timestamp": f"2025-01-01 00:{index:02d}:00",
                "open": close - 0.00005,
                "high": close + 0.0001,
                "low": close - 0.0001,
                "close": close,
            }
        )
    return candles


class IndicatorTests(unittest.TestCase):
    def test_rsi_for_flat_market_is_neutral(self):
        self.assertEqual(_rsi([1.0] * 16), 50.0)

    def test_analysis_returns_indicators_and_read_only_disclaimer(self):
        result = analyze_candles(sample_candles(), "EUR", "USD", "5min")
        self.assertEqual(result["pair"], "EUR/USD")
        self.assertEqual(result["signal"], "BULLISH_MOMENTUM")
        self.assertIn("does not place trades", result["disclaimer"])
        self.assertEqual(len(result["candles"]), 50)

    def test_analysis_rejects_insufficient_candles(self):
        with self.assertRaisesRegex(AnalysisError, "At least 35 candles"):
            analyze_candles(sample_candles(34), "EUR", "USD", "5min")


class InputValidationTests(unittest.TestCase):
    def test_rejects_invalid_currency_before_network_request(self):
        with self.assertRaisesRegex(AnalysisError, "three-letter currency"):
            get_analysis("EURO", "USD")

    def test_rejects_same_currency_pair(self):
        with self.assertRaisesRegex(AnalysisError, "must be different"):
            get_analysis("USD", "USD")

    def test_rejects_unsupported_interval(self):
        with self.assertRaisesRegex(AnalysisError, "interval must be one of"):
            get_analysis("EUR", "USD", "2min")


if __name__ == "__main__":
    unittest.main()
