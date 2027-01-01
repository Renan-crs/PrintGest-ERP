<#
.SYNOPSIS
  Valida a regra crítica do instalador (PRD v3.3): encerrar a API antes de
  atualizar e NUNCA apagar dados do cliente. Roda sem Inno Setup — checa o
  texto-fonte do PrintGest.iss e falha se alguma protegia sumir.

  Quando o ISCC (Inno Setup 6) está na máquina, compila também o trecho
  [Code] do instalador: erro de Pascal Script passa a ser detectado aqui,
  e não só no build do pacote.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\validar_regra_instalador.ps1
#>

$ErrorActionPreference = 'Stop'
$iss = Join-Path $PSScriptRoot '..\installer\PrintGest.iss'
$conteudo = Get-Content $iss -Raw
$falhas = @()

function Exigir([string]$descricao, [string]$padrao) {
  if ($conteudo -notmatch $padrao) {
    $script:falhas += $descricao
  }
}

function ExigirNo([string]$texto, [string]$descricao, [string]$padrao) {
  if ($texto -notmatch $padrao) {
    $script:falhas += $descricao
  }
}

# 1) Encerrar API e desktop ANTES de copiar (PrepareToInstall do Inno Setup).
Exigir 'PrepareToInstall ausente (deve encerrar processos na atualizacao)' 'function PrepareToInstall'
Exigir 'PrintGestAPI.nao e encerrado antes da atualizacao' "EncerrarProcesso\('PrintGestAPI\.exe'\)"
Exigir 'PrintGest.nao e encerrado antes da atualizacao' "EncerrarProcesso\('PrintGest\.exe'\)"
Exigir 'taskkill ausente' 'taskkill\.exe'

# 2) Repetir emissao sem apagar dados: excluir dados do pacote.
Exigir 'Excludes nao protege .env/cofres/dumps' 'Excludes:.*\.env'
Exigir 'Excludes nao protege *.dat' '\*\.dat'
Exigir 'Excludes nao protege *.dump' '\*\.dump'

# 3) Desinstalacao/atualizacao nao pode apagar a pasta de dados do servidor.
if ($conteudo -match 'filesandordirs;\s*Name:\s*"\{app\}\\PrintGestAPI"') {
  $falhas += 'UninstallDelete apaga {app}\PrintGestAPI inteiro (perde .env/cofres)'
}

# 4) .env da estacao continua gravado pelo assistente (comportamento existente).
Exigir 'assistente da estacao nao grava .env' 'PRINTGEST_API_URL='

# 5) Atualizacao silenciosa NAO pode sobrescrever o .env da estacao (Fase 2).
Exigir 'atualizacao silenciosa pode apagar o endereco do servidor' 'Endereco = ''''\) and FileExists\(EnvPath\)'
Exigir 'guarda de preservacao do .env sem log' 'preservando \.env da estacao'

# 6) Instalador unico: modo escolhido no wizard e inferido em /VERYSILENT.
Exigir 'falta a pagina de escolha Servidor/Estacao' 'CreateCustomPage\(wpWelcome'
Exigir 'modo silencioso nao e inferido do estado instalado' 'ModoEstacaoInstalado'
Exigir 'template de credenciais nao e removido do disco' 'DeleteFile\(Template\)'
Exigir 'template de credenciais do servidor ausente do pacote' 'config-servidor\.txt'

# 7) R09 — a atualizacao ABORTA quando o processo antigo nao pode ser
#    encerrado (taskkill com "Access denied") ou quando a porta do daemon
#    continua ocupada. Sem isso, o novo PrintGestAPI.exe subia com
#    "Address already in use" e a maquina ficava sem API apos a atualizacao.
Exigir 'EncerrarProcesso nao devolve sucesso/falha' 'function EncerrarProcesso\(const Nome: string\): Boolean;'
Exigir 'AguardarPortaLiberada nao devolve sucesso/falha' 'function AguardarPortaLiberada\(const Porta: Integer\): Boolean;'

$mPrepare = [regex]::Match($conteudo, '(?sm)function PrepareToInstall.*?^end;')
$prepare = if ($mPrepare.Success) { $mPrepare.Value } else { '' }
if (-not $mPrepare.Success) {
  $falhas += 'nao foi possivel localizar o corpo de PrepareToInstall'
}
ExigirNo $prepare 'falha do taskkill do desktop nao aborta a instalacao' 'if not EncerrarProcesso\(''PrintGest\.exe''\)'
ExigirNo $prepare 'falha do taskkill da API nao aborta a instalacao' 'if not EncerrarProcesso\(''PrintGestAPI\.exe''\)'
ExigirNo $prepare 'porta ocupada nao aborta a instalacao' 'if not AguardarPortaLiberada\('
ExigirNo $prepare 'PrepareToInstall nao devolve mensagem de erro ao usuario' "Result := '"

# O DESKTOP tem de ser encerrado ANTES da API: enquanto ele estiver vivo,
# o watchdog interno (QTimer de 30 s) reanimaria o daemon recem-encerrado e
# a porta voltaria a ficar ocupada.
$posDesktop = $prepare.IndexOf("EncerrarProcesso('PrintGest.exe')")
$posApi = $prepare.IndexOf("EncerrarProcesso('PrintGestAPI.exe')")
if ($posDesktop -lt 0 -or $posApi -lt 0) {
  $falhas += 'PrepareToInstall nao encerra o desktop e a API'
} elseif ($posDesktop -gt $posApi) {
  $falhas += 'o desktop deve ser encerrado ANTES da API (o watchdog reanimaria o daemon)'
}

$empacotar = Get-Content (Join-Path $PSScriptRoot '..\scripts\empacotar.ps1') -Raw
if ($empacotar -notmatch 'PrintGest-\$rotuloModo-Setup-') {
  $falhas += 'empacotar.ps1 nao gera os instaladores separados por papel'
}
if ($empacotar -notmatch 'latest-\$modoItem\.json') {
  $falhas += 'empacotar.ps1 nao gera manifestos por papel (latest-<modo>.json)'
}
if ($empacotar -notmatch 'config-servidor\.txt') {
  $falhas += 'empacotar.ps1 nao gera o template de credenciais do servidor'
}
if ($empacotar -notmatch 'PrintGest-Setup-\$versaoComSufixo(\$sufixo)?\.exe') {
  $falhas += 'manifesto nao aponta para o instalador unico'
}

# 8) AUD-01 - defaults seguros no pacote: ENV=producao forcado (guard
#    anti-defaults ativo), primeiro acesso forcado e NENHUMA senha de
#    fabrica no empacotador/LEIA-ME.
if ($empacotar -notmatch '"PRINTGEST_ENV"\s*=\s*"producao"') {
  $falhas += 'empacotar.ps1 nao forca PRINTGEST_ENV=producao (guard anti-defaults)'
}
if ($empacotar -notmatch '"PRINTGEST_ADMIN_INICIAL_PRIMEIRO_ACESSO"\s*=\s*"true"') {
  $falhas += 'empacotar.ps1 nao forca o primeiro acesso do admin'
}
if ($empacotar -notmatch '\$blocoAdmin') {
  $falhas += 'empacotar.ps1 nao gera o bloco do admin do LEIA-ME'
}
if ($empacotar -match 'admin123') {
  $falhas += 'empacotar.ps1 ainda contem a senha de fabrica hard-coded'
}
$mLeia = [regex]::Match($empacotar, '(?s)\$leiaMe = @".*?"@')
if ($mLeia.Success -and $mLeia.Value -match 'admin123') {
  $falhas += 'LEIA-ME ainda traz a senha de fabrica hard-coded'
}

# 8b) D-LAN-02 — distribuicao do certificado TLS e do PIN pelo instalador.
Exigir 'instalador nao habilita TLS no servidor' 'PRINTGEST_TLS'
Exigir 'instalador nao grava o PIN da estacao' 'PRINTGEST_TLS_PIN'
Exigir 'desktop do servidor nao recebe o certificado local (loopback TLS)' 'PrintGestAPI\\servidor\.crt'
Exigir 'instalador nao grava o caminho do certificado da estacao' 'PRINTGEST_TLS_CERT'
Exigir 'assistente nao pede o certificado publico do servidor' 'Certificado publico do servidor'
Exigir 'CLI de provisionamento do certificado ausente no instalador' '--gerar-certificado'
if ($empacotar -notmatch 'PRINTGEST_TLS') {
  $falhas += 'empacotar.ps1 nao grava PRINTGEST_TLS=true no template do servidor'
}

# 8ba) PostgreSQL local embarcado (premissa PDV offline): binarios no pacote.
Exigir 'instalador nao embarca o PostgreSQL local' 'build\\dist\\postgres'
if ($empacotar -notmatch '"PRINTGEST_PG_EMBARCADO"\s*=\s*"true"') {
  $falhas += 'empacotar.ps1 nao grava PRINTGEST_PG_EMBARCADO=true no template do servidor'
}

# 8bb) Program Files (0.6.6+): instalacao por maquina com dados migrados de AppData.
#      Desde a 0.6.47 o padrao continua Program Files, mas via
#      PastaDestinoPadrao (instalacao existente manda no destino).
Exigir 'destino padrao nao resolve instalacao existente/Program Files' 'DefaultDirName=\{code:PastaDestinoPadrao\}'
Exigir 'upgrade pode reutilizar o AppDir antigo (AppData)' 'UsePreviousAppDir=no'
Exigir 'instalador nao roda elevado (admin)' 'PrivilegesRequired=admin'
Exigir 'dados mutaveis sem ACL users-modify' 'users-modify'
Exigir 'migracao do .env antigo (AppData) ausente' 'MigrarEnvAntigo'
Exigir 'ACL do .env nao e restringida apos a instalacao' 'RestringirEnv'
Exigir 'restricao do .env nao usa icacls' 'icacls\.exe'

# 8bb2) P0 — pasta de dados do PostgreSQL embarcado restrita (data/ tem os
#       hashes) e api_key do RedGest fora do template embutido no Setup.
Exigir 'ACL da pasta do PostgreSQL nao e restringida' 'RestringirPastaPostgres'
Exigir 'ACL da pasta TLS (chave privada) nao e restringida' 'RestringirPastaTls'
if ($empacotar -notmatch 'EMPRESA_FILIAL_NOME\|REDGEST_API_KEY') {
  $falhas += 'empacotar.ps1 nao exclui REDGEST_API_KEY do template do pacote'
}

# 8bc) Reinstalacao (login nao reconhecido): o wizard do SERVIDOR pede o CNPJ
#      da empresa e grava PRINTGEST_EMPRESA_CNPJ no .env quando preenchido.
#      Sem isso, instalacao limpa nascia sem inquilino (cofre/demo) ou com o
#      template novo (PG local vazio) e o usuario do cliente nao era achado.
Exigir 'wizard do servidor nao pede o CNPJ da empresa' 'CNPJ da empresa deste servidor'
Exigir 'CNPJ do servidor nao e gravado no .env' "GarantirLinhaEnv\(EnvApiPath, 'PRINTGEST_EMPRESA_CNPJ'"
Exigir 'campo de CNPJ do wizard ausente' 'EdCnpj'

# 8c) RF-FW — regra de firewall privada, idempotente, removida na desinstalacao.
Exigir 'regra de firewall do produto ausente' 'PrintGest Local API'
Exigir 'regra de firewall nao vale para qualquer perfil (rede Publica)' 'profile=any'
Exigir 'modo Servidor nao liga a rede automaticamente' 'ModoRedeFinal := not ModoEstacaoFinal'
Exigir 'sucesso da regra nao e confirmado com show rule' 'show rule name='
Exigir 'regra de firewall nao e limitada a sub-rede local' 'remoteip=LocalSubnet'
Exigir 'regra de firewall nao e recriada de forma idempotente' 'firewall delete rule'
Exigir 'desinstalacao nao remove a regra do produto' 'RemoveRegraFirewall'
Exigir 'falha de firewall nao e visivel ao usuario' 'Nao foi possivel criar a regra de firewall'
Exigir 'instalador nao pede elevacao (UAC) para criar a regra de firewall' 'runas'
Exigir 'autostart do daemon (tarefa ONSTART) ausente no instalador' 'GarantirTarefaDaemon'
Exigir 'tarefa de autostart nao usa schtasks ONSTART/SYSTEM' '/SC ONSTART /RU SYSTEM'
Exigir 'desinstalacao nao remove a tarefa de autostart' 'RemoveTarefaDaemon'
Exigir 'elevacao nao e suprimida em instalacao silenciosa' 'if WizardSilent then'

# 8d) Inicializacao duplicada (0.6.46): o instalador NAO grava autostart do
#     desktop. Root: HKA em modo admin e HKLM (nao o usuario que instalou);
#     somado a entrada HKCU que o app grava, o logon abria dois PrintGest.exe.
#     Dono unico = app em HKCU; o instalador so limpa o legado em HKLM na
#     atualizacao e nao deixa orfao na desinstalacao.
if ($conteudo -match '(?m)^Root:\s*(HKA|HKLM)[^\r\n]*CurrentVersion\\Run') {
  $falhas += 'instalador grava autostart em HKA/HKLM (duplica com o HKCU do app)'
}
Exigir 'limpeza do autostart legado em HKLM ausente' 'procedure LimparAutostartLegado'
Exigir 'LimparAutostartLegado nao apaga o valor em HKLM' "RegDeleteValue\(HKLM,"
Exigir 'LimparAutostartLegado nao cobre a visao WOW6432Node' 'WOW6432Node'
Exigir 'atualizacao nao chama LimparAutostartLegado' '(?s)CurStepChanged.*?LimparAutostartLegado;'
Exigir 'desinstalacao nao limpa autostart (CurUninstallStepChanged)' 'procedure CurUninstallStepChanged'
Exigir 'desinstalacao nao apaga a entrada HKCU do usuario atual' "RegDeleteValue\(HKCU,"

# 8e) Caminho customizado (0.6.47): instalacao nova pode ir para outro
#     disco local (ex.: D:\PrintGest), mas atualizacao sempre na pasta
#     registrada e destino validado — sem isso a atualizacao silenciosa
#     criava uma segunda instalacao vazia no C: e os binarios SYSTEM
#     ficavam gravaveis por usuarios comuns no disco de dados.
Exigir 'pagina de destino continua desabilitada' 'DisableDirPage=no'
Exigir 'caminho digitado pode ganhar \\PrintGest duplicado' 'AppendDefaultDirName=no'
Exigir 'deteccao da instalacao existente ausente' 'function PastaInstalacaoExistente'
Exigir 'deteccao nao le o InstallLocation registrado' 'InstallLocation'
Exigir 'deteccao nao ignora o legado em AppData' 'Pos\(.\\APPDATA\\'
Exigir 'pagina de destino aparece em atualizacao' 'function ShouldSkipPage'
Exigir 'ShouldSkipPage nao pula a pagina de destino' 'PageID = wpSelectDir'
Exigir 'validacao de destino ausente' 'function ValidarDestino'
Exigir 'validacao nao confere disco local fixo' 'GetDriveType'
Exigir 'validacao nao confere espaco livre' 'GetSpaceOnDisk'
Exigir 'wizard nao valida o destino na pagina' 'ValidarDestino\(WizardDirValue'
$mPrepare2 = [regex]::Match($conteudo, '(?sm)function PrepareToInstall.*?^end;')
$prepare2 = if ($mPrepare2.Success) { $mPrepare2.Value } else { '' }
ExigirNo $prepare2 'PrepareToInstall nao aborta destino divergente da instalacao existente' 'PastaInstalacaoExistente'
ExigirNo $prepare2 'PrepareToInstall nao valida o destino (silencioso /DIR=)' 'ValidarDestino\(Destino'
Exigir 'ACL da raiz fora de Program Files ausente' 'procedure RestringirRaizApp'
Exigir 'ACL da raiz nao restringe heranca' '/inheritance:r'
Exigir 'ACL da raiz nao concede leitura/execucao a Usuarios' 'S-1-5-32-545:\(OI\)\(CI\)RX'
Exigir 'ACL da raiz nao e aplicada antes de copiar' '(?s)CurStep = ssInstall.*?RestringirRaizApp;'
# O atualizador silencioso mira a pasta atual com /DIR= (outro lado da
# mesma regra: sem ele, instalacao em D: voltava para o C: na atualizacao).
$atualizador = Get-Content (Join-Path $PSScriptRoot '..\desktop\printgest\core\instalador_atualizacao.py') -Raw
if ($atualizador -notmatch 'pasta_instalacao_atual') {
  $falhas += 'atualizador nao resolve a pasta da instalacao atual'
}
if ($atualizador -notmatch '/DIR=') {
  $falhas += 'atualizador silencioso nao passa /DIR= (voltaria para o C:)'
}

# 9) O [Code] do instalador COMPILA (quando o Inno Setup esta disponivel).
#    Sem este check, um erro de Pascal Script (ou de preprocessor) so
#    apareceria no build do instalador - ou pior, numa release.
$iscc = @(
  (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe'),
  'C:\Program Files (x86)\Inno Setup 6\ISCC.exe',
  'C:\Program Files\Inno Setup 6\ISCC.exe'
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if ($iscc) {
  $tmp = Join-Path ([System.IO.Path]::GetTempPath()) ('printgest_code_' + [guid]::NewGuid().ToString('N'))
  New-Item -ItemType Directory -Force -Path $tmp | Out-Null
  try {
    $cabecalho = @"
[Setup]
AppName=Validador
AppVersion=0.0.1
DefaultDirName={tmp}\validador
OutputDir={tmp}\validador_out
OutputBaseFilename=Validador
DisableProgramGroupPage=yes

"@
    $define = [regex]::Match($conteudo, '(?s)#ifndef VersaoApp.*?#endif').Value
    # A secao [Code] e a linha '[Code]' sozinha. IndexOf('[Code]') casava o
    # comentario "(LimparAutostartLegado, no [Code])" acima de [Run], e o
    # codigo.iss gerado incluia [Run]/[UninstallRun] com {#NomeExibicao}
    # indefinido: ISCC "Error on line 16 ... Column 81" (o '}' do define).
    $mCodigo = [regex]::Match($conteudo, '(?m)^\[Code\]\s*$')
    if (-not $mCodigo.Success) { throw 'secao [Code] nao encontrada no PrintGest.iss' }
    $codigo = $conteudo.Substring($mCodigo.Index)
    $issTmp = Join-Path $tmp 'codigo.iss'
    # UTF-8 sem BOM: o mesmo encoding do PrintGest.iss original.
    [System.IO.File]::WriteAllText(
      $issTmp, $cabecalho + $define + "`r`n" + $codigo,
      (New-Object System.Text.UTF8Encoding($false))
    )
    # Start-Process com redirecionamento: '& $iscc ... 2>&1' com
    # ErrorActionPreference=Stop transforma a 1a linha do stderr do ISCC em
    # NativeCommandError e PERDE a mensagem completa ("Error on line 16 in
    # <path>: Column 81:" sem o texto do erro). Capturar stdout+stderr
    # inteiros para o diagnostico nao depender de adivinhacao.
    $outLog = Join-Path $tmp 'iscc-out.log'
    $errLog = Join-Path $tmp 'iscc-err.log'
    $proc = Start-Process -FilePath $iscc -ArgumentList @($issTmp, "/O$tmp\out") `
      -NoNewWindow -Wait -PassThru `
      -RedirectStandardOutput $outLog -RedirectStandardError $errLog
    if ($proc.ExitCode -ne 0) {
      $saida = @()
      foreach ($log in @($outLog, $errLog)) {
        if (Test-Path $log) { $saida += Get-Content $log }
      }
      $falhas += "o [Code] do instalador nao compila (ISCC exit $($proc.ExitCode)):`n" + ($saida -join "`n")
    }
  } finally {
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
  }
} else {
  Write-Host '[i] Inno Setup (ISCC) nao encontrado: checagem de compilacao do [Code] foi pulada.'
}

if ($falhas.Count -gt 0) {
  Write-Host 'FALHA na regra do instalador:' -ForegroundColor Red
  $falhas | ForEach-Object { Write-Host "  - $_" -ForegroundColor Red }
  exit 1
}

Write-Host 'OK: instalador encerra API antes de atualizar, ABORTA se o encerramento falhar e preserva dados do cliente.' -ForegroundColor Green
