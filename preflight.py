"""Deterministic, offline diagnostics and candidate repairs for fictional CSV labels.

Nothing in this module reads from disk, contacts a service, or uses fixture
answer keys at runtime. Candidate recipes are intentionally conservative.
"""
from __future__ import annotations

import codecs
import csv
import io
import re
from collections import Counter

HEADERS = ["recipient", "street", "city", "region", "postcode", "ticket"]

RECIPES = {
    "delimiter_pipe": {
        "title": "Read pipe-separated fields",
        "guide": "Interpret the file as pipe-separated text, then validate all six columns.",
    },
    "skip_preamble": {
        "title": "Locate the labelled header",
        "guide": "Skip preceding notes and begin at the unique row naming the standard columns.",
    },
    "decode_cp1252": {
        "title": "Decode a legacy Windows export",
        "guide": "Decode Windows-1252 bytes, then parse the standard comma-separated fields.",
    },
    "remove_repeated_header": {
        "title": "Remove repeated column headings",
        "guide": "Keep one header row and omit later exact repetitions of that row.",
    },
    "preserve_quoted_newlines": {
        "title": "Keep quoted line breaks inside a street field",
        "guide": "Parse quoted CSV records with newline preservation and validate each logical row.",
    },
    "map_legacy_columns": {
        "title": "Map legacy field names and ordering",
        "guide": "Use the unique supported legacy aliases to reorder fields into the standard layout.",
    },
}

ALIASES = {
    "name": "recipient",
    "address": "street",
    "town": "city",
    "county": "region",
    "eircode": "postcode",
    "ref": "ticket",
}
_KNOWN_NAMES = set(HEADERS) | set(ALIASES)


def _read(raw: bytes, encoding: str = "utf-8") -> str:
    if not isinstance(raw, bytes):
        raise TypeError("raw must be bytes")
    if len(raw) > 1_000_000:
        raise ValueError("file exceeds the 1 MB diagnostic limit")
    return raw.decode(encoding, errors="strict").lstrip("\ufeff")


def _parse(text: str, delimiter: str = ",") -> list[list[str]]:
    if delimiter not in {",", ";", "\t", "|"}:
        raise ValueError("unsupported delimiter")
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    return list(reader)


def _canonical(row: list[str]) -> list[str] | None:
    lowered = [cell.strip().casefold() for cell in row]
    if lowered == HEADERS:
        return HEADERS.copy()
    if len(lowered) != len(HEADERS):
        return None
    mapped = [ALIASES.get(cell, cell) for cell in lowered]
    return mapped if len(set(mapped)) == len(mapped) and set(mapped) == set(HEADERS) else None


def _header_like(row: list[str]) -> bool:
    labels = [cell.strip().casefold() for cell in row]
    known = sum(cell in _KNOWN_NAMES for cell in labels)
    return len(labels) == len(HEADERS) and known >= 4 and all(
        bool(re.fullmatch(r"[\w -]+", cell)) for cell in labels
    )


def _normalise(text: str, delimiter: str = ",", *, skip_notes: bool = False,
               repeated: bool = False, aliases: bool = False) -> list[list[str]]:
    rows = _parse(text, delimiter)
    if skip_notes:
        matches = [i for i, row in enumerate(rows) if _canonical(row) == HEADERS]
        if len(matches) != 1:
            raise ValueError("a unique standard header was not found")
        if any(row and (len(row)!=1 or not row[0].startswith("# ")) for row in rows[:matches[0]]):
            raise ValueError("refusing to discard an unmarked preamble")
        rows = rows[matches[0]:]
    if not rows:
        raise ValueError("no header or records found")
    header = rows[0]
    if aliases:
        lowered = [c.casefold() for c in header]
        mapped = [ALIASES.get(c, c) for c in lowered]
        if len(mapped) != len(HEADERS) or set(mapped) != set(HEADERS):
            raise ValueError("legacy header is not a unique supported column set")
        order = [mapped.index(key) for key in HEADERS]
    elif _canonical(header) == HEADERS:
        order = list(range(len(HEADERS)))
    else:
        raise ValueError("header does not match the expected columns")
    out = [HEADERS.copy()]
    for row in rows[1:]:
        if _header_like(row):
            if repeated and _canonical(row) == HEADERS:
                continue
            raise ValueError("an extra or conflicting heading appears among the records")
        if len(row) != len(HEADERS):
            raise ValueError(f"record has {len(row)} fields; expected {len(HEADERS)}")
        cooked = [row[i] for i in order]
        if any(not value.strip() or "\x00" in value for value in cooked):
            raise ValueError("record contains a blank field")
        out.append(cooked)
    if len(out) < 2:
        raise ValueError("no data records found")
    return out


def attempt(raw: bytes, slug: str) -> dict:
    """Try one named repair, returning validated rows or a concise reason."""
    if slug not in RECIPES:
        return {"ok": False, "why": "unknown repair recipe", "rows": []}
    try:
        if slug == "decode_cp1252":
            try:
                _read(raw, "utf-8")
            except UnicodeDecodeError:
                pass
            else:
                raise ValueError("UTF-8 is valid; legacy decoding is not evidenced")
            rows = _normalise(_read(raw, "cp1252"))
        elif slug == "delimiter_pipe":
            text = _read(raw)
            parsed = _parse(text, "|")
            if not parsed or _canonical(parsed[0]) != HEADERS:
                raise ValueError("pipe-separated standard header not found")
            rows = _normalise(_read(raw), "|")
        elif slug == "skip_preamble":
            initial = _parse(_read(raw))
            if not initial or _canonical(initial[0]) == HEADERS:
                raise ValueError("no preamble precedes the standard header")
            rows = _normalise(_read(raw), skip_notes=True)
        elif slug == "remove_repeated_header":
            if sum(_canonical(row) == HEADERS for row in _parse(_read(raw))) < 2:
                raise ValueError("no repeated standard header found")
            rows = _normalise(_read(raw), repeated=True)
        elif slug == "preserve_quoted_newlines":
            parsed = _parse(_read(raw))
            if not any("\n" in cell or "\r" in cell for row in parsed for cell in row):
                raise ValueError("no embedded line break was found inside a field")
            rows = _normalise(_read(raw))
        elif slug == "map_legacy_columns":
            first = _parse(_read(raw))
            if not first or _canonical(first[0]) is None or [x.casefold() for x in first[0]] == HEADERS:
                raise ValueError("a uniquely mapped legacy heading is not present")
            rows = _normalise(_read(raw), aliases=True)
        else:  # defensive if the recipe table and dispatch ever diverge
            raise ValueError("repair recipe is not implemented")
        return {"ok": True, "why": "validated", "rows": rows}
    except (UnicodeDecodeError, csv.Error, ValueError, TypeError, OverflowError) as exc:
        return {"ok": False, "why": str(exc)[:180] or type(exc).__name__, "rows": []}


def inspect_file(raw: bytes) -> str:
    """Report observable structure without recommending a repair or naming a recipe."""
    if not isinstance(raw, bytes):
        raise TypeError("Input is not a byte string.")
    if len(raw) > 1_000_000:
        return "File is too large for safe local inspection."
    text = None
    encoding = "UTF-8"
    for candidate in ("utf-8-sig", "cp1252"):
        try:
            text = raw.decode(candidate, errors="strict")
            encoding = "UTF-8 with BOM" if candidate == "utf-8-sig" and raw.startswith(codecs.BOM_UTF8) else ("UTF-8" if candidate == "utf-8-sig" else "Windows-1252-compatible")
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        return f"Bytes: {len(raw)}. Text decoding failed under UTF-8 and Windows-1252."
    candidates = {}
    for delimiter in (",", ";", "\t", "|"):
        try:
            records = _parse(text, delimiter)
            widths = Counter(map(len, records))
            candidates[delimiter] = (records, widths)
        except csv.Error:
            continue
    if not candidates:
        return "No tested separator produced parseable records."
    def quality(item):
        records, widths = item[1]
        return (sum(_canonical(row) is not None for row in records), widths.get(6, 0), -len(widths))
    delimiter, (records, widths) = max(candidates.items(), key=quality)
    if not records:
        return "No printable rows."
    clues = []
    if encoding.startswith("Windows"):
        clues.append("Invalid UTF-8. Letters are readable with Windows-1252 encoding.")
    if delimiter == "|":
        clues.append("Vertical bars separate the fields. A comma reader sees a single column.")
    labels = [i for i,r in enumerate(records) if _canonical(r) is not None]
    if not labels:
        clues.append("Missing or conflicting column names.")
    elif labels[0]:
        clues.append("Export notes precede the field names. The header starts on line "+str(labels[0]+1)+".")
    if len(labels)>1:
        clues.append("Repeated header. The column names appear again between addresses.")
    if labels and [v.casefold() for v in records[labels[0]]]!=HEADERS:
        clues.append("The form uses older column names in a different order.")
    if any("\n" in c or "\r" in c for row in records for c in row):
        clues.append("A quoted street address spans multiple physical lines.")
    if len(widths)>1 and (not labels or not labels[0]):
        clues.append("Uneven field counts suggest a broken record.")
    return " ".join(clues) or "Comma-separated text with a standard heading."


def _csv_bytes(rows: list[list[str]], delimiter: str = ",", encoding: str = "utf-8") -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, delimiter=delimiter, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerows(rows)
    return stream.getvalue().encode(encoding, errors="strict")


def fixtures() -> list[dict]:
    """Build 40 fictional support cases. Gold rows exist only in returned tests."""
    cases = []
    seeds = [
        ["Éva Byrne", "8 Rua da Figueira", "Braga", "Braga", "4700-001", "PX-101"],
        ["Niall O’Rourke", "17 Sráid an Chnoic", "Galway", "Galway", "H91 A2B3", "PX-102"],
        ["Marta Łuczak", "004 Cedar Walk", "Cork", "Cork", "00047", "PX-103"],
        ["Fionnuala Ní Mhaoláin", "3 River Quay", "Dublin", "Dublin", "D02 XY14", "PX-104"],
        ["Róisín Kavanagh", "26 Rue des Fleurs", "Kilkenny", "Kilkenny", "R95 K2N8", "PX-105"],
        ["Samira Osei", "11 Maple Terrace", "Limerick", "Limerick", "00129", "PX-106"],
    ]
    subjects = [
        ("The export opens as one column", "My address lines are joined by bars", "Why is there only one field?", "Our data has vertical stripes between fields", "The importer puts every value into the name box", "This file opens as one long address"),
        ("Can you skip the cover lines?", "The export starts with a report title", "The heading is halfway down the file", "Can you get past these export notes?", "My first row is a print batch note", "Labels start after a few lines of text"),
        ("The accents came out wrong", "Names look garbled in this older export", "Our office PC exported unreadable characters", "The old label tool broke the Irish letters", "The import fails at the first accented name", "Why is UTF-8 decoding failing?"),
        ("A header would print as a label", "There are column names between people", "One label just reads recipient", "Joining two exports duplicated the labels row", "A second heading is in the middle", "Why are field names coming out on paper?"),
        ("Flat number on a new line broke the count", "The street wraps onto another row", "An address is printed across several labels", "My quoted field has several lines", "The flat number starts a new label", "One street takes up three lines"),
        ("Our legacy export puts the reference first", "The column names changed since our update", "The address fields came out in a different order", "The old county and town headers are unrecognised", "The postcode is in a field called eircode", "Can you map a previous label template?"),
    ]
    for family_index, (family, slug) in enumerate([
        ("pipe-separated", "delimiter_pipe"),
        ("preamble before header", "skip_preamble"),
        ("legacy Windows encoding", "decode_cp1252"),
        ("repeated middle header", "remove_repeated_header"),
        ("quoted street line breaks", "preserve_quoted_newlines"),
        ("reordered legacy aliases", "map_legacy_columns"),
    ]):
        for n in range(6):
            batch = []
            for k, original in enumerate(seeds):
                row = original.copy()
                row[0] = f"{row[0]} · {n+1}{k+1}"
                row[5] = f"PX-{family_index+2}{n+1}{k+1:02d}"
                # Distinct printable addresses and a leading-zero postcode throughout.
                if k == 2:
                    row[1] = f"{4+n:03d} Cedar Walk · Block {k+1}"
                    row[4] = f"00{n+1}{k+1:02d}"
                batch.append(row)
            recipe_rows = [HEADERS.copy(), *batch]
            if family_index == 0:
                raw = _csv_bytes(recipe_rows, "|")
            elif family_index == 1:
                marker = [["# Print batch"], [f"# Fictional run {n+1}"]] + [["# Address labels"]]*(n%3)
                raw = _csv_bytes(marker) + _csv_bytes(recipe_rows)
            elif family_index == 2:
                batch[2][0] = f"Marta Luczak · {n+1}3"
                recipe_rows = [HEADERS.copy(), *batch]
                raw = _csv_bytes(recipe_rows, encoding="cp1252")
            elif family_index == 3:
                recipe_rows = [HEADERS.copy(), *batch[:2], HEADERS.copy(), *batch[2:]]
                raw = _csv_bytes(recipe_rows)
            elif family_index == 4:
                batch[0][1] = f'8 Rua da Figueira\r\nApartment {n+1}\r\nPostal doorway'
                recipe_rows = [HEADERS.copy(), *batch]
                raw = _csv_bytes(recipe_rows)
            else:
                legacy = ["ref", "county", "town", "name", "eircode", "address"]
                order = [5, 3, 2, 0, 4, 1]
                legacy_rows = [legacy, *[[row[i] for i in order] for row in batch]]
                raw = _csv_bytes(legacy_rows, ",")
            expected = [HEADERS.copy(), *batch]
            cases.append({
                "id": f"SAFE-{family_index+1}-{n+1}",
                "subject": subjects[family_index][n],
                "raw": raw,
                "expected": slug,
                "family": family,
                "rows": expected,
            })

    # The evidence is genuinely insufficient or the record is malformed.
    held = [
        ("Ambiguous delimiters", _csv_bytes([["recipient", "street,city", "region", "postcode", "ticket", "notes"], seeds[0]], "|"), "The export mixes commas and bars. Which fields belong together?"),
        ("Conflicting repeated headings", _csv_bytes([HEADERS, seeds[0], ["recipient", "street", "city", "region", "postcode", "parcel"]]), "Two exports have slightly different headings. Can you combine them?"),
        ("Truncated record", _csv_bytes([HEADERS, seeds[0][:4]]), "The last two fields disappeared from this address"),
        ("Unsupported bytes", b"recipient,street,city,region,postcode,ticket\n\xff\xfe\x81", "Can you recover the unreadable address from this file?"),
    ]
    for i, (family, raw, subject) in enumerate(held, 1):
        cases.append({
            "id": f"HOLD-{i}",
            "subject": subject,
            "raw": raw,
            "expected": None,
            "family": family,
            "rows": [],
        })
    return cases

