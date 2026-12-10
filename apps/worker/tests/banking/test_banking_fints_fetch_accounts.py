"""Integration tests for banking-fints-fetch-accounts: faked FinTS client, full runs."""

import os
from datetime import timedelta

import pydantic
import pytest
from fints.client import NeedRetryResponse
from mistralai import workflows
from mistralai.workflows.testing import create_test_worker
from worker.workflows.banking import fints as fints_ops
from worker.workflows.banking.steps.banking_fints_fetch_accounts import (
    BankingFintsFetchAccountsInput,
    BankingFintsFetchAccountsWorkflow,
    fetch_fints_accounts,
)

pytestmark = pytest.mark.integration

PROFILE_ENV = {
    "BANKING__PRIMARY__URL": "https://fints.example.com",
    "BANKING__PRIMARY__USERNAME": "user-1",
    "BANKING__PRIMARY__PIN": "dummy-pin",
    "BANKING__PRIMARY__BLZ": "12345678",
}


class FakeChallenge(NeedRetryResponse):
    """Pending SCA challenge; resume_method re-polls until approved."""

    def __init__(self, resume_method):
        self.resume_method = resume_method

    def get_data(self) -> bytes:
        return b""


class FakeAccount:
    def __init__(self, iban, **extra):
        self.iban = iban
        self.bic = extra.pop("bic", "BICXDE33")
        for key, value in extra.items():
            setattr(self, key, value)


class FakeAmount:
    def __init__(self, value, currency="EUR"):
        self.value = value
        self.currency = currency


class FakeFintsClient:
    """Faked FinTS client: account list (multiple holders), balances, one dialog."""

    def __init__(self, accounts, balances=None, challenge_on_accounts=False):
        self.accounts = accounts
        self.balances = balances or {}
        self.challenge_on_accounts = challenge_on_accounts
        self.account_calls = 0
        self.balance_calls = []

    def get_sepa_accounts(self):
        self.account_calls += 1
        if self.challenge_on_accounts:
            client = self

            def resume():
                client.challenge_on_accounts = False
                return client.accounts

            return FakeChallenge(resume)
        return self.accounts

    def get_balance(self, account):
        self.balance_calls.append(account.iban)
        return FakeAmount(self.balances.get(account.iban, "0.00"))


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


async def _run(temporal_env, wf_input, run_id="test-banking"):
    async with create_test_worker(
        temporal_env,
        [BankingFintsFetchAccountsWorkflow],
        activities=[fetch_fints_accounts],
    ):
        raw = await temporal_env.client.execute_workflow(
            BankingFintsFetchAccountsWorkflow.run,
            wf_input,
            id=run_id,
            task_queue="test-task-queue",
            execution_timeout=timedelta(seconds=60),
        )
        return raw["result"] if isinstance(raw, dict) and "result" in raw else raw


def test_workflow_is_discovered():
    classes = workflows.discover_all_workflows_in_package("worker.workflows.banking")
    names = [workflows.get_workflow_definition(c).name for c in classes]
    assert "banking-fints-fetch-accounts" in names
    assert "banking-fints-fetch-transactions" in names


def test_input_rejects_extra_fields():
    with pytest.raises(pydantic.ValidationError):
        BankingFintsFetchAccountsInput(profile="primary", pin="1234")


async def test_fetches_inventory_with_multiple_holders(
    profile_env, fast_sca, temporal_env, monkeypatch
):
    client = FakeFintsClient(
        accounts=[
            FakeAccount(
                "DE00123456780000000001",
                account_type="checking",
                product_name="Giro",
                holder_name="Private Holder",
            ),
            FakeAccount(
                "DE00123456780000000002",
                account_type="business",
                product_name="Business",
                holder_name="Business Holder",
                authorized=["Private Holder"],
            ),
        ],
        balances={"DE00123456780000000001": "100.00", "DE00123456780000000002": "9.99"},
    )
    monkeypatch.setattr(fints_ops, "create_fints_client", lambda profile: client)
    result = await _run(
        temporal_env,
        BankingFintsFetchAccountsInput(profile="primary"),
        run_id="test-banking-accounts",
    )
    assert result["action"] == "fetched"
    assert result["profile"] == "primary"
    assert result["sca"] == {"challenges": 0, "timed_out": False}
    assert client.account_calls == 1  # one dialog, one account list
    assert sorted(client.balance_calls) == [
        "DE00123456780000000001",
        "DE00123456780000000002",
    ]
    accounts = {a["iban"]: a for a in result["accounts"]}
    assert accounts["DE00123456780000000001"]["holder"] == "Private Holder"
    assert accounts["DE00123456780000000001"]["balance"] == "100.00"
    assert accounts["DE00123456780000000002"]["authorized"] == ["Private Holder"]
    assert accounts["DE00123456780000000002"]["bank_profile"] == "primary"
    assert "dummy-pin" not in str(result)


async def test_sca_challenge_is_polled_and_counted(
    profile_env, fast_sca, temporal_env, monkeypatch
):
    client = FakeFintsClient(
        accounts=[FakeAccount("DE00123456780000000001")], challenge_on_accounts=True
    )
    monkeypatch.setattr(fints_ops, "create_fints_client", lambda profile: client)
    result = await _run(
        temporal_env,
        BankingFintsFetchAccountsInput(profile="primary"),
        run_id="test-banking-sca",
    )
    assert result["action"] == "fetched"
    assert result["sca"]["challenges"] == 1
    assert result["sca"]["timed_out"] is False
    assert result["accounts"][0]["iban"] == "DE00123456780000000001"


async def test_unknown_profile_clean_error(
    profile_env, fast_sca, temporal_env, monkeypatch
):
    client = FakeFintsClient(accounts=[])
    monkeypatch.setattr(fints_ops, "create_fints_client", lambda profile: client)
    result = await _run(
        temporal_env,
        BankingFintsFetchAccountsInput(profile="nope"),
        run_id="test-banking-unknown",
    )
    assert result["action"] == "error"
    assert "nope" in result["error"]
    assert client.account_calls == 0  # no FinTS I/O happened


async def test_empty_profile_rejected(profile_env, fast_sca, temporal_env):
    result = await _run(
        temporal_env,
        BankingFintsFetchAccountsInput(profile="  "),
        run_id="test-banking-empty",
    )
    assert result["action"] == "error"
    assert "profile" in result["error"]


async def test_sca_timeout_aborts_cleanly(profile_env, temporal_env, monkeypatch):
    monkeypatch.setattr(fints_ops, "SCA_POLL_INTERVAL_S", 0)
    monkeypatch.setattr(fints_ops, "SCA_POLL_TIMEOUT_S", 0)

    def resume():
        return FakeChallenge(resume)

    client = FakeFintsClient(accounts=[])
    client.get_sepa_accounts = lambda: FakeChallenge(resume)
    monkeypatch.setattr(fints_ops, "create_fints_client", lambda profile: client)
    result = await _run(
        temporal_env,
        BankingFintsFetchAccountsInput(profile="primary"),
        run_id="test-banking-sca-timeout",
    )
    assert result["action"] == "error"
    assert result["sca"]["timed_out"] is True
    assert "120" in result["error"] or "0 seconds" in result["error"]
    assert "accounts" not in result  # no partial states
    assert "dummy-pin" not in str(result)


async def test_fints_failure_is_structured_error(
    profile_env, fast_sca, temporal_env, monkeypatch
):
    def boom():
        raise RuntimeError("connection refused")

    client = FakeFintsClient(accounts=[])
    client.get_sepa_accounts = boom
    monkeypatch.setattr(fints_ops, "create_fints_client", lambda profile: client)
    result = await _run(
        temporal_env,
        BankingFintsFetchAccountsInput(profile="primary"),
        run_id="test-banking-fail",
    )
    assert result["action"] == "error"
    assert "connection refused" in result["error"]
    assert "dummy-pin" not in str(result)
