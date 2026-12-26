# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors

"""Tests for the pull request settling helper (EG-DEV-31, #160, #163)."""

import json
import time
import unittest
import urllib.error
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

import support  # noqa: F401  # puts .github/workflows/tools on sys.path for tool imports
import item_event


def make_event(action: str = "opened", number: int = 42, body: str = "snapshot") -> dict[str, object]:
    """Build a synthetic pull request event payload.

    Args:
        action (str): GitHub event action.
        number (int): Pull request number.
        body (str): Body text of the event snapshot.

    Returns:
        dict[str, object]: Synthetic event with action and pull_request keys.
    """
    return {"action": action, "pull_request": {"number": number, "body": body}}


class LoadEventTests(unittest.TestCase):
    """Event loading reports unreadable or malformed payloads."""

    def test_valid_event_is_loaded(self) -> None:
        """A JSON object payload is returned as a dict."""
        with TemporaryDirectory() as directory:
            path = Path(directory) / "event.json"
            path.write_text(json.dumps(make_event()), encoding="utf-8")
            self.assertEqual("opened", item_event.load_event(str(path))["action"])

    def test_missing_file_raises(self) -> None:
        """A missing event file raises RuntimeError (fail closed)."""
        with self.assertRaises(RuntimeError):
            item_event.load_event("/nonexistent/event.json")

    def test_malformed_json_raises(self) -> None:
        """Invalid JSON raises RuntimeError."""
        with TemporaryDirectory() as directory:
            path = Path(directory) / "event.json"
            path.write_text("{", encoding="utf-8")
            with self.assertRaises(RuntimeError):
                item_event.load_event(str(path))

    def test_non_object_payload_raises(self) -> None:
        """A JSON array payload raises RuntimeError."""
        with TemporaryDirectory() as directory:
            path = Path(directory) / "event.json"
            path.write_text("[1, 2]", encoding="utf-8")
            with self.assertRaises(RuntimeError):
                item_event.load_event(str(path))


class SettleDelayTests(unittest.TestCase):
    """Delay parsing accepts numbers and rejects invalid values."""

    def test_unset_delay_is_zero(self) -> None:
        """An unset variable means no delay."""
        self.assertEqual(0.0, item_event.settle_delay_seconds(None))

    def test_numeric_delay_is_parsed(self) -> None:
        """A numeric string becomes a float."""
        self.assertEqual(30.0, item_event.settle_delay_seconds("30"))

    def test_invalid_delay_raises(self) -> None:
        """A non-numeric value raises RuntimeError."""
        with self.assertRaises(RuntimeError):
            item_event.settle_delay_seconds("abc")

    def test_negative_delay_raises(self) -> None:
        """A negative value raises RuntimeError."""
        with self.assertRaises(RuntimeError):
            item_event.settle_delay_seconds("-5")


class FetchTests(unittest.TestCase):
    """The API re-fetch parses responses and fails closed on errors."""

    def test_fetch_parses_response_with_timeout(self) -> None:
        """A successful response is parsed and the timeout is set."""
        response = MagicMock()
        response.read.return_value = b'{"number": 42}'
        response.__enter__.return_value = response
        with patch("urllib.request.urlopen", return_value=response) as urlopen:
            result = item_event.fetch_pull_request(42, "fake", "owner/repo")
        self.assertEqual(42, result["number"])
        self.assertEqual(30, urlopen.call_args.kwargs["timeout"])

    def test_fetch_url_error_raises(self) -> None:
        """A URL error is downgraded to RuntimeError (fail closed)."""
        with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("boom")):
            with self.assertRaises(RuntimeError):
                item_event.fetch_pull_request(42, "fake", "owner/repo")


class CurrentPullRequestTests(unittest.TestCase):
    """Settling re-fetches only opened and unlabeled events with a positive delay."""

    def test_opened_event_sleeps_and_refetches(self) -> None:
        """An opened event with delay sleeps and returns the fresh payload."""
        event = make_event("opened", body="snapshot")
        fresh = {"number": 42, "body": "Closes #7"}
        sleeps: list[float] = []
        with (
            patch.object(time, "sleep", side_effect=lambda seconds: sleeps.append(seconds)),
            patch.object(item_event, "fetch_pull_request", return_value=fresh) as fetch,
        ):
            result = item_event.current_pull_request(event, "fake", "owner/repo", "30")
        self.assertEqual([30.0], sleeps)
        fetch.assert_called_once_with(42, "fake", "owner/repo")
        self.assertEqual("Closes #7", result["body"])

    def test_unlabeled_event_sleeps_and_refetches(self) -> None:
        """An unlabeled event with delay sleeps and returns the fresh payload."""
        event = make_event("unlabeled", body="snapshot")
        fresh = {"number": 42, "body": "Closes #7"}
        sleeps: list[float] = []
        with (
            patch.object(time, "sleep", side_effect=lambda seconds: sleeps.append(seconds)),
            patch.object(item_event, "fetch_pull_request", return_value=fresh) as fetch,
        ):
            result = item_event.current_pull_request(event, "fake", "owner/repo", "30")
        self.assertEqual([30.0], sleeps)
        fetch.assert_called_once_with(42, "fake", "owner/repo")
        self.assertEqual("Closes #7", result["body"])

    def test_other_actions_use_snapshot_without_sleep(self) -> None:
        """Other actions return the snapshot without sleeping or fetching."""
        for action in ("synchronize", "reopened", "labeled"):
            with self.subTest(action=action):
                event = make_event(action)
                with (
                    patch.object(time, "sleep") as sleep,
                    patch.object(item_event, "fetch_pull_request") as fetch,
                ):
                    result = item_event.current_pull_request(event, "fake", "owner/repo", "30")
                sleep.assert_not_called()
                fetch.assert_not_called()
                self.assertIs(event["pull_request"], result)

    def test_opened_without_delay_uses_snapshot(self) -> None:
        """A zero delay disables settling even on opened events."""
        event = make_event("opened")
        with (
            patch.object(time, "sleep") as sleep,
            patch.object(item_event, "fetch_pull_request") as fetch,
        ):
            result = item_event.current_pull_request(event, "fake", "owner/repo", "0")
        sleep.assert_not_called()
        fetch.assert_not_called()
        self.assertIs(event["pull_request"], result)

    def test_unlabeled_without_delay_uses_snapshot(self) -> None:
        """A zero delay disables settling even on unlabeled events."""
        event = make_event("unlabeled")
        with (
            patch.object(time, "sleep") as sleep,
            patch.object(item_event, "fetch_pull_request") as fetch,
        ):
            result = item_event.current_pull_request(event, "fake", "owner/repo", "0")
        sleep.assert_not_called()
        fetch.assert_not_called()
        self.assertIs(event["pull_request"], result)

    def test_settled_actions_require_token_and_repo(self) -> None:
        """Settling without token or repository raises RuntimeError."""
        for action in ("opened", "unlabeled"):
            with self.subTest(action=action):
                event = make_event(action)
                with self.assertRaises(RuntimeError):
                    item_event.current_pull_request(event, "", "owner/repo", "30")
                with self.assertRaises(RuntimeError):
                    item_event.current_pull_request(event, "fake", "", "30")

    def test_api_failure_propagates(self) -> None:
        """A failing re-fetch raises RuntimeError so callers fail closed."""
        for action in ("opened", "unlabeled"):
            with self.subTest(action=action):
                event = make_event(action)
                with (
                    patch.object(time, "sleep"),
                    patch.object(item_event, "fetch_pull_request", side_effect=RuntimeError("boom")),
                ):
                    with self.assertRaises(RuntimeError):
                        item_event.current_pull_request(event, "fake", "owner/repo", "30")

    def test_event_without_pull_request_raises(self) -> None:
        """An event without a pull request raises RuntimeError."""
        with self.assertRaises(RuntimeError):
            item_event.current_pull_request({"action": "opened"}, "fake", "owner/repo", "0")


if __name__ == "__main__":
    unittest.main()
