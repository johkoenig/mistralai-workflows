"""Integration tests for banking-fints-fetch-transactions: faked FinTS client, full runs."""

import os
from datetime import date, timedelta

import pydantic
import pytest
from fints.client import NeedRetryResponse
from mistralai.workflows.testing import create_test_worker
from worker.workflows.banking import fints as fints_ops
from worker.workflows.banking.steps.banking_fints_fetch_transactions import (
    BankingFintsFetchTransactionsInput,
    BankingFintsFetchTransactionsWorkflow,
    fetch_fints_transactions,
)

pytestmark = pytest.mark.integration

PROFILE_ENV = {
    "BANKING__PRIMARY__URL": "https://fints.example.com",
    "BANKING__PRIMARY__USERNAME": "user-1",
    "BANKING__PRIMARY__PIN": "dummy-pin",
    "BANKING__PRIMARY__BLZ": "12345678",
}

IBAN_A = "DE00123456780000000001"
IBAN_B = "DE00123456780000000002"


class FakeChallenge(NeedRetryResponse):
    """Pending SCA challenge; resume_method re-polls until approved."""

    def __init__(self, resume_method):
        self.resume_method = resume_method

    def get_data(self) -> bytes:
        return b""


class FakeAccount:
    def __init__(self, iban):
        self.iban = iban
        self.bic = "BICXDE33"


class FakeTx:
    def __init__(self, data):
        self.data = data


class FakeAmount:
    def __init__(self, value, currency="EUR"):
        self.value = value
        self.currency = currency


class FakeFintsClient:
    """Faked FinTS client recording one dialog across all requested accounts."""

    def __init__(
        self, accounts, transactions=None, failing_ibans=(), challenge_ibans=()
    ):
        self.accounts = accounts
        self.transactions = transactions or {}
        self.failing_ibans = set(failing_ibans)
        self.challenge_ibans = set(challenge_ibans)
        self.tx_calls = []
        self.balance_calls = []

    def get_sepa_accounts(self):
        return self.accounts

    def get_transactions(self, account, start_date=None, end_date=None):
        self.tx_calls.append(
            {"iban": account.iban, "start_date": start_date, "end_date": end_date}
        )
        if account.iban in self.challenge_ibans:
            client = self

            def resume():
                client.challenge_ibans.discard(account.iban)
                return client.transactions.get(account.iban, [])

            return FakeChallenge(resume)
        if account.iban in self.failing_ibans:
            raise RuntimeError(f"account {account.iban} unavailable")
        return self.transactions.get(account.iban, [])

    def get_balance(self, account):
        self.balance_calls.append(account.iban)
        return FakeAmount("42.00")


@pytest.fixture
def profile_env(monkeypatch):
    """Sets one fully configured dummy BANKING__PRIMARY__ profile, clearing other BANKING__ vars."""
    for var in [v for v in os.environ if v.startswith("BANKING__")]:
        monkeypatch.delenv(var, raising=False)
    for var, value in PROFILE_ENV.items():
        monkeypatch.setenv(var, value)
    return PROFILE_ENV


@pytest.fixture
def fast_sca(monkeypatch):
    """Makes the SCA poll loop immediate so integration tests stay fast."""
    monkeypatch.setattr(fints_ops, "SCA_POLL_INTERVAL_S", 0)


def _client():
    return FakeFintsClient(
        accounts=[FakeAccount(IBAN_A), FakeAccount(IBAN_B)],
        transactions={
            IBAN_A: [
                FakeTx(
                    {
                        "date": date(2026, 1, 5),
                        "valuta": date(2026, 1, 6),
                        "name": "Example Counterparty",
                        "remittance": "INV-42",
                        "amount": "-10.50",
                        "currency": "EUR",
                        "customer_reference": "EREF-1",
                    }
                )
            ],
            IBAN_B: [],
        },
    )


async def _run(temporal_env, wf_input, run_id="test-banking-tx"):
    async with create_test_worker(
        temporal_env,
        [BankingFintsFetchTransactionsWorkflow],
        activities=[fetch_fints_transactions],
    ):
        raw = await temporal_env.client.execute_workflow(
            BankingFintsFetchTransactionsWorkflow.run,
            wf_input,
            id=run_id,
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
        return raw["result"] if isinstance(raw, dict) and "result" in raw else raw


def test_input_rejects_extra_fields():
    with pytest.raises(pydantic.ValidationError):
        BankingFintsFetchTransactionsInput(profile="primary", pin="1234")


async def test_fetches_all_accounts_in_one_dialog_by_default(
    profile_env, fast_sca, temporal_env, monkeypatch
):
    client = _client()
    monkeypatch.setattr(fints_ops, "create_fints_client", lambda profile: client)
    result = await _run(
        temporal_env,
        BankingFintsFetchTransactionsInput(
            profile="primary", date_from="2026-01-01", date_to="2026-01-31"
        ),
        run_id="test-tx-all",
    )
    assert result["action"] == "fetched"
    assert result["window"] == {"date_from": "2026-01-01", "date_to": "2026-01-31"}
    assert result["ibans_requested"] == []
    assert result["sca"] == {"challenges": 0, "timed_out": False}
    # both accounts queried within the same client/dialog
    assert [c["iban"] for c in client.tx_calls] == [IBAN_A, IBAN_B]
    assert all(c["start_date"] == date(2026, 1, 1) for c in client.tx_calls)
    assert all(c["end_date"] == date(2026, 1, 31) for c in client.tx_calls)
    blocks = {b["iban"]: b for b in result["accounts"]}
    assert blocks[IBAN_A]["status"] == "ok"
    tx = blocks[IBAN_A]["transactions"][0]
    assert tx["booking_date"] == "2026-01-05"
    assert tx["valuta"] == "2026-01-06"
    assert tx["counterparty"]["name"] == "Example Counterparty"
    assert tx["remittance_information"] == "INV-42"
    assert tx["amount"] == "-10.50"
    assert tx["customer_reference"] == "EREF-1"
    assert blocks[IBAN_A]["closing_balance"] == "42.00"
    assert blocks[IBAN_B]["transactions"] == []
    assert "dummy-pin" not in str(result)


async def test_ibans_filter_limits_target_accounts(
    profile_env, fast_sca, temporal_env, monkeypatch
):
    client = _client()
    monkeypatch.setattr(fints_ops, "create_fints_client", lambda profile: client)
    result = await _run(
        temporal_env,
        BankingFintsFetchTransactionsInput(profile="primary", ibans=[IBAN_B]),
        run_id="test-tx-filter",
    )
    assert result["action"] == "fetched"
    assert result["ibans_requested"] == [IBAN_B]
    assert [c["iban"] for c in client.tx_calls] == [IBAN_B]
    assert [b["iban"] for b in result["accounts"]] == [IBAN_B]


async def test_default_window_is_90_days_until_today(
    profile_env, fast_sca, temporal_env, monkeypatch
):
    client = _client()
    monkeypatch.setattr(fints_ops, "create_fints_client", lambda profile: client)
    result = await _run(
        temporal_env,
        BankingFintsFetchTransactionsInput(profile="primary"),
        run_id="test-tx-default-window",
    )
    assert result["action"] == "fetched"
    today = date.today()
    assert result["window"] == {
        "date_from": (
            today - timedelta(days=fints_ops.DEFAULT_WINDOW_DAYS)
        ).isoformat(),
        "date_to": today.isoformat(),
    }


async def test_only_date_to_maps_to_open_start(
    profile_env, fast_sca, temporal_env, monkeypatch
):
    client = _client()
    monkeypatch.setattr(fints_ops, "create_fints_client", lambda profile: client)
    result = await _run(
        temporal_env,
        BankingFintsFetchTransactionsInput(profile="primary", date_to="2026-01-31"),
        run_id="test-tx-only-to",
    )
    assert result["action"] == "fetched"
    assert result["window"] == {"date_from": None, "date_to": "2026-01-31"}
    assert all(c["start_date"] is None for c in client.tx_calls)


async def test_invalid_date_rejected_before_fints(
    profile_env, fast_sca, temporal_env, monkeypatch
):
    client = _client()
    monkeypatch.setattr(fints_ops, "create_fints_client", lambda profile: client)
    result = await _run(
        temporal_env,
        BankingFintsFetchTransactionsInput(profile="primary", date_from="31.01.2026"),
        run_id="test-tx-bad-date",
    )
    assert result["action"] == "error"
    assert "YYYY-MM-DD" in result["error"]
    assert client.tx_calls == []


async def test_per_account_error_does_not_sink_others(
    profile_env, fast_sca, temporal_env, monkeypatch
):
    client = FakeFintsClient(
        accounts=[FakeAccount(IBAN_A), FakeAccount(IBAN_B)],
        transactions={IBAN_A: []},
        failing_ibans={IBAN_B},
    )
    monkeypatch.setattr(fints_ops, "create_fints_client", lambda profile: client)
    result = await _run(
        temporal_env,
        BankingFintsFetchTransactionsInput(profile="primary"),
        run_id="test-tx-partial",
    )
    assert result["action"] == "fetched"
    blocks = {b["iban"]: b for b in result["accounts"]}
    assert blocks[IBAN_A]["status"] == "ok"
    assert blocks[IBAN_B]["status"] == "error"
    assert "unavailable" in blocks[IBAN_B]["error"]


async def test_mid_dialog_challenge_uses_same_mechanism(
    profile_env, fast_sca, temporal_env, monkeypatch
):
    client = FakeFintsClient(
        accounts=[FakeAccount(IBAN_A)],
        transactions={IBAN_A: [FakeTx({"date": date(2026, 1, 2), "amount": "1.00"})]},
        challenge_ibans={IBAN_A},
    )
    monkeypatch.setattr(fints_ops, "create_fints_client", lambda profile: client)
    result = await _run(
        temporal_env,
        BankingFintsFetchTransactionsInput(profile="primary"),
        run_id="test-tx-challenge",
    )
    assert result["action"] == "fetched"
    assert result["sca"]["challenges"] == 1
    assert result["accounts"][0]["status"] == "ok"
    assert result["accounts"][0]["transactions"][0]["amount"] == "1.00"


async def test_sca_timeout_aborts_whole_run_cleanly(
    profile_env, temporal_env, monkeypatch
):
    monkeypatch.setattr(fints_ops, "SCA_POLL_INTERVAL_S", 0)
    monkeypatch.setattr(fints_ops, "SCA_POLL_TIMEOUT_S", 0)

    def resume():
        return FakeChallenge(resume)

    client = FakeFintsClient(accounts=[FakeAccount(IBAN_A)])
    client.get_transactions = lambda account, start_date=None, end_date=None: (
        FakeChallenge(resume)
    )
    monkeypatch.setattr(fints_ops, "create_fints_client", lambda profile: client)
    result = await _run(
        temporal_env,
        BankingFintsFetchTransactionsInput(profile="primary"),
        run_id="test-tx-sca-timeout",
    )
    assert result["action"] == "error"
    assert result["sca"]["timed_out"] is True
    assert "accounts" not in result  # clean abort, no partial states
    assert "dummy-pin" not in str(result)


async def test_unknown_profile_clean_error(
    profile_env, fast_sca, temporal_env, monkeypatch
):
    client = _client()
    monkeypatch.setattr(fints_ops, "create_fints_client", lambda profile: client)
    result = await _run(
        temporal_env,
        BankingFintsFetchTransactionsInput(profile="nope"),
        run_id="test-tx-unknown",
    )
    assert result["action"] == "error"
    assert "nope" in result["error"]
    assert client.tx_calls == []
