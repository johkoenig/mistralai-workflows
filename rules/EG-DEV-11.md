---
id: EG-DEV-11
title: Versions follow Semantic Versioning
enforcement: pipeline
binding: MUST
last-change: 2.0.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Versions follow Semantic Versioning

## Purpose

Deterministic versions; exactly one tagged release commit makes releases unambiguously identifiable.

## Rule

Version numbers follow [Semantic Versioning 2.0.0](https://semver.org/):

- **MAJOR** version for incompatible API changes
- **MINOR** version for backwards-compatible functionality
- **PATCH** version for backwards-compatible bug fixes
- **Pre-release suffixes** (dev, alpha, rc) for development, never tagged
- Each release has **exactly one commit** that carries the release version without suffix
- That commit is **tagged** — release tags are the only tags
- When the release commit is prepared, every rule whose `last-change` marker is a pre-release is stamped with the release version
- After a release, work continues directly with the next dev version

## Examples

### ✅ Good

```text
1.0.0          # first stable release
1.1.0          # new feature, backwards compatible
1.1.1          # bug fix
2.0.0-dev.0    # development version (never tagged)
2.0.0-rc.1     # release candidate (never tagged)
```

### ❌ Bad

```text
v1.0           # missing patch version
1.0.0-beta     # beta tagged (only release tags allowed)
2024.01.15     # date-based versioning
```

## Enforcement

- **Pipeline**: Release tagging checked in CI
- `.github/workflows/tools/stamp_release_markers.py` stamps release markers
- Violations are blocking

## References

- External: [Semantic Versioning](https://semver.org/)
- Related: EG-DEV-10 (Commit messages follow Conventional Commits)
- Tool: `.github/workflows/tools/stamp_release_markers.py`
- ADR: [ADR-0002](../docs/adr/0002-rule-metadata-last-change.md)
