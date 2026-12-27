---
id: EG-DEV-40
title: Commits disclose the responsible operator
enforcement: pipeline
binding: MUST
last-change: 2.1.0
---

<!-- SPDX-License-Identifier: MIT -->

<!-- SPDX-FileCopyrightText: 2026 The engineering-guidelines contributors -->

# Commits disclose the responsible operator

## Purpose

Responsibility stays with the operator; AI involvement in commits is transparent. The exact attribution format is flexible — what matters is that AI involvement
is disclosed.

## Rule

AI involvement in **commits** is disclosed. For this rule, the human co-author and the operator are the same person, and a `Co-Authored-By` trailer naming that
person is the operator proof when AI performed the work. The attribution format is flexible:

- **No attribution at all** = human contribution (acceptable)
- **Known AI tool as `Co-Authored-By`** = sufficient attribution (no separate model line needed)
- **Model line** (`AI: <model>` or `Assisted-by: <model>`) is optional but recommended
- When **AI is the author**, a **human co-author** must be present:
  - With human co-author → **Warning** (soft fail, pipeline continues)
  - Without human co-author → **Error** (blocking)

### Severity overview

| Scenario | Author | Co-Author | Model line | Severity |
|---|---|---|---|---|
| AI as author + human co-author | AI tool | Human | (optional) | ⚠️ Warning (soft fail) |
| AI as author, no human co-author | AI tool | — | (optional) | ❌ Error (blocking) |
| Human as author + AI co-author | Human | AI tool | (optional) | ✅ OK |
| Minimal attribution | Human | — | `Assisted-by: <model>` | ✅ OK |
| Human only | Human | — | (none) | ✅ OK |

## Examples

### ✅ Good

```text
# Human is author, AI is co-author (sufficient — no model line needed)
Author: John Doe <john@example.com>
Co-Authored-By: Mistral Vibe <vibe@mistral.ai>
```

```text
# Human is author, AI is co-author with model line
Author: John Doe <john@example.com>
Co-Authored-By: Mistral Vibe <vibe@mistral.ai>
AI: mistral-large-4-0
```

```text
# Minimal — only model named
Author: John Doe <john@example.com>
Assisted-by: mistral-large-4-0
```

```text
# Pure human contribution — no attribution needed
Author: John Doe <john@example.com>
```

### ⚠️ Warning (soft fail — pipeline continues)

```text
# AI is author WITH human co-author
Author: Mistral Vibe <vibe@mistral.ai>
Co-Authored-By: John Doe <john@example.com>
# Warning: AI as primary author (soft fail)
```

### ❌ Bad (blocking error)

```text
# AI is author WITHOUT human co-author
Author: Mistral Vibe <vibe@mistral.ai>
# Error: no human operator identified
```

## Enforcement

- **Pipeline**: `.github/workflows/tools/check_ai_attribution.py` checks AI-attribution in commits
- **Errors** (blocking):
  - AI as author without human co-author
- **Warnings** (soft fail, pipeline continues):
  - AI as author with human co-author
- **Known AI tool as Co-Authored-By** = sufficient attribution
- Exit code 0 = success (warnings allowed), exit code 1 = errors (blocking)

## References

- Tool: `.github/workflows/tools/check_ai_attribution.py`
- Related: EG-SEC-12 (Authorship appears only in allowed places)
