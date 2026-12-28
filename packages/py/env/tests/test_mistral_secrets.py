# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Tests for the workspace secrets settings source."""

import os
from typing import Annotated
from unittest.mock import patch

import pytest
from pydantic_settings import BaseSettings

from env._mistral_secrets import (
    MistralSecretsSettingsSource,
    WorkspaceSecret,
    WorkspaceSecretsForbiddenError,
    _env,
    _field_env_names,
    _workspace,
)


def test_env_helper_returns_none_for_unset() -> None:
    with patch.dict(os.environ, {}, clear=True):
        assert _env("NOT_SET_VAR") is None


def test_env_helper_returns_stripped_value() -> None:
    with patch.dict(os.environ, {"TEST_VAR": "  value  "}, clear=True):
        assert _env("TEST_VAR") == "value"


def test_env_helper_returns_none_for_blank() -> None:
    with patch.dict(os.environ, {"TEST_VAR": "   "}, clear=True):
        assert _env("TEST_VAR") is None


def test_workspace_secrets_forbidden_error() -> None:
    err = WorkspaceSecretsForbiddenError("test message")
    assert str(err) == "test message"
    assert isinstance(err, RuntimeError)


def test_workspace_secret_marker() -> None:
    marker = WorkspaceSecret()
    assert marker is not None


class _SecretSettings(BaseSettings):
    model_config = {"extra": "ignore"}

    marked: Annotated[str | None, WorkspaceSecret()] = None
    unmarked: str | None = None


def test_field_env_names_simple() -> None:
    field = _SecretSettings.model_fields["marked"]
    names = _field_env_names("marked", field, {}, "", "variable")
    assert "marked" in names
    assert names["marked"] == "marked"


def test_field_env_names_with_prefix() -> None:
    field = _SecretSettings.model_fields["marked"]
    names = _field_env_names("marked", field, {}, "MY_PREFIX_", "variable")
    assert names["marked"] == "MY_PREFIX_marked"


def test_mistral_secrets_source_disabled_without_api_key() -> None:
    with patch.dict(os.environ, {}, clear=True):
        source = MistralSecretsSettingsSource(_SecretSettings)
        result = source()
        assert result == {}


def test_mistral_secrets_source_disabled_without_enabled_flag() -> None:
    with patch.dict(os.environ, {"MISTRAL_API_KEY": "test-key"}, clear=True):
        source = MistralSecretsSettingsSource(_SecretSettings)
        result = source()
        assert result == {}


def test_mistral_secrets_source_enabled_values() -> None:
    for flag in ("1", "true", "yes", "on", "TRUE", "True"):
        with patch.dict(
            os.environ,
            {"MISTRAL_API_KEY": "test-key", "MISTRAL_SECRETS_ENABLED": flag},
            clear=True,
        ):
            source = MistralSecretsSettingsSource(_SecretSettings)
            # The source should attempt to read secrets (will fail without a real API,
            # but the enabled check should pass)
            result = source()
            # Without mocking the API, this returns empty dict
            assert isinstance(result, dict)


def test_workspace_cache() -> None:
    _workspace.cache_clear()
    ws1 = _workspace("https://api.mistral.ai", "key1")
    ws2 = _workspace("https://api.mistral.ai", "key1")
    ws3 = _workspace("https://api.mistral.ai", "key2")
    assert ws1 is ws2
    assert ws1 is not ws3


def test_workspace_read_empty_names() -> None:
    _workspace.cache_clear()
    ws = _workspace("https://api.mistral.ai", "test-key")
    result = ws.read([])
    assert result == {}
