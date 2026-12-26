# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Check required repository files and Python package layout contracts."""

from pathlib import Path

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
        "Repository contract satisfied: required files, src layouts, and py.typed markers are present."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
