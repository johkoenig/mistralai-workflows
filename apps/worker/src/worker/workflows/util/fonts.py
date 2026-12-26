# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 The mistralai-workflows contributors

"""Font inventory, ODF font-name extraction and caller-ordered substitution for the odf area (#197).

The odf-*-to-pdf steps never let the renderer substitute a missing font on its own.
Before conversion every font name requested by the document (content.xml and styles.xml
of the ODF package, including automatically maintained styles) is compared against the
installed inventory (fc-list; the container is the only font source). When all requested
fonts are installed the document converts as authored. When fonts are missing and no
caller map is given, the run fails with the missing-font list. A caller-provided
substitute_missing_fonts map is validated strictly and then applied by rewriting a
working copy of the document, so substitution is deterministic, the uploaded original is
never modified, and LibreOffice's own fallback substitution is never reached.
"""

from __future__ import annotations

import os
import subprocess
import zipfile

from lxml import etree

# ODF package parts in which font names can be requested.
ODF_XML_PARTS = ("content.xml", "styles.xml")
# style-namespace attributes that request a font (western, asian, complex scripts).
FONT_NAME_ATTRS = frozenset({"font-name", "font-name-asian", "font-name-complex"})
# fc-list invocation printing every installed family name, one font per line.
FC_LIST_COMMAND = ["fc-list", "--format=%{family}\\n"]
# subprocess timeout for fc-list: a hung fontconfig must not hang the activity.
FC_LIST_TIMEOUT_S = 60


def xml_localname(attribute: str) -> str:
    """Returns the local part of a tag or attribute name, namespace prefix stripped.

    Args:
        attribute (str): Name in Clark notation ("{ns}name") or plain ("name").

    Returns:
        str: The local name, e.g. "font-name" for "{...style...}font-name".
    """
    return attribute.rsplit("}", 1)[-1]


def parse_fc_list_families(output: str) -> set[str]:
    r"""Parses fc-list family output into a set of font family names.

    Args:
        output (str): Raw stdout of `fc-list --format=%{family}\n`; one font per line,
            families of one font comma-separated, possibly quoted.

    Returns:
        set[str]: The set of family names, stripped and unquoted, without empty names.
    """
    families: set[str] = set()
    for line in output.splitlines():
        for family in line.split(","):
            name = family.strip().strip('"').strip()
            if name:
                families.add(name)
    return families


def list_installed_fonts() -> set[str]:
    """Returns the installed font family names via fc-list.

    Returns:
        set[str]: Set of family names visible to fontconfig in this container.

    Raises:
        RuntimeError: When fc-list is missing or fails (the image ships fontconfig).
    """
    try:
        proc = subprocess.run(
            FC_LIST_COMMAND,
            capture_output=True,
            text=True,
            timeout=FC_LIST_TIMEOUT_S,
            check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"fc-list failed: {exc}") from exc
    return parse_fc_list_families(proc.stdout)


def requested_fonts_from_odf(path: str) -> set[str]:
    """Extracts every font name requested by an ODF package.

    Reads content.xml and styles.xml (the two parts where style:font-name,
    style:font-name-asian and style:font-name-complex attributes request fonts,
    including automatically maintained styles) and collects their values.

    Args:
        path (str): Local path of the ODF file (a zip package).

    Returns:
        set[str]: The set of requested font names, stripped, without empty names.
    """
    requested: set[str] = set()
    with zipfile.ZipFile(path) as archive:
        for part in ODF_XML_PARTS:
            try:
                payload = archive.read(part)
            except KeyError:
                continue
            root = etree.fromstring(payload)
            for element in root.iter():
                for attr, value in element.attrib.items():
                    if xml_localname(attr) in FONT_NAME_ATTRS:
                        name = value.strip()
                        if name:
                            requested.add(name)
    return requested


def validate_substitution_map(
    mapping: dict[str, str],
    requested: set[str],
    installed: set[str],
) -> list[str]:
    """Validates a substitute_missing_fonts map strictly; every invalid entry is an error.

    The map must cover exactly the set of missing fonts of this document: no
    installed key, no uninstalled value, no self-substitution, no key the
    document does not request, no malformed entry, no uncovered missing font.

    Args:
        mapping (dict[str, str]): The caller-provided substitute_missing_fonts map.
        requested (set[str]): Font names requested by the document (requested_fonts_from_odf).
        installed (set[str]): Installed font family names (list_installed_fonts).

    Returns:
        list[str]: The list of error messages; empty means the map is valid.
    """
    errors: list[str] = []
    if not isinstance(mapping, dict):
        return ["substitute_missing_fonts must be a key-value map of font names"]
    keys: set[str] = set()
    for key, value in mapping.items():
        if (
            not isinstance(key, str)
            or not isinstance(value, str)
            or not key.strip()
            or not value.strip()
        ):
            errors.append(
                f"malformed entry {key!r} -> {value!r}: font names must be non-empty strings"
            )
            continue
        name, replacement = key.strip(), value.strip()
        keys.add(name)
        if name == replacement:
            errors.append(f"self-substitution of {name!r} is invalid")
        elif name in installed:
            errors.append(
                f"key {name!r} is installed in the image, nothing needs substituting for it"
            )
        elif name not in requested:
            errors.append(f"key {name!r} is not requested by this document")
        if replacement not in installed:
            errors.append(
                f"replacement {replacement!r} for {name!r} is not installed in the image"
            )
    missing = requested - installed
    uncovered = sorted(missing - keys)
    if uncovered:
        errors.append(f"missing fonts not covered by the map: {', '.join(uncovered)}")
    return errors


def apply_font_substitutions(
    path: str, mapping: dict[str, str]
) -> list[dict[str, str]]:
    """Rewrites the font names of an ODF working copy according to a validated map.

    Replaces the values of style:font-name* attributes in content.xml and
    styles.xml that appear as keys in the map, and writes the package back;
    every other zip entry is copied byte-for-byte. The caller passes a working
    copy in a temp dir, never the uploaded original.

    Args:
        path (str): Local path of the ODF working copy to rewrite in place.
        mapping (dict[str, str]): The validated substitute_missing_fonts map (requested -> replacement).

    Returns:
        list[dict[str, str]]: The applied substitutions as [{"requested": ..., "replacement": ...}],
        one entry per applied rule, sorted by requested font name.
    """
    normalized = {key.strip(): value.strip() for key, value in mapping.items()}
    with zipfile.ZipFile(path) as archive:
        entries = {
            info.filename: archive.read(info.filename) for info in archive.infolist()
        }
    applied: set[str] = set()
    for part in ODF_XML_PARTS:
        if part not in entries:
            continue
        root = etree.fromstring(entries[part])
        changed = False
        for element in root.iter():
            for attr in list(element.attrib):
                if xml_localname(attr) in FONT_NAME_ATTRS:
                    value = element.attrib[attr].strip()
                    if value in normalized:
                        element.attrib[attr] = normalized[value]
                        applied.add(value)
                        changed = True
        if changed:
            entries[part] = etree.tostring(
                root, xml_declaration=True, encoding="UTF-8", standalone=True
            )
    temp_path = f"{path}.substituted"
    with zipfile.ZipFile(temp_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, payload in entries.items():
            archive.writestr(name, payload)
    os.replace(temp_path, path)
    return [
        {"requested": name, "replacement": normalized[name]} for name in sorted(applied)
    ]
