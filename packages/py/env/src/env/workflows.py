# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Workflows SDK settings: API base URL and deployment name."""

from env._base import BaseEnv


class Env(BaseEnv):
    """The Workflows API base URL and the deployment name.

    Attributes:
        workflows_base_url (str): The Workflows API base URL.
        deployment_name (str | None): The deployment name, or None when unset.
    """

    workflows_base_url: str = "https://api.mistral.ai"
    deployment_name: str | None = None


env = Env()
