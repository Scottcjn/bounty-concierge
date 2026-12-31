# SPDX-License-Identifier: MIT
"""Payout tracker -- check pending transfers and history against a
RustChain node.
"""

from __future__ import annotations

import requests

from concierge import config


def _clean_str(value: object) -> str:
    """Return a stripped string representation, or empty string when missing."""
    if value is None:
        return ""
    return str(value).strip()


def _extract_amount(item: dict) -> object:
    """Return the RTC amount from a pending or history record, or ``'?'``.

    Supports the live ``/wallet/history`` ``amount`` field, the legacy
    ``amount_rtc`` key, and raw micro-RTC ``amount_i64`` integers.
    """
    for key in ("amount_rtc", "amount"):
        val = item.get(key)
        if val is not None and not isinstance(val, bool):
            return val
    raw_i64 = item.get("amount_i64")
    if isinstance(raw_i64, (int, float)) and not isinstance(raw_i64, bool):
        return raw_i64 / 1_000_000
    return "?"


def _format_history_route(item: dict, wallet_id: str | None = None) -> str:
    """Render transfer direction or ledger source without bogus ``?`` fields."""
    sender = _clean_str(item.get("from"))
    recipient = _clean_str(item.get("to"))
    tx_type = _clean_str(item.get("type")).lower()
    reason = _clean_str(item.get("reason"))
    memo = _clean_str(item.get("memo"))
    owner = _clean_str(wallet_id)

    if not sender and reason.startswith("transfer_in:"):
        parts = reason.split(":")
        if len(parts) >= 2 and parts[1].strip():
            sender = parts[1].strip()
    if not recipient and reason.startswith("transfer_out:"):
        parts = reason.split(":")
        if len(parts) >= 2 and parts[1].strip():
            recipient = parts[1].strip()

    if sender and recipient:
        return f"{sender} -> {recipient}"

    if tx_type == "transfer_in" or (sender and not recipient):
        if owner:
            return f"{sender or '?'} -> {owner}"
        return f"from {sender}" if sender else "transfer_in"

    if tx_type == "transfer_out" or (recipient and not sender):
        if owner:
            return f"{owner} -> {recipient or '?'}"
        return f"to {recipient}" if recipient else "transfer_out"

    detail = reason or memo
    if tx_type and detail:
        return f"[{tx_type}] {detail}"
    if detail:
        return detail
    if tx_type:
        return f"[{tx_type}]"

    return "? -> ?"


def check_pending(wallet_id: str, node_url: str | None = None) -> list[dict]:
    """Return pending transfers for *wallet_id*.

    Queries ``GET {node_url}/wallet/pending?miner_id={wallet_id}``.
    Returns an empty list on 404, malformed JSON, or connection errors.
    """
    base = (node_url or config.RUSTCHAIN_NODE_URL).rstrip("/")
    url = f"{base}/wallet/pending"
    try:
        resp = requests.get(
            url,
            params={"miner_id": wallet_id},
            timeout=15,
            verify=False,  # self-signed cert on node
        )
        if resp.status_code == 404:
            return []
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            pending = data.get("pending")
            return pending if isinstance(pending, list) else []
        return []
    except (requests.RequestException, ValueError):
        return []


def check_history(wallet_id: str, node_url: str | None = None) -> list[dict]:
    """Return recent transfer history for *wallet_id*.

    Queries ``GET {node_url}/wallet/history?miner_id={wallet_id}``.
    Reads ``transactions`` from the live node payload while keeping
    ``history`` as a tolerated fallback alias.
    Returns an empty list on 404, malformed JSON, or connection errors.
    """
    base = (node_url or config.RUSTCHAIN_NODE_URL).rstrip("/")
    url = f"{base}/wallet/history"
    try:
        resp = requests.get(
            url,
            params={"miner_id": wallet_id},
            timeout=15,
            verify=False,
        )
        if resp.status_code == 404:
            return []
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            for key in ("transactions", "history"):
                items = data.get(key)
                if isinstance(items, list):
                    return items
        return []
    except (requests.RequestException, ValueError):
        return []


def format_payout_status(
    pending: list[dict],
    history: list[dict],
    wallet_id: str | None = None,
) -> str:
    """Pretty-print payout status for CLI output.

    Parameters
    ----------
    pending : list[dict]
        Items from :func:`check_pending`.  Accepts ``amount_rtc``, ``amount``,
        or ``amount_i64``, plus optional ``memo`` and ``created_at``.
    history : list[dict]
        Items from :func:`check_history`.  Supports live node records
        (``amount``, ``type``, ``from`` or ``to``, ``reason``, ``timestamp``)
        as well as legacy ``amount_rtc`` / bilateral ``from -> to`` dicts.
    wallet_id : str | None, optional
        Queried wallet identifier, used when present to render full
        ``sender -> wallet_id`` or ``wallet_id -> recipient`` arrows.
    """
    lines: list[str] = []

    # Pending
    lines.append("-- Pending Transfers --")
    if not pending:
        lines.append("  (none)")
    else:
        for item in pending:
            amount = _extract_amount(item)
            memo = _clean_str(item.get("memo"))
            ts = _clean_str(item.get("created_at"))
            entry = f"  {amount} RTC"
            if memo:
                entry += f"  memo: {memo}"
            if ts:
                entry += f"  ({ts})"
            lines.append(entry)

    lines.append("")

    # History
    lines.append("-- Recent History --")
    if not history:
        lines.append("  (none)")
    else:
        for item in history:
            amount = _extract_amount(item)
            route = _format_history_route(item, wallet_id=wallet_id)
            ts = _clean_str(item.get("timestamp"))
            entry = f"  {amount} RTC  {route}"
            if ts:
                entry += f"  ({ts})"
            lines.append(entry)

    return "\n".join(lines)
