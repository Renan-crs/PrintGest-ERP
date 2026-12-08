# Atualização segura do instalador (PRD v3.3)

## Regra

> Ao instalar uma versão mais nova, o **PrintGest API deve ser encerrado** para
> a nova instalação. **Nunca perder dados de clientes.**

## Implementação (`installer/PrintGest.iss`)

1. **`PrepareToInstall`** (função no `[Code]`) roda **antes** de copiar
   qualquer arquivo. Se já existir `PrintGest.exe` na pasta de destino:
   - Primeira instalação: não há arquivo anterior, nada é encerrado.
   - O **desktop é encerrado primeiro** (`PrintGest.exe`), **depois a API**
     (`PrintGestAPI.exe`). A ordem importa: enquanto o desktop estiver vivo,
     o watchdog interno (QTimer de 30 s) reanimaria o daemon recém-encerrado
     e a porta voltaria a ficar ocupada.
   - O `taskkill` usa lista de argumentos curta e `ewWaitUntilTerminated`; não
     usa `shell` nem apaga arquivos.

   > **A atualização ABORTA em vez de seguir com o binário quebrado.**
   > `EncerrarProcesso` e `AguardarPortaLiberada` devolvem sucesso/falha e o
   > `PrepareToInstall` devolve uma **mensagem de erro** (que o Inno Setup
   > mostra ao usuário) quando:
   > - o `taskkill` falha (ex.: *Access denied* por antivírus) — antes o código
   >   de saída era registrado no log e a instalação prosseguia sobrescrevendo
   >   binários ainda em uso;
   > - a porta do daemon (`PRINTGEST_API_PORT` do `.env`, padrão 8765)
   >   continua ocupada depois de 10 s de espera — o novo `PrintGestAPI.exe`
   >   subiria com *Address already in use* e a máquina ficaria sem API.

2. **`[Files]` com `Excludes`**: o pacote **nunca** contém `.env`, `.env.*`,
   `*.dat` (cofres `licenca.dat`/`integracoes.dat`), `*.dump`, `*.log`,
   `backups\*` ou `logs\*`. Assim uma atualização não pode sobrescrever a
   identidade do tenant, as credenciais cifradas nem os backups.

3. **`Flags: ignoreversion`** preserva arquivos idênticos.

4. **`[UninstallDelete]`**: removidos apenas os logs. A linha que apagava
   `{app}\PrintGestAPI` inteiro foi **retirada** — ela destruía o `.env` e os
   cofres na desinstalação. O Inno Setup remove somente os arquivos que ele
   próprio instalou; arquivos criados em runtime permanecem.

5. **LEIA-ME coerente com o template** (`scripts/empacotar.ps1`): o texto do
   login do administrador é **derivado** de
   `PRINTGEST_ADMIN_INICIAL_PRIMEIRO_ACESSO` no `.env` realmente embutido.
   Com `true`, o manual diz que o sistema pede a senha na primeira tela (não
   existe senha de fábrica); com `false` (ou ausente), diz a senha de fábrica
   `admin123`. Antes o texto era fixo e podia divergir do pacote — o usuário
   final ficava sem caminho de login.

## Validação automatizada

```
powershell -ExecutionPolicy Bypass -File scripts\validar_regra_instalador.ps1
```

O script falha se: `PrepareToInstall` sumir, o `taskkill` da API for removido,
o **abortar a atualização** for removido, a ordem desktop→API for invertida, o
`[Code]` **não compilar**, os `Excludes` deixarem de proteger dados, a exclusão
da pasta de dados voltar a aparecer, ou o **LEIA-ME** deixar de acompanhar o
template.

Quando o **ISCC** (Inno Setup 6) está na máquina, o validador também compila o
trecho `[Code]` — assim um erro de Pascal Script aparece aqui, e não só no
build do pacote.

O comando roda no CI (job **Build Installers**, `windows-latest`).

## Sequência segura de atualização

1. Fazer backup manual em `Configurações > Backup` (ou garantir o dump diário).
2. Executar o instalador da versão nova (ele encerra API/desktop; se não puder
   encerrar, ele **cancela** em vez de deixar a máquina sem API).
3. `alembic upgrade head` é aplicado no startup da API (`PRINTGEST_AUTO_MIGRATE`);
   as migrations são aditivas e idempotentes.
4. Reabrir o PrintGest — sessão, tenant, licença e dados permanecem.
