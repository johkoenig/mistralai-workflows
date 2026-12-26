# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Unit tests for the pdf-vision helpers (#218): page-range resolution and the
Markdown sidecar builder. Pure logic, no I/O."""

import pytest
from worker.workflows.pdf.steps.pdf_vision import (
    build_vision_markdown,
    resolve_page_range,
)

pytestmark = pytest.mark.unit


class TestResolvePageRange:
    def test_defaults_cover_the_whole_document(self) -> None:
        pages, error = resolve_page_range(5, None, None)
        assert error is None
        assert pages == [1, 2, 3, 4, 5]

    def test_inclusive_subrange(self) -> None:
        pages, error = resolve_page_range(9, 2, 4)
        assert error is None
        assert pages == [2, 3, 4]

    def test_open_ended_range(self) -> None:
        assert resolve_page_range(3, 2, None) == ([2, 3], None)
        assert resolve_page_range(3, None, 2) == ([1, 2], None)

    def test_single_page(self) -> None:
        assert resolve_page_range(3, 2, 2) == ([2], None)

    @pytest.mark.parametrize(
        ("page_count", "start", "end"),
        [
            (3, 0, 2),  # start below 1
            (3, 4, 4),  # start beyond page count
            (3, 3, 2),  # start > end
            (3, 1, 4),  # end beyond page count
            (3, -1, None),
        ],
    )
    def test_invalid_ranges_are_rejected(self, page_count: int, start: int | None, end: int | None) -> None:
        pages, error = resolve_page_range(page_count, start, end)
        assert pages == []
        assert error is not None
        assert "invalid page range" in error
        assert str(page_count) in error


VISION = {
    "pages": [1, 2],
    "pages_text": {
        "1": "# Rechnung\n\n| Datum | Betrag |\n|---|---|\n| 01.01. | 42,00 |",
        "2": " Seite zwei",
    },
    "text": "combined",
    "model": "mistral-small-latest",
    "confidence": 0.9,
    "low_confidence": False,
    "document_type": "invoice",
    "elements": [
        {
            "page": 2,
            "kind": "handwriting",
            "position": "bottom left",
            "content": "bezahlt",
        }
    ],
}


class TestBuildVisionMarkdown:
    def test_header_sections_and_elements(self) -> None:
        markdown = build_vision_markdown(
            "Scan0001.pdf",
            VISION,
            page_range={"start": 1, "end": 2},
            run_date="2026-12-13T10:00:00+01:00",
        )
        assert markdown.startswith("# Vision OCR: Scan0001.pdf")
        assert "| Source file | `Scan0001.pdf` |" in markdown
        assert "| Model | mistral-small-latest |" in markdown
        assert "| Confidence | 0.9 |" in markdown
        assert "| Run date | 2026-12-13T10:00:00+01:00 |" in markdown
        assert "| Pages processed | 1-2 |" in markdown
        assert "## Page 1" in markdown
        assert "## Page 2" in markdown
        assert "| Datum | Betrag |" in markdown  # table stays a Markdown table
        assert "## Detected elements" in markdown
        assert "**handwriting** (page 2, bottom left): bezahlt" in markdown

    def test_page_sections_follow_the_processed_pages_only(self) -> None:
        vision = {**VISION, "pages": [2], "pages_text": {"2": "zwei"}}
        markdown = build_vision_markdown(
            "Scan0001.pdf", vision, page_range={"start": 2, "end": 2}
        )
        assert "## Page 2" in markdown
        assert "## Page 1" not in markdown
        assert "| Pages processed | 2-2 |" in markdown

    def test_no_elements_section_lists_none(self) -> None:
        markdown = build_vision_markdown("a.pdf", {**VISION, "elements": []})
        assert "## Detected elements" in markdown
        assert "None detected." in markdown

    def test_run_date_defaults_to_now(self) -> None:
        markdown = build_vision_markdown("a.pdf", VISION)
        assert "| Run date | 20" in markdown
