# Backup e Recuperação (DR) — PrintGest

Protocolo 19 (Resiliência de Dados e Backup/Disaster Recovery).

## Objetivo

- **RPO** (perda máxima aceitável de dados): 24h em operação normal; a definir
  junto ao cliente para quem exigir menos.
- **RTO** (tempo de recuperação): < 1h para o banco local (dump custom restaurado).

## Rotina

| Item | Como |
| --- | --- |
| Gerar backup | `powershell -ExecutionPolicy Bypass -File scripts/backup_postgres.ps1` |
| Restaurar | `powershell -ExecutionPolicy Bypass -File scripts/restore_postgres.ps1 -Arquivo <dump> -Recriar` |
| Destino padrão | `.dev/backups/printgest_<AAAAMMDD_HHMMSS>.dump` (formato custom do `pg_dump`) |

Os scripts usam os binários do PostgreSQL portable em
`.dev/postgres/pgsql/bin` (ver `scripts/setup_postgres.ps1`).

## Migração Neon operacional → PostgreSQL embarcado (suporte)

Instalações antigas operavam direto no Neon (`public.usuario` com login +
hash lá); o PostgreSQL embarcado nasce vazio e **não há sincronização que
desça usuários do Neon** (o Sync Agent só envia o outbox local para o banco
consolidado). Para levar os dados do Neon ao banco local da máquina servidora,
use a migração assistida do próprio servidor — nunca copie a URL do Neon
para o instalador:

```powershell
# 1) Pare o PrintGest e o PrintGestAPI (a CLI recusa com a porta 8765 em uso)
# 2) Na pasta do servidor instalado:
$env:PRINTGEST_NEON_URL_ORIGEM = 'postgresql://<user>:<senha>@<endpoint-direto-sem-pooler>/neondb?sslmode=require'
.\PrintGestAPI.exe --migrar-neon-para-local --confirmar-recriar --cnpj=<14 digitos>
# 3) Reabra o PrintGest — o daemon sobe já no banco local migrado
```

- Sem `PRINTGEST_NEON_URL_ORIGEM`, a origem é o `PRINTGEST_DATABASE_URL`
  vigente quando ele **não** é loopback (instalação antiga preservada).
- A CLI faz dump de segurança do banco local atual em
  `postgres\backups-migracao\`, recria o banco, cria o schema pelas migrations
  e copia as tabelas com `COPY` (o `pg_dump` embarcado é PG 16 e o Neon roda
  PG 18 — dump direto não é suportado entre versões). Falha na cópia restaura
  o dump de segurança anterior.
- Ao final ela verifica empresa/usuários do tenant e só então reescreve o
  `.env` (URL local, `PRINTGEST_PG_EMBARCADO=true`, CNPJ). Sessões antigas
  não são copiadas — cada usuário refaz login uma vez, com a mesma senha.
- O Neon é lido em modo somente-leitura pela cópia; nada é apagado nele.

## Boas práticas operacionais

1. **Frequência**: 1 backup diário completo; em fechamento de mês, guardar cópia
   imutável (fora da máquina, ex.: nuvem/HD externo).
2. **Retenção**: manter ao menos 7 diários, 4 semanais e 12 mensais.
3. **Verificação**: restaurar o dump periodicamente em banco de teste
   (`pg_restore -d printgest_restore`) para validar a integridade.
4. **Antes de migrações**: rodar `backup_postgres.ps1` antes de aplicar
   `alembic upgrade head`.
5. **Segredos**: os dumps contêm dados de clientes e hashes de senha — armazenar
   criptografados e com acesso restrito.

## Teste de restauração (recomendado)

```powershell
# 1) Backup
powershell -ExecutionPolicy Bypass -File scripts/backup_postgres.ps1

# 2) Restaurar em banco separado para conferência
.\.dev\postgres\pgsql\bin\createdb.exe -h 127.0.0.1 -U printgest printgest_restore
.\.dev\postgres\pgsql\bin\pg_restore.exe -h 127.0.0.1 -U printgest -d printgest_restore .dev\backups\<dump>
```
