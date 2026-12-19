# Cofre de Credenciais — Bitwarden para PDF

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![ReportLab](https://img.shields.io/badge/PDF-ReportLab-1F5FD1)](https://www.reportlab.com/)
[![Licença MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-2ea44f)](LICENSE)
[![Testes](https://github.com/JacksonSantin/bitwarden-pdf-exporter/actions/workflows/tests.yml/badge.svg)](https://github.com/JacksonSantin/bitwarden-pdf-exporter/actions/workflows/tests.yml)

Transforme uma exportação **JSON ou CSV do Bitwarden** em um **PDF organizado, compacto e pronto para imprimir** — em **duas colunas**, com visual em **preto e branco**, sem capa e sem índice, e com todos os tipos de item incluídos (logins, notas seguras, cartões, identidades e chaves SSH).

Todo o processamento acontece **na sua máquina**: o script não envia senhas para nenhum servidor, não faz chamadas de rede e não deixa telemetria.

![Prévia do PDF: página única em duas colunas e preto e branco, com oito registros fictícios](docs/preview.png)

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
- Inclui **todos os tipos de item**:
  - **logins** (nome, e-mail/usuário, senha e observações);
  - **notas seguras** (nome e conteúdo);
  - **cartões** (titular, bandeira, número, validade, código de segurança e observações);
  - **identidades** (nome completo, e-mail, usuário, telefone, endereço, documentos e observações);
  - **chaves SSH** (impressão digital, chave pública, chave privada e observações);
  - **campos personalizados** (`fields[]`) dos itens.
- Também aceita **JSON ou CSV simples** com os campos nome, e-mail/usuário, senha e observações (em português ou inglês).
- Gera um PDF direto ao ponto: **sem capa e sem índice**, começando já no primeiro registro.
- Organiza os registros em **duas colunas por página**, com blocos compactos: em logins curtos cabem cerca de **18 registros por página A4** (9 por coluna).
- Usa **somente tons de cinza**, sem cores — ideal para imprimir em preto e branco sem perder legibilidade.
- Separa visualmente os campos de cada registro em um bloco com borda fina:
  - **Nome** em destaque, com selo preto numerado e selo do tipo (`LOGIN`, `NOTA SEGURA`, `CARTÃO`, `IDENTIDADE`, `CHAVE SSH`);
  - **E-mail / usuário** e **senha** em linhas compactas, com rótulo ao lado do valor; a senha usa fonte monoespaçada e uma faixa cinza-clara;
  - **Detalhes** para os dados extras de cartões, identidades, chaves SSH e campos personalizados;
  - **Observações** em uma seção com altura conforme o conteúdo — ela **não ocupa o restante da página**.
- Quebra automaticamente **senhas, e-mails, nomes, observações e detalhes longos**.
- Se as observações ou os detalhes forem muito longos, eles **continuam nas páginas seguintes** com o cabeçalho “Continuação”, sem perder texto.
- Numera as páginas com `Página X de Y` e mostra o total de registros no cabeçalho.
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
   - O **JSON** preserva todos os campos de notas seguras, cartões, identidades e chaves SSH.
   - O **CSV** do Bitwarden inclui os itens, mas não traz todos os campos específicos de cartões/identidades/chaves; para esses tipos, prefira o JSON.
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

# Título personalizado no cabeçalho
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
| `--titulo` | Título exibido no cabeçalho das páginas. | `Cofre de Credenciais` |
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
| [`examples/exemplo-bitwarden.json`](examples/exemplo-bitwarden.json) | JSON nativo do Bitwarden | 8 registros: 5 logins, 1 nota segura, 1 cartão e 1 identidade — todos incluídos em uma única página |
| [`examples/exemplo-bitwarden.csv`](examples/exemplo-bitwarden.csv) | CSV nativo do Bitwarden | 5 registros: 3 logins, 1 nota e 1 cartão — todos incluídos |
| [`examples/exemplo-simples.csv`](examples/exemplo-simples.csv) | CSV simples em português | separado por `;` |
| [`examples/exemplo-simples.json`](examples/exemplo-simples.json) | JSON simples em português | lista de objetos |

## Formatos aceitos

### 1. Exportação nativa do Bitwarden em JSON

**Logins**

| Bitwarden (JSON) | Campo no PDF |
| --- | --- |
| `items[].name` | Nome |
| `items[].login.username` | E-mail / usuário |
| `items[].login.password` | Senha |
| `items[].notes` | Observações |

**Outros tipos de item**

| Tipo no Bitwarden | Dados incluídos |
| --- | --- |
| Nota segura (`type: 2`) | Nome e conteúdo em `notes` |
| Cartão (`type: 3`) | `card.cardholderName`, `card.brand`, `card.number`, `card.expMonth`/`card.expYear`, `card.code` e `notes` |
| Identidade (`type: 4`) | `identity.firstName`/`middleName`/`lastName`, `email`, `username`, `phone`, `address1`/`address2`, `city`, `state`, `postalCode`, `country`, `company`, `ssn`, `passportNumber`, `licenseNumber` e `notes` |
| Chave SSH (`type: 5`) | `sshKey.fingerprint`, `sshKey.publicKey`, `sshKey.privateKey` e `notes` |
| Campos personalizados | `fields[].name` e `fields[].value` (em **Detalhes**) |

Itens de qualquer tipo que tenham ao menos um dado válido são incluídos no PDF — o script **não ignora** notas seguras, cartões, identidades ou chaves SSH. Apenas entradas realmente vazias ou malformadas são descartadas.

### 2. Exportação nativa do Bitwarden em CSV

Colunas reconhecidas:

| Bitwarden (CSV) | Campo no PDF |
| --- | --- |
| `name` | Nome |
| `login_username` | E-mail / usuário |
| `login_password` | Senha |
| `notes` | Observações |

Linhas com `type` diferente de `login` (`note`, `card`, `identity`, `ssh_key` etc.) **também são incluídas**, com os dados disponíveis nas colunas do CSV (nome, observações etc.). Como o CSV do Bitwarden não traz todos os campos de cartões/identidades/chaves, use o JSON se quiser esses detalhes completos.

O separador pode ser vírgula, ponto e vírgula, tabulação ou pipe — o script detecta automaticamente. Codificação UTF-8 (com ou sem BOM) e `cp1252` são aceitas.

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

- **Sem capa e sem índice:** a página 1 começa direto no primeiro registro.
- **Duas colunas por página:** os registros são colocados na coluna da esquerda e, quando ela enche, continuam na coluna da direita. A última página distribui os registros inteiros entre as duas colunas para ficar equilibrada. Em logins curtos cabem cerca de **18 registros por página A4** (9 por coluna); com observações longas, menos.
- **Preto e branco:** todas as cores do PDF estão em escala de cinza. O cabeçalho do bloco e a linha da senha usam faixas cinza-claras; bordas, textos e selos usam preto/cinza.
- **Cabeçalho da página:** título do documento (com um pequeno cadeado), total de registros e uma linha divisória fina.
- **Bloco do registro:** caixa com borda fina e cantos arredondados. O topo tem faixa cinza com selo preto numerado (`01`, `02`…), nome em negrito e selo do tipo (`LOGIN`, `NOTA SEGURA`, `CARTÃO`, `IDENTIDADE`, `CHAVE SSH`).
- **E-mail e senha:** aparecem em linhas compactas com o rótulo (`E-MAIL / USUÁRIO`, `SENHA`) ao lado do valor. A senha fica em fonte monoespaçada sobre uma faixa cinza-clara.
- **Campos vazios:** em logins, e-mail e senha ausentes mostram um aviso em cinza; em notas, cartões, identidades e chaves SSH, apenas os campos existentes são exibidos.
- **Observações:** a altura acompanha o conteúdo (uma linha quando vazia, mais linhas quando necessário) e não ocupa o restante da página. Em logins sem observação aparece “Nenhuma observação registrada.”.
- **Detalhes:** cartões, identidades, chaves SSH e campos personalizados aparecem na seção `DETALHES`, com rótulo e valor alinhados em colunas.
- **Textos longos:** observações e detalhes longos continuam na coluna seguinte e, se precisar, nas páginas seguintes, com o cabeçalho `CONTINUAÇÃO` e o rótulo `OBSERVAÇÕES (CONTINUAÇÃO)` ou `DETALHES (CONTINUAÇÃO)`. Senhas e e-mails são quebrados sem alterar o conteúdo.
- **Rodapé:** aviso de documento privado, data/hora de geração e `Página X de Y`.

## Segurança e privacidade

> **Importante:** o PDF gerado contém suas senhas, códigos de cartão, documentos e chaves em **texto puro**. Ele não é criptografado.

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
| `Nenhum item com dados foi encontrado no JSON.` | O arquivo pode estar vazio ou não ser uma exportação do Bitwarden. Confira o conteúdo. |
| `CSV sem colunas reconhecidas... Colunas encontradas: ...` | Renomeie os cabeçalhos para um dos nomes aceitos (por exemplo, `nome`, `email`, `senha`, `observações`). |
| `Nenhum registro de credencial válido foi encontrado no CSV.` | O CSV pode conter apenas linhas vazias. |
| `Aviso: N item(ns) vazio(s) ou inválido(s) foram ignorados.` | Algumas entradas do arquivo não tinham nenhum dado aproveitável ou não eram objetos válidos. Os demais registros foram incluídos normalmente. |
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

A suíte tem **64 testes** cobrindo:

- leitura de JSON nativo do Bitwarden (logins, notas seguras, cartões, identidades, chaves SSH e campos personalizados), JSON genérico e JSON criptografado;
- leitura de CSV nativo (incluindo linhas que não são login), CSV simples com `;`, tabulação, BOM, `cp1252` e linhas inválidas;
- geração do PDF compacto em duas colunas, sem capa/índice e com visual apenas em tons de cinza;
- distribuição equilibrada na última página, altura das observações conforme o conteúdo e continuação de observações/detalhes longos entre colunas e páginas;
- quebra de senhas, e-mails, nomes e chaves longas sem perda de texto;
- metadados, permissões restritas e substituição de caracteres sem suporte;
- CLI: saída padrão sem senhas, modo `--quiet`, título personalizado e códigos de erro.

O workflow [`tests.yml`](.github/workflows/tests.yml) roda a suíte automaticamente no GitHub Actions a cada push, em Python 3.10, 3.11, 3.12 e 3.13.

Estrutura do projeto:

```text
bitwarden-pdf-exporter/
├── bitwarden_pdf.py            # script principal (leitura + geração do PDF + CLI)
├── assets/
│   └── fonts/                  # DejaVu Sans, DejaVu Sans Bold, DejaVu Sans Mono + licença
├── docs/
│   └── preview.png             # prévia usada no README (dados fictícios)
├── examples/                   # arquivos de exemplo fictícios (JSON e CSV)
├── tests/
│   ├── test_parsers.py
│   └── test_pdf.py
├── .github/workflows/tests.yml # integração contínua (pytest no GitHub Actions)
├── requirements.txt            # dependência de execução (reportlab)
├── requirements-dev.txt        # dependências de desenvolvimento/testes
├── pyproject.toml              # configuração do pytest
├── LICENSE
└── README.md
```

## Limitações

- **Não descriptografa** exportações JSON protegidas por senha do Bitwarden.
- Inclui os campos mapeados de logins, notas seguras, cartões, identidades, chaves SSH e campos personalizados. **Sites/URIs, códigos TOTP, anexos e preferências internas** (como `reprompt` ou favoritos) não entram no PDF.
- No CSV nativo, cartões, identidades e chaves SSH entram apenas com os dados presentes nas colunas do CSV (nome, observações etc.); para os detalhes completos desses tipos, exporte em **JSON**.
- O PDF **não é criptografado nem protegido por senha**.
- Caracteres sem suporte nas fontes DejaVu (como emojis) são exibidos como `[U+XXXX]` — por exemplo, `🔐` vira `[U+1F510]` — e o terminal mostra um aviso com a quantidade de substituições. O texto comum em português, acentos, cifrões e símbolos típicos de senha são suportados. Se sua senha tiver emojis, confira o PDF e prefira manter a versão original no Bitwarden.
- A ordem dos registros é a mesma do arquivo de exportação; duplicatas não são removidas.
- Layout pensado para **A4 retrato**, em duas colunas e apenas tons de cinza; não há interface gráfica.

## Licença

Código distribuído sob a licença **MIT** — veja [`LICENSE`](LICENSE).

As fontes em [`assets/fonts/`](assets/fonts/) são da família **DejaVu** e seguem a licença Bitstream Vera / DejaVu (veja [`assets/fonts/LICENSE-DejaVu.txt`](assets/fonts/LICENSE-DejaVu.txt)).

---

Projeto não oficial, sem vínculo com a **Bitwarden, Inc.** “Bitwarden” é marca de seu respectivo titular, usada aqui apenas para indicar compatibilidade com o formato de exportação.
