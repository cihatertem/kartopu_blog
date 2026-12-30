from datetime import date
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pandas as pd
from django.test import TestCase

from portfolio.services import (
    YF_API_TIMEOUT,
    _get_history,
    _get_price,
    _get_ticker,
    calculate_xirr,
    fetch_fx_rate,
    fetch_fx_rates_bulk,
    fetch_multiple_fx_rates_bulk,
    fetch_yahoo_finance_price,
    fetch_yahoo_finance_prices_bulk,
)


class CalculateXIRRTests(TestCase):
    def test_invalid_cash_flows(self):
        """Test with invalid Decimal amounts (NaN, Infinity)."""
        # Test with Infinity
        cash_flows = [
            (date(2020, 1, 1), Decimal("-100")),
            (date(2021, 1, 1), Decimal("Infinity")),
        ]
        self.assertIsNone(calculate_xirr(cash_flows))

        # Test with NaN
        cash_flows_nan = [
            (date(2020, 1, 1), Decimal("-100")),
            (date(2021, 1, 1), Decimal("NaN")),
        ]
        self.assertIsNone(calculate_xirr(cash_flows_nan))

    def test_empty_cash_flows(self):
        """Test with an empty list of cash flows."""
        self.assertIsNone(calculate_xirr([]))

    def test_single_cash_flow(self):
        """Test with a single cash flow element."""
        self.assertIsNone(calculate_xirr([(date.today(), Decimal("100.0"))]))
        self.assertIsNone(calculate_xirr([(date.today(), Decimal("-100.0"))]))
        self.assertIsNone(calculate_xirr([(date.today(), Decimal("0.0"))]))

    def test_all_zero_cash_flows(self):
        """Test with a list of cash flows where all amounts are zero."""
        cash_flows = [
            (date(2023, 1, 1), Decimal("0")),
            (date(2023, 2, 1), Decimal("0.0")),
        ]
        self.assertIsNone(calculate_xirr(cash_flows))

    def test_all_positive_cash_flows(self):
        """Test with a list of cash flows where all amounts are positive."""
        cash_flows = [
            (date(2023, 1, 1), Decimal("100")),
            (date(2023, 2, 1), Decimal("200")),
        ]
        self.assertIsNone(calculate_xirr(cash_flows))

    def test_all_negative_cash_flows(self):
        """Test with a list of cash flows where all amounts are negative."""
        cash_flows = [
            (date(2023, 1, 1), Decimal("-100")),
            (date(2023, 2, 1), Decimal("-200")),
        ]
        self.assertIsNone(calculate_xirr(cash_flows))

    def test_same_day_cash_flows_positive_return(self):
        """Test when all cash flows occur on the same day with a net positive return."""
        cash_flows = [
            (date(2023, 1, 1), Decimal("-100")),
            (date(2023, 1, 1), Decimal("150")),
        ]
        self.assertEqual(calculate_xirr(cash_flows), 0.5)

    def test_same_day_cash_flows_negative_return(self):
        """Test when all cash flows occur on the same day with a net negative return."""
        cash_flows = [
            (date(2023, 1, 1), Decimal("-100")),
            (date(2023, 1, 1), Decimal("50")),
        ]
        self.assertEqual(calculate_xirr(cash_flows), -0.5)

    def test_regular_xirr(self):
        """Test a standard 1-year investment with positive return."""
        cash_flows = [
            (date(2020, 1, 1), Decimal("-1000")),
            (date(2021, 1, 1), Decimal("1100")),
        ]
        irr = calculate_xirr(cash_flows)
        self.assertIsNotNone(irr)
        self.assertAlmostEqual(irr, 0.0997, places=3)  # type: ignore

    def test_regular_xirr_negative_return(self):
        """Test a standard investment with negative return."""
        cash_flows = [
            (date(2021, 1, 1), Decimal("-1000")),
            (date(2022, 1, 1), Decimal("900")),
        ]
        irr = calculate_xirr(cash_flows)
        self.assertIsNotNone(irr)
        self.assertAlmostEqual(irr, -0.1, places=3)  # type: ignore

    def test_complex_xirr(self):
        """Test multiple cash flows across different dates."""
        cash_flows = [
            (date(2020, 1, 1), Decimal("-1000")),
            (date(2020, 7, 1), Decimal("-500")),
            (date(2021, 1, 1), Decimal("1650")),
        ]
        irr = calculate_xirr(cash_flows)
        self.assertIsNotNone(irr)
        self.assertTrue(0.11 < irr < 0.13)  # type: ignore

    def test_xirr_max_iterations_or_divergence(self):
        """Test that a diverging or difficult series returns None or gracefully exits."""
        cash_flows = [
            (date(2020, 1, 1), Decimal("-1000")),
            (date(2020, 1, 2), Decimal("1000000")),
            (date(2020, 1, 3), Decimal("-10000000")),
            (date(2020, 1, 4), Decimal("100000000")),
        ]
        irr = calculate_xirr(cash_flows)
        self.assertIsInstance(irr, (float, type(None)))

    def test_initial_guess_zero_division(self):
        """Test when the initial guess calculation encounters a zero division."""
        cash_flows = [
            (date(2020, 1, 1), Decimal("-1e-400")),
            (date(2021, 1, 1), Decimal("100")),
        ]
        irr = calculate_xirr(cash_flows)
        self.assertIsInstance(irr, (float, type(None)))

    def test_initial_guess_overflow(self):
        """Test when the initial guess calculation encounters an overflow."""
        cash_flows = [
            (date(2020, 1, 1), Decimal("-1e-100")),
            (date(2020, 7, 1), Decimal("1e100")),
        ]
        irr = calculate_xirr(cash_flows)
        self.assertIsInstance(irr, (float, type(None)))

    def test_xirr_iteration_exceptions(self):
        """Test when the Newton-Raphson iteration loop encounters an exception."""
        cash_flows = [
            (date(2020, 1, 1), Decimal("-1000")),
            (date(2021, 1, 1), Decimal("1100")),
        ]

        exceptions = [OverflowError, ZeroDivisionError, ValueError]
        for exc in exceptions:
            with self.subTest(exception=exc):
                with patch("builtins.abs", side_effect=exc):
                    result = calculate_xirr(cash_flows)
                    self.assertIsNone(result)

    def test_xnpv_derivative_zero(self):
        """Test the edge case where f_prime could be zero."""
        cash_flows = [
            (date(2021, 1, 1), Decimal("-100")),
            (date(2021, 1, 1), Decimal("100")),
        ]
        self.assertEqual(calculate_xirr(cash_flows), 0.0)

    def test_calculate_math_xirr_fallback_guess(self):
        """Test _calculate_math_xirr fallback paths for initial guess."""
        from portfolio.services import _calculate_math_xirr

        # Test when days = 0
        cash_flows_same_day = [
            (date(2020, 1, 1), Decimal("-100")),
            (date(2020, 1, 1), Decimal("150")),
        ]
        self.assertIsNone(_calculate_math_xirr(cash_flows_same_day))

        # Test when total_in = 0
        cash_flows_no_in = [
            (date(2020, 1, 1), Decimal("100")),
            (date(2021, 1, 1), Decimal("200")),
        ]
        self.assertIsNone(_calculate_math_xirr(cash_flows_no_in))

        # Test when total_out = 0
        cash_flows_no_out = [
            (date(2020, 1, 1), Decimal("-100")),
            (date(2021, 1, 1), Decimal("-200")),
        ]
        self.assertIsNone(_calculate_math_xirr(cash_flows_no_out))


class FetchYahooFinancePriceTests(TestCase):
    def test_empty_symbol(self):
        """Test with empty symbol."""
        self.assertIsNone(fetch_yahoo_finance_price(""))

    @patch("portfolio.services._get_ticker")
    @patch("portfolio.services._get_price")
    @patch("portfolio.services._safe_decimal")
    def test_no_date_success(self, mock_safe_decimal, mock_get_price, mock_get_ticker):
        """Test fetching current price successfully."""
        mock_ticker = MagicMock()
        mock_get_ticker.return_value = mock_ticker
        mock_get_price.return_value = 150.5
        mock_safe_decimal.return_value = Decimal("150.5")

        price = fetch_yahoo_finance_price("AAPL")

        self.assertEqual(price, Decimal("150.5"))
        mock_get_ticker.assert_called_once_with("AAPL")
        mock_get_price.assert_called_once_with(mock_ticker)
        mock_safe_decimal.assert_called_once_with(150.5)

    @patch("portfolio.services._get_ticker")
    def test_no_date_ticker_none(self, mock_get_ticker):
        """Test when ticker initialization fails."""
        mock_get_ticker.return_value = None

        self.assertIsNone(fetch_yahoo_finance_price("AAPL"))
        mock_get_ticker.assert_called_once_with("AAPL")

    @patch("portfolio.services._get_ticker")
    @patch("portfolio.services._get_price")
    def test_no_date_price_none(self, mock_get_price, mock_get_ticker):
        """Test when price lookup fails."""
        mock_ticker = MagicMock()
        mock_get_ticker.return_value = mock_ticker
        mock_get_price.return_value = None

        self.assertIsNone(fetch_yahoo_finance_price("AAPL"))
        mock_get_ticker.assert_called_once_with("AAPL")
        mock_get_price.assert_called_once_with(mock_ticker)

    @patch("portfolio.services._get_ticker")
    @patch("portfolio.services._get_history")
    @patch("portfolio.services._safe_decimal")
    def test_with_date_success(
        self, mock_safe_decimal, mock_get_history, mock_get_ticker
    ):
        """Test fetching price for a specific date successfully."""
        mock_ticker = MagicMock()
        mock_get_ticker.return_value = mock_ticker

        d = date(2023, 10, 1)
        mock_df = pd.DataFrame(
            {"Close": [149.0, 150.0]},
            index=pd.DatetimeIndex(["2023-09-30", "2023-10-01"]),
        )
        mock_get_history.return_value = mock_df
        mock_safe_decimal.return_value = Decimal("150.0")

        price = fetch_yahoo_finance_price("AAPL", price_date=d)

        self.assertEqual(price, Decimal("150.0"))
        mock_get_ticker.assert_called_once_with("AAPL")
        mock_safe_decimal.assert_called_once_with(150.0)

    @patch("portfolio.services._get_ticker")
    def test_with_date_ticker_none(self, mock_get_ticker):
        """Test fetching price with date but ticker is None."""
        mock_get_ticker.return_value = None
        d = date(2023, 10, 1)

        self.assertIsNone(fetch_yahoo_finance_price("AAPL", price_date=d))
        mock_get_ticker.assert_called_once_with("AAPL")

    @patch("portfolio.services._get_ticker")
    @patch("portfolio.services._get_history")
    def test_with_date_history_none(self, mock_get_history, mock_get_ticker):
        """Test fetching price with date but history returns None."""
        mock_ticker = MagicMock()
        mock_get_ticker.return_value = mock_ticker
        mock_get_history.return_value = None
        d = date(2023, 10, 1)

        self.assertIsNone(fetch_yahoo_finance_price("AAPL", price_date=d))

    @patch("portfolio.services._get_ticker")
    @patch("portfolio.services._get_history")
    def test_with_date_history_empty(self, mock_get_history, mock_get_ticker):
        """Test fetching price with date but history is empty initially."""
        mock_ticker = MagicMock()
        mock_get_ticker.return_value = mock_ticker
        mock_get_history.return_value = pd.DataFrame()
        d = date(2023, 10, 1)

        self.assertIsNone(fetch_yahoo_finance_price("AAPL", price_date=d))

    @patch("portfolio.services._get_ticker")
    @patch("portfolio.services._get_history")
    def test_with_date_history_filtered_empty(self, mock_get_history, mock_get_ticker):
        """Test fetching price with date but history is empty after date filtering."""
        mock_ticker = MagicMock()
        mock_get_ticker.return_value = mock_ticker

        d = date(2023, 10, 1)
        mock_df = pd.DataFrame(
            {"Close": [149.0, 150.0]},
            index=pd.DatetimeIndex(["2023-10-02", "2023-10-03"]),
        )
        mock_get_history.return_value = mock_df

        self.assertIsNone(fetch_yahoo_finance_price("AAPL", price_date=d))


class FetchYahooFinancePricesBulkTests(TestCase):
    def test_empty_symbols(self):
        self.assertEqual(fetch_yahoo_finance_prices_bulk([]), {})

    def test_only_empty_symbols(self):
        self.assertEqual(fetch_yahoo_finance_prices_bulk(["", None]), {})

    @patch("portfolio.services.logger.exception")
    @patch("portfolio.services.yf.download")
    def test_yf_download_exception(self, mock_download, mock_logger_exception):
        import requests

        mock_download.side_effect = requests.RequestException("API error")
        self.assertEqual(fetch_yahoo_finance_prices_bulk(["AAPL"]), {})
        mock_logger_exception.assert_called_once_with(
            "Yahoo Finance bulk download failed for symbols: %s", ["AAPL"]
        )

    @patch("portfolio.services.yf.download")
    def test_no_date_success(self, mock_download):
        from decimal import Decimal

        import pandas as pd

        mock_df = pd.DataFrame(
            {"Close": [150.5, 151.0]},
            index=pd.DatetimeIndex(["2023-10-01", "2023-10-02"]),
        )
        mock_download.return_value = mock_df

        with patch("portfolio.services._safe_decimal") as mock_extract:
            mock_extract.return_value = Decimal("151.0")
            result = fetch_yahoo_finance_prices_bulk(["AAPL"])
            self.assertEqual(result, {"AAPL": Decimal("151.0")})
            mock_extract.assert_called_once()

    @patch("portfolio.services.yf.download")
    def test_deduplicates_symbols_before_download(self, mock_download):
        import pandas as pd

        mock_download.return_value = pd.DataFrame()

        fetch_yahoo_finance_prices_bulk(["AAPL", "AAPL", "MSFT", ""])

        args, _ = mock_download.call_args
        self.assertEqual(args[0], ["AAPL", "MSFT"])

    @patch("portfolio.services.yf.download")
    def test_with_date_success(self, mock_download):
        from datetime import date
        from decimal import Decimal

        import pandas as pd

        d = date(2023, 10, 2)
        mock_df = pd.DataFrame(
            {"Close": [150.5, 151.0, 152.0]},
            index=pd.DatetimeIndex(["2023-10-01", "2023-10-02", "2023-10-03"]),
        )
        mock_download.return_value = mock_df

        with patch("portfolio.services._safe_decimal") as mock_extract:
            mock_extract.return_value = Decimal("151.0")
            result = fetch_yahoo_finance_prices_bulk(["AAPL"], price_date=d)
            self.assertEqual(result, {"AAPL": Decimal("151.0")})
            mock_extract.assert_called_once()

    @patch("portfolio.services.yf.download")
    def test_data_is_empty(self, mock_download):
        import pandas as pd

        mock_download.return_value = pd.DataFrame()
        self.assertEqual(fetch_yahoo_finance_prices_bulk(["AAPL"]), {})

    @patch("portfolio.services.yf.download")
    def test_close_not_in_data(self, mock_download):
        import pandas as pd

        mock_download.return_value = pd.DataFrame({"Open": [150.0]})
        self.assertEqual(fetch_yahoo_finance_prices_bulk(["AAPL"]), {})

    @patch("portfolio.services.yf.download")
    def test_with_date_filtered_empty(self, mock_download):
        from datetime import date

        import pandas as pd

        d = date(2023, 10, 1)
        mock_df = pd.DataFrame(
            {"Close": [150.5, 151.0]},
            index=pd.DatetimeIndex(["2023-10-02", "2023-10-03"]),
        )
        mock_download.return_value = mock_df
        self.assertEqual(fetch_yahoo_finance_prices_bulk(["AAPL"], price_date=d), {})

    @patch("portfolio.services.logger.exception")
    @patch("portfolio.services.yf.download")
    def test_individual_symbol_exception_continues(
        self, mock_download, mock_logger_exception
    ):
        from decimal import Decimal

        import pandas as pd

        mock_df = pd.DataFrame(
            {"Close": [150.0]},
            index=pd.DatetimeIndex(["2023-10-02"]),
        )
        mock_download.return_value = mock_df

        with patch("portfolio.services._safe_decimal") as mock_extract:

            def extract_side_effect(price):
                if price == 150.0:
                    raise Exception("Extraction failed")
                return Decimal("200.0") if price == 200.0 else Decimal("150.0")

            mock_extract.side_effect = extract_side_effect

            import pandas as pd

            mock_df = pd.DataFrame(
                {("Close", "AAPL"): [150.0], ("Close", "MSFT"): [200.0]},
                index=pd.DatetimeIndex(["2023-10-02"]),
            )
            mock_download.return_value = mock_df

            result = fetch_yahoo_finance_prices_bulk(["AAPL", "MSFT"])
            self.assertEqual(result, {"MSFT": Decimal("200.0")})
            mock_logger_exception.assert_called_once_with(
                "Failed to parse price for %s", "AAPL"
            )


class YahooFinanceHelperTests(TestCase):
    def setUp(self):
        super().setUp()
        import logging

        self.services_logger = logging.getLogger("portfolio.services")
        patcher_err = patch.object(self.services_logger, "error")
        patcher_exc = patch.object(self.services_logger, "exception")
        self.mock_logger_error = patcher_err.start()
        self.mock_logger_exception = patcher_exc.start()
        self.addCleanup(patcher_err.stop)
        self.addCleanup(patcher_exc.stop)

    @patch("portfolio.services.yf.Ticker")
    def test_get_ticker_returns_ticker_instance(self, mock_ticker_cls):
        mock_ticker = MagicMock()
        mock_ticker_cls.return_value = mock_ticker

        result = _get_ticker("AAPL")

        self.assertIs(result, mock_ticker)
        mock_ticker_cls.assert_called_once_with("AAPL")

    @patch("portfolio.services.yf.Ticker")
    def test_get_ticker_returns_none_on_exception(self, mock_ticker_cls):
        mock_ticker_cls.side_effect = RuntimeError("boom")

        self.assertIsNone(_get_ticker("AAPL"))

    def test_get_history_requests_daily_interval(self):
        ticker = MagicMock()
        ticker.history.return_value = "history-data"
        start = date(2024, 1, 1)
        end = date(2024, 1, 10)

        result = _get_history(ticker, start=start, end=end)

        self.assertEqual(result, "history-data")
        ticker.history.assert_called_once_with(start=start, end=end, interval="1d")

    def test_get_history_returns_none_on_exception(self):
        ticker = MagicMock()
        ticker.history.side_effect = RuntimeError("history failed")

        result = _get_history(ticker, start=date(2024, 1, 1), end=date(2024, 1, 10))

        self.assertIsNone(result)

    def test_get_price_prefers_info_regular_market_price(self):
        class InfoOnlyTicker:
            info = {
                "regularMarketPrice": 123.45,
                "currentPrice": 999.99,
                "previousClose": 100.0,
            }

            @property
            def fast_info(self):
                raise AssertionError("fast_info should not be accessed")

        result = _get_price(InfoOnlyTicker())

        self.assertEqual(result, 123.45)

    def test_get_price_falls_back_to_current_price(self):
        ticker = MagicMock()
        ticker.info = {
            "regularMarketPrice": None,
            "currentPrice": 456.78,
            "previousClose": 400.0,
        }

        result = _get_price(ticker)

        self.assertEqual(result, 456.78)

    def test_get_price_falls_back_to_previous_close(self):
        ticker = MagicMock()
        ticker.info = {
            "regularMarketPrice": None,
            "currentPrice": None,
            "previousClose": 321.0,
        }

        result = _get_price(ticker)

        self.assertEqual(result, 321.0)

    def test_get_price_returns_none_when_info_empty_or_missing_price(self):
        for info_payload in ({}, None, {"regularMarketPrice": None}):
            with self.subTest(info=info_payload):
                ticker = MagicMock()
                ticker.info = info_payload

                result = _get_price(ticker)

                self.assertIsNone(result)

    def test_get_price_returns_none_on_exception(self):
        class BrokenTicker:
            @property
            def info(self):
                raise RuntimeError("info failed")

        result = _get_price(BrokenTicker())

        self.assertIsNone(result)


class FetchMultipleFXRatesBulkTests(TestCase):
    def test_empty_pairs_by_date(self):
        self.assertEqual(fetch_multiple_fx_rates_bulk({}), {})

    def test_only_identical_pairs(self):
        pairs_by_date = {
            date(2023, 1, 1): {("USD", "USD")},
            None: {("TRY", "TRY")},
        }
        result = fetch_multiple_fx_rates_bulk(pairs_by_date)
        self.assertEqual(
            result,
            {
                ("USD", "USD", date(2023, 1, 1)): Decimal("1"),
                ("TRY", "TRY", None): Decimal("1"),
            },
        )

    @patch("portfolio.services.yf.download")
    def test_empty_valid_dates(self, mock_download):
        from datetime import timedelta

        mock_download.return_value = pd.DataFrame()
        pairs_by_date = {None: {("USD", "TRY")}}

        result = fetch_multiple_fx_rates_bulk(pairs_by_date)

        expected_start = date.today() - timedelta(days=5)
        expected_end = date.today() + timedelta(days=1)
        mock_download.assert_called_once_with(
            ["USDTRY=X"],
            start=expected_start,
            end=expected_end,
            progress=False,
            interval="1d",
            timeout=YF_API_TIMEOUT,
        )
        self.assertEqual(result, {})

    @patch("portfolio.services.logger.exception")
    @patch("portfolio.services.yf.download")
    def test_yf_download_exception(self, mock_download, mock_logger_exception):
        import requests

        mock_download.side_effect = requests.RequestException("Download failed")
        pairs_by_date = {date(2023, 1, 1): {("USD", "TRY")}}
        self.assertEqual(fetch_multiple_fx_rates_bulk(pairs_by_date), {})
        mock_logger_exception.assert_called_once_with(
            "Yahoo Finance multiple bulk download failed for symbols: %s", ["USDTRY=X"]
        )

    @patch("portfolio.services.yf.download")
    def test_yf_download_empty_dataframe(self, mock_download):
        mock_download.return_value = pd.DataFrame()
        pairs_by_date = {date(2023, 1, 1): {("USD", "TRY")}}
        self.assertEqual(fetch_multiple_fx_rates_bulk(pairs_by_date), {})

    @patch("portfolio.services.logger.exception")
    @patch("portfolio.services.yf.download")
    @patch("portfolio.services._safe_decimal")
    def test_extract_price_from_close_data_exception(
        self, mock_extract, mock_download, mock_logger_exception
    ):
        """Test exception handling specifically from _safe_decimal."""
        import pandas as pd

        mock_df = pd.DataFrame(
            {"Close": [30.0, 31.0]},
            index=pd.DatetimeIndex(["2023-10-01", "2023-10-02"]),
        )
        mock_download.return_value = mock_df

        mock_extract.side_effect = Exception("Extraction error")

        d = date(2023, 10, 2)
        pairs_by_date = {d: {("USD", "TRY")}}
        result = fetch_multiple_fx_rates_bulk(pairs_by_date)

        self.assertEqual(result, {})
        mock_logger_exception.assert_called_once_with(
            "Failed to parse FX rate for %s on %s", "USDTRY=X", d
        )

    @patch("portfolio.services.logger.exception")
    @patch("portfolio.services.yf.download")
    @patch("portfolio.services._safe_decimal")
    def test_individual_symbol_exception_continues(
        self, mock_extract, mock_download, mock_logger_exception
    ):
        """Test that if one symbol raises an exception, the loop continues and parses others."""
        import pandas as pd

        mock_df = pd.DataFrame(
            {("Close", "USDTRY=X"): [30.0, 31.0], ("Close", "EURTRY=X"): [34.0, 35.0]},
            index=pd.DatetimeIndex(["2023-10-01", "2023-10-02"]),
        )
        mock_download.return_value = mock_df

        def extract_side_effect(price):
            if price == 31.0:
                raise Exception("Extraction error for USDTRY=X")
            return Decimal("35.0")

        mock_extract.side_effect = extract_side_effect

        d = date(2023, 10, 2)
        pairs_by_date = {d: {("USD", "TRY"), ("EUR", "TRY")}}
        result = fetch_multiple_fx_rates_bulk(pairs_by_date)

        # Expected: EURTRY succeeds, USDTRY fails and is not in results
        self.assertEqual(result.get(("EUR", "TRY", d)), Decimal("35.0"))
        self.assertNotIn(("USD", "TRY", d), result)

        mock_logger_exception.assert_called_once_with(
            "Failed to parse FX rate for %s on %s", "USDTRY=X", d
        )

    @patch("portfolio.services.yf.download")
    @patch("portfolio.services._safe_decimal")
    def test_single_series_parsing(self, mock_safe_decimal, mock_download):
        mock_df = pd.DataFrame(
            {"Close": [30.0, 31.0]},
            index=pd.DatetimeIndex(["2023-10-01", "2023-10-02"]),
        )
        mock_download.return_value = mock_df
        mock_safe_decimal.return_value = Decimal("31.0")

        d = date(2023, 10, 2)
        pairs_by_date = {d: {("USD", "TRY"), ("TRY", "TRY")}}
        result = fetch_multiple_fx_rates_bulk(pairs_by_date)

        self.assertEqual(result.get(("USD", "TRY", d)), Decimal("31.0"))
        self.assertEqual(result.get(("TRY", "TRY", d)), Decimal("1"))
        mock_safe_decimal.assert_called_once_with(31.0)


class FetchFXRatesBulkTests(TestCase):
    def test_empty_currency_pairs(self):
        self.assertEqual(fetch_fx_rates_bulk([]), {})

    def test_only_identical_pairs(self):
        pairs = [("USD", "USD"), ("TRY", "TRY")]
        result = fetch_fx_rates_bulk(pairs)
        self.assertEqual(
            result, {("USD", "USD"): Decimal("1"), ("TRY", "TRY"): Decimal("1")}
        )

    @patch("portfolio.services.logger.exception")
    @patch("portfolio.services.yf.download")
    def test_yf_download_exception(self, mock_download, mock_logger_exception):
        import requests

        mock_download.side_effect = requests.RequestException("Download failed")
        pairs = [("USD", "TRY")]
        self.assertEqual(fetch_fx_rates_bulk(pairs), {})
        mock_logger_exception.assert_called_once_with(
            "Yahoo Finance bulk download failed for symbols: %s", ["USDTRY=X"]
        )

    @patch("portfolio.services.yf.download")
    def test_yf_download_empty_dataframe(self, mock_download):
        mock_download.return_value = pd.DataFrame()
        pairs = [("USD", "TRY")]
        self.assertEqual(fetch_fx_rates_bulk(pairs), {})

    @patch("portfolio.services.yf.download")
    def test_deduplicates_currency_pairs_before_download(self, mock_download):
        mock_download.return_value = pd.DataFrame()

        fetch_fx_rates_bulk([("USD", "TRY"), ("USD", "TRY"), ("EUR", "TRY")])

        args, _ = mock_download.call_args
        self.assertEqual(args[0], ["USDTRY=X", "EURTRY=X"])

    @patch("portfolio.services.yf.download")
    @patch("portfolio.services._safe_decimal")
    def test_single_series_parsing(self, mock_safe_decimal, mock_download):
        mock_df = pd.DataFrame(
            {"Close": [30.0, 31.0]},
            index=pd.DatetimeIndex(["2023-10-01", "2023-10-02"]),
        )
        mock_download.return_value = mock_df
        mock_safe_decimal.return_value = Decimal("31.0")

        pairs = [("USD", "TRY"), ("TRY", "TRY")]
        d = date(2023, 10, 2)
        result = fetch_fx_rates_bulk(pairs, rate_date=d)

        self.assertEqual(result.get(("USD", "TRY")), Decimal("31.0"))
        self.assertEqual(result.get(("TRY", "TRY")), Decimal("1"))
        mock_safe_decimal.assert_called_once_with(31.0)

    @patch("portfolio.services.yf.download")
    @patch("portfolio.services._safe_decimal")
    def test_single_symbol_multiindex_close_parsing(
        self, mock_safe_decimal, mock_download
    ):
        mock_df = pd.DataFrame(
            {"USDTRY=X": [30.0, 31.0]},
            index=pd.DatetimeIndex(["2023-10-01", "2023-10-02"]),
        )
        mock_df = pd.concat([mock_df], axis=1, keys=["Close"])
        mock_download.return_value = mock_df
        mock_safe_decimal.return_value = Decimal("31.0")

        result = fetch_fx_rates_bulk([("USD", "TRY")], rate_date=date(2023, 10, 2))

        self.assertEqual(result.get(("USD", "TRY")), Decimal("31.0"))
        mock_safe_decimal.assert_called_once_with(31.0)

    @patch("portfolio.services.yf.download")
    @patch("portfolio.services._safe_decimal")
    def test_multi_index_dataframe_parsing(self, mock_safe_decimal, mock_download):
        data = {
            "USDTRY=X": [30.0, 31.0],
            "EURTRY=X": [32.0, 33.0],
        }
        mock_df = pd.DataFrame(
            data, index=pd.DatetimeIndex(["2023-10-01", "2023-10-02"])
        )
        mock_df = pd.concat([mock_df], axis=1, keys=["Close"])
        mock_download.return_value = mock_df

        mock_safe_decimal.side_effect = [Decimal("31.0"), Decimal("33.0")]

        pairs = [("USD", "TRY"), ("EUR", "TRY")]
        d = date(2023, 10, 2)
        result = fetch_fx_rates_bulk(pairs, rate_date=d)

        self.assertEqual(result.get(("USD", "TRY")), Decimal("31.0"))
        self.assertEqual(result.get(("EUR", "TRY")), Decimal("33.0"))

    @patch("portfolio.services.yf.download")
    def test_yf_download_empty_after_date_filter(self, mock_download):
        """Test returning empty dictionary when DataFrame is empty after date filtering."""
        mock_df = pd.DataFrame(
            {"Close": [30.0, 31.0]},
            index=pd.DatetimeIndex(["2023-10-03", "2023-10-04"]),
        )
        mock_download.return_value = mock_df

        pairs = [("USD", "TRY")]
        d = date(2023, 10, 2)
        self.assertEqual(fetch_fx_rates_bulk(pairs, rate_date=d), {})

    @patch("portfolio.services.yf.download")
    def test_no_close_column_in_data(self, mock_download):
        """Test returning empty dictionary when 'Close' is not present in data."""
        mock_df = pd.DataFrame(
            {"Open": [30.0, 31.0]},
            index=pd.DatetimeIndex(["2023-10-01", "2023-10-02"]),
        )
        mock_download.return_value = mock_df

        pairs = [("USD", "TRY")]
        self.assertEqual(fetch_fx_rates_bulk(pairs), {})

    @patch("portfolio.services.logger.exception")
    @patch("portfolio.services.yf.download")
    def test_multi_symbol_missing_from_close_data(
        self, mock_download, mock_logger_exception
    ):
        """Test when multiple pairs requested but one is missing from 'Close' data."""
        data = {
            "USDTRY=X": [30.0, 31.0],
        }
        mock_df = pd.DataFrame(
            data, index=pd.DatetimeIndex(["2023-10-01", "2023-10-02"])
        )
        mock_df = pd.concat([mock_df], axis=1, keys=["Close"])
        mock_download.return_value = mock_df

        pairs = [("USD", "TRY"), ("EUR", "TRY")]
        result = fetch_fx_rates_bulk(pairs)

        self.assertIn(("USD", "TRY"), result)
        self.assertNotIn(("EUR", "TRY"), result)

    @patch("portfolio.services.yf.download")
    def test_series_empty_after_dropna(self, mock_download):
        """Test when series becomes empty after dropna()."""
        mock_df = pd.DataFrame(
            {"Close": [float("nan"), float("nan")]},
            index=pd.DatetimeIndex(["2023-10-01", "2023-10-02"]),
        )
        mock_download.return_value = mock_df

        pairs = [("USD", "TRY")]
        self.assertEqual(fetch_fx_rates_bulk(pairs), {})

    @patch("portfolio.services.yf.download")
    @patch("portfolio.services._safe_decimal")
    def test_parse_fx_rate_exception(self, mock_safe_decimal, mock_download):
        """Test handling of exception during single symbol parsing."""
        mock_df = pd.DataFrame(
            {"Close": [30.0, 31.0]},
            index=pd.DatetimeIndex(["2023-10-01", "2023-10-02"]),
        )
        mock_download.return_value = mock_df
        mock_safe_decimal.side_effect = Exception("Parsing error")

        pairs = [("USD", "TRY")]

        with patch("portfolio.services.logger") as mock_logger:
            result = fetch_fx_rates_bulk(pairs)

        self.assertEqual(result, {})
        mock_logger.exception.assert_called_once()

    @patch("portfolio.services.logger.exception")
    @patch("portfolio.services.yf.download")
    @patch("portfolio.services._safe_decimal")
    def test_extract_price_from_close_data_exception(
        self, mock_extract, mock_download, mock_logger_exception
    ):
        """Test exception handling specifically from _safe_decimal."""
        import pandas as pd

        mock_df = pd.DataFrame(
            {("Close", "USDTRY=X"): [31.0]},
            index=pd.DatetimeIndex(["2023-10-02"]),
        )
        mock_download.return_value = mock_df

        mock_extract.side_effect = Exception("Extraction error")

        pairs = [("USD", "TRY")]
        result = fetch_fx_rates_bulk(pairs)

        self.assertEqual(result, {})
        mock_logger_exception.assert_called_once_with(
            "Failed to parse FX rate for %s", "USDTRY=X"
        )

    @patch("portfolio.services.logger.exception")
    @patch("portfolio.services.yf.download")
    @patch("portfolio.services._safe_decimal")
    def test_individual_symbol_exception_continues(
        self, mock_extract, mock_download, mock_logger_exception
    ):
        """Test that if one symbol raises an exception, the loop continues and parses others."""
        import pandas as pd

        mock_df = pd.DataFrame(
            {("Close", "USDTRY=X"): [31.0], ("Close", "EURTRY=X"): [32.0]},
            index=pd.DatetimeIndex(["2023-10-02"]),
        )
        mock_download.return_value = mock_df

        def extract_side_effect(price):
            if price == 31.0:
                raise Exception("Simulated data parsing error")
            return Decimal("32.0")

        mock_extract.side_effect = extract_side_effect

        pairs = [("USD", "TRY"), ("EUR", "TRY")]
        result = fetch_fx_rates_bulk(pairs)

        self.assertEqual(result, {("EUR", "TRY"): Decimal("32.0")})
        mock_logger_exception.assert_called_once_with(
            "Failed to parse FX rate for %s", "USDTRY=X"
        )


class FetchFXRateTests(TestCase):
    def test_empty_currencies(self):
        """Test with empty base or target currency."""
        self.assertIsNone(fetch_fx_rate("", "USD"))
        self.assertIsNone(fetch_fx_rate("EUR", ""))
        self.assertIsNone(fetch_fx_rate("", ""))

    def test_same_currencies(self):
        """Test when base and target currency are the same."""
        self.assertEqual(fetch_fx_rate("TRY", "TRY"), Decimal("1"))
        self.assertEqual(fetch_fx_rate("USD", "USD"), Decimal("1"))

    @patch("portfolio.services._get_ticker")
    @patch("portfolio.services._get_price")
    @patch("portfolio.services._safe_decimal")
    def test_no_date_success(self, mock_safe_decimal, mock_get_price, mock_get_ticker):
        """Test fetching current rate successfully."""
        mock_ticker = MagicMock()
        mock_get_ticker.return_value = mock_ticker
        mock_get_price.return_value = 1.05
        mock_safe_decimal.return_value = Decimal("1.05")

        rate = fetch_fx_rate("EUR", "USD")

        self.assertEqual(rate, Decimal("1.05"))
        mock_get_ticker.assert_called_once_with("EURUSD=X")
        mock_get_price.assert_called_once_with(mock_ticker)
        mock_safe_decimal.assert_called_once_with(1.05)

    @patch("portfolio.services._get_ticker")
    def test_no_date_ticker_none(self, mock_get_ticker):
        """Test when ticker initialization fails."""
        mock_get_ticker.return_value = None

        self.assertIsNone(fetch_fx_rate("EUR", "USD"))
        mock_get_ticker.assert_called_once_with("EURUSD=X")

    @patch("portfolio.services._get_ticker")
    @patch("portfolio.services._get_price")
    def test_no_date_price_none(self, mock_get_price, mock_get_ticker):
        """Test when price lookup fails."""
        mock_ticker = MagicMock()
        mock_get_ticker.return_value = mock_ticker
        mock_get_price.return_value = None

        self.assertIsNone(fetch_fx_rate("EUR", "USD"))
        mock_get_ticker.assert_called_once_with("EURUSD=X")
        mock_get_price.assert_called_once_with(mock_ticker)

    @patch("portfolio.services._get_ticker")
    @patch("portfolio.services._get_history")
    @patch("portfolio.services._safe_decimal")
    def test_with_date_success(
        self, mock_safe_decimal, mock_get_history, mock_get_ticker
    ):
        """Test fetching rate for a specific date successfully."""
        mock_ticker = MagicMock()
        mock_get_ticker.return_value = mock_ticker

        d = date(2023, 10, 1)
        mock_df = pd.DataFrame(
            {"Close": [1.02, 1.03]},
            index=pd.DatetimeIndex(["2023-09-30", "2023-10-01"]),
        )
        mock_get_history.return_value = mock_df
        mock_safe_decimal.return_value = Decimal("1.03")

        rate = fetch_fx_rate("EUR", "USD", rate_date=d)

        self.assertEqual(rate, Decimal("1.03"))
        mock_get_ticker.assert_called_once_with("EURUSD=X")
        mock_safe_decimal.assert_called_once_with(1.03)

    @patch("portfolio.services._get_ticker")
    def test_with_date_ticker_none(self, mock_get_ticker):
        """Test fetching rate with date but ticker is None."""
        mock_get_ticker.return_value = None
        d = date(2023, 10, 1)

        self.assertIsNone(fetch_fx_rate("EUR", "USD", rate_date=d))
        mock_get_ticker.assert_called_once_with("EURUSD=X")

    @patch("portfolio.services._get_ticker")
    @patch("portfolio.services._get_history")
    def test_with_date_history_none(self, mock_get_history, mock_get_ticker):
        """Test fetching rate with date but history returns None."""
        mock_ticker = MagicMock()
        mock_get_ticker.return_value = mock_ticker
        mock_get_history.return_value = None
        d = date(2023, 10, 1)

        self.assertIsNone(fetch_fx_rate("EUR", "USD", rate_date=d))

    @patch("portfolio.services._get_ticker")
    @patch("portfolio.services._get_history")
    def test_with_date_history_empty(self, mock_get_history, mock_get_ticker):
        """Test fetching rate with date but history is empty initially."""
        mock_ticker = MagicMock()
        mock_get_ticker.return_value = mock_ticker
        mock_get_history.return_value = pd.DataFrame()
        d = date(2023, 10, 1)

        self.assertIsNone(fetch_fx_rate("EUR", "USD", rate_date=d))

    @patch("portfolio.services._get_ticker")
    @patch("portfolio.services._get_history")
    def test_with_date_history_filtered_empty(self, mock_get_history, mock_get_ticker):
        """Test fetching rate with date but history is empty after date filtering."""
        mock_ticker = MagicMock()
        mock_get_ticker.return_value = mock_ticker

        d = date(2023, 10, 1)
        mock_df = pd.DataFrame(
            {"Close": [1.02, 1.03]},
            index=pd.DatetimeIndex(["2023-10-02", "2023-10-03"]),
        )
        mock_get_history.return_value = mock_df

        self.assertIsNone(fetch_fx_rate("EUR", "USD", rate_date=d))
