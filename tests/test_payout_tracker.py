# SPDX-License-Identifier: MIT
"""Unit tests for payout_tracker network handling and formatting."""

import pathlib
import sys
from unittest.mock import MagicMock, patch

import requests

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from concierge import payout_tracker

LIVE_NODE_HISTORY_PAYLOAD = {
    "miner_id": "stmr",
    "ok": True,
    "total": 4,
    "transactions": [
        {
            "amount": 12.0,
            "epoch": 32983,
            "from": "founder_team_bounty",
            "memo": "admin_transfer",
            "reason": "transfer_in:founder_team_bounty:dde21dc9c56167093b1adcc5b3d6b2b8",
            "status": "confirmed",
            "timestamp": 1784585686,
            "tx_hash": "dde21dc9c56167093b1adcc5b3d6b2b8",
            "type": "transfer_in",
        },
        {
            "amount": 20.0,
            "epoch": 55332,
            "memo": "bounty payout",
            "reason": "transfer_out:RTCc9aaefa30e5f78deb0b5e712bbd630cff04b597c:4449822f",
            "status": "confirmed",
            "timestamp": 1797993601,
            "to": "RTCc9aaefa30e5f78deb0b5e712bbd630cff04b597c",
            "tx_hash": "4449822f4f58e864f9b19b0bce07b8f0",
            "type": "transfer_out",
        },
        {
            "amount": 0.5,
            "epoch": 374,
            "reason": "welcome_bonus:0.5_rtc",
            "timestamp": 1797032309,
            "tx_hash": None,
            "type": "ledger",
        },
    ],
}


def _response(status_code=200, payload=None):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = payload if payload is not None else []
    resp.raise_for_status.side_effect = (
        requests.HTTPError("bad status") if status_code >= 400 else None
    )
    return resp


class TestCheckPending:
    @patch("concierge.payout_tracker.requests.get")
    def test_pending_accepts_list_payload(self, mock_get):
        mock_get.return_value = _response(payload=[{"amount_rtc": 2}])

        result = payout_tracker.check_pending("alice", node_url="https://node/")

        assert result == [{"amount_rtc": 2}]
        mock_get.assert_called_once_with(
            "https://node/wallet/pending",
            params={"miner_id": "alice"},
            timeout=15,
            verify=False,
        )

    @patch("concierge.payout_tracker.requests.get")
    def test_pending_accepts_wrapped_payload(self, mock_get):
        mock_get.return_value = _response(payload={"pending": [{"id": "p1"}]})

        assert payout_tracker.check_pending("alice", node_url="https://node") == [
            {"id": "p1"}
        ]

    @patch("concierge.payout_tracker.requests.get")
    def test_pending_404_returns_empty_list(self, mock_get):
        mock_get.return_value = _response(status_code=404, payload={"error": "missing"})

        assert payout_tracker.check_pending("alice", node_url="https://node") == []

    @patch("concierge.payout_tracker.requests.get")
    def test_pending_network_error_returns_empty_list(self, mock_get):
        mock_get.side_effect = requests.RequestException("connection failed")

        assert payout_tracker.check_pending("alice", node_url="https://node") == []

    @patch("concierge.payout_tracker.requests.get")
    def test_pending_invalid_json_returns_empty_list(self, mock_get):
        resp = _response(status_code=200)
        resp.json.side_effect = ValueError("not json")
        mock_get.return_value = resp

        assert payout_tracker.check_pending("alice", node_url="https://node") == []


class TestCheckHistory:
    @patch("concierge.payout_tracker.requests.get")
    def test_history_reads_live_node_transactions_key(self, mock_get):
        mock_get.return_value = _response(payload=LIVE_NODE_HISTORY_PAYLOAD)

        result = payout_tracker.check_history("stmr", node_url="https://rustchain.org")

        assert len(result) == 3
        assert result == LIVE_NODE_HISTORY_PAYLOAD["transactions"]
        mock_get.assert_called_once_with(
            "https://rustchain.org/wallet/history",
            params={"miner_id": "stmr"},
            timeout=15,
            verify=False,
        )

    @patch("concierge.payout_tracker.requests.get")
    def test_history_accepts_wrapped_payload(self, mock_get):
        mock_get.return_value = _response(payload={"history": [{"tx": "abc"}]})

        result = payout_tracker.check_history("alice", node_url="https://node")

        assert result == [{"tx": "abc"}]
        mock_get.assert_called_once_with(
            "https://node/wallet/history",
            params={"miner_id": "alice"},
            timeout=15,
            verify=False,
        )

    @patch("concierge.payout_tracker.requests.get")
    def test_history_accepts_list_payload(self, mock_get):
        mock_get.return_value = _response(payload=[{"amount": 5, "from": "pool"}])

        assert payout_tracker.check_history("alice", node_url="https://node") == [
            {"amount": 5, "from": "pool"}
        ]

    @patch("concierge.payout_tracker.requests.get")
    def test_history_404_returns_empty_list(self, mock_get):
        mock_get.return_value = _response(status_code=404, payload={"error": "not found"})

        assert payout_tracker.check_history("alice", node_url="https://node") == []

    @patch("concierge.payout_tracker.requests.get")
    def test_history_unexpected_dict_without_history_returns_empty(self, mock_get):
        mock_get.return_value = _response(payload={"status": "ok"})

        assert payout_tracker.check_history("alice", node_url="https://node") == []

    @patch("concierge.payout_tracker.requests.get")
    def test_history_http_error_returns_empty_list(self, mock_get):
        mock_get.return_value = _response(status_code=500, payload={"error": "boom"})

        assert payout_tracker.check_history("alice", node_url="https://node") == []

    @patch("concierge.payout_tracker.requests.get")
    def test_history_invalid_json_returns_empty_list(self, mock_get):
        resp = _response(status_code=200)
        resp.json.side_effect = ValueError("malformed json")
        mock_get.return_value = resp

        assert payout_tracker.check_history("alice", node_url="https://node") == []


class TestFormatPayoutStatus:
    def test_empty_pending_and_history_show_none_markers(self):
        output = payout_tracker.format_payout_status([], [])

        assert "-- Pending Transfers --" in output
        assert "-- Recent History --" in output
        assert output.count("(none)") == 2

    def test_formats_pending_and_history_items_with_optional_timestamps(self):
        output = payout_tracker.format_payout_status(
            [{"amount_rtc": 3.5, "memo": "bounty", "created_at": "2026-05-12"}],
            [
                {
                    "amount_rtc": 2,
                    "from": "treasury",
                    "to": "alice",
                    "timestamp": "2026-05-13",
                }
            ],
        )

        assert "3.5 RTC  memo: bounty  (2026-05-12)" in output
        assert "2 RTC  treasury -> alice  (2026-05-13)" in output

    def test_formats_live_node_transfer_in_out_and_ledger_without_placeholders(self):
        output = payout_tracker.format_payout_status(
            [],
            LIVE_NODE_HISTORY_PAYLOAD["transactions"],
        )

        assert "?" not in output
        assert "12.0 RTC  from founder_team_bounty  (1784585686)" in output
        assert (
            "20.0 RTC  to RTCc9aaefa30e5f78deb0b5e712bbd630cff04b597c  (1797993601)"
            in output
        )
        assert "0.5 RTC  [ledger] welcome_bonus:0.5_rtc  (1797032309)" in output

    def test_formats_live_node_items_with_wallet_id_context(self):
        output = payout_tracker.format_payout_status(
            [],
            LIVE_NODE_HISTORY_PAYLOAD["transactions"][:2],
            wallet_id="stmr",
        )

        assert "?" not in output
        assert "12.0 RTC  founder_team_bounty -> stmr  (1784585686)" in output
        assert (
            "20.0 RTC  stmr -> RTCc9aaefa30e5f78deb0b5e712bbd630cff04b597c  (1797993601)"
            in output
        )

    def test_preserves_zero_amount_and_amount_i64_fallback(self):
        output = payout_tracker.format_payout_status(
            [{"amount": 0, "memo": "zero-check"}],
            [{"amount_i64": 2_500_000, "from": "pool", "type": "transfer_in"}],
        )

        assert "0 RTC  memo: zero-check" in output
        assert "2.5 RTC  from pool" in output

    def test_falls_back_to_counterparty_encoded_in_reason(self):
        output = payout_tracker.format_payout_status(
            [],
            [
                {
                    "amount": 10,
                    "reason": "transfer_in:founder_team_bounty:deadbeef",
                    "type": "transfer_in",
                }
            ],
        )

        assert "10 RTC  from founder_team_bounty" in output

    def test_missing_fields_use_question_mark_placeholders(self):
        output = payout_tracker.format_payout_status([{}], [{}])

        assert "? RTC" in output
        assert "? -> ?" in output
