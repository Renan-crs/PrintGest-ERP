# Empacota o PrintGest ERP em instaladores Inno Setup POR PAPEL (com
# desinstalador): PrintGest-Servidor-Setup-*.exe e PrintGest-Estacao-Setup-*.exe,
# compilados do mesmo PrintGest.iss com /DModoInstalacao=servidor|estacao.
#   - Servidor: desktop + Local API Service + PostgreSQL embarcado; grava o
#     .env do servidor, abre a porta no firewall e cria o autostart.
#   - Estacao:  so o desktop; o assistente pede o endereco do servidor e
#     grava PRINTGEST_API_URL / PRINTGEST_MODO_ESTACAO. Nenhum daemon/PG viaja.
# -Modo unico (legado/dev) volta ao setup unico com wizard de escolha.
#   powershell -ExecutionPolicy Bypass -File scripts\empacotar.ps1
#
# Assinatura digital (opcional - exige certificado de code signing):
#   ... -Assinar <thumbprint-ou-arquivo.pfx>  (senha em PRINTGEST_SIGN_SENHA)
#
# Requisitos: venvs de backend/desktop com PyInstaller e Inno Setup 6.

param(
    [string]$Saida = "dist_installer",
    # Thumbprint do certificado em Cert:\CurrentUser\My OU caminho de um .pfx.
    # Vazio = nao assina (o Windows pode mostrar SmartScreen no Setup).
    [string]$Assinar = "",
    # Quais instaladores gerar: ambos (padrao, separados por papel), um so
    # (servidor/estacao) ou o legado "unico" com wizard de escolha.
    [ValidateSet("ambos", "servidor", "estacao", "unico")]
    [string]$Modo = "ambos",
    # Tag do GitHub Release onde o instalador sera publicado (vai no manifesto
    # `latest.json`, que e o que o desktop usa para BAIXAR o .exe).
    # Padrao: "v<versao do app>". Informe a tag real quando ela NAO acompanha
    # a versao do app (ex.: tags v0.5.57/v0.5.58/v0.5.59 ja existem no repo
    # -> usar -Tag v0.5.60 para a versao do app 0.5.57).
    [string]$Tag = "",
    # Tipo do manifesto `latest.json`: beta/alpha NAO notificam o desktop
    # (desktop/printgest/core/atualizacao.py). Use -Tipo beta em piloto.
    [ValidateSet("release", "beta", "alpha")]
    [string]$Tipo = "release",
    # Sufixo SemVer de pré-release do build (ex.: "beta.1" -> 0.6.35-beta.1),
    # https://semver.org §9. Entra na versão embutida no exe, no nome do Setup e
    # no manifesto; os arquivos-fonte mantêm o núcleo numérico (validado pelo
    # validar_versao). A tag do release deve ser v<núcleo>-<sufixo>.
    [string]$PreRelease = ""
)

$ErrorActionPreference = "Stop"

$raiz      = Split-Path -Parent $PSScriptRoot
$build     = Join-Path $raiz "build"
$dist      = Join-Path $build "dist"
$pacote    = Join-Path $build "pacote"
$installer = Join-Path $raiz "installer"
$pyApi     = Join-Path $raiz "backend\.venv\Scripts\pyinstaller.exe"
$pyDesktop = Join-Path $raiz "desktop\.venv\Scripts\pyinstaller.exe"
# ISCC: PRINTGEST_ISCC explicito, instalacao por usuario (LOCALAPPDATA) ou
# chocolatey/Program Files (CI, AUD-07).
$iscc = $env:PRINTGEST_ISCC
if (-not $iscc -or -not (Test-Path $iscc)) {
    foreach ($candidato in @(
        (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
        (Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe"),
        (Join-Path $env:ProgramFiles "Inno Setup 6\ISCC.exe")
    )) { if (Test-Path $candidato) { $iscc = $candidato; break } }
}

$sufixo = ""  # sufixo livre do nome do Setup (vazio nos builds atuais)

foreach ($ferramenta in @($pyDesktop, $pyApi, $iscc)) { if (-not (Test-Path $ferramenta)) { throw "Ferramenta nao encontrada: $ferramenta" } }

# Versao do pacote sai do proprio desktop (fonte unica da verdade).
$versao = (Select-String -Path (Join-Path $raiz "desktop\printgest\__init__.py") `
    -Pattern '__version__ = "([^"]+)"').Matches[0].Groups[1].Value
if ($PreRelease -ne "" -and $Tipo -eq "release") {
    throw "-PreRelease '$PreRelease' exige -Tipo beta/alpha: release e a versao final (SemVer)."
}
# SemVer: X.Y.Z-<pre> no artefato; o núcleo numérico fica nos fontes.
$versaoComSufixo = if ($PreRelease -ne "") { "$versao-$PreRelease" } else { $versao }
if ($Tag -eq "") { $Tag = "v$versaoComSufixo" }
$modosEfetivos = if ($Modo -eq "ambos") { @("servidor", "estacao") } elseif ($Modo -eq "unico") { @("") } else { @($Modo) }
Write-Host "== PrintGest ERP $versaoComSufixo (instaladores: $($modosEfetivos -join ', ')) =="

# ------------------------------------------- 0) .env da instalacao (validado
# ANTES de qualquer build: um contrato c sem api_key nao pode gastar 4 min de
# PyInstaller para descobrir que o pacote nao pode ser gerado.
function Ler-Chave([string[]]$conteudo, [string]$chave) {
    foreach ($linha in $conteudo) {
        if ($linha -match ("^\s*" + $chave + "\s*=\s*(.*)\s*$")) { return $Matches[1] }
    }
    return ""
}

$linhas = $null
$databaseUrl = ""
$contrato = ""
$apiChave = ""
# Configuracao do servidor sempre e lida: o instalador unico a embute e so
# grava no disco quando o wizard escolher Servidor.
    # Fonte do .env: env.instalacao.neon ou env.instalacao.example
    $envNeon = Join-Path $installer "env.instalacao.neon"
    $envLocal = Join-Path $installer "env.instalacao"
    $envExemplo = Join-Path $installer "env.instalacao.example"
    
    $envBase = $envExemplo
    if (Test-Path $envLocal) {
        $conteudoLocal = Get-Content $envLocal -ErrorAction SilentlyContinue
        if ($conteudoLocal -and ($conteudoLocal -match "PRINTGEST_DATABASE_URL=")) {
            if ($conteudoLocal -notmatch "__NEON") {
                $envBase = $envLocal
            }
        }
    }
    if ($envBase -eq $envExemplo -and (Test-Path $envNeon)) {
        $envBase = $envNeon
    }
    
    if ($envBase -eq $envLocal) {
        Write-Host "  base do .env: env.instalacao (credenciais Neon reais)"
    } elseif ($envBase -eq $envNeon) {
        Write-Host "  base do .env: env.instalacao.neon (template Neon)"
    } else {
        Write-Host "  base do .env: env.instalacao.example (template publico)"
    }
    
    # Ler as chaves antes de filtrar
    $contrato = Ler-Chave (Get-Content $envBase) "PRINTGEST_REDGEST_CONTRATO"
    $apiChave = Ler-Chave (Get-Content $envBase) "PRINTGEST_REDGEST_API_KEY"
    
    # Instalador UNIVERSAL: o CNPJ/razao da gráfica NÃO vai no .env embutido —
    # o assistente de instalação pergunta e grava no .env da instalação.
    $linhas = @(Get-Content $envBase | Where-Object {
        $_ -notmatch '^\s*PRINTGEST_(PG_EMBARCADO|API_HOST|ENV|DATABASE_URL|EMPRESA_CNPJ|EMPRESA_RAZAO_SOCIAL|EMPRESA_FILIAL_NOME|REDGEST_API_KEY|ADMIN_INICIAL_PRIMEIRO_ACESSO|ADMIN_INICIAL_SENHA)\s*=' -and
        $_ -notmatch '^\s*#.*PRINTGEST_(PG_EMBARCADO|DATABASE_URL)'
    })
    
    # Extrair DATABASE_URL se existir (apenas o valor, sem o nome da variável)
    if (Test-Path $envBase) {
        $lines = Get-Content $envBase
        foreach ($line in $lines) {
            if ($line -match '^PRINTGEST_DATABASE_URL\s*=\s*(.+)$') {
                $databaseUrl = $Matches[1].Trim()
                break
            }
        }
    }
    
    # P0: a api_key NUNCA e embutida no template (o Setup e extraivel por
    # qualquer portador). Contrato C recebe a chave por instalacao apos o
    # install (linha no .env restrito ou cofre), pelo suporte.
    if ($contrato -eq "c" -and -not $apiChave) {
        Write-Host "  AVISO: Contrato C sem api_key na base - o pacote NAO a embute;"
        Write-Host "         o suporte deve provisiona-la por instalacao apos o install."
    }
    if ($apiChave) {
        Write-Host "  api_key presente na base: EXCLUIDA do template do pacote (P0) - nao embutir."
    } else {
        Write-Host "  api_key: ausente da base (Contrato B nao precisa)."
    }

# build\pacote recebe config-servidor.txt e LEIA-ME.txt (passos 3/4) e
# build\dist recebe os bundles: nenhum dos dois existe num checkout limpo
# (CI) e Set-Content nao cria diretorio - sem isto o empacotar quebrava no
# CI depois dos PyInstallers, so nao quebrava na maquina do dev.
foreach ($dir in @($build, $dist, $pacote)) {
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
}

# ------------------------------------------------------------ 1) limpeza
foreach ($alvo in @(
    (Join-Path $dist "PrintGest"), (Join-Path $dist "PrintGestAPI"),
    (Join-Path $build "dist-servidor\PrintGest"),
    (Join-Path $build "dist-estacao\PrintGest")
)) {
    if (Test-Path $alvo) { Remove-Item -Recurse -Force $alvo }
}

# ---------------------------------------------------- 2) desktop (PrintGest)
# Um build por PAPEL: o icone embutido no PrintGest.exe difere (servidor =
# printgest.ico; estacao = printgest-estacao.ico, 0.6.28) e cada setup leva
# o exe do seu papel via /DDistPrintGest no ISCC. Modo unico: build padrao.
$buildsDesktop = @()
if ($modosEfetivos -contains "servidor") {
    $buildsDesktop += @{ Modo = "servidor"; Icone = "printgest.ico"; Destino = (Join-Path $build "dist-servidor") }
}
if ($modosEfetivos -contains "estacao") {
    $buildsDesktop += @{ Modo = "estacao"; Icone = "printgest-estacao.ico"; Destino = (Join-Path $build "dist-estacao") }
}
if ($modosEfetivos -contains "") {
    $buildsDesktop += @{ Modo = ""; Icone = "printgest.ico"; Destino = $dist }
}
# Sufixo SemVer do build (gera e apaga o módulo lido por printgest/__init__.py).
$arquivoVersaoBuild = Join-Path $raiz "desktop\printgest\_versao_build.py"
$sufixoEmbutido = if ($PreRelease -ne "") { "-$PreRelease" } else { "" }
[System.IO.File]::WriteAllText(
    $arquivoVersaoBuild,
    "# GERADO por scripts\empacotar.ps1 - nao versionar (ver .gitignore).`r`nSUFIXO = `"$sufixoEmbutido`"`r`n",
    (New-Object System.Text.UTF8Encoding($false))
)
try {
    foreach ($bd in $buildsDesktop) {
        $rotuloBuild = if ($bd.Modo -eq "") { "unico" } else { $bd.Modo }
        Write-Host "[1/4] PyInstaller: PrintGest.exe (desktop $rotuloBuild, icone $($bd.Icone), versao $versaoComSufixo)..."
        $env:PRINTGEST_ICONE_DESKTOP = Join-Path $raiz "desktop\printgest\ui\assets\$($bd.Icone)"
        Push-Location $installer
        try {
            & $pyDesktop "printgest.spec" --clean --noconfirm --distpath (Join-Path $bd.Destino "") --workpath (Join-Path $build "work_desktop")
            if ($LASTEXITCODE -ne 0) { throw "PyInstaller falhou no desktop ($rotuloBuild)." }
        } finally { Pop-Location }
    }
} finally {
    Remove-Item Env:PRINTGEST_ICONE_DESKTOP -ErrorAction SilentlyContinue
    Remove-Item $arquivoVersaoBuild -ErrorAction SilentlyContinue
}

# ------------------------------------- 3) backend (presente no instalador unico)
Write-Host "[2/4] PyInstaller: PrintGestAPI.exe (backend)..."
Push-Location $installer
try {
    & $pyApi "printgestapi.spec" --clean --noconfirm --distpath (Join-Path $dist "") --workpath (Join-Path $build "work_api")
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller falhou no backend." }
} finally { Pop-Location }

# PostgreSQL local operacional (premissa PDV offline): o servidor embarca o
# PostgreSQL e sobe loopback; o Neon fica para backup/consolidacao. Instalacao
# NOVA nasce local; instalacao existente preserva o .env (migracao de dados e
# passo separado e explicito - nunca trocamos o banco por baixo do cliente).
$pgOrigem = Join-Path $raiz ".dev\postgres\pgsql"
$pgDestino = Join-Path $dist "postgres\pgsql"
if (-not (Test-Path (Join-Path $pgOrigem "bin\pg_ctl.exe"))) {
    throw "PostgreSQL embarcado nao encontrado em $pgOrigem - rode scripts\setup_postgres.ps1 antes do build."
}
if (Test-Path (Join-Path $dist "postgres")) { Remove-Item -Recurse -Force (Join-Path $dist "postgres") }
Copy-Item -Recurse -Force $pgOrigem $pgDestino
Write-Host "[3/4] PostgreSQL embarcado copiado para o pacote (offline-first)."

# .env da instalacao (chaves fixas impostas pelo build):
$forcadas = @{
    "PRINTGEST_PG_EMBARCADO" = "true"
    "PRINTGEST_API_HOST"     = "127.0.0.1"
    # AUD-01: instalacao empacotada e PRODUCAO (guard anti-defaults ativo);
    # "local" nao desliga mais a checagem. Primeiro acesso forcado: nao
    # existe senha de fabrica para anunciar nem para o template desligar.
    "PRINTGEST_ENV"          = "producao"
    "PRINTGEST_ADMIN_INICIAL_PRIMEIRO_ACESSO" = "true"
    "PRINTGEST_TLS"          = "true"
}
# Banco operacional local (loopback); credenciais do Neon NAO vao no template
# de instalacao nova (backup/consolidacao usam credenciais proprias por filial).
$dbUrlVar = "PRINTGEST_DATABASE_URL=postgresql+psycopg://printgest:printgest@127.0.0.1:5432/printgest"
$conteudo = @($dbUrlVar) + $linhas + @(
    "",
    "# Instalacao empacotada (gerado por scripts/empacotar.ps1)",
    "# Inquilino (PRINTGEST_EMPRESA_CNPJ) e gravado pelo assistente de",
    "# instalacao no .env desta pasta - instalador universal para todas",
    "# as graficas."
) + @($forcadas.GetEnumerator() | Sort-Object Name | ForEach-Object { "$($_.Key)=$($_.Value)" })

# Copia de desenvolvimento (fora do Setup: Excludes *.env) e TEMPLATE que o
# wizard so transforma em .env quando o operador escolher SERVIDOR.
$conteudo | Set-Content -Path (Join-Path $dist "PrintGestAPI\.env") -Encoding utf8
$conteudo | Set-Content -Path (Join-Path $pacote "config-servidor.txt") -Encoding utf8
Write-Host "[i] Template de credenciais: build\pacote\config-servidor.txt (gravado so no modo Servidor)."

# ------------------------------------------------------------- 4) LEIA-ME
# AUD-01: o admin SEMPRE nasce sem senha (primeiro acesso forcado acima);
# nao existe ramo com senha de fabrica para o LEIA-ME anunciar.
$blocoAdmin = @(
    '  3. Login do administrador: usuario "admin". O sistema pede a definicao da'
    '     senha na PRIMEIRA tela (primeiro acesso) - nao existe senha de fabrica.'
) -join [Environment]::NewLine

$leiaMe = @"
PrintGest ERP $versao — instaladores separados por papel

Use o instalador do SERVIDOR numa maquina por CNPJ/licenca e o de ESTACAO
nas demais. Naomisture: cada setup ja sabe o seu papel.

SERVIDOR (PrintGest-Servidor-Setup)
  1. Abra o PrintGest ERP. O servico local usa o PostgreSQL embarcado
     (operacional offline; Neon so backup/consolidacao) e pode levar alguns
     segundos na primeira execucao.
  2. A tela de ativacao pede a licenca emitida pelo RedGest (CNPJ + codigo).
$blocoAdmin
  4. As estacoes sao atendidas automaticamente: a API escuta em 0.0.0.0:8765
     e a porta e liberada no firewall do Windows a instalacao. O servico
     sobe sozinho no boot (tarefa agendada), sem abrir o desktop.
  5. Cadastre a equipe em Cadastro de Funcionarios; cada usuario define a
     propria senha no primeiro acesso (com o codigo entregue pela gerencia).

ESTACAO (PrintGest-Estacao-Setup)
  1. Informe o endereco do servidor, por exemplo 192.168.1.51:8765, e o
     certificado/PIN (pode ser trocado na tela Conectar ao Servidor).
  2. Faca login com um usuario criado no servidor. Nao ha ativacao local,
     nao ha daemon local e nenhuma credencial do banco e gravada nesta maquina.

ONDE FICAM AS COISAS
  - Programa:        {localappdata}\Programs\PrintGest
  - Log do servico:  ...\PrintGest\PrintGestAPI\logs\printgest-api.log
  - Modo escolhido:  ...\PrintGest\modo.txt (usado nas atualizacoes silenciosas)

DESINSTALACAO
  Use "Desinstalar PrintGest ERP" no menu Iniciar ou Aplicativos do Windows.
  A desinstalacao encerra os processos e remove o programa. Os dados do
  cliente ficam no Neon e NAO sao apagados.

Suporte: veja docs/empacotamento.md e docs/topologia_homologacao.md.
"@
$leiaMe | Set-Content -Path (Join-Path $pacote "LEIA-ME.txt") -Encoding utf8

# ------------------------------------------- 5) assinatura digital (opcional)
function Resolve-Signtool {
    $candidatos = Get-ChildItem "C:\Program Files (x86)\Windows Kits\10\bin" `
        -Recurse -Filter "signtool.exe" -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -match "\\x64\\" } |
        Sort-Object FullName -Descending
    if ($candidatos) { return $candidatos[0].FullName }
    throw "signtool.exe nao encontrado - instale o Windows SDK."
}

function Assinar-Exe([string]$exe, [string]$signtool, [string]$modo) {
    $carimbo = "http://timestamp.digicert.com"
    if ($env:PRINTGEST_SIGN_CARIMBO) { $carimbo = $env:PRINTGEST_SIGN_CARIMBO }
    $argumentos = @("sign", "/fd", "SHA256", "/tr", $carimbo, "/td", "SHA256")
    if (Test-Path $modo) {
        $argumentos += @("/f", $modo)
        if ($env:PRINTGEST_SIGN_SENHA) { $argumentos += @("/p", $env:PRINTGEST_SIGN_SENHA) }
    } else {
        $argumentos += @("/sha1", $modo)
    }
    & $signtool sign ($argumentos + @($exe))
    if ($LASTEXITCODE -ne 0) { throw "Falha ao assinar $exe" }
    & $signtool verify /pa $exe
    if ($LASTEXITCODE -ne 0) { throw "Assinatura de $exe nao verificou" }
    Write-Host "    assinado: $exe"
}

# Os exes precisam ser assinados ANTES do ISCC empacota-los no Setup.
if ($Assinar -ne "") {
    Write-Host "[+] Assinando os executaveis (signtool)..."
    $signtool = Resolve-Signtool
    $alvos = @(
        (Join-Path $dist "PrintGest\PrintGest.exe"),
        (Join-Path $dist "PrintGestAPI\PrintGestAPI.exe")
    )
    foreach ($exe in $alvos) { Assinar-Exe $exe $signtool $Assinar }
} else {
    Write-Host "[i] Sem assinatura digital (-Assinar <thumbprint-ou-.pfx> para assinar)."
    Write-Host "    O Windows pode avisar sobre o SmartScreen na primeira execucao do Setup."
}

# --------------------------------------------------- 6) instaladores Inno Setup
Write-Host "[4/4] Compilando os instaladores Inno Setup (separados por papel)..."
$saidaAbs = Join-Path $raiz $Saida
if (-not (Test-Path $saidaAbs)) { New-Item -ItemType Directory -Force -Path $saidaAbs | Out-Null }
foreach ($modoItem in $modosEfetivos) {
    $rotuloModo = if ($modoItem -eq "") { "" } else { $modoItem.Substring(0,1).ToUpper() + $modoItem.Substring(1) }
    $defines = @("/O$saidaAbs", "/DVersaoApp=$versaoComSufixo")
    if ($modoItem -ne "") { $defines += "/DModoInstalacao=$modoItem" }
    # Desktop do papel (icone embutido proprio, 0.6.28): staging do build.
    if ($modoItem -eq "servidor") { $defines += "/DDistPrintGest=..\build\dist-servidor\PrintGest" }
    elseif ($modoItem -eq "estacao") { $defines += "/DDistPrintGest=..\build\dist-estacao\PrintGest" }
    & $iscc $defines (Join-Path $installer "PrintGest.iss")
    if ($LASTEXITCODE -ne 0) { throw "ISCC falhou (modo '$modoItem')." }

    $setupUnico = Join-Path $saidaAbs "PrintGest-Setup-$versaoComSufixo$sufixo.exe"
    if (-not (Test-Path $setupUnico)) { throw "Setup nao encontrado em $setupUnico (verifique OutputBaseFilename do .iss)." }
    $nomeSetup = if ($modoItem -eq "") { "PrintGest-Setup-$versaoComSufixo$sufixo.exe" } else { "PrintGest-$rotuloModo-Setup-$versaoComSufixo$sufixo.exe" }
    $setup = Join-Path $saidaAbs $nomeSetup
    if ($setup -ne $setupUnico) { Move-Item -Force $setupUnico $setup }

    # O proprio Setup tambem e assinado (e o que dispara/dispensa o SmartScreen).
    if ($Assinar -ne "") {
        Assinar-Exe $setup $signtool $Assinar
    }

    # Manifesto do papel — asset da release para o aviso de nova versao no
    # desktop (apenas notifica; quem baixa e o instalador DO papel da maquina).
    $hashSetup = (Get-FileHash -Algorithm SHA256 -LiteralPath $setup).Hash.ToLowerInvariant()
    $notaModo = switch ($modoItem) {
        "servidor" { "Instalador do SERVIDOR (uma maquina por CNPJ/licenca) - dados do cliente preservados." }
        "estacao" { "Instalador da ESTACAO (so o desktop; sem daemon local) - dados da instalacao preservados." }
        default { "Instalador unico (Servidor ou Estacao escolhidos no wizard) - dados do cliente preservados." }
    }
    # O banner "Principais melhorias" mostra estas notas: prefira as da secao do
    # CHANGELOG da versao (o que realmente mudou) em vez da nota generica do papel.
    $notasChangelog = @()
    $arquivoChangelog = Join-Path $raiz "CHANGELOG.md"
    if (Test-Path $arquivoChangelog) {
        $dentro = $false
        foreach ($linhaCh in Get-Content $arquivoChangelog -Encoding UTF8) {
            if ($linhaCh -match '^##\s+\[') {
                if ($dentro) { break }
                $dentro = $linhaCh -match ('^##\s+\[' + [regex]::Escape($versao) + '\]')
                continue
            }
            if ($dentro -and $linhaCh -match '^\s*-\s+(.*\S)') {
                $notasChangelog += ($Matches[1] -replace '\*\*', '')
                if ($notasChangelog.Count -ge 3) { break }
            }
        }
    }
    $notasManifesto = if ($notasChangelog.Count -gt 0) { $notasChangelog } else { @($notaModo) }
    $manifesto = [ordered]@{
        versao = $versaoComSufixo
        # "release" = notifica o desktop; "beta"/"alpha" NAO notificam (ambiente
        # controlado). O desktop so avisa quando o manifesto e mais novo.
        tipo = $Tipo
        arquivo = $nomeSetup
        sha256 = $hashSetup
        data = (Get-Date).ToUniversalTime().ToString("yyyy-MM-dd")
        # URL direta do asset: a pagina da tag devolve HTML e o SHA-256 nunca confere.
        url = "https://github.com/Renan-crs/PrintGest-ERP/releases/download/$Tag/$nomeSetup"
        # release_url abre no navegador ("Ver atualizacao"); url baixa o .exe.
        release_url = "https://github.com/Renan-crs/PrintGest-ERP/releases/tag/$Tag"
        notas = @($notasManifesto)
    }
    $jsonManifesto = $manifesto | ConvertTo-Json -Depth 4
    $nomeManifesto = if ($modoItem -eq "") { "latest.json" } else { "latest-$modoItem.json" }
    $destinoManifesto = Join-Path $saidaAbs $nomeManifesto
    [System.IO.File]::WriteAllText(
        $destinoManifesto, $jsonManifesto, (New-Object System.Text.UTF8Encoding($false))
    )
    Write-Host "[i] Manifesto de atualizacao: $destinoManifesto"
    if ($modoItem -eq "servidor") {
        # Alias de compat: desktops <=0.6.23 leem so latest.json (servidor).
        [System.IO.File]::WriteAllText(
            (Join-Path $saidaAbs "latest.json"), $jsonManifesto,
            (New-Object System.Text.UTF8Encoding($false))
        )
        Write-Host "[i] Alias latest.json (compat desktops antigos) -> servidor."
    }

    $mb = [math]::Round((Get-Item $setup).Length / 1MB, 1)
    Write-Host ""
    Write-Host "OK: $setup ($mb MB)"
}
Write-Host "Servidor: uma maquina por CNPJ/licenca (porta liberada e autostart automaticos)."
Write-Host "Estacao: informe o endereco do servidor (IP:8765) e o PIN do certificado dele."