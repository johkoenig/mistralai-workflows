# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Mistral SDK settings: optional API key and API base URL."""

from env._base import BaseEnv


class Env(BaseEnv):
    """The Mistral API key and the optional REST API base URL."""

    mistral_api_key: str | None = None
    # Optional Mistral REST API base URL. None uses the SDK default.
    mistral_base_url: str | None = None


env = Env()
