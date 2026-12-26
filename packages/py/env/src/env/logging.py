# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Logging settings: log level and output format (json or console)."""

from typing import Literal

from env._base import BaseEnv


class Env(BaseEnv):
    """Log level and log format settings.

    Attributes:
        log_level (str): The minimum log level (default: "INFO").
        log_format (Literal["json", "console"]): The output format (default: "console").
    """

    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "console"


env = Env()
