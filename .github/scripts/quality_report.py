"""Publish the CI quality report of this workflow run.

On a pull request: creates or updates exactly one PR comment carrying the marker
`<!--ci-quality-report-->` (GITHUB_TOKEN, `pull-requests: write`), so the report of the
newest commit replaces the previous one instead of stacking comments. On a push to main: appends the
same report to the job step summary. The log files under `.ci-reports/` are written by the CI
steps; the step outcomes arrive as environment variables. The GitHub API is reached with `urllib`
so the script needs only the runner's stock python3. Publishing must never be the reason a run
looks red: any problem while publishing is printed to the job log and swallowed.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import urllib.request

MARKER = "<!--ci-quality-report-->"
LOG_DIR = pathlib.Path(".ci-reports")
MAX_LOG_LINES = 2000
# secret-shaped values are redacted before log tails are published to a PR comment or job
# summary (the repository is public); group 1..n-1 are kept, the last group is the secret
_REDACT_RULES = [
    # known token prefixes (GitHub classic/fine-grained/other, OpenAI-style keys, JWTs)
    re.compile(
        r"\b(ghp_[A-Za-z0-9]{20,}|gho_[A-Za-z0-9]{20,}|ghs_[A-Za-z0-9]{20,}"
        r"|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9]{20,}"
        r"|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})\b"
    ),
    # key=value / key: value assignments of secret-sounding names
    re.compile(
        r"(?i)\b(authorization|api[_-]?key|access[_-]?token|refresh[_-]?token"
        r"|client[_-]?secret|secret|password|passwd)(\s*[:=]\s*)([^\s,;&]+)"
    ),
    # Bearer credentials in headers
    re.compile(r"(?i)\b(bearer)(\s+)([A-Za-z0-9._~+/=-]{8,})"),
]


def _redact_match(match: re.Match[str]) -> str:
    """Keeps the non-secret leading groups of a redaction rule, replaces the trailing secret group."""
    if match.lastindex and match.lastindex >= 2:
        kept = "".join(match.group(i) or "" for i in range(1, match.lastindex))
        return kept + "<redacted>"
    return "<redacted>"


def redact(text: str) -> str:
    """Replaces secret-shaped values in log text with a redaction marker.

    Args:
        text: Raw log text.

    Returns:
        The text with all _REDACT_RULES matches redacted.
    """
    for rule in _REDACT_RULES:
        text = rule.sub(_redact_match, text)
    return text


# GitHub rejects over-long issue comments with HTTP 422, so the assembled report
# must stay safely below the documented 65536-character comment limit; the log
# tails are shrunk step by step until the body fits (see build_report).
MAX_BODY_CHARS = 60000
MIN_LOG_LINES = 20


def worker_floor() -> str:
    """The coverage floor for the worker-tests section title, parsed from ci.yml.

    The gate value lives in .github/workflows/ci.yml as --cov-fail-under=N;
    parsing it here keeps the report label in sync instead of hardcoding it.

    Returns:
        The floor as a string ("75"), or "?" when ci.yml is unreadable.
    """
    ci_yml = pathlib.Path(__file__).resolve().parents[1] / "workflows" / "ci.yml"
    try:
        text = ci_yml.read_text(encoding="utf-8")
    except OSError:
        return "?"
    match = re.search(r"--cov-fail-under=(\d+)", text)
    return match.group(1) if match else "?"


# (outcome env var, section title, log file name)
SECTIONS = [
    ("APT", "system tools for OCRmyPDF", "apt.log"),
    ("SYNC", "uv sync from the committed lock", "sync.log"),
    ("UV_AUDIT", "uv audit vs uv.lock, known vulnerabilities (gate)", "uv-audit.log"),
    (
        "BUN_AUDIT",
        "bun audit vs bun.lock, known vulnerabilities (gate)",
        "bun-audit.log",
    ),
    ("BUN_INSTALL", "bun install from the committed lock", "bun-install.log"),
    ("ACTIONLINT", "actionlint on .github/workflows (gate)", "actionlint.log"),
    ("ZIZMOR", "zizmor security audit on .github/workflows (gate)", "zizmor.log"),
    ("DOCKER_BASE", "docker base image vs requires-python (gate)", "docker-base.log"),
    ("HADOLINT", "hadolint on deploy/docker/Dockerfile.worker (gate)", "hadolint.log"),
    ("DOCKER_BUILD", "docker build of the workflows stage", "docker-build.log"),
    ("TRIVY", "trivy image scan, HIGH/CRITICAL fail (gate)", "trivy.log"),
    ("RUFF", "ruff lint (gate)", "ruff.log"),
    ("RUFF_FIXDIFF", "ruff autofix diff (onboarding helper)", "ruff-fixdiff.log"),
    ("RUFF_FORMAT", "ruff formatting (gate)", "ruff-format.log"),
    ("SEMGREP", "semgrep workflow rules (gate)", "semgrep.log"),
    (
        "SEMGREP_REPO",
        "semgrep repo-wide secrets/security/owasp (gate)",
        "semgrep-repo.log",
    ),
    (
        "SKILL_DRIFT",
        "vendored .agents skill scripts match the pinned capability package (gate)",
        "skill-drift.log",
    ),
    ("GITLEAKS", "gitleaks secret scan of the working tree (gate)", "gitleaks.log"),
    ("TRIVY_CONFIG", "trivy config scan of the Dockerfile (gate)", "trivy-config.log"),
    ("MYPY", "mypy strict (gate)", "mypy.log"),
    (
        "WORKER_TESTS",
        f"worker tests + coverage, floor {worker_floor()}% (gate)",
        "worker-tests.log",
    ),
    ("CLI_TESTS", "cli tests (gate)", "cli-tests.log"),
    ("UTILS_TESTS", "utils tests (gate)", "utils-tests.log"),
    (
        "CODEQL_ALERTS",
        "codeql alerts on the PR head, high/critical open (gate)",
        "codeql-alerts.log",
    ),
]

ICONS = {"success": "✅", "failure": "❌", "skipped": "⏭️"}
STATUSES = {"success": "passed", "failure": "FAILED", "skipped": "skipped"}


def read_tail(name: str, max_lines: int = MAX_LOG_LINES) -> str:
    """The last lines of a step log, in a fenced block, ready to embed."""
    path = LOG_DIR / name
    if not path.is_file():
        return "_no output recorded_"
    lines = redact(path.read_text(encoding="utf-8", errors="replace")).splitlines()
    if len(lines) > max_lines:
        lines = [
            f"_... {len(lines) - max_lines} earlier lines cut ..._",
            *lines[-max_lines:],
        ]
    if not lines:
        return "_empty_"
    return "```\n" + "\n".join(lines) + "\n```"


def versions() -> str:
    """The tool versions line for the report, empty when versions.log is absent."""
    path = LOG_DIR / "versions.log"
    if not path.is_file():
        return ""
    parts = [
        line.strip()
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines()
        if line.strip()
    ]
    return "\n**Tools:** " + " · ".join(parts) + "\n" if parts else ""


def build_body(max_lines: int = MAX_LOG_LINES) -> str:
    """One markdown report: the outcome of every gate, then each log in a foldable section."""
    env = os.environ
    lines = [MARKER, "## CI quality report", ""]
    failed: list[str] = []
    for key, title, _log in SECTIONS:
        outcome = env.get(key)
        lines.append(
            f"{ICONS.get(outcome, '❓')} **{title}** - {STATUSES.get(outcome, 'not reached')}"
        )
        if outcome == "failure":
            failed.append(title)
    if failed:
        lines += ["", "⚠️ **Gates failed. Do not merge.**"]
    lines += ["", versions()]
    for _key, title, log in SECTIONS:
        lines += [
            f"<details><summary>{title}</summary>",
            "",
            read_tail(log, max_lines),
            "",
            "</details>",
            "",
        ]
    return "\n".join(lines)


def build_report() -> str:
    """The report, with per-section log tails shrunk until the body fits the comment limit.

    Without the cap, a full run embeds tens of thousands of log lines and GitHub
    answers the comment create/update with HTTP 422 (body too long), so the report
    would only appear in the job log, never on the PR.
    """
    cap = MAX_LOG_LINES
    body = build_body(cap)
    while len(body) > MAX_BODY_CHARS and cap > MIN_LOG_LINES:
        cap = max(MIN_LOG_LINES, cap // 2)
        body = build_body(cap)
    if cap < MAX_LOG_LINES:
        body += (
            f"\n_Log tails capped at {cap} lines per section to fit the "
            "GitHub comment size limit._\n"
        )
    if len(body) > MAX_BODY_CHARS:
        cut = body.rfind("\n", 0, MAX_BODY_CHARS - 300)
        body = (
            body[:cut]
            + "\n\n_... report truncated to fit the GitHub comment size limit ..._\n"
        )
    return body


def api_headers(token: str) -> dict[str, str]:
    """Standard GitHub API headers for the authenticated GITHUB_TOKEN."""
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
    }


def upsert_comment(repository: str, pr_number: int, body: str) -> None:
    """Create or update the marker PR comment on GitHub; print instead when unconfigured."""
    token = os.environ.get("GITHUB_TOKEN", "")
    if not repository or not token:
        print("REPOSITORY or GITHUB_TOKEN missing; report printed to the log instead")
        print(body)
        return
    headers = api_headers(token)
    comments_url = f"https://api.github.com/repos/{repository}/issues/{pr_number}/comments?per_page=100"
    existing_id: int | None = None
    with urllib.request.urlopen(
        urllib.request.Request(comments_url, headers=headers)
    ) as response:
        for comment in json.load(response):
            if MARKER in (comment.get("body") or ""):
                existing_id = comment["id"]
                break
    request = urllib.request.Request(
        f"https://api.github.com/repos/{repository}/issues/comments/{existing_id}"
        if existing_id
        else comments_url,
        data=json.dumps({"body": body}).encode("utf-8"),
        headers=headers,
        method="PATCH" if existing_id else "POST",
    )
    with urllib.request.urlopen(request) as response:
        response.read()
    print("Quality report published to the PR")


def main() -> None:
    """Publish the report to the PR or the job summary; publishing never fails the run."""
    body = build_report()
    pr_number = os.environ.get("PR_NUMBER", "")
    try:
        if pr_number.isdigit():
            upsert_comment(os.environ.get("REPOSITORY", ""), int(pr_number), body)
            return
        summary = os.environ.get("GITHUB_STEP_SUMMARY", "")
        if summary and pathlib.Path(summary).parent.is_dir():
            with open(summary, "a", encoding="utf-8") as handle:
                handle.write(body + "\n")
        else:
            print(body)
    except (
        Exception
    ) as error:  # publishing is best-effort; the report goes to the job log
        detail = ""
        read = getattr(error, "read", None)
        if callable(read):
            try:
                detail = read().decode("utf-8", "replace")[:500]
            except Exception:
                detail = ""
        suffix = f"; {detail}" if detail else ""
        print(
            f"Quality report could not be published ({error!r}{suffix}); report follows:"
        )
        print(body)


if __name__ == "__main__":
    main()
