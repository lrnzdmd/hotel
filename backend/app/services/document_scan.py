"""Read an identity document photo with the local vision model and pre-fill a guest card.

Privacy by design: the image bytes live only in memory for the duration of the request; they
are never written to disk, the database or the logs. Only the fields the operator confirms are
stored (see guest_registry), and they are purged after the retention period.
"""

from __future__ import annotations

import base64
import json
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Protocol

import httpx

from app.core.config import get_settings
from app.models.enums import GuestDocumentType
from app.services.mrz import MRZHints, MRZResult, parse_mrz


class DocumentScanError(RuntimeError):
    """The vision model is unreachable or returned something unusable."""


class UnsupportedImageError(ValueError):
    """The upload is not a JPEG/PNG/WEBP image."""


def sniff_image_type(data: bytes) -> str:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    raise UnsupportedImageError("Formato non supportato: carica una foto JPG, PNG o WEBP.")


class VisionClient(Protocol):
    async def extract(self, images: list[tuple[str, bytes]], prompt: str) -> dict[str, Any]:
        """Return the JSON object the model produced for the given images."""
        ...


_FIELDS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "document_type": {
            "type": "string",
            "enum": ["passport", "id_card", "driving_license", "residence_permit", "other"],
        },
        "last_name": {"type": "string"},
        "first_name": {"type": "string"},
        "sex": {"type": "string", "enum": ["M", "F", ""]},
        "birth_date": {"type": "string"},
        "birth_place": {"type": "string"},
        "birth_country": {"type": "string"},
        "citizenship": {"type": "string"},
        "document_number": {"type": "string"},
        "document_issuer": {"type": "string"},
        "document_expiry": {"type": "string"},
        "mrz_lines": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "document_type",
        "last_name",
        "first_name",
        "sex",
        "birth_date",
        "birth_place",
        "birth_country",
        "citizenship",
        "document_number",
        "document_issuer",
        "document_expiry",
        "mrz_lines",
    ],
}

PROMPT = (
    "Sei un lettore di documenti d'identità per la reception di un hotel. "
    "Nelle immagini c'è un documento (carta d'identità, passaporto, patente o permesso di "
    "soggiorno), fronte e a volte retro. Trascrivi SOLO quello che leggi, senza inventare: "
    "se un dato non c'è o non si legge lascia la stringa vuota.\n"
    "- Date nel formato AAAA-MM-GG. Luogo e data di nascita possono stare sulla stessa riga "
    "(es. 'FIRENZE (FI) 12.03.1985'): separali.\n"
    "- document_number: il numero del documento, spesso in alto (es. 'N. CA12345AB').\n"
    "- document_type: id_card per la carta d'identità, passport per il passaporto.\n"
    "- sex: M o F.\n"
    "- birth_place: comune o città di nascita; birth_country: stato di nascita in italiano.\n"
    "- citizenship: cittadinanza in italiano (es. Italia, Germania).\n"
    "- document_issuer: ente o comune che ha rilasciato il documento.\n"
    "- mrz_lines: se c'è la zona a lettura ottica (righe con i caratteri <<<), copia ogni "
    "riga carattere per carattere, senza saltare cifre e contando bene i '<' (ogni riga è "
    "lunga 44 caratteri sui passaporti, 30 sulle carte d'identità), altrimenti lista vuota."
)


class LlamaServerVisionClient:
    """Local multimodal llama-server (OpenAI-compatible chat API with image inputs)."""

    def __init__(self, base_url: str, *, timeout: float) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout

    async def extract(self, images: list[tuple[str, bytes]], prompt: str) -> dict[str, Any]:
        content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
        for mime, data in images:
            encoded = base64.b64encode(data).decode("ascii")
            content.append(
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}}
            )
        payload = {
            "messages": [{"role": "user", "content": content}],
            "temperature": 0.0,
            "stream": False,
            "response_format": {"type": "json_object", "schema": _FIELDS_SCHEMA},
        }
        async with httpx.AsyncClient(base_url=self._base_url, timeout=self._timeout) as client:
            try:
                response = await client.post("/v1/chat/completions", json=payload)
                response.raise_for_status()
            except httpx.HTTPError as exc:
                raise DocumentScanError("Il lettore documenti locale non risponde.") from exc
        try:
            text = response.json()["choices"][0]["message"]["content"]
            parsed = json.loads(text)
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise DocumentScanError("Il lettore documenti ha restituito dati illeggibili.") from exc
        if not isinstance(parsed, dict):
            raise DocumentScanError("Il lettore documenti ha restituito dati illeggibili.")
        return parsed


def get_vision_client() -> VisionClient:
    settings = get_settings()
    return LlamaServerVisionClient(
        settings.llama_vision_url, timeout=settings.vision_timeout_seconds
    )


# ICAO country codes -> Italian name, for the most common guests. Unknown codes are kept as-is.
COUNTRY_IT: dict[str, str] = {
    "ITA": "Italia",
    "D": "Germania",
    "DEU": "Germania",
    "FRA": "Francia",
    "ESP": "Spagna",
    "PRT": "Portogallo",
    "GBR": "Regno Unito",
    "IRL": "Irlanda",
    "USA": "Stati Uniti",
    "CAN": "Canada",
    "CHE": "Svizzera",
    "AUT": "Austria",
    "NLD": "Paesi Bassi",
    "BEL": "Belgio",
    "LUX": "Lussemburgo",
    "DNK": "Danimarca",
    "SWE": "Svezia",
    "NOR": "Norvegia",
    "FIN": "Finlandia",
    "POL": "Polonia",
    "CZE": "Repubblica Ceca",
    "SVK": "Slovacchia",
    "HUN": "Ungheria",
    "ROU": "Romania",
    "BGR": "Bulgaria",
    "GRC": "Grecia",
    "HRV": "Croazia",
    "SVN": "Slovenia",
    "ALB": "Albania",
    "UKR": "Ucraina",
    "RUS": "Russia",
    "TUR": "Turchia",
    "ISR": "Israele",
    "CHN": "Cina",
    "JPN": "Giappone",
    "KOR": "Corea del Sud",
    "IND": "India",
    "AUS": "Australia",
    "NZL": "Nuova Zelanda",
    "BRA": "Brasile",
    "ARG": "Argentina",
    "MEX": "Messico",
    "MAR": "Marocco",
    "EGY": "Egitto",
    "ZAF": "Sudafrica",
}

_FIELD_LABELS = {
    "document_number": "numero del documento",
    "birth_date": "data di nascita",
    "expiry_date": "data di scadenza",
    "optional_data": "dati aggiuntivi",
    "composite": "controllo complessivo",
}


@dataclass(slots=True)
class ScanResult:
    fields: dict[str, Any]
    verified_fields: list[str] = field(default_factory=list)
    mrz_found: bool = False
    mrz_valid: bool = False
    mrz_failed_checks: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    value = " ".join(value.split())
    return value or None


def _iso_date(value: Any) -> date | None:
    text = _text(value)
    if text is None:
        return None
    match = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", text)
    if match is None:
        match_it = re.fullmatch(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})", text)
        if match_it is None:
            return None
        dd, mm, yyyy = match_it.groups()
    else:
        yyyy, mm, dd = match.groups()
    try:
        return date(int(yyyy), int(mm), int(dd))
    except ValueError:
        return None


def _fold(text: str) -> str:
    stripped = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^A-Z]", "", stripped.upper())


# Names, adjectives and other spellings the model may print -> Italian country name.
_COUNTRY_ALIASES: dict[str, str] = {
    "ITALIA": "Italia",
    "ITALIANA": "Italia",
    "ITALIANO": "Italia",
    "ITALY": "Italia",
    "ITALIAN": "Italia",
    "DEUTSCH": "Germania",
    "DEUTSCHE": "Germania",
    "DEUTSCHLAND": "Germania",
    "GERMANY": "Germania",
    "GERMAN": "Germania",
    "BUNDESREPUBLIKDEUTSCHLAND": "Germania",
    "FRANCE": "Francia",
    "FRANCAISE": "Francia",
    "FRENCH": "Francia",
    "ESPANA": "Spagna",
    "ESPANOLA": "Spagna",
    "SPAIN": "Spagna",
    "SPANISH": "Spagna",
    "UNITEDKINGDOM": "Regno Unito",
    "BRITISHCITIZEN": "Regno Unito",
    "BRITISH": "Regno Unito",
    "UNITEDSTATES": "Stati Uniti",
    "UNITEDSTATESOFAMERICA": "Stati Uniti",
    "USA": "Stati Uniti",
    "SCHWEIZ": "Svizzera",
    "SUISSE": "Svizzera",
    "SVIZZERA": "Svizzera",
    "SWITZERLAND": "Svizzera",
    "OSTERREICH": "Austria",
    "NEDERLAND": "Paesi Bassi",
    "NEDERLANDSE": "Paesi Bassi",
    "NETHERLANDS": "Paesi Bassi",
    "JAPAN": "Giappone",
    "JAPANESE": "Giappone",
    "CHINA": "Cina",
}
_LOWER_WORDS = {"di", "del", "della", "de", "da", "dei", "e", "von", "van", "der", "la", "le"}


def _nice(text: str | None) -> str | None:
    """MÜNCHEN -> München, COMUNE DI FIRENZE -> Comune di Firenze, FIRENZE (FI) -> Firenze (FI).

    Text the document prints in mixed case is kept as is.
    """
    if not text or text != text.upper():
        return text
    words = []
    for idx, word in enumerate(text.split(" ")):
        if re.fullmatch(r"\(?[A-Z]{2}\)?", word) and word.startswith("("):
            words.append(word)  # province code, e.g. (FI)
        elif idx > 0 and word.lower() in _LOWER_WORDS:
            words.append(word.lower())
        else:
            words.append("-".join(part.capitalize() for part in word.split("-")))
    return " ".join(words)


def _country(code_or_name: str | None) -> str | None:
    if not code_or_name:
        return None
    key = _fold(code_or_name)
    return COUNTRY_IT.get(code_or_name.upper()) or _COUNTRY_ALIASES.get(key) or _nice(code_or_name)


def _doc_type_from_mrz(code: str) -> GuestDocumentType:
    if code.startswith("P"):
        return GuestDocumentType.PASSPORT
    if code.startswith(("I", "C", "A")):
        return GuestDocumentType.ID_CARD
    return GuestDocumentType.OTHER


def _apply_mrz(fields: dict[str, Any], mrz: MRZResult, result: ScanResult) -> None:
    # Names: the MRZ has no accents (NICOLO for Nicolò), so keep the printed name when it is
    # the same person, otherwise trust the check-digit-protected MRZ.
    for key, mrz_value in (("last_name", mrz.last_name), ("first_name", mrz.first_name)):
        printed = fields.get(key)
        if mrz_value and (not printed or _fold(printed) != _fold(mrz_value)):
            fields[key] = _nice(mrz_value)
    if mrz.sex:
        fields["sex"] = mrz.sex
    fields["document_type"] = _doc_type_from_mrz(mrz.document_code).value
    if mrz.nationality:
        fields["citizenship"] = _country(mrz.nationality)
    if not fields.get("document_issuer") and mrz.issuing_state:
        fields["document_issuer"] = _country(mrz.issuing_state)

    checked = {
        "document_number": ("document_number", mrz.document_number),
        "birth_date": ("birth_date", mrz.birth_date),
        "expiry_date": ("document_expiry", mrz.expiry_date),
    }
    for check_name, (field_name, value) in checked.items():
        if mrz.checks.get(check_name) and value:
            fields[field_name] = value
            result.verified_fields.append(field_name)
        elif value and not fields.get(field_name):
            fields[field_name] = value  # shown to the operator as "da controllare"
    if mrz.valid:
        result.verified_fields += ["sex", "citizenship"]
        result.verified_fields += [
            key
            for key, value in (("last_name", mrz.last_name), ("first_name", mrz.first_name))
            if value and _fold(fields[key] or "") == _fold(value)
        ]


def build_scan_result(raw: dict[str, Any], *, today: date | None = None) -> ScanResult:
    """Merge what the vision model read with the MRZ (which wins where its check digits pass)."""
    today = today or date.today()
    doc_type = _text(raw.get("document_type"))
    fields: dict[str, Any] = {
        "document_type": doc_type if doc_type in {t.value for t in GuestDocumentType} else None,
        "last_name": _nice(_text(raw.get("last_name"))),
        "first_name": _nice(_text(raw.get("first_name"))),
        "sex": raw.get("sex") if raw.get("sex") in ("M", "F") else None,
        "birth_date": _iso_date(raw.get("birth_date")),
        "birth_place": _nice(_text(raw.get("birth_place"))),
        "birth_country": _country(_text(raw.get("birth_country"))),
        "citizenship": _country(_text(raw.get("citizenship"))),
        "document_number": _text(raw.get("document_number")),
        "document_issuer": _nice(_text(raw.get("document_issuer"))),
        "document_expiry": _iso_date(raw.get("document_expiry")),
    }
    result = ScanResult(fields=fields)

    raw_mrz = raw.get("mrz_lines")
    mrz_lines = (
        [line for line in raw_mrz if isinstance(line, str)] if isinstance(raw_mrz, list) else []
    )
    hints = MRZHints(
        document_number=fields["document_number"],
        birth_date=fields["birth_date"],
        expiry_date=fields["document_expiry"],
    )
    mrz = parse_mrz(mrz_lines, hints) if mrz_lines else None
    if mrz is not None:
        result.mrz_found = True
        result.mrz_valid = mrz.valid
        result.mrz_failed_checks = mrz.failed_checks
        _apply_mrz(fields, mrz, result)
        if not mrz.valid:
            labels = ", ".join(_FIELD_LABELS.get(c, c) for c in mrz.failed_checks)
            result.warnings.append(
                f"La banda di lettura ottica non torna ({labels}): controlla bene quei dati "
                "sul documento."
            )
    else:
        result.warnings.append(
            "Nessuna banda di lettura ottica trovata: i dati sono letti dalla foto, "
            "ricontrollali tutti. Se il documento ha un retro con le righe <<<, caricalo."
        )

    if (
        fields["birth_country"] is None
        and fields["citizenship"] == "Italia"
        and fields["birth_place"]
    ):
        fields["birth_country"] = "Italia"
    expiry = fields["document_expiry"]
    if isinstance(expiry, date) and expiry < today:
        result.warnings.append(f"Documento scaduto il {expiry:%d/%m/%Y}: chiedine un altro.")
    missing = [
        k for k in ("last_name", "first_name", "birth_date", "document_number") if not fields[k]
    ]
    if missing:
        result.warnings.append("Alcuni dati non si leggono: completali a mano.")
    return result


async def scan_document(
    images: list[tuple[str, bytes]], *, client: VisionClient | None = None
) -> ScanResult:
    raw = await (client or get_vision_client()).extract(images, PROMPT)
    return build_scan_result(raw)
