# Guia de integração — Servidor × Estação

Como montar e operar o PrintGest em rede local: um computador **Servidor**
por CNPJ/licença e estações que falam com ele pela LAN. Vale para a
homologação em gráfica real e para clientes finais.

## 1. Visão geral e premissas

- **1 Servidor por empresa (CNPJ)**: é onde moram o banco (PostgreSQL local
  embarcado, operacional offline), a licença e os usuários. O Neon é
  backup/consolidação — nunca o banco operacional de uma instalação nova.
- **Estações são só o desktop**: sem daemon, sem PostgreSQL, sem credencial
  de banco. A estação fala com o Local API Service do servidor em
  **TCP 8765**, sempre com **TLS** (certificado autoassinado da instalação +
  PIN SHA-256 conferido a cada conexão, fail-closed).
- **Instaladores separados por papel** (mesma pasta `C:\Program Files\PrintGest`
  nas duas máquinas — é o mesmo produto; o que muda é o papel):
  - `PrintGest-Servidor-Setup-<versão>.exe`
  - `PrintGest-Estacao-Setup-<versão>.exe`
- Instalar um papel por cima do outro **aborta** de propósito: desinstale o
  papel atual antes de trocar (os dados são preservados na desinstalação).
- Sem internet a operação continua (PDV offline); internet só é necessária
  para ativação/renovação de licença e busca de atualização.

## 2. Requisitos de rede

- Todos os PCs na **mesma rede local** (IPv4 — use o endereço IPv4, não nome
  nem IPv6).
- Porta **8765/TCP liberada só na LAN**: o instalador do servidor já cria a
  regra de firewall do Windows (`PrintGest Local API`, perfil qualquer,
  origem `LocalSubnet`) e a tarefa de autostart (`PrintGest Local API`).
- **IP do servidor estável**: fixe o IP na placa do servidor ou crie reserva
  DHCP para ele no roteador — se o IP mudar, as estações perdem o servidor
  (a tela *Conectar ao Servidor* corrige o endereço, sem trocar certificado/PIN).

## 3. Passo 1 — o Servidor

1. Rode `PrintGest-Servidor-Setup-<versão>.exe` **somente no servidor**.
2. No wizard, informe o **CNPJ da empresa** (grava o inquilino no `.env` —
   sem isso o login pode cair em outro tenant/banco vazio).
3. Abra o PrintGest no servidor e **ative a licença** (tela de ativação:
   CNPJ + código do RedGest).
4. Confira em **Configurações ▸ Diagnóstico**:
   - `Modo desta instalação: Servidor local`
   - `IP do servidor:` = IPv4 da placa de rede (ex.: `192.168.1.51`)
   - `Bind da API no servidor: 0.0.0.0`
   - `TLS no servidor: Habilitado (pin <64 hex completos>)`
   - `CNPJ do inquilino:` e `Banco (host):` conferem com o esperado.
5. No log do serviço (`PrintGestAPI\logs\printgest-api.log`) deve constar
   **“Servidor ouvindo em 0.0.0.0:8765”**, sem o aviso de *modo estação*
   (ambiente herdado do desktop não força mais loopback — se o aviso
   aparecer, há `PRINTGEST_API_URL`/`PRINTGEST_MODO_ESTACAO` no `.env` ao
   lado do `PrintGestAPI.exe`).
6. Cadastre os usuários em **Funcionários** a partir do servidor. Cada
   funcionário define a própria senha no **primeiro acesso** com o código de
   posse entregue pela gestão (botão *Gerar código* na ficha do usuário para
   contas legadas sem código).
7. Exporte o par de confiança para as estações:
   **Diagnóstico ▸ Exportar certificado (.crt)** (salva `servidor.crt`) e
   **Copiar PIN do servidor** (64 caracteres). Certificado público + PIN não
   são segredos — são justamente o que a estação precisa instalar.

O daemon sobe sozinho no boot (tarefa agendada, sem abrir o desktop) e as
estações são atendidas automaticamente.

## 4. Passo 2 — a Estação

1. Rode `PrintGest-Estacao-Setup-<versão>.exe` **somente na estação**.
   (Se a máquina já foi servidor, o instalador aborta pedindo desinstalar
   antes — comportamento esperado.)
2. No wizard (tela **Instalacao da Estacao**):
   - **Endereço do servidor:** `<IPv4-do-servidor>:8765`
     (ex.: `192.168.1.51:8765`; nunca `127.0.0.1` — isso aponta para a
     própria estação);
   - **Conexão HTTPS/TLS:** marcada;
   - **Certificado público do servidor:** caminho do `servidor.crt`
     exportado no passo 3;
   - **PIN SHA-256:** os 64 caracteres completos copiados do servidor.
   O wizard valida endereço, existência do `.crt` e formato do PIN **antes**
   de avançar — campo em branco não instala pela metade.
3. Faça login com um usuário **criado no servidor** (primeiro acesso pelo
   botão *Primeiro acesso — definir senha*, com o código de posse).
4. Confira na barra de status: `Servidor: <IP>:8765 • online`.

O que o wizard grava na estação (`PrintGest\.env` + `servidor.crt` ao lado do
exe): `PRINTGEST_API_URL`, `PRINTGEST_MODO_ESTACAO=sim`, `PRINTGEST_TLS=true`,
`PRINTGEST_TLS_CERT`, `PRINTGEST_TLS_PIN`. A tela **Conectar ao Servidor**
(pós-login/acesso) troca **só o endereço** — certificado/PIN novos exigem
reinstalar pelo wizard da estação.

## 5. Atualizações

- Cada papel baixa **só o seu** instalador (manifestos
  `latest-servidor.json` / `latest-estacao.json`; o desktop valida o papel
  do arquivo e nunca cruza).
- **Beta** é pré-release: não notifica sozinha — instale manualmente os
  setups da release. *Verificar atualização* no menu do usuário força a
  checagem.
- Ordem recomendada: **servidor primeiro, estações depois** (mesma versão
  dos dois lados; divergência aparece como erro de protocolo HTTP×HTTPS).

## 6. Diagnóstico e coleta de evidência

- **Tela Diagnóstico** (Configurações ▸ Diagnóstico, admin): identidade do
  servidor, bind, versão, CNPJ do inquilino, host do banco e PIN completo.
  *Copiar diagnóstico* gera o texto de suporte.
- **Log do servidor:** `PrintGestAPI\logs\printgest-api.log` (bind resolvido,
  modo estação detectado, startup).
- **Log do desktop:** `PrintGest\logs\printgest.log` (boot, conexão, TLS).
- Tela **Conectar ao Servidor** mostra o erro cru traduzido (protocolo ×
  certificado × sem resposta) — copie o texto exato ao escalar suporte.

## 7. Troubleshooting

| Sintoma | Causa provável | Ação |
|---|---|---|
| “Protocolo diferente (HTTP x HTTPS)” na abertura | Estação instalada **sem TLS** falando HTTP com servidor HTTPS; ou versões desencontradas | Reinstale a estação com TLS marcado + certificado/PIN do servidor; se ambos têm TLS, atualize servidor e estação para a mesma versão |
| “Certificado não pôde ser validado / PIN divergente” | Certificado do servidor renovado ou PIN errado/truncado | No servidor: **Exportar certificado** + **Copiar PIN** atuais; reinstale a estação com o par novo |
| Erro cita `daemon (127.0.0.1:8765)` numa estação | Instalação da estação sem endereço/TLS (bootou como servidor local) ou setup errado | Rode o setup **de Estação** com endereço + certificado + PIN (0.6.27+ valida no wizard) |
| “Servidor indisponível / sem resposta” | Servidor desligado, IP/porta errados, firewall, ou daemon preso em loopback | Confira IP em Diagnóstico; no log do servidor procure “Servidor ouvindo em 0.0.0.0:8765” e ausência do aviso de modo estação; teste `8765` a partir da estação |
| Login “não reconhecido” | Usuário não existe **no tenant/banco deste servidor** | No Diagnóstico do servidor, confira `CNPJ do inquilino` e `Banco (host)`; garanta o CNPJ no wizard da instalação do servidor e crie o usuário nesse servidor |
| Primeiro acesso recusado | Conta legada sem código de posse | Botão *Gerar código* na ficha do usuário (servidor) e entregar ao funcionário |
| Estação perdeu o servidor após queda de energia | IP do servidor mudou (DHCP) | Fixe IP/reserva DHCP; corrija o endereço em *Conectar ao Servidor* |
| PIN “não cabe” no wizard | PIN truncado (`a8a0e642…4ab6`) colado por engano | Use **Copiar PIN do servidor** (64 hex completos) — a partir da 0.6.27 o Diagnóstico exibe o PIN inteiro |

## 8. Segurança operacional

- Certificado público + PIN podem circular pela rede da gráfica (são
  públicos); **a chave privada, o `.env` do servidor e os cofres (`*.dat`)
  nunca saem do servidor**.
- **Não apague `postgres.dat`** no perfil do serviço: ele guarda a credencial
  do PostgreSQL embarcado (cluster SCRAM). Perda exige recuperação manual.
- Nunca copie `.env` de um servidor para outro (tenant/credenciais por
  instalação); cada servidor nasce do template do instalador + CNPJ do wizard.
- Backup operacional = PostgreSQL local (+ dumps agendados); Neon entra como
  consolidação/backup externo, não como substituto do banco local.

## 9. Checklist de homologação (resumo)

- [ ] Servidor instalado com o setup de **Servidor**, CNPJ correto, licença ativa
- [ ] Diagnóstico: bind `0.0.0.0`, IP LAN correto, TLS com PIN completo
- [ ] Log sem aviso de modo estação; `Servidor ouvindo em 0.0.0.0:8765`
- [ ] Certificado exportado e PIN copiado a partir do servidor
- [ ] Estação com o setup de **Estação**: endereço `IP:8765` + `.crt` + PIN 64
- [ ] Login da estação com usuário do servidor (primeiro acesso com código)
- [ ] Barra de status da estação: `online` no IP do servidor
- [ ] Estação **não** sobe daemon local (sem `PrintGestAPI` rodando nela)
