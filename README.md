# Renomeador de Declarações 

Sistema desktop desenvolvido em Python para automatização do fluxo de digitalização e renomeação de documentos em cartório.

## Como o programa é organizado

Uma tela só, organizada por **tipo de documento**:

- **Barra lateral:** Nascimento, Óbito, Natimorto, Procurações e Outros documentos, com o status de cada um (pronto ou sem pasta) e o próximo número.
- **Cartão do tipo:** pasta, regra de nome e numeração.
- **Digitalizar (F7):** digitaliza para o tipo selecionado usando o perfil dele (cor, resolução, papel, frente e verso). O perfil é ajustado em "Ajustar" e fica salvo por tipo.
- **Atividade:** tudo o que foi renomeado, digitalizado ou lido, de todos os tipos, com filtro, "Só revisar", busca, correção de nome com dois cliques e desfazer (Ctrl+Z). Vem do `historico.csv`, então continua disponível ao reabrir o programa.

## Funcionalidades

- **Declarações** — cada digitalização recebe o próximo `imageNNNNNN`; renomeação em lote dos arquivos que já estão na pasta; descarte de escaneamento errado com retorno da numeração.
- **Procurações nomeadas pelo conteúdo** — pública: `Procuração pública <outorgante>`; particular de veículo: `Procuração referente ao veículo de placa <placa>`; demais particulares: `Procuração particular <outorgante>`; o que não for identificado fica como `Procuração - revisar <data>` e aparece destacado na atividade.
- **Outros documentos** — digitalização avulsa com data e hora no nome ou nome digitado.
- **Scanner** — Brother DS-940DW via WIA; modo de cor corrigido; papéis maiores que A4 (Ofício, Legal, máximo) com corte da borda preenchida; ajuste ao A4; remoção de versos em branco; o scanner fica livre para outros programas quando não está digitalizando.
- **Interface animada**, temas claro e escuro, instância única e tamanho de janela lembrado.

## Atalhos

| Tecla | Ação |
|---|---|
| F7 | Digitalizar para o tipo selecionado |
| Ctrl+1 a Ctrl+5 | Selecionar o tipo de documento |
| F2 | Detectar a numeração da pasta |
| Ctrl+O | Escolher a pasta do tipo selecionado |
| Ctrl+F | Buscar na atividade |
| Ctrl+Z | Desfazer a última renomeação |
| Delete | Descartar o arquivo selecionado na atividade (vai para a subpasta Descartados) |
| Ctrl+, | Configurações |
| F1 | Lista de atalhos |

## Estrutura

```
main.py                  ponto de entrada (instância única)
cartorio/
  tipos.py               tipos de documento, perfil de digitalização e pausa por tipo
  historico.py           registro em CSV (fonte da atividade), corrigir e desfazer
  procuracao.py          classificação e nome das procurações e fila de leitura
  ocr.py                 leitura de texto (PDF, OCR do Windows, Tesseract)
  scanner.py             WIA via PowerShell, modo de cor, papel, bordas, PDF
  renomeador.py          caminhos ignorados temporariamente (desfazer e descartar)
  config.py, arquivos.py, tema.py, constantes.py, instancia.py, logo_data.py
  ui/
    app.py               janela principal
    barra_tipos.py       barra lateral de tipos
    aba_declaracao.py    cartão das declarações
    aba_procuracao.py    cartões de Procurações e Outros documentos
    digitalizar.py       painel Digitalizar e janela de perfil
    atividade.py         lista de atividade
    anim.py, widgets.py  animação e componentes
assets/                  logo vetorizada (SVG e PNG) e fontes
```

Arquivos gerados ao lado do `main.py`: `cartorio_config.json`, `scanner_presets.json`, `historico.csv` e `erros.log`.

## Leitura de procurações (OCR)

O texto é lido no próprio computador, sem enviar nada para a internet:

1. PDF com texto digital: lido direto.
2. PDF escaneado ou imagem: OCR do Windows 10/11 (já vem no sistema). Requer o idioma Português (Brasil) instalado em Configurações > Hora e idioma > Idioma.
3. Se o Tesseract estiver instalado (com o idioma `por`), é usado como reserva.

### Como a procuração é classificada

Cada documento soma pontos de indícios; o resultado e os principais indícios aparecem no detalhe da atividade.

- **Pública:** "escritura pública", "Saibam quantos", "traslado", "certifico", livro e folha, "perante mim", "compareceu", "me foi dito", "lidos e achados conforme", "dou fé", cabeçalho do tabelionato no topo da folha e papel de segurança (fundo com desenho de fundo, detectado pela textura da folha).
- **Particular:** "instrumento particular", "procuração particular", "ad judicia", texto em primeira pessoa ("Eu, ...", "nomeio e constituo", "meu procurador"), linhas para assinatura.
- **Carimbo de reconhecimento de firma:** o carimbo do tabelionato numa particular é separado do corpo do texto, para que o nome do cartório e seus dizeres não transformem a particular em pública.
- **Negações:** "revoga a procuração particular anterior" e semelhantes não contam como particular.
- **Placa:** formatos antigo (ABC-1234) e Mercosul (ABC1D23), com correção de letras e números trocados pelo OCR (O/0, I/1, S/5, B/8). Ganha pontos o que vem logo após "placa" ou perto de "veículo", "chassi", "Renavam", "marca/modelo"; é descartado o que vem após CPF, CEP, lei, provimento, processo, livro, folha, selo etc.
- **Mais de uma placa:** `Procuração referente aos veículos de placas ABC1234 e DEF5G67`.
- **Procuração de veículo sem placa legível:** vai para `Procuração - revisar <data>`, em vez de usar o nome do outorgante.

## Tipografia e abertura

- Fontes **IBM Plex Sans** e **IBM Plex Mono** em `assets/fonts` (licença SIL OFL 1.1, em `assets/fonts/OFL.txt`). São carregadas apenas pelo app, sem instalar nada no Windows; se faltarem, o app usa Segoe UI e Consolas.
- A tela de abertura é desenhada pelo próprio app nas cores da marca. Para usar uma foto como fundo, coloque-a em `assets/splash.jpg` (ou `.png`); ela é recortada para preencher a tela e escurecida para manter o texto legível.

## Logo

`assets/logo.svg` e `assets/logo_escuro.svg` são a logo vetorizada (escalável sem perda). O app embute versões PNG em alta resolução geradas a partir delas.

## Requisitos

- Windows 10/11
- Python 3.11+
- Driver Brother DS-940DW instalado

## Instalação

Execute `instalar_cartorio.bat` para instalar o Python e todas as dependências automaticamente.

Ou instale manualmente:

```bash
pip install Pillow pypdfium2
```

## Uso

```bash
python main.py
```

## Desenvolvido por

Wesley Lucas Assunção — Análise e Desenvolvimento de Sistemas (UNIP)  
Atividade de extensão universitária — 2025
