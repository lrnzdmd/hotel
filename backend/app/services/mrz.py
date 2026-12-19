"""Deterministic ICAO 9303 MRZ parser (passports TD3, ID cards TD1/TD2).

The vision model only transcribes the MRZ lines; every field is then re-derived here and
validated with the official check digits, so an OCR slip on the document number or a date is
caught instead of silently landing in the guest registry.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

_WEIGHTS = (7, 3, 1)
_MRZ_CHARS = re.compile(r"[^A-Z0-9<]")


def check_digit(value: str) -> int:
    total = 0
    for idx, ch in enumerate(value):
        if ch.isdigit():
            n = int(ch)
        elif "A" <= ch <= "Z":
            n = ord(ch) - 55
        else:  # "<" filler
            n = 0
        total += n * _WEIGHTS[idx % 3]
    return total % 10


@dataclass(slots=True)
class MRZResult:
    format: str  # "TD1" | "TD2" | "TD3"
    document_code: str
    issuing_state: str
    last_name: str
    first_name: str
    document_number: str
    nationality: str
    birth_date: date | None
    sex: str | None  # "M" | "F" | None
    expiry_date: date | None
    checks: dict[str, bool] = field(default_factory=dict)

    @property
    def valid(self) -> bool:
        return bool(self.checks) and all(self.checks.values())

    @property
    def failed_checks(self) -> list[str]:
        return [name for name, ok in self.checks.items() if not ok]


def normalize_lines(raw: str | list[str]) -> list[str]:
    """Clean OCR output into candidate MRZ lines (uppercase, no spaces, only A-Z0-9<)."""
    lines = raw.splitlines() if isinstance(raw, str) else list(raw)
    cleaned: list[str] = []
    for line in lines:
        text = line.strip().upper().replace(" ", "").replace("«", "<")
        text = _MRZ_CHARS.sub("", text)
        if len(text) >= 20 and "<" in text:
            cleaned.append(text)
    return cleaned


def _date(yymmdd: str, *, future: bool) -> date | None:
    if not re.fullmatch(r"\d{6}", yymmdd):
        return None
    yy, mm, dd = int(yymmdd[:2]), int(yymmdd[2:4]), int(yymmdd[4:])
    today = date.today()
    century = 2000 if future else (2000 if 2000 + yy <= today.year else 1900)
    try:
        return date(century + yy, mm, dd)
    except ValueError:
        return None


def _names(field_: str) -> tuple[str, str]:
    last, _, first = field_.partition("<<")
    return (
        last.replace("<", " ").strip(),
        first.replace("<", " ").strip(),
    )


def _sex(ch: str) -> str | None:
    return ch if ch in ("M", "F") else None


def _ok(value: str, digit: str) -> bool:
    return digit.isdigit() and check_digit(value) == int(digit)


def _ok_date(value: str, digit: str) -> bool:
    return _ok(value, digit) and _date(value, future=False) is not None


def _fit(line: str, size: int) -> str:
    return line[:size].ljust(size, "<")


_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ<"


def _variants(text: str) -> list[str]:
    """`text` plus every one-character insertion and deletion."""
    out = [text]
    out += [text[:i] + ch + text[i:] for i in range(len(text) + 1) for ch in _ALPHABET]
    out += [text[:i] + text[i + 1 :] for i in range(len(text))]
    return out


def _single_edits(line: str, size: int) -> list[str]:
    """The line as read, plus repairs of one dropped/extra character and miscounted fillers.

    Vision models typically drop or duplicate one character and miscount long "<" runs, which
    shifts every following field; the check digits tell us which repair is the right one.
    """
    candidates = [_fit(line, size)]
    runs = list(re.finditer(r"<{2,}", line))
    if runs:
        run = max(runs, key=lambda m: m.end() - m.start())
        head, tail = line[: run.start()], line[run.end() :]
        for variant in _variants(head):
            fillers = size - len(variant) - len(tail)
            if fillers >= 1:
                candidates.append(variant + "<" * fillers + tail)
    elif len(line) in (size - 1, size + 1):
        candidates += [v for v in _variants(line) if len(v) == size]
    return candidates


@dataclass(frozen=True, slots=True)
class MRZHints:
    """Values read from the printed side of the document, used to break repair ties."""

    document_number: str | None = None
    birth_date: date | None = None
    expiry_date: date | None = None


def _agreement(r: MRZResult, hints: MRZHints) -> int:
    printed_number = re.sub(r"[^A-Z0-9]", "", (hints.document_number or "").upper())
    return sum(
        (
            bool(printed_number) and r.document_number == printed_number,
            hints.birth_date is not None and r.birth_date == hints.birth_date,
            hints.expiry_date is not None and r.expiry_date == hints.expiry_date,
        )
    )


def _best(candidates: list[MRZResult], hints: MRZHints) -> MRZResult:
    """The repair with most passed check digits, if unambiguous; else the line as read.

    When several different repairs pass the same checks, the one agreeing with the printed
    fields wins; if that is still ambiguous nothing is repaired (the operator must check).
    """
    best_score = max(sum(r.checks.values()) for r in candidates)
    top: dict[tuple[str, date | None, date | None], MRZResult] = {}
    for r in candidates:
        if sum(r.checks.values()) == best_score:
            top.setdefault((r.document_number, r.birth_date, r.expiry_date), r)
    if len(top) == 1:
        return next(iter(top.values()))
    best_agreement = max(_agreement(r, hints) for r in top.values())
    agreeing = [r for r in top.values() if _agreement(r, hints) == best_agreement]
    if best_agreement > 0 and len(agreeing) == 1:
        return agreeing[0]
    return candidates[0]


def parse_mrz(raw: str | list[str], hints: MRZHints | None = None) -> MRZResult | None:
    hints = hints or MRZHints()
    lines = normalize_lines(raw)
    if len(lines) >= 3 and all(26 <= len(line) <= 32 for line in lines[-3:]):
        l1, l2, l3 = lines[-3:]
        # Line 1 holds the document number and its check digit: repair it on its own first,
        # but only when the repair is unambiguous.
        l1_options = _single_edits(l1, 30)
        line1 = l1_options[0]
        if not _ok(line1[5:14], line1[14]):
            passing = {c[5:15]: c for c in l1_options if _ok(c[5:14], c[14])}
            printed = re.sub(r"[^A-Z0-9]", "", (hints.document_number or "").upper())
            agreeing = [c for c in passing.values() if c[5:14].replace("<", "") == printed]
            if len(passing) == 1:
                line1 = next(iter(passing.values()))
            elif len(agreeing) == 1:
                line1 = agreeing[0]
        return _best([_parse_td1([line1, b, _fit(l3, 30)]) for b in _single_edits(l2, 30)], hints)
    if len(lines) >= 2:
        a, b = lines[-2], lines[-1]
        if len(a) >= 40 or len(b) >= 40:
            return _best([_parse_td3(_fit(a, 44), c) for c in _single_edits(b, 44)], hints)
        return _best([_parse_td2(_fit(a, 36), c) for c in _single_edits(b, 36)], hints)
    return None


def _parse_td3(l1: str, l2: str) -> MRZResult:
    last, first = _names(l1[5:44])
    number, number_cd = l2[0:9], l2[9]
    birth, birth_cd = l2[13:19], l2[19]
    expiry, expiry_cd = l2[21:27], l2[27]
    optional, optional_cd = l2[28:42], l2[42]
    composite = l2[0:10] + l2[13:20] + l2[21:43]
    return MRZResult(
        format="TD3",
        document_code=l1[0:2].replace("<", ""),
        issuing_state=l1[2:5].replace("<", ""),
        last_name=last,
        first_name=first,
        document_number=number.replace("<", ""),
        nationality=l2[10:13].replace("<", ""),
        birth_date=_date(birth, future=False),
        sex=_sex(l2[20]),
        expiry_date=_date(expiry, future=True),
        checks={
            "document_number": _ok(number, number_cd),
            "birth_date": _ok_date(birth, birth_cd),
            "expiry_date": _ok_date(expiry, expiry_cd),
            "optional_data": optional_cd == "<" or _ok(optional, optional_cd),
            "composite": _ok(composite, l2[43]),
        },
    )


def _parse_td2(l1: str, l2: str) -> MRZResult:
    last, first = _names(l1[5:36])
    number, number_cd = l2[0:9], l2[9]
    birth, birth_cd = l2[13:19], l2[19]
    expiry, expiry_cd = l2[21:27], l2[27]
    composite = l2[0:10] + l2[13:20] + l2[21:35]
    return MRZResult(
        format="TD2",
        document_code=l1[0:2].replace("<", ""),
        issuing_state=l1[2:5].replace("<", ""),
        last_name=last,
        first_name=first,
        document_number=number.replace("<", ""),
        nationality=l2[10:13].replace("<", ""),
        birth_date=_date(birth, future=False),
        sex=_sex(l2[20]),
        expiry_date=_date(expiry, future=True),
        checks={
            "document_number": _ok(number, number_cd),
            "birth_date": _ok_date(birth, birth_cd),
            "expiry_date": _ok_date(expiry, expiry_cd),
            "composite": _ok(composite, l2[35]),
        },
    )


def _parse_td1(lines: list[str]) -> MRZResult:
    l1, l2, l3 = lines
    number, number_cd = l1[5:14], l1[14]
    birth, birth_cd = l2[0:6], l2[6]
    expiry, expiry_cd = l2[8:14], l2[14]
    composite = l1[5:30] + l2[0:7] + l2[8:15] + l2[18:29]
    last, first = _names(l3)
    return MRZResult(
        format="TD1",
        document_code=l1[0:2].replace("<", ""),
        issuing_state=l1[2:5].replace("<", ""),
        last_name=last,
        first_name=first,
        document_number=number.replace("<", ""),
        nationality=l2[15:18].replace("<", ""),
        birth_date=_date(birth, future=False),
        sex=_sex(l2[7]),
        expiry_date=_date(expiry, future=True),
        checks={
            "document_number": _ok(number, number_cd),
            "birth_date": _ok_date(birth, birth_cd),
            "expiry_date": _ok_date(expiry, expiry_cd),
            "composite": _ok(composite, l2[29]),
        },
    )
