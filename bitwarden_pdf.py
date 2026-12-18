#!/usr/bin/env python3
"""Gera um PDF organizado a partir de uma exportação JSON ou CSV do Bitwarden.

O script aceita exportações nativas do Bitwarden (JSON ou CSV) e também
arquivos simples com os campos nome, e-mail/usuário, senha e observações.
Todo o processamento é local: nenhum dado é enviado para a internet.

Uso:
    python bitwarden_pdf.py exportacao.json
    python bitwarden_pdf.py exportacao.csv -o credenciais.pdf
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import os
import re
import sys
import tempfile
import unicodedata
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

__version__ = "1.0.0"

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

NAVY = HexColor("#0B1F3A")
NAVY_2 = HexColor("#14345E")
NAVY_RING = HexColor("#2B4F80")
WHITE = HexColor("#FFFFFF")
BLUE = HexColor("#1F5FD1")
BLUE_SOFT = HexColor("#EAF1FF")
INK = HexColor("#0F172A")
BODY = HexColor("#1E293B")
MUTED = HexColor("#64748B")
SUBTLE = HexColor("#94A3B8")
LINE = HexColor("#E2E8F0")
LINE_STRONG = HexColor("#CBD5E1")
CARD_BG = HexColor("#F8FAFC")
AMBER_BG = HexColor("#FFF8E7")
AMBER_LINE = HexColor("#F0D28A")
AMBER_TEXT = HexColor("#855700")
COVER_SUBTITLE = HexColor("#C7D7F5")
COVER_BADGE_BG = HexColor("#173763")
COVER_BADGE_LINE = HexColor("#2B4F80")
DOT = HexColor("#CBD5E1")

PAGE_W, PAGE_H = A4
MARGIN_X = 18 * mm
CONTENT_W = PAGE_W - 2 * MARGIN_X
CONTENT_TOP = PAGE_H - 30 * mm
CONTENT_BOTTOM = 23.5 * mm
CONTINUATION_HEADER_H = 43.0

CARD_PAD_X = 14.0
CARD_PAD_TOP = 13.0
CARD_PAD_BOTTOM = 13.0
CARD_LABEL_H = 10.0
CARD_LABEL_GAP = 6.0
CARD_RADIUS = 8.0
CARD_GAP = 11.0
VALUE_LEADING = 16.0
CARD_FIXED = CARD_PAD_TOP + CARD_LABEL_H + CARD_LABEL_GAP + CARD_PAD_BOTTOM

NAME_LABEL_H = 13.0
NAME_GAP = 17.0

LABEL_SIZE = 7.4
LABEL_LEADING = 9.0
LABEL_TRACKING = 0.9

VALUE_SIZE = 11.0
PASSWORD_SIZE = 10.5
NOTES_SIZE = 10.5

# Geometria da capa e do índice
HERO_H = 119 * mm
LOCK_CX = PAGE_W - 41 * mm
LOCK_CY = PAGE_H - 58 * mm
LOCK_CIRCLE_R = 31 * mm
TITLE_FIRST_BASELINE = PAGE_H - 43 * mm

STATS_TOP = PAGE_H - 110 * mm
STATS_H = 27 * mm
STATS_GAP = 4 * mm
STATS_BOTTOM = STATS_TOP - STATS_H

WARN_TOP = STATS_BOTTOM - 5 * mm
WARN_H = 15.5 * mm
WARN_BOTTOM = WARN_TOP - WARN_H

COVER_INDEX_TITLE_BASELINE = WARN_BOTTOM - 10.3 * mm
COVER_INDEX_RULE_Y = COVER_INDEX_TITLE_BASELINE - 3.3 * mm
COVER_INDEX_TOP = COVER_INDEX_RULE_Y - 3.0 * mm
INDEX_BOTTOM = 22 * mm
INDEX_CONT_TOP = PAGE_H - 52 * mm
INDEX_ROW_H = 27.0
COVER_INDEX_CAP = int((COVER_INDEX_TOP - INDEX_BOTTOM) // INDEX_ROW_H)
INDEX_PAGE_CAP = int((INDEX_CONT_TOP - INDEX_BOTTOM) // INDEX_ROW_H)

# ---------------------------------------------------------------------------
# Erros e modelos
# ---------------------------------------------------------------------------


class ParseError(ValueError):
    """Erro de leitura ou validação do arquivo de entrada."""


@dataclass(frozen=True)
class Credential:
    """Um registro de credencial que será impresso no PDF."""

    name: str
    email: str = ""
    password: str = ""
    notes: str = ""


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

NON_LOGIN_TYPES = {
    "2",
    "3",
    "4",
    "5",
    "note",
    "nota",
    "secure_note",
    "securenote",
    "card",
    "cartao",
    "identity",
    "identidade",
    "ssh_key",
}

USERNAME_KEYS = {"username", "user", "usuario", "email", "e_mail", "login_username"}
PASSWORD_KEYS = {"password", "senha", "pass", "passwd", "login_password"}


def _normalize_key(key: Any) -> str:
    """Normaliza um nome de campo: sem acentos, minúsculo e com '_'."""

    text = unicodedata.normalize("NFKD", str(key))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower().strip()
    text = re.sub(r"[\s\-./]+", "_", text)
    text = re.sub(r"_+", "_", text).strip("_")
    return text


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


def _parse_json_item(item: dict[str, Any]) -> Credential | None:
    """Extrai uma credencial de um objeto JSON (nativo ou genérico)."""

    normalized: list[tuple[str, Any]] = [
        (_normalize_key(key), value) for key, value in item.items()
    ]

    nested_login: dict[str, Any] | None = None
    for key, value in normalized:
        if key == "login" and isinstance(value, dict):
            nested_login = {_normalize_key(k): v for k, v in value.items()}
            break

    # Itens nativos do Bitwarden que não são logins (notas, cartões etc.).
    if nested_login is None:
        for key, value in normalized:
            if (
                key in {"type", "tipo"}
                and str(value).strip().lower() in NON_LOGIN_TYPES
            ):
                return None

    values: dict[str, str | None] = {
        "name": None,
        "email": None,
        "password": None,
        "notes": None,
    }
    recognized = False

    for key, value in normalized:
        field_name = ALIAS_TO_FIELD.get(key)
        if not field_name:
            continue
        if isinstance(value, dict) and key == "login":
            # O objeto "login" aninhado é tratado logo abaixo.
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

    if not recognized:
        return None

    name = _clean_name(values["name"] or "")
    email = _clean_email(values["email"] or "")
    password = _clean_password(values["password"] or "")
    notes = _clean_notes(values["notes"] or "")

    if not any((name, email, password, notes)):
        return None

    return Credential(name=name, email=email, password=password, notes=notes)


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
            "Nenhum item de login com dados foi encontrado no JSON. "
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

        if native_login_csv and type_index is not None:
            row_type = row[type_index].strip().lower() if type_index < len(row) else ""
            if row_type in NON_LOGIN_TYPES:
                skipped += 1
                continue

        credential = Credential(
            name=_clean_name(cell(row, "name")),
            email=_clean_email(cell(row, "email")),
            password=_clean_password(cell(row, "password")),
            notes=_clean_notes(cell(row, "notes")),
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
        fields = (
            (credential.name, (FONT_BOLD, FONT_REGULAR)),
            (credential.email, (FONT_REGULAR,)),
            (credential.password, (FONT_MONO,)),
            (credential.notes, (FONT_REGULAR,)),
        )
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

    text_object = c.beginText(x, y)
    text_object.setFont(font_name, font_size)
    text_object.setFillColor(color)
    if tracking:
        text_object.setCharSpace(tracking)
    text_object.textOut(text)
    c.drawText(text_object)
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


def _draw_label(
    c: canvas.Canvas,
    x: float,
    line_top: float,
    text: str,
    color: Any,
    *,
    font_name: str = FONT_BOLD,
    font_size: float = LABEL_SIZE,
    leading: float = LABEL_LEADING,
    tracking: float = LABEL_TRACKING,
) -> float:
    baseline = _line_baseline(line_top, font_name, font_size, leading)
    return _draw_tracked_text(
        c, x, baseline, text, font_name, font_size, color, tracking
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
# Planejamento do layout (uma página por registro; continuação para textos longos)
# ---------------------------------------------------------------------------


@dataclass
class RecordLayout:
    credential: Credential
    display_name: str
    name_lines: list[str]
    name_size: float
    name_leading: float
    email_lines: list[str]
    email_empty: bool
    password_lines: list[str]
    password_empty: bool
    notes_lines: list[str]
    notes_empty: bool


@dataclass
class Segment:
    kind: str
    lines: list[str]
    top: float
    height: float
    continued: bool
    empty: bool


@dataclass
class RecordPage:
    is_continuation_page: bool
    segments: list[Segment] = field(default_factory=list)


@dataclass
class RecordPlan:
    layout: RecordLayout
    pages: list[RecordPage]


@dataclass
class DocumentPlan:
    layouts: list[RecordLayout]
    record_plans: list[RecordPlan]
    record_start_pages: list[int]
    cover_pages: int
    total_pages: int


EMAIL_LABEL = "E-MAIL / USUÁRIO"
PASSWORD_LABEL = "SENHA"
NOTES_LABEL = "OBSERVAÇÕES"
EMAIL_PLACEHOLDER = "E-mail ou usuário não informado."
PASSWORD_PLACEHOLDER = "Senha não informada."
NOTES_PLACEHOLDER = "Nenhuma observação registrada."


def _prepare_record(credential: Credential) -> RecordLayout:
    _register_fonts()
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

    # Título: reduz o corpo se necessário para caber em até 3 linhas.
    chosen_size = 23.0
    name_lines: list[str] = []
    for size in (23.0, 20.0, 17.5, 15.5, 14.0, 12.5):
        lines = wrap_text(name, FONT_BOLD, size, CONTENT_W)
        chosen_size = size
        name_lines = lines
        if len(lines) <= 3:
            break
    if len(name_lines) > 5:
        name_lines = name_lines[:5]
        name_lines[-1] = truncate_text(
            name_lines[-1] + "…", FONT_BOLD, chosen_size, CONTENT_W
        )
    name_leading = chosen_size * 1.28

    email_max_w = CONTENT_W - 2 * CARD_PAD_X
    password_max_w = CONTENT_W - 2 * CARD_PAD_X
    notes_max_w = CONTENT_W - 2 * CARD_PAD_X - 4.0

    email_empty = not email
    email_lines = wrap_text(
        email or EMAIL_PLACEHOLDER, FONT_REGULAR, VALUE_SIZE, email_max_w
    )

    password_empty = not password
    if password_empty:
        password_lines = wrap_text(
            PASSWORD_PLACEHOLDER, FONT_REGULAR, VALUE_SIZE, password_max_w
        )
    else:
        password_lines = wrap_password(password, password_max_w)

    notes_empty = not notes
    notes_lines = wrap_text(
        notes or NOTES_PLACEHOLDER, FONT_REGULAR, NOTES_SIZE, notes_max_w
    )

    return RecordLayout(
        credential=Credential(name=name, email=email, password=password, notes=notes),
        display_name=name,
        name_lines=name_lines or ["Sem nome"],
        name_size=chosen_size,
        name_leading=name_leading,
        email_lines=email_lines or [EMAIL_PLACEHOLDER],
        email_empty=email_empty,
        password_lines=password_lines or [PASSWORD_PLACEHOLDER],
        password_empty=password_empty,
        notes_lines=notes_lines or [NOTES_PLACEHOLDER],
        notes_empty=notes_empty,
    )


def _paginate_record(layout: RecordLayout) -> RecordPlan:
    pages: list[RecordPage] = [RecordPage(is_continuation_page=False)]
    current = pages[0]

    cursor = CONTENT_TOP - (
        NAME_LABEL_H + len(layout.name_lines) * layout.name_leading + NAME_GAP
    )

    blocks: list[tuple[str, list[str], bool]] = [
        ("email", layout.email_lines, layout.email_empty),
        ("password", layout.password_lines, layout.password_empty),
        ("notes", layout.notes_lines, layout.notes_empty),
    ]

    for kind, lines, empty in blocks:
        if not lines:
            lines = [""]
        index = 0
        continued = False
        while index < len(lines):
            available = cursor - CONTENT_BOTTOM
            fit = int((available - CARD_FIXED) // VALUE_LEADING)
            if fit < 1:
                current = RecordPage(is_continuation_page=True)
                pages.append(current)
                cursor = CONTENT_TOP - CONTINUATION_HEADER_H
                continue

            take = min(fit, len(lines) - index)
            chunk = lines[index : index + take]
            is_last_chunk = index + take >= len(lines)

            if kind == "notes":
                # A caixa de observações ocupa o restante da página; se o texto
                # continuar, a próxima página retoma de onde parou.
                height = available
            else:
                height = CARD_FIXED + take * VALUE_LEADING

            current.segments.append(
                Segment(
                    kind=kind,
                    lines=chunk,
                    top=cursor,
                    height=height,
                    continued=continued,
                    empty=empty,
                )
            )
            cursor = cursor - height - CARD_GAP
            index += take
            continued = True

            if not is_last_chunk:
                current = RecordPage(is_continuation_page=True)
                pages.append(current)
                cursor = CONTENT_TOP - CONTINUATION_HEADER_H

    return RecordPlan(layout=layout, pages=pages)


def _cover_page_count(record_count: int) -> int:
    if record_count <= COVER_INDEX_CAP:
        return 1
    remaining = record_count - COVER_INDEX_CAP
    return 1 + math.ceil(remaining / INDEX_PAGE_CAP)


def _build_document_plan(credentials: Sequence[Credential]) -> DocumentPlan:
    layouts = [_prepare_record(credential) for credential in credentials]
    record_plans = [_paginate_record(layout) for layout in layouts]
    cover_pages = _cover_page_count(len(layouts))

    record_start_pages: list[int] = []
    next_page = cover_pages + 1
    for plan in record_plans:
        record_start_pages.append(next_page)
        next_page += len(plan.pages)

    return DocumentPlan(
        layouts=layouts,
        record_plans=record_plans,
        record_start_pages=record_start_pages,
        cover_pages=cover_pages,
        total_pages=next_page - 1,
    )


# ---------------------------------------------------------------------------
# Desenho do PDF
# ---------------------------------------------------------------------------


def _draw_footer(
    c: canvas.Canvas,
    page_no: int,
    total_pages: int,
    generated_at: datetime,
) -> None:
    line_y = 17 * mm
    baseline = 11.1 * mm

    c.saveState()
    c.setStrokeColor(LINE)
    c.setLineWidth(0.6)
    c.line(MARGIN_X, line_y, PAGE_W - MARGIN_X, line_y)

    c.setFont(FONT_REGULAR, 7.0)
    c.setFillColor(MUTED)
    left_text = (
        f"Documento privado • gerado em {_format_date(generated_at)} "
        f"às {_format_time(generated_at)}"
    )
    c.drawString(MARGIN_X, baseline, left_text)

    right_text = f"Página {page_no} de {total_pages}"
    c.setFont(FONT_BOLD, 7.0)
    c.setFillColor(MUTED)
    c.drawRightString(PAGE_W - MARGIN_X, baseline, right_text)
    c.restoreState()


def _draw_brand_header(c: canvas.Canvas, title: str, right_text: str) -> None:
    center_y = PAGE_H - 16.0 * mm
    baseline = center_y - 2.5

    _draw_lock(
        c,
        MARGIN_X + 4.2,
        center_y,
        8.4,
        body_color=BLUE,
        shackle_color=BLUE,
        keyhole_color=WHITE,
    )

    brand = truncate_text(title.upper(), FONT_BOLD, 7.1, CONTENT_W * 0.58)
    _draw_tracked_text(
        c, MARGIN_X + 13.5, baseline, brand, FONT_BOLD, 7.1, NAVY, tracking=0.8
    )
    _draw_right_tracked_text(
        c,
        PAGE_W - MARGIN_X,
        baseline,
        right_text,
        FONT_BOLD,
        7.1,
        MUTED,
        tracking=0.5,
    )

    c.saveState()
    c.setStrokeColor(LINE)
    c.setLineWidth(0.6)
    c.line(MARGIN_X, PAGE_H - 22 * mm, PAGE_W - MARGIN_X, PAGE_H - 22 * mm)
    c.restoreState()


def _cover_title(title: str) -> tuple[list[str], float, float]:
    title = _clean_name(title) or DEFAULT_TITLE
    title, _ = _sanitize_for_font(title, FONT_BOLD)
    if title == DEFAULT_TITLE:
        return ["Cofre de", "Credenciais"], 31.0, 39.0

    max_width = CONTENT_W - 58 * mm
    chosen_size = 26.0
    chosen_lines = [title]
    for size in (28.0, 25.0, 22.0, 19.0, 17.0, 15.0):
        lines = wrap_text(title, FONT_BOLD, size, max_width)
        chosen_size = size
        chosen_lines = lines
        if len(lines) <= 2 or (len(lines) <= 3 and size <= 22.0):
            break
    if len(chosen_lines) > 3:
        chosen_lines = chosen_lines[:3]
        chosen_lines[-1] = truncate_text(
            chosen_lines[-1] + "…", FONT_BOLD, chosen_size, max_width
        )
    return chosen_lines, chosen_size, chosen_size * 1.25


def _draw_index_rows(
    c: canvas.Canvas,
    rows: Sequence[tuple[int, str, int]],
    top: float,
) -> None:
    if not rows:
        return

    for row_offset, (record_no, name, page_no) in enumerate(rows):
        row_top = top - row_offset * INDEX_ROW_H
        center_y = row_top - INDEX_ROW_H / 2.0
        baseline = center_y - 3.5

        # Número do registro
        c.saveState()
        c.setFont(FONT_MONO, 8.0)
        c.setFillColor(BLUE)
        c.drawString(MARGIN_X, baseline + 0.5, f"{record_no:02d}")

        # Nome do registro
        name_x = MARGIN_X + 25.0
        page_text = str(page_no)
        page_text_w = _text_width(page_text, FONT_BOLD, 9.5)
        page_right = PAGE_W - MARGIN_X
        leader_end = page_right - page_text_w - 9.0
        max_name_w = max(leader_end - 10.0 - name_x, 40.0)
        shown_name = truncate_text(name, FONT_REGULAR, 10.0, max_name_w)
        name_w = _text_width(shown_name, FONT_REGULAR, 10.0)

        c.setFont(FONT_REGULAR, 10.0)
        c.setFillColor(INK)
        c.drawString(name_x, baseline, shown_name)

        # Linha pontilhada até o número da página
        leader_start = name_x + name_w + 7.0
        if leader_end - leader_start > 8.0:
            c.setStrokeColor(DOT)
            c.setLineWidth(0.9)
            c.setLineCap(1)
            c.setDash([0.6, 3.2], 0)
            c.line(leader_start, baseline + 2.8, leader_end, baseline + 2.8)
            c.setDash([], 0)

        # Número da página
        c.setFont(FONT_BOLD, 9.5)
        c.setFillColor(NAVY)
        c.drawRightString(page_right, baseline, page_text)
        c.restoreState()


def _draw_index_heading(
    c: canvas.Canvas,
    baseline: float,
    rule_y: float,
    right_text: str,
) -> None:
    c.saveState()
    c.setFont(FONT_BOLD, 15.0)
    c.setFillColor(NAVY)
    c.drawString(MARGIN_X, baseline, "Índice")
    c.setFont(FONT_REGULAR, 8.3)
    c.setFillColor(MUTED)
    c.drawRightString(PAGE_W - MARGIN_X, baseline + 0.5, right_text)
    c.setStrokeColor(LINE)
    c.setLineWidth(0.7)
    c.line(MARGIN_X, rule_y, PAGE_W - MARGIN_X, rule_y)
    c.restoreState()


def _draw_stat_card(
    c: canvas.Canvas,
    x: float,
    top: float,
    width: float,
    label: str,
    value: str,
    *,
    value_size: float = 17.0,
    subtitle: str | None = None,
) -> None:
    c.saveState()
    c.setFillColor(WHITE)
    c.setStrokeColor(LINE)
    c.setLineWidth(0.8)
    c.roundRect(x, top - STATS_H, width, STATS_H, 9.0, stroke=1, fill=1)

    _draw_label(
        c,
        x + 13.0,
        top - 7.5 * mm,
        label,
        MUTED,
        font_size=6.6,
        leading=8.0,
        tracking=0.9,
    )

    value_baseline = top - 18.0 * mm
    c.setFont(FONT_BOLD, value_size)
    c.setFillColor(NAVY)
    c.drawString(x + 13.0, value_baseline, value)

    if subtitle:
        c.setFont(FONT_REGULAR, 7.6)
        c.setFillColor(MUTED)
        c.drawString(x + 13.0, top - 23.2 * mm, subtitle)
    c.restoreState()


def _draw_cover_page(
    c: canvas.Canvas,
    *,
    plan: DocumentPlan,
    page_no: int,
    index_page_index: int,
    generated_at: datetime,
    title: str,
    source_name: str,
    source_format: str,
) -> None:
    total_records = len(plan.layouts)

    if index_page_index == 0:
        # ----- Painel principal (hero) -----
        c.saveState()
        clip = c.beginPath()
        clip.rect(0, PAGE_H - HERO_H, PAGE_W, HERO_H)
        c.clipPath(clip, stroke=0, fill=0)

        c.setFillColor(NAVY)
        c.rect(0, PAGE_H - HERO_H, PAGE_W, HERO_H, stroke=0, fill=1)

        # Círculos decorativos
        c.setFillColor(NAVY_2)
        c.circle(LOCK_CX, LOCK_CY, LOCK_CIRCLE_R, stroke=0, fill=1)
        c.setStrokeColor(NAVY_RING)
        c.setLineWidth(1.0)
        c.circle(LOCK_CX, LOCK_CY, LOCK_CIRCLE_R + 7.5 * mm, stroke=1, fill=0)
        c.setFillColor(NAVY_RING)
        c.circle(LOCK_CX + 37 * mm, LOCK_CY - 39 * mm, 2.0, stroke=0, fill=1)
        c.circle(LOCK_CX - 39 * mm, LOCK_CY + 34 * mm, 1.5, stroke=0, fill=1)

        # Cadeado em destaque
        _draw_lock(
            c,
            LOCK_CX,
            LOCK_CY - 1.0,
            35 * mm,
            body_color=WHITE,
            shackle_color=WHITE,
            keyhole_color=NAVY,
        )
        c.restoreState()

        # Selo "DOCUMENTO PRIVADO"
        badge_text = "DOCUMENTO PRIVADO"
        badge_tracking = 1.0
        badge_font_size = 6.9
        badge_text_w = _text_width(badge_text, FONT_BOLD, badge_font_size) + (
            badge_tracking * (len(badge_text) - 1)
        )
        badge_x = MARGIN_X
        badge_h = 7.0 * mm
        badge_top = PAGE_H - 17 * mm
        badge_w = 14.0 + 9.0 + 8.0 + badge_text_w + 13.0
        c.saveState()
        c.setFillColor(COVER_BADGE_BG)
        c.setStrokeColor(COVER_BADGE_LINE)
        c.setLineWidth(0.7)
        c.roundRect(
            badge_x,
            badge_top - badge_h,
            badge_w,
            badge_h,
            10.0,
            stroke=1,
            fill=1,
        )
        _draw_lock(
            c,
            badge_x + 14.0 + 4.0,
            badge_top - badge_h / 2.0,
            6.8,
            body_color=WHITE,
            shackle_color=WHITE,
            keyhole_color=COVER_BADGE_BG,
            draw_keyhole=False,
        )
        _draw_tracked_text(
            c,
            badge_x + 14.0 + 9.0 + 8.0,
            badge_top - badge_h / 2.0 - 2.4,
            badge_text,
            FONT_BOLD,
            badge_font_size,
            WHITE,
            tracking=badge_tracking,
        )
        c.restoreState()

        # Título e subtítulo
        title_lines, title_size, title_leading = _cover_title(title)
        baseline = TITLE_FIRST_BASELINE
        c.saveState()
        c.setFont(FONT_BOLD, title_size)
        c.setFillColor(WHITE)
        for line in title_lines:
            c.drawString(MARGIN_X, baseline, line)
            baseline -= title_leading

        subtitle = "Credenciais organizadas para consulta, impressão e arquivo."
        c.setFont(FONT_REGULAR, 10.2)
        c.setFillColor(COVER_SUBTITLE)
        subtitle_baseline = max(
            TITLE_FIRST_BASELINE - (len(title_lines) - 1) * title_leading - 23.0,
            643.0,
        )
        c.drawString(
            MARGIN_X,
            subtitle_baseline,
            truncate_text(subtitle, FONT_REGULAR, 10.2, CONTENT_W - 58 * mm),
        )
        c.restoreState()

        # ----- Cards de resumo -----
        card_w = (CONTENT_W - 2 * STATS_GAP) / 3.0
        stats_y = STATS_TOP
        _draw_stat_card(
            c,
            MARGIN_X,
            stats_y,
            card_w,
            "REGISTROS",
            f"{total_records}",
            value_size=19.0,
            subtitle="itens no documento"
            if total_records != 1
            else "item no documento",
        )
        _draw_stat_card(
            c,
            MARGIN_X + card_w + STATS_GAP,
            stats_y,
            card_w,
            "GERADO EM",
            _format_date(generated_at),
            value_size=14.5,
            subtitle=f"às {_format_time(generated_at)}",
        )
        source_text = source_name or "arquivo local"
        source_available_w = card_w - 26.0
        source_size = 10.0
        while (
            source_size > 7.8
            and _text_width(source_text, FONT_BOLD, source_size) > source_available_w
        ):
            source_size -= 0.5
        shown_source = truncate_text(
            source_text, FONT_BOLD, source_size, source_available_w
        )
        _draw_stat_card(
            c,
            MARGIN_X + 2 * (card_w + STATS_GAP),
            stats_y,
            card_w,
            "ARQUIVO DE ORIGEM",
            shown_source,
            value_size=source_size,
            subtitle=f"Formato {source_format or '—'}",
        )

        # ----- Aviso de segurança -----
        c.saveState()
        c.setFillColor(AMBER_BG)
        c.setStrokeColor(AMBER_LINE)
        c.setLineWidth(0.8)
        c.roundRect(
            MARGIN_X,
            WARN_BOTTOM,
            CONTENT_W,
            WARN_H,
            8.0,
            stroke=1,
            fill=1,
        )
        _draw_lock(
            c,
            MARGIN_X + 15.0,
            WARN_BOTTOM + WARN_H / 2.0,
            9.0,
            body_color=AMBER_TEXT,
            shackle_color=AMBER_TEXT,
            keyhole_color=AMBER_BG,
        )
        c.setFont(FONT_BOLD, 8.2)
        c.setFillColor(AMBER_TEXT)
        warning_title = "Este PDF contém senhas em texto puro."
        c.drawString(MARGIN_X + 27.0, WARN_BOTTOM + WARN_H / 2.0 + 1.5, warning_title)
        c.setFont(FONT_REGULAR, 8.2)
        c.setFillColor(AMBER_TEXT)
        warning_text = "Guarde-o em local seguro e não compartilhe."
        c.drawString(MARGIN_X + 27.0, WARN_BOTTOM + WARN_H / 2.0 - 10.0, warning_text)
        c.restoreState()

        # ----- Índice (parte inicial, na capa) -----
        _draw_index_heading(
            c,
            COVER_INDEX_TITLE_BASELINE,
            COVER_INDEX_RULE_Y,
            f"{total_records} {'registro' if total_records == 1 else 'registros'}",
        )
        cover_rows = [
            (i + 1, plan.layouts[i].display_name, plan.record_start_pages[i])
            for i in range(min(total_records, COVER_INDEX_CAP))
        ]
        _draw_index_rows(c, cover_rows, COVER_INDEX_TOP)
    else:
        # ----- Páginas extras de índice -----
        _draw_brand_header(c, title, "ÍNDICE")
        start = COVER_INDEX_CAP + (index_page_index - 1) * INDEX_PAGE_CAP
        end = min(start + INDEX_PAGE_CAP, total_records)
        _draw_index_heading(
            c,
            PAGE_H - 39 * mm,
            PAGE_H - 44.5 * mm,
            f"Registros {start + 1}–{end} de {total_records}",
        )
        rows = [
            (i + 1, plan.layouts[i].display_name, plan.record_start_pages[i])
            for i in range(start, end)
        ]
        _draw_index_rows(c, rows, INDEX_CONT_TOP)

    _draw_footer(c, page_no, plan.total_pages, generated_at)


def _draw_name_block(c: canvas.Canvas, layout: RecordLayout) -> None:
    x = MARGIN_X
    top = CONTENT_TOP

    _draw_label(c, x, top, "NOME", BLUE)

    line_top = top - NAME_LABEL_H
    c.saveState()
    c.setFillColor(INK)
    c.setFont(FONT_BOLD, layout.name_size)
    for line in layout.name_lines:
        baseline = _line_baseline(
            line_top, FONT_BOLD, layout.name_size, layout.name_leading
        )
        c.drawString(x, baseline, line)
        line_top -= layout.name_leading

    accent_y = line_top - 6.2
    c.setStrokeColor(BLUE)
    c.setLineWidth(2.2)
    c.setLineCap(1)
    c.line(x + 1.1, accent_y, x + 35.0, accent_y)
    c.restoreState()


def _draw_continuation_header(c: canvas.Canvas, layout: RecordLayout) -> None:
    x = MARGIN_X
    top = CONTENT_TOP

    c.saveState()
    c.setFillColor(BLUE)
    c.roundRect(x, top - 25.0, 2.6, 25.0, 1.3, stroke=0, fill=1)
    c.restoreState()

    _draw_label(c, x + 9.5, top, "CONTINUAÇÃO", BLUE)

    name = truncate_text(layout.display_name, FONT_BOLD, 12.5, CONTENT_W - 12.0)
    baseline = _line_baseline(top - 13.5, FONT_BOLD, 12.5, 17.0)
    c.saveState()
    c.setFont(FONT_BOLD, 12.5)
    c.setFillColor(INK)
    c.drawString(x + 9.5, baseline, name)
    c.setStrokeColor(LINE)
    c.setLineWidth(0.6)
    c.line(x, top - 33.0, x + CONTENT_W, top - 33.0)
    c.restoreState()


def _draw_segment(c: canvas.Canvas, segment: Segment) -> None:
    x = MARGIN_X
    top = segment.top
    height = segment.height
    bottom = top - height
    kind = segment.kind

    if kind == "email":
        fill_color, stroke_color = CARD_BG, LINE
        label_color, value_color = MUTED, INK
        value_font, value_size = FONT_REGULAR, VALUE_SIZE
        label_text = EMAIL_LABEL
        label_x = x + CARD_PAD_X
        value_x = x + CARD_PAD_X
    elif kind == "password":
        fill_color, stroke_color = AMBER_BG, AMBER_LINE
        label_color, value_color = AMBER_TEXT, INK
        value_font = FONT_REGULAR if segment.empty else FONT_MONO
        value_size = VALUE_SIZE if segment.empty else PASSWORD_SIZE
        label_text = PASSWORD_LABEL
        label_x = x + CARD_PAD_X + 11.5
        value_x = x + CARD_PAD_X
    else:
        fill_color, stroke_color = WHITE, LINE_STRONG
        label_color, value_color = BLUE, BODY
        value_font, value_size = FONT_REGULAR, NOTES_SIZE
        label_text = NOTES_LABEL
        label_x = x + CARD_PAD_X + 4.0
        value_x = x + CARD_PAD_X + 4.0

    if segment.continued:
        label_text = f"{label_text} (CONTINUAÇÃO)"

    # Preenchimento, faixa lateral das observações e borda
    c.saveState()
    c.setFillColor(fill_color)
    c.roundRect(x, bottom, CONTENT_W, height, CARD_RADIUS, stroke=0, fill=1)

    if kind == "notes":
        c.saveState()
        clip = c.beginPath()
        clip.roundRect(x, bottom, CONTENT_W, height, CARD_RADIUS)
        c.clipPath(clip, stroke=0, fill=0)
        c.setFillColor(BLUE)
        c.rect(x, bottom, 3.8, height, stroke=0, fill=1)
        c.restoreState()

    c.setStrokeColor(stroke_color)
    c.setLineWidth(0.85 if kind == "notes" else 0.75)
    c.roundRect(x, bottom, CONTENT_W, height, CARD_RADIUS, stroke=1, fill=0)
    c.restoreState()

    label_top = top - CARD_PAD_TOP
    label_baseline = _line_baseline(label_top, FONT_BOLD, LABEL_SIZE, CARD_LABEL_H)

    # Ícone de cadeado no rótulo da senha
    if kind == "password":
        _draw_lock(
            c,
            x + CARD_PAD_X + 3.3,
            label_top - CARD_LABEL_H / 2.0 - 0.2,
            6.8,
            body_color=AMBER_TEXT,
            shackle_color=AMBER_TEXT,
            keyhole_color=AMBER_BG,
            draw_keyhole=False,
        )

    _draw_tracked_text(
        c,
        label_x,
        label_baseline,
        label_text,
        FONT_BOLD,
        LABEL_SIZE,
        label_color,
        tracking=LABEL_TRACKING,
    )

    value_top = label_top - CARD_LABEL_H - CARD_LABEL_GAP
    c.saveState()
    c.setFont(value_font, value_size)
    c.setFillColor(MUTED if segment.empty else value_color)
    for line_index, line in enumerate(segment.lines):
        line_top = value_top - line_index * VALUE_LEADING
        baseline = _line_baseline(line_top, value_font, value_size, VALUE_LEADING)
        if line:
            c.drawString(value_x, baseline, line)
    c.restoreState()


def _draw_record_page(
    c: canvas.Canvas,
    *,
    page_plan: RecordPage,
    record_plan: RecordPlan,
    record_no: int,
    record_total: int,
    page_no: int,
    plan: DocumentPlan,
    generated_at: datetime,
    title: str,
) -> None:
    _draw_brand_header(
        c,
        title,
        f"REGISTRO {record_no:02d} / {record_total:02d}",
    )

    if page_plan.is_continuation_page:
        _draw_continuation_header(c, record_plan.layout)
    else:
        _draw_name_block(c, record_plan.layout)

    for segment in page_plan.segments:
        _draw_segment(c, segment)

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
    source_name, _ = _sanitize_for_font(_clean_name(source_name), FONT_BOLD)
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

        page_no = 1
        for index_page_index in range(plan.cover_pages):
            _draw_cover_page(
                c,
                plan=plan,
                page_no=page_no,
                index_page_index=index_page_index,
                generated_at=moment,
                title=clean_title,
                source_name=source_name,
                source_format=source_format.upper() if source_format else "",
            )
            c.showPage()
            page_no += 1

        for record_index, record_plan in enumerate(plan.record_plans):
            for page_plan in record_plan.pages:
                _draw_record_page(
                    c,
                    page_plan=page_plan,
                    record_plan=record_plan,
                    record_no=record_index + 1,
                    record_total=len(plan.record_plans),
                    page_no=page_no,
                    plan=plan,
                    generated_at=moment,
                    title=clean_title,
                )
                c.showPage()
                page_no += 1

        if page_no - 1 != plan.total_pages:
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
            "organizado, com capa, índice e uma página por credencial."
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
        help=f'Título exibido na capa e no cabeçalho (padrão: "{DEFAULT_TITLE}").',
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
                f"Aviso: {result.skipped} item(ns) sem dados de login foram ignorados."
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
