# D-LAN-02 — Estratégia de certificado TLS e confiança na LAN

**Status:** Proposta para aprovação · **Data:** 07/12/2026 · **Responsáveis pela aprovação (PRD §12):** Segurança + Engenharia · **Prazo (PRD §12):** antes do piloto · **Dependência:** D-LAN-01 aprovada (porta TCP **8765**).

**Relacionada a:** R11 (`docs/varredura-conexao-servidor-estacao.md:442`) · RF-LAN-02/03/05/27 · RF-FW-02/10/11 · RF-INST-02/08/29 · RF-NF-04 · §9.1/§9.2/§9.3 · §10.1.8 · §11 ("Certificado TLS local não confiável").

> Esta é uma **proposta de decisão**, não uma implementação. Nenhum código ou configuração foi alterado.

---

## 1. Problema

O fluxo empacotado é HTTP puro:

- `backend/run_server.py:176-182` chama `uvicorn.run(...)` **sem** `ssl_keyfile`/`ssl_certfile`;
- `desktop/printgest/core/api.py:63-75` (`base_url_padrao`) prefixa `http://` quando o endereço não traz esquema;
- o instalador grava o endereço do servidor sem esquema (`installer/PrintGest.iss:382,450`);
- não há validação de certificado nem pinning no cliente.

Resultado (R11): token de sessão, clientes, preços e salários trafegam em claro na rede da gráfica. O PRD v3.4 exige que **o transporte de produção use TLS também na LAN** e que a instalação do servidor **provisione certificado local e mecanismo de confiança/pinning** (RF-LAN-02), com validação obrigatória no cliente e **proibição de desabilitar a validação como solução permanente** (RF-LAN-03).

**Qualificação:** o cliente HTTP já aceita `https://` quando o endereço traz esquema — a capacidade técnica existe; falta o provisionamento e a confiança no fluxo empacotado. O aceite em produção (critério §10.1.8: "Certificado inválido é tratado como erro de segurança, não ignorado") depende desta decisão.

---

## 2. Restrições que a decisão precisa respeitar

1. **RF-LAN-03:** proibido `verify=False` ou equivalente como solução permanente — inclusive após erro de certificado.
2. **RF-LAN-14:** o cliente não pode trocar silenciosamente de servidor; troca de certificado é evento de segurança, não de conveniência.
3. **RF-LAN-27:** a interface precisa diferenciar "certificado inválido" de "servidor não encontrado", "conexão recusada", "timeout", "sessão expirada" e "erro interno".
4. **RF-INST-08/10/11:** chave privada e segredos **fora** de `Program Files` e de arquivos de texto puro; o repositório já tem cofre DPAPI (`backend/app/core/cofre_integracoes.py`, chaves `credencial`/`certificado`) que pode abrigar a chave.
5. **RF-NF-04:** nada de segredo em logs; o `log_seguranca.py` já mascara padrões sensíveis.
6. **RF-FW-02/10/11:** a porta é 8765; trocar porta deve atualizar serviço, identificação TLS, clientes e firewall de forma coordenada.
7. **RF-LAN-12 / D-M1:** tablets são estações compatíveis; navegadores não oferecem pinning equivalente ao do cliente desktop — a estratégia precisa tratá-los explicitamente.

---

## 3. Opções avaliadas

| Opção | Descrição | Vantagens | Limitações | Veredito |
| --- | --- | --- | --- | --- |
| **A — Certificado autoassinado por instalação + pinning no cliente desktop** | O instalador gera certificado com SAN contendo `DNS:<hostname>`, `IP:<ip LAN>`, `IP:127.0.0.1` e `localhost`; instala o certificado no store de confiança do Windows e entrega o pin (SHA-256 do DER do certificado) ao cliente em arquivo assinado/cofre. | Autocontido, funciona sem internet, atende RF-LAN-02 literalmente, não depende de DNS público, permita rotação controlada. | Exige instalar certificado no store (privilégio); pinning precisa de janela de sobreposição na renovação; tablets exigem importação da CA. | **Recomendada para o piloto/beta.** |
| **B — CA privada da gráfica/empresa** | Certificados emitidos por CA interna (Windows AD CS ou CA local) com distribuição da CA por GPO/importação. | Renovação centralizada, auditoria, escala para muitas unidades; resolve tablets mais facilmente que A. | Exige infraestrutura de CA que a gráfica rápida normalmente não tem; fora do controle do instalador. | **Alvo de migração futura** para Enterprise; não bloqueia o piloto. |
| **C — Certificado público (Let's Encrypt / ACME)** | Certificado válido para um hostname público que resolve para o IP LAN. | Confiança universal, sem store customizado, funciona em tablets. | Renovação depende de internet e de DNS/HTTP-01 ou DNS-01; IP LAN não é elegível; contraria a premissa de operação independente de internet. | **Rejeitada** para LAN. |
| **D — Proxy TLS externo (reverseproxy já configurado)** | `uvicorn` continua HTTP em loopback; um proxy na mesma máquina termina TLS com certificado próprio. | O cliente já aceita `https://`; mudança mínima no backend. | Não atende RF-LAN-02 ("a instalação do servidor provisiona certificado local"); desloca a responsabilidade para fora do instalador e do painel de saúde; não resolve pinning. | **Exceção documentada**, aceitável apenas como configuração assistida, não como padrão. |

---

## 4. Proposta recomendada (detalhamento da Opção A)

### 4.1 Geração e instalação no servidor

1. **Geração:** na instalação do servidor, gerar par de chaves (RSA 2048 ou ECDSA P-256) e certificado autoassinado com:
   - `CN=<hostname da máquina>`;
   - `subjectAltName`: `DNS:<hostname>`, `DNS:localhost`, `IP:127.0.0.1`, `IP:<endereço LAN detectado>`;
   - validade longa o suficiente para o ciclo de release (ex.: 825 dias), com renovação automática 30 dias antes do vencimento;
   - `basicConstraints=CA:FALSE`, `keyUsage=digitalSignature,keyEncipherment`, `extendedKeyUsage=serverAuth`.
   - **Nota de implementação:** `cryptography==43.*` hoje está apenas em `backend/requirements-dev.txt`; gerar no runtime exige movê-lo para as dependências de execução **ou** gerar o certificado no empacotamento e distribuí-lo já pronto. Escolher uma das duas antes de codificar.
2. **Armazenamento:** chave privada no cofre DPAPI existente (`cofre_integracoes`, chave `certificado`); se for necessário arquivo, gravá-lo em `C:\ProgramData\PrintGest\tls\` com ACL restritiva (`SYSTEM`, `Administrators`, conta de serviço do PrintGest) — **nunca** em `Program Files` (RF-INST-08) e nunca em texto puro (RF-INST-11).
3. **Confiança:** instalar o certificado no store `Root` do usuário (`certutil -addstore -user Root`) quando o instalador rodar com `PrivilegesRequired=lowest`; se houver privilégio administrativo, `LocalMachine\Root`. Se não for possível, **falhar de forma explícita** com procedimento assistido (espelho do RF-FW-08), sem nunca cair para HTTP.
4. **Backend:** `uvicorn.run(..., ssl_certfile=..., ssl_keyfile=...)` em `backend/run_server.py:176-182`, usando a porta 8765. Health check permanece sem segredos.

### 4.2 Confiança e pinning no cliente desktop

1. **Base URL:** `base_url_padrao()` (`desktop/printgest/core/api.py:63-75`) passa a prefixar `https://` e a usar `PORTA_PADRAO = 8765`.
2. **Contexto TLS:** o cliente HTTP (`_novo_cliente`, `api.py:28-42`) deixa de depender apenas de `trust_env=False` e passa a usar um contexto que confia **somente** no certificado/CA da instalação; `verify` é sempre explícito e verdadeiro.
3. **Pin:** o instalador grava o **SHA-256 do DER do certificado** em local protegido; o cliente confia somente nesse certificado (efetivamente um pin de certificado) e valida o arquivo entregue contra o pin antes de conectar. Divergência = erro de segurança (RF-LAN-27), nunca retry com validação desligada (RF-LAN-03). *Implementado em 08/12 com SHA-256 do certificado em vez de SPKI: o cliente desktop não tem `cryptography` e o pin de certificado atende ao mesmo objetivo.*
4. **Distribuição do pin:** arquivo de configuração emitido no mesmo ato da instalação e assinado/verificado pelo instalador; o pin **nunca** vem da própria resposta TLS (isso seria auto-confiança).
5. **Rotação:** renovação gera novo par; manter janela com **dois pins válidos** (antigo + novo) até que todas as estações tenham recebido o novo. A troca é coordenada com a atualização do cliente (RF-FW-11).
6. **Tela de conexão** (`desktop/printgest/ui/conexao.py`): exibir "certificado confiável/inválido", versão do servidor e resultado do teste (§9.1); mensagens distintas para §9.2.

### 4.3 Tablets / cliente web (§4.1, D-M1)

Navegadores não permitem o mesmo esquema de pinning do cliente desktop. Para tablets:

- **Curto prazo:** importar o certificado/CA da unidade no dispositivo (mesmo material da Opção A) e exigir `https://<ip>:8765` com hostname/SAN coerente; sem importação, o navegador mostra aviso e a conexão é tratada como inválida — **não** suprimir o aviso.
- **Antes do aceite de UX (RF-NF-09):** definir navegadores suportados, resolução mínima e se o cliente tablet será PWA ou aplicativo (D-M1). Se PWA, considerar migrar a unidade para a **Opção B** (CA privada), que é mais amigável a navegadores.
- A tecnologia do cliente tablet **não** está aprovada; esta proposta não a escolhe.

### 4.4 Painel de saúde e diagnóstico

Acrescentar ao painel (§9.3): estado do certificado (válido/inválido, emissor, validade, pin ativo), porta 8765 em escuta, presença/ausência da regra de firewall, e diferença entre "regra existe" e "conectividade comprovada" (RF-FW-09). Nenhum segredo ou chave privada aparece no diagnóstico; segue RF-NF-04.

---

## 5. Critérios de aceite desta decisão

1. Em instalação limpa, o servidor sobe em `https://<ip LAN>:8765` com certificado cujo SAN cobre hostname, IP LAN e loopback.
2. A estação desktop conecta **sem** desabilitar validação; `verify=False` não existe no código final.
3. Certificado inválido, hostname fora do SAN e pin divergente geram **três mensagens distintas** e nenhuma escrita é simulada como concluída (§9.2, RF-LAN-35).
4. Teste de conexão da tela exibe endereço, porta, TLS e resultado (RF-FW-10).
5. Rotação de certificado com janela de dois pins não interrompe estações conectadas, e a renovação é auditada.
6. Chave privada não aparece em `Program Files`, logs, backup de banco, diagnóstico ou arquivo de texto puro (RF-INST-08/11, RF-NF-04).
7. Tablet compatível alcança a API usando material de confiança importado — ou, se PWA, a limitação está explicitamente registrada como dependência de D-M1.
8. Falta de privilégio para instalar o certificado gera instrução assistida, não queda silenciosa para HTTP.

---

## 6. Impacto estimado em código/configuração

| Arquivo | Mudança |
| --- | --- |
| `backend/run_server.py:176-182` | Passar `ssl_certfile`/`ssl_keyfile` ao `uvicorn.run`. |
| `backend/app/core/config.py` | Novos parâmetros de caminho do certificado e validade/renovação; porta 8765 em `:12`. |
| `desktop/printgest/core/api.py:28-42,63-75` | Contexto TLS restrito + checagem de pin; prefixo `https://`; porta 8765. |
| `desktop/printgest/ui/conexao.py` | Estado do certificado e mensagens de erro diferenciadas. |
| `installer/PrintGest.iss` | Geração/instalação do certificado, store de confiança, distribuição do pin, texto do wizard com 8765 e `https://`. |
| `backend/app/core/cofre_integracoes.py` | Reutilizar a chave `certificado` para a chave privada (sem gravar segredo em texto). |
| `docs/topologia_homologacao.md` | Atualizar porta, esquema e instruções de liberação. |
| `backend/requirements*.txt` | `cryptography` precisa estar nas dependências de execução se a geração for em runtime. |

---

## 7. Riscos e pontos que seguem em aberto

- **Privilégio:** instalar no store `Root` pode exigir administrador; o instalador hoje roda com `PrivilegesRequired=lowest` (`PrintGest.iss:30`). Definir se o assistente solicita elevação apenas para esta etapa.
- **Rotação:** sem janela de dois pins, uma renovação quebra estações atualizadas — testar explicitamente.
- **Tablet/PWA:** pinning em navegador não é equivalente; depende de D-M1 e da aprovação de navegadores (RF-NF-09).
- **Exceção D:** se alguma unidade já usar proxy TLS externo, documentar como configuração assistida, sem alterar o padrão da Opção A.
- **Ordem:** esta decisão é pré-requisito da fila de correções (item 4, R11) e de P4.1; sem aprovação, R11 permanece como achado não corrigido.

## 8. Registro de aprovação (PRD §12)

- **Opção aprovada:** A — certificado autoassinado por instalação + pin no cliente.
- **Aprovador:** usuário (responsável indicado: Segurança + Engenharia), em 08/12/2026, com "Prossiga" após a recomendação desta proposta.
- **Justificativa:** autocontida, funciona sem internet, atende RF-LAN-02/03 na LAN e permite rotação controlada; opção B fica como migração futura Enterprise e D como exceção assistida.
- **Versão do documento:** v3.4.0 / revisão 08/12/2026.
- **Estado de execução:** transporte, validação/pinning e distribuição pelo instalador implementados em 08/12 (`backend/app/core/tls_local.py`, `desktop/printgest/core/tls_cliente.py`, `installer/PrintGest.iss`, `scripts/empacotar.ps1`). Falta apenas o teste de aceite em máquina Windows real antes de promover a beta.
