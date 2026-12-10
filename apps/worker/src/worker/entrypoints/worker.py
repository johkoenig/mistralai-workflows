"""Discover every workflow class in the ``worker.workflows`` package and serve them.

Workflows live in ``apps/worker/src/worker/workflows/<area>/`` (package ``worker.workflows``;
today ``banking/``, ``email/``, ``http/``, ``odf/`` and ``pdf/``; a new area adds its own
subpackage there). The profile-based
steps are registered only when at least one of their profiles is fully configured
(fail-closed, see below): ``email-smtp-send`` needs a complete ``EMAIL__<PROFILE>__*``
mail profile, the ``banking-fints-*`` steps need a complete ``BANKING__<PROFILE>__*``
bank profile. The SDK discovers every workflow class in the
package recursively, so dropping a module file in is all a new workflow needs - there
is no registration list to update. Registers no schedules: those are declared in the
``schedules`` command and applied by that deployment init step, so a cadence change
needs no worker restart and replicas cannot register conflicting copies.
"""

import asyncio
import signal

import structlog
from env.logging import env
from mistralai import workflows
from mistralai_capabilities.workflows import client as workflows_client
from utils.logging import configure_logging

from worker.workflows.banking import fints as banking_fints
from worker.workflows.banking.steps.banking_fints_fetch_accounts import (
    BankingFintsFetchAccountsWorkflow,
)
from worker.workflows.banking.steps.banking_fints_fetch_transactions import (
    BankingFintsFetchTransactionsWorkflow,
)
from worker.workflows.email.steps.email_smtp_send import (
    EmailSmtpSendWorkflow,
    load_email_profiles,
)

logger = structlog.get_logger("workflows")


async def main() -> None:
    """Serve every discovered workflow until SIGTERM/SIGINT cancels the task."""
    configure_logging(log_level=env.log_level, log_format=env.log_format)
    workflow_classes = workflows.discover_all_workflows_in_package("worker.workflows")
    # Fail-closed registration of email-smtp-send: the step is served only when at
    # least one mail profile is fully configured; incomplete profiles are logged
    # with their reason (never with credential values).
    email_profiles, disabled_email_profiles = load_email_profiles()
    if not email_profiles:
        workflow_classes = [
            cls for cls in workflow_classes if cls is not EmailSmtpSendWorkflow
        ]
        logger.info(
            "email-smtp-send not registered: no fully configured EMAIL__<PROFILE>__ mail profile",
            disabled=sorted(disabled_email_profiles),
        )
    for profile_name, reason in sorted(disabled_email_profiles.items()):
        logger.warning(
            "email profile disabled at startup", profile=profile_name, reason=reason
        )
    # Fail-closed registration of the banking steps: served only when at least one
    # bank profile is fully configured; incomplete profiles are logged with their
    # reason (never with credential values).
    banking_profiles, disabled_banking_profiles = banking_fints.load_banking_profiles()
    if not banking_profiles:
        workflow_classes = [
            cls
            for cls in workflow_classes
            if cls
            not in (
                BankingFintsFetchAccountsWorkflow,
                BankingFintsFetchTransactionsWorkflow,
            )
        ]
        logger.info(
            "banking-fints-* not registered: no fully configured BANKING__<PROFILE>__ bank profile",
            disabled=sorted(disabled_banking_profiles),
        )
    for profile_name, reason in sorted(disabled_banking_profiles.items()):
        logger.warning(
            "banking profile disabled at startup", profile=profile_name, reason=reason
        )
    names = [workflows.get_workflow_definition(c).name for c in workflow_classes]
    logger.info("workflow discovery complete", total=len(names), workflows=names)

    # Docker, Kubernetes and Koyeb stop a container with SIGTERM, which Python does not handle, so
    # the process would die mid-activity. The SDK tears the worker down (drain, health server,
    # telemetry flush) only when its task is cancelled, which is what SIGTERM and SIGINT are turned
    # into here. Stops often come in pairs: Ctrl+C and `mistral apps dev` signal the whole process
    # group, then the dev entrypoint stops the worker as well. Only the first cancels; another cancel,
    # or the KeyboardInterrupt asyncio makes of a second SIGINT, would cut the teardown short.
    served = asyncio.current_task()
    stopped_by: signal.Signals | None = None

    def _stop(stop_signal: signal.Signals) -> None:
        nonlocal stopped_by
        if stopped_by is not None:
            return
        stopped_by = stop_signal
        if served is not None:
            served.cancel()

    loop = asyncio.get_running_loop()
    for stop_signal in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(stop_signal, _stop, stop_signal)
    try:
        await workflows_client.run_worker(workflow_classes)
    except asyncio.CancelledError:
        if stopped_by is None:
            raise
        logger.info("worker stopped", signal=stopped_by.name)


if __name__ == "__main__":
    asyncio.run(main())
