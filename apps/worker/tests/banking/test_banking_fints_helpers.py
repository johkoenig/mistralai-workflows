"""Unit tests for the shared banking FinTS module (profiles, window, SCA poll, mapping)."""

from datetime import date

import pytest
from fints.client import NeedRetryResponse
from worker.workflows.banking import fints as fints_ops

pytestmark = pytest.mark.unit

PROFILE_ENV = {
    "BANKING__PRIMARY__URL": "https://fints.example.com",
    "BANKING__PRIMARY__USERNAME": "user-1",
    "BANKING__PRIMARY__PIN": "dummy-pin",
    "BANKING__PRIMARY__BLZ": "12345678",
}


class FakeChallenge(NeedRetryResponse):
    """A pending SCA challenge whose resume_method re-polls (decoupled flow)."""

    def __init__(self, resume_method):
        self.resume_method = resume_method

    def get_data(self) -> bytes:
        return b""


class FakeAccount:
    def __init__(self, iban, bic="BICXDE33", **extra):
        self.iban = iban
        self.bic = bic
        for key, value in extra.items():
            setattr(self, key, value)


class FakeAmount:
    def __init__(self, value, currency="EUR"):
        self.value = value
        self.currency = currency


def test_load_profiles_valid():
    valid, disabled = fints_ops.load_banking_profiles(PROFILE_ENV)
    assert disabled == {}
    profile = valid["primary"]
    assert profile.url == "https://fints.example.com"
    assert profile.username == "user-1"
    assert profile.pin == "dummy-pin"
    assert profile.blz == "12345678"
    assert profile.product_id == fints_ops.DEFAULT_FINTS_PRODUCT_ID


def test_load_profiles_missing_key_disables():
    env = {k: v for k, v in PROFILE_ENV.items() if not k.endswith("__PIN")}
    valid, disabled = fints_ops.load_banking_profiles(env)
    assert valid == {}
    assert "primary" in disabled
    assert "PIN" in disabled["primary"]


def test_load_profiles_blank_value_counts_as_unset():
    env = {**PROFILE_ENV, "BANKING__PRIMARY__PIN": "  "}
    valid, disabled = fints_ops.load_banking_profiles(env)
    assert valid == {}
    assert "primary" in disabled


def test_load_profiles_product_id_override_and_other_prefix_ignored():
    env = {**PROFILE_ENV, "BANKING__PRIMARY__PRODUCT_ID": "CUSTOMPROD1"}
    env["EMAIL__PRIMARY__SMTP_HOST"] = "smtp.example.com"
    valid, _ = fints_ops.load_banking_profiles(env)
    assert valid["primary"].product_id == "CUSTOMPROD1"


def test_profile_repr_hides_pin():
    valid, _ = fints_ops.load_banking_profiles(PROFILE_ENV)
    assert "dummy-pin" not in repr(valid["primary"])


def test_resolve_profile_unknown_and_disabled():
    with pytest.raises(fints_ops.ProfileNotConfiguredError) as exc:
        fints_ops.resolve_profile("nope", PROFILE_ENV)
    assert "nope" in str(exc.value)
    env = {k: v for k, v in PROFILE_ENV.items() if not k.endswith("__BLZ")}
    with pytest.raises(fints_ops.ProfileNotConfiguredError) as exc:
        fints_ops.resolve_profile("primary", env)
    assert "BLZ" in str(exc.value)
    assert "dummy-pin" not in str(exc.value)


def test_parse_date():
    assert fints_ops.parse_date("2026-01-31") == date(2026, 1, 31)
    with pytest.raises(fints_ops.BankingError):
        fints_ops.parse_date("31.01.2026")
    with pytest.raises(fints_ops.BankingError):
        fints_ops.parse_date("2026-13-01")


def test_resolve_window_defaults_to_90_days():
    start, end = fints_ops.resolve_window("", "", today=date(2026, 2, 10))
    assert start == date(2025, 11, 12)
    assert end == date(2026, 2, 10)


def test_resolve_window_only_from():
    start, end = fints_ops.resolve_window("2026-01-01", "", today=date(2026, 2, 10))
    assert start == date(2026, 1, 1)
    assert end == date(2026, 2, 10)


def test_resolve_window_only_to_maps_to_open_start():
    start, end = fints_ops.resolve_window("", "2026-01-31", today=date(2026, 2, 10))
    assert start is None
    assert end == date(2026, 1, 31)


def test_resolve_window_exact_and_inverted():
    start, end = fints_ops.resolve_window("2026-01-01", "2026-01-31")
    assert (start, end) == (date(2026, 1, 1), date(2026, 1, 31))
    with pytest.raises(fints_ops.BankingError):
        fints_ops.resolve_window("2026-02-01", "2026-01-31")


async def test_wait_for_sca_approves_after_polls():
    polls = {"n": 0}

    def resume():
        polls["n"] += 1
        if polls["n"] < 3:
            return FakeChallenge(resume)
        return "final-response"

    ticks = iter([0.0, 1.0, 2.0, 3.0, 4.0, 5.0])
    slept = []

    async def fake_sleep(seconds):
        slept.append(seconds)

    result, challenges = await fints_ops.wait_for_sca(
        FakeChallenge(resume),
        timeout_s=120,
        poll_interval_s=5,
        sleep=fake_sleep,
        clock=lambda: next(ticks),
    )
    assert result == "final-response"
    assert challenges == 3
    assert slept == [5, 5]


async def test_wait_for_sca_timeout_is_clean_abort():
    def resume():
        return FakeChallenge(resume)

    ticks = iter([0.0, 121.0])

    async def fake_sleep(seconds):
        return None

    with pytest.raises(fints_ops.ScaTimeoutError) as exc:
        await fints_ops.wait_for_sca(
            FakeChallenge(resume),
            timeout_s=120,
            poll_interval_s=5,
            sleep=fake_sleep,
            clock=lambda: next(ticks),
        )
    assert "120" in str(exc.value)
    assert "dummy-pin" not in str(exc.value)


async def test_run_with_sca_passthrough_and_challenge():
    result, challenges = await fints_ops.run_with_sca(lambda: ["a", "b"])
    assert result == ["a", "b"]
    assert challenges == 0

    polls = {"n": 0}

    def resume():
        polls["n"] += 1
        return FakeChallenge(resume) if polls["n"] == 1 else "done"

    async def fake_sleep(seconds):
        return None

    result, challenges = await fints_ops.run_with_sca(
        lambda: FakeChallenge(resume), poll_interval_s=0, sleep=fake_sleep
    )
    assert result == "done"
    assert challenges == 2


async def test_run_with_sca_wraps_operation_failure():
    def boom():
        raise ValueError("endpoint down")

    with pytest.raises(fints_ops.BankingError) as exc:
        await fints_ops.run_with_sca(boom)
    assert "endpoint down" in str(exc.value)


def test_account_to_dict_maps_schema_with_null_fallbacks():
    account = FakeAccount(
        "DE00123456780000000001",
        account_type="checking",
        product_name="Giro",
        holder_name="Example Holder",
    )
    result = fints_ops.account_to_dict(account, FakeAmount("1234.56", "EUR"), "primary")
    assert result["iban"] == "DE00123456780000000001"
    assert result["bic"] == "BICXDE33"
    assert result["account_type"] == "checking"
    assert result["product_name"] == "Giro"
    assert result["currency"] == "EUR"
    assert result["balance"] == "1234.56"
    assert result["holder"] == "Example Holder"
    assert result["owners"] is None
    assert result["authorized"] is None
    assert result["bank_profile"] == "primary"


def test_account_to_dict_missing_bic_is_null():
    account = FakeAccount("DE00123456780000000002", bic="")
    result = fints_ops.account_to_dict(account, None, "primary")
    assert result["bic"] is None
    assert result["balance"] is None


def test_transaction_to_dict_maps_fields():
    tx = type(
        "Tx",
        (),
        {
            "data": {
                "date": date(2026, 1, 5),
                "valuta": date(2026, 1, 6),
                "name": "Example Counterparty",
                "iban": "DE99000000000000000001",
                "remittance": "INV-42",
                "amount": "-10.50",
                "currency": "EUR",
                "customer_reference": "EREF-1",
            }
        },
    )()
    result = fints_ops.transaction_to_dict(tx)
    assert result["booking_date"] == "2026-01-05"
    assert result["valuta"] == "2026-01-06"
    assert result["counterparty"]["name"] == "Example Counterparty"
    assert result["remittance_information"] == "INV-42"
    assert result["amount"] == "-10.50"
    assert result["currency"] == "EUR"
    assert result["customer_reference"] == "EREF-1"
