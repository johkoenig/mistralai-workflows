# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""The shared logging configuration applies level and format without raising."""

import logging

import structlog
from utils.logging import configure_logging


def test_configure_logging_console() -> None:
    configure_logging(log_level="INFO", log_format="console")
    assert logging.root.level == logging.INFO
    assert structlog.is_configured()
    logging.getLogger("dummy").info("dummy message")


def test_configure_logging_json_and_level() -> None:
    configure_logging(log_level="DEBUG", log_format="json")
    assert logging.root.level == logging.DEBUG
    logging.getLogger("dummy").debug("dummy message")
