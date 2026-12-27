"""Balances read out of M-PESA ecosystem SMS (M-PESA, M-Shwari, KCB, ZIIDI)."""
from __future__ import annotations

from freeda_app.integrations import mpesa_balances


def _accounts(body: str) -> dict[str, str]:
    return {b["account"]: b["balance"] for b in mpesa_balances.parse_balances("MPESA", body)}


def test_wallet_balance_from_a_transaction_sms():
    body = ("UKP2530ANF Confirmed. Ksh525.00 sent to LOKONE 0711850726 on 25/11/26 at "
            "9:50 PM. New M-PESA balance is Ksh115.74.")
    assert _accounts(body) == {"M-PESA": "115.74"}


def test_wallet_and_pochi_in_one_message():
    body = ("UKP2530DQB Confirmed. Your account balance was: M-PESA Account : Ksh73.24 "
            "M-PESA Pochi Account : Ksh0.00 on 25/11/26 at 9:55 PM.")
    assert _accounts(body) == {"M-PESA": "73.24", "M-PESA Pochi": "0.00"}


def test_kcb_mpesa_semicolon_layout():
    body = "UKP2530APL confirmed. Your KCB M-PESA balance is: 1.KCBMpesaNormalSaving;1.16 at 9:53 PM."
    assert _accounts(body) == {"KCB M-PESA": "1.16"}


def test_mshwari_deposit_and_lock_savings():
    deposit = ("UKP2530DOO Confirmed . Your M-Shwari Deposit Account balance is Ksh0.40 ."
               "Transaction cost Ksh 0.00.")
    assert _accounts(deposit) == {"M-Shwari Deposit": "0.40"}
    lock = ("Dear Customer, your Lock Savings account balance is Ksh.20,028.35.The maturity "
            "date is 10/02/27.")
    assert _accounts(lock) == {"M-Shwari Lock Savings": "20028.35"}


def test_ziidi_and_kcb_account():
    ziidi = "Your ZIIDI investment balance is Ksh 57.97 on 2026-11-25 21:58:56."
    assert _accounts(ziidi) == {"ZIIDI": "57.97"}
    kcb = "Dear X, Actual balance KES 1,450.05. Available balance KES 1,450.05."
    assert _accounts(kcb) == {"KCB Account": "1450.05"}


def test_plain_message_has_no_balance():
    assert mpesa_balances.parse_balances("+254700111222", "Happy birthday!") == []
    assert mpesa_balances.parse_balances("MPESA", "") == []


def test_latest_returns_one_row_per_account(tmp_path, monkeypatch):
    monkeypatch.setattr(mpesa_balances, "DB_PATH", tmp_path / "mpesa.sqlite3")
    first = 1_795_600_000_000
    second = first + 60_000
    assert mpesa_balances.ingest("MPESA", "New M-PESA balance is Ksh100.00.", first)["stored"] == 1
    assert mpesa_balances.ingest("MPESA", "New M-PESA balance is Ksh250.00.", second)["stored"] == 1
    # identical snapshot at the same instant is ignored
    assert mpesa_balances.ingest("MPESA", "New M-PESA balance is Ksh250.00.", second)["stored"] == 0
    latest = mpesa_balances.latest()
    assert len(latest) == 1
    assert latest[0]["account"] == "M-PESA"
    assert latest[0]["balance"] == "250.00"
    assert mpesa_balances.stats() == {"count": 2, "accounts": 1}
