"""Behavior tests for the pure helpers and real-PDF operations in worker.pdf_ops."""

from __future__ import annotations

import json
from typing import Any

import pytest
from worker import pdf_ops
from worker.compress import read_vision_flag
from worker.pdf_ops import (
    agents_md_candidates,
    build_filename,
    detect_front_back,
    extract_texts,
    interleave_order,
    listing_entries,
    merge_pdf_files,
    merge_texts,
    ocr_quality_metrics,
    part_ranges,
    pick_url,
    read_rules_text,
    sanitize_title,
    unique_filename,
    unwrap_tool_result,
    valid_date,
)


def _make_pdf(path, pages: int = 1) -> None:
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=100, height=100)
    with open(path, "wb") as handle:
        writer.write(handle)


class TestSanitizeTitle:
    def test_strips_pdf_suffix_and_transliterates_umlauts(self):
        assert sanitize_title("Rechnung Müller.PDF") == "Rechnung Mueller"

    def test_removes_path_separators_and_collapses_whitespace(self):
        assert sanitize_title('a/b\\c:d*e?f"g<h>i|j   k') == "a b c d e f g h i j k"

    def test_empty_becomes_document(self):
        assert sanitize_title("   ") == "Document"
        assert sanitize_title("...") == "Document"

    def test_capped_at_name_max_chars(self):
        assert len(sanitize_title("x" * 200)) == pdf_ops.NAME_MAX_CHARS


class TestValidDate:
    def test_accepts_wellformed_date(self):
        assert valid_date("2026-12-01") == "2026-12-01"

    @pytest.mark.parametrize(
        "bad",
        [
            None,
            "",
            "2026-1-1",
            "abc",
            "2026-13-01",
            "2026-00-10",
            "1899-12-31",
            "2101-01-01",
            "2026-12-32",
        ],
    )
    def test_rejects_implausible_or_malformed(self, bad):
        assert valid_date(bad) is None


class TestBuildAndUniqueFilename:
    def test_with_date(self):
        assert build_filename("2026-12-01", "Müller.pdf") == "2026-12-01 Mueller.pdf"

    def test_without_date(self):
        assert build_filename(None, "Vertrag") == "Vertrag.pdf"

    def test_unique_filename_free_base(self):
        assert unique_filename("a.pdf", set()) == "a.pdf"

    def test_unique_filename_counter(self):
        assert unique_filename("a.pdf", {"a.pdf"}) == "a_2.pdf"
        assert unique_filename("a.pdf", {"a.pdf", "a_2.pdf"}) == "a_3.pdf"


class TestInterleaveAndScanNames:
    def test_interleave_order_reverses_back(self):
        assert interleave_order(2) == [
            ("front", 0),
            ("back", 1),
            ("front", 1),
            ("back", 0),
        ]

    def test_scan_order(self):
        assert pdf_ops.scan_order("Scan.pdf") == -1
        assert pdf_ops.scan_order("Scan0042.pdf") == 42
        assert pdf_ops.scan_order("scan0007.PDF") == 7
        assert pdf_ops.scan_order("rechnung.pdf") is None

    def test_merged_scan_name_uses_larger_order(self):
        assert pdf_ops.merged_scan_name([-1, 7]) == "ScanMerged0007.pdf"


class TestDetectFrontBack:
    def _scan(self, path, order, pages, size, has_text=True):
        return {
            "path": path,
            "order": order,
            "page_count": pages,
            "size": size,
            "has_text": has_text,
        }

    def test_pairs_consecutive_matching_scans(self):
        files = [
            self._scan("/b.pdf", 2, 2, 1000),
            self._scan("/a.pdf", 1, 2, 1100),
        ]
        pairs = detect_front_back(files)
        assert [(f["path"], b["path"]) for f, b in pairs] == [("/a.pdf", "/b.pdf")]

    def test_skips_mismatched_page_count_size_or_text(self):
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

    def test_each_scan_in_at_most_one_pair(self):
        files = [
            self._scan("/a.pdf", 1, 2, 1000),
            self._scan("/b.pdf", 2, 2, 1000),
            self._scan("/c.pdf", 3, 2, 1000),
        ]
        pairs = detect_front_back(files)
        assert [(f["path"], b["path"]) for f, b in pairs] == [("/a.pdf", "/b.pdf")]


class TestMergeTexts:
    def test_back_lines_reversed(self):
        assert merge_texts("front", "b1\nb2") == "front\n\nb2\nb1"

    def test_empty_half_drops_out(self):
        assert merge_texts("", "b1\nb2") == "b2\nb1"
        assert merge_texts("front", "") == "front"


class TestUnwrapAndPickUrl:
    def test_json_string(self):
        assert unwrap_tool_result('{"a": 1}') == {"a": 1}

    def test_plain_string_passthrough(self):
        assert unwrap_tool_result("plain") == "plain"

    def test_structured_content_wins(self):
        assert unwrap_tool_result({"structuredContent": {"x": 1}}) == {"x": 1}

    def test_text_content_block_parsed_as_json(self):
        result = {"content": [{"type": "text", "text": json.dumps({"y": 2})}]}
        assert unwrap_tool_result(result) == {"y": 2}

    def test_text_content_block_not_json_returns_text(self):
        result = {"content": [{"type": "text", "text": "not json"}]}
        assert unwrap_tool_result(result) == "not json"

    def test_non_dict_passthrough(self):
        assert unwrap_tool_result(42) == 42

    def test_pick_url_first_hit_and_case_insensitive(self):
        assert pick_url({"downloadUrl": "u1"}, "downloadUrl") == "u1"
        assert pick_url({"DownloadURL": "u2"}, "downloadurl") == "u2"

    def test_pick_url_missing_raises(self):
        with pytest.raises(ValueError):
            pick_url({"other": 1}, "downloadUrl")


class TestListingEntries:
    def test_list_passthrough(self):
        assert listing_entries([1, 2]) == [1, 2]

    def test_dict_with_list_value(self):
        assert listing_entries({"files": ["a"]}) == ["a"]

    def test_no_list_gives_empty(self):
        assert listing_entries({"x": 1}) == []


class TestPartRanges:
    def test_basic_split(self):
        assert part_ranges(8, [2, 4]) == [(1, 2), (3, 4), (5, 8)]

    @pytest.mark.parametrize("split_at", [[], [4, 2], [2, 2], [0], [8], [-1]])
    def test_invalid_split_points_raise(self, split_at):
        with pytest.raises(ValueError):
            part_ranges(8, split_at)


class TestRulesFiles:
    def test_read_rules_text_capped(self, tmp_path):
        rules = tmp_path / "AGENTS.md"
        rules.write_text("x" * (pdf_ops.NAMING_RULES_MAX_CHARS + 100), encoding="utf-8")
        assert len(read_rules_text(str(rules))) == pdf_ops.NAMING_RULES_MAX_CHARS

    def test_agents_md_candidates_from_rooted_folder(self):
        assert agents_md_candidates("/a/b") == [
            "/a/b/AGENTS.md",
            "/a/AGENTS.md",
            "/AGENTS.md",
        ]
        assert agents_md_candidates("/") == ["/AGENTS.md"]

    def test_agents_md_candidates_relative(self):
        assert agents_md_candidates("a/b") == [
            "a/b/AGENTS.md",
            "a/AGENTS.md",
            "AGENTS.md",
        ]


class TestOcrQualityMetrics:
    def test_good_text_scores_high(self):
        pages = ["Die Rechnung vom Dezember ist bezahlt worden. " * 5]
        result = ocr_quality_metrics(pages)
        assert result["low_confidence"] is False
        assert result["confidence"] > 0.6
        assert result["metrics"]["empty_pages"] == 0

    def test_empty_pages_flag_low_confidence(self):
        result = ocr_quality_metrics(["", "   "])
        assert result["low_confidence"] is True
        assert result["metrics"]["empty_pages"] == 2

    def test_no_pages_at_all(self):
        result = ocr_quality_metrics([])
        assert result["metrics"]["pages"] == 1
        assert result["low_confidence"] is True


class TestRealPdfOps:
    def test_extract_texts_blank_pdf(self, tmp_path):
        pdf = tmp_path / "blank.pdf"
        _make_pdf(pdf, pages=2)
        pages, count = extract_texts(str(pdf))
        assert count == 2
        assert pages == ["", ""]

    def test_extract_texts_encrypted_raises(self, tmp_path):
        from pypdf import PdfWriter

        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        writer.encrypt("pw")
        pdf = tmp_path / "enc.pdf"
        with open(pdf, "wb") as handle:
            writer.write(handle)
        with pytest.raises(ValueError, match="encrypted"):
            extract_texts(str(pdf))

    def test_merge_pdf_files_interleaves_and_counts(self, tmp_path):
        front = tmp_path / "front.pdf"
        back = tmp_path / "back.pdf"
        out = tmp_path / "merged.pdf"
        _make_pdf(front, pages=2)
        _make_pdf(back, pages=2)
        total = merge_pdf_files(str(front), str(back), str(out))
        assert total == 4
        from pypdf import PdfReader

        assert len(PdfReader(str(out)).pages) == 4

    def test_vision_flag_malformed_raw(self, tmp_path):
        import pikepdf
        from worker.compress import VISION_FLAG_KEY

        pdf = tmp_path / "src.pdf"
        out = tmp_path / "flagged.pdf"
        _make_pdf(pdf)
        with pikepdf.open(str(pdf)) as doc:
            doc.docinfo[VISION_FLAG_KEY] = "not json{"
            doc.save(str(out))
        assert read_vision_flag(str(out)) == {"raw": "not json{"}


class TestHttpIo:
    def test_http_get_streams_url_to_file(self, monkeypatch, tmp_path):
        import io
        import urllib.request

        class _Resp:
            def __enter__(self):
                return io.BytesIO(b"pdf-bytes")

            def __exit__(self, *args):
                return False

        monkeypatch.setattr(urllib.request, "urlopen", lambda url, timeout: _Resp())
        dest = tmp_path / "dl.pdf"
        pdf_ops.http_get("https://x/dl", str(dest))
        assert dest.read_bytes() == b"pdf-bytes"

    def test_http_put_sends_file_as_octet_stream(self, monkeypatch, tmp_path):
        import urllib.request

        captured: dict[str, Any] = {}

        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b""

        def fake_urlopen(request, timeout):
            captured["data"] = request.data
            captured["method"] = request.get_method()
            captured["content_type"] = request.headers.get("Content-type")
            return _Resp()

        monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
        src = tmp_path / "up.pdf"
        src.write_bytes(b"up-content")
        pdf_ops.http_put("https://x/up", str(src))
        assert captured["data"] == b"up-content"
        assert captured["method"] == "PUT"
        assert captured["content_type"] == "application/octet-stream"


class TestReadRulesFile:
    async def test_downloads_checkout_url_and_reads_content(self, monkeypatch):
        nc = _FakeNC({"downloadUrl": "https://x/AGENTS.md"})
        seen: dict[str, str] = {}

        def fake_http_get(url, dest):
            seen["url"] = url
            with open(dest, "w", encoding="utf-8") as handle:
                handle.write("# naming rules")

        monkeypatch.setattr(pdf_ops, "http_get", fake_http_get)
        text = await pdf_ops._read_rules_file(nc, "/a/AGENTS.md")
        assert text == "# naming rules"
        assert nc.calls[0][0] == "files_checkout"
        assert seen["url"] == "https://x/AGENTS.md"

    async def test_any_failure_returns_none(self, monkeypatch):
        class _FailNC:
            async def call_tool(self, tool_name, arguments):
                raise RuntimeError("connector down")

        assert await pdf_ops._read_rules_file(_FailNC(), "/x/AGENTS.md") is None


class _FakeNC:
    def __init__(self, result: Any):
        self.result = result
        self.calls: list[tuple[str, dict]] = []

    async def call_tool(self, tool_name: str, arguments: dict) -> Any:
        self.calls.append((tool_name, arguments))
        return self.result


class TestNcCall:
    async def test_unwraps_tool_result(self):
        nc = _FakeNC('{"files": []}')
        result = await pdf_ops.nc_call(nc, "files_list", {"path": "/X"})
        assert result == {"files": []}
        assert nc.calls == [("files_list", {"path": "/X"})]
