"""Testes de geração do PDF e da interface de linha de comando."""

from __future__ import annotations

import json
import os
import re
import stat
from datetime import datetime
from pathlib import Path

import pytest
from pypdf import PdfReader

import bitwarden_pdf as bw

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
FIXED_DATE = datetime(2026, 12, 18, 14, 30)


def _pdf_text(path: Path) -> list[str]:
    reader = PdfReader(str(path))
    return [page.extract_text() or "" for page in reader.pages]


def _compact(text: str) -> str:
    """Remove espaços/quebras para comparar conteúdos que podem quebrar linha."""

    return "".join(text.split())


@pytest.fixture
def sample_credentials() -> list[bw.Credential]:
    return [
        bw.Credential(
            name="E-mail pessoal (exemplo)",
            email="voce@exemplo.com",
            password="Exemplo#Email2026",
            notes="Conta usada em cadastros.\nRecuperação: telefone antigo.",
        ),
        bw.Credential(
            name="GitHub (exemplo)",
            email="usuario-exemplo",
            password="Exemplo!GitHub2026",
            notes="Chave SSH cadastrada no notebook.",
        ),
    ]


def test_generate_pdf_is_compact_and_has_no_cover_or_index(
    tmp_path: Path, sample_credentials: list[bw.Credential]
) -> None:
    output = tmp_path / "saida.pdf"
    pages = bw.generate_pdf(
        sample_credentials,
        output,
        source_name="exemplo.json",
        source_format="JSON",
        generated_at=FIXED_DATE,
    )

    assert pages == 1
    assert output.exists()
    documents = _pdf_text(output)
    assert len(documents) == 1
    text = documents[0]

    # Sem capa e sem índice: o PDF começa direto nos registros.
    assert "Índice" not in text
    assert "DOCUMENTO PRIVADO" not in text
    assert "Este PDF contém senhas em texto puro." not in text
    assert "COFRE DE CREDENCIAIS" in text
    assert "2 REGISTROS" in text

    # Os dois registros cabem na mesma página, com os campos separados.
    assert "01" in text
    assert "02" in text
    assert "E-mail pessoal (exemplo)" in text
    assert "voce@exemplo.com" in text
    assert "Exemplo#Email2026" in text
    assert "Conta usada em cadastros." in text
    assert "Recuperação: telefone antigo." in text
    assert "GitHub (exemplo)" in text
    assert "usuario-exemplo" in text
    assert "Exemplo!GitHub2026" in text
    assert "Chave SSH cadastrada no notebook." in text
    assert text.index("E-mail pessoal (exemplo)") < text.index("GitHub (exemplo)")
    assert "Página 1 de 1" in text

    plan = bw._build_document_plan(sample_credentials)
    assert plan.total_pages == 1
    assert len(plan.pages[0].blocks) == 2
    assert {block.column for block in plan.pages[0].blocks} == {0, 1}

    # Metadados não incluem dados sensíveis além do título/subject genérico.
    reader = PdfReader(str(output))
    assert reader.metadata.title == "Cofre de Credenciais"
    assert "Exemplo#Email2026" not in str(reader.metadata)


def test_many_compact_records_share_pages_in_two_columns(tmp_path: Path) -> None:
    credentials = [
        bw.Credential(
            name=f"Conta de teste {i:02d}",
            email=f"usuario{i:02d}@exemplo.com",
            password=f"SenhaExemplo#{i:02d}",
            notes=f"Observação do registro {i:02d}." if i % 3 == 0 else "",
        )
        for i in range(1, 41)
    ]

    plan = bw._build_document_plan(credentials)
    assert 1 < plan.total_pages < len(credentials) // 4
    assert len(plan.pages[0].blocks) >= 12
    assert {block.column for block in plan.pages[0].blocks} == {0, 1}

    output = tmp_path / "muitos-registros.pdf"
    pages = bw.generate_pdf(
        credentials,
        output,
        source_name="grande.json",
        source_format="JSON",
        generated_at=FIXED_DATE,
    )
    documents = _pdf_text(output)

    assert pages == plan.total_pages == len(documents)
    assert "Índice" not in documents[0]
    assert "Conta de teste 01" in documents[0]
    assert "Conta de teste 10" in documents[0]

    combined = _compact("\n".join(documents))
    positions = [combined.find(f"Contadeteste{i:02d}") for i in range(1, 41)]
    assert all(position >= 0 for position in positions)
    assert positions == sorted(positions)

    for page_no, page_text in enumerate(documents, start=1):
        assert f"Página {page_no} de {pages}" in page_text


def test_twelve_compact_logins_fit_on_one_page_in_two_columns(tmp_path: Path) -> None:
    credentials = [
        bw.Credential(
            name=f"Conta {i:02d}",
            email=f"u{i:02d}@exemplo.com",
            password=f"Senha#{i:02d}",
            notes="",
        )
        for i in range(1, 13)
    ]

    plan = bw._build_document_plan(credentials)
    assert plan.total_pages == 1
    blocks = plan.pages[0].blocks
    assert {block.column for block in blocks} == {0, 1}
    assert sum(block.column == 0 for block in blocks) >= 4
    assert sum(block.column == 1 for block in blocks) >= 4

    output = tmp_path / "doze.pdf"
    assert bw.generate_pdf(credentials, output, generated_at=FIXED_DATE) == 1
    text = _pdf_text(output)[0]
    assert "12 REGISTROS" in text
    assert "Conta 12" in text


def test_pdf_uses_only_grayscale_colors(
    tmp_path: Path, sample_credentials: list[bw.Credential]
) -> None:
    output = tmp_path / "preto-e-branco.pdf"
    bw.generate_pdf(sample_credentials, output, generated_at=FIXED_DATE)
    reader = PdfReader(str(output))
    pattern = re.compile(r"([0-9.]+)\s+([0-9.]+)\s+([0-9.]+)\s+(?:rg|RG)")
    found = 0
    for page in reader.pages:
        data = page.get_contents().get_data().decode("latin-1")
        for match in re.finditer(pattern, data):
            red, green, blue = (float(match.group(i)) for i in (1, 2, 3))
            assert red == green == blue
            found += 1
    assert found > 0


def test_notes_box_height_tracks_content_instead_of_filling_page(
    tmp_path: Path,
) -> None:
    short = bw.Credential(
        name="Conta curta", email="a@exemplo.com", password="senha", notes=""
    )
    long = bw.Credential(
        name="Conta longa",
        email="b@exemplo.com",
        password="senha",
        notes="Linha 1\nLinha 2\nLinha 3",
    )
    short_layout = bw._prepare_record(short)
    long_layout = bw._prepare_record(long)

    short_segments = bw._pending_segments(short_layout)
    long_segments = bw._pending_segments(long_layout)
    short_notes = next(seg for seg in short_segments if seg.kind == "notes")
    long_notes = next(seg for seg in long_segments if seg.kind == "notes")

    short_h = bw._segment_height("notes", len(short_notes.lines))
    long_h = bw._segment_height("notes", len(long_notes.lines))
    assert short_h == pytest.approx(bw.CARD_FIXED + bw.VALUE_LEADING)
    assert long_h == pytest.approx(bw.CARD_FIXED + 3 * bw.VALUE_LEADING)
    assert short_h < long_h < 150

    output = tmp_path / "altura.pdf"
    assert bw.generate_pdf([short, long], output, generated_at=FIXED_DATE) == 1


def test_output_file_has_restricted_permissions(
    tmp_path: Path, sample_credentials: list[bw.Credential]
) -> None:
    output = tmp_path / "restrito.pdf"
    bw.generate_pdf(sample_credentials, output)

    if os.name != "nt":
        mode = stat.S_IMODE(output.stat().st_mode)
        assert mode == 0o600


def test_generate_pdf_overwrites_existing_file(
    tmp_path: Path, sample_credentials: list[bw.Credential]
) -> None:
    output = tmp_path / "existente.pdf"
    output.write_text("conteúdo antigo", encoding="utf-8")

    pages = bw.generate_pdf(sample_credentials, output)

    assert pages == 1
    assert output.read_bytes().startswith(b"%PDF-")
    if os.name != "nt":
        assert stat.S_IMODE(output.stat().st_mode) == 0o600


def test_long_notes_flow_to_continuation_columns_and_pages_without_loss(
    tmp_path: Path,
) -> None:
    line_count = 120
    notes = "\n".join(
        f"Linha {i:03d} de observação longa para testar a continuação do texto "
        f"na página seguinte, sem perder nenhuma informação."
        for i in range(1, line_count + 1)
    )
    credential = bw.Credential(
        name="Conta com observações muito longas",
        email="voce@exemplo.com",
        password="Exemplo#Longa2026",
        notes=notes,
    )

    output = tmp_path / "longo.pdf"
    pages = bw.generate_pdf([credential], output, generated_at=FIXED_DATE)
    documents = _pdf_text(output)
    all_text = "\n".join(documents)

    assert pages >= 2
    assert len(documents) == pages
    assert "Conta com observações muito longas" in documents[0]
    assert "OBSERVAÇÕES (CONTINUAÇÃO)" in all_text
    assert "CONTINUAÇÃO" in all_text

    body = _compact(all_text)
    positions = [
        body.find(f"Linha{i:03d}deobservação") for i in range(1, line_count + 1)
    ]
    assert all(position >= 0 for position in positions)
    assert positions == sorted(positions)
    assert body.count("Continuação") == 0  # sem duplicação de rótulos no corpo

    for page_no in range(1, pages + 1):
        assert f"Página {page_no} de {pages}" in documents[page_no - 1]


def test_long_details_flow_to_continuation_columns_and_pages_without_loss(
    tmp_path: Path,
) -> None:
    line_count = 200
    private_key = "\n".join(
        f"linha {i:03d} da chave privada fictícia de demonstração"
        for i in range(1, line_count + 1)
    )
    credential = bw.Credential(
        name="Chave SSH longa (fictícia)",
        kind="ssh_key",
        details=(
            ("Impressão digital", "SHA256:exemplo"),
            ("Chave privada", private_key),
        ),
    )

    output = tmp_path / "chave-longa.pdf"
    pages = bw.generate_pdf([credential], output, generated_at=FIXED_DATE)
    documents = _pdf_text(output)
    all_text = "\n".join(documents)

    assert pages >= 2
    assert "CHAVE SSH" in documents[0]
    assert "DETALHES (CONTINUAÇÃO)" in all_text
    assert "CONTINUAÇÃO" in all_text

    body = _compact(all_text)
    positions = [
        body.find(f"linha{i:03d}dachaveprivadafictícia")
        for i in range(1, line_count + 1)
    ]
    assert all(position >= 0 for position in positions)
    assert positions == sorted(positions)


def test_long_password_and_email_wrap_without_truncation(tmp_path: Path) -> None:
    long_password = "SenhaMuitoLonga#" + "AbCdEfGhIj" * 12 + "!fim"
    long_email = "usuario.com.nome.bem.comprido" * 3 + "@subdominio.exemplo.com.br"
    credential = bw.Credential(
        name="Conta com campos longos",
        email=long_email,
        password=long_password,
        notes="Tudo deve aparecer no PDF.",
    )

    output = tmp_path / "campos-longos.pdf"
    bw.generate_pdf([credential], output, generated_at=FIXED_DATE)
    documents = _pdf_text(output)

    assert len(documents) == 1
    compact = _compact(documents[0])
    assert _compact(long_email) in compact
    assert _compact(long_password) in compact


def test_long_names_are_wrapped_or_shortened_without_breaking_layout(
    tmp_path: Path,
) -> None:
    credentials = [
        bw.Credential(
            name="Conta " + "com nome muito comprido " * 12,
            email="a@exemplo.com",
            password="senha",
            notes="",
        )
    ]
    output = tmp_path / "nome-longo.pdf"
    pages = bw.generate_pdf(credentials, output, generated_at=FIXED_DATE)
    documents = _pdf_text(output)

    assert pages == 1
    assert "Conta" in documents[0]
    assert "Página 1 de 1" in documents[0]


def test_non_login_items_are_printed_with_their_data(tmp_path: Path) -> None:
    result = bw.load_file(EXAMPLES / "exemplo-bitwarden.json")
    output = tmp_path / "completo.pdf"
    pages = bw.generate_pdf(result.credentials, output, generated_at=FIXED_DATE)
    documents = _pdf_text(output)
    text = "\n".join(documents)
    compact = _compact(text)

    assert pages == len(documents)
    assert "NOTA SEGURA" in text
    assert "CARTÃO" in text
    assert "IDENTIDADE" in text
    assert "Nota segura (exemplo)" in text
    assert "Conteúdo fictício de uma nota segura." in text
    assert "Cartão de exemplo (fictício)" in text
    assert _compact("NOME FICTÍCIO DE EXEMPLO") in compact
    assert _compact("0000 0000 0000 0000") in compact
    assert _compact("12/2030") in compact
    assert _compact("CÓDIGO DE SEGURANÇA") in compact
    assert "Identidade de exemplo (fictícia)" in text
    assert "fulano@exemplo.com" in text
    assert _compact("Fulano de Exemplo Fictício") in compact
    assert _compact("Rua Exemplo, 100, Apto 0") in compact
    assert "Página 1 de " + str(pages) in documents[0]


def test_ssh_key_item_is_printed_with_details(tmp_path: Path) -> None:
    credential = bw.Credential(
        name="Chave SSH (fictícia)",
        kind="ssh_key",
        details=(
            ("Impressão digital", "SHA256:exemplo"),
            ("Chave pública", "ssh-ed25519 AAAAexemplo"),
            ("Chave privada", "-----BEGIN OPENSSH PRIVATE KEY-----"),
        ),
        notes="Chave usada apenas em testes.",
    )
    output = tmp_path / "ssh.pdf"
    bw.generate_pdf([credential], output, generated_at=FIXED_DATE)
    text = _pdf_text(output)[0]
    compact = _compact(text)

    assert "CHAVE SSH" in text
    assert _compact("SHA256:exemplo") in compact
    assert _compact("ssh-ed25519 AAAAexemplo") in compact
    assert _compact("BEGIN OPENSSH PRIVATE KEY") in compact
    assert "DETALHES" in text


def test_custom_title_and_metadata(
    tmp_path: Path, sample_credentials: list[bw.Credential]
) -> None:
    output = tmp_path / "titulo.pdf"
    title = "Contas pessoais & trabalho — 2026"
    bw.generate_pdf(
        [sample_credentials[0]], output, title=title, generated_at=FIXED_DATE
    )
    documents = _pdf_text(output)

    assert _compact(title.upper()) in _compact(documents[0])
    assert "Cofre de" not in documents[0]
    reader = PdfReader(str(output))
    assert reader.metadata.title == title


def test_unsupported_characters_are_shown_as_unicode_codepoints(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    credentials = [
        bw.Credential(
            name="Conta 😀 de teste",
            email="voce@exemplo.com",
            password="Senha🔐#123",
            notes="Funciona ✓; emoji 😀 vira código.",
        )
    ]
    assert bw._count_unsupported_characters(credentials) == 3

    source = tmp_path / "com-emoji.json"
    source.write_text(
        json.dumps(
            [
                {
                    "nome": "Conta 😀 de teste",
                    "email": "voce@exemplo.com",
                    "senha": "Senha🔐#123",
                    "observações": "Funciona ✓; emoji 😀 vira código.",
                }
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    output = tmp_path / "com-emoji.pdf"
    exit_code = bw.main([str(source), "-o", str(output)])

    captured = capsys.readouterr()
    assert exit_code == 0
    assert "3 caractere(s) sem suporte na fonte" in captured.out
    assert "🔐" not in captured.out

    text = _pdf_text(output)[0]
    assert "Conta [U+1F600] de teste" in text
    assert "Senha[U+1F510]#123" in text
    assert "Funciona ✓" in text
    assert "emoji [U+1F600] vira código." in text
    assert "\x00" not in text


def test_empty_credentials_raises(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="sem nenhuma credencial"):
        bw.generate_pdf([], tmp_path / "vazio.pdf")


def test_normalize_output_path(tmp_path: Path) -> None:
    assert bw._normalize_output_path("relatorio") == Path("relatorio.pdf")
    assert bw._normalize_output_path("relatorio.txt") == Path("relatorio.pdf")
    assert bw._normalize_output_path("relatorio.PDF") == Path("relatorio.PDF")
    assert bw._normalize_output_path("pasta/relatorio") == Path("pasta/relatorio.pdf")

    with pytest.raises(bw.ParseError):
        bw._normalize_output_path("")
    with pytest.raises(bw.ParseError):
        bw._normalize_output_path(tmp_path)
    with pytest.raises(bw.ParseError):
        bw._normalize_output_path("pasta/")


def test_generate_pdf_creates_parent_directories(
    tmp_path: Path, sample_credentials: list[bw.Credential]
) -> None:
    output = tmp_path / "nova" / "pasta" / "credenciais.pdf"
    bw.generate_pdf(sample_credentials, output, generated_at=FIXED_DATE)
    assert output.is_file()


@pytest.mark.parametrize(
    ("filename", "expected_records"),
    [
        ("exemplo-bitwarden.json", 8),
        ("exemplo-bitwarden.csv", 5),
        ("exemplo-simples.csv", 3),
        ("exemplo-simples.json", 3),
    ],
)
def test_example_files_generate_valid_pdfs(
    tmp_path: Path, filename: str, expected_records: int
) -> None:
    output = tmp_path / f"{filename}.pdf"
    exit_code = bw.main([str(EXAMPLES / filename), "-o", str(output), "-q"])

    assert exit_code == 0
    assert output.is_file()
    reader = PdfReader(str(output))
    loaded = bw.load_file(EXAMPLES / filename)
    plan = bw._build_document_plan(loaded.credentials)
    assert len(loaded.credentials) == expected_records
    assert len(reader.pages) == plan.total_pages
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    assert (
        f"{expected_records} {'REGISTRO' if expected_records == 1 else 'REGISTROS'}"
        in text
    )
    assert "Página 1 de " + str(plan.total_pages) in text
    assert "Índice" not in text


def test_cli_end_to_end_does_not_print_secrets(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "saida-cli"
    exit_code = bw.main([str(EXAMPLES / "exemplo-bitwarden.json"), "-o", str(output)])

    captured = capsys.readouterr()
    assert exit_code == 0
    assert output.with_suffix(".pdf").is_file()
    assert "PDF gerado:" in captured.out
    assert "Registros: 8 | Páginas:" in captured.out
    assert "ignorados" not in captured.out
    assert captured.err == ""

    # Nenhuma senha de exemplo pode aparecer na saída do terminal.
    for secret in (
        "Exemplo#Email2026",
        "Exemplo!GitHub2026",
        "Exemplo@Banco2026",
        "Exemplo&Musica2026",
        "Exemplo$Fornecedor2026",
    ):
        assert secret not in captured.out
        assert secret not in captured.err

    # O arquivo de exemplo original não é alterado.
    original = json.loads(
        (EXAMPLES / "exemplo-bitwarden.json").read_text(encoding="utf-8")
    )
    assert len(original["items"]) == 8


def test_cli_quiet_suppresses_success_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "quieto.pdf"
    exit_code = bw.main(
        [str(EXAMPLES / "exemplo-simples.csv"), "-o", str(output), "--quiet"]
    )

    captured = capsys.readouterr()
    assert exit_code == 0
    assert captured.out == ""
    assert captured.err == ""
    assert output.is_file()


def test_cli_missing_file_returns_error(capsys: pytest.CaptureFixture[str]) -> None:
    exit_code = bw.main(["nao-existe.json"])

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert "Erro: Arquivo não encontrado" in captured.err


def test_cli_encrypted_json_returns_error_without_hiding_reason(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    encrypted = tmp_path / "criptografado.json"
    encrypted.write_text(
        json.dumps({"encrypted": True, "passwordProtected": True, "data": "2.abc"}),
        encoding="utf-8",
    )

    exit_code = bw.main([str(encrypted), "-o", str(tmp_path / "nao.pdf")])

    captured = capsys.readouterr()
    assert exit_code == 1
    assert "criptografado" in captured.err
    assert not (tmp_path / "nao.pdf").exists()


def test_cli_custom_title(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    output = tmp_path / "personalizado.pdf"
    exit_code = bw.main(
        [
            str(EXAMPLES / "exemplo-simples.json"),
            "-o",
            str(output),
            "--titulo",
            "Minhas contas pessoais",
            "-q",
        ]
    )

    captured = capsys.readouterr()
    assert exit_code == 0
    assert captured.out == ""
    documents = _pdf_text(output)
    assert _compact("Minhas contas pessoais".upper()) in _compact(documents[0])
    assert "Cofre de" not in documents[0]


# ---------------------------------------------------------------------------
# Testes unitários de quebra de texto
# ---------------------------------------------------------------------------


def test_wrap_text_respects_width_and_preserves_blank_lines() -> None:
    bw._register_fonts()
    text = "Uma frase com várias palavras para quebrar.\n\nOutro parágrafo com PALAVRA_MUITO_COMPRIDA_QUE_NAO_CABE_EM_UMA_LINHA."
    lines = bw.wrap_text(text, bw.FONT_REGULAR, 11, 130.0)

    assert "" in lines
    assert all(bw._text_width(line, bw.FONT_REGULAR, 11) <= 130.0 for line in lines)
    # Nenhum caractere visível é perdido (só espaços/quebras).
    assert _compact("".join(lines)) == _compact(text)


def test_wrap_password_breaks_by_character_and_keeps_every_character() -> None:
    bw._register_fonts()
    password = "abc def#ghijklmnopqrstuvwxyz0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    lines = bw.wrap_password(password, 80.0)

    assert len(lines) > 1
    assert "".join(lines) == password
    assert all(
        bw._text_width(line, bw.FONT_MONO, bw.PASSWORD_SIZE) <= 80.0 for line in lines
    )


def test_truncate_text_adds_ellipsis_when_needed() -> None:
    bw._register_fonts()
    long_text = "Um nome de registro realmente muito comprido"
    truncated = bw.truncate_text(long_text, bw.FONT_BOLD, 10, 90.0)
    assert truncated.endswith("…")
    assert bw._text_width(truncated, bw.FONT_BOLD, 10) <= 90.0
    assert len(truncated) < len(long_text)
    assert bw.truncate_text("Curto", bw.FONT_BOLD, 10, 90.0) == "Curto"


def test_password_whitespace_only_is_preserved_not_treated_as_empty(
    tmp_path: Path,
) -> None:
    # Uma senha composta apenas de espaços é improvável, mas não deve ser
    # silenciosamente convertida em "não informada".
    credential = bw.Credential(name="Conta", email="a@b.com", password="   ", notes="")
    output = tmp_path / "espacos.pdf"
    bw.generate_pdf([credential], output, generated_at=FIXED_DATE)
    plan = bw._build_document_plan([credential])
    assert plan.layouts[0].password_empty is False
