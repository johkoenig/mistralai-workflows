# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Where the Mistral API is reachable through the Apps gateway.

Only the gateway sets it, so an app with no value here has no gateway in front of it. The two names
carry the same URL and the gateway sends whichever the deployment is on. The leading double
underscore marks a variable the platform injects at runtime, so it is owned by no capability and
never appears in the generated `.env`.
"""

from pydantic import AliasChoices, Field

from env._base import BaseEnv


class Env(BaseEnv):
    """The Apps gateway URL the platform injects at runtime, when one is in front.

    Attributes:
        apps_proxy_url (str | None): The Apps gateway URL, or None when no gateway is in front.
    """

    apps_proxy_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices("__APPS_PROXY_URL", "__SPACES_PROXY_URL"),
    )


env = Env()
