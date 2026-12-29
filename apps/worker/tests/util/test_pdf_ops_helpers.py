# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Behavior tests for the pure helpers and real-PDF operations in worker.workflows.util.pdf_ops."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

import pytest
from mistralai.workflows.plugins.mistralai.connectors import ConnectorClient
from worker.workflows.util import pdf_ops
from worker.workflows.util.compress import read_vision_flag
from worker.workflows.util.pdf_ops import (
    detect_front_back,
    extract_texts,
    interleave_order,
    listing_entries,
    merge_pdf_files,
    merge_texts,
    ocr_quality_metrics,
    parse_vision_pages,
    part_ranges,
    pdf_page_count,
    pdf_page_count_bounded,
    pick_url,
    sanitize_title,
    unique_filename,
    unwrap_tool_result,
)

pytestmark = pytest.mark.unit


def _make_pdf(path: Path, pages: int = 1) -> None:
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=100, height=100)
    with open(path, "wb") as handle:
        writer.write(handle)


class TestSanitizeTitle:
    def test_strips_pdf_suffix_and_transliterates_umlauts(self) -> None:
        assert sanitize_title("Rechnung Müller.PDF") == "Rechnung Mueller"

    def test_removes_path_separators_and_collapses_whitespace(self) -> None:
        assert sanitize_title('a/b\\c:d*e?f"g<h>i|j   k') == "a b c d e f g h i j k"

    def test_empty_becomes_document(self) -> None:
        assert sanitize_title("   ") == "Document"
        assert sanitize_title("...") == "Document"

    def test_capped_at_name_max_chars(self) -> None:
        assert len(sanitize_title("x" * 200)) == pdf_ops.NAME_MAX_CHARS


class TestUniqueFilename:
    def test_unique_filename_free_base(self) -> None:
        assert unique_filename("a.pdf", set()) == "a.pdf"

    def test_unique_filename_counter(self) -> None:
        assert unique_filename("a.pdf", {"a.pdf"}) == "a_2.pdf"
        assert unique_filename("a.pdf", {"a.pdf", "a_2.pdf"}) == "a_3.pdf"


class TestInterleaveAndScanNames:
    def test_interleave_order_reverses_back(self) -> None:
        assert interleave_order(2) == [
            ("front", 0),
            ("back", 1),
            ("front", 1),
            ("back", 0),
        ]

    def test_scan_order(self) -> None:
        assert pdf_ops.scan_order("Scan.pdf") == -1
        assert pdf_ops.scan_order("Scan0042.pdf") == 42
        assert pdf_ops.scan_order("scan0007.PDF") == 7
        assert pdf_ops.scan_order("rechnung.pdf") is None

    def test_merged_scan_name_uses_larger_order(self) -> None:
        assert pdf_ops.merged_scan_name([-1, 7]) == "Scan_merged_0007.pdf"


class TestDetectFrontBack:
    def _scan(
        self, path: str, order: int, pages: int, size: int, has_text: bool = True
    ) -> dict[str, Any]:
        return {
            "path": path,
            "order": order,
            "page_count": pages,
            "size": size,
            "has_text": has_text,
        }

    def test_pairs_consecutive_matching_scans(self) -> None:
        files = [
            self._scan("/b.pdf", 2, 2, 1000),
            self._scan("/a.pdf", 1, 2, 1100),
        ]
        pairs = detect_front_back(files)
        assert [(f["path"], b["path"]) for f, b in pairs] == [("/a.pdf", "/b.pdf")]

    def test_skips_mismatched_page_count_size_or_text(self) -> None:
        files = [
            self._scan("/a.pdf", 1, 2, 1000),
            self._scan("/b.pdf", 2, 3, 1000),
            self._scan("/c.pdf", 3, 2, 100),
            self._scan("/d.pdf", 4, 2, 5000),
            self._scan("/e.pdf", 5, 2, 1000, has_text=False),
            self._scan("/f.pdf", 6, 2, 1000),
        ]
        pairs = detect_front_back(files)
        assert pairs == []

    def test_each_scan_in_at_most_one_pair(self) -> None:
        files = [
            self._scan("/a.pdf", 1, 2, 1000),
            self._scan("/b.pdf", 2, 2, 1000),
            self._scan("/c.pdf", 3, 2, 1000),
        ]
        pairs = detect_front_back(files)
        assert [(f["path"], b["path"]) for f, b in pairs] == [("/a.pdf", "/b.pdf")]


class TestMergeTexts:
    def test_back_lines_reversed(self) -> None:
        assert merge_texts("front", "b1\nb2") == "front\n\nb2\nb1"

    def test_empty_half_drops_out(self) -> None:
        assert merge_texts("", "b1\nb2") == "b2\nb1"
        assert merge_texts("front", "") == "front"


class TestUnwrapAndPickUrl:
    def test_json_string(self) -> None:
        assert unwrap_tool_result('{"a": 1}') == {"a": 1}

    def test_plain_string_passthrough(self) -> None:
        assert unwrap_tool_result("plain") == "plain"

    def test_structured_content_wins(self) -> None:
        assert unwrap_tool_result({"structuredContent": {"x": 1}}) == {"x": 1}

    def test_text_content_block_parsed_as_json(self) -> None:
        result = {"content": [{"type": "text", "text": json.dumps({"y": 2})}]}
        assert unwrap_tool_result(result) == {"y": 2}

    def test_text_content_block_not_json_returns_text(self) -> None:
        result = {"content": [{"type": "text", "text": "not json"}]}
        assert unwrap_tool_result(result) == "not json"

    def test_non_dict_passthrough(self) -> None:
        assert unwrap_tool_result(42) == 42

    def test_pick_url_first_hit_and_case_insensitive(self) -> None:
        assert pick_url({"downloadUrl": "u1"}, "downloadUrl") == "u1"
        assert pick_url({"DownloadURL": "u2"}, "downloadurl") == "u2"

    def test_pick_url_missing_raises(self) -> None:
        with pytest.raises(ValueError):
            pick_url({"other": 1}, "downloadUrl")


class TestListingEntries:
    def test_list_passthrough(self) -> None:
        assert listing_entries([1, 2]) == [1, 2]

    def test_dict_with_list_value(self) -> None:
        assert listing_entries({"files": ["a"]}) == ["a"]

    def test_no_list_gives_empty(self) -> None:
        assert listing_entries({"x": 1}) == []


class TestPartRanges:
    def test_basic_split(self) -> None:
        assert part_ranges(8, [2, 4]) == [(1, 2), (3, 4), (5, 8)]

    @pytest.mark.parametrize("split_at", [[], [4, 2], [2, 2], [0], [8], [-1]])
    def test_invalid_split_points_raise(self, split_at: list[int]) -> None:
        with pytest.raises(ValueError):
            part_ranges(8, split_at)


class TestNoAiNamingMachineryLeft:
    def test_agents_md_and_llm_naming_symbols_are_gone(self) -> None:
        # tripwire (issue #88): no folder AGENTS.md may ever reach a prompt
        for name in (
            "name_document",
            "load_naming_rules",
            "agents_md_candidates",
            "read_rules_text",
            "_read_rules_file",
            "build_filename",
            "valid_date",
            "SYSTEM_PROMPT",
            "NAMING_RULES_MAX_CHARS",
            "DATE_RE",
        ):
            assert not hasattr(pdf_ops, name), name


class TestPdfPageCount:
    def test_counts_pages_of_blank_pdf(self, tmp_path: Path) -> None:
        pdf = tmp_path / "blank.pdf"
        _make_pdf(pdf, pages=3)
        assert pdf_page_count(str(pdf)) == 3

    def test_encrypted_raises(self, tmp_path: Path) -> None:
        from pypdf import PdfWriter

        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        writer.encrypt("pw")
        pdf = tmp_path / "enc.pdf"
        with open(pdf, "wb") as handle:
            writer.write(handle)
        with pytest.raises(ValueError, match="encrypted"):
            pdf_page_count(str(pdf))

    async def test_bounded_wrapper_returns_count(self, tmp_path: Path) -> None:
        pdf = tmp_path / "blank.pdf"
        _make_pdf(pdf, pages=2)
        assert await pdf_page_count_bounded(str(pdf)) == 2


class TestOcrQualityMetrics:
    def test_good_text_scores_high(self) -> None:
        pages = ["Die Rechnung vom Dezember ist bezahlt worden. " * 5]
        result = ocr_quality_metrics(pages)
        assert result["low_confidence"] is False
        assert result["confidence"] > 0.6
        assert result["metrics"]["empty_pages"] == 0

    def test_empty_pages_flag_low_confidence(self) -> None:
        result = ocr_quality_metrics(["", "   "])
        assert result["low_confidence"] is True
        assert result["metrics"]["empty_pages"] == 2

    def test_no_pages_at_all(self) -> None:
        result = ocr_quality_metrics([])
        assert result["metrics"]["pages"] == 1
        assert result["low_confidence"] is True

    def test_per_page_confidences_align_with_pages(self) -> None:
        good = "Die Rechnung vom Dezember ist bezahlt worden. " * 5
        pages = [good, "", "x x x % & / ( ) = ?"]
        result = ocr_quality_metrics(pages)
        confidences = result["page_confidences"]
        assert len(confidences) == 3
        assert confidences[0] >= pdf_ops.OCR_QUALITY_MIN_CONFIDENCE
        assert confidences[1] < pdf_ops.OCR_QUALITY_MIN_CONFIDENCE
        assert confidences[2] < pdf_ops.OCR_QUALITY_MIN_CONFIDENCE


class TestParseVisionPages:
    def test_old_string_form_is_transcription_only(self) -> None:
        parsed = parse_vision_pages({"1": "Seite eins", "2": "Seite zwei"})
        assert parsed["1"] == {
            "text": "Seite eins",
            "document_type": "",
            "elements": [],
        }
        assert parsed["2"]["text"] == "Seite zwei"

    def test_new_object_form_with_handwriting_and_stamp(self) -> None:
        data = {
            "pages": {
                "1": {
                    "text": "Rechnung Nr. 4711",
                    "document_type": "invoice",
                    "elements": [
                        {
                            "kind": "handwriting",
                            "position": "top right",
                            "content": "1198",
                        },
                        {
                            "kind": "stamp",
                            "position": "center",
                            "content": "unreadable",
                        },
                    ],
                }
            }
        }
        parsed = parse_vision_pages(data["pages"])
        page = parsed["1"]
        assert page["text"] == "Rechnung Nr. 4711"
        assert page["document_type"] == "invoice"
        assert page["elements"] == [
            {"kind": "handwriting", "position": "top right", "content": "1198"},
            {"kind": "stamp", "position": "center", "content": "unreadable"},
        ]

    def test_malformed_values_degrade_to_empty(self) -> None:
        parsed = parse_vision_pages({"1": 42, "2": None, "3": {"elements": "nope"}})
        assert parsed["1"]["text"] == ""
        assert parsed["2"]["text"] == ""
        assert parsed["3"] == {"text": "", "document_type": "", "elements": []}

    def test_non_dict_input_returns_empty(self) -> None:
        assert parse_vision_pages(None) == {}
        assert parse_vision_pages("nope") == {}


class TestRealPdfOps:
    def test_extract_texts_blank_pdf(self, tmp_path: Path) -> None:
        pdf = tmp_path / "blank.pdf"
        _make_pdf(pdf, pages=2)
        pages, count = extract_texts(str(pdf))
        assert count == 2
        assert pages == ["", ""]

    def test_extract_texts_encrypted_raises(self, tmp_path: Path) -> None:
        from pypdf import PdfWriter

        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        writer.encrypt("pw")
        pdf = tmp_path / "enc.pdf"
        with open(pdf, "wb") as handle:
            writer.write(handle)
        with pytest.raises(ValueError, match="encrypted"):
            extract_texts(str(pdf))

    def test_merge_pdf_files_interleaves_and_counts(self, tmp_path: Path) -> None:
        front = tmp_path / "front.pdf"
        back = tmp_path / "back.pdf"
        out = tmp_path / "merged.pdf"
        _make_pdf(front, pages=2)
        _make_pdf(back, pages=2)
        total = merge_pdf_files(str(front), str(back), str(out))
        assert total == 4
        from pypdf import PdfReader

        assert len(PdfReader(str(out)).pages) == 4

    def test_vision_flag_malformed_raw(self, tmp_path: Path) -> None:
        import pikepdf
        from worker.workflows.util.compress import VISION_FLAG_KEY

        pdf = tmp_path / "src.pdf"
        out = tmp_path / "flagged.pdf"
        _make_pdf(pdf)
        with pikepdf.open(str(pdf)) as doc:
            doc.docinfo[VISION_FLAG_KEY] = "not json{"
            doc.save(str(out))
        assert read_vision_flag(str(out)) == {"raw": "not json{"}


class TestHttpIo:
    @pytest.fixture(autouse=True)
    def _dns_stub(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """No real DNS in tests: the public-host check resolves via a stub (#202)."""
        monkeypatch.setattr(
            pdf_ops, "_resolve_host", lambda host, port: ["93.184.216.34"]
        )

    def test_http_get_streams_url_to_file(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        import io

        class _Resp:
            def __enter__(self) -> Any:
                return io.BytesIO(b"pdf-bytes")

            def __exit__(self, *args: object) -> Literal[False]:
                return False

        class _Opener:
            def open(self, url: str, timeout: int | None = None) -> _Resp:
                return _Resp()

        monkeypatch.setattr(pdf_ops, "_connector_opener", lambda: _Opener())
        dest = tmp_path / "dl.pdf"
        pdf_ops.http_get("https://x/dl", str(dest))
        assert dest.read_bytes() == b"pdf-bytes"

    def test_http_put_sends_file_as_octet_stream(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        captured: dict[str, Any] = {}

        class _Resp:
            def __enter__(self) -> Any:
                return self

            def __exit__(self, *args: object) -> Literal[False]:
                return False

            def read(self) -> bytes:
                return b""

        class _Opener:
            def open(self, request: Any, timeout: int | None = None) -> _Resp:
                captured["data"] = request.data
                captured["method"] = request.get_method()
                captured["content_type"] = request.headers.get("Content-type")
                return _Resp()

        monkeypatch.setattr(pdf_ops, "_connector_opener", lambda: _Opener())
        src = tmp_path / "up.pdf"
        src.write_bytes(b"up-content")
        pdf_ops.http_put("https://x/up", str(src))
        assert captured["data"] == b"up-content"
        assert captured["method"] == "PUT"
        assert captured["content_type"] == "application/octet-stream"


class _FakeNC(ConnectorClient):
    def __init__(self, result: Any):
        super().__init__("nextcloud")
        self.result = result
        self.calls: list[tuple[str, dict[str, Any] | None]] = []

    async def call_tool(
        self, tool_name: str, arguments: dict[str, Any] | None = None
    ) -> Any:
        self.calls.append((tool_name, arguments))
        return self.result


class TestNcCall:
    async def test_unwraps_tool_result(self) -> None:
        nc = _FakeNC('{"files": []}')
        result = await pdf_ops.nc_call(nc, "files_list", {"path": "/X"})
        assert result == {"files": []}
        assert nc.calls == [("files_list", {"path": "/X"})]


class TestHiddenDirsAndTrashbin:
    def test_is_hidden_dir(self) -> None:
        assert pdf_ops.is_hidden_dir(".originals")
        assert pdf_ops.is_hidden_dir(".trashbin")
        assert not pdf_ops.is_hidden_dir("Scans")

    def test_trashbin_dir(self) -> None:
        assert pdf_ops.trashbin_dir("/D") == "/D/.trashbin"
        assert pdf_ops.trashbin_dir("/D/") == "/D/.trashbin"

    async def test_move_to_trashbin_flat_with_collision_suffix(self) -> None:
        listings = {
            "/D/.trashbin": {"files": [{"name": "Scan.pdf"}]},
        }

        class NC(ConnectorClient):
            def __init__(self) -> None:
                super().__init__("nextcloud")
                self.calls: list[tuple[str, dict[str, Any] | None]] = []

            async def call_tool(
                self, tool_name: str, arguments: dict[str, Any] | None = None
            ) -> Any:
                self.calls.append((tool_name, arguments))
                if tool_name == "files_list":
                    assert arguments is not None
                    return listings.get(arguments["path"], {"files": []})
                return {}

        nc = NC()
        dest = await pdf_ops.move_to_trashbin(nc, "/D/Scan.pdf", "/D")
        assert dest == "/D/.trashbin/Scan_2.pdf"
        moves = [c for c in nc.calls if c[0] == "files_move"]
        assert moves == [
            (
                "files_move",
                {
                    "from": "/D/Scan.pdf",
                    "to": "/D/.trashbin/Scan_2.pdf",
                    "confirm": True,
                    "confirm_shared": True,
                },
            )
        ]
