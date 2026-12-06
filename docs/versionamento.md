# Versionamento do PrintGest ERP

Política oficial de versão do produto, baseada no
**[SemVer 2.0.0](https://semver.org/lang/pt-BR/)**.

> Versão do formato: `MAIOR.MENOR.CORRECAO[-PRÉ-RELEASE][+BUILD]`
> Exemplo: `0.6.0`, `1.0.0-rc.1`.

---

## 1. Resumo (a regra em 30 segundos)

| Situação | Incremento | Exemplo |
|---|---|---|
| Mudança que **quebra** o contrato (API, instalador, dados) | `MAIOR` | `0.6.0` → `1.0.0` |
| Funcionalidade nova | `MENOR` | `0.6.0` → `0.7.0` |
| Correção de defeito (sem funcionalidade nova) | `CORRECAO` | `0.6.0` → `0.6.1` |

**Regra da tag (obrigatória):**

```
tag do GitHub = "v" + versão do app
```

`0.6.0` → tag `v0.6.0`. **Nunca** mais uma tag diferente da versão do app
(foi o que aconteceu com `v0.5.58`/`v0.5.59`/`v0.5.60` para o app `0.5.57`).

---

## 2. O que cada número significa

### `MAIOR` — mudança incompatível

Sobe quando algo **quebra** quem já usa o produto:

- contrato da API local (`/v1/...`) muda de forma incompatível;
- o instalador deixa de atualizar por cima da versão anterior (mudou o
  `AppId`, o modo de instalação ou o layout das pastas);
- um formato de dado persistido muda e **não** há migração automática;
- uma configuração existente deixa de ser lida.

Enquanto o primeiro número for `0` (ver §3), essa garantia é "melhor
esforço": as correções da matriz às 9×9 não levam a um `1.0.0` automático.

### `MENOR` — funcionalidade nova

Sobe quando o usuário passa a poder **fazer algo que não podia**:

- nova tela, novo comando, novo atalho;
- nova opção de configuração;
- nova capacidade de um módulo existente (ex.: o tutorial do Product Tour).

O que **não** é `MENOR`: corrigir um texto, ajustar layout, performance,
refatoração interna, correção de defeito.

### `CORRECAO` — defeito corrigido

Sobe quando o comportamento esperado muda para o certo, sem abrir nada
novo: erro de tela, cálculo, preço, instalação, atualização.

### Pré-release (`-rc.1`, `-beta.2`)

Versão de teste — **não vai para produção** e não notifica o desktop:

```bash
0.7.0-rc.1   # candidata da 0.7.0
0.7.0-beta.2  # beta aberta
```

A pré-release é sempre **menor** que a versão estável correspondente
(`0.7.0-rc.1` < `0.7.0`) e carrega a marcação `pre-release`/`beta` no
manifesto `latest.json` — o desktop **não** notifica essas versões
(ver `desktop/printgest/core/atualizacao.py`).

### Build (`+20261205`)

Metadado de build. Não altera a precedência (para o SemVer, `1.0.0+a` e
`1.0.0+b` têm a mesma precedência) e **não** é usado no PrintGest — existe
para compatibilidade com a especificação.

---

## 3. Antes do `1.0.0`

O PrintGest ainda está em `0.x.y`. Isso significa:

- **A API pública pode mudar dentro do `0.x`** sem aviso de `MAIOR` — por
  isso toda mudança de endpoint no `0.x` precisa estar no `CHANGELOG`.
- O `MENOR` continua sendo o incremento de funcionalidade (é ele que carrega
  o Product Tour, as telas novas e os novos módulos).
- O `1.0.0` é o marco de "API estável": a partir dele, toda quebra de
  contrato exige `MAIOR`.

---

## 4. Onde a versão mora (e por que ela é repetida)

A versão aparece em **4 arquivos + 1 tag**. Todas precisam dizer a mesma
coisa — `scripts/validar_versao.py` confere isso a cada push:

| # | Arquivo | Declaração | Papel |
|---|---|---|---|
| 1 | `desktop/printgest/__init__.py` | `__version__ = "0.6.1"` | **FONTE CANÔNICA** — o build (`scripts/empacotar.ps1`) lê daqui |
| 2 | `backend/app/core/config.py` | `version: str = "0.6.1"` | versão do serviço local (endpoint `/health`) |
| 3 | `installer/PrintGest.iss` | `#define VersaoApp "0.6.1"` | *fallback* — o build sobrescreve com `/DVersaoApp=` |
| 4 | `CHANGELOG.md` | `## [0.6.1] - 2026-12-06` | histórico da release |
| 5 | tag do GitHub | `v0.6.1` | release e URL de download |

O item 3 é um *fallback*: `scripts/empacotar.ps1` sempre injeta
`/DVersaoApp=<versão canônica>`. Mesmo assim, ele fica atualizado para que
o `.iss` compilado fora do script (ou aberto no Inno Setup IDE) nunca gerar
um instalador com versão errada.

> **Por que não existe um arquivo único de versão?**
> O desktop e o backend são empacotados **separadamente** (dois `.exe`), e o
> `config.py` do backend é importado em runtime por um `.py` congelado. Uma
> constante única exigiria ler arquivo em disco na inicialização — o que
> quebra em execução congelada e em instalação portable. A repetição é
> deliberada; a **validação automática** é que garante a coerência.

---

## 5. O `CHANGELOG.md`

Formato [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/), seções
em ordem **decrescente** (mais recente primeiro):

```markdown
## [0.6.0] - 2026-12-05 — Product Tour (F0) e versionamento SemVer

### Adicionado
- ...

### Corrigido
- ...

### Validação
Backend: 729 passed. Desktop: 650 passed, 4 xfailed.
```

Regras:

- a data é a da **publicação** (não a do commit);
- toda alteração perceptível pelo usuário entra no changelog;
- correções com impacto em dados/escopo listam **o que** estava errado, não
  só "corrigido";
- a seção `### Validação` traz o resultado dos testes da release.

---

## 6. Checklist de release

```bash
# 1) Escolha o incremento
python scripts/validar_versao.py --bump minor     # imprime a próxima versão

# 2) Atualize as 4 fontes
#    desktop/printgest/__init__.py
#    backend/app/core/config.py
#    installer/PrintGest.iss
#    CHANGELOG.md  (nova seção no topo)

# 3) Valide (falha com código 1 se algo estiver inconsistente)
python scripts/validar_versao.py

# 4) Teste
python -m pytest backend/tests -q
cd desktop && .\.venv\Scripts\python.exe -m pytest -q

# 5) Build (a tag do manifesto acompanha a versão)
powershell -ExecutionPolicy Bypass -File scripts\empacotar.ps1 -Tag v0.6.0

# 6) Publique
git tag -a v0.6.0 -m "PrintGest 0.6.0"
git push origin main --tags
gh release create v0.6.0 dist_installer\PrintGest-Setup-0.6.0.exe `
    dist_installer\latest.json --title "PrintGest 0.6.0" --latest

# 7) Confirme
python scripts/validar_versao.py --exigir-tag --exigir-head
```

> **Por que `--exigir-head` só no release?** Depois de publicar a `v0.6.0` o
> `main` continua recebendo commits: a tag é antiga por definição. Se a
> checagem de push exigisse que a tag "alcançasse" o HEAD, o CI ficaria
> vermelho a cada commit seguinte ao release. A exigência de que a tag aponte
> para o HEAD é uma checagem de **release**, não de push.

**Regras de ouro do release:**

1. A tag é `v` + a versão do app. Sem exceção.
2. O instalador publicado tem o nome da versão: `PrintGest-Setup-<versão>.exe`.
3. `latest.json` sempre leva `"tipo": "release"` (pre-releases levam
   `beta`/`alpha` — e aí o desktop **não** notifica).
4. O SHA-256 do manifesto precisa bater com o do arquivo publicado
   (conferir baixando o asset, não lendo o arquivo local).
5. A versão **nunca** volta atrás: `0.6.0` não pode virar `0.5.58`.

---

## 7. Validação automática (CI)

`.github/workflows/versao.yml` roda a cada push/PR na `main` e a cada push de
tag `v*`:

- as 4 fontes dizem a mesma versão;
- a versão é SemVer válido (sem `0` à esquerda, sem `v` dentro do arquivo);
- o `CHANGELOG.md` tem a seção da versão;
- a tag `v<versão>` existe (e, **no push da tag**, aponta para o mesmo commit
  do `HEAD`);
- **nenhuma outra tag representa a mesma versão** (a regra que impede a
  colisão `v0.5.58/59/60` ↔ app `0.5.57`);
- a versão não regrediu em relação à maior tag existente.

Localmente, o mesmo script:

```bash
python scripts/validar_versao.py                # arquivos + changelog + tag
python scripts/validar_versao.py --exigir-tag   # exige a tag vX
python scripts/validar_versao.py --exigir-head  # a tag tem de apontar para o HEAD
python scripts/validar_versao.py --tag v0.6.0   # confere uma tag específica
```

A lógica SemVer mora em `shared/versao.py` (compartilhada entre desktop,
backend e scripts) — é o mesmo padrão de `shared/cnpj.py`.

---

## 8. Referência

- SemVer 2.0.0 (pt-BR): https://semver.org/lang/pt-BR/
- Keep a Changelog: https://keepachangelog.com/pt-BR/1.1.0/
- Código-fonte da regra: `shared/versao.py`
- Script de validação: `scripts/validar_versao.py`
- CI: `.github/workflows/versao.yml`
