"""Pure account inventory per bank profile via FinTS (banking-fints-fetch-accounts).

Example start input:

    {
      "profile": "primary"
    }

The workflow is **profile-based** and **read-only**: each execution targets exactly one
bank profile (``profile``, a single name), credentials live server-side in
``BANKING__<PROFILE>__*`` environment variables (workspace secrets on the deployment
host) and only account information is retrieved - no transaction data, no payments, no
administration. The step writes **no files**; the inventory is returned exclusively as
the run result. Multi-profile batching is an orchestration concern, not a step concern.

Flow per run (all FinTS I/O in the single ``fetch-fints-accounts`` activity): resolve
the profile (unknown or incompletely configured = clean error, no connection); open one
FinTS dialog for the profile and list its accounts; request the balance of each account
(a standard request without transaction access, part of an inventory); on an SCA
challenge poll for approval up to 120 seconds, then abort cleanly. The result carries
one entry per account with ``iban``, ``bic``, ``account_type``, ``product_name``,
``currency``, ``balance``, ``holder``, ``owners``/``authorized`` (``null`` when the
endpoint does not report them) and ``bank_profile``. Transaction data, micro-probes
and availability fields are deliberately excluded. The PIN is never logged. The step
is registered only when at least one profile is fully configured (fail-closed
registration in the worker entrypoint).
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

import pydantic
from mistralai import workflows

from worker.workflows.banking import fints as fints_ops

logger = logging.getLogger("worker.banking_fints_fetch_accounts")

BANKING_FINTS_FETCH_ACCOUNTS_NAME = "banking-fints-fetch-accounts"


class BankingFintsFetchAccountsInput(pydantic.BaseModel):
    """Start input of the banking-fints-fetch-accounts workflow; injected fields are rejected.

    Attributes:
        profile: Single bank profile name (server-side configured via
            ``BANKING__<PROFILE>__*``).
    """

    model_config = pydantic.ConfigDict(extra="forbid")

    profile: str
    """Single bank profile name (server-side configured)."""


@workflows.activity(
    name="fetch-fints-accounts",
    start_to_close_timeout=timedelta(minutes=5),
    retry_policy_max_attempts=1,
)
async def fetch_fints_accounts(profile: str, run_ref: str) -> dict[str, Any]:
    """Fetches the account inventory of one profile; all FinTS I/O lives here.

    Args:
        profile: The bank profile name from the start input.
        run_ref: Run reference from the entrypoint (log correlation only, never
            logged together with credentials).

    Returns:
        Dict with action "fetched", the per-account inventory and the SCA trace, or
        action "error" with a credential-free error message; never raises.
    """
    base: dict[str, Any] = {"profile": profile, "run_ref": run_ref}
    challenges = 0
    try:
        resolved = fints_ops.resolve_profile(profile)
        client = fints_ops.create_fints_client(resolved)
        accounts_raw, challenges = await fints_ops.run_with_sca(
            client.get_sepa_accounts
        )
        accounts: list[dict[str, Any]] = []
        for account in accounts_raw or []:

            def _balance(account: Any = account) -> Any:
                return client.get_balance(account)

            balance, balance_challenges = await fints_ops.run_with_sca(_balance)
            challenges += balance_challenges
            accounts.append(fints_ops.account_to_dict(account, balance, resolved.name))
        return {
            **base,
            "action": "fetched",
            "accounts": accounts,
            "sca": {"challenges": challenges, "timed_out": False},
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
        logger.info("fetch accounts failed: %s", exc.__class__.__name__)
        return {
            **base,
            "action": "error",
            "error": f"FinTS account inventory failed: {exc.__class__.__name__}: {exc}",
            "sca": {"challenges": 0, "timed_out": False},
        }


# Registry metadata for the deploy sync (issue #151); applied via the Update Workflow API on every deploy.
WORKFLOW_META = {
    "display_name": "Banking: FinTS Fetch Accounts",
    "description": "Read-only FinTS account inventory (with balances) for one bank profile per run, returned as the run result.",
}


@workflows.workflow.define(
    name=BANKING_FINTS_FETCH_ACCOUNTS_NAME,
    on_behalf_of=True,
    execution_timeout=timedelta(hours=1),
)
class BankingFintsFetchAccountsWorkflow:
    """Read-only FinTS account inventory for one bank profile (flow: module docstring)."""

    @workflows.workflow.entrypoint
    async def run(self, input: BankingFintsFetchAccountsInput) -> dict[str, Any]:
        """Validates the input purely, then delegates all I/O to the activity.

        Args:
            input: The start input (profile).

        Returns:
            The run result: action "fetched" with the account inventory and SCA
            trace, or action "error" with a credential-free error message.
        """
        profile = input.profile.strip()
        if not profile:
            return {
                "profile": profile,
                "action": "error",
                "error": "profile is required",
            }
        run_ref = str(workflows.workflow.uuid4())
        return await fetch_fints_accounts(profile, run_ref)
