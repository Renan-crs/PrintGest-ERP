; PrintGest ERP - instaladores separados por papel (0.6.24+):
; PrintGest-Servidor-Setup-*.exe e PrintGest-Estacao-Setup-*.exe, compilados
; do MESMO script com /DModoInstalacao=servidor|estacao (modo fixo no wizard
; e nos arquivos). Sem o define, volta o wizard com escolha (build unico).
;
; Em cada instalacao:
;   SERVIDOR: desktop + Local API Service + PostgreSQL local embarcado
;             (operacional offline; Neon só backup/consolidação). O .env do
;             servidor é gravado somente neste modo. Atende as estações.
;   ESTACAO:  apenas o desktop; o assistente pede o endereco do servidor e
;             grava PRINTGEST_API_URL / PRINTGEST_MODO_ESTACAO no .env do
;             desktop. Nenhuma credencial do backend e gravada.
;
; Instalacao por maquina (UAC), com desinstalador e dados preservados.
; Pasta padrao Program Files, mas instalacao NOVA pode escolher outro disco
; local (ex.: D:\PrintGest, 0.6.47); atualizacao sempre mira a pasta da
; instalacao existente. Diretorios de dados mutaveis tem ACL users-modify.
; Powershell de build: scripts\empacotar.ps1 (sem -Modo).

#ifndef VersaoApp
  #define VersaoApp "0.6.48"
#endif

#ifndef ModoInstalacao
  ; Vazio = wizard pergunta Servidor/Estacao (build unico de dev).
  ; O empacotar (0.6.24+) compila dois setups com /DModoInstalacao=servidor
  ; e /DModoInstalacao=estacao — instaladores separados por papel.
  #define ModoInstalacao ""
#endif

#ifndef DistPrintGest
  ; Pasta do build do desktop que este setup empacota. Padrao = build unico;
  ; o empacotar por papel aponta para o staging com o icone do papel
  ; (/DDistPrintGest=..\build\dist-<papel>\PrintGest, 0.6.28).
  #define DistPrintGest "..\build\dist\PrintGest"
#endif

#define NomeApp "PrintGest ERP"
#define Editora "PrintGest"
#define NomeExibicao NomeApp

[Setup]
; AppId e pasta UNICOS para os dois papeis (mesmo produto, upgrade no lugar):
; Servidor e Estacao compartilham {pf}\PrintGest de proposito — o que muda e
; o payload/papel. Trocar de papel por cima e ABORTADO em PrepareToInstall
; (0.6.27): desinstalar o papel atual antes de instalar o outro.
AppId={{9B3D4C0E-6D2A-4D47-8C11-3C79AB5F01A4}
; Caminho customizado (0.6.47): instalacao NOVA escolhe a pasta (padrao
; Program Files; outro disco local fixo, ex.: D:\PrintGest, e aceito apos
; ValidarDestino). Atualizacao NUNCA muda de pasta: PastaDestinoPadrao le o
; InstallLocation registrado e a pagina de destino e pulada quando ja ha
; instalacao (ShouldSkipPage); destino divergente ABORTA em
; PrepareToInstall em vez de criar uma segunda instalacao vazia.
; UsePreviousAppDir continua "no" de proposito: quem detecta a instalacao
; anterior e PastaInstalacaoExistente, que ignora o legado em AppData
; (migracao 0.6.6) — o mecanismo do Inno reaproveitaria aquela pasta.
DefaultDirName={code:PastaDestinoPadrao}
UsePreviousAppDir=no
DisableDirPage=no
; O caminho digitado e o caminho final: sem acrescentar "\PrintGest" por
; conta propria quando o operador escolhe D:\PrintGest na pagina.
AppendDefaultDirName=no
DefaultGroupName=PrintGest ERP
AppName={#NomeExibicao}
AppVersion={#VersaoApp}
AppPublisher={#Editora}
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
DisableProgramGroupPage=yes
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName={#NomeExibicao}
UninstallDisplayIcon={app}\PrintGest\PrintGest.exe
; Icone do SETUP: sempre o padrao nos dois papeis (0.6.29). O icone escuro da
; estacao vale so para o executavel dela (desktop/taskbar), embutido no build
; por papel (PRINTGEST_ICONE_DESKTOP) — ver docs/guia_integracao_marca.md.
SetupIconFile=..\desktop\printgest\ui\assets\printgest.ico
; Caminho relativo ao diretorio do script (compilado via /O no empacotar.ps1)
OutputDir=..\dist_installer
OutputBaseFilename=PrintGest-Setup-{#VersaoApp}

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "icone_area_trabalho"; Description: "Criar atalho na area de trabalho"; GroupDescription: "Atalhos:"

[Dirs]
; Dados mutaveis sob o exe (logs, TLS, backups padrao): gravaveis pelos
; usuarios mesmo com os binarios em Program Files (somente leitura).
; {app}\postgres gravavel: o initdb cria data/ e o postgres.log na 1a subida.
#if ModoInstalacao != "estacao"
Name: "{app}\postgres"; Permissions: users-modify
Name: "{app}\PrintGestAPI\logs"; Permissions: users-modify
Name: "{app}\PrintGestAPI\tls"; Permissions: users-modify
Name: "{app}\PrintGestAPI\.dev\backups"; Permissions: users-modify
#endif
Name: "{app}\PrintGest\logs"; Permissions: users-modify

[Files]
; Instaladores separados por papel (0.6.24+): o de ESTACAO leva so o desktop
; (sem daemon, sem PostgreSQL embarcado — nada para subir local por engano);
; o de SERVIDOR leva os dois binarios + PG. Sem define (build unico de dev),
; viajam os dois e quem decide e o wizard, como antes.
#if ModoInstalacao != "estacao"
; PostgreSQL local embarcado (operacional offline; Neon = backup/consolidacao).
Source: "..\build\dist\postgres\*"; DestDir: "{app}\postgres"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "data\*"
#endif
; NUNCA distribuir dados do cliente: .env (tenant/credenciais locais), cofres
; cifrados (licenca.dat/integracoes.dat) e dumps ficam FORA do pacote.
; `ignoreversion` preserva o que ja existe quando o arquivo e identico.
Source: "{#DistPrintGest}\*"; DestDir: "{app}\PrintGest"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "*.env,.env.*,*.dat,*.dump,*.log,backups\*"
#if ModoInstalacao != "estacao"
Source: "..\build\dist\PrintGestAPI\*"; DestDir: "{app}\PrintGestAPI"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "*.env,.env.*,*.dat,*.dump,*.log,backups\*,logs\*"
; Template de configuracao do servidor: removido do disco ao final da instalacao
; em AMBOS os modos. So e copiado para .env se o operador escolher Servidor.
Source: "..\build\pacote\config-servidor.txt"; DestDir: "{app}\PrintGestAPI"; Flags: ignoreversion
#endif
Source: "..\build\pacote\LEIA-ME.txt"; DestDir: "{app}"; Flags: ignoreversion
; Licencas e avisos de terceiros - devem acompanhar toda redistribuicao.
Source: "..\LICENSE"; DestDir: "{app}\Licencas"; Flags: ignoreversion
Source: "..\LICENSE-APACHE-2.0"; DestDir: "{app}\Licencas"; Flags: ignoreversion
Source: "..\LICENSE-COMMERCIAL.md"; DestDir: "{app}\Licencas"; Flags: ignoreversion
Source: "..\LICENCIAMENTO.md"; DestDir: "{app}\Licencas"; Flags: ignoreversion
Source: "..\NOTICE"; DestDir: "{app}\Licencas"; Flags: ignoreversion
Source: "..\THIRD_PARTY_NOTICES.md"; DestDir: "{app}\Licencas"; Flags: ignoreversion

[Icons]
Name: "{group}\{#NomeExibicao}"; Filename: "{app}\PrintGest\PrintGest.exe"; WorkingDir: "{app}\PrintGest"
Name: "{group}\Desinstalar {#NomeExibicao}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#NomeExibicao}"; Filename: "{app}\PrintGest\PrintGest.exe"; WorkingDir: "{app}\PrintGest"; Tasks: icone_area_trabalho

; SEM [Registry] de autostart (0.6.46): o dono unico da inicializacao com
; o Windows e o proprio app, na entrada HKCU do usuario (padrao ligado,
; desligavel em Personalizacao). Ate a 0.6.45 o instalador gravava aqui
; com Root: HKA achando que era o usuario que instalou — mas em modo
; administrativo (PrivilegesRequired=admin) HKA e HKLM, entao o logon
; executava HKLM + HKCU e abria DOIS PrintGest.exe. A atualizacao apaga o
; valor legado em HKLM (LimparAutostartLegado, no [Code]); usuario que
; nunca abriu o app nao recebe autostart herdado ate abrir a primeira vez.

[Run]
; Sem `skipifsilent`: na atualizacao silenciosa (Fase 2) o app e reaberto.
Filename: "{app}\PrintGest\PrintGest.exe"; Description: "Executar {#NomeExibicao}"; Flags: nowait postinstall; WorkingDir: "{app}\PrintGest"

[UninstallRun]
; Para o desktop e o daemon - PostgreSQL removido (usa Neon)
Filename: "{sys}\taskkill.exe"; Parameters: "/IM PrintGest.exe /F"; Flags: runhidden; RunOnceId: "EncerraDesktop"
Filename: "{sys}\taskkill.exe"; Parameters: "/IM PrintGestAPI.exe /F"; Flags: runhidden; RunOnceId: "EncerraAPI"
; RF-FW-12: remove SOMENTE a regra criada pelo PrintGest, nunca regras genericas.
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""PrintGest Local API"""; Flags: runhidden; RunOnceId: "RemoveRegraFirewall"
; Autostart do daemon (tarefa do modo Servidor): removida junto.
Filename: "{sys}\schtasks.exe"; Parameters: "/Delete /TN ""PrintGest Local API"" /F"; Flags: runhidden; RunOnceId: "RemoveTarefaDaemon"

[UninstallDelete]
; Logs do backend (uteis para suporte, mas descartaveis na desinstalacao).
Type: filesandordirs; Name: "{app}\PrintGestAPI\logs"
; Marcador de modo e configuracao de estacao (nao sao dados do cliente).
Type: files; Name: "{app}\modo.txt"
Type: files; Name: "{app}\PrintGest\.env"
; Os binarios instalados sao removidos pelo proprio Inno Setup. Nao ha
; "filesandordirs" para {app}\PrintGestAPI: arquivos criados em runtime
; (.env do servidor, cofres *.dat, dumps e backups) NAO sao apagados na
; desinstalacao nem na atualizacao — nenhuma versao perde dados do cliente.

[Code]
#ifndef ModoInstalacao
  { Default repetido aqui: o validador compila este trecho [Code] isolado
    (scripts/validar_regra_instalador.ps1) e precisa do define também aqui.
    /DModoInstalacao=... na linha do ISCC continua vencendo. }
  #define ModoInstalacao ""
#endif
{ ---------------------------------------------------------------------------
  Atualizacao segura (PRD v3.3): ao instalar uma versao MAIS NOVA sobre uma
  instalacao existente, o Local API Service e o desktop DEVEM ser encerrados
  antes de substituir os binarios — arquivos .exe/.dll em uso nao podem ser
  sobrescritos no Windows. Os dados do cliente NUNCA sao apagados: esta funcao
  apenas fecha processos; nao toca em .env, cofres, banco ou backups.
  --------------------------------------------------------------------------- }
const
  PortaPadraoDaemon = 8765;
  NomeRegraFirewall = 'PrintGest Local API';
  NomeTarefaAgendada = 'PrintGest Local API';
  TentativasPorta = 20;        { 20 x 500 ms = 10 s de espera }
  IntervaloPortaMs = 500;
  { Separacao de linhas nas mensagens de erro. Fica numa constante porque o
    preprocessor do Inno Setup trata qualquer LINHA iniciada por "#" como uma
    diretiva (e "#13#10" no comeco da linha quebra a compilacao). }
  LinhaDupla = #13#10 + #13#10;

{ ---------------------------------------------------------------------------
  Caminho de instalacao customizado (0.6.47). Instalacao nova pode ir para
  outro disco local fixo (ex.: D:\PrintGest); atualizacao sempre na pasta
  registrada. Sem estes guardrails, liberar a pagina de destino quebraria
  a atualizacao silenciosa (segunda instalacao vazia no C:) e deixaria os
  binarios executados como SYSTEM gravaveis por usuarios comuns num disco
  de dados tipico (ACL herdada). Migracao de instalacao existente para
  outro disco NAO e suportada aqui: backup -> desinstalar -> instalar no
  destino -> restaurar.
  --------------------------------------------------------------------------- }
function GetDriveType(RootPathName: String): Cardinal;
  external 'GetDriveTypeW@kernel32.dll stdcall';

{ Sem barra final (exceto raiz), para comparar caminhos. }
function NormalizarCaminho(const Caminho: String): String;
begin
  Result := Trim(Caminho);
  while (Length(Result) > 3) and (Result[Length(Result)] = '\') do
    Delete(Result, Length(Result), 1);
end;

{ Pasta da instalacao registrada (InstallLocation do desinstalador deste
  AppId), ou '' quando nao ha instalacao aproveitavel. O legado por-usuario
  em AppData NAO conta: ele e migrado, nao atualizado no lugar (0.6.6). }
function PastaInstalacaoExistente: String;
var
  Registrada: String;
  Chave: String;
begin
  Result := '';
  Registrada := '';
  Chave := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\' +
    '{9B3D4C0E-6D2A-4D47-8C11-3C79AB5F01A4}_is1';
  if not RegQueryStringValue(HKLM, Chave, 'InstallLocation', Registrada) then
    RegQueryStringValue(HKLM,
      'Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\' +
      '{9B3D4C0E-6D2A-4D47-8C11-3C79AB5F01A4}_is1',
      'InstallLocation', Registrada);
  Registrada := NormalizarCaminho(Registrada);
  if Registrada = '' then
    Exit;
  if Pos('\APPDATA\', Uppercase(Registrada)) > 0 then
  begin
    Log('PrintGest: instalacao legada em AppData ignorada como destino: ' +
      Registrada);
    Exit;
  end;
  if DirExists(Registrada) then
    Result := Registrada
  else
    Log('PrintGest: InstallLocation registrado nao existe mais: ' +
      Registrada);
end;

{ Destino padrao: a pasta da instalacao existente (atualizacao no lugar,
  inclusive silenciosa sem /DIR) ou Program Files na instalacao nova. }
function PastaDestinoPadrao(Param: String): String;
begin
  Result := PastaInstalacaoExistente;
  if Result = '' then
    Result := ExpandConstant('{pf}\PrintGest');
end;

{ Pagina de destino so em instalacao nova. Com instalacao existente o
  destino e fixo nela: mudar de pasta e desinstalar + reinstalar. }
function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PageID = wpSelectDir) and (PastaInstalacaoExistente <> '');
end;

{ Valida o destino escolhido. Devolve '' quando aceito, ou a mensagem de
  erro (pt-BR) para o operador. Vale no wizard e no silencioso (/DIR=). }
function ValidarDestino(const DestinoBruto: String;
  const Atualizacao: Boolean): String;
var
  Destino: String;
  Maiusculo: String;
  TipoDisco: Cardinal;
  LivreMB: Cardinal;
  TotalMB: Cardinal;
  MinimoMB: Cardinal;
begin
  Result := '';
  Destino := NormalizarCaminho(DestinoBruto);
  Maiusculo := Uppercase(Destino);
  if Pos('\\', Destino) = 1 then
  begin
    Result := 'Destino de rede (UNC) nao e suportado: a tarefa do servidor ' +
      'roda como SYSTEM no boot, antes de qualquer letra mapeada existir, ' +
      'e o banco embarcado nao pode ficar em compartilhamento de rede.' +
      LinhaDupla + 'Escolha uma pasta num disco local fixo, por exemplo ' +
      'D:\PrintGest.';
    Exit;
  end;
  if (Length(Destino) < 4) or (Destino[2] <> ':') or (Destino[3] <> '\') or
     (not (((Destino[1] >= 'A') and (Destino[1] <= 'Z')) or
           ((Destino[1] >= 'a') and (Destino[1] <= 'z')))) then
  begin
    Result := 'Informe o caminho completo numa pasta de disco local, por ' +
      'exemplo D:\PrintGest (nao a raiz do disco).';
    Exit;
  end;
  if Length(Destino) > 180 then
  begin
    Result := 'Caminho muito longo (' + IntToStr(Length(Destino)) +
      ' caracteres). Escolha uma pasta mais curta, por exemplo ' +
      'D:\PrintGest, para nao estourar o limite de caminho do Windows ' +
      'nas subpastas do programa.';
    Exit;
  end;
  if (Pos(Uppercase(ExpandConstant('{win}')) + '\', Maiusculo) = 1) or
     (Maiusculo = Uppercase(ExpandConstant('{pf}'))) or
     (Maiusculo = Uppercase(ExpandConstant('{pf32}'))) or
     (Pos('\APPDATA\', Maiusculo) > 0) or
     (Pos(':\USERS\', Maiusculo) = 2) then
  begin
    Result := 'Esta pasta nao pode receber a instalacao (pasta do Windows, ' +
      'do perfil do usuario ou a raiz do Program Files). Escolha uma ' +
      'pasta propria, por exemplo ' +
      ExpandConstant('{pf}\PrintGest') + ' ou D:\PrintGest.';
    Exit;
  end;
  { 3 = DRIVE_FIXED. Rede (4), removivel (2), CD (5) e RAM (6) fora: o
    daemon SYSTEM no boot e o PostgreSQL embarcado exigem disco local. }
  TipoDisco := GetDriveType(Copy(Destino, 1, 3));
  if TipoDisco <> 3 then
  begin
    Result := 'O disco ' + Copy(Destino, 1, 2) + ' nao e um disco local ' +
      'fixo (rede, removivel ou midia removivel nao servem: o servidor ' +
      'sobe como SYSTEM no boot e o banco precisa de disco local).' +
      LinhaDupla + 'Escolha uma pasta num disco local fixo, por exemplo ' +
      'D:\PrintGest.';
    Exit;
  end;
  if Atualizacao then
    MinimoMB := 1024
  else
#if ModoInstalacao == "estacao"
    MinimoMB := 1024;
#else
    { Servidor novo: pacote + PostgreSQL + crescimento do banco/backups. }
    MinimoMB := 4096;
#endif
  if GetSpaceOnDisk(Copy(Destino, 1, 3), True, LivreMB, TotalMB) and
     (LivreMB < MinimoMB) then
  begin
    Result := 'Espaco livre insuficiente no disco ' + Copy(Destino, 1, 2) +
      ': ' + IntToStr(LivreMB div 1024) + ' GB livres, minimo de ' +
      IntToStr(MinimoMB div 1024) + ' GB para esta instalacao.' +
      LinhaDupla + 'Libere espaco ou escolha outro disco local.';
    Exit;
  end;
end;

{ ACL da raiz da pasta de instalacao fora de Program Files: num disco de dados tipico a
  heranca concede Modify a Usuarios em toda a arvore — e a tarefa do
  daemon executa PrintGestAPI\PrintGestAPI.exe como SYSTEM, entao
  usuario comum poderia trocar o binario e ganhar SYSTEM no boot. Aqui a
  raiz perde a heranca e fica SYSTEM/Administradores/instalador com
  controle total e Usuarios so leitura/execucao (herdado); os diretorios
  de dados mantem o users-modify explicito do [Dirs] e as restricoes de
  postgres/tls/.env continuam aplicadas depois. Em Program Files a ACL da
  plataforma ja faz isso e nada muda. Best-effort com log, como as demais
  restricoes; chamada no ssInstall (antes de copiar) e no ssPostInstall. }
procedure RestringirRaizApp;
var
  Raiz: String;
  Maiusculo: String;
  Codigo: Integer;
begin
  Raiz := ExpandConstant('{app}');
  Maiusculo := Uppercase(Raiz);
  if (Pos(Uppercase(ExpandConstant('{pf}')) + '\', Maiusculo) = 1) or
     (Pos(Uppercase(ExpandConstant('{pf32}')) + '\', Maiusculo) = 1) then
    Exit;
  ForceDirectories(Raiz);
  if Exec(ExpandConstant('{sys}\icacls.exe'),
    '"' + Raiz + '" /inheritance:r /grant:r ' +
    '*S-1-5-18:(OI)(CI)F *S-1-5-32-544:(OI)(CI)F "' +
    ExpandConstant('{username}') + ':(OI)(CI)F ' +
    '*S-1-5-32-545:(OI)(CI)RX',
    '', SW_HIDE, ewWaitUntilTerminated, Codigo) and (Codigo = 0) then
    Log('PrintGest: ACL da raiz ' + Raiz +
      ' restrita (binarios somente leitura para usuarios comuns).')
  else
    Log('PrintGest: NAO foi possivel restringir a ACL da raiz ' + Raiz +
      ' (codigo ' + IntToStr(Codigo) + ').');
end;

{ Encerra o processo pelo NOME do executavel.
  Devolve True quando o processo foi encerrado (ou nao estava em execucao).
  Devolve False quando o taskkill falhou (ex.: "Access denied") — o
  chamador DEVE abortar a instalacao: seguir adiante sobrescreveria
  binarios ainda em uso (o novo daemon subiria com "Address already in
  use" e a maquina ficaria sem API). }
function EncerrarProcesso(const Nome: string): Boolean;
var
  Codigo: Integer;
  Tentativa: Integer;
begin
  Result := False;
  { Ate 3 tentativas: o watchdog do desktop pode ressuscitar o daemon entre
    o encerramento do desktop e este passo, e o primeiro taskkill pode pegar
    o processo ainda saindo. So desiste apos esgotar as tentativas. }
  for Tentativa := 1 to 3 do
  begin
    if not Exec(ExpandConstant('{sys}\taskkill.exe'),
      '/IM ' + Nome + ' /F', '', SW_HIDE, ewWaitUntilTerminated, Codigo) then
    begin
      Log('PrintGest: taskkill NAO pode ser executado para ' + Nome + '.');
      Exit;
    end;
    { 128 = "processo nao encontrado" — nao e falha. }
    if Codigo = 128 then
    begin
      Log('PrintGest: ' + Nome + ' nao estava em execucao.');
      Result := True;
      Exit;
    end;
    if Codigo = 0 then
    begin
      Log('PrintGest: ' + Nome + ' encerrado (taskkill codigo 0).');
      Result := True;
      Exit;
    end;
    Log('PrintGest: taskkill terminou com codigo ' + IntToStr(Codigo) +
        ' para ' + Nome + ' (tentativa ' + IntToStr(Tentativa) + '/3).');
    Sleep(700);
  end;
  Log('PrintGest: nao foi possivel encerrar ' + Nome +
      ' apos 3 tentativas — o processo pode ter continuado no ar.');
end;

{ Porta do daemon configurada no .env do servidor (padrao 8765). }
function PortaDoDaemon: Integer;
var
  Arquivo: String;
  Linhas: TStringList;
  I: Integer;
  Texto: String;
  Prefixo: String;
  Valor: String;
begin
  Result := PortaPadraoDaemon;
  Arquivo := ExpandConstant('{app}\PrintGestAPI\.env');
  if not FileExists(Arquivo) then
    Exit;

  Linhas := TStringList.Create;
  try
    Linhas.LoadFromFile(Arquivo);
    Prefixo := 'PRINTGEST_API_PORT=';
    for I := 0 to Linhas.Count - 1 do
    begin
      Texto := Trim(Linhas[I]);
      if Pos(Prefixo, Texto) = 1 then
      begin
        Valor := Trim(Copy(Texto, Length(Prefixo) + 1, MaxInt));
        if Valor <> '' then
          Result := StrToIntDef(Valor, PortaPadraoDaemon);
        Break;
      end;
    end;
  except
    { .env ilegivel: mantem a porta padrao. }
    Result := PortaPadraoDaemon;
  end;
  Linhas.Free;
end;

{ True quando algum processo esta ESCUTANDO (LISTENING) na porta. }
function PortaEmUso(const Porta: Integer): Boolean;
var
  Arquivo: String;
  Codigo: Integer;
  Linhas: TStringList;
  I: Integer;
  Texto: String;
  Marca: String;
  Achou: Boolean;
begin
  Result := False;
  Achou := False;
  Arquivo := ExpandConstant('{tmp}\printgest-netstat.txt');
  if not Exec(ExpandConstant('{sys}\netstat.exe'), '-ano', Arquivo, SW_HIDE,
    ewWaitUntilTerminated, Codigo) then
  begin
    Log('PrintGest: netstat nao pode ser executado (codigo ' + IntToStr(Codigo) + ').');
    Exit;
  end;

  Linhas := TStringList.Create;
  try
    Linhas.LoadFromFile(Arquivo);
  except
    Linhas.Free;
    Exit;
  end;

  { Formato: "TCP    0.0.0.0:8765    0.0.0.0:0    LISTENING    1234" }
  Marca := ':' + IntToStr(Porta) + ' ';
  for I := 0 to Linhas.Count - 1 do
  begin
    Texto := Trim(Linhas[I]);
    if (Pos(Marca, Texto) > 0) and (Pos('LISTENING', Uppercase(Texto)) > 0) then
    begin
      Achou := True;
      Break;
    end;
  end;
  Linhas.Free;

  Result := Achou;
end;

{ Aguarda a liberacao da porta do daemon antes de trocar os binarios. Sem
  isto, o novo PrintGestAPI.exe sobe com a porta ainda ocupada pelo processo
  antigo ("Address already in use") e a maquina fica sem API apos a
  atualizacao.
  Devolve True quando a porta ficou livre; False quando continua ocupada
  (o chamador DEVE abortar a instalacao). }
function AguardarPortaLiberada(const Porta: Integer): Boolean;
var
  Tentativa: Integer;
begin
  for Tentativa := 1 to TentativasPorta do
  begin
    if not PortaEmUso(Porta) then
    begin
      Result := True;
      Exit;
    end;
    Sleep(IntervaloPortaMs);
  end;
  Log('PrintGest: a porta ' + IntToStr(Porta) + ' continua ocupada apos ' +
      IntToStr((TentativasPorta * IntervaloPortaMs) div 1000) + 's.');
  Result := False;
end;

{ Papel da instalacao existente NESTA pasta: '' quando nao ha
  instalacao anterior reconhecivel. Segue o mesmo criterio de
  ModoEstacaoInstalado (marcador modo.txt; legado sem marcador pelo .env). }
function PapelInstaladoExistente: String;
var
  Marcador: AnsiString;
begin
  Result := '';
  if FileExists(ExpandConstant('{app}\modo.txt')) then
  begin
    if LoadStringFromFile(ExpandConstant('{app}\modo.txt'), Marcador) then
    begin
      if Trim(Marcador) = 'estacao' then
        Result := 'estacao'
      else if Trim(Marcador) = 'servidor' then
        Result := 'servidor';
    end;
    Exit;
  end;
  if FileExists(ExpandConstant('{app}\PrintGest\PrintGest.exe')) and
     FileExists(ExpandConstant('{app}\PrintGest\.env')) and
     (not FileExists(ExpandConstant('{app}\PrintGestAPI\PrintGestAPI.exe'))) then
    Result := 'estacao'
  else if FileExists(ExpandConstant('{app}\PrintGestAPI\PrintGestAPI.exe')) then
    Result := 'servidor';
end;

{ Aborta a instalacao (mensagem nao vazia) quando o processo antigo nao pode
  ser encerrado ou quando a porta do daemon continua ocupada. Sem isso o
  instalador sobrescrevia binarios em uso e a maquina ficava sem API apos a
  atualizacao. }
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Porta: Integer;
  Existente: String;
  Destino: String;
  ErroDestino: String;
begin
  Result := '';
  { Caminho customizado (0.6.47), ANTES de encerrar qualquer processo:
    com instalacao registrada, o destino tem de ser ela mesma. Destino
    divergente (wizard, /DIR= ou atualizador antigo) ABORTA com orientacao
    em vez de criar uma segunda instalacao vazia e orfanar os dados.
    Mudar de pasta e desinstalar (dados preservados) + instalar no destino
    + restaurar o backup. }
  Existente := PastaInstalacaoExistente;
  Destino := NormalizarCaminho(ExpandConstant('{app}'));
  if (Existente <> '') and
     (Uppercase(Destino) <> Uppercase(Existente)) then
  begin
    Result := 'Ja existe uma instalacao do PrintGest ERP em:' + LinhaDupla +
      Existente + LinhaDupla +
      'Este instalador nao cria uma segunda instalacao em outra pasta ' +
      '(os dados ficariam divididos). Para atualizar, execute o instalador ' +
      'sem trocar a pasta. Para mudar de disco/pasta: faca backup, ' +
      'desinstale a instalacao atual (os dados sao preservados), instale ' +
      'no destino desejado e restaure o backup.';
    Exit;
  end;
  ErroDestino := ValidarDestino(Destino, Existente <> '');
  if ErroDestino <> '' then
  begin
    Result := ErroDestino;
    Exit;
  end;
  { Guarda de papel (0.6.27): os DOIS instaladores usam a MESMA pasta/AppId
    (upgrade no lugar do mesmo produto). Instalar a Estacao por cima de um
    Servidor (ou vice-versa) convertia a maquina pela metade: modo.txt
    trocado, tarefa removida e binarios do outro papel orfaos na pasta.
    Nos builds por papel, papel divergente ABORTA aqui — antes de qualquer
    arquivo ser substituido. Para trocar de papel: desinstalar a instalacao
    atual (dados preservados) e rodar o instalador do papel desejado. }
#if ModoInstalacao == "servidor"
  if PapelInstaladoExistente = 'estacao' then
  begin
    Result := 'Este é o instalador do SERVIDOR, mas esta máquina já tem uma instalação como ESTAÇÃO nesta mesma pasta.' +
      LinhaDupla +
      'A instalação foi cancelada para não misturar os papéis. Desinstale a estação atual (Windows ▸ Aplicativos ▸ PrintGest ERP) e execute este instalador novamente.';
    Exit;
  end;
#elif ModoInstalacao == "estacao"
  if PapelInstaladoExistente = 'servidor' then
  begin
    Result := 'Este é o instalador da ESTAÇÃO, mas esta máquina já tem uma instalação como SERVIDOR nesta mesma pasta.' +
      LinhaDupla +
      'A instalação foi cancelada para não misturar os papéis. Desinstale o servidor atual (Windows ▸ Aplicativos ▸ PrintGest ERP — os dados do servidor são preservados) e execute este instalador novamente.';
    Exit;
  end;
#endif
  { A existencia do exe indica atualizacao sobre instalacao anterior —
    primeira instalacao nao tem processo para encerrar. }
  if not FileExists(ExpandConstant('{app}\PrintGest\PrintGest.exe')) then
    Exit;

  { O DESKTOP PRIMEIRO: enquanto ele estiver vivo, o watchdog interno
    (QTimer de 30 s) reanimaria o daemon que acabamos de matar e a porta
    voltaria a ficar ocupada — a espera de 10 s nao bastaria. }
  if not EncerrarProcesso('PrintGest.exe') then
  begin
    Result := 'Não foi possível encerrar o PrintGest ERP (PrintGest.exe).' +
      LinhaDupla +
      'A instalação foi cancelada para não sobrescrever arquivos em uso.' +
      LinhaDupla +
      'Feche o PrintGest ERP (e o Gerenciador de Tarefas, se houver) e execute o instalador novamente.';
    Exit;
  end;

  if not EncerrarProcesso('PrintGestAPI.exe') then
  begin
    Result := 'Não foi possível encerrar o Local API Service (PrintGestAPI.exe).' +
      LinhaDupla +
      'A instalação foi cancelada para não sobrescrever arquivos em uso.' +
      LinhaDupla +
      'Feche o serviço e execute o instalador novamente. Se o antivírus ou o ' +
      'firewall bloquear o encerramento, autorize-o para o PrintGest.';
    Exit;
  end;

  { Espera a porta do daemon ser liberada ANTES de substituir os binarios. }
  Porta := PortaDoDaemon;
  if not AguardarPortaLiberada(Porta) then
  begin
    Result := 'A porta ' + IntToStr(Porta) + ' do Local API Service continua ocupada.' +
      LinhaDupla +
      'A instalação foi cancelada para não sobrescrever arquivos em uso.' +
      LinhaDupla +
      'Feche o aplicativo que está usando essa porta (ou o próprio PrintGest) ' +
      'e execute o instalador novamente.';
    Exit;
  end;

  Log('PrintGest: processos encerrados antes da atualizacao para ' + '{#VersaoApp}' + '. Dados preservados.');
end;

{ ---------------------------------------------------------------------------
  Pagina unica de modo. Em atualizacao silenciosa (/VERYSILENT) a pagina nao
  aparece: o modo e inferido do marcador deixado pela instalacao anterior.
  --------------------------------------------------------------------------- }
var
  PaginaModo: TWizardPage;
  RbServidor: TRadioButton;
  RbEstacao: TRadioButton;
  ChRede: TCheckBox;
  ChTls: TCheckBox;
  LblEndereco: TLabel;
  EdEndereco: TEdit;
  LblCnpj: TLabel;
  EdCnpj: TEdit;
  LblCert: TLabel;
  EdCert: TEdit;
  LblPin: TLabel;
  EdPin: TEdit;
  ModoEstacaoFinal: Boolean;
  ModoRedeFinal: Boolean;

function ModoEstacaoInstalado: Boolean;
var
  Marcador: AnsiString;
begin
  Result := False;
  if FileExists(ExpandConstant('{app}\modo.txt')) then
  begin
    if LoadStringFromFile(ExpandConstant('{app}\modo.txt'), Marcador) then
      Result := Trim(Marcador) = 'estacao';
    Exit;
  end;
  { Instalacao legada sem marcador: .env de estacao sem daemon local. }
  Result := FileExists(ExpandConstant('{app}\PrintGest\.env')) and
    (not FileExists(ExpandConstant('{app}\PrintGestAPI\PrintGestAPI.exe')));
end;

procedure ModoClick(Sender: TObject);
begin
  { Endereco (estacao) e CNPJ (servidor) ocupam a mesma linha do wizard:
    so um dos dois aparece por vez, conforme o modo escolhido. }
  EdEndereco.Enabled := RbEstacao.Checked;
  LblEndereco.Enabled := RbEstacao.Checked;
  EdEndereco.Visible := RbEstacao.Checked;
  LblEndereco.Visible := RbEstacao.Checked;
  EdCnpj.Enabled := RbServidor.Checked;
  LblCnpj.Enabled := RbServidor.Checked;
  EdCnpj.Visible := RbServidor.Checked;
  LblCnpj.Visible := RbServidor.Checked;
  { Servidor ATENDE estacoes por definicao (pedido do operador): escolher
    Servidor ja liga a rede e abre a porta no firewall, sem passo extra. }
  if RbServidor.Checked then
    ChRede.Checked := True;
  ChRede.Enabled := False;
  ChRede.Visible := RbServidor.Checked;
  { D-LAN-02: certificado/PIN só são pedidos na estação com TLS ligado.
    VISIBILIDADE (0.6.30): no SERVIDOR o bloco inteiro some (antes ficava
    aparecendo desabilitado — "Conexao HTTPS/TLS com o servidor" sobre um
    servidor não faz sentido); na estação com TLS desligado, cert/PIN somem
    junto (nada a preencher). }
  ChTls.Enabled := RbEstacao.Checked;
  ChTls.Visible := RbEstacao.Checked;
  LblCert.Enabled := RbEstacao.Checked and ChTls.Checked;
  EdCert.Enabled := RbEstacao.Checked and ChTls.Checked;
  LblPin.Enabled := RbEstacao.Checked and ChTls.Checked;
  EdPin.Enabled := RbEstacao.Checked and ChTls.Checked;
  LblCert.Visible := RbEstacao.Checked and ChTls.Checked;
  EdCert.Visible := RbEstacao.Checked and ChTls.Checked;
  LblPin.Visible := RbEstacao.Checked and ChTls.Checked;
  EdPin.Visible := RbEstacao.Checked and ChTls.Checked;
end;

procedure InitializeWizard;
var
  Painel: TPanel;
  Topo: Integer;
begin
#if ModoInstalacao == "estacao"
  PaginaModo := CreateCustomPage(wpWelcome, 'Instalacao da Estacao',
    'Este computador conecta ao servidor da grafica.');
#elif ModoInstalacao == "servidor"
  PaginaModo := CreateCustomPage(wpWelcome, 'Instalacao do Servidor',
    'Este computador guarda a licenca e atende as estacoes.');
#else
  PaginaModo := CreateCustomPage(wpWelcome, 'Tipo de instalacao',
    'Como este computador sera usado?');
#endif

  Painel := TPanel.Create(PaginaModo);
  Painel.Parent := PaginaModo.Surface;
  Painel.SetBounds(0, 0, PaginaModo.Surface.Width, 300);
  Painel.BevelOuter := bvNone;

  RbServidor := TRadioButton.Create(Painel);
  RbServidor.Parent := Painel;
  RbServidor.SetBounds(10, 10, Painel.Width - 20, 22);
  RbServidor.Caption := 'Servidor — guarda a licenca e atende os outros computadores';
  RbServidor.Checked := not WizardSilent;
  RbServidor.OnClick := @ModoClick;

  RbEstacao := TRadioButton.Create(Painel);
  RbEstacao.Parent := Painel;
  RbEstacao.SetBounds(10, 40, Painel.Width - 20, 22);
  RbEstacao.Caption := 'Estacao — conecta ao servidor da grafica';
  RbEstacao.Checked := WizardSilent and ModoEstacaoInstalado;
  RbEstacao.OnClick := @ModoClick;

  ChRede := TCheckBox.Create(Painel);
  ChRede.Parent := Painel;
  ChRede.SetBounds(10, 68, Painel.Width - 20, 22);
  ChRede.Caption := 'Servidor atende estacoes na rede (0.0.0.0:8765, porta liberada automaticamente)';
  { Nao usar a constante app aqui: InitializeWizard roda antes dela existir.
    O marcador rede.txt e lido em CurStepChanged (ssPostInstall). }
  ChRede.Checked := False;
  ChRede.OnClick := @ModoClick;

  Topo := 104;
  LblEndereco := TLabel.Create(Painel);
  LblEndereco.Parent := Painel;
  LblEndereco.SetBounds(10, Topo, Painel.Width - 20, 20);
  LblEndereco.Caption := 'Endereco do servidor (ex.: 192.168.0.10:8765)';

  EdEndereco := TEdit.Create(Painel);
  EdEndereco.Parent := Painel;
  EdEndereco.SetBounds(10, Topo + 24, 320, 23);
  EdEndereco.Text := '';

  { CNPJ da empresa (so servidor): grava PRINTGEST_EMPRESA_CNPJ no .env.
    Sem isto, numa reinstalacao limpa o daemon resolvia o inquilino pelo
    cofre/demo e o login do cliente (que mora no banco, dentro daquele
    inquilino) nao era reconhecido. Vazio = comportamento anterior
    (cofre local da ativacao / modo legado). }
  LblCnpj := TLabel.Create(Painel);
  LblCnpj.Parent := Painel;
  LblCnpj.SetBounds(10, Topo, Painel.Width - 20, 20);
  LblCnpj.Caption := 'CNPJ da empresa deste servidor (opcional)';

  EdCnpj := TEdit.Create(Painel);
  EdCnpj.Parent := Painel;
  EdCnpj.SetBounds(10, Topo + 24, 320, 23);
  EdCnpj.Text := '';

  { D-LAN-02: na estacao, o instalador entrega o certificado publico do
    servidor e o PIN. No servidor, o certificado e gerado por instalacao. }
  ChTls := TCheckBox.Create(Painel);
  ChTls.Parent := Painel;
  ChTls.SetBounds(10, 158, Painel.Width - 20, 22);
  ChTls.Caption := 'Conexao HTTPS/TLS com o servidor (recomendado)';
  ChTls.Checked := True;
  ChTls.OnClick := @ModoClick;

  LblCert := TLabel.Create(Painel);
  LblCert.Parent := Painel;
  LblCert.SetBounds(10, 186, Painel.Width - 20, 20);
  LblCert.Caption := 'Certificado publico do servidor (arquivo .crt)';

  EdCert := TEdit.Create(Painel);
  EdCert.Parent := Painel;
  EdCert.SetBounds(10, 210, Painel.Width - 40, 23);
  EdCert.Text := '';

  LblPin := TLabel.Create(Painel);
  LblPin.Parent := Painel;
  LblPin.SetBounds(10, 238, Painel.Width - 20, 20);
  LblPin.Caption := 'PIN SHA-256 do certificado (64 caracteres)';

  EdPin := TEdit.Create(Painel);
  EdPin.Parent := Painel;
  EdPin.SetBounds(10, 262, Painel.Width - 40, 23);
  EdPin.Text := '';

  { Instalador separado por papel: o modo vem compilado, os radios somem
    (os campos do papel continuam — endereco/cert na estacao, CNPJ no
    servidor) e a escolha nao pode ser trocada no wizard. }
#if ModoInstalacao == "servidor"
  RbServidor.Checked := True;
  RbEstacao.Checked := False;
  RbServidor.Visible := False;
  RbEstacao.Visible := False;
  { Sem os radios, sobe o conteudo do servidor (rede + CNPJ) para o topo —
    antes ficava um vao grande entre o titulo e os campos (0.6.30). }
  ChRede.Top := 12;
  LblCnpj.Top := 40;
  EdCnpj.Top := 64;
#elif ModoInstalacao == "estacao"
  RbEstacao.Checked := True;
  RbServidor.Checked := False;
  RbServidor.Visible := False;
  RbEstacao.Visible := False;
  { Idem na estacao: TLS + endereco/cert/PIN compactados no topo. }
  ChTls.Top := 12;
  LblEndereco.Top := 40;
  EdEndereco.Top := 64;
  LblCert.Top := 96;
  EdCert.Top := 120;
  LblPin.Top := 148;
  EdPin.Top := 172;
#endif

  ModoClick(nil);
end;

{ D-LAN-02: garante uma linha no .env sem apagar as demais (atualizacao). }
procedure GarantirLinhaEnv(const Arquivo, Chave, Valor: String);
var
  Linhas: TStringList;
  I: Integer;
  Prefixo: String;
  Achou: Boolean;
begin
  if not FileExists(Arquivo) then
    Exit;
  Prefixo := Chave + '=';
  Linhas := TStringList.Create;
  try
    Linhas.LoadFromFile(Arquivo);
    Achou := False;
    for I := 0 to Linhas.Count - 1 do
    begin
      if Pos(Prefixo, Trim(Linhas[I])) = 1 then
      begin
        Linhas[I] := Prefixo + Valor;
        Achou := True;
        Break;
      end;
    end;
    if not Achou then
      Linhas.Add(Prefixo + Valor);
    Linhas.SaveToFile(Arquivo);
  except
    Log('PrintGest: nao foi possivel atualizar ' + Chave + ' no .env.');
  end;
  Linhas.Free;
end;

{ Normaliza o CNPJ digitado como o backend (shared/cnpj.normalizar): so
  caracteres 0-9/A-Z, sem mascara; 12 digitos numericos (zeros perdidos)
  voltam a 14. Nunca inventa zeros para entradas menores que isso. }
function NormalizarCnpj(const Valor: String): String;
var
  I: Integer;
  C: Char;
  SoDigitos: Boolean;
begin
  Result := '';
  for I := 1 to Length(Valor) do
  begin
    C := Uppercase(Copy(Valor, I, 1))[1];
    if ((C >= '0') and (C <= '9')) or ((C >= 'A') and (C <= 'Z')) then
      Result := Result + C;
  end;
  if Length(Result) = 12 then
  begin
    SoDigitos := True;
    for I := 1 to Length(Result) do
      if (Result[I] < '0') or (Result[I] > '9') then
        SoDigitos := False;
    if SoDigitos then
      Result := '00' + Result;
  end;
end;

{ Formato valido (sem conferir DV, mesmo criterio de shared/cnpj.formato_valido
  na tela de ativacao): 14 posicoes, dois DVs numericos. Vazio nao chega aqui
  (campo opcional e tratado pelo chamador). }
function CnpjFormatoValido(const Valor: String): Boolean;
var
  S: String;
begin
  S := NormalizarCnpj(Valor);
  Result := False;
  if Length(S) = 14 then
    Result := (S[13] >= '0') and (S[13] <= '9') and
      (S[14] >= '0') and (S[14] <= '9');
end;

{ PIN SHA-256 valido: 64 hexadecimais (o mesmo criterio de
  desktop/printgest/core/tls_cliente.py). So conferir Length<>64 aceitava
  64 caracteres quaisquer — e a estacao so descobria no primeiro login. }
function PinHexValido(const Valor: String): Boolean;
var
  I: Integer;
  C: Char;
begin
  Result := False;
  if Length(Valor) <> 64 then
    Exit;
  for I := 1 to 64 do
  begin
    C := Valor[I];
    if not (((C >= '0') and (C <= '9')) or ((C >= 'a') and (C <= 'f')) or
            ((C >= 'A') and (C <= 'F'))) then
      Exit;
  end;
  Result := True;
end;

{ Valida o CNPJ ainda no wizard (modo Servidor, quando preenchido): um CNPJ
  com mascara errada gravado no .env faria o bootstrap criar OUTRO inquilino
  e o login do cliente sumiria de novo. Vazio segue (cofre/ativacao ou legado).
  Na ESTACAO, certificado/PIN (com TLS) e endereco nao-loopback tambem sao
  validados AQUI (0.6.27): antes a checagem so existia no ssPostInstall,
  depois de modo.txt='estacao' e da remocao da tarefa — campo em branco
  deixava a estacao sem .env, bootando como servidor local em 127.0.0.1. }
function NextButtonClick(CurPageID: Integer): Boolean;
var
  EnderecoDigitado: String;
  ErroDestino: String;
begin
  Result := True;
  { Pagina de destino (instalacao nova): valida na hora, com a mensagem
    certa, em vez de deixar o PrepareToInstall abortar no fim. }
  if CurPageID = wpSelectDir then
  begin
    ErroDestino := ValidarDestino(WizardDirValue, False);
    if ErroDestino <> '' then
    begin
      MsgBox(ErroDestino, mbError, MB_OK);
      Result := False;
    end;
    Exit;
  end;
  if CurPageID <> PaginaModo.ID then
    Exit;
  if (RbServidor <> nil) and RbServidor.Checked and
     (Trim(EdCnpj.Text) <> '') and (not CnpjFormatoValido(EdCnpj.Text)) then
  begin
    MsgBox('CNPJ invalido: informe os 14 caracteres do CNPJ da empresa ' +
      '(com ou sem mascara), ou deixe o campo em branco para resolver o ' +
      'inquilino pela ativacao desta maquina.', mbError, MB_OK);
    Result := False;
    Exit;
  end;
  if (RbEstacao <> nil) and RbEstacao.Checked then
  begin
    EnderecoDigitado := Trim(EdEndereco.Text);
    if (Pos('127.0.0.1', EnderecoDigitado) > 0) or
       (Pos('localhost', Lowercase(EnderecoDigitado)) > 0) then
    begin
      MsgBox('Endereco invalido: 127.0.0.1/localhost aponta para esta propria ' +
        'estacao. Informe o IP do servidor na rede (ex.: 192.168.0.10:8765).',
        mbError, MB_OK);
      Result := False;
      Exit;
    end;
    { TLS exige certificado + PIN quando ha endereco novo OU nao ha .env
      existente para preservar. Excecao: reinstalacao interativa SEM
      endereco sobre estacao existente (o .env dela e preservado no
      ssPostInstall) — sem campos novos, nada a validar. }
    if ChTls.Checked and ((EnderecoDigitado <> '') or
       (not FileExists(ExpandConstant('{app}\PrintGest\.env')))) then
    begin
      if Trim(EdCert.Text) = '' then
      begin
        MsgBox('Com TLS ligado, informe o caminho do certificado publico ' +
          'do servidor (arquivo .crt exportado). No servidor: ' +
          'Configuracoes ▸ Diagnostico ▸ Exportar certificado (.crt).',
          mbError, MB_OK);
        Result := False;
        Exit;
      end;
      if not FileExists(Trim(EdCert.Text)) then
      begin
        MsgBox('Certificado do servidor nao encontrado: ' +
          Trim(EdCert.Text) + '.', mbError, MB_OK);
        Result := False;
        Exit;
      end;
      if not PinHexValido(Trim(EdPin.Text)) then
      begin
        MsgBox('PIN invalido: cole os 64 caracteres hexadecimais completos ' +
          'do PIN SHA-256 (no servidor: Configuracoes ▸ Diagnostico ▸ ' +
          'Copiar PIN do servidor).', mbError, MB_OK);
        Result := False;
        Exit;
      end;
    end;
  end;
end;

{ RF-FW-01/03/04/06/07: regra unica, nome estavel e escopo limitado a
  sub-rede local. O perfil e ANY de proposito: a rede da grafica costuma ser
  classificada como Publica pelo Windows e uma regra so-Privado simplesmente
  nao se aplica - a protecao real aqui e remoteip=LocalSubnet (so a LAN
  alcanca a porta). Reinstalar ATUALIZA (apaga e recria) em vez de duplicar;
  o sucesso so e aceito apos o show rule confirmar. Falha visivel (RF-FW-15). }
function GarantirRegraFirewall(const Porta: Integer): Boolean;
var
  Codigo: Integer;
  Netsh: String;
  ApagarParams: String;
  AdicionarParams: String;
  MostrarParams: String;
begin
  Result := False;
  Netsh := ExpandConstant('{sys}\netsh.exe');
  ApagarParams := 'advfirewall firewall delete rule name="' +
    NomeRegraFirewall + '"';
  AdicionarParams := 'advfirewall firewall add rule name="' +
    NomeRegraFirewall + '" dir=in action=allow protocol=TCP localport=' +
    IntToStr(Porta) + ' profile=any remoteip=LocalSubnet';
  MostrarParams := 'advfirewall firewall show rule name="' +
    NomeRegraFirewall + '"';

  { Ja elevado (ou regra pre-existente com permissao): apaga e recria seco,
    e so aceita o sucesso se a regra existir de verdade (show rule). }
  Exec(Netsh, ApagarParams, '', SW_HIDE, ewWaitUntilTerminated, Codigo);
  if Exec(Netsh, AdicionarParams, '', SW_HIDE, ewWaitUntilTerminated,
    Codigo) and (Codigo = 0) then
  begin
    if Exec(Netsh, MostrarParams, '', SW_HIDE, ewWaitUntilTerminated,
      Codigo) and (Codigo = 0) then
    begin
      Result := True;
      Exit;
    end;
    Log('PrintGest: regra de firewall nao confirmada pelo show rule.');
  end;

  { Sem elevacao o netsh falha: pede o UAC UMA vez, executando apagar+criar
    num unico cmd elevado, e confirma com show rule ao final. Recusar o UAC
    cai no comando assistido do chamador (RF-FW-08/15). Em instalacao
    silenciosa nenhum prompt e mostrado - a regra existente e preservada. }
  if WizardSilent then
    Exit;
  Result := ShellExec('runas', ExpandConstant('{sys}\cmd.exe'),
    '/c netsh ' + ApagarParams + ' & netsh ' + AdicionarParams, '',
    SW_HIDE, ewWaitUntilTerminated, Codigo) and (Codigo = 0);
  if Result then
  begin
    Result := Exec(Netsh, MostrarParams, '', SW_HIDE, ewWaitUntilTerminated,
      Codigo) and (Codigo = 0);
    if not Result then
      Log('PrintGest: regra de firewall elevada nao confirmada.');
  end;
end;

{ Autostart do daemon no modo SERVIDOR: tarefa agendada ONSTART como SYSTEM
  sobe o PrintGestAPI.exe no boot, antes de qualquer login — as estacoes nao
  dependem de alguem abrir o desktop na maquina servidora. Esta tarefa e a
  DONA do daemon; o desktop e so contingencia e nunca mata o processo
  SYSTEM (daemon.py: espera a sonda /health). Best-effort: falha so vai
  para o log (o desktop continua subindo sob demanda). }
procedure GarantirTarefaDaemon;
var
  Codigo: Integer;
  Params: String;
begin
  Params := '/Create /TN "' + NomeTarefaAgendada + '" /TR "\"' +
    ExpandConstant('{app}\PrintGestAPI\PrintGestAPI.exe') + '\"" ' +
    '/SC ONSTART /RU SYSTEM /RL HIGHEST /F';
  if Exec(ExpandConstant('{sys}\schtasks.exe'), Params, '', SW_HIDE,
    ewWaitUntilTerminated, Codigo) and (Codigo = 0) then
    Log('PrintGest: autostart do daemon criado (tarefa ' +
      NomeTarefaAgendada + ', ONSTART/SYSTEM).')
  else
    Log('PrintGest: schtasks nao criou o autostart (codigo ' +
      IntToStr(Codigo) + ') — o desktop sobe o daemon sob demanda.');
end;

{ Remove a tarefa de autostart (modo Estacao ou desinstalacao): sem isto, a
  maquina viraria "servidora fantasma" subindo API sem ninguem precisar. }
procedure RemoverTarefaDaemon;
var
  Codigo: Integer;
begin
  if Exec(ExpandConstant('{sys}\schtasks.exe'),
    '/Delete /TN "' + NomeTarefaAgendada + '" /F', '', SW_HIDE,
    ewWaitUntilTerminated, Codigo) then
    Log('PrintGest: autostart do daemon removido (codigo ' +
      IntToStr(Codigo) + '; 1 = nao existia).');
end;

{ O .env mora na pasta do programa (legivel por qualquer usuario local por
  padrao): remove a heranca e concede acesso so a SYSTEM, Administradores e
  ao usuario que instalou (o mesmo que roda o daemon). Best-effort: falha so
  vai para o log — o .env continua utilizavel pelo instalador/daemon atual. }
procedure RestringirEnv(const Caminho: String);
var
  Codigo: Integer;
begin
  if not FileExists(Caminho) then
    Exit;
  if Exec(ExpandConstant('{sys}\icacls.exe'),
    '"' + Caminho + '" /inheritance:r /grant:r ' +
    '*S-1-5-18:F *S-1-5-32-544:F "' + ExpandConstant('{username}') + ':F"',
    '', SW_HIDE, ewWaitUntilTerminated, Codigo) then
    Log('PrintGest: ACL do .env restrita a SYSTEM/Admin/' +
      ExpandConstant('{username}') + ' (codigo ' + IntToStr(Codigo) + ').')
  else
    Log('PrintGest: NAO foi possivel restringir a ACL de ' + Caminho + '.');
end;

{ Pastas de dados sensiveis (PostgreSQL com os hashes; TLS com a chave
  privada): users-modify as deixaria legiveis por qualquer usuario local.
  Restringe a arvore inteira a SYSTEM, Administradores e ao usuario
  instalador (o mesmo perfil que roda o daemon). Best-effort. }
procedure RestringirArvore(const Pasta, Rotulo: String);
var
  Codigo: Integer;
begin
  if not DirExists(Pasta) then
    Exit;
  if Exec(ExpandConstant('{sys}\icacls.exe'),
    '"' + Pasta + '" /inheritance:r /grant:r ' +
    '*S-1-5-18:F *S-1-5-32-544:F "' + ExpandConstant('{username}') + ':F" /T /C',
    '', SW_HIDE, ewWaitUntilTerminated, Codigo) then
    Log('PrintGest: ACL da pasta ' + Rotulo + ' restrita a SYSTEM/Admin/' +
      ExpandConstant('{username}') + ' (codigo ' + IntToStr(Codigo) + ').')
  else
    Log('PrintGest: NAO foi possivel restringir a ACL da pasta ' + Rotulo + '.');
end;

procedure RestringirPastaPostgres;
begin
  RestringirArvore(ExpandConstant('{app}\postgres'), 'do PostgreSQL');
end;

procedure RestringirPastaTls;
begin
  RestringirArvore(
    ExpandConstant('{app}\PrintGestAPI\tls'), 'TLS (chave privada)');
end;

{ Migracao AppData -> Program Files (0.6.6+): copia o .env da instalacao
  antiga por-usuario quando a nova ainda nao tem um. Nunca sobrescreve. }
function MigrarEnvAntigo(const NovoArquivo, AntigoArquivo: String): Boolean;
var
  ElevadoAntigo: String;
  AntigoTls: String;
  NovoTls: String;
begin
  Result := False;
  ElevadoAntigo := ExpandConstant(AntigoArquivo);
  if FileExists(ElevadoAntigo) and not FileExists(NovoArquivo) then
  begin
    Result := FileCopy(ElevadoAntigo, NovoArquivo, False);
    if Result then
      Log('PrintGest: .env migrado da instalacao antiga em AppData.');
  end;
  { Certificado antigo acompanham para nao trocar o PIN das estacoes
    (so existe na instalacao SERVIDOR antiga: pasta tls ao lado do .env). }
  AntigoTls := ExtractFilePath(ElevadoAntigo) + 'tls';
  NovoTls := ExpandConstant('{app}\PrintGestAPI\tls');
  if DirExists(AntigoTls) then
  begin
    ForceDirectories(NovoTls);
    FileCopy(AntigoTls + '\servidor.crt', NovoTls + '\servidor.crt', False);
    FileCopy(AntigoTls + '\servidor.key', NovoTls + '\servidor.key', False);
  end;
end;

{ Limpa o autostart legado em HKLM gravado pelo instalador ate a 0.6.45
  (Root: HKA em modo admin = HKLM): sem isto, instalacao ja duplicada
  continuaria abrindo dois PrintGest.exe a cada logon. A entrada HKCU do
  usuario NAO e tocada aqui — ela e a que deve ficar (dono unico = app).
  Best-effort: falha so vai para o log. }
procedure LimparAutostartLegado;
begin
  if RegDeleteValue(HKLM,
    'Software\Microsoft\Windows\CurrentVersion\Run', 'PrintGest') then
    Log('PrintGest: autostart legado removido de HKLM\...\Run (duplicava com o HKCU do app).');
  { Visao 32-bit, se alguma versao antiga tiver gravado nela. }
  if RegDeleteValue(HKLM,
    'Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run',
    'PrintGest') then
    Log('PrintGest: autostart legado removido de HKLM\WOW6432Node\...\Run.');
end;

{ Desinstalacao: nao deixar autostart orfao. HKLM legado (todas as visoes)
  e a HKCU do usuario que esta desinstalando. HKCU de outros perfis nao e
  alcancavel daqui — sobra entrada apontando para exe removido, inofensiva
  (o Windows ignora) e some se o usuario reinstalar/abrir o app. }
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep <> usUninstall then
    Exit;
  LimparAutostartLegado;
  if RegDeleteValue(HKCU,
    'Software\Microsoft\Windows\CurrentVersion\Run', 'PrintGest') then
    Log('PrintGest: autostart removido de HKCU\...\Run na desinstalacao.');
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  EnvPath: String;
  EnvApiPath: String;
  Template: String;
  Conteudo: AnsiString;
  ConteudoStr: String;
  Endereco: String;
  ArquivoSaida: String;
  CertOrigem: String;
  CertDestino: String;
  Pin: String;
  CnpjDigitado: String;
  CodigoSaida: Integer;
  Linhas: TStringList;
begin
  { Antes de copiar os arquivos: raiz fora de Program Files ja nasce com a
    ACL restrita (ver RestringirRaizApp). }
  if CurStep = ssInstall then
  begin
    RestringirRaizApp;
    Exit;
  end;
  if CurStep <> ssPostInstall then
    Exit;

  { Antes de qualquer Exit de ramo: instalacao/atualizacao sempre limpa o
    autostart legado em HKLM (ver LimparAutostartLegado) e reafirma a ACL
    da raiz (idempotente; cobre pastas criadas depois do ssInstall). }
  LimparAutostartLegado;
  RestringirRaizApp;

#if ModoInstalacao == "estacao"
  ModoEstacaoFinal := True;
#elif ModoInstalacao == "servidor"
  ModoEstacaoFinal := False;
#else
  if WizardSilent then
    ModoEstacaoFinal := ModoEstacaoInstalado
  else
    ModoEstacaoFinal := RbEstacao.Checked;
#endif

  { Servidor escolhido = rede ligada e porta liberada, tambem no silencioso:
    nao depende mais do marcador nem de checkbox esquecido marcado. }
  ModoRedeFinal := not ModoEstacaoFinal;

  { Marcador para preservar o modo nas proximas atualizacoes silenciosas. }
  if ModoEstacaoFinal then
    SaveStringToFile(ExpandConstant('{app}\modo.txt'), 'estacao', False)
  else
    SaveStringToFile(ExpandConstant('{app}\modo.txt'), 'servidor', False);

  { O template de credenciais NUNCA permanece no disco, em nenhum dos modos. }
  Template := ExpandConstant('{app}\PrintGestAPI\config-servidor.txt');
  EnvApiPath := ExpandConstant('{app}\PrintGestAPI\.env');
  EnvPath := ExpandConstant('{app}\PrintGest\.env');

  { A arvore do PG embarcado (data/logs/dumps) nao fica legivel a qualquer
    usuario local: so SYSTEM/Admin/usuario instalador (ver RestringirPastaPostgres).
    Idem a pasta TLS (servidor.key em claro): ver RestringirPastaTls. }
  RestringirPastaPostgres;
  RestringirPastaTls;

  if ModoEstacaoFinal then
  begin
    if FileExists(Template) then
      DeleteFile(Template);

    { Migracao AppData -> Program Files: preserva o endereco ja configurado. }
    MigrarEnvAntigo(EnvPath,
      '{localappdata}\Programs\PrintGest\PrintGest\.env');
    { Estacao nao sobe daemon: remove autostart leftover de instalacao
      servidora anterior nesta maquina (se houver). }
    RemoverTarefaDaemon;

    Endereco := Trim(EdEndereco.Text);

    { Atualizacao silenciosa (Fase 2): a pagina nao aparece, entao Endereco vem
      vazio. NUNCA sobrescrever um .env existente — isso apagaria o endereco do
      servidor da grafica. Instalacao nova sem .env segue gravando o padrao. }
    if (Endereco = '') and FileExists(EnvPath) then
    begin
      RestringirEnv(EnvPath);
      Log('PrintGest: atualizacao silenciosa - preservando .env da estacao.');
      Exit;
    end;

    { 127.0.0.1 e LOOPBACK: nesta maquina (a estacao) nao ha daemon. Antes o
      assistente gravava esse valor quando o campo ficava vazio e a estacao
      tentava conectar a si mesma. Agora o endereco e obrigatorio. }
    if (Pos('127.0.0.1', Endereco) > 0) or
       (Pos('localhost', Lowercase(Endereco)) > 0) then
    begin
      MsgBox('Endereco invalido: 127.0.0.1/localhost aponta para esta propria '
        + 'estacao. Informe o IP do servidor na rede (ex.: 192.168.0.10:8765). '
        + 'A tela "Conectar ao servidor" sera aberta para você informar.',
        mbError, MB_OK);
      Endereco := '';
    end;

    if Endereco = '' then
    begin
      { Instalacao nova sem endereco: nao inventa loopback. A tela "Conectar
        ao servidor" abre em branco e pede o IP correto ao operador. }
      SaveStringToFile(EnvPath, 'PRINTGEST_MODO_ESTACAO=sim' + #13#10, False);
      RestringirEnv(EnvPath);
      Exit;
    end;

    { D-LAN-02: com TLS, o endereco so e aceito se o certificado publico do
      servidor e o PIN tiverem sido entregues pelo administrador. Nunca cair
      para HTTP silenciosamente (RF-LAN-03). }
    if ChTls.Checked then
    begin
      CertOrigem := Trim(EdCert.Text);
      Pin := Trim(EdPin.Text);
      if (CertOrigem = '') or (Length(Pin) <> 64) then
      begin
        MsgBox('TLS habilitado: informe o certificado publico do servidor e o '
          + 'PIN SHA-256 (64 caracteres).', mbError, MB_OK);
        Exit;
      end;
      if not FileExists(CertOrigem) then
      begin
        MsgBox('Certificado do servidor nao encontrado: ' + CertOrigem,
          mbError, MB_OK);
        Exit;
      end;
      CertDestino := ExpandConstant('{app}\PrintGest\servidor.crt');
      if not FileCopy(CertOrigem, CertDestino, False) then
      begin
        MsgBox('Nao foi possivel copiar o certificado do servidor para a '
          + 'estacao.', mbError, MB_OK);
        Exit;
      end;
      SaveStringToFile(EnvPath,
        'PRINTGEST_API_URL=' + Endereco + #13#10 +
        'PRINTGEST_MODO_ESTACAO=sim' + #13#10 +
        'PRINTGEST_TLS=true' + #13#10 +
        'PRINTGEST_TLS_CERT=' + CertDestino + #13#10 +
        'PRINTGEST_TLS_PIN=' + Pin + #13#10, False);
    end
    else
      SaveStringToFile(EnvPath,
        'PRINTGEST_API_URL=' + Endereco + #13#10 +
        'PRINTGEST_MODO_ESTACAO=sim' + #13#10, False);
    RestringirEnv(EnvPath);
  end
  else
  begin
    { Servidor: credenciais gravadas SOMENTE aqui, e nunca sobre um .env
      existente (atualizacao preserva tenant/credenciais ajustadas). }
    { Migracao AppData -> Program Files: o .env (tenant) antigo vence o template. }
    MigrarEnvAntigo(EnvApiPath,
      '{localappdata}\Programs\PrintGest\PrintGestAPI\.env');
    if FileExists(Template) then
    begin
      if (not FileExists(EnvApiPath)) and
         LoadStringFromFile(Template, Conteudo) then
        SaveStringToFile(EnvApiPath, Conteudo, False);
      DeleteFile(Template);
    end;

    { Servidor que atende estacoes: o template vem com 127.0.0.1 (seguro para
      maquina unica). Aqui o operador optou explicitamente por rede. }
    if ModoRedeFinal then
    begin
      if FileExists(EnvApiPath) and LoadStringFromFile(EnvApiPath, Conteudo) then
      begin
        ConteudoStr := Conteudo;
        StringChange(ConteudoStr,
          'PRINTGEST_API_HOST=127.0.0.1', 'PRINTGEST_API_HOST=0.0.0.0');
        SaveStringToFile(EnvApiPath, ConteudoStr, False);
      end;
      SaveStringToFile(ExpandConstant('{app}\rede.txt'), 'rede', False);
    end
    else
      DeleteFile(ExpandConstant('{app}\rede.txt'));

    { Troca de estacao legada para servidor: remove o .env da estacao. }
    if (not WizardSilent) and FileExists(EnvPath) then
      DeleteFile(EnvPath);

    { D-LAN-02: TLS habilitado no servidor e certificado por instalacao.
      O diretorio fica dentro da pasta do aplicativo para que a atualizacao
      reaproveite o MESMO certificado (e o mesmo PIN) - trocar o PIN quebraria
      as estacoes. }
    GarantirLinhaEnv(EnvApiPath, 'PRINTGEST_TLS', 'true');
    GarantirLinhaEnv(EnvApiPath, 'PRINTGEST_TLS_DIRETORIO',
      ExpandConstant('{app}\PrintGestAPI\tls'));

    { CNPJ do wizard: so quando PREENCHIDO. Vazio
      preserva a linha existente do .env (atualizacao) ou o fallback do
      backend (cofre local da ativacao -> legado). E o que amarra ESTA
      instalacao ao inquilino do cliente: sem ele, um .env novo nascia sem
      inquilino (ou demo) e o login - escopado por tenant - nao reconhecia
      o usuario que existe no banco do cliente. }
    CnpjDigitado := NormalizarCnpj(Trim(EdCnpj.Text));
    if (not WizardSilent) and (CnpjDigitado <> '') then
    begin
      if CnpjFormatoValido(CnpjDigitado) then
      begin
        GarantirLinhaEnv(EnvApiPath, 'PRINTGEST_EMPRESA_CNPJ', CnpjDigitado);
        Log('PrintGest: PRINTGEST_EMPRESA_CNPJ gravado no .env do servidor.');
      end
      else
        Log('PrintGest: CNPJ do wizard com formato invalido - NAO gravado.');
    end;

    ArquivoSaida := ExpandConstant('{tmp}\printgest-tls.txt');
    if FileExists(ArquivoSaida) then
      DeleteFile(ArquivoSaida);
    if Exec(ExpandConstant('{app}\PrintGestAPI\PrintGestAPI.exe'),
      '--gerar-certificado=' + ArquivoSaida, '', SW_HIDE,
      ewWaitUntilTerminated, CodigoSaida) and FileExists(ArquivoSaida) then
    begin
      Linhas := TStringList.Create;
      try
        Linhas.LoadFromFile(ArquivoSaida);
        if Linhas.Count >= 2 then
        begin
          CertOrigem := Trim(Linhas[0]);
          Pin := Trim(Linhas[1]);
          if FileExists(CertOrigem) and (Length(Pin) = 64) then
          begin
            FileCopy(CertOrigem,
              ExpandConstant('{app}\PrintGestAPI\servidor.crt'), False);
            SaveStringToFile(ExpandConstant('{app}\PrintGestAPI\tls_pin.txt'),
              Pin, False);
            Log('PrintGest: certificado TLS provisionado (pin ' + Pin + ').');
            { O desktop DESTA maquina (modo servidor) tambem fala HTTPS em
              loopback: sem isto ele continuaria em HTTP contra um daemon
              que so serve TLS. So variaveis publicas (cert + hash do pin). }
            if not FileExists(EnvPath) then
              SaveStringToFile(EnvPath,
                'PRINTGEST_TLS=true' + #13#10 +
                'PRINTGEST_TLS_CERT='
                  + ExpandConstant('{app}\PrintGestAPI\servidor.crt') + #13#10 +
                'PRINTGEST_TLS_PIN=' + Pin + #13#10, False)
            else
            begin
              GarantirLinhaEnv(EnvPath, 'PRINTGEST_TLS', 'true');
              GarantirLinhaEnv(EnvPath, 'PRINTGEST_TLS_CERT',
                ExpandConstant('{app}\PrintGestAPI\servidor.crt'));
              GarantirLinhaEnv(EnvPath, 'PRINTGEST_TLS_PIN', Pin);
            end;
          end;
        end;
      finally
        Linhas.Free;
      end;
    end
    else
      MsgBox('Nao foi possivel provisionar o certificado TLS agora. O '
        + 'servidor ira gera-lo no primeiro inicio; copie servidor.crt e o '
        + 'PIN para as estacoes antes de conecta-las.', mbError, MB_OK);

    { RF-FW: somente o modo SERVIDOR abre porta — automaticamente, toda
      instalacao/atualizacao em modo Servidor (bind 0.0.0.0 + regra): }
    if GarantirRegraFirewall(PortaDoDaemon) then
      Log('PrintGest: regra ' + NomeRegraFirewall + ' criada (TCP ' +
        IntToStr(PortaDoDaemon) + ', qualquer perfil, LocalSubnet).')
    else
      MsgBox('Nao foi possivel criar a regra de firewall do PrintGest. '
        + 'Abra um Prompt de Comando como Administrador neste computador e '
        + 'execute:' + #13#10 + #13#10 +
        'netsh advfirewall firewall add rule name="PrintGest Local API" ' +
        'dir=in action=allow protocol=TCP localport=' +
        IntToStr(PortaDoDaemon) + ' profile=any remoteip=LocalSubnet' + #13#10 + #13#10 +
        'Sem a regra, as estacoes da mesma rede podem nao alcancar a API.',
        mbError, MB_OK);

    { Autostart no boot (R09b): o daemon sobe sozinho como SYSTEM antes de
      qualquer login — as estacoes nao dependem do desktop do servidor. }
    GarantirTarefaDaemon;

    { .env do servidor (+ desktop local): leitura restrita apos todas as
      escritas/migracoes desta instalacao (ver RestringirEnv). }
    RestringirEnv(EnvApiPath);
    RestringirEnv(EnvPath);
  end;
end;
