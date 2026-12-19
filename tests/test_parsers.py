"""Testes de leitura e normalização de exportações JSON e CSV."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import bitwarden_pdf as bw

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def test_native_bitwarden_json_example() -> None:
    result = bw.load_file(EXAMPLES / "exemplo-bitwarden.json")

    assert result.source_format == "JSON"
    assert result.skipped == 0
    assert len(result.credentials) == 8

    first = result.credentials[0]
    assert first.name == "E-mail pessoal (exemplo)"
    assert first.email == "voce@exemplo.com"
    assert first.password == "Exemplo#Email2026"
    assert "telefone antigo" in first.notes
    assert first.kind == "login"

    # Item sem observações deve continuar existindo, com notes vazio.
    streaming = result.credentials[3]
    assert streaming.name == "Streaming de música (exemplo)"
    assert streaming.notes == ""

    # Nome com hífen, acentos e observações com várias linhas.
    supplier = result.credentials[4]
    assert "—" in supplier.name
    assert "Ramal 4321" in supplier.notes
    assert "\n\n" in supplier.notes

    # Itens que não são login também entram no PDF, com seus dados extras.
    note = result.credentials[5]
    assert note.kind == "note"
    assert note.name == "Nota segura (exemplo) — recuperação"
    assert "Perguntas de recuperação" in note.notes

    card = result.credentials[6]
    assert card.kind == "card"
    card_details = dict(card.details)
    assert card_details["Titular"] == "NOME FICTÍCIO DE EXEMPLO"
    assert card_details["Bandeira"] == "Visa"
    assert card_details["Número"] == "0000 0000 0000 0000"
    assert card_details["Validade"] == "12/2030"
    assert card_details["Código de segurança"] == "000"

    identity = result.credentials[7]
    assert identity.kind == "identity"
    assert identity.email == "fulano@exemplo.com"
    identity_details = dict(identity.details)
    assert identity_details["Nome completo"] == "Fulano de Exemplo Fictício"
    assert identity_details["Endereço"] == "Rua Exemplo, 100, Apto 0"
    assert identity_details["Cidade / Estado"] == "Cidade Exemplo - EX"
    assert identity_details["CPF / SSN"] == "000.000.000-00"


def test_native_bitwarden_csv_example() -> None:
    result = bw.load_file(EXAMPLES / "exemplo-bitwarden.csv")

    assert result.source_format == "CSV"
    assert result.skipped == 0
    assert len(result.credentials) == 5
    assert result.credentials[0].email == "voce@exemplo.com"
    assert "newsletters.\nRecuperação" in result.credentials[0].notes
    assert result.credentials[2].notes == ""

    note = result.credentials[3]
    assert note.kind == "note"
    assert note.name == "Nota segura (exemplo)"
    assert "nota segura incluída" in note.notes

    card = result.credentials[4]
    assert card.kind == "card"
    assert card.name == "Cartão de exemplo (fictício)"
    assert "cartão incluído" in card.notes


def test_simple_csv_with_semicolon_and_portuguese_headers() -> None:
    result = bw.load_file(EXAMPLES / "exemplo-simples.csv")

    assert result.source_format == "CSV"
    assert result.skipped == 0
    assert len(result.credentials) == 3
    assert result.credentials[0].name == "Rede Wi-Fi de casa (exemplo)"
    assert result.credentials[0].email == "casa-exemplo"
    assert result.credentials[0].password == "Exemplo@WiFi2026"
    assert result.credentials[0].notes == "Roteador no centro da sala."
    assert result.credentials[2].notes == ""


def test_simple_json_with_portuguese_headers() -> None:
    result = bw.load_file(EXAMPLES / "exemplo-simples.json")

    assert result.source_format == "JSON"
    assert result.skipped == 0
    assert [c.name for c in result.credentials] == [
        "Rede Wi-Fi de casa (exemplo)",
        "Loja de suplementos (exemplo)",
        "Curso online (exemplo)",
    ]
    assert result.credentials[1].notes == "Programa de fidelidade: cartão 0000."


def test_generic_json_aliases_and_nested_login() -> None:
    data = [
        {
            "name": "Serviço A",
            "login": {"username": "user-a", "password": "senha-a"},
            "notes": "Nota A",
        },
        {"título": "Serviço B", "e-mail": "b@exemplo.com", "senha": "senha-b"},
        {"Name": "Serviço C", "Username": "user-c", "Password": 98765, "Obs": "C"},
    ]
    result = bw.parse_json_text(json.dumps(data, ensure_ascii=False))

    assert result.skipped == 0
    assert result.credentials[0] == bw.Credential(
        name="Serviço A",
        email="user-a",
        password="senha-a",
        notes="Nota A",
    )
    assert result.credentials[1] == bw.Credential(
        name="Serviço B",
        email="b@exemplo.com",
        password="senha-b",
        notes="",
    )
    assert result.credentials[2].password == "98765"
    assert result.credentials[2].notes == "C"


@pytest.mark.parametrize(
    "container", ["items", "credentials", "credenciais", "data", "registros"]
)
def test_json_container_keys(container: str) -> None:
    payload = {
        "encrypted": False,
        container: [{"name": "Conta", "email": "a@b.com", "password": "x"}],
    }
    result = bw.parse_json_text(json.dumps(payload))
    assert len(result.credentials) == 1
    assert result.credentials[0].name == "Conta"


def test_json_single_object() -> None:
    result = bw.parse_json_text(
        json.dumps({"nome": "Conta única", "email": "u@exemplo.com", "senha": "s3nha"})
    )
    assert len(result.credentials) == 1
    assert result.credentials[0].name == "Conta única"


def test_json_includes_non_login_types_with_details() -> None:
    items = [
        {"type": 1, "name": "Login", "login": {"username": "u", "password": "p"}},
        {"type": 2, "name": "Nota segura", "notes": "conteúdo da nota"},
        {
            "type": 3,
            "name": "Cartão",
            "notes": "nota do cartão",
            "card": {
                "cardholderName": "Titular Exemplo",
                "brand": "Visa",
                "number": "0000 0000 0000 0000",
                "expMonth": "7",
                "expYear": 2031,
                "code": "000",
            },
        },
        {
            "type": 4,
            "name": "Identidade",
            "identity": {
                "firstName": "Fulano",
                "lastName": "Exemplo",
                "email": "fulano@exemplo.com",
                "phone": "(00) 0000-0000",
                "city": "Cidade",
                "state": "EX",
            },
        },
        {
            "type": 5,
            "name": "Chave SSH",
            "sshKey": {
                "publicKey": "ssh-ed25519 AAAAexemplo",
                "fingerprint": "SHA256:exemplo",
                "privateKey": "-----BEGIN OPENSSH PRIVATE KEY-----",
            },
        },
        {"type": 1, "name": "Login sem senha", "login": {"username": "sem-senha"}},
    ]
    result = bw.parse_json_text(json.dumps(items, ensure_ascii=False))

    assert result.skipped == 0
    assert [c.name for c in result.credentials] == [
        "Login",
        "Nota segura",
        "Cartão",
        "Identidade",
        "Chave SSH",
        "Login sem senha",
    ]
    assert [c.kind for c in result.credentials] == [
        "login",
        "note",
        "card",
        "identity",
        "ssh_key",
        "login",
    ]

    note = result.credentials[1]
    assert note.email == ""
    assert note.password == ""
    assert note.notes == "conteúdo da nota"

    card = result.credentials[2]
    assert dict(card.details) == {
        "Titular": "Titular Exemplo",
        "Bandeira": "Visa",
        "Número": "0000 0000 0000 0000",
        "Validade": "07/2031",
        "Código de segurança": "000",
    }
    assert card.notes == "nota do cartão"

    identity = result.credentials[3]
    assert identity.email == "fulano@exemplo.com"
    identity_details = dict(identity.details)
    assert identity_details["Nome completo"] == "Fulano Exemplo"
    assert identity_details["Telefone"] == "(00) 0000-0000"
    assert identity_details["Cidade / Estado"] == "Cidade - EX"

    ssh = result.credentials[4]
    ssh_details = dict(ssh.details)
    assert ssh_details["Chave pública"] == "ssh-ed25519 AAAAexemplo"
    assert ssh_details["Impressão digital"] == "SHA256:exemplo"
    assert "PRIVATE KEY" in ssh_details["Chave privada"]

    login_without_password = result.credentials[5]
    assert login_without_password.password == ""
    assert login_without_password.notes == ""


def test_json_custom_fields_are_included_as_details() -> None:
    payload = [
        {
            "name": "Conta com campos",
            "login": {"username": "u", "password": "p"},
            "fields": [
                {"name": "Pergunta secreta", "value": "Resposta", "type": 0},
                {"name": "Campo vazio", "value": "", "type": 0},
            ],
        }
    ]
    result = bw.parse_json_text(json.dumps(payload, ensure_ascii=False))
    assert result.credentials[0].kind == "login"
    assert result.credentials[0].details == (("Pergunta secreta", "Resposta"),)


def test_json_encrypted_is_rejected_with_clear_message() -> None:
    payload = {"encrypted": True, "passwordProtected": True, "data": "2.abc"}
    with pytest.raises(bw.ParseError, match="criptografado"):
        bw.parse_json_text(json.dumps(payload))


def test_json_password_protected_flag_is_rejected() -> None:
    with pytest.raises(bw.ParseError, match="criptografado"):
        bw.parse_json_text(json.dumps({"passwordProtected": True, "data": "2.abc"}))


def test_invalid_json_reports_line_and_column() -> None:
    with pytest.raises(bw.ParseError, match="linha 3"):
        bw.parse_json_text('{\n  "itens": [\n}')


def test_json_with_only_non_login_items_is_not_empty() -> None:
    payload = {"encrypted": False, "items": [{"type": 2, "name": "Nota", "notes": "x"}]}
    result = bw.parse_json_text(json.dumps(payload))
    assert len(result.credentials) == 1
    assert result.credentials[0].kind == "note"
    assert result.credentials[0].notes == "x"


def test_json_without_any_valid_items_raises() -> None:
    payload = {"encrypted": False, "items": [{"type": 1}, {"foo": "bar"}]}
    with pytest.raises(bw.ParseError, match="Nenhum item com dados"):
        bw.parse_json_text(json.dumps(payload))


def test_json_top_level_scalar_raises() -> None:
    with pytest.raises(bw.ParseError):
        bw.parse_json_text('"apenas uma string"')


def test_password_spaces_and_control_characters_are_preserved_safely() -> None:
    payload = [
        {
            "name": "  Conta   com   espaços  ",
            "email": "  user@exemplo.com ",
            "password": "  senha com espaços  ",
            "notes": "  linha 1  \r\n\r\nlinha 2\tcom tab  \r\n",
        }
    ]
    result = bw.parse_json_text(json.dumps(payload, ensure_ascii=False))
    credential = result.credentials[0]
    assert credential.name == "Conta com espaços"
    assert credential.email == "user@exemplo.com"
    assert credential.password == "  senha com espaços  "
    assert credential.notes == "linha 1\n\nlinha 2    com tab"


def test_notes_support_non_string_json_values() -> None:
    payload = [{"name": "Conta", "notes": {"recado": "valor"}, "password": 1234}]
    result = bw.parse_json_text(json.dumps(payload))
    assert '"recado": "valor"' in result.credentials[0].notes
    assert result.credentials[0].password == "1234"


def test_csv_with_cp1252_encoding(tmp_path: Path) -> None:
    content = "nome;email;senha;observações\nConta çãõ;user@exemplo.com;senha;Observação çãõ\n"
    path = tmp_path / "export.csv"
    path.write_bytes(content.encode("cp1252"))

    result = bw.load_file(path)

    assert result.credentials[0].name == "Conta çãõ"
    assert result.credentials[0].notes == "Observação çãõ"


def test_csv_with_tab_delimiter() -> None:
    text = "name\temail\tpassword\tnotes\nConta A\ta@exemplo.com\tsenha\tNota\n"
    result = bw.parse_csv_text(text)
    assert len(result.credentials) == 1
    assert result.credentials[0].email == "a@exemplo.com"


def test_csv_with_bom_and_crlf() -> None:
    text = "\ufeffname,email,password,notes\r\nConta,a@exemplo.com,senha,Nota\r\n"
    result = bw.parse_csv_text(text)
    assert result.credentials[0].name == "Conta"
    assert result.credentials[0].notes == "Nota"


def test_csv_with_unknown_headers_lists_found_columns() -> None:
    with pytest.raises(bw.ParseError, match="Colunas encontradas: foo, bar"):
        bw.parse_csv_text("foo,bar\n1,2\n")


def test_csv_with_only_notes_header_is_rejected() -> None:
    with pytest.raises(bw.ParseError, match="colunas reconhecidas"):
        bw.parse_csv_text("observacoes\napenas uma nota\n")


def test_csv_empty_or_header_only_raises() -> None:
    with pytest.raises(bw.ParseError, match="vazio"):
        bw.parse_csv_text("   \n\n")
    with pytest.raises(bw.ParseError, match="Nenhum registro"):
        bw.parse_csv_text("name,email,password,notes\n , , , \n")


def test_csv_ignores_blank_rows_and_short_rows() -> None:
    text = (
        "name,email,password,notes\n"
        "\n"
        "Conta 1,a@exemplo.com,senha1\n"
        ",,,\n"
        "Conta 2,b@exemplo.com,senha2,Nota 2\n"
    )
    result = bw.parse_csv_text(text)
    assert [c.name for c in result.credentials] == ["Conta 1", "Conta 2"]
    assert result.credentials[0].notes == ""


def test_csv_generic_type_column_does_not_skip_rows() -> None:
    # Em CSV genérico (sem colunas login_*), a coluna "tipo" é apenas um campo
    # desconhecido e não deve descartar registros.
    text = "tipo,nome,email,senha\npessoal,Conta,a@exemplo.com,senha\n"
    result = bw.parse_csv_text(text)
    assert len(result.credentials) == 1


def test_csv_native_non_login_rows_are_included() -> None:
    text = (
        "type,name,notes,login_username,login_password\n"
        "login,Conta,Nota,user,pass\n"
        "card,Cartão,Nota do cartão,,\n"
        "note,Nota,Texto da nota,,\n"
        "login,Outra,,user2,pass2\n"
    )
    result = bw.parse_csv_text(text)
    assert result.skipped == 0
    assert [c.name for c in result.credentials] == [
        "Conta",
        "Cartão",
        "Nota",
        "Outra",
    ]
    assert [c.kind for c in result.credentials] == ["login", "card", "note", "login"]
    assert result.credentials[1].notes == "Nota do cartão"
    assert result.credentials[2].notes == "Texto da nota"


def test_detect_format() -> None:
    assert bw.detect_format('  {"items": []}') == "json"
    assert bw.detect_format("\ufeff[{}]") == "json"
    assert bw.detect_format("name,email\nA,B") == "csv"
    assert bw.detect_format("\n  nome;email\n") == "csv"


def test_load_file_missing_and_directory(tmp_path: Path) -> None:
    with pytest.raises(bw.ParseError, match="não encontrado"):
        bw.load_file(tmp_path / "nao-existe.json")
    with pytest.raises(bw.ParseError, match="pasta"):
        bw.load_file(tmp_path)


def test_load_file_undecodable_raises(tmp_path: Path) -> None:
    path = tmp_path / "invalido.csv"
    # Bytes que não são UTF-8 válido nem cp1252 (0x81 é indefinido em cp1252).
    path.write_bytes(b"name,email,password\nConta,a@b.com,\x81\x81\n")
    with pytest.raises(bw.ParseError, match="codificação"):
        bw.load_file(path)
