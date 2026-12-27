# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Check required repository files, package layout, and dependabot contracts."""

from pathlib import Path
from typing import Any

REQUIRED_FILES = (
    "LICENSE",
    "README.md",
    "CONTRIBUTING.md",
    "AGENTS.md",
    "SECURITY.md",
    "AUTHORS.md",
    "THIRD-PARTY-LICENSES.md",
    ".github/CODEOWNERS",
    ".github/PULL_REQUEST_TEMPLATE.md",
    ".github/dependabot.yml",
    ".eg.yaml",
)
PYTHON_PACKAGES = (
    ("apps/worker", "worker"),
    ("packages/py/cli", "cli"),
    ("packages/py/env", "env"),
    ("packages/py/utils", "utils"),
)

# EG-SEC-31 requires the updater to run at least weekly; only these schedule
# intervals meet that minimum (daily is more frequent than weekly).
MINIMUM_SCHEDULE_INTERVALS = frozenset({"daily", "weekly"})

# EG-SEC-31 requires minor and patch updates of one ecosystem to share a single
# pull request; a group qualifies when its update-types cover both.
REQUIRED_GROUP_UPDATE_TYPES = frozenset({"minor", "patch"})

# EG-SEC-31 requires major updates to stay separate; this update type must
# never appear in a group.
MAJOR_UPDATE_TYPE = "major"


def _strip_comment(line: str) -> str:
    """Remove a trailing YAML comment from a line, respecting quoted scalars.

    Args:
        line (str): Raw line without its line break.

    Returns:
        str: The line without any trailing comment.
    """
    in_single = False
    in_double = False
    for index, char in enumerate(line):
        if char == "'" and not in_double:
            in_single = not in_single
        elif char == '"' and not in_single:
            in_double = not in_double
        elif (
            char == "#"
            and not in_single
            and not in_double
            and (index == 0 or line[index - 1] in " \t")
        ):
            return line[:index]
    return line


def _content_lines(text: str) -> list[tuple[int, str]]:
    """Collect the parseable lines of a YAML document as (indent, content) pairs.

    Blank lines and comments are dropped; indentation is counted in spaces.

    Args:
        text (str): The YAML document.

    Returns:
        list[tuple[int, str]]: One (indent, stripped content) pair per line.
    """
    lines: list[tuple[int, str]] = []
    for raw in text.splitlines():
        line = _strip_comment(raw).rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        lines.append((indent, line.strip()))
    return lines


def _parse_scalar(text: str) -> str:
    """Parse a plain or quoted YAML scalar.

    Args:
        text (str): Raw scalar text.

    Returns:
        str: The scalar value without surrounding quotes.
    """
    value = text.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def _parse_type_list(text: str) -> list[str]:
    """Parse an update-types value: a flow list or a single scalar.

    Args:
        text (str): Raw value text after the `update-types:` key.

    Returns:
        list[str]: The listed update types as plain scalars.
    """
    value = text.strip()
    if value.startswith("[") and value.endswith("]"):
        inner = value[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(part) for part in inner.split(",")]
    return [_parse_scalar(value)]


def _block_end(lines: list[tuple[int, str]], start: int, parent_indent: int) -> int:
    """Return the exclusive end index of the block nested under a key line.

    The block covers the lines from `start` on that are indented deeper than
    `parent_indent`.

    Args:
        lines (list[tuple[int, str]]): (indent, content) pairs of the document.
        start (int): Index of the first line of the nested block.
        parent_indent (int): Indentation of the key that owns the block.

    Returns:
        int: Exclusive end index of the nested block.
    """
    end = start
    while end < len(lines) and lines[end][0] > parent_indent:
        end += 1
    return end


def _parse_schedule_interval(
    lines: list[tuple[int, str]], start: int, end: int
) -> str | None:
    """Return the interval scalar inside a schedule block, if present.

    Args:
        lines (list[tuple[int, str]]): (indent, content) pairs.
        start (int): Index of the first line of the schedule block.
        end (int): Exclusive end index of the schedule block.

    Returns:
        str | None: The interval value, or None when the block has no
            `interval` key.
    """
    for _indent, content in lines[start:end]:
        key, _, value = content.partition(":")
        if key.strip() == "interval":
            return _parse_scalar(value)
    return None


def _parse_groups(
    lines: list[tuple[int, str]], start: int, end: int
) -> list[dict[str, Any]]:
    """Parse the groups mapping inside an update entry.

    Args:
        lines (list[tuple[int, str]]): (indent, content) pairs.
        start (int): Index of the first line of the groups block.
        end (int): Exclusive end index of the groups block.

    Returns:
        list[dict[str, Any]]: One {"name": str, "update_types": list[str] | None}
            dict per group; update_types is None when the group omits the key
            (Dependabot then includes all update types in the group).

    Raises:
        ValueError: When a group uses an unsupported flow mapping.
    """
    groups: list[dict[str, Any]] = []
    index = start
    while index < end:
        indent, content = lines[index]
        if content.startswith("- "):
            index += 1
            continue
        key, _, value = content.partition(":")
        name = key.strip()
        if not name:
            index += 1
            continue
        if value.strip():
            raise ValueError(f"unsupported flow mapping for group {name!r}")
        block_end = _block_end(lines, index + 1, indent)
        update_types: list[str] | None = None
        cursor = index + 1
        while cursor < block_end:
            child_indent, child_content = lines[cursor]
            child_key, _, child_value = child_content.partition(":")
            if child_key.strip() == "update-types":
                if child_value.strip():
                    update_types = _parse_type_list(child_value)
                    cursor += 1
                    continue
                # Block sequence: items on the following lines, indented
                # deeper than the key or at the same indent (YAML allows
                # indentless sequences).
                items_end = cursor + 1
                while items_end < block_end:
                    item_indent, item_content = lines[items_end]
                    if item_indent < child_indent:
                        break
                    if item_indent == child_indent and not item_content.startswith(
                        "- "
                    ):
                        break
                    items_end += 1
                update_types = [
                    _parse_scalar(item_content[1:].strip())
                    for _item_indent, item_content in lines[cursor + 1 : items_end]
                    if item_content.startswith("- ")
                ]
                cursor = items_end
                continue
            cursor += 1
        groups.append({"name": name, "update_types": update_types})
        index = block_end
    return groups


def _parse_entry(lines: list[tuple[int, str]], start: int, end: int) -> dict[str, Any]:
    """Parse one update entry from its line range.

    Args:
        lines (list[tuple[int, str]]): (indent, content) pairs of the document.
        start (int): Index of the entry's sequence item line.
        end (int): Exclusive end index of the entry's lines.

    Returns:
        dict[str, Any]: The entry with the keys `ecosystem`, `directory`,
            `interval`, and `groups` (see _parse_dependabot_entries).

    Raises:
        ValueError: When the entry is empty or uses an unsupported construct.
    """
    indent, content = lines[start]
    if content == "-":
        # The entry mapping starts on the following line.
        if start + 1 >= end:
            raise ValueError("empty update entry")
        key_indent = lines[start + 1][0]
        key_lines = lines[start + 1 : end]
    else:
        body = content[1:]
        stripped = body.lstrip(" ")
        key_indent = indent + (len(body) - len(stripped)) + 1
        key_lines = [(key_indent, stripped)] + lines[start + 1 : end]

    entry: dict[str, Any] = {
        "ecosystem": None,
        "directory": None,
        "interval": None,
        "groups": [],
    }
    index = 0
    while index < len(key_lines):
        line_indent, line_content = key_lines[index]
        if line_indent != key_indent or ":" not in line_content:
            index += 1
            continue
        key, _, value = line_content.partition(":")
        key = key.strip()
        value = value.strip()
        if key == "package-ecosystem":
            entry["ecosystem"] = _parse_scalar(value)
        elif key == "directory":
            entry["directory"] = _parse_scalar(value)
        elif key == "schedule":
            if value:
                raise ValueError(f"unsupported flow mapping for schedule: {value}")
            block_end = _block_end(key_lines, index + 1, key_indent)
            entry["interval"] = _parse_schedule_interval(
                key_lines, index + 1, block_end
            )
            index = block_end
            continue
        elif key == "groups":
            if value:
                raise ValueError(f"unsupported flow mapping for groups: {value}")
            block_end = _block_end(key_lines, index + 1, key_indent)
            entry["groups"] = _parse_groups(key_lines, index + 1, block_end)
            index = block_end
            continue
        index += 1
    return entry


def _parse_dependabot_entries(text: str) -> list[dict[str, Any]]:
    """Parse the update entries of a dependabot.yml document (stdlib-only).

    The parser covers the YAML subset of the repository configuration: a
    top-level `updates:` sequence of mappings with nested `schedule:` and
    `groups:` mappings, flow-style lists, and block sequences.

    Args:
        text (str): The dependabot.yml document.

    Returns:
        list[dict[str, Any]]: One dict per update entry with the keys
            `ecosystem`, `directory`, `interval` (str or None), and `groups`
            (a list of {"name": str, "update_types": list[str] | None} dicts;
            update_types is None when the group omits the key).

    Raises:
        ValueError: When the document has no top-level `updates:` key or uses
            an unsupported construct.
    """
    lines = _content_lines(text)
    updates_indent: int | None = None
    index = 0
    for position, (indent, content) in enumerate(lines):
        if content == "updates:":
            updates_indent = indent
            index = position + 1
            break
    if updates_indent is None:
        raise ValueError("no top-level 'updates:' key found")

    entries: list[dict[str, Any]] = []
    while index < len(lines):
        indent, content = lines[index]
        if indent <= updates_indent:
            break
        if content == "-" or content.startswith("- "):
            end = _block_end(lines, index + 1, indent)
            entries.append(_parse_entry(lines, index, end))
            index = end
        else:
            index += 1
    return entries


def dependabot_errors(root: Path) -> list[str]:
    """Return EG-SEC-31 violations of the dependabot configuration under root.

    Every update entry must run at least weekly and group minor and patch
    updates into a single pull request, while major updates stay separate. A
    group that omits `update-types` includes all update types (Dependabot
    default) and therefore groups majors as well.

    Args:
        root (Path): Repository root to inspect.

    Returns:
        list[str]: Human-readable violations; empty when every ecosystem entry
            satisfies EG-SEC-31. An absent .github/dependabot.yml yields no
            errors here; the required-file check reports it.
    """
    path = root / ".github" / "dependabot.yml"
    if not path.is_file():
        return []
    try:
        entries = _parse_dependabot_entries(path.read_text(encoding="utf-8"))
    except ValueError as error:
        return [f"dependabot configuration is not parseable: {error}"]
    errors: list[str] = []
    if not entries:
        errors.append(
            "dependabot.yml declares no update entries: .github/dependabot.yml"
        )
    for entry in entries:
        ecosystem = entry["ecosystem"] or "unknown ecosystem"
        directory = entry["directory"] or "unknown directory"
        label = f"{ecosystem} ({directory})"
        interval = entry["interval"]
        if interval is None:
            errors.append(
                f"{label}: missing schedule interval"
                " (EG-SEC-31 requires at least weekly)"
            )
        elif interval not in MINIMUM_SCHEDULE_INTERVALS:
            errors.append(
                f"{label}: schedule interval {interval!r} is less frequent than"
                " weekly (EG-SEC-31)"
            )
        groups = entry["groups"]
        if not any(
            group["update_types"] is not None
            and REQUIRED_GROUP_UPDATE_TYPES.issubset(group["update_types"])
            for group in groups
        ):
            errors.append(
                f"{label}: no group covers minor and patch updates"
                " (EG-SEC-31 requires a single grouped pull request)"
            )
        for group in groups:
            update_types = group["update_types"]
            if update_types is None or MAJOR_UPDATE_TYPE in update_types:
                errors.append(
                    f"{label}: group {group['name']!r} groups major updates"
                    " (EG-SEC-31 requires majors to stay separate)"
                )
    return errors


def contract_errors(root: Path) -> list[str]:
    """Return all repository-contract violations found under a root.

    Args:
        root (Path): Repository root to inspect.

    Returns:
        list[str]: Human-readable violations; empty when the contract is satisfied.
    """
    errors: list[str] = []
    for relative in REQUIRED_FILES:
        if not (root / relative).is_file():
            errors.append(f"missing required file: {relative}")

    issue_templates = root / ".github/ISSUE_TEMPLATE"
    if not issue_templates.is_dir() or not any(issue_templates.glob("*.md")):
        errors.append("missing issue templates: .github/ISSUE_TEMPLATE/*.md")

    codeowners = root / ".github/CODEOWNERS"
    if codeowners.is_file():
        lines = codeowners.read_text(encoding="utf-8").splitlines()
        if not any(
            line.strip() and not line.lstrip().startswith("#") for line in lines
        ):
            errors.append("CODEOWNERS has no ownership rules: .github/CODEOWNERS")

    for project, package in PYTHON_PACKAGES:
        project_root = root / project
        if not (project_root / "pyproject.toml").is_file():
            errors.append(f"missing project configuration: {project}/pyproject.toml")
        package_dir = project_root / "src" / package
        relative = package_dir.relative_to(root).as_posix()
        if not package_dir.is_dir():
            errors.append(f"missing src layout: {relative}")
            continue
        if not (package_dir / "py.typed").is_file():
            errors.append(f"missing py.typed marker: {relative}/py.typed")

    errors.extend(dependabot_errors(root))
    return errors


def main() -> int:
    """Run the repository-contract check for the current checkout.

    Returns:
        int: Exit code 0 or 1.
    """
    root = Path(__file__).resolve().parent.parent.parent
    errors = contract_errors(root)
    for error in errors:
        print(error)
    if errors:
        return 1
    print(
        "Repository contract satisfied: required files, src layouts, py.typed"
        " markers, and the EG-SEC-31 dependabot schedule and grouping."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
