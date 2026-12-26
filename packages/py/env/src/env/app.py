# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Application identity shared by app-local libraries and generated modules."""

from env._base import BaseEnv


class Env(BaseEnv):
    """The application's identity name.

    Attributes:
        app_name (str): The application's identity name.
    """

    app_name: str = "github__johkoenig__mistralai-workflows"


env = Env()
