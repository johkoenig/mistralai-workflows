# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Glyph coverage validation for the odf-*-to-pdf steps (#214).

A font-name check (#197) cannot detect silent character loss: when a document
contains a character that has no glyph in its effective font, LibreOffice drops
the character and renders the PDF without it while the workflow reports success.
This module closes that gap deterministically, without rendering anything: the
glyph coverage of the installed fonts is queried through fontconfig
(`fc-list :charset=<codepoint>`), which reports exactly the installed families
that provide a glyph for a codepoint.

For every character run of the document (text nodes of content.xml, resolved
through the style chain span -> paragraph style -> default paragraph style, plus
list bullet characters) each non-trivial character (whitespace and control or
format characters are excluded) is checked against the effective font. A
character with no glyph in its effective font is reported as a missing glyph
with character, codepoint and font; without a caller-provided
replace_missing_glyphs map the file fails closed. The map (character or
U+XXXX codepoint -> replacement character or codepoint) is validated strictly
(the replacement must have a glyph in the same effective font, every missing
glyph must be covered) and applied by rewriting a working copy of the document,
never the uploaded original; the report then carries the glyph_substitutions
list.
"""

from __future__ import annotations

import os
import re
import subprocess
import unicodedata
import zipfile
from collections.abc import Callable, Iterable

from lxml import etree

from worker.workflows.util.fonts import (
    FC_LIST_COMMAND,
    ODF_XML_PARTS,
    parse_fc_list_families,
    requested_fonts_from_odf,
    xml_localname,
)

# ODF namespaces used for run extraction and style resolution.
STYLE_NS = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"
TEXT_NS = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"

# subprocess timeout for one fc-list charset query: a hung fontconfig must not hang the activity.
FC_LIST_CHARSET_TIMEOUT_S = 60
# Unicode categories never checked for glyph coverage: whitespace is covered by
# isspace(), Cc (control) and Cf (format, e.g. zero-width joiners) render no
# visible glyph of their own.
TRIVIAL_CATEGORIES = frozenset({"Cc", "Cf"})
# Accepted codepoint form in replace_missing_glyphs keys and values: U+ followed by 4-6 hex digits.
CODEPOINT_TOKEN_RE = re.compile(r"^[Uu]\+([0-9A-Fa-f]{4,6})$")

# Cache of fc-list charset queries, codepoint -> installed families providing a glyph.
_COVERAGE_CACHE: dict[int, frozenset[str]] = {}


def is_trivial_character(char: str) -> bool:
    """Checks whether a character is excluded from the glyph coverage check.

    Args:
        char (str): Single character.

    Returns:
        bool: True for whitespace, control (Cc) and format (Cf) characters.
    """
    return char.isspace() or unicodedata.category(char) in TRIVIAL_CATEGORIES


def families_covering_codepoint(codepoint: int) -> frozenset[str]:
    """Returns the installed font families that provide a glyph for a codepoint.

    Queries fontconfig once per codepoint (`fc-list :charset=<hex>`) and caches
    the result for the lifetime of the process.

    Args:
        codepoint (int): Unicode codepoint, e.g. 0x1F784.

    Returns:
        frozenset[str]: Frozenset of installed family names covering the codepoint (empty when
        no installed font has a glyph for it).

    Raises:
        RuntimeError: When fc-list is missing or fails (the image ships fontconfig).
    """
    if codepoint in _COVERAGE_CACHE:
        return _COVERAGE_CACHE[codepoint]
    try:
        proc = subprocess.run(
            ["fc-list", f":charset={codepoint:04x}", FC_LIST_COMMAND[1]],
            capture_output=True,
            text=True,
            timeout=FC_LIST_CHARSET_TIMEOUT_S,
            check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(
            f"fc-list charset query failed for U+{codepoint:04X}: {exc}"
        ) from exc
    families = frozenset(parse_fc_list_families(proc.stdout))
    _COVERAGE_CACHE[codepoint] = families
    return families


def clear_glyph_coverage_cache() -> None:
    """Clears the process-local fc-list charset cache (used by tests)."""
    _COVERAGE_CACHE.clear()


def normalize_glyph_token(token: object) -> tuple[str, int] | None:
    """Normalizes a replace_missing_glyphs key or value to (character, codepoint).

    Args:
        token (object): The raw map key or value: a single character or a codepoint
            string like "U+1F784" (4-6 hex digits, case insensitive).

    Returns:
        tuple[str, int] | None: Tuple (character, codepoint), or None when the token is malformed.
    """
    if not isinstance(token, str):
        return None
    match = CODEPOINT_TOKEN_RE.match(token.strip())
    if match:
        codepoint = int(match.group(1), 16)
        try:
            return chr(codepoint), codepoint
        except (ValueError, OverflowError):
            return None
    if len(token) == 1:
        return token, ord(token)
    return None


def _build_style_index(
    parts: dict[str, bytes],
) -> tuple[dict[str, dict[str, str | None]], str | None]:
    """Builds the style table and the default paragraph font from the ODF XML parts.

    Args:
        parts (dict[str, bytes]): Mapping of ODF XML part name (content.xml/styles.xml) to payload.

    Returns:
        tuple[dict[str, dict[str, str | None]], str | None]: Tuple (styles, default_font): styles maps a style name to its parent,
        family and requested font (style:font-name of its text-properties);
        default_font is the font of the paragraph default style, if any.
    """
    styles: dict[str, dict[str, str | None]] = {}
    default_font: str | None = None
    for part in ("styles.xml", "content.xml"):
        if part not in parts:
            continue
        root = etree.fromstring(parts[part])
        for element in root.iter():
            tag = xml_localname(element.tag)
            if element.tag.startswith(f"{{{STYLE_NS}}}") and tag == "style":
                name = element.get(f"{{{STYLE_NS}}}name")
                if not name:
                    continue
                font = None
                for child in element:
                    if xml_localname(child.tag) == "text-properties":
                        font = child.get(f"{{{STYLE_NS}}}font-name")
                        break
                styles[name] = {
                    "parent": element.get(f"{{{STYLE_NS}}}parent-style-name"),
                    "family": element.get(f"{{{STYLE_NS}}}family"),
                    "font": font,
                }
            elif (
                element.tag == f"{{{STYLE_NS}}}default-style"
                and element.get(f"{{{STYLE_NS}}}family") == "paragraph"
            ):
                for child in element:
                    if xml_localname(child.tag) == "text-properties":
                        default_font = child.get(f"{{{STYLE_NS}}}font-name")
    return styles, default_font


def _resolve_font(
    style_name: str | None,
    styles: dict[str, dict[str, str | None]],
    default_font: str | None,
) -> str | None:
    """Resolves the effective font of a style through its parent chain.

    Args:
        style_name (str | None): The style to resolve (None = no style).
        styles (dict[str, dict[str, str | None]]): Style table from _build_style_index.
        default_font (str | None): Font of the paragraph default style.

    Returns:
        str | None: The first style:font-name found on the chain, else default_font.
    """
    seen: set[str] = set()
    current = style_name
    while current and current not in seen:
        seen.add(current)
        entry = styles.get(current)
        if entry is None:
            break
        if entry["font"]:
            return entry["font"]
        current = entry["parent"]
    return default_font


def _collect_runs(
    element: etree._Element,
    inherited_font: str | None,
    styles: dict[str, dict[str, str | None]],
    default_font: str | None,
    runs: list[tuple[str, str | None]],
) -> None:
    """Collects (text, font) runs below an element, tracking text:span styles.

    Args:
        element (etree._Element): Current XML element.
        inherited_font (str | None): Font resolved for the parent context.
        styles (dict[str, dict[str, str | None]]): Style table from _build_style_index.
        default_font (str | None): Font of the paragraph default style.
        runs (list[tuple[str, str | None]]): Output list of (text, effective font) tuples, in document order.
    """
    font = inherited_font
    style_name = element.get(f"{{{TEXT_NS}}}style-name")
    if style_name and xml_localname(element.tag) in ("p", "h", "span", "list-item"):
        resolved = _resolve_font(style_name, styles, default_font)
        if resolved:
            font = resolved
    if element.text:
        runs.append((element.text, font))
    for child in element:
        _collect_runs(child, font, styles, default_font, runs)
        if child.tail:
            runs.append((child.tail, font))


def extract_text_runs_from_odf(path: str) -> list[tuple[str, str | None]]:
    """Extracts every character run of an ODF package with its effective font.

    Walks the text nodes of content.xml (spans override the paragraph style,
    paragraph styles override the default paragraph style) and additionally the
    list bullet characters (text:bullet-char, attributed to the default font).

    Args:
        path (str): Local path of the ODF file (a zip package).

    Returns:
        list[tuple[str, str | None]]: List of (text, effective font) tuples in document order; the font is
        None when no style chain of the run requests a font.
    """
    with zipfile.ZipFile(path) as archive:
        parts = {
            part: archive.read(part)
            for part in ODF_XML_PARTS
            if part in archive.namelist()
        }
    styles, default_font = _build_style_index(parts)
    runs: list[tuple[str, str | None]] = []
    if "content.xml" in parts:
        root = etree.fromstring(parts["content.xml"])
        _collect_runs(root, default_font, styles, default_font, runs)
    for part in ODF_XML_PARTS:
        if part not in parts:
            continue
        root = etree.fromstring(parts[part])
        for element in root.iter():
            if xml_localname(element.tag) == "list-level-style-bullet":
                bullet = element.get(f"{{{TEXT_NS}}}bullet-char")
                if bullet:
                    runs.append((bullet, default_font))
    return runs


def find_missing_glyphs(
    path: str,
    coverage: Callable[[int], Iterable[str]] = families_covering_codepoint,
) -> list[dict[str, str]]:
    """Finds every non-trivial character without a glyph in its effective font.

    Args:
        path (str): Local path of the ODF file (a zip package, already font-substituted).
        coverage (Callable[[int], Iterable[str]]): Codepoint -> installed families providing a glyph
            (families_covering_codepoint by default).

    Returns:
        list[dict[str, str]]: List of {"character", "codepoint", "font"} dicts, one per distinct
        (character, effective font) pair, sorted by codepoint then font.
    """
    runs = extract_text_runs_from_odf(path)
    requested = requested_fonts_from_odf(path)
    fallback_font = min(requested) if requested else None
    missing: dict[tuple[str, str], dict[str, str]] = {}
    for text, font in runs:
        effective = font or fallback_font
        if effective is None:
            continue
        for char in text:
            if is_trivial_character(char):
                continue
            codepoint = ord(char)
            if effective in coverage(codepoint):
                continue
            key = (char, effective)
            missing.setdefault(
                key,
                {
                    "character": char,
                    "codepoint": f"U+{codepoint:04X}",
                    "font": effective,
                },
            )
    return [missing[key] for key in sorted(missing, key=lambda k: (ord(k[0]), k[1]))]


def validate_glyph_substitution_map(
    mapping: dict[str, str],
    missing_glyphs: list[dict[str, str]],
    coverage: Callable[[int], Iterable[str]] = families_covering_codepoint,
) -> list[str]:
    """Validates a replace_missing_glyphs map strictly; every invalid entry is an error.

    Keys and values are characters or U+XXXX codepoints. Every key must be a
    missing glyph of this document, the replacement must differ from the key and
    must have a glyph in the same effective font, and every missing glyph must
    be covered by the map.

    Args:
        mapping (dict[str, str]): The caller-provided replace_missing_glyphs map.
        missing_glyphs (list[dict[str, str]]): The missing glyphs of the document (find_missing_glyphs).
        coverage (Callable[[int], Iterable[str]]): Codepoint -> installed families providing a glyph.

    Returns:
        list[str]: The list of error messages; empty means the map is valid.
    """
    errors: list[str] = []
    if not isinstance(mapping, dict):
        return [
            "replace_missing_glyphs must be a key-value map of characters or U+XXXX codepoints"
        ]
    missing_by_codepoint: dict[int, dict[str, str]] = {}
    for entry in missing_glyphs:
        missing_by_codepoint[ord(entry["character"])] = entry
    covered: set[int] = set()
    for key, value in mapping.items():
        key_norm = normalize_glyph_token(key)
        value_norm = normalize_glyph_token(value)
        if key_norm is None or value_norm is None:
            errors.append(
                f"malformed entry {key!r} -> {value!r}: keys and values must be "
                "single characters or U+XXXX codepoints"
            )
            continue
        _char, codepoint = key_norm
        _replacement, replacement_codepoint = value_norm
        covered.add(codepoint)
        missing_entry = missing_by_codepoint.get(codepoint)
        if missing_entry is None:
            errors.append(f"key {key!r} is not a missing glyph of this document")
            continue
        if codepoint == replacement_codepoint:
            errors.append(f"self-substitution of {key!r} is invalid")
        font = missing_entry["font"]
        if font not in coverage(replacement_codepoint):
            errors.append(
                f"replacement {value!r} has no glyph in the effective font {font!r}"
            )
    uncovered = sorted(set(missing_by_codepoint) - covered)
    if uncovered:
        errors.append(
            "missing glyphs not covered by the map: "
            + ", ".join(f"U+{codepoint:04X}" for codepoint in uncovered)
        )
    return errors


def _replace_chars(
    text: str, normalized: dict[str, str], applied: dict[str, str]
) -> str:
    """Replaces mapped characters in a text, recording what was applied.

    Args:
        text (str): The text (node text, tail or attribute value) to rewrite.
        normalized (dict[str, str]): Character -> replacement character map.
        applied (dict[str, str]): Output dict character -> replacement, filled for applied chars.

    Returns:
        str: The rewritten text (unchanged when no mapped character occurs).
    """
    if not any(char in normalized for char in text):
        return text
    out: list[str] = []
    for char in text:
        if char in normalized:
            applied[char] = normalized[char]
            out.append(normalized[char])
        else:
            out.append(char)
    return "".join(out)


def apply_glyph_substitutions(
    path: str, mapping: dict[str, str]
) -> list[dict[str, str]]:
    """Rewrites the characters of an ODF working copy according to a validated map.

    Replaces mapped characters in all text nodes and list bullet characters of
    content.xml and styles.xml and writes the package back; every other zip
    entry is copied byte-for-byte. The caller passes a working copy in a temp
    dir, never the uploaded original.

    Args:
        path (str): Local path of the ODF working copy to rewrite in place.
        mapping (dict[str, str]): The validated replace_missing_glyphs map (character or
            codepoint -> replacement character or codepoint).

    Returns:
        list[dict[str, str]]: The applied substitutions as [{"character", "codepoint", "replacement",
        "replacement_codepoint"}], one entry per applied character, sorted by
        codepoint.
    """
    normalized: dict[str, str] = {}
    for key, value in mapping.items():
        key_norm = normalize_glyph_token(key)
        value_norm = normalize_glyph_token(value)
        if key_norm is not None and value_norm is not None:
            normalized[key_norm[0]] = value_norm[0]
    with zipfile.ZipFile(path) as archive:
        entries = {
            info.filename: archive.read(info.filename) for info in archive.infolist()
        }
    applied: dict[str, str] = {}
    for part in ODF_XML_PARTS:
        if part not in entries:
            continue
        root = etree.fromstring(entries[part])
        changed = False
        for element in root.iter():
            if element.text:
                new_text = _replace_chars(element.text, normalized, applied)
                if new_text != element.text:
                    element.text = new_text
                    changed = True
            if element.tail:
                new_tail = _replace_chars(element.tail, normalized, applied)
                if new_tail != element.tail:
                    element.tail = new_tail
                    changed = True
            for attr in list(element.attrib):
                if xml_localname(attr) == "bullet-char":
                    new_value = _replace_chars(
                        element.attrib[attr], normalized, applied
                    )
                    if new_value != element.attrib[attr]:
                        element.attrib[attr] = new_value
                        changed = True
        if changed:
            entries[part] = etree.tostring(
                root, xml_declaration=True, encoding="UTF-8", standalone=True
            )
    temp_path = f"{path}.glyphsubstituted"
    with zipfile.ZipFile(temp_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, payload in entries.items():
            archive.writestr(name, payload)
    os.replace(temp_path, path)
    return [
        {
            "character": char,
            "codepoint": f"U+{ord(char):04X}",
            "replacement": replacement,
            "replacement_codepoint": f"U+{ord(replacement):04X}",
        }
        for char, replacement in sorted(applied.items(), key=lambda kv: ord(kv[0]))
    ]
