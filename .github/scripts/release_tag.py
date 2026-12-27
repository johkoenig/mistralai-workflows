# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Finalize validated releases on an exact main commit (release-tag workflow).

Adapted to this repository from the Engineering Guidelines release-tag pattern:
the version source is the five pyproject.toml files (one project version
everywhere), the release notes come from CHANGELOG.md, and the GitHub release
carries the sbom.spdx.json asset. The two-PR mainline flow (RELEASE.md) creates
no release/* branch: after the release PR merges into main, this script waits
for the exact-head CI aggregates and then creates the annotated tag vX.Y.Z and
the GitHub release. Development versions (PEP 440 `.devN`) and unchanged
versions are skipped, so the next-dev bump PR never triggers a tag.

Fail-closed: every guard raises ReleaseError, which is printed as
"Release error: ..." with exit code 1. Pure stdlib plus the `gh` CLI; the CI
wait uses GITHUB_TOKEN (checks: read), all writes use RELEASE_TOKEN.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time
from typing import Any

PYPROJECT_PATHS = (
    "pyproject.toml",
    "apps/worker/pyproject.toml",
    "packages/py/utils/pyproject.toml",
    "packages/py/cli/pyproject.toml",
    "packages/py/env/pyproject.toml",
)
CHANGELOG_NOTES = "CHANGELOG.md"
CHANGELOG_MIRROR = "CHANGELOG.de.md"
SBOM_ASSET = "sbom.spdx.json"
# Aggregate job names of the push-triggered main pipelines; the ruleset
# contexts are the job names without the workflow prefix (EG-DEV-50 pattern).
# The EG aggregate adopts the EG 2.1.0 reference name (issue #311 phase 2).
REQUIRED_CHECK_CONTEXTS = ("ci-gate", "DEV-50: all checks are green before merge")
# CI wait cadence: poll the check-runs endpoint every 10 s, give up after 600 s.
CI_POLL_SECONDS = 10
CI_WAIT_TIMEOUT_SECONDS = 600
# API calls time out after 30 s; pagination is capped at 100 pages.
API_TIMEOUT_SECONDS = 30
MAX_API_PAGES = 100
FINAL_VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
TAG_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
HEADING_RE_TEMPLATE = r"^## \[{version}\] - (\d{{4}}-\d{{2}}-\d{{2}})$"
SHA_RE = re.compile(r"^[0-9a-f]{40}$|^[0-9a-f]{64}$")


class ReleaseError(Exception):
    """A fail-closed release guard violation; printed with exit code 1."""


def _gh(args: list[str], token_env: str = "GH_TOKEN") -> str:
    """Run `gh api` and return stdout; raise ReleaseError on any failure.

    Args:
        args (list[str]): Arguments after `gh api` (endpoint plus flags).
        token_env (str): Environment variable holding the token (documentation
            only; gh reads GH_TOKEN from the environment).

    Returns:
        str: The command stdout.

    Raises:
        ReleaseError: When gh is missing, the token is unset, or the call fails.
    """
    if not os.environ.get("GH_TOKEN"):
        raise ReleaseError(f"{token_env} is required in the environment")
    try:
        result = subprocess.run(
            ["gh", "api", *args],
            capture_output=True,
            text=True,
            timeout=API_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ReleaseError(f"gh api failed to execute: {error}") from error
    if result.returncode != 0:
        raise ReleaseError(f"gh api {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def _gh_cli(args: list[str]) -> str:
    """Run a `gh` command (not the REST API) and return stdout.

    Args:
        args (list[str]): Arguments after `gh` (for example `release create`).

    Returns:
        str: The command stdout.

    Raises:
        ReleaseError: When gh is missing, the token is unset, or the call fails.
    """
    if not os.environ.get("GH_TOKEN"):
        raise ReleaseError("GH_TOKEN is required in the environment")
    try:
        result = subprocess.run(
            ["gh", *args],
            capture_output=True,
            text=True,
            timeout=API_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ReleaseError(f"gh failed to execute: {error}") from error
    if result.returncode != 0:
        raise ReleaseError(f"gh {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def _gh_json(args: list[str]) -> Any:
    """Run `gh api` and parse the JSON response.

    Args:
        args (list[str]): Arguments after `gh api`.

    Returns:
        Any: The decoded JSON payload.

    Raises:
        ReleaseError: When the call fails or the payload is not JSON.
    """
    try:
        return json.loads(_gh(args))
    except json.JSONDecodeError as error:
        raise ReleaseError(f"gh api returned invalid JSON: {error}") from error


def _gh_json_paginated(endpoint: str) -> list[Any]:
    """Collect a paginated list endpoint (Link-header pagination via gh).

    Args:
        endpoint (str): The repository endpoint, without pagination flags.

    Returns:
        list[Any]: All items of all pages.

    Raises:
        ReleaseError: When a page fails.
    """
    items: list[Any] = []
    separator = "&" if "?" in endpoint else "?"
    for page in range(1, MAX_API_PAGES + 1):
        batch = _gh_json([f"{endpoint}{separator}per_page=100&page={page}"])
        if not isinstance(batch, list):
            raise ReleaseError(f"{endpoint}: expected a JSON list")
        items.extend(batch)
        if len(batch) < 100:
            return items
    raise ReleaseError(f"{endpoint}: pagination exceeded {MAX_API_PAGES} pages")


def read_file_at_commit(repository: str, path: str, commit: str) -> str:
    """Read a UTF-8 text file at an exact commit through the contents API.

    Args:
        repository (str): "owner/repo".
        path (str): Repository-relative file path.
        commit (str): Full commit SHA.

    Returns:
        str: The decoded file content.

    Raises:
        ReleaseError: When the file is missing, too large, or not UTF-8.
    """
    payload = _gh_json([f"repos/{repository}/contents/{path}?ref={commit}"])
    if not isinstance(payload, dict) or payload.get("encoding") != "base64":
        raise ReleaseError(f"{path}@{commit}: expected a base64 contents payload")
    try:
        return base64.b64decode(payload["content"]).decode("utf-8")
    except (KeyError, ValueError, UnicodeDecodeError) as error:
        raise ReleaseError(
            f"{path}@{commit}: cannot decode content: {error}"
        ) from error


def project_versions_at_commit(repository: str, commit: str) -> dict[str, str]:
    """Read `project.version` of all five pyprojects at an exact commit.

    Args:
        repository (str): "owner/repo".
        commit (str): Full commit SHA.

    Returns:
        dict[str, str]: Mapping of pyproject path to version.

    Raises:
        ReleaseError: When a version is missing or the files disagree.
    """
    import tomllib

    versions: dict[str, str] = {}
    for path in PYPROJECT_PATHS:
        try:
            data = tomllib.loads(read_file_at_commit(repository, path, commit))
            version = data["project"]["version"]
        except (KeyError, tomllib.TOMLDecodeError) as error:
            raise ReleaseError(
                f"{path}@{commit}: no readable project.version"
            ) from error
        versions[path] = version
    if len(set(versions.values())) != 1:
        raise ReleaseError(
            f"pyprojects disagree at {commit}: {sorted(set(versions.values()))}"
        )
    return versions


def is_final_version(version: str) -> bool:
    """Whether the version is a plain release version X.Y.Z (no dev/rc suffix).

    Args:
        version (str): The project version string.

    Returns:
        bool: True only for a suffix-less X.Y.Z version.
    """
    return FINAL_VERSION_RE.match(version) is not None


def version_key(version: str) -> tuple[int, int, int]:
    """SemVer precedence key of a plain or v-prefixed X.Y.Z version.

    Args:
        version (str): Version "X.Y.Z" or "vX.Y.Z".

    Returns:
        tuple[int, int, int]: (major, minor, patch).

    Raises:
        ReleaseError: When the version is malformed.
    """
    match = TAG_RE.match(version) or FINAL_VERSION_RE.match(version)
    if match is None:
        raise ReleaseError(f"malformed version {version!r}")
    major, minor, patch = (int(group) for group in match.groups())
    return major, minor, patch


def validate_changelog(text: str, version: str, path: str) -> str:
    """Validate the released heading and extract the release notes section.

    Args:
        text (str): Changelog content.
        version (str): Released version "X.Y.Z".
        path (str): File name used in error messages.

    Returns:
        str: The release notes (lines between the heading and the next section).

    Raises:
        ReleaseError: When the heading is missing, duplicated, undated, or the
            notes are empty.
    """
    heading_re = re.compile(
        HEADING_RE_TEMPLATE.format(version=re.escape(version)), re.MULTILINE
    )
    matches = list(heading_re.finditer(text))
    if len(matches) != 1:
        raise ReleaseError(
            f"{path}: expected exactly one '## [{version}] - YYYY-MM-DD' heading, "
            f"found {len(matches)}"
        )
    start = matches[0].end()
    rest = text[start:]
    end_match = re.search(r"^(?:## |\[\d+\.\d+\.\d+\]: )", rest, re.MULTILINE)
    end = end_match.start() if end_match else len(rest)
    notes = rest[:end].strip()
    if not notes:
        raise ReleaseError(f"{path}: release notes for {version} are empty")
    return notes


def evaluate_check_runs(runs: list[dict[str, Any]], required: tuple[str, ...]) -> str:
    """Evaluate the newest check run per required context.

    Args:
        runs (list[dict[str, Any]]): Check runs of one commit.
        required (tuple[str, ...]): Required check-run names (job names).

    Returns:
        str: "success", "pending" (missing or still running), or "failed".
    """
    newest: dict[str, dict[str, Any]] = {}
    for run in runs:
        name = run.get("name")
        if name in required:
            current = newest.get(name)
            if current is None or int(run.get("id", 0)) > int(current.get("id", 0)):
                newest[name] = run
    for name in required:
        latest = newest.get(name)
        if latest is None or latest.get("status") != "completed":
            return "pending"
        if latest.get("conclusion") != "success":
            return "failed"
    return "success"


def wait_for_ci(repository: str, commit: str) -> None:
    """Poll the exact commit's check runs until the required aggregates pass.

    Args:
        repository (str): "owner/repo".
        commit (str): Full commit SHA of the main merge commit.

    Raises:
        ReleaseError: On a failed conclusion, a missing context after the
            timeout, or an API failure.
    """
    deadline = time.monotonic() + CI_WAIT_TIMEOUT_SECONDS
    while True:
        payload = _gh_json(
            [f"repos/{repository}/commits/{commit}/check-runs?per_page=100"]
        )
        runs = payload.get("check_runs", []) if isinstance(payload, dict) else []
        state = evaluate_check_runs(runs, REQUIRED_CHECK_CONTEXTS)
        if state == "success":
            print(f"CI green on {commit}: {', '.join(REQUIRED_CHECK_CONTEXTS)}")
            return
        if state == "failed":
            raise ReleaseError(f"CI on {commit} is not green; release aborted")
        if time.monotonic() >= deadline:
            raise ReleaseError(
                f"timed out waiting for {REQUIRED_CHECK_CONTEXTS} on {commit}"
            )
        time.sleep(CI_POLL_SECONDS)


def resolve_tag_commit(repository: str, tag: str) -> str:
    """Resolve a tag ref to the commit it points to (annotated or lightweight).

    Args:
        repository (str): "owner/repo".
        tag (str): Tag name with v prefix.

    Returns:
        str: The commit SHA the tag resolves to, or "" when the tag is missing.
    """
    try:
        ref = _gh_json([f"repos/{repository}/git/ref/tags/{tag}"])
    except ReleaseError:
        return ""
    sha = str(ref.get("object", {}).get("sha", ""))
    if ref.get("object", {}).get("type") == "tag":
        tag_object = _gh_json([f"repos/{repository}/git/tags/{sha}"])
        sha = str(tag_object.get("object", {}).get("sha", ""))
    return sha


def create_annotated_tag(repository: str, tag: str, commit: str) -> None:
    """Create an annotated tag object and its ref at the exact commit.

    Args:
        repository (str): "owner/repo".
        tag (str): Tag name with v prefix.
        commit (str): Full commit SHA to tag.
    """
    tag_object = _gh_json(
        [
            "-X",
            "POST",
            f"repos/{repository}/git/tags",
            "-f",
            f"tag={tag}",
            "-f",
            f"message=Release {tag}",
            "-f",
            f"object={commit}",
            "-f",
            "type=commit",
        ]
    )
    _gh_json(
        [
            "-X",
            "POST",
            f"repos/{repository}/git/refs",
            "-f",
            f"ref=refs/tags/{tag}",
            "-f",
            f"sha={tag_object['sha']}",
        ]
    )


def validate_tag_precedence(repository: str, tag: str) -> None:
    """Require the release version to be strictly newer than every other tag.

    Args:
        repository (str): "owner/repo".
        tag (str): The tag about to be created.

    Raises:
        ReleaseError: When another vX.Y.Z tag has the same or a higher version.
    """
    key = version_key(tag)
    for entry in _gh_json_paginated(f"repos/{repository}/tags"):
        other = entry.get("name", "") if isinstance(entry, dict) else ""
        if other == tag or TAG_RE.match(other) is None:
            continue
        if version_key(other) >= key:
            raise ReleaseError(
                f"tag {tag} is not newer than existing tag {other}; tags are never rewritten"
            )


def build_sbom(syft_bin: str, output: pathlib.Path) -> None:
    """Generate the SPDX SBOM of the checked-out release commit with syft.

    Args:
        syft_bin (str): Path to the pinned syft binary installed by the workflow.
        output (pathlib.Path): Destination of the SPDX JSON file.

    Raises:
        ReleaseError: When syft is missing or fails.
    """
    if not pathlib.Path(syft_bin).exists():
        raise ReleaseError(f"syft binary not found at {syft_bin}")
    result = subprocess.run(
        [syft_bin, ".", "-o", f"spdx-json={output}"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0 or not output.exists():
        raise ReleaseError(f"syft failed: {result.stderr.strip()[-500:]}")


def close_milestone(repository: str, version: str) -> None:
    """Close the milestone titled X.Y.Z when it exists (idempotent).

    Args:
        repository (str): "owner/repo".
        version (str): Released version without v prefix.
    """
    milestones = _gh_json_paginated(f"repos/{repository}/milestones?state=all")
    for milestone in milestones:
        if not isinstance(milestone, dict) or milestone.get("title") != version:
            continue
        if milestone.get("state") == "open":
            _gh_json(
                [
                    "-X",
                    "PATCH",
                    f"repos/{repository}/milestones/{milestone['number']}",
                    "-f",
                    "state=closed",
                ]
            )
        return


def create_release_with_sbom(
    repository: str, tag: str, commit: str, notes: str, syft_bin: str
) -> None:
    """Build the SBOM and create the GitHub release with the asset in one call.

    The asset is attached at creation because immutable releases reject later
    uploads. An already published release is verified idempotently instead.

    Args:
        repository (str): "owner/repo".
        tag (str): Tag name with v prefix.
        commit (str): Full commit SHA the release points to.
        notes (str): Release notes markdown.
        syft_bin (str): Path to the pinned syft binary.

    Raises:
        ReleaseError: On any guard violation or API failure.
    """
    existing: Any = None
    try:
        existing = _gh_json([f"repos/{repository}/releases/tags/{tag}"])
    except ReleaseError:
        pass
    if isinstance(existing, dict) and existing.get("id"):
        assets = existing.get("assets", [])
        names = [asset.get("name") for asset in assets if isinstance(asset, dict)]
        if SBOM_ASSET not in names:
            raise ReleaseError(f"release {tag} exists but lacks the {SBOM_ASSET} asset")
        print(f"release {tag} already published; nothing to do")
        return
    with tempfile.TemporaryDirectory() as directory:
        notes_file = pathlib.Path(directory) / "release-notes.md"
        notes_file.write_text(notes, encoding="utf-8")
        sbom_file = pathlib.Path(directory) / SBOM_ASSET
        build_sbom(syft_bin, sbom_file)
        _gh_cli(
            [
                "release",
                "create",
                tag,
                "--repo",
                repository,
                "--title",
                tag,
                "--notes-file",
                str(notes_file),
                "--target",
                commit,
                str(sbom_file),
            ]
        )


def health_check(repository: str, tag: str, commit: str, version: str) -> None:
    """Verify tag target, release with SBOM asset, and milestone state.

    Args:
        repository (str): "owner/repo".
        tag (str): Tag name with v prefix.
        commit (str): Expected commit SHA.
        version (str): Released version without v prefix.

    Raises:
        ReleaseError: When any health check fails.
    """
    problems: list[str] = []
    if resolve_tag_commit(repository, tag) != commit:
        problems.append(f"tag {tag} does not resolve to {commit}")
    try:
        release = _gh_json([f"repos/{repository}/releases/tags/{tag}"])
        names = [
            asset.get("name")
            for asset in release.get("assets", [])
            if isinstance(asset, dict)
        ]
        if SBOM_ASSET not in names:
            problems.append(f"release {tag} lacks the {SBOM_ASSET} asset")
    except ReleaseError:
        problems.append(f"release {tag} is missing")
    milestones = _gh_json_paginated(f"repos/{repository}/milestones?state=all")
    for milestone in milestones:
        if (
            isinstance(milestone, dict)
            and milestone.get("title") == version
            and milestone.get("state") != "closed"
        ):
            problems.append(f"milestone {version} is not closed")
    if problems:
        raise ReleaseError("; ".join(problems))
    print(f"health check passed for {tag}")


def run_automatic_release(repository: str, commit: str, previous: str) -> None:
    """Validate and finalize a release push to main (tag + release + SBOM).

    Args:
        repository (str): "owner/repo".
        commit (str): Full SHA of the main merge commit.
        previous (str): Full SHA of the previous main commit.

    Raises:
        ReleaseError: On any guard violation.
    """
    if SHA_RE.match(commit) is None or SHA_RE.match(previous) is None:
        raise ReleaseError("commit and previous-commit must be full lowercase SHAs")
    _gh_json([f"repos/{repository}/commits/{commit}"])
    versions = project_versions_at_commit(repository, commit)
    version = next(iter(versions.values()))
    if not is_final_version(version):
        print(f"development version {version} on main; skipping release finalization")
        return
    previous_versions = project_versions_at_commit(repository, previous)
    if set(previous_versions.values()) == {version}:
        print(f"no version rollover at {commit}; skipping release finalization")
        return
    tag = f"v{version}"
    notes = validate_changelog(
        read_file_at_commit(repository, CHANGELOG_NOTES, commit),
        version,
        CHANGELOG_NOTES,
    )
    validate_changelog(
        read_file_at_commit(repository, CHANGELOG_MIRROR, commit),
        version,
        CHANGELOG_MIRROR,
    )
    existing = resolve_tag_commit(repository, tag)
    if existing and existing != commit:
        raise ReleaseError(f"existing tag {tag} points to a different commit")
    if not existing:
        validate_tag_precedence(repository, tag)
        create_annotated_tag(repository, tag, commit)
    if resolve_tag_commit(repository, tag) != commit:
        raise ReleaseError(f"tag {tag} does not resolve to the exact commit {commit}")
    create_release_with_sbom(
        repository, tag, commit, notes, os.environ.get("SYFT_BIN", "/tmp/syft")
    )
    close_milestone(repository, version)
    health_check(repository, tag, commit, version)


def run_manual_release(repository: str, commit: str, tag: str) -> None:
    """Finalize a release from an explicit tag and commit (workflow_dispatch).

    Args:
        repository (str): "owner/repo".
        commit (str): Full commit SHA to tag.
        tag (str): Tag name with v prefix.

    Raises:
        ReleaseError: On any guard violation.
    """
    if SHA_RE.match(commit) is None:
        raise ReleaseError("commit must be a full lowercase SHA")
    if TAG_RE.match(tag) is None:
        raise ReleaseError(f"tag {tag!r} must be vX.Y.Z")
    _gh_json([f"repos/{repository}/commits/{commit}"])
    versions = project_versions_at_commit(repository, commit)
    version = next(iter(versions.values()))
    if tag != f"v{version}":
        raise ReleaseError(
            f"tag {tag} does not match the pyproject version {version} at {commit}"
        )
    if not is_final_version(version):
        raise ReleaseError(f"version {version} is not a final release version")
    notes = validate_changelog(
        read_file_at_commit(repository, CHANGELOG_NOTES, commit),
        version,
        CHANGELOG_NOTES,
    )
    validate_changelog(
        read_file_at_commit(repository, CHANGELOG_MIRROR, commit),
        version,
        CHANGELOG_MIRROR,
    )
    existing = resolve_tag_commit(repository, tag)
    if existing and existing != commit:
        raise ReleaseError(f"existing tag {tag} points to a different commit")
    if not existing:
        validate_tag_precedence(repository, tag)
        create_annotated_tag(repository, tag, commit)
    create_release_with_sbom(
        repository, tag, commit, notes, os.environ.get("SYFT_BIN", "/tmp/syft")
    )
    close_milestone(repository, version)
    health_check(repository, tag, commit, version)


def detect_phase(
    repository: str, commit: str, previous: str, tag: str | None
) -> tuple[str, str]:
    """Classify a push to main as release or skip.

    Args:
        repository (str): "owner/repo".
        commit (str): Full SHA of the push head.
        previous (str): Full SHA of the previous main commit.
        tag (str | None): Explicit tag for workflow_dispatch, else None.

    Returns:
        tuple[str, str]: (phase, version); phase is "release" or "skip".
    """
    if tag is not None:
        return "release", tag.lstrip("v")
    versions = project_versions_at_commit(repository, commit)
    version = next(iter(versions.values()))
    if not is_final_version(version):
        return "skip", version
    previous_versions = project_versions_at_commit(repository, previous)
    if set(previous_versions.values()) == {version}:
        return "skip", version
    return "release", version


def main() -> int:
    """CLI entry point: detect, wait-ci, or finalize a release.

    Returns:
        int: Exit code 0 on success; ReleaseError is printed with exit code 1.

    Raises:
        ReleaseError: On invalid CLI combinations (missing --previous-commit or --tag).
    """
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    detect = subparsers.add_parser("detect", help="classify a push to main")
    detect.add_argument("--repository", required=True)
    detect.add_argument("--commit", required=True)
    detect.add_argument("--previous-commit", required=True)
    detect.add_argument("--tag")
    wait_ci = subparsers.add_parser("wait-ci", help="wait for exact-head CI")
    wait_ci.add_argument("--repository", required=True)
    wait_ci.add_argument("--commit", required=True)
    finalize = subparsers.add_parser("finalize", help="tag and publish a release")
    finalize.add_argument("--repository", required=True)
    finalize.add_argument("--commit", required=True)
    finalize.add_argument("--automatic", action="store_true")
    finalize.add_argument("--previous-commit")
    finalize.add_argument("--tag")
    args = parser.parse_args()
    try:
        if args.command == "detect":
            phase, version = detect_phase(
                args.repository, args.commit, args.previous_commit, args.tag
            )
            output = os.environ.get("GITHUB_OUTPUT")
            line = f"phase={phase}\nversion={version}\n"
            if output:
                with open(output, "a", encoding="utf-8") as handle:
                    handle.write(line)
            else:
                print(line, end="")
        elif args.command == "wait-ci":
            wait_for_ci(args.repository, args.commit)
        elif args.automatic:
            if not args.previous_commit:
                raise ReleaseError("--automatic requires --previous-commit")
            run_automatic_release(args.repository, args.commit, args.previous_commit)
        else:
            if not args.tag:
                raise ReleaseError("manual finalize requires --tag")
            run_manual_release(args.repository, args.commit, args.tag)
    except ReleaseError as error:
        print(f"Release error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
