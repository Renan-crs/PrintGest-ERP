# Guia de integração — logos e ícones do PrintGest

Fonte única de marca no repositório: `desktop/printgest/ui/assets/`.
Este guia diz qual arquivo usar onde — e, principalmente, onde **não** usar.
Decisão vigente (0.6.29): os logos/ícones existentes ficam como estão; o
ícone escuro da estação vale **somente** para o executável do desktop dela
(atalho, barra de tarefas, Explorer, janela do app e entrada de desinstalador).

## Cores oficiais

| Cor | Uso |
|---|---|
| `#1166D6` | Azul do produto (ícone do servidor, ponto central do símbolo) |
| `#0F1B2D` | Navy (tile da estação, traço do símbolo) |
| `#FFFFFF` | Glifo sobre tile azul; fundos |

## Inventário de assets

| Arquivo | Arte | Uso no produto | Derivados |
|---|---|---|---|
| `printgest-icone.svg` | Tile azul `#1166D6` + mira branca | Ícone de janela do **servidor** (`ui/widgets.py: icone_printgest()`, modo não-estação) | `printgest.ico` via `desktop/tools/gerar_ico.py` |
| `printgest.ico` | Raster 16–256px do anterior | `SetupIconFile` dos **dois** setups; ícone embutido do `PrintGest.exe` do servidor (padrão do spec) | — |
| `printgest-estacao-icone.svg` | Tile escuro `#0F1B2D` (sem glifo, como entregue) | Ícone de janela da **estação** (`icone_printgest()` em modo estação) | `printgest-estacao.ico` via `gerar_ico.py` |
| `printgest-estacao.ico` | Raster 16–256px do anterior | **Só** o ícone embutido no `PrintGest.exe` da estação (build por papel via `PRINTGEST_ICONE_DESKTOP`). **Nunca** no `SetupIconFile` | — |
| `printgest-simbolo.svg` | Mira navy `#0F1B2D`, ponto azul `#1166D6` | Marca nas telas (ativação/conexão/login, `widgets.marca_printgest()`); há fallback desenhado em código se o plugin SVG faltar | — |
| `printgest-logo-horizontal.svg` | Logotipo horizontal | README e materiais horizontais | — |
| `printgest-logo-mono.svg` | Logotipo monocromático | Reservado (documentos/uso futuro) | — |
| `printgest-logo-negativo.svg` | Logotipo sobre fundo escuro | Reservado (fundos escuros) | — |

## Ícone por papel — quem mostra o quê

| Superfície | Servidor | Estação |
|---|---|---|
| Ícone do setup (Explorer/janela do instalador) | `printgest.ico` (azul) | `printgest.ico` (azul) — igual |
| `PrintGest.exe`: atalho, Explorer, barra de tarefas | Azul embutido | **Escuro embutido** |
| Janela do app em execução (`setWindowIcon`) | SVG azul | SVG escuro |
| Entrada "Aplicativos" (desinstalador) | Ícone do exe (azul) | Ícone do exe (escuro) |
| Telas internas (login, ativação, conexão) | Símbolo `printgest-simbolo.svg` | Idêntico ao servidor |

O build por papel é do empacotar (`scripts/empacotar.ps1`, builds do desktop
com `PRINTGEST_ICONE_DESKTOP` + `/DDistPrintGest` no ISCC); o spec
(`installer/printgest.spec`) usa o `.ico` do servidor como padrão.

## Como regenerar os `.ico`

```powershell
desktop\.venv\Scripts\python.exe desktop\tools\gerar_ico.py
```

Rasteriza **os dois** SVGs com o próprio Qt (mesma renderização do app) nos
tamanhos 16/24/32/48/64/128/256 e empacota com Pillow (só build). Rode sempre
que trocar um SVG de ícone — e confira o resultado no commit.

## Regras

1. **Não recolora nem redesenhe** os arquivos oficiais; versão nova entra
   como arquivo novo em `assets/` (nome ASCII, sem acentos — Inno/PyInstaller
   são sensíveis a caminho com `ç`).
2. **Setup é sempre azul** (`SetupIconFile=printgest.ico` fixo no `.iss`).
   O ícone escuro aparece apenas dentro do executável da estação.
3. **Manter proporção e cantos transparentes**; nada de fundo branco atrás
   do tile. Não esticar para caber em slot retangular — use o símbolo ou o
   logo horizontal conforme o espaço.
4. **Fundos:** logo negativo só sobre fundo escuro/navy; mono sobre superfícies
   claras/douradas conforme o material; em foto, prefira o tile do ícone.
5. **Versões do repo são as limpas**: os arquivos entregues em
   `Downloads/printgest_logo/` trazem metadados C2PA embutidos (arte
   idêntica). Os SVGs do repo não têm esses metadados — ao re-exportar,
   remova o bloco `<metadata>` antes de commitar.
6. Tamanho mínimo legível: símbolo a partir de ~20px; ícone de app é
   fornecido já rasterizado em todos os tamanhos do Windows.

## Verificação pós-build

Os ícones embutidos podem ser conferidos extraindo o ícone associado:

```powershell
Add-Type -AssemblyName System.Drawing
[System.Drawing.Icon]::ExtractAssociatedIcon("build\dist-estacao\PrintGest\PrintGest.exe")
[System.Drawing.Icon]::ExtractAssociatedIcon("dist_installer\PrintGest-Estacao-Setup-<versao>.exe")
```

Esperado: setups dos dois papéis com o **mesmo** ícone (azul); executivos do
desktop **diferentes** entre papéis (azul × escuro).

## Nova variante de ícone (passo a passo)

1. Coloque o SVG em `desktop/printgest/ui/assets/` com nome ASCII.
2. Gere o `.ico` correspondente (estenda `PARES` em `desktop/tools/gerar_ico.py`
   e rode o script).
3. Aponte o consumo: spec via `PRINTGEST_ICONE_DESKTOP` (exe por papel) ou
   `SetupIconFile` (setup) — **nunca os dois por acidente**.
4. Build completo (`scripts/empacotar.ps1 -Modo ambos`) e conferência dos
   ícones extraídos conforme acima.
