#!/usr/bin/env python3
"""Gera um PDF organizado a partir de uma exportação JSON ou CSV do Bitwarden.

O PDF é compacto (sem capa ou índice, duas colunas por página e visual em preto
e branco) e inclui logins, notas seguras, cartões, identidades, chaves SSH e
campos personalizados. O script também aceita arquivos simples com os campos
nome, e-mail/usuário, senha e observações. Todo o processamento é local:
nenhum dado é enviado para a internet.

Uso:
    python bitwarden_pdf.py exportacao.json
    python bitwarden_pdf.py exportacao.csv -o credenciais.pdf
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import sys
import tempfile
import unicodedata
from collections import deque
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

__version__ = "1.2.0"

DEFAULT_TITLE = "Cofre de Credenciais"
DEFAULT_OUTPUT = "credenciais-bitwarden.pdf"

BASE_DIR = Path(__file__).resolve().parent
FONT_DIR = BASE_DIR / "assets" / "fonts"

FONT_REGULAR = "BWSans"
FONT_BOLD = "BWSans-Bold"
FONT_MONO = "BWMono"

# ---------------------------------------------------------------------------
# Cores e medidas
# ---------------------------------------------------------------------------

BLACK = HexColor("#000000")
INK = HexColor("#111111")
BODY = HexColor("#1F1F1F")
MUTED = HexColor("#555555")
WHITE = HexColor("#FFFFFF")
LINE = HexColor("#CCCCCC")
HEADER_BG = HexColor("#F0F0F0")
PASSWORD_BG = HexColor("#F0F0F0")

PAGE_W, PAGE_H = A4
MARGIN_X = 12 * mm
COLUMN_GAP = 14.0
COLUMN_COUNT = 2
COLUMN_W = (PAGE_W - 2 * MARGIN_X - COLUMN_GAP * (COLUMN_COUNT - 1)) / COLUMN_COUNT
CONTENT_W = PAGE_W - 2 * MARGIN_X
CONTENT_TOP = PAGE_H - 21 * mm
CONTENT_BOTTOM = 16.5 * mm

# Layout compacto em duas colunas: blocos com borda fina, cabeçalho cinza e
# campos empilhados sem desperdiçar espaço. Todas as cores são escala de cinza.
BLOCK_PAD_X = 6.0
BLOCK_PAD_BOTTOM = 3.4
BLOCK_RADIUS = 4.0
BLOCK_BORDER = 0.65
RECORD_GAP = 6.0

HEADER_PAD_TOP = 4.0
HEADER_PAD_BOTTOM = 4.0
CONTINUATION_HEADER_H = 16.0

BADGE_W = 18.0
BADGE_H = 11.0
BADGE_FONT_SIZE = 5.8

TYPE_PILL_H = 10.0
TYPE_PILL_FONT_SIZE = 5.0
TYPE_PILL_TRACKING = 0.35
TYPE_PILL_PAD_X = 4.2

LABEL_SIZE = 5.2
LABEL_TRACKING = 0.45

VALUE_SIZE = 7.4
PASSWORD_SIZE = 7.5
NOTES_SIZE = 7.2
DETAIL_SIZE = 7.0
DETAIL_LABEL_SIZE = 5.0
DETAIL_LABEL_GAP = 4.5
INLINE_LABEL_GAP = 5.0

VALUE_LEADING = 9.6
DETAIL_LEADING = 9.1

FIELD_PAD_TOP = 2.2
FIELD_LABEL_H = 5.8
FIELD_LABEL_GAP = 1.2
FIELD_PAD_BOTTOM = 2.4
CARD_FIXED = FIELD_PAD_TOP + FIELD_LABEL_H + FIELD_LABEL_GAP + FIELD_PAD_BOTTOM

INLINE_PAD_TOP = 2.0
INLINE_PAD_BOTTOM = 2.4
INLINE_FIXED = INLINE_PAD_TOP + INLINE_PAD_BOTTOM

# ---------------------------------------------------------------------------
# Erros e modelos
# ---------------------------------------------------------------------------


class ParseError(ValueError):
    """Erro de leitura ou validação do arquivo de entrada."""


@dataclass(frozen=True)
class Credential:
    """Um registro que será impresso no PDF.

    ``kind`` diferencia logins de notas seguras, cartões, identidades e chaves
    SSH. ``details`` guarda pares (rótulo, valor) desses outros tipos e de
    campos personalizados, preservando todos os dados do item.
    """

    name: str
    email: str = ""
    password: str = ""
    notes: str = ""
    kind: str = "login"
    details: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class LoadResult:
    """Resultado do carregamento de um arquivo de exportação."""

    credentials: list[Credential]
    source_format: str
    skipped: int = 0


# ---------------------------------------------------------------------------
# Normalização de campos e leitura de JSON/CSV
# ---------------------------------------------------------------------------

FIELD_ALIASES: dict[str, set[str]] = {
    "name": {
        "name",
        "nome",
        "titulo",
        "title",
        "item",
        "servico",
        "conta",
        "account",
        "plataforma",
        "app",
    },
    "email": {
        "email",
        "e_mail",
        "login_username",
        "username",
        "usuario",
        "user",
        "login",
        "login_email",
    },
    "password": {
        "password",
        "senha",
        "login_password",
        "pass",
        "passwd",
    },
    "notes": {
        "notes",
        "note",
        "observacoes",
        "observacao",
        "obs",
        "anotacoes",
        "comentarios",
        "comentario",
    },
}
ALIAS_TO_FIELD: dict[str, str] = {
    alias: field_name
    for field_name, aliases in FIELD_ALIASES.items()
    for alias in aliases
}

CONTAINER_KEYS = {
    "items",
    "credentials",
    "credenciais",
    "data",
    "dados",
    "registros",
    "records",
    "accounts",
    "contas",
    "logins",
}

TYPE_TO_KIND = {
    "1": "login",
    "login": "login",
    "2": "note",
    "note": "note",
    "nota": "note",
    "nota_segura": "note",
    "secure_note": "note",
    "securenote": "note",
    "3": "card",
    "card": "card",
    "cartao": "card",
    "4": "identity",
    "identity": "identity",
    "identidade": "identity",
    "5": "ssh_key",
    "ssh_key": "ssh_key",
    "sshkey": "ssh_key",
    "chave_ssh": "ssh_key",
}

KIND_LABELS = {
    "login": "LOGIN",
    "note": "NOTA SEGURA",
    "card": "CARTÃO",
    "identity": "IDENTIDADE",
    "ssh_key": "CHAVE SSH",
    "other": "ITEM",
}

USERNAME_KEYS = {"username", "user", "usuario", "email", "e_mail", "login_username"}
PASSWORD_KEYS = {"password", "senha", "pass", "passwd", "login_password"}
LOGIN_KEYS = {"login"}
CARD_KEYS = {"card", "cartao"}
IDENTITY_KEYS = {"identity", "identidade"}
SSH_KEY_KEYS = {"sshkey", "ssh_key", "chave_ssh"}
NOTE_KEYS = {"securenote", "secure_note", "nota_segura"}


def _normalize_key(key: Any) -> str:
    """Normaliza um nome de campo: sem acentos, minúsculo e com '_'."""

    text = unicodedata.normalize("NFKD", str(key))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower().strip()
    text = re.sub(r"[\s\-./]+", "_", text)
    text = re.sub(r"_+", "_", text).strip("_")
    return text


def _kind_from_type(value: Any) -> str | None:
    if value is None:
        return None
    return TYPE_TO_KIND.get(_normalize_key(value))


def _kind_label(kind: str) -> str:
    return KIND_LABELS.get(kind, KIND_LABELS["login"])


def _decode_bytes(raw: bytes) -> str:
    """Decodifica o arquivo tentando UTF-8 (com/sem BOM) e cp1252."""

    for encoding in ("utf-8-sig", "utf-8", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ParseError(
        "Não foi possível ler o arquivo: codificação não suportada. "
        "Salve-o como UTF-8 e tente novamente."
    )


def detect_format(text: str) -> str:
    """Detecta JSON ou CSV pelo conteúdo (JSON começa com '{' ou '[')."""

    stripped = text.lstrip("\ufeff \t\r\n")
    if stripped.startswith(("{", "[")):
        return "json"
    return "csv"


def _collapse_ws(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def _clean_multiline(value: str) -> str:
    text = value.replace("\r\n", "\n").replace("\r", "\n")
    text = "".join(
        ch for ch in text if ch in "\n\t" or unicodedata.category(ch)[0] != "C"
    )
    return text.replace("\t", "    ")


def _clean_name(value: str) -> str:
    return _collapse_ws(_clean_multiline(value))


def _clean_email(value: str) -> str:
    return _collapse_ws(_clean_multiline(value))


def _clean_password(value: str) -> str:
    # Senhas podem ter espaços no início/fim: apenas normalizamos quebras de linha
    # e caracteres de controle que não fazem sentido na impressão.
    return _clean_multiline(value)


def _clean_notes(value: str) -> str:
    text = _clean_multiline(value).strip()
    if not text:
        return ""
    return "\n".join(line.rstrip() for line in text.split("\n"))


def _to_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "Sim" if value else "Não"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, indent=2)
    return str(value)


def _find_nested_dict(
    normalized: Sequence[tuple[str, Any]], keys: set[str]
) -> dict[str, Any] | None:
    for key, value in normalized:
        if key in keys and isinstance(value, dict):
            return {_normalize_key(k): v for k, v in value.items()}
    return None


def _clean_detail(value: Any) -> str:
    text = _clean_multiline(_to_text(value)).strip()
    return text


def _add_detail(
    details: list[tuple[str, str]],
    seen: set[tuple[str, str]],
    label: str,
    value: Any,
) -> None:
    clean_label = _clean_name(label) or "Campo"
    clean_value = _clean_detail(value)
    if not clean_value:
        return
    pair = (clean_label, clean_value)
    if pair not in seen:
        seen.add(pair)
        details.append(pair)


def _format_expiry(month: Any, year: Any) -> str:
    month_text = _to_text(month).strip()
    year_text = _to_text(year).strip()
    if month_text.isdigit() and len(month_text) == 1:
        month_text = month_text.zfill(2)
    if month_text and year_text:
        return f"{month_text}/{year_text}"
    return month_text or year_text


def _parse_json_item(item: dict[str, Any]) -> Credential | None:
    """Extrai um registro de um objeto JSON (nativo ou genérico)."""

    normalized: list[tuple[str, Any]] = [
        (_normalize_key(key), value) for key, value in item.items()
    ]

    nested_login = _find_nested_dict(normalized, LOGIN_KEYS)
    nested_card = _find_nested_dict(normalized, CARD_KEYS)
    nested_identity = _find_nested_dict(normalized, IDENTITY_KEYS)
    nested_ssh = _find_nested_dict(normalized, SSH_KEY_KEYS)
    nested_note = _find_nested_dict(normalized, NOTE_KEYS)

    explicit_type = next(
        (value for key, value in normalized if key in {"type", "tipo"}), None
    )
    if nested_login is not None:
        kind = "login"
    else:
        kind = _kind_from_type(explicit_type)
        if kind is None or kind == "login":
            if nested_card is not None:
                kind = "card"
            elif nested_identity is not None:
                kind = "identity"
            elif nested_ssh is not None:
                kind = "ssh_key"
            elif nested_note is not None:
                kind = "note"
            else:
                kind = "login"

    values: dict[str, str | None] = {
        "name": None,
        "email": None,
        "password": None,
        "notes": None,
    }
    recognized = False
    details: list[tuple[str, str]] = []
    seen_details: set[tuple[str, str]] = set()

    for key, value in normalized:
        field_name = ALIAS_TO_FIELD.get(key)
        if not field_name:
            continue
        if isinstance(value, dict) and key == "login":
            continue
        recognized = True
        if values[field_name] is None:
            values[field_name] = _to_text(value)

    if nested_login is not None:
        recognized = True
        nested_username = next(
            (
                _to_text(v)
                for k, v in nested_login.items()
                if k in USERNAME_KEYS and _to_text(v).strip()
            ),
            "",
        )
        nested_password = next(
            (
                _to_text(v)
                for k, v in nested_login.items()
                if k in PASSWORD_KEYS and _to_text(v)
            ),
            "",
        )
        if not (values["email"] or "").strip():
            values["email"] = nested_username
        if not (values["password"] or ""):
            values["password"] = nested_password

    if nested_note is not None:
        recognized = True
        if not (values["notes"] or "").strip():
            nested_notes = _clean_detail(nested_note.get("notes", ""))
            if nested_notes:
                values["notes"] = nested_notes

    if nested_card is not None:
        recognized = True
        _add_detail(
            details,
            seen_details,
            "Titular",
            nested_card.get("cardholdername", nested_card.get("cardholder_name")),
        )
        _add_detail(details, seen_details, "Bandeira", nested_card.get("brand"))
        _add_detail(details, seen_details, "Número", nested_card.get("number"))
        _add_detail(
            details,
            seen_details,
            "Validade",
            _format_expiry(nested_card.get("expmonth"), nested_card.get("expyear")),
        )
        _add_detail(
            details,
            seen_details,
            "Código de segurança",
            nested_card.get("code", nested_card.get("cvv")),
        )

    if nested_identity is not None:
        recognized = True
        if not (values["email"] or "").strip():
            nested_email = _clean_email(_to_text(nested_identity.get("email", "")))
            if nested_email:
                values["email"] = nested_email
        full_name = " ".join(
            part.strip()
            for part in (
                _to_text(nested_identity.get("firstname", "")),
                _to_text(nested_identity.get("middlename", "")),
                _to_text(nested_identity.get("lastname", "")),
            )
            if part.strip()
        )
        _add_detail(details, seen_details, "Nome completo", full_name)
        _add_detail(details, seen_details, "Tratamento", nested_identity.get("title"))
        _add_detail(details, seen_details, "Usuário", nested_identity.get("username"))
        _add_detail(details, seen_details, "Telefone", nested_identity.get("phone"))
        _add_detail(details, seen_details, "Empresa", nested_identity.get("company"))
        address = ", ".join(
            part.strip()
            for part in (
                _to_text(nested_identity.get("address1", "")),
                _to_text(nested_identity.get("address2", "")),
            )
            if part.strip()
        )
        _add_detail(details, seen_details, "Endereço", address)
        city = _to_text(nested_identity.get("city", "")).strip()
        state = _to_text(nested_identity.get("state", "")).strip()
        if city and state:
            _add_detail(details, seen_details, "Cidade / Estado", f"{city} - {state}")
        else:
            _add_detail(details, seen_details, "Cidade / Estado", city or state)
        _add_detail(details, seen_details, "CEP", nested_identity.get("postalcode"))
        _add_detail(details, seen_details, "País", nested_identity.get("country"))
        _add_detail(details, seen_details, "CPF / SSN", nested_identity.get("ssn"))
        _add_detail(
            details, seen_details, "Passaporte", nested_identity.get("passportnumber")
        )
        _add_detail(details, seen_details, "CNH", nested_identity.get("licensenumber"))

    if nested_ssh is not None:
        recognized = True
        # A ordem deixa os dados mais curtos primeiro e a chave privada por último.
        _add_detail(
            details, seen_details, "Impressão digital", nested_ssh.get("fingerprint")
        )
        _add_detail(details, seen_details, "Chave pública", nested_ssh.get("publickey"))
        _add_detail(
            details, seen_details, "Chave privada", nested_ssh.get("privatekey")
        )

    for key, value in normalized:
        if key != "fields" or not isinstance(value, list):
            continue
        recognized = True
        for custom_field in value:
            if not isinstance(custom_field, dict):
                continue
            field_data = {_normalize_key(k): v for k, v in custom_field.items()}
            _add_detail(
                details,
                seen_details,
                _to_text(field_data.get("name", "")) or "Campo",
                field_data.get("value", ""),
            )

    if not recognized:
        return None

    name = _clean_name(values["name"] or "")
    email = _clean_email(values["email"] or "")
    password = _clean_password(values["password"] or "")
    notes = _clean_notes(values["notes"] or "")

    if not any((name, email, password, notes, details)):
        return None

    return Credential(
        name=name,
        email=email,
        password=password,
        notes=notes,
        kind=kind,
        details=tuple(details),
    )


def parse_json_text(text: str) -> LoadResult:
    """Converte o conteúdo de um JSON (Bitwarden ou genérico) em credenciais."""

    try:
        data = json.loads(text.lstrip("\ufeff"))
    except json.JSONDecodeError as exc:
        raise ParseError(
            f"JSON inválido na linha {exc.lineno}, coluna {exc.colno}: {exc.msg}."
        ) from exc

    if isinstance(data, dict) and (
        data.get("encrypted") is True or data.get("passwordProtected") is True
    ):
        raise ParseError(
            "Este JSON está criptografado/protegido por senha e não pode ser lido. "
            "Exporte novamente sem proteção por senha ou use o formato CSV."
        )

    if isinstance(data, list):
        raw_items: list[Any] = data
    elif isinstance(data, dict):
        raw_items = []
        found_container = False
        for key, value in data.items():
            if _normalize_key(key) in CONTAINER_KEYS and isinstance(value, list):
                raw_items = value
                found_container = True
                break
        if not found_container:
            raw_items = [data]
    else:
        raise ParseError(
            "JSON não reconhecido: esperado um objeto ou uma lista de credenciais."
        )

    credentials: list[Credential] = []
    skipped = 0
    for item in raw_items:
        if not isinstance(item, dict):
            skipped += 1
            continue
        parsed = _parse_json_item(item)
        if parsed is None:
            skipped += 1
        else:
            credentials.append(parsed)

    if not credentials:
        raise ParseError(
            "Nenhum item com dados foi encontrado no JSON. "
            "Verifique se o arquivo é uma exportação de credenciais do Bitwarden."
        )

    return LoadResult(credentials=credentials, source_format="JSON", skipped=skipped)


def _detect_delimiter(text: str) -> str:
    sample = "\n".join(text.splitlines()[:20])
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        return dialect.delimiter
    except csv.Error:
        first_line = next((line for line in text.splitlines() if line.strip()), "")
        counts = [(first_line.count(delim), delim) for delim in (",", ";", "\t", "|")]
        best_count, best_delim = max(counts, key=lambda pair: pair[0])
        return best_delim if best_count > 0 else ","


def parse_csv_text(text: str) -> LoadResult:
    """Converte o conteúdo de um CSV (Bitwarden ou genérico) em credenciais."""

    text = text.lstrip("\ufeff")
    if not text.strip():
        raise ParseError("O CSV está vazio.")

    delimiter = _detect_delimiter(text)
    try:
        rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
    except csv.Error as exc:
        raise ParseError(f"CSV inválido: {exc}") from exc

    header_index = next(
        (i for i, row in enumerate(rows) if any(cell.strip() for cell in row)),
        None,
    )
    if header_index is None:
        raise ParseError("O CSV está vazio.")

    header = rows[header_index]
    normalized_headers = [_normalize_key(cell) for cell in header]
    header_set = set(normalized_headers)

    field_to_index: dict[str, int] = {}
    for index, key in enumerate(normalized_headers):
        field_name = ALIAS_TO_FIELD.get(key)
        if field_name and field_name not in field_to_index:
            field_to_index[field_name] = index

    if not ({"name", "email", "password"} & set(field_to_index)):
        found = ", ".join(cell.strip() for cell in header if cell.strip()) or "(vazio)"
        raise ParseError(
            "CSV sem colunas reconhecidas. Use nomes como name/nome, "
            "login_username/email, login_password/senha e notes/observações. "
            f"Colunas encontradas: {found}."
        )

    type_index = next(
        (i for i, key in enumerate(normalized_headers) if key in {"type", "tipo"}),
        None,
    )
    native_login_csv = bool(
        {"login_username", "login_password", "login_uri", "login_totp"} & header_set
    )

    def cell(row: list[str], field_name: str) -> str:
        index = field_to_index.get(field_name)
        if index is None or index >= len(row):
            return ""
        return row[index]

    credentials: list[Credential] = []
    skipped = 0
    for row in rows[header_index + 1 :]:
        if not row or not any(str(value).strip() for value in row):
            continue

        kind = "login"
        if native_login_csv and type_index is not None:
            row_type = row[type_index].strip() if type_index < len(row) else ""
            kind = _kind_from_type(row_type) or "login"

        credential = Credential(
            name=_clean_name(cell(row, "name")),
            email=_clean_email(cell(row, "email")),
            password=_clean_password(cell(row, "password")),
            notes=_clean_notes(cell(row, "notes")),
            kind=kind,
        )
        if not any(
            (credential.name, credential.email, credential.password, credential.notes)
        ):
            continue
        credentials.append(credential)

    if not credentials:
        raise ParseError("Nenhum registro de credencial válido foi encontrado no CSV.")

    return LoadResult(credentials=credentials, source_format="CSV", skipped=skipped)


def load_file(path: str | os.PathLike[str]) -> LoadResult:
    """Lê um arquivo JSON ou CSV e retorna as credenciais encontradas."""

    file_path = Path(path).expanduser()
    if not file_path.exists():
        raise ParseError(f"Arquivo não encontrado: {file_path}")
    if file_path.is_dir():
        raise ParseError(
            f"O caminho informado é uma pasta, não um arquivo: {file_path}"
        )
    try:
        raw = file_path.read_bytes()
    except OSError as exc:
        raise ParseError(
            f"Não foi possível ler o arquivo '{file_path}': {exc}"
        ) from exc

    text = _decode_bytes(raw)
    file_format = detect_format(text)
    if file_format == "json":
        return parse_json_text(text)
    return parse_csv_text(text)


# ---------------------------------------------------------------------------
# Fontes e utilidades de texto
# ---------------------------------------------------------------------------

_FONTS_REGISTERED = False


def _register_fonts() -> None:
    global _FONTS_REGISTERED
    if _FONTS_REGISTERED:
        return

    font_files = {
        FONT_REGULAR: "DejaVuSans.ttf",
        FONT_BOLD: "DejaVuSans-Bold.ttf",
        FONT_MONO: "DejaVuSansMono.ttf",
    }
    for font_name, filename in font_files.items():
        font_path = FONT_DIR / filename
        if not font_path.is_file():
            raise RuntimeError(
                f"Fonte ausente: {font_path}. Reclone o repositório ou restaure a pasta assets/fonts."
            )
        pdfmetrics.registerFont(TTFont(font_name, str(font_path)))
    _FONTS_REGISTERED = True


def _text_width(text: str, font_name: str, font_size: float) -> float:
    _register_fonts()
    return pdfmetrics.stringWidth(text, font_name, font_size)


def _is_renderable(char: str, cmaps: Sequence[dict[int, int]]) -> bool:
    """Verifica se o caractere existe em todas as fontes informadas.

    Caracteres fora do BMP (emoji, por exemplo) não são bem suportados pelo
    ReportLab/TTFont e são tratados como não renderizáveis.
    """

    codepoint = ord(char)
    if codepoint > 0xFFFF:
        return False
    return all(cmap.get(codepoint) for cmap in cmaps)


def _font_cmaps(font_names: Sequence[str]) -> list[dict[int, int]]:
    _register_fonts()
    return [pdfmetrics.getFont(name).face.charToGlyph for name in font_names]


def _sanitize_for_font(text: str, *font_names: str) -> tuple[str, list[str]]:
    """Substitui caracteres sem glifo por ``[U+XXXX]`` e informa os trocados."""

    if not text:
        return text, []

    cmaps = _font_cmaps(font_names)
    parts: list[str] = []
    replaced: list[str] = []
    for char in text:
        if char == "\n" or _is_renderable(char, cmaps):
            parts.append(char)
        else:
            token = f"[U+{ord(char):04X}]"
            parts.append(token)
            if token not in replaced:
                replaced.append(token)
    return "".join(parts), replaced


def _count_unsupported_characters(credentials: Iterable[Credential]) -> int:
    """Conta caracteres que precisarão ser representados como ``[U+XXXX]``."""

    total = 0
    for credential in credentials:
        fields: list[tuple[str, tuple[str, ...]]] = [
            (credential.name, (FONT_BOLD, FONT_REGULAR)),
            (credential.email, (FONT_REGULAR,)),
            (credential.password, (FONT_MONO,)),
            (credential.notes, (FONT_REGULAR,)),
        ]
        for label, value in credential.details:
            fields.append((label, (FONT_BOLD,)))
            fields.append((value, (FONT_REGULAR,)))
        for value, fonts in fields:
            cmaps = _font_cmaps(fonts)
            total += sum(
                1 for char in value if char != "\n" and not _is_renderable(char, cmaps)
            )
    return total


def _split_long_token(
    token: str, font_name: str, font_size: float, max_width: float
) -> list[str]:
    chunks: list[str] = []
    current = ""
    for char in token:
        candidate = current + char
        if current and _text_width(candidate, font_name, font_size) > max_width:
            chunks.append(current)
            current = char
        else:
            current = candidate
    if current or not chunks:
        chunks.append(current)
    return chunks


def wrap_text(
    text: str,
    font_name: str,
    font_size: float,
    max_width: float,
    *,
    break_long_words: bool = True,
) -> list[str]:
    """Quebra texto em linhas que cabem em max_width, preservando parágrafos.

    Linhas vazias no texto original são preservadas como ``""``.
    """

    if not text:
        return []

    lines: list[str] = []
    for paragraph in text.split("\n"):
        if paragraph == "":
            lines.append("")
            continue

        current = ""
        for token in re.findall(r"\S+|\s+", paragraph):
            if token.isspace():
                if current:
                    current += " "
                continue

            candidate = f"{current}{token}" if current else token
            if _text_width(candidate, font_name, font_size) <= max_width:
                current = candidate
                continue

            if current:
                lines.append(current.rstrip())
                current = ""

            if _text_width(token, font_name, font_size) <= max_width:
                current = token
            elif break_long_words:
                chunks = _split_long_token(token, font_name, font_size, max_width)
                lines.extend(chunks[:-1])
                current = chunks[-1]
            else:
                current = token

        if current.strip():
            lines.append(current.rstrip())
        elif not lines or lines[-1] != "":
            lines.append("")

    # Remove apenas a linha vazia criada pelo parágrafo final.
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def wrap_password(password: str, max_width: float) -> list[str]:
    """Quebra uma senha caractere a caractere, sem perder espaços."""

    if not password:
        return []
    lines: list[str] = []
    for paragraph in password.split("\n"):
        if paragraph == "":
            lines.append("")
            continue
        current = ""
        for char in paragraph:
            candidate = current + char
            if current and _text_width(candidate, FONT_MONO, PASSWORD_SIZE) > max_width:
                lines.append(current)
                current = char
            else:
                current = candidate
        lines.append(current)
    return lines


def truncate_text(
    text: str,
    font_name: str,
    font_size: float,
    max_width: float,
    ellipsis: str = "…",
) -> str:
    """Corta um texto em uma linha com reticências se passar da largura."""

    text = _collapse_ws(text)
    if _text_width(text, font_name, font_size) <= max_width:
        return text

    ellipsis_width = _text_width(ellipsis, font_name, font_size)
    if max_width <= ellipsis_width:
        return ""

    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        candidate = text[:middle] + ellipsis
        if _text_width(candidate, font_name, font_size) <= max_width:
            low = middle
        else:
            high = middle - 1
    return text[:low].rstrip() + ellipsis


def _line_baseline(
    line_top: float, font_name: str, font_size: float, leading: float
) -> float:
    """Calcula a linha de base para centralizar verticalmente uma linha."""

    _register_fonts()
    ascent = pdfmetrics.getAscent(font_name, font_size)
    descent = pdfmetrics.getDescent(font_name, font_size)
    return line_top - (leading - (ascent - descent)) / 2.0 - ascent


def _format_date(value: datetime) -> str:
    return f"{value.day:02d}/{value.month:02d}/{value.year}"


def _format_time(value: datetime) -> str:
    return f"{value.hour:02d}:{value.minute:02d}"


def _draw_tracked_text(
    c: canvas.Canvas,
    x: float,
    y: float,
    text: str,
    font_name: str,
    font_size: float,
    color: Any,
    tracking: float = 0.0,
) -> float:
    """Desenha texto com espaçamento entre letras e retorna a largura usada."""

    c.saveState()
    text_object = c.beginText(x, y)
    text_object.setFont(font_name, font_size)
    text_object.setFillColor(color)
    if tracking:
        text_object.setCharSpace(tracking)
    text_object.textOut(text)
    c.drawText(text_object)
    c.restoreState()
    return pdfmetrics.stringWidth(text, font_name, font_size) + tracking * max(
        len(text) - 1, 0
    )


def _draw_right_tracked_text(
    c: canvas.Canvas,
    right_x: float,
    y: float,
    text: str,
    font_name: str,
    font_size: float,
    color: Any,
    tracking: float = 0.0,
) -> None:
    width = pdfmetrics.stringWidth(text, font_name, font_size) + tracking * max(
        len(text) - 1, 0
    )
    _draw_tracked_text(
        c, right_x - width, y, text, font_name, font_size, color, tracking
    )


def _draw_lock(
    c: canvas.Canvas,
    cx: float,
    cy: float,
    body_width: float,
    body_color: Any,
    shackle_color: Any,
    keyhole_color: Any,
    *,
    draw_keyhole: bool = True,
) -> None:
    """Desenha um cadeado vetorial centralizado em (cx, cy)."""

    body_w = body_width
    body_h = body_w * 0.72
    total_h = body_w  # altura total: corpo + arco do cadeado
    body_top = cy + total_h / 2.0 - body_h
    body_bottom = body_top - body_h

    shackle_r = body_w * 0.28
    shackle_lw = max(body_w * 0.135, 0.9)
    arc_r = shackle_r - shackle_lw / 2.0
    arc_cy = body_top

    c.saveState()
    c.setStrokeColor(shackle_color)
    c.setLineWidth(shackle_lw)
    c.setLineCap(1)

    # Arco superior do cadeado
    c.arc(
        cx - arc_r,
        arc_cy - arc_r,
        cx + arc_r,
        arc_cy + arc_r,
        startAng=0,
        extent=180,
    )
    # Pernas do arco, escondidas parcialmente pelo corpo
    leg_bottom = body_top - body_h * 0.25
    c.line(cx - arc_r, arc_cy, cx - arc_r, leg_bottom)
    c.line(cx + arc_r, arc_cy, cx + arc_r, leg_bottom)

    # Corpo
    c.setFillColor(body_color)
    c.setStrokeColor(body_color)
    c.setLineWidth(0.1)
    c.roundRect(
        cx - body_w / 2.0,
        body_bottom,
        body_w,
        body_h,
        body_w * 0.13,
        stroke=0,
        fill=1,
    )

    if draw_keyhole:
        c.setFillColor(keyhole_color)
        hole_r = body_w * 0.072
        hole_cy = body_bottom + body_h * 0.60
        c.circle(cx, hole_cy, hole_r, stroke=0, fill=1)
        stem_w = body_w * 0.048
        stem_h = body_h * 0.23
        c.roundRect(
            cx - stem_w / 2.0,
            hole_cy - stem_h,
            stem_w,
            stem_h,
            stem_w / 2.0,
            stroke=0,
            fill=1,
        )
    c.restoreState()


# ---------------------------------------------------------------------------
# Planejamento do layout: duas colunas compactas em preto e branco
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DetailLine:
    label: str
    value: str


@dataclass
class RecordLayout:
    credential: Credential
    display_name: str
    kind: str
    type_label: str
    name_lines: list[str]
    name_size: float
    name_leading: float
    inline_label_col_w: float
    email_lines: list[str]
    email_empty: bool
    email_label: str
    show_email: bool
    password_lines: list[str]
    password_empty: bool
    show_password: bool
    detail_lines: list[DetailLine]
    detail_label_col_w: float
    notes_lines: list[str]
    notes_empty: bool
    show_notes: bool


@dataclass
class Segment:
    kind: str
    lines: list[Any]
    top: float
    height: float
    continued: bool = False
    empty: bool = False
    label_col_w: float = 0.0
    label: str = ""


@dataclass
class PageBlock:
    record_no: int
    layout: RecordLayout
    header_top: float
    header_h: float
    segments: list[Segment]
    is_continuation: bool
    gap_before: bool
    bottom: float
    column: int = 0


@dataclass
class PagePlan:
    blocks: list[PageBlock] = field(default_factory=list)


@dataclass
class DocumentPlan:
    layouts: list[RecordLayout]
    pages: list[PagePlan]
    total_pages: int


@dataclass
class _PendingSegment:
    kind: str
    lines: list[Any]
    empty: bool = False
    continued: bool = False
    label_col_w: float = 0.0
    label: str = ""


EMAIL_LABEL = "E-MAIL / USUÁRIO"
EMAIL_LABEL_OTHER = "E-MAIL"
PASSWORD_LABEL = "SENHA"
NOTES_LABEL = "OBSERVAÇÕES"
DETAILS_LABEL = "DETALHES"
EMAIL_PLACEHOLDER = "E-mail ou usuário não informado."
PASSWORD_PLACEHOLDER = "Senha não informada."
NOTES_PLACEHOLDER = "Nenhuma observação registrada."


def _tracked_text_width(
    text: str, font_name: str, font_size: float, tracking: float
) -> float:
    return _text_width(text, font_name, font_size) + tracking * max(len(text) - 1, 0)


def _column_x(column: int) -> float:
    return MARGIN_X + column * (COLUMN_W + COLUMN_GAP)


def _type_pill_width(type_label: str) -> float:
    return TYPE_PILL_PAD_X * 2 + _tracked_text_width(
        type_label, FONT_BOLD, TYPE_PILL_FONT_SIZE, TYPE_PILL_TRACKING
    )


def _record_header_height(layout: RecordLayout) -> float:
    content_h = max(
        TYPE_PILL_H,
        BADGE_H,
        len(layout.name_lines) * layout.name_leading,
    )
    return HEADER_PAD_TOP + content_h + HEADER_PAD_BOTTOM


def _prepare_record(credential: Credential) -> RecordLayout:
    _register_fonts()

    kind = credential.kind or "login"
    if kind not in KIND_LABELS:
        kind = "other"
    type_label = _kind_label(kind)

    name = _clean_name(credential.name) or "Sem nome"
    email = _clean_email(credential.email)
    password = _clean_password(credential.password)
    notes = _clean_notes(credential.notes)

    # Emojis e outros caracteres sem glifo nas fontes incluídas são impressos
    # como [U+XXXX] para que a informação não seja perdida silenciosamente.
    name, _ = _sanitize_for_font(name, FONT_BOLD, FONT_REGULAR)
    email, _ = _sanitize_for_font(email, FONT_REGULAR)
    password, _ = _sanitize_for_font(password, FONT_MONO)
    notes, _ = _sanitize_for_font(notes, FONT_REGULAR)

    clean_details: list[tuple[str, str]] = []
    for label, value in credential.details:
        clean_label = _clean_name(label) or "Campo"
        clean_value = _clean_multiline(value).strip()
        if not clean_value:
            continue
        clean_label, _ = _sanitize_for_font(clean_label, FONT_BOLD)
        clean_value, _ = _sanitize_for_font(clean_value, FONT_REGULAR)
        clean_details.append((clean_label, clean_value))

    inner_w = COLUMN_W - 2 * BLOCK_PAD_X
    pill_w = _type_pill_width(type_label)
    name_offset = BADGE_W + 4.0
    name_max_w = max(inner_w - name_offset - pill_w - 4.0, 60.0)

    chosen_size = 9.2
    name_lines: list[str] = []
    for size in (9.2, 8.8, 8.4, 8.0, 7.6):
        lines = wrap_text(name, FONT_BOLD, size, name_max_w)
        chosen_size = size
        name_lines = lines
        if len(lines) <= 2:
            break
    if len(name_lines) > 2:
        name_lines = name_lines[:2]
        name_lines[-1] = truncate_text(
            name_lines[-1] + "…", FONT_BOLD, chosen_size, name_max_w
        )
    name_leading = chosen_size * 1.18

    inline_label_col_w = (
        _tracked_text_width(EMAIL_LABEL, FONT_BOLD, LABEL_SIZE, LABEL_TRACKING)
        + INLINE_LABEL_GAP
    )
    inline_value_max_w = max(inner_w - inline_label_col_w, 60.0)
    notes_max_w = inner_w

    email_label = EMAIL_LABEL if kind == "login" else EMAIL_LABEL_OTHER
    email_empty = not email
    show_email = kind == "login" or bool(email)
    email_lines = (
        wrap_text(
            email or EMAIL_PLACEHOLDER, FONT_REGULAR, VALUE_SIZE, inline_value_max_w
        )
        if show_email
        else []
    )

    password_empty = not password
    show_password = kind == "login" or bool(password)
    if not show_password:
        password_lines = []
    elif password_empty:
        password_lines = wrap_text(
            PASSWORD_PLACEHOLDER, FONT_REGULAR, VALUE_SIZE, inline_value_max_w
        )
    else:
        password_lines = wrap_password(password, inline_value_max_w)

    detail_lines: list[DetailLine] = []
    detail_label_col_w = 0.0
    if clean_details:
        details_available_w = inner_w
        raw_col_w = (
            max(
                _text_width(label.upper(), FONT_BOLD, DETAIL_LABEL_SIZE)
                for label, _ in clean_details
            )
            + DETAIL_LABEL_GAP
        )
        detail_label_col_w = min(raw_col_w, details_available_w * 0.42)
        detail_value_w = max(details_available_w - detail_label_col_w, 50.0)
        for label, value in clean_details:
            shown_label = truncate_text(
                label.upper(),
                FONT_BOLD,
                DETAIL_LABEL_SIZE,
                max(detail_label_col_w - DETAIL_LABEL_GAP, 20.0),
            )
            wrapped = wrap_text(value, FONT_REGULAR, DETAIL_SIZE, detail_value_w)
            for index, line in enumerate(wrapped or [""]):
                detail_lines.append(
                    DetailLine(label=shown_label if index == 0 else "", value=line)
                )

    notes_empty = not notes
    show_notes = kind in {"login", "note"} or bool(notes)
    notes_lines = (
        wrap_text(notes or NOTES_PLACEHOLDER, FONT_REGULAR, NOTES_SIZE, notes_max_w)
        if show_notes
        else []
    )

    return RecordLayout(
        credential=Credential(
            name=name,
            email=email,
            password=password,
            notes=notes,
            kind=kind,
            details=tuple(clean_details),
        ),
        display_name=name,
        kind=kind,
        type_label=type_label,
        name_lines=name_lines or ["Sem nome"],
        name_size=chosen_size,
        name_leading=name_leading,
        inline_label_col_w=inline_label_col_w,
        email_lines=email_lines,
        email_empty=email_empty,
        email_label=email_label,
        show_email=show_email,
        password_lines=password_lines,
        password_empty=password_empty,
        show_password=show_password,
        detail_lines=detail_lines,
        detail_label_col_w=detail_label_col_w,
        notes_lines=notes_lines,
        notes_empty=notes_empty,
        show_notes=show_notes,
    )


def _pending_segments(layout: RecordLayout) -> list[_PendingSegment]:
    segments: list[_PendingSegment] = []
    if layout.show_email:
        segments.append(
            _PendingSegment(
                kind="email",
                lines=list(layout.email_lines),
                empty=layout.email_empty,
                label_col_w=layout.inline_label_col_w,
                label=layout.email_label,
            )
        )
    if layout.show_password:
        segments.append(
            _PendingSegment(
                kind="password",
                lines=list(layout.password_lines),
                empty=layout.password_empty,
                label_col_w=layout.inline_label_col_w,
                label=PASSWORD_LABEL,
            )
        )
    if layout.detail_lines:
        segments.append(
            _PendingSegment(
                kind="details",
                lines=list(layout.detail_lines),
                label_col_w=layout.detail_label_col_w,
            )
        )
    if layout.show_notes:
        segments.append(
            _PendingSegment(
                kind="notes", lines=list(layout.notes_lines), empty=layout.notes_empty
            )
        )
    if not segments:
        segments.append(
            _PendingSegment(kind="notes", lines=[NOTES_PLACEHOLDER], empty=True)
        )
    return segments


def _segment_leading(kind: str) -> float:
    return DETAIL_LEADING if kind == "details" else VALUE_LEADING


def _segment_height(kind: str, line_count: int) -> float:
    if kind in {"email", "password"}:
        return INLINE_FIXED + line_count * VALUE_LEADING
    return CARD_FIXED + line_count * _segment_leading(kind)


def _total_record_height(
    layout: RecordLayout, segments: Sequence[_PendingSegment]
) -> float:
    header_h = _record_header_height(layout)
    content_h = sum(_segment_height(seg.kind, len(seg.lines)) for seg in segments)
    return header_h + content_h + BLOCK_PAD_BOTTOM


def _place_whole_record(
    page: PagePlan,
    layout: RecordLayout,
    record_no: int,
    segments: Sequence[_PendingSegment],
    top: float,
    gap_before: bool,
    column: int = 0,
) -> float:
    header_h = _record_header_height(layout)
    y = top - header_h
    placed: list[Segment] = []
    for pending in segments:
        height = _segment_height(pending.kind, len(pending.lines))
        placed.append(
            Segment(
                kind=pending.kind,
                lines=list(pending.lines),
                top=y,
                height=height,
                continued=pending.continued,
                empty=pending.empty,
                label_col_w=pending.label_col_w,
                label=pending.label,
            )
        )
        y -= height
    bottom = y - BLOCK_PAD_BOTTOM
    page.blocks.append(
        PageBlock(
            record_no=record_no,
            layout=layout,
            header_top=top,
            header_h=header_h,
            segments=placed,
            is_continuation=False,
            gap_before=gap_before,
            bottom=bottom,
            column=column,
        )
    )
    return bottom


def _advance_column(
    pages: list[PagePlan], page_index: int, column: int
) -> tuple[int, int]:
    if column + 1 < COLUMN_COUNT:
        return page_index, column + 1
    pages.append(PagePlan())
    return page_index + 1, 0


def _split_long_record(
    pages: list[PagePlan],
    page_index: int,
    column: int,
    layout: RecordLayout,
    record_no: int,
    segments: Sequence[_PendingSegment],
) -> tuple[int, int, float]:
    pending = deque(segments)
    first_fragment = True
    last_bottom = CONTENT_TOP

    while pending:
        page = pages[page_index]
        header_h = (
            _record_header_height(layout) if first_fragment else CONTINUATION_HEADER_H
        )
        header_top = CONTENT_TOP
        y = header_top - header_h
        placed: list[Segment] = []

        while pending:
            seg = pending[0]
            if not seg.lines:
                pending.popleft()
                continue
            leading = _segment_leading(seg.kind)
            fixed = INLINE_FIXED if seg.kind in {"email", "password"} else CARD_FIXED
            available = y - CONTENT_BOTTOM - BLOCK_PAD_BOTTOM
            max_lines = int((available - fixed) // leading)
            if max_lines < 1:
                break

            take = min(max_lines, len(seg.lines))
            chunk = seg.lines[:take]
            height = _segment_height(seg.kind, take)
            placed.append(
                Segment(
                    kind=seg.kind,
                    lines=chunk,
                    top=y,
                    height=height,
                    continued=seg.continued,
                    empty=seg.empty,
                    label_col_w=seg.label_col_w,
                    label=seg.label,
                )
            )
            y -= height

            if take >= len(seg.lines):
                pending.popleft()
            else:
                seg.lines = seg.lines[take:]
                seg.continued = True
                break

        if not placed:
            # Garantia de progresso caso a geometria mude no futuro.
            seg = pending[0]
            if not seg.lines:
                pending.popleft()
                continue
            height = _segment_height(seg.kind, 1)
            placed.append(
                Segment(
                    kind=seg.kind,
                    lines=seg.lines[:1],
                    top=y,
                    height=height,
                    continued=seg.continued,
                    empty=seg.empty,
                    label_col_w=seg.label_col_w,
                    label=seg.label,
                )
            )
            y -= height
            if len(seg.lines) <= 1:
                pending.popleft()
            else:
                seg.lines = seg.lines[1:]
                seg.continued = True

        bottom = y - BLOCK_PAD_BOTTOM
        page.blocks.append(
            PageBlock(
                record_no=record_no,
                layout=layout,
                header_top=header_top,
                header_h=header_h,
                segments=placed,
                is_continuation=not first_fragment,
                gap_before=False,
                bottom=bottom,
                column=column,
            )
        )
        last_bottom = bottom
        first_fragment = False

        if pending:
            page_index, column = _advance_column(pages, page_index, column)

    return page_index, column, last_bottom


def _rebalance_last_page(page: PagePlan) -> None:
    """Distribui registros inteiros da última página entre as duas colunas.

    Sem isso, uma exportação pequena ficaria toda na coluna da esquerda. Se a
    página tiver fragmentos de continuação, ela é mantida como está para não
    mexer em registros divididos entre colunas ou páginas.
    """

    blocks = page.blocks
    if len(blocks) < 2:
        return
    if any(block.is_continuation for block in blocks):
        return
    if len({block.record_no for block in blocks}) != len(blocks):
        return

    heights = [block.header_top - block.bottom for block in blocks]
    capacity = CONTENT_TOP - CONTENT_BOTTOM
    count = len(blocks)
    best_split: int | None = None
    best_max = float("inf")
    for split in range(1, count):
        left_h = sum(heights[:split]) + RECORD_GAP * (split - 1)
        right_h = sum(heights[split:]) + RECORD_GAP * (count - split - 1)
        biggest = max(left_h, right_h)
        if biggest < best_max:
            best_max = biggest
            best_split = split

    if best_split is None or best_max > capacity:
        return

    groups = (blocks[:best_split], blocks[best_split:])
    for column, group in enumerate(groups):
        cursor = CONTENT_TOP
        for index, block in enumerate(group):
            gap_before = index > 0
            new_top = cursor - (RECORD_GAP if gap_before else 0.0)
            old_top = block.header_top
            height = old_top - block.bottom
            delta = new_top - old_top
            block.column = column
            block.gap_before = gap_before
            block.header_top = new_top
            block.bottom = new_top - height
            for segment in block.segments:
                segment.top += delta
            cursor = block.bottom


def _build_document_plan(credentials: Sequence[Credential]) -> DocumentPlan:
    layouts = [_prepare_record(credential) for credential in credentials]
    pages: list[PagePlan] = [PagePlan()]
    page_index = 0
    column = 0
    cursor = CONTENT_TOP
    full_capacity = CONTENT_TOP - CONTENT_BOTTOM

    for record_index, layout in enumerate(layouts):
        record_no = record_index + 1
        segments = _pending_segments(layout)
        total_h = _total_record_height(layout, segments)
        page = pages[page_index]
        column_blocks = [block for block in page.blocks if block.column == column]
        gap_before = bool(column_blocks)
        available = cursor - CONTENT_BOTTOM - (RECORD_GAP if gap_before else 0.0)

        if total_h <= available:
            top = cursor - (RECORD_GAP if gap_before else 0.0)
            cursor = _place_whole_record(
                page, layout, record_no, segments, top, gap_before, column
            )
        elif total_h <= full_capacity:
            if gap_before:
                page_index, column = _advance_column(pages, page_index, column)
            cursor = _place_whole_record(
                pages[page_index],
                layout,
                record_no,
                segments,
                CONTENT_TOP,
                False,
                column,
            )
        else:
            if gap_before:
                page_index, column = _advance_column(pages, page_index, column)
            page_index, column, cursor = _split_long_record(
                pages, page_index, column, layout, record_no, segments
            )

    _rebalance_last_page(pages[-1])
    return DocumentPlan(layouts=layouts, pages=pages, total_pages=len(pages))


# ---------------------------------------------------------------------------
# Desenho do PDF
# ---------------------------------------------------------------------------


def _draw_footer(
    c: canvas.Canvas,
    page_no: int,
    total_pages: int,
    generated_at: datetime,
) -> None:
    line_y = 12 * mm
    baseline = 7.4 * mm

    c.saveState()
    c.setStrokeColor(LINE)
    c.setLineWidth(0.5)
    c.line(MARGIN_X, line_y, PAGE_W - MARGIN_X, line_y)

    c.setFont(FONT_REGULAR, 6.2)
    c.setFillColor(MUTED)
    left_text = (
        f"Documento privado • gerado em {_format_date(generated_at)} "
        f"às {_format_time(generated_at)}"
    )
    c.drawString(MARGIN_X, baseline, left_text)

    c.setFont(FONT_BOLD, 6.2)
    c.setFillColor(MUTED)
    c.drawRightString(PAGE_W - MARGIN_X, baseline, f"Página {page_no} de {total_pages}")
    c.restoreState()


def _draw_brand_header(c: canvas.Canvas, title: str, right_text: str) -> None:
    center_y = PAGE_H - 11.5 * mm
    baseline = center_y - 2.1

    _draw_lock(
        c,
        MARGIN_X + 3.2,
        center_y,
        6.4,
        body_color=BLACK,
        shackle_color=BLACK,
        keyhole_color=WHITE,
    )

    brand = truncate_text(title.upper(), FONT_BOLD, 6.8, CONTENT_W * 0.62)
    _draw_tracked_text(
        c, MARGIN_X + 10.5, baseline, brand, FONT_BOLD, 6.8, BLACK, tracking=0.7
    )
    _draw_right_tracked_text(
        c,
        PAGE_W - MARGIN_X,
        baseline,
        right_text,
        FONT_BOLD,
        6.5,
        MUTED,
        tracking=0.4,
    )

    c.saveState()
    c.setStrokeColor(LINE)
    c.setLineWidth(0.5)
    c.line(MARGIN_X, PAGE_H - 16 * mm, PAGE_W - MARGIN_X, PAGE_H - 16 * mm)
    c.restoreState()


def _draw_type_pill(
    c: canvas.Canvas, type_label: str, right_x: float, center_y: float
) -> None:
    pill_w = _type_pill_width(type_label)
    x = right_x - pill_w
    bottom = center_y - TYPE_PILL_H / 2.0

    c.saveState()
    c.setFillColor(WHITE)
    c.setStrokeColor(BLACK)
    c.setLineWidth(0.45)
    c.roundRect(x, bottom, pill_w, TYPE_PILL_H, TYPE_PILL_H / 2.0, stroke=1, fill=1)
    baseline = _line_baseline(
        bottom + TYPE_PILL_H, FONT_BOLD, TYPE_PILL_FONT_SIZE, TYPE_PILL_H
    )
    text_w = _tracked_text_width(
        type_label, FONT_BOLD, TYPE_PILL_FONT_SIZE, TYPE_PILL_TRACKING
    )
    _draw_tracked_text(
        c,
        x + (pill_w - text_w) / 2.0,
        baseline,
        type_label,
        FONT_BOLD,
        TYPE_PILL_FONT_SIZE,
        BLACK,
        tracking=TYPE_PILL_TRACKING,
    )
    c.restoreState()


def _draw_record_header(
    c: canvas.Canvas,
    layout: RecordLayout,
    record_no: int,
    top: float,
    header_h: float,
    column: int,
    width: float,
) -> None:
    x = _column_x(column)
    inner_x = x + BLOCK_PAD_X
    inner_right = x + width - BLOCK_PAD_X
    content_top = top - HEADER_PAD_TOP
    first_line_center = content_top - layout.name_leading / 2.0

    badge_text = f"{record_no:02d}"
    badge_bottom = first_line_center - BADGE_H / 2.0
    c.saveState()
    c.setFillColor(BLACK)
    c.roundRect(inner_x, badge_bottom, BADGE_W, BADGE_H, 2.2, stroke=0, fill=1)
    c.setFont(FONT_BOLD, BADGE_FONT_SIZE)
    c.setFillColor(WHITE)
    badge_baseline = _line_baseline(
        badge_bottom + BADGE_H, FONT_BOLD, BADGE_FONT_SIZE, BADGE_H
    )
    c.drawCentredString(inner_x + BADGE_W / 2.0, badge_baseline, badge_text)
    c.restoreState()

    name_x = inner_x + BADGE_W + 4.0
    c.saveState()
    c.setFillColor(INK)
    c.setFont(FONT_BOLD, layout.name_size)
    line_top = content_top
    for line in layout.name_lines:
        baseline = _line_baseline(
            line_top, FONT_BOLD, layout.name_size, layout.name_leading
        )
        c.drawString(name_x, baseline, line)
        line_top -= layout.name_leading
    c.restoreState()

    _draw_type_pill(c, layout.type_label, inner_right, first_line_center)


def _draw_continuation_header(
    c: canvas.Canvas,
    layout: RecordLayout,
    top: float,
    header_h: float,
    column: int,
    width: float,
) -> None:
    x = _column_x(column)
    inner_x = x + BLOCK_PAD_X
    inner_right = x + width - BLOCK_PAD_X
    label = "CONTINUAÇÃO"
    label_w = _tracked_text_width(label, FONT_BOLD, LABEL_SIZE, LABEL_TRACKING)
    baseline = _line_baseline(top, FONT_BOLD, 7.3, header_h)

    _draw_tracked_text(
        c,
        inner_x,
        baseline + 0.2,
        label,
        FONT_BOLD,
        LABEL_SIZE,
        MUTED,
        tracking=LABEL_TRACKING,
    )

    name_x = inner_x + label_w + 5.0
    name = truncate_text(
        layout.display_name, FONT_BOLD, 7.3, max(inner_right - name_x, 20.0)
    )
    c.saveState()
    c.setFont(FONT_BOLD, 7.3)
    c.setFillColor(INK)
    c.drawString(name_x, baseline, name)
    c.restoreState()


def _draw_segment(c: canvas.Canvas, segment: Segment, x: float, width: float) -> None:
    top = segment.top
    height = segment.height
    bottom = top - height
    kind = segment.kind
    inner_x = x + BLOCK_PAD_X

    if kind in {"email", "password"}:
        leading = VALUE_LEADING
        line_top = top - INLINE_PAD_TOP
        if kind == "password":
            c.saveState()
            c.setFillColor(PASSWORD_BG)
            c.rect(x + 1.5, bottom + 0.4, width - 3.0, height - 0.8, stroke=0, fill=1)
            c.restoreState()
            label_text = segment.label or PASSWORD_LABEL
            value_font = FONT_REGULAR if segment.empty else FONT_MONO
            value_size = VALUE_SIZE if segment.empty else PASSWORD_SIZE
        else:
            label_text = segment.label or EMAIL_LABEL
            value_font = FONT_REGULAR
            value_size = VALUE_SIZE

        value_x = inner_x + segment.label_col_w
        c.saveState()
        label_baseline = _line_baseline(line_top, FONT_BOLD, LABEL_SIZE, leading)
        _draw_tracked_text(
            c,
            inner_x,
            label_baseline,
            label_text,
            FONT_BOLD,
            LABEL_SIZE,
            MUTED,
            tracking=LABEL_TRACKING,
        )
        c.setFont(value_font, value_size)
        c.setFillColor(MUTED if segment.empty else INK)
        for index, line in enumerate(segment.lines):
            current_top = line_top - index * leading
            baseline = _line_baseline(current_top, value_font, value_size, leading)
            if line:
                c.drawString(value_x, baseline, line)
        c.restoreState()
        return

    if kind == "details":
        leading = DETAIL_LEADING
        label_text = DETAILS_LABEL
        value_size = DETAIL_SIZE
        value_color = BODY
    else:
        leading = VALUE_LEADING
        label_text = NOTES_LABEL
        value_size = NOTES_SIZE
        value_color = MUTED if segment.empty else BODY

    if segment.continued:
        label_text = f"{label_text} (CONTINUAÇÃO)"

    label_top = top - FIELD_PAD_TOP
    label_baseline = _line_baseline(label_top, FONT_BOLD, LABEL_SIZE, FIELD_LABEL_H)
    _draw_tracked_text(
        c,
        inner_x,
        label_baseline,
        label_text,
        FONT_BOLD,
        LABEL_SIZE,
        MUTED,
        tracking=LABEL_TRACKING,
    )

    value_top = label_top - FIELD_LABEL_H - FIELD_LABEL_GAP
    c.saveState()
    if kind == "details":
        value_x = inner_x + segment.label_col_w
        for index, detail in enumerate(segment.lines):
            line_top = value_top - index * leading
            baseline = _line_baseline(line_top, FONT_REGULAR, DETAIL_SIZE, leading)
            if detail.label:
                c.setFont(FONT_BOLD, DETAIL_LABEL_SIZE)
                c.setFillColor(MUTED)
                c.drawString(inner_x, baseline + 0.3, detail.label)
            if detail.value:
                c.setFont(FONT_REGULAR, DETAIL_SIZE)
                c.setFillColor(BODY)
                c.drawString(value_x, baseline, detail.value)
    else:
        c.setFont(FONT_REGULAR, value_size)
        c.setFillColor(value_color)
        for index, line in enumerate(segment.lines):
            line_top = value_top - index * leading
            baseline = _line_baseline(line_top, FONT_REGULAR, value_size, leading)
            if line:
                c.drawString(inner_x, baseline, line)
    c.restoreState()


def _draw_block_background(
    c: canvas.Canvas, block: PageBlock, x: float, width: float
) -> None:
    top = block.header_top
    bottom = block.bottom
    height = top - bottom
    c.saveState()
    c.setFillColor(WHITE)
    c.roundRect(x, bottom, width, height, BLOCK_RADIUS, stroke=0, fill=1)
    clip = c.beginPath()
    clip.roundRect(x, bottom, width, height, BLOCK_RADIUS)
    c.clipPath(clip, stroke=0, fill=0)
    c.setFillColor(HEADER_BG)
    c.rect(x, top - block.header_h, width, block.header_h, stroke=0, fill=1)
    c.restoreState()

    c.saveState()
    c.setStrokeColor(LINE)
    c.setLineWidth(0.45)
    c.line(x, top - block.header_h, x + width, top - block.header_h)
    c.restoreState()


def _draw_block_border(
    c: canvas.Canvas, block: PageBlock, x: float, width: float
) -> None:
    c.saveState()
    c.setStrokeColor(BLACK)
    c.setLineWidth(BLOCK_BORDER)
    c.roundRect(
        x,
        block.bottom,
        width,
        block.header_top - block.bottom,
        BLOCK_RADIUS,
        stroke=1,
        fill=0,
    )
    c.restoreState()


def _draw_page(
    c: canvas.Canvas,
    *,
    page_plan: PagePlan,
    page_no: int,
    plan: DocumentPlan,
    generated_at: datetime,
    title: str,
) -> None:
    record_total = len(plan.layouts)
    _draw_brand_header(
        c,
        title,
        f"{record_total} {'REGISTRO' if record_total == 1 else 'REGISTROS'}",
    )

    for block in page_plan.blocks:
        x = _column_x(block.column)
        _draw_block_background(c, block, x, COLUMN_W)
        if block.is_continuation:
            _draw_continuation_header(
                c,
                block.layout,
                block.header_top,
                block.header_h,
                block.column,
                COLUMN_W,
            )
        else:
            _draw_record_header(
                c,
                block.layout,
                block.record_no,
                block.header_top,
                block.header_h,
                block.column,
                COLUMN_W,
            )
        for segment in block.segments:
            _draw_segment(c, segment, x, COLUMN_W)
        _draw_block_border(c, block, x, COLUMN_W)

    _draw_footer(c, page_no, plan.total_pages, generated_at)


# ---------------------------------------------------------------------------
# API pública de geração
# ---------------------------------------------------------------------------


def _normalize_output_path(output_path: str | os.PathLike[str]) -> Path:
    raw = str(output_path).strip()
    if not raw:
        raise ParseError("Informe um caminho de saída válido para o PDF.")

    path = Path(raw).expanduser()
    if path.exists() and path.is_dir():
        raise ParseError(f"O caminho de saída é uma pasta: {path}")
    if raw.endswith(("/", os.sep)) or path.name in {"", ".", ".."}:
        raise ParseError(f"O caminho de saída deve ser um arquivo .pdf: {raw}")

    if path.suffix == "":
        path = path.with_name(path.name + ".pdf")
    elif path.suffix.lower() != ".pdf":
        path = path.with_suffix(".pdf")
    return path


def generate_pdf(
    credentials: Iterable[Credential],
    output_path: str | os.PathLike[str],
    *,
    title: str = DEFAULT_TITLE,
    source_name: str = "",
    source_format: str = "",
    generated_at: datetime | None = None,
) -> int:
    """Gera o PDF e retorna o total de páginas.

    A gravação é atômica e o arquivo final recebe permissão restrita (0600 em
    sistemas Unix), pois contém senhas em texto puro.
    """

    credential_list = list(credentials)
    if not credential_list:
        raise ValueError("Não é possível gerar o PDF sem nenhuma credencial.")

    _register_fonts()

    clean_title = _clean_name(title) or DEFAULT_TITLE
    clean_title, _ = _sanitize_for_font(clean_title, FONT_BOLD)
    moment = generated_at or datetime.now()
    output = _normalize_output_path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)

    plan = _build_document_plan(credential_list)

    fd, temp_name = tempfile.mkstemp(
        prefix=".bwpdf-", suffix=".tmp", dir=str(output.parent)
    )
    os.close(fd)
    temp_path = Path(temp_name)

    try:
        c = canvas.Canvas(
            str(temp_path),
            pagesize=A4,
            pageCompression=1,
        )
        c.setTitle(clean_title)
        c.setAuthor("Bitwarden PDF Exporter")
        c.setSubject("Exportação organizada de credenciais")
        c.setCreator(f"Bitwarden PDF Exporter {__version__}")

        for page_index, page_plan in enumerate(plan.pages, start=1):
            _draw_page(
                c,
                page_plan=page_plan,
                page_no=page_index,
                plan=plan,
                generated_at=moment,
                title=clean_title,
            )
            c.showPage()

        if len(plan.pages) != plan.total_pages:
            raise RuntimeError(
                "Erro interno de paginação: o total de páginas não confere."
            )

        c.save()

        try:
            os.chmod(temp_path, 0o600)
        except OSError:
            pass
        os.replace(temp_path, output)
        try:
            os.chmod(output, 0o600)
        except OSError:
            pass
    except Exception:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    return plan.total_pages


# ---------------------------------------------------------------------------
# Interface de linha de comando
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bitwarden_pdf.py",
        description=(
            "Converte uma exportação JSON ou CSV do Bitwarden em um PDF "
            "compacto em duas colunas, com visual em preto e branco."
        ),
        epilog=(
            "Exemplos:\n"
            "  python bitwarden_pdf.py bitwarden_export.json\n"
            "  python bitwarden_pdf.py bitwarden_export.csv -o minhas-senhas.pdf\n"
            '  python bitwarden_pdf.py contas.json --titulo "Contas pessoais"\n\n'
            "Atenção: o PDF gerado contém senhas em texto puro. Guarde-o com segurança."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "entrada",
        help="Arquivo de exportação (.json ou .csv) do Bitwarden ou no formato simples.",
    )
    parser.add_argument(
        "-o",
        "--saida",
        default=DEFAULT_OUTPUT,
        help=f"Arquivo PDF de saída (padrão: {DEFAULT_OUTPUT}).",
    )
    parser.add_argument(
        "--titulo",
        default=DEFAULT_TITLE,
        help=f'Título exibido no cabeçalho das páginas (padrão: "{DEFAULT_TITLE}").',
    )
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="Não exibe a mensagem de sucesso (erros continuam sendo mostrados).",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        result = load_file(args.entrada)
        output = _normalize_output_path(args.saida)
        unsupported_characters = _count_unsupported_characters(result.credentials)
        pages = generate_pdf(
            result.credentials,
            output,
            title=args.titulo,
            source_name=Path(args.entrada).name,
            source_format=result.source_format,
        )
    except (ParseError, ValueError, RuntimeError, OSError) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nOperação cancelada.", file=sys.stderr)
        return 130

    if not args.quiet:
        count = len(result.credentials)
        print(f"PDF gerado: {output}")
        print(f"Registros: {count} | Páginas: {pages}")
        if result.skipped:
            print(
                f"Aviso: {result.skipped} item(ns) vazio(s) ou inválido(s) foram ignorados."
            )
        if unsupported_characters:
            print(
                f"Aviso: {unsupported_characters} caractere(s) sem suporte na fonte "
                "foram exibidos como [U+XXXX] no PDF."
            )
        print(
            "Atenção: o PDF contém senhas em texto puro e foi salvo com permissão "
            "restrita. Guarde-o em local seguro e apague o arquivo de exportação "
            "quando não precisar mais dele."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
