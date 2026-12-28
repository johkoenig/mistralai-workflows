# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Tests for the BaseEnv settings base class."""

from env._base import BaseEnv


class _TestEnv(BaseEnv):
    """Minimal settings class for testing BaseEnv behavior."""

    test_value: str = "default"
    optional_value: str | None = None


def test_base_env_defaults() -> None:
    env = _TestEnv()
    assert env.test_value == "default"
    assert env.optional_value is None


def test_base_env_blank_value_treated_as_unset() -> None:
    env = _TestEnv(test_value="  ")
    assert env.test_value == "default"


def test_base_env_init_value_wins() -> None:
    env = _TestEnv(test_value="custom")
    assert env.test_value == "custom"


def test_base_env_optional_none() -> None:
    env = _TestEnv(optional_value=None)
    assert env.optional_value is None


def test_base_env_optional_string() -> None:
    env = _TestEnv(optional_value="set")
    assert env.optional_value == "set"
