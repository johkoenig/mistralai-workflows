# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Tests for the shared list parsing of environment variables."""

from env.lists import parse_env_list


def test_comma_separated() -> None:
    assert parse_env_list("a,b, c") == ("a", "b", "c")


def test_semicolons_and_whitespace() -> None:
    assert parse_env_list("a; b\tc\nd;e") == ("a", "b", "c", "d", "e")


def test_empty_entries_dropped_order_preserved() -> None:
    assert parse_env_list(",, ; ;a, a,, b") == ("a", "a", "b")


def test_unset_or_blank() -> None:
    assert parse_env_list("") == ()
    assert parse_env_list("   ") == ()
