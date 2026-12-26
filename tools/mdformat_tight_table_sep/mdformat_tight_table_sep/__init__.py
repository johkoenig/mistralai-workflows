# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""mdformat parser extension: render table separator rows without spaces.

mdformat-gfm pads table cells so the pipes align, which also puts spaces around
the dashes of the separator row (`| --- |`). This plugin post-processes every
rendered table and strips the spaces from the separator row, so the
deterministic formatter output uses `|----|:---|` style and `mdformat --check`
enforces it as a blocking gate.
"""

import re
from collections.abc import Mapping
from typing import Any

_DELIMITER_LINE = re.compile(r"^\|[\s:\-|]+\|$")

RENDERERS: Mapping[str, Any] = {}


def _tighten_separator(text: str, node: Any, context: Any) -> str:
    """Remove padding spaces from the table separator row.

    Args:
        text (str): The rendered markdown text.
        node (Any): The markdown-it node (unused).
        context (Any): The markdown-it rendering context (unused).

    Returns:
        str: The text with the separator row tightened.
    """
    lines = text.split("\n")
    if len(lines) >= 2 and _DELIMITER_LINE.match(lines[1]):
        lines[1] = lines[1].replace(" ", "")
    return "\n".join(lines)


def update_mdit(mdit: Any) -> None:
    """No parser changes; the tables plugin (mdformat-gfm) provides the table token.

    Args:
        mdit (Any): The mdformat parser instance (unused).
    """


POSTPROCESSORS: Mapping[str, Any] = {"table": _tighten_separator}
