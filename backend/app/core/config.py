import logging

from pydantic_settings import BaseSettings

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    app_name: str = "PrintGest Local API Service"
    version: str = "0.6.48"
    # Fail-closed (AUD-01): sem PRINTGEST_ENV explícito, a instalação é
    # tratada como produção — nunca como desenvolvimento. Dev/teste declaram
    # `PRINTGEST_ENV=dev|test` conscientemente (backend/.env.example, suíte).
    # `local` (instalações empacotadas antigas) também é produção: instalação
    # local na LAN da gráfica não é ambiente de desenvolvimento.
    env: str = "producao"
    # Docs/OpenAPI: desligadas por padrão; ligam só em dev/test explícito ou
    # com este opt-in (PRINTGEST_DOCS_HABILITADAS=true) para diagnóstico.
    docs_habilitadas: bool = False
    # Seguro por padrão: bind apenas em localhost. O instalador fixa
    # 127.0.0.1; uma instalação que servira ESTAÇÕES em rede local sobrescreve
    # com PRINTGEST_API_HOST (ex.: 0.0.0.0) conscientemente.
    api_host: str = "127.0.0.1"
    api_port: int = 8765
    # D-LAN-02 (Opção A): TLS local habilitado pelo instalador do servidor.
    # O campo chama-se `tls` para a env ser PRINTGEST_TLS — o mesmo nome que
    # o instalador, o template do build e o cliente desktop já gravam/lêem.
    # (Como `tls_habilitado`, a env era PRINTGEST_TLS_HABILITADO e o servidor
    # empacotado nunca ligava o TLS.) Padrão desligado para desenvolvimento/CI;
    # instalação de produção NUNCA deve subir com TLS desligado (RF-LAN-02/03).
    tls: bool = False
    tls_diretorio: str = ""

    @property
    def tls_habilitado(self) -> bool:
        """Compatibilidade: leituras antigas de `settings.tls_habilitado`."""
        return self.tls

    @tls_habilitado.setter
    def tls_habilitado(self, valor: bool) -> None:
        self.tls = valor

    database_url: str = (
        "postgresql+psycopg://printgest:printgest@127.0.0.1:5432/printgest"
    )
    cors_origins: list[str] = []
    auto_migrate: bool = True
    # Keep-alive do banco (Neon): ping `SELECT 1` a cada N segundos enquanto o
    # daemon está no ar. O Neon suspende o compute após ~5 min sem atividade
    # (scale-to-zero) e o *cold start* seguinte — somado às conexões do pool
    # mortas — se manifestava como "sistema lento ao salvar" e sessão que o
    # usuário precisava refazer. 120 s mantém o compute acordado; 0 desliga
    # (ex.: banco sempre quente por outro motivo ou plano sem horas ociosas).
    db_keepalive_segundos: int = 120
    # Sessão de usuário (regra de produto): repetir login APENAS ao reiniciar o
    # computador ou no "Sair". O TTL é deslizante (renova quando falta menos da
    # metade — `deps._autenticar`), então 7 dias na prática não expulsa por
    # inatividade no expediente; encerra sessões abandonadas por semanas.
    # Revogação imediata continua existindo: Sair, troca/reset de senha e
    # revogação admin (`usuario_sessao.encerrada`).
    session_ttl_minutes: int = 60 * 24 * 7
    # Teto absoluto da sessão (desde a criação): o TTL deslizante acima não
    # pode virar sessão eterna de dispositivo esquecido. 0 desliga.
    session_max_dias: int = 30
    login_max_falhas: int = 5
    bloqueio_minutos: int = 30
    admin_inicial_login: str = "admin"
    # Sem senha de fábrica no código (AUD-01): vazio = nenhuma senha inicial.
    # Só é usada com `admin_inicial_primeiro_acesso=false`, e nesse caso
    # `validar_producao` exige um valor próprio definido pelo operador.
    admin_inicial_senha: str = ""
    admin_inicial_nome: str = "Administrador"
    # ---------------------------------------------------------------- tenant
    # Banco compartilhado entre gráficas (projeto Neon único): o INQUILINO que
    # esta instalação serve é a empresa com este CNPJ. O bootstrap garante
    # empresa + filial + admin dela, o login busca usuários dentro do
    # inquilino e a licença é por inquilino (licenca.empresa_id).
    # Vazio = modo single-tenant legado (dev/demo, comportamento de antes).
    empresa_cnpj: str = ""
    empresa_razao_social: str = ""
    empresa_filial_nome: str = "Matriz"
    # PONTO DE EXTENSÃO (Receita Federal): identificador cadastral
    # MATRIZ/FILIAL (1=matriz, 2=filial). Vazio = o sistema ainda não tem o
    # dado cadastral e a classificação usa a heurística da ordem 0001,
    # registrando a fonte como "inferido". NUNCA define o papel da instalação.
    empresa_identificador_estabelecimento: str | None = None
    # Instalação nova: o admin nasce sem senha e o operador define a dele na
    # tela "Primeiro acesso" do login. Em dev/testes, desligue para manter a
    # senha definida em `PRINTGEST_ADMIN_INICIAL_SENHA`
    # (`PRINTGEST_ADMIN_INICIAL_PRIMEIRO_ACESSO=false`).
    admin_inicial_primeiro_acesso: bool = True

    redgest_url: str = "http://127.0.0.1:9100"
    redgest_sistema: str = "printgest"
    # Contrato com o RedGest: `c` = Contrato C (chave de produto validada em
    # `/licencas-software/`, vigente) e `b` = Contrato B (`Licenca` v4.0 em
    # `/licencas/`, handshake por CNPJ + código). O default só vira `b` na virada
    # do plano `docs/migracao_redgest_v4.md` (fase M3), depois do piloto.
    redgest_contrato: str = "c"
    # `api_key` do Sistema no RedGest (Contrato C — `/licencas-software/`). É o
    # segredo compartilhado que assina (HMAC-SHA256) cada validação da chave de
    # produto. Sem ele a ativação online não é possível.
    redgest_api_key: str = ""
    # Fingerprint da máquina enviado ao RedGest (doc de integração §7). Vazio =
    # calcula pelo hardware (BIOS UUID / CPU ID / serial da placa-mãe / do disco).
    # Defina para fixar um valor (VMs com SMBIOS ausente, testes ou suporte).
    maquina_fingerprint: str = ""
    # Gating de módulos por plano (PRD v3.0 §2, M0): o middleware `controle_modulos`
    # responde 403 para rotas de módulo fora do `entitlements.modulos`. Desligado
    # por padrão: arma quando o RedGest passar a emitir `modulos` — ligar antes
    # disso bloquearia projetos/financeiro/fiscal do piloto (lição da api_key).
    gating_modulos: bool = False
    # PostgreSQL embarcado (instalador): `true` faz o Local API Service preparar
    # e subir o banco que acompanha a instalação no primeiro uso — initdb, pg_ctl
    # start e CREATE DATABASE (docs/empacotamento.md). Em dev o fluxo continua
    # sendo o `scripts/setup_postgres.ps1` e este módulo não roda.
    pg_embarcado: bool = False
    # Raiz do PostgreSQL embarcado (espera `pgsql\bin` dentro). Vazio = pasta
    # `postgres` ao lado do executável (layout do instalador) no exe congelado,
    # ou `.dev/postgres` quando rodando do repositório.
    pg_raiz: str = ""
    # Cofre do SO para a chave de ativação (§9.4): `dpapi` (Windows, escopo de
    # máquina) ou `nenhum` (texto puro — AUD-02: só é aceito em dev/test
    # explícito; fora disso o cofre recusa gravar/ler em texto puro).
    cofre: str = "dpapi"
    # Cópia de recuperação do material de ativação (CNPJ, código e par M2M),
    # fora do banco, para sobreviver à reinstalação/recriação do banco na mesma
    # máquina. Vazio = `%LOCALAPPDATA%\PrintGest\licenca.dat` (Windows) ou
    # `~/.printgest/licenca.dat`. O conteúdo é cifrado com o mesmo DPAPI.
    cofre_licenca_arquivo: str = ""
    licenca_refresh_intervalo_segundos: int = 300
    # Cadência de revalidação online da chave de produto (default 6 h). A licença
    # em si vale até `expira_em`; isso só controla de quanto em quanto tempo o
    # RedGest é consultado para detectar revogação/bloqueio/expiração.
    licenca_revalidar_a_cada_segundos: int = 6 * 60 * 60
    # Resiliência (plano docs/plano_resiliencia_licenca.md): um RedGest em plano
    # gratuito acorda em 30–60 s, então o timeout curto antigo (10 s) fazia a
    # validação falhar justamente no cold start.
    licenca_timeout_segundos: int = 90
    # Cooldown do POST manual /licenca/renovar (público): sem ele, qualquer
    # chamador na LAN força validação externa no RedGest a cada chamada.
    # O loop de fundo não passa por aqui. 0 desliga (testes).
    licenca_renovar_cooldown_segundos: int = 60
    licenca_ativar_cooldown_segundos: int = 10
    # Rate limit por IP de POST /v1/licenca/ativar|renovar (RF-AT-07: 5/min).
    # 0 desliga (suíte de testes, que exercita chamadas repetidas ao mock).
    licenca_rate_limit_por_minuto: int = 5
    # Fuso da unidade para "hoje"/agrupamento diário nos relatórios.
    fuso_horario: str = "America/Sao_Paulo"
    # Tolerância após a vigência (`expira_em`) vencer sem contato com o RedGest.
    # Sem isso o sistema caía em modo leitura no instante do vencimento.
    licenca_tolerancia_horas: int = 72
    # Backoff entre tentativas de renovação após falhas, em CSV de segundos
    # (1, 5, 15 e 60 min — doc de integração §9.2). pydantic-settings não parseia
    # `list[int]` de env de forma confiável — exposto por `licenca_backoff`.
    licenca_backoff_segundos: str = "60,300,900,3600"
    # Jitter (±%) aplicado ao backoff para espaçar clientes que caiam juntos
    # (§9.2: "backoff exponencial com jitter"). 0 desliga.
    licenca_backoff_jitter_percentual: int = 20
    # Bypass de desenvolvimento (pula o licenciamento). AUD-02: só tem efeito
    # com `PRINTGEST_ENV=dev|test` explícito — em `producao`/`local` (pacote do
    # cliente) a flag é ignorada com log de erro, nunca desliga a licença.
    # Leituras devem usar `licenca_desabilitada_efetiva`, não este campo cru.
    licenca_desabilitada: bool = False
    # Teto de confiança local quando o RedGest não informa `expira_em`
    # (licença vitalícia do Contrato C / resposta sem vigência no Contrato B):
    # a instalação opera a partir da ÚLTIMA validação online por no máximo
    # este prazo (+ tolerância) sem novo contato — nunca "ativa para sempre"
    # a partir de uma linha local editada (AUD-02). Online, a revalidação
    # periódica renova a janela e a vitalícia segue ativa normalmente.
    licenca_vigencia_local_max_dias: int = 90
    # Tolerância da guarda de relógio (RF-RN-07): retrocesso de até este
    # limite é tratado como ajuste de NTP e ignorado; acima dele, o cálculo
    # de estado usa o último instante já visto (o relógio voltado não
    # prolonga a licença). 10 min é o limiar de alerta do PRD (RF-RN-06).
    licenca_relogio_tolerancia_minutos: int = 10

    # ------------------------------------------------------------------ fiscal
    # O PrintGest NÃO emite NF-e/NFC-e/NFS-e diretamente: um gateway de terceiro
    # (Focus NFe, PlugNotas, eNotas, API da prefeitura, etc.) faz a transmissão.
    # A integração é REST genérica — os caminhos abaixo são templates para que
    # qualquer provedor seja adaptado sem mudar código (variáveis de ambiente,
    # nunca credenciais no repositório).
    fiscal_gateway_url: str = ""
    fiscal_gateway_token: str = ""
    fiscal_gateway_timeout_segundos: float = 15.0
    fiscal_gateway_ambiente: str = "homologacao"  # homologacao | producao
    fiscal_gateway_emitir_path: str = "/documentos"
    fiscal_gateway_consultar_path: str = "/documentos/{id}"
    fiscal_gateway_cancelar_path: str = "/documentos/{id}/cancelamento"
    fiscal_gateway_health_path: str = "/health"
    fiscal_gateway_auth_header: str = "Authorization"
    fiscal_gateway_auth_prefix: str = "Bearer "
    # IBS/CBS (LC 214/2025): as alíquotas são SEMPRE informadas pelo contador.
    # O bloco só é enviado ao gateway após validação explícita com o provedor.
    fiscal_enviar_ibs_cbs: bool = False
    # Arquivo cifrado (DPAPI) com as credenciais de integrações de terceiros.
    # Nunca contém segredos em texto; override em testes/diagnóstico.
    cofre_integracoes_arquivo: str = ""
    # Sync Agent (PRD v3.3 §5.4): envio do outbox ao Neon em lotes, com
    # backoff por evento (1/2/5/15/30/60 min, AUD-05) e jitter.
    # URL por filial fica no cofre.
    sync_intervalo_segundos: int = 60
    # AUD-04: agendador diário de backup (horário por filial em
    # backup_config, padrão 02:00 local). Ligado por padrão — instalação
    # existente passa a ter backup diário sem abrir a tela; desligar é
    # opt-out consciente (PRINTGEST_BACKUP_AGENDADOR_HABILITADO=false).
    backup_agendador_habilitado: bool = True
    backup_intervalo_segundos: int = 60
    sync_lote: int = 100
    sync_backoff_segundos: str = "60,120,300,900,1800,3600"
    sync_jitter_percentual: int = 20

    model_config = {"env_prefix": "PRINTGEST_", "env_file": ".env", "extra": "ignore"}

    @property
    def ambiente_desenvolvimento(self) -> bool:
        """`True` só em dev/test EXPLÍCITO — `local`/desconhecido é produção."""
        return self.env.strip().lower() in {"dev", "test"}

    @property
    def licenca_desabilitada_efetiva(self) -> bool:
        """Bypass de licença válido apenas em desenvolvimento (AUD-02)."""
        return self.licenca_desabilitada and self.ambiente_desenvolvimento

    @property
    def licenca_backoff(self) -> list[int]:
        """Backoff (segundos) entre tentativas após falhas consecutivas.

        Ignora entradas inválidas; se nada sobrar, devolve o padrão
        (1/5/15/60 min — doc de integração §9.2).
        """
        valores = [
            int(parte.strip())
            for parte in (self.licenca_backoff_segundos or "").split(",")
            if parte.strip().isdigit()
        ]
        return valores or [60, 300, 900, 3600]

    def validar_producao(self) -> None:
        """P17/AUD-01: recusa defaults inseguros — fail-closed.

        - Senha de fábrica do admin: recusada fora de `test`, em QUALQUER
          `env` (inclusive `dev`/`local`), sempre que ela seria de fato usada
          (`admin_inicial_primeiro_acesso=false`). Com primeiro acesso ligado
          o admin nasce sem senha e o valor configurado é inerte.
        - Credencial de banco de fábrica e gateway fiscal sem HTTPS: só
          `dev`/`test` explícitos isentam. `local` é instalação empacotada na
          LAN da gráfica — produção, não desenvolvimento — e qualquer valor
          desconhecido de `env` também cai no guard.
        """
        env = self.env.strip().lower()
        if self.licenca_desabilitada and not self.ambiente_desenvolvimento:
            # Não recusa subir (instalação legítima com .env antigo não pode
            # ficar fora do ar), mas a flag é IGNORADA: o licenciamento vale
            # normalmente e o erro fica visível no log de subida (AUD-02).
            logger.error(
                "PRINTGEST_LICENCA_DESABILITADA=true ignorado fora de dev/test "
                "(env=%s): o licenciamento permanece ativo. Remova a flag do "
                ".env desta instalação.",
                env,
            )
        if (
            env != "test"
            and not self.admin_inicial_primeiro_acesso
            and (not self.admin_inicial_senha or self.admin_inicial_senha == "admin123")
        ):
            raise RuntimeError(
                "Senha inicial do administrador ausente ou de fábrica: "
                "defina PRINTGEST_ADMIN_INICIAL_SENHA com uma senha própria "
                "ou ligue PRINTGEST_ADMIN_INICIAL_PRIMEIRO_ACESSO=true "
                "(recomendado; o operador define a senha no primeiro acesso)."
            )
        if self.ambiente_desenvolvimento:
            return
        if "printgest:printgest@" in self.database_url:
            raise RuntimeError(
                "Defina PRINTGEST_DATABASE_URL com credenciais próprias — a "
                "credencial padrão não é permitida em produção. (Em "
                "desenvolvimento, declare PRINTGEST_ENV=dev.)"
            )
        if (
            self.fiscal_gateway_url
            and self.fiscal_gateway_ambiente.lower() == "producao"
            and not self.fiscal_gateway_url.lower().startswith("https://")
        ):
            raise RuntimeError(
                "PRINTGEST_FISCAL_GATEWAY_URL deve usar HTTPS em produção."
            )


settings = Settings()
