"""Transaction retrieval per bank profile via FinTS (banking-fints-fetch-transactions).

Example start input:

    {
      "profile": "primary",
      "ibans": [],
      "date_from": "",
      "date_to": ""
    }

The workflow is **profile-based** and **read-only**: each execution targets exactly one
bank profile (``profile``, a single name); credentials live server-side in
``BANKING__<PROFILE>__*`` environment variables (workspace secrets on the deployment
host). The step writes **no files** and does no format conversion (CSV etc. is the
caller's job); the result is returned exclusively as the run result.

All requested accounts are bundled in **one** FinTS dialog of the profile (queried in
sequence), so the SCA burden stays at one challenge per profile instead of per account.
On a challenge (usually a decoupled app approval) the step polls for **120 seconds**
(progress visible as execution events); no approval within the window = clean abort with
a clear message, no partial states, no retry loops. Repeat challenges mid-dialog are
covered by the same mechanism. There is no blanket window cap - window sizing is the
caller's responsibility.

Time window semantics: both dates empty = default 90 days until today; only
``date_from`` = from that date until today; only ``date_to`` = from the start of
availability until that date (HKKAZ request with only the end date set); both = the
exact window.

The result carries a status section (per account success or error reason, SCA trace)
and, per account, one block with ``iban``, the transactions (booking date, valuta,
counterparty, structured remittance information, amount, currency, customer reference
for duplicate detection on overlapping windows) and the closing balance. The step is
registered only when at least one profile is fully configured (fail-closed registration
in the worker entrypoint).
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

import pydantic
from mistralai import workflows

from worker.workflows.banking import fints as fints_ops

logger = logging.getLogger("worker.banking_fints_fetch_transactions")

BANKING_FINTS_FETCH_TRANSACTIONS_NAME = "banking-fints-fetch-transactions"


class BankingFintsFetchTransactionsInput(pydantic.BaseModel):
    """Start input of the banking-fints-fetch-transactions workflow; injected fields are rejected.

    Attributes:
        profile: Single bank profile name (server-side configured via
            ``BANKING__<PROFILE>__*``).
        ibans: Optional; empty = all accounts accessible to the profile
            (granted-access view); given = only that list.
        date_from: Optional window start (YYYY-MM-DD); empty = see window semantics.
        date_to: Optional window end (YYYY-MM-DD); empty = today (or start of
            availability when only ``date_to`` is set).
    """

    model_config = pydantic.ConfigDict(extra="forbid")

    profile: str
    """Single bank profile name (server-side configured)."""
    ibans: list[str] = pydantic.Field(default_factory=list)
    """Empty = all accounts of the profile; otherwise only the listed IBANs."""
    date_from: str = ""
    """Window start YYYY-MM-DD (empty = default window / start of availability)."""
    date_to: str = ""
    """Window end YYYY-MM-DD (empty = today)."""


@workflows.activity(
    name="fetch-fints-transactions",
    start_to_close_timeout=timedelta(minutes=10),
    retry_policy_max_attempts=1,
)
async def fetch_fints_transactions(
    profile: str,
    ibans: list[str],
    date_from: str,
    date_to: str,
    run_ref: str,
) -> dict[str, Any]:
    """Fetches transactions of one profile in one dialog; all FinTS I/O lives here.

    Args:
        profile: The bank profile name from the start input.
        ibans: The requested IBANs (empty = all accounts of the profile).
        date_from: Window start string (empty = unset).
        date_to: Window end string (empty = unset).
        run_ref: Run reference from the entrypoint (log correlation only).

    Returns:
        Dict with action "fetched", the window, the SCA trace and one block per
        account (status, transactions, closing balance), or action "error" with a
        credential-free error message; never raises.
    """
    base: dict[str, Any] = {"profile": profile, "run_ref": run_ref}
    challenges = 0
    try:
        resolved = fints_ops.resolve_profile(profile)
        start, end = fints_ops.resolve_window(date_from.strip(), date_to.strip())
        client = fints_ops.create_fints_client(resolved)
        accounts_raw, list_challenges = await fints_ops.run_with_sca(
            client.get_sepa_accounts
        )
        challenges += list_challenges
        wanted = {iban.strip() for iban in ibans if iban.strip()}
        targets = [
            account
            for account in accounts_raw or []
            if not wanted or getattr(account, "iban", None) in wanted
        ]
        blocks: list[dict[str, Any]] = []
        for account in targets:
            iban = getattr(account, "iban", None)

            def _transactions(account: Any = account) -> Any:
                return client.get_transactions(account, start_date=start, end_date=end)

            def _balance(account: Any = account) -> Any:
                return client.get_balance(account)

            try:
                transactions, tx_challenges = await fints_ops.run_with_sca(
                    _transactions
                )
                challenges += tx_challenges
                balance, balance_challenges = await fints_ops.run_with_sca(_balance)
                challenges += balance_challenges
                blocks.append(
                    {
                        "iban": iban,
                        "status": "ok",
                        "transactions": [
                            fints_ops.transaction_to_dict(tx)
                            for tx in transactions or []
                        ],
                        "closing_balance": fints_ops._amount_value(balance),
                    }
                )
            except fints_ops.ScaTimeoutError:
                raise  # clean abort of the whole run, no partial states
            except fints_ops.BankingError as exc:
                blocks.append({"iban": iban, "status": "error", "error": str(exc)})
        return {
            **base,
            "action": "fetched",
            "window": {
                "date_from": start.isoformat() if start else None,
                "date_to": end.isoformat() if end else None,
            },
            "ibans_requested": sorted(wanted),
            "sca": {"challenges": challenges, "timed_out": False},
            "accounts": blocks,
        }
    except fints_ops.BankingError as exc:
        timed_out = isinstance(exc, fints_ops.ScaTimeoutError)
        return {
            **base,
            "action": "error",
            "error": str(exc),
            "sca": {"challenges": challenges, "timed_out": timed_out},
        }
    except Exception as exc:
        logger.info("fetch transactions failed: %s", exc.__class__.__name__)
        return {
            **base,
            "action": "error",
            "error": f"FinTS transaction retrieval failed: {exc.__class__.__name__}: {exc}",
            "sca": {"challenges": challenges, "timed_out": False},
        }


# Registry metadata for the deploy sync (issue #151); applied via the Update Workflow API on every deploy.
WORKFLOW_META = {
    "display_name": "Banking: FinTS Fetch Transactions",
    "description": "Read-only FinTS transaction retrieval for one bank profile per run, all requested accounts in one dialog, returned as the run result.",
}


@workflows.workflow.define(
    name=BANKING_FINTS_FETCH_TRANSACTIONS_NAME,
    on_behalf_of=True,
    execution_timeout=timedelta(hours=1),
)
class BankingFintsFetchTransactionsWorkflow:
    """Read-only FinTS transaction retrieval for one bank profile (flow: module docstring)."""

    @workflows.workflow.entrypoint
    async def run(self, input: BankingFintsFetchTransactionsInput) -> dict[str, Any]:
        """Validates the input purely, then delegates all I/O to the activity.

        Args:
            input: The start input (profile, ibans, date_from, date_to).

        Returns:
            The run result: action "fetched" with window, SCA trace and per-account
            blocks, or action "error" with a credential-free error message.
        """
        profile = input.profile.strip()

        def _error(message: str) -> dict[str, Any]:
            return {"profile": profile, "action": "error", "error": message}

        if not profile:
            return _error("profile is required")
        for label, value in (
            ("date_from", input.date_from),
            ("date_to", input.date_to),
        ):
            if value.strip():
                try:
                    fints_ops.parse_date(value.strip())
                except fints_ops.BankingError as exc:
                    return _error(str(exc))
        run_ref = str(workflows.workflow.uuid4())
        return await fetch_fints_transactions(
            profile,
            [iban.strip() for iban in input.ibans],
            input.date_from.strip(),
            input.date_to.strip(),
            run_ref,
        )
