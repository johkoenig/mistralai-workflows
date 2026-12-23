// SPDX-License-Identifier: AGPL-3.0-only
// SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

// Pinned Conventional Commits rules, enforced in CI via @commitlint/cli (see ci.yml).
// Merge commits are excluded by the CI job (git rev-list --no-merges).
// EG-GIT-03: subject rules below plus body separated by one blank line and
// wrapped at 160 characters (body-leading-blank, body-max-line-length).

// Subject length is not a built-in rule; the subject is the header without
// the "type(scope): " prefix.
const subjectMaxLength = (parsed, when = "always", value = 72) => {
  const subject = parsed.subject ?? "";
  const within = subject.length <= value;
  const pass = when === "always" ? within : !within;
  return [pass, `subject must be at most ${value} characters (found ${subject.length})`];
};

export default {
  plugins: [{ rules: { "subject-max-length": subjectMaxLength } }],
  rules: {
    "type-enum": [
      2,
      "always",
      ["feat", "fix", "docs", "style", "refactor", "perf", "test", "build", "ci", "chore", "revert"],
    ],
    "type-empty": [2, "never"],
    "scope-empty": [2, "never"],
    "subject-empty": [2, "never"],
    "subject-full-stop": [2, "never", "."],
    "subject-max-length": [2, "always", 72],
    "body-leading-blank": [2, "always"],
    "body-max-line-length": [2, "always", 160],
  },
};
