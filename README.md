# Cofre de Credenciais — Bitwarden para PDF

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![ReportLab](https://img.shields.io/badge/PDF-ReportLab-1F5FD1)](https://www.reportlab.com/)
[![Licença MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-2ea44f)](LICENSE)
[![Testes](https://github.com/JacksonSantin/bitwarden-pdf-exporter/actions/workflows/tests.yml/badge.svg)](https://github.com/JacksonSantin/bitwarden-pdf-exporter/actions/workflows/tests.yml)

Transforme uma exportação **JSON ou CSV do Bitwarden** em um **PDF organizado, legível e pronto para imprimir** — com capa, índice paginado e uma página dedicada para cada credencial.

Todo o processamento acontece **na sua máquina**: o script não envia senhas para nenhum servidor, não faz chamadas de rede e não deixa telemetria.

![Prévia do PDF: capa com índice e página de credencial com nome, e-mail, senha e observações](docs/preview.png)

> Os dados da prévia e da pasta [`examples/`](examples/) são **fictícios**.

---

## Índice

- [O que ele faz](#o-que-ele-faz)
- [Instalação](#instalação)
- [Como exportar do Bitwarden](#como-exportar-do-bitwarden)
- [Como usar](#como-usar)
- [Formatos aceitos](#formatos-aceitos)
- [Como o PDF é organizado](#como-o-pdf-é-organizado)
- [Segurança e privacidade](#segurança-e-privacidade)
- [Solução de problemas](#solução-de-problemas)
- [Desenvolvimento e testes](#desenvolvimento-e-testes)
- [Limitações](#limitações)
- [Licença](#licença)

---

## O que ele faz

- Lê **exportações nativas do Bitwarden** em JSON ou CSV.
- Também aceita **JSON ou CSV simples** com os campos nome, e-mail/usuário, senha e observações (em português ou inglês).
- Gera uma **capa** com resumo, aviso de segurança e **índice com o número de página** de cada registro.
- Coloca **uma credencial por página**, com os campos bem separados em cartões:
  - **Nome** em destaque;
  - **E-mail / usuário**;
  - **Senha** em fonte monoespaçada, dentro de um bloco de atenção;
  - **Observações** em uma caixa própria, que ocupa o espaço restante da página e pode ser usada também para anotações à mão.
- Quebra automaticamente **senhas, e-mails e nomes longos**.
- Se as observações forem muito longas, elas **continuam nas páginas seguintes** com o cabeçalho “Continuação”, sem perder texto.
- Numera tudo com `Registro 01 de N` e `Página X de Y`.
- Grava o PDF de forma **atômica** e com **permissão restrita (`0600`)** em Linux/macOS.
- **Não imprime senhas no terminal** — só o resumo do arquivo gerado.

## Instalação

### Requisitos

- **Python 3.10 ou superior**
- `pip`
- Nenhuma dependência de sistema além do Python: as fontes **DejaVu Sans** e **DejaVu Sans Mono** já estão incluídas em [`assets/fonts/`](assets/fonts/).

### Passo a passo

```bash
git clone https://github.com/JacksonSantin/bitwarden-pdf-exporter.git
cd bitwarden-pdf-exporter

python3 -m venv .venv
source .venv/bin/activate          # Linux / macOS
# .venv\Scripts\Activate.ps1       # Windows (PowerShell)

pip install -r requirements.txt
```

Prefere não clonar? Baixe o ZIP do repositório, extraia e rode `pip install reportlab` (ou `pip install -r requirements.txt`).

## Como exportar do Bitwarden

O caminho pode variar um pouco conforme a versão do Bitwarden, mas o processo é sempre parecido:

1. Abra o cofre do Bitwarden (no app desktop ou na web).
2. Vá em **Ferramentas → Exportar cofre** (ou **Vault → Export vault**).
3. Escolha o formato **`.json`** (recomendado) ou **`.csv`**.
4. Se o Bitwarden oferecer proteção por senha, **exporte sem proteção** — este script não descriptografa arquivos protegidos. Se preferir manter o JSON criptografado, use a exportação em **CSV**.
5. Salve o arquivo em uma pasta segura, rode o script e **apague o arquivo de exportação** depois de gerar o PDF.

> O Bitwarden costuma pedir sua senha mestra para autorizar a exportação. Isso acontece no site/app do Bitwarden, não neste script.

## Como usar

O uso mais simples:

```bash
python bitwarden_pdf.py bitwarden_export.json
```

Isso gera `credenciais-bitwarden.pdf` na pasta atual.

### Exemplos

```bash
# CSV do Bitwarden
python bitwarden_pdf.py bitwarden_export.csv

# Escolhendo o nome e o local do PDF
python bitwarden_pdf.py bitwarden_export.json -o documentos/minhas-credenciais.pdf

# Título personalizado na capa e no cabeçalho
python bitwarden_pdf.py bitwarden_export.csv --titulo "Contas pessoais"

# Sem mensagem de sucesso no terminal (erros continuam aparecendo)
python bitwarden_pdf.py bitwarden_export.json -o cofre.pdf --quiet

# Ajuda e versão
python bitwarden_pdf.py --help
python bitwarden_pdf.py --version
```

Em Linux/macOS, o script também pode ser executado diretamente:

```bash
chmod +x bitwarden_pdf.py
./bitwarden_pdf.py bitwarden_export.json
```

### Opções

| Opção | Descrição | Padrão |
| --- | --- | --- |
| `entrada` | Arquivo de exportação `.json` ou `.csv` (nativo do Bitwarden ou formato simples). | obrigatório |
| `-o`, `--saida` | Caminho do PDF de saída. A extensão `.pdf` é adicionada automaticamente se faltar ou for outra. Pastas são criadas se não existirem. | `credenciais-bitwarden.pdf` |
| `--titulo` | Título exibido na capa e no cabeçalho das páginas. | `Cofre de Credenciais` |
| `-q`, `--quiet` | Não exibe a mensagem de sucesso. | desligado |
| `--version` | Mostra a versão do script. | — |
| `-h`, `--help` | Mostra a ajuda. | — |

O formato é detectado **pelo conteúdo do arquivo**: se começar com `{` ou `[`, é tratado como JSON; caso contrário, como CSV. Não importa se a extensão estiver errada.

### Exemplos inclusos

Você pode testar agora mesmo com os arquivos fictícios da pasta [`examples/`](examples/):

```bash
python bitwarden_pdf.py examples/exemplo-bitwarden.json -o exemplo.pdf
python bitwarden_pdf.py examples/exemplo-bitwarden.csv -o exemplo-csv.pdf
python bitwarden_pdf.py examples/exemplo-simples.csv -o exemplo-simples.pdf
```

| Arquivo | Formato | Observação |
| --- | --- | --- |
| [`examples/exemplo-bitwarden.json`](examples/exemplo-bitwarden.json) | JSON nativo do Bitwarden | 5 logins e 1 nota segura (ignorada) |
| [`examples/exemplo-bitwarden.csv`](examples/exemplo-bitwarden.csv) | CSV nativo do Bitwarden | 3 logins e 1 nota (ignorada) |
| [`examples/exemplo-simples.csv`](examples/exemplo-simples.csv) | CSV simples em português | separado por `;` |
| [`examples/exemplo-simples.json`](examples/exemplo-simples.json) | JSON simples em português | lista de objetos |

## Formatos aceitos

### 1. Exportação nativa do Bitwarden em JSON

O script percorre `items[]` e aproveita os itens de login:

| Bitwarden (JSON) | Campo no PDF |
| --- | --- |
| `items[].name` | Nome |
| `items[].login.username` | E-mail / usuário |
| `items[].login.password` | Senha |
| `items[].notes` | Observações |

Itens que não são login (notas seguras, cartões, identidades, chaves SSH) são ignorados e contabilizados no aviso de itens ignorados.

### 2. Exportação nativa do Bitwarden em CSV

Colunas reconhecidas:

| Bitwarden (CSV) | Campo no PDF |
| --- | --- |
| `name` | Nome |
| `login_username` | E-mail / usuário |
| `login_password` | Senha |
| `notes` | Observações |

Linhas com `type` diferente de login (`note`, `card`, `identity`, `ssh_key` etc.) são ignoradas. O separador pode ser vírgula, ponto e vírgula, tabulação ou pipe — o script detecta automaticamente. Codificação UTF-8 (com ou sem BOM) e `cp1252` são aceitas.

### 3. Formato simples (JSON ou CSV)

Ideal para quem tem uma planilha ou lista própria. Basta conter os campos abaixo (qualquer combinação; campos vazios aparecem como “não informado”):

**JSON**

```json
[
  {
    "nome": "Roteador Wi-Fi de casa",
    "email": "casa-exemplo",
    "senha": "Exemplo@WiFi2026",
    "observações": "Roteador no centro da sala."
  }
]
```

**CSV** (aceita `,`, `;`, tabulação ou `|`)

```csv
nome;email;senha;observações
Roteador Wi-Fi de casa;casa-exemplo;Exemplo@WiFi2026;Roteador no centro da sala.
```

**Nomes de campo aceitos** (maiúsculas/minúsculas, acentos e hífens são normalizados):

| Campo no PDF | Nomes aceitos |
| --- | --- |
| Nome | `name`, `nome`, `titulo`, `title`, `item`, `servico`, `conta`, `account`, `plataforma`, `app` |
| E-mail / Usuário | `email`, `e-mail`, `login_username`, `username`, `usuario`, `user`, `login` |
| Senha | `password`, `senha`, `login_password`, `pass`, `passwd` |
| Observações | `notes`, `note`, `observacoes`, `observação`, `obs`, `anotacoes`, `comentarios` |

Também é possível usar um único objeto JSON (sem lista) ou um objeto contendo a lista em `items`, `credentials`, `credenciais`, `data`, `dados`, `registros`, `records`, `accounts`, `contas` ou `logins`.

## Como o PDF é organizado

- **Capa (página 1):** título, selo “Documento privado”, quantidade de registros, data/hora de geração, nome e formato do arquivo de origem, aviso de segurança e o início do índice.
- **Índice:** traz o número de cada registro, o nome e a página exata. Com até **10 registros**, tudo cabe na capa; a partir daí, o índice continua em páginas extras antes dos registros.
- **Uma página por credencial:** cada registro começa em uma página nova. O nome fica em destaque; e-mail/usuário, senha e observações ficam em blocos visualmente separados (cinza, âmbar e branco com faixa azul).
- **Observações longas:** continuam nas páginas seguintes com o rótulo `OBSERVAÇÕES (CONTINUAÇÃO)` e um cabeçalho de continuação com o nome do registro.
- **Campos longos:** senhas são quebradas caractere a caractere (sem alterar o conteúdo); e-mails, nomes e observações quebram por palavra e por caractere quando necessário.
- **Observações vazias:** aparece “Nenhuma observação registrada.”, e a caixa continua ocupando o espaço restante da página para anotações manuais.
- **Rodapé:** aviso de documento privado, data/hora e `Página X de Y`.

## Segurança e privacidade

> **Importante:** o PDF gerado contém suas senhas em **texto puro**. Ele não é criptografado.

- **Processamento 100% local.** O script não acessa a internet, não faz upload e não envia dados para lugar nenhum.
- **Permissão restrita:** em Linux/macOS, o PDF é criado com permissão `0600` (somente o seu usuário pode ler/escrever). No Windows, as permissões seguem as do sistema de arquivos; salve em uma pasta protegida.
- **Sem senhas no terminal:** a saída mostra apenas caminho, quantidade de registros/páginas e avisos. Mensagens de erro não incluem conteúdo de senhas.
- **Metadados genéricos:** o PDF usa título/subject genéricos e não grava o caminho completo do arquivo de origem nos metadados.
- **Gravação atômica:** o arquivo é escrito em um temporário na mesma pasta e só então movido para o destino, evitando PDFs corrompidos pela metade.
- **Cuidados que só você pode tomar:**
  - apague o arquivo JSON/CSV de exportação depois de gerar o PDF;
  - não comite exportações nem PDFs gerados (o [`.gitignore`](.gitignore) já ignora `*.pdf` e pastas de exportação);
  - evite salvar o PDF em nuvens públicas ou compartilhadas sem criptografia;
  - se imprimir, não deixe cópias esquecidas;
  - para guardar a longo prazo, considere manter o PDF dentro de um cofre criptografado ou de um arquivo compactado com senha.

Este projeto **não substitui o Bitwarden** nem deve ser usado como única cópia das suas credenciais.

## Solução de problemas

| Mensagem / situação | O que fazer |
| --- | --- |
| `Este JSON está criptografado/protegido por senha e não pode ser lido.` | Exporte novamente **sem proteção por senha** ou use a exportação em **CSV**. |
| `Nenhum item de login com dados foi encontrado no JSON.` | O arquivo pode estar vazio, ter só notas/cartões ou não ser uma exportação do Bitwarden. Confira o conteúdo. |
| `CSV sem colunas reconhecidas... Colunas encontradas: ...` | Renomeie os cabeçalhos para um dos nomes aceitos (por exemplo, `nome`, `email`, `senha`, `observações`). |
| `Nenhum registro de credencial válido foi encontrado no CSV.` | O CSV pode conter apenas linhas vazias ou itens que não são login. |
| Acentos aparecem errados | Salve o arquivo como **UTF-8**. O script também tenta `cp1252`, mas UTF-8 é o formato mais seguro. |
| `ModuleNotFoundError: No module named 'reportlab'` | Ative o ambiente virtual e rode `pip install -r requirements.txt`. |
| `Fonte ausente: .../assets/fonts/...` | A pasta `assets/fonts` não foi copiada por completo. Clone o repositório novamente ou restaure os arquivos `.ttf`. |
| O PDF saiu em uma pasta diferente da esperada | Sem `-o`, ele é criado na **pasta atual**. Use `-o caminho/arquivo.pdf` para escolher. |
| Quero apagar o PDF com segurança | Exclua o arquivo normalmente; se ele já tiver ido para backup/sincronização, remova também essas cópias. |

## Desenvolvimento e testes

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
pytest
```

A suíte tem **56 testes** cobrindo:

- leitura de JSON nativo do Bitwarden, JSON genérico e JSON criptografado;
- leitura de CSV nativo, CSV simples com `;`, tabulação, BOM, `cp1252` e linhas inválidas;
- geração do PDF com capa, índice, registros, metadados, permissões e substituição de caracteres sem suporte;
- paginação de observações longas, senhas/e-mails longos e múltiplas páginas de índice;
- CLI: saída padrão sem senhas, modo `--quiet`, título personalizado e códigos de erro.

O workflow [`tests.yml`](.github/workflows/tests.yml) roda a suíte automaticamente no GitHub Actions a cada push, em Python 3.10, 3.11, 3.12 e 3.13.

Estrutura do projeto:

```text
bitwarden-pdf-exporter/
├── bitwarden_pdf.py           # script principal (leitura + geração do PDF + CLI)
├── .github/workflows/tests.yml # integração contínua (pytest no GitHub Actions)
├── assets/
│   └── fonts/                 # DejaVu Sans, DejaVu Sans Bold, DejaVu Sans Mono + licença
├── docs/
│   └── preview.png            # prévia usada no README (dados fictícios)
├── examples/                  # arquivos de exemplo fictícios (JSON e CSV)
├── tests/
│   ├── test_parsers.py
│   └── test_pdf.py
├── requirements.txt           # dependência de execução (reportlab)
├── requirements-dev.txt       # dependências de desenvolvimento/testes
├── pyproject.toml             # configuração do pytest
├── LICENSE
└── README.md
```

## Limitações

- **Não descriptografa** exportações JSON protegidas por senha do Bitwarden.
- Inclui apenas **itens de login** e somente os campos **nome, e-mail/usuário, senha e observações**. Sites/URIs, códigos TOTP, campos personalizados, anexos, cartões, identidades, notas seguras e chaves SSH não entram no PDF.
- O PDF **não é criptografado nem protegido por senha**.
- Caracteres sem suporte nas fontes DejaVu (como emojis) são exibidos como `[U+XXXX]` — por exemplo, `🔐` vira `[U+1F510]` — e o terminal mostra um aviso com a quantidade de substituições. O texto comum em português, acentos, cifrões e símbolos típicos de senha são suportados. Se sua senha tiver emojis, confira o PDF e prefira manter a versão original no Bitwarden.
- A ordem dos registros é a mesma do arquivo de exportação; duplicatas não são removidas.
- Layout pensado para **A4 retrato**; não há interface gráfica.

## Licença

Código distribuído sob a licença **MIT** — veja [`LICENSE`](LICENSE).

As fontes em [`assets/fonts/`](assets/fonts/) são da família **DejaVu** e seguem a licença Bitstream Vera / DejaVu (veja [`assets/fonts/LICENSE-DejaVu.txt`](assets/fonts/LICENSE-DejaVu.txt)).

---

Projeto não oficial, sem vínculo com a **Bitwarden, Inc.** “Bitwarden” é marca de seu respectivo titular, usada aqui apenas para indicar compatibilidade com o formato de exportação.
