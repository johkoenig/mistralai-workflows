# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Tests for the per-service settings modules (app, gateway, logging, mistral, telemetry, workflows)."""

from env.app import env as app_env
from env.gateway import env as gateway_env
from env.logging import env as logging_env
from env.mistral import env as mistral_env
from env.telemetry import env as telemetry_env
from env.workflows import env as workflows_env


def test_app_env_defaults() -> None:
    assert app_env.app_name == "github__johkoenig__mistralai-workflows"


def test_gateway_env_default_none() -> None:
    assert gateway_env.apps_proxy_url is None


def test_logging_env_defaults() -> None:
    assert logging_env.log_level == "INFO"
    assert logging_env.log_format == "console"


def test_mistral_env_defaults() -> None:
    assert mistral_env.mistral_api_key is None
    assert mistral_env.mistral_base_url is None


def test_telemetry_env_defaults() -> None:
    assert telemetry_env.telemetry_endpoint == "https://api.mistral.ai/telemetry/v1/logs"
    assert telemetry_env.telemetry_service_name == "github__johkoenig__mistralai-workflows"
    assert telemetry_env.telemetry_enabled is True
    assert telemetry_env.telemetry_export_timeout_seconds == 5.0


def test_workflows_env_defaults() -> None:
    assert workflows_env.workflows_base_url == "https://api.mistral.ai"
    assert workflows_env.deployment_name is None
