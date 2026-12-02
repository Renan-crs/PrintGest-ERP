"""Testes de mutabilidade (mutation testing) para produtos/variações/estoque.

Aplica pequenas mutações controladas no código, roda o teste que deveria
detectá-la e restaura o arquivo original. Um mutante "sobrevivente" indica
uma lacuna na suíte; um mutante "morto" prova que o teste realmente protege
a regra de negócio.

Uso:
    backend/.venv/Scripts/python.exe scripts/testes_mutabilidade.py

Nenhuma mutação é persistida: a restauração acontece em `finally`, inclusive
se o pytest falhar. O script termina com exit code 1 se algum mutante
sobreviver ou se o repositório ficar sujo.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
_FLAGS = ["-m", "pytest", "-q", "-p", "no:warnings", "--tb=no"]
# Cada suíte tem seu próprio venv (PySide6 só existe no de desktop).
_PY_BACKEND = RAIZ / "backend" / ".venv" / "Scripts" / "python.exe"
_PY_DESKTOP = RAIZ / "desktop" / ".venv" / "Scripts" / "python.exe"


def _pytest(pasta: str) -> list[str]:
    python = _PY_BACKEND if pasta == "backend" else _PY_DESKTOP
    return [str(python)] + _FLAGS


@dataclass(frozen=True)
class Mutante:
    nome: str
    arquivo: str  # relativo à raiz
    antigo: str
    novo: str
    teste: str  # node id do pytest
    pasta: str = "backend"


MUTANTES = [
    Mutante(
        "pai_servico_aceito",
        "backend/app/services/variacao_service.py",
        "if pai.tipo != TipoProduto.PRODUTO:",
        "if False:",
        "tests/test_produtos_variacoes_contrato.py::test_variacao_exige_produto_pai",
    ),
    Mutante(
        "filha_sem_controle_estoque",
        "backend/app/services/variacao_service.py",
        "controla_estoque=True,",
        "controla_estoque=False,",
        "tests/test_produtos_variacoes_contrato.py::test_filha_tem_estoque_proprio_e_pai_nao",
    ),
    Mutante(
        "saldo_inicial_da_filha_errado",
        "backend/app/services/variacao_service.py",
        "filial_id=filial_id, produto_id=filha.id, saldo=0",
        "filial_id=filial_id, produto_id=filha.id, saldo=5",
        "tests/test_produtos_variacoes_contrato.py::test_filha_tem_estoque_proprio_e_pai_nao",
    ),
    Mutante(
        "rbac_preco_desligado",
        "backend/app/api/crud_factory.py",
        "if RANK.get(usuario.nivel_acesso, 0) < RANK[nivel_preco]:",
        "if False:",
        "tests/test_produtos_variacoes_contrato.py::test_operador_nao_altera_preco",
    ),
    Mutante(
        "identidade_mutavel",
        "backend/app/api/cadastros.py",
        'campos_immutaveis={"sku", "uuid", "produto_pai_id", "tipo"},',
        "campos_immutaveis=set(),",
        "tests/test_produtos_variacoes_contrato.py::test_campos_de_identidade_sao_imutaveis",
    ),
    Mutante(
        "soft_delete_sem_cascata",
        "backend/app/api/cadastros.py",
        '.update({"ativo": False})',
        '.update({"ativo": True})',
        "tests/test_produtos_variacoes_contrato.py::test_soft_delete_do_pai_desativa_filhas",
    ),
    Mutante(
        "produto_inativo_movimentavel",
        "backend/app/services/estoque_service.py",
        "Produto.id == produto_id,\n            Produto.filial_id == filial_id,\n            Produto.ativo.is_(True),",
        "Produto.id == produto_id,\n            Produto.filial_id == filial_id,",
        "tests/test_produtos_variacoes_contrato.py::test_estoque_nao_movimenta_produto_inativo",
    ),
    Mutante(
        "kardex_saida_positiva",
        "backend/app/services/venda_service.py",
        "-item.quantidade\n                    if tipo == TipoMovEstoque.SAIDA",
        "item.quantidade\n                    if tipo == TipoMovEstoque.SAIDA",
        "tests/test_vendas.py::test_venda_baixa_estoque_e_registra_kardex",
    ),
    Mutante(
        "prefixo_sku_curto",
        "backend/app/schemas/cadastros.py",
        "prefixo_sku: str | None = Field(default=None, max_length=30)",
        "prefixo_sku: str | None = Field(default=None, max_length=10)",
        "tests/test_produtos_variacoes_contrato.py::test_prefixo_sku_de_30_caracteres_e_aceito",
    ),
    Mutante(
        "atributo_vazio_aceito",
        "backend/app/schemas/cadastros.py",
        "if not any((self.tamanho, self.marca, self.cor)):",
        "if False:",
        "tests/test_produtos_variacoes_contrato.py::test_schema_rejeita_variacao_sem_atributo",
    ),
    Mutante(
        "filtro_variantes_desligado",
        "backend/app/api/cadastros.py",
        'if request.query_params.get("somente_variantes", "").lower() == "true":',
        "if False:",
        "tests/test_produtos_variacoes_contrato.py::test_filtro_server_side_de_variantes",
    ),
    Mutante(
        "rbac_preco_na_geracao",
        "backend/app/api/cadastros.py",
        "and RANK.get(usuario.nivel_acesso, 0) < RANK[NivelAcesso.GERENTE]",
        "and False",
        "tests/test_produtos_variacoes_contrato.py::test_gerar_com_preco_exige_gerente",
    ),
    Mutante(
        "rbac_propagacao_desligado",
        "backend/app/api/cadastros.py",
        '"""Propaga preço/custo/mínimo do pai às variantes ativas (GERENTE+)."""\n    from app.deps import RANK\n\n    if RANK.get(usuario.nivel_acesso, 0) < RANK[NivelAcesso.GERENTE]:',
        '"""Propaga preço/custo/mínimo do pai às variantes ativas (GERENTE+)."""\n    from app.deps import RANK\n\n    if False:',
        "tests/test_produtos_variacoes_contrato.py::test_propagar_preco_para_variantes",
    ),
    Mutante(
        "propagacao_nao_altera_preco",
        "backend/app/services/variacao_service.py",
        "filha.preco_venda = pai.preco_venda",
        "filha.preco_venda = filha.preco_venda",
        "tests/test_produtos_variacoes_contrato.py::test_propagar_preco_para_variantes",
    ),
    Mutante(
        "log_http_desligado",
        "backend/app/main.py",
        '    logger.error(\n        "HTTP %s %s %s | filial=%s usuario=%s tipo=%s detail=%s",',
        '    logger.info(\n        "HTTP %s %s %s | filial=%s usuario=%s tipo=%s detail=%s",',
        "tests/test_logging_erros.py::test_404_e_detalhado_no_log",
    ),
    Mutante(
        "sanitizacao_desligada",
        "backend/app/core/log_seguranca.py",
        "    for padrao in _PADROES_SEGREDOS:",
        "    for padrao in ():",
        "tests/test_logging_erros.py::test_segredos_sao_mascarados_no_log",
    ),
    Mutante(
        "login_aceita_inativo",
        "backend/app/services/auth_service.py",
        '    if not usuario.ativo:\n        verify_password(senha, _HASH_NEUTRO)\n        raise HTTPException(\n            status_code=status.HTTP_401_UNAUTHORIZED,\n            detail="Usuário ou senha inválidos.",\n        )\n    verificar_bloqueio(usuario, agora)',
        "    verificar_bloqueio(usuario, agora)",
        "tests/test_usuarios_funcionarios.py::test_login_recusa_usuario_inativo",
    ),
    Mutante(
        "bloqueio_nao_reforcado",
        "backend/app/deps.py",
        "    verificar_bloqueio(usuario, agora)\n    # Expiração deslizante ECONÔMICA por inatividade: o TTL renova a cada",
        "    # Expiração deslizante ECONÔMICA por inatividade: o TTL renova a cada",
        "tests/test_usuarios_funcionarios.py::test_bloqueio_vale_em_requisicao_autenticada",
    ),
    Mutante(
        "reset_sem_limpar_bloqueio",
        "backend/app/api/usuarios.py",
        '        dados["falhas_login"] = 0\n        dados["bloqueado_em"] = None\n        dados["primeiro_acesso"] = False',
        '        dados["falhas_login"] = 0\n        dados["primeiro_acesso"] = False',
        "tests/test_usuarios_funcionarios.py::test_reset_senha_limpa_bloqueio",
    ),
    Mutante(
        "delete_funcionario_sem_desativar_usuario",
        "backend/app/api/cadastros.py",
        "        if usuario is not None:\n            usuario.ativo = False\n            revogar_sessoes(db, usuario.id)",
        "        if usuario is not None:\n            revogar_sessoes(db, usuario.id)",
        "tests/test_usuarios_funcionarios.py::test_excluir_funcionario_desativa_usuario_e_revoga_sessao",
    ),
    Mutante(
        "put_funcionario_vazio_aceito",
        "backend/app/api/cadastros.py",
        '    if not dados:\n        raise HTTPException(\n            status_code=status.HTTP_400_BAD_REQUEST,\n            detail="Nenhum campo válido para atualizar.",\n        )\n    item = (',
        "    item = (",
        "tests/test_usuarios_funcionarios.py::test_put_funcionario_vazio_retorna_400",
    ),
    Mutante(
        "faixa_progressiva_desligada",
        "backend/app/services/precificacao_variacao.py",
        "    if modo == MODO_TODA_A_QUANTIDADE:",
        "    if True:",
        "tests/test_precificacao_variacao.py::test_T_VR_04_faixa_progressiva",
    ),
    Mutante(
        "multiplicador_ignorado",
        "backend/app/services/precificacao_variacao.py",
        '            unitario *= valor\n            explicacao.append(f"{rotulo}: ×{valor}")',
        '            unitario = unitario\n            explicacao.append(f"{rotulo}: ×{valor}")',
        "tests/test_precificacao_variacao.py::test_T_VR_05_modificadores_na_ordem_correta",
    ),
    Mutante(
        "preco_zero_aceito",
        "backend/app/services/precificacao_variacao.py",
        "    if unitario <= 0:",
        "    if unitario < 0:",
        "tests/test_precificacao_variacao.py::test_T_VR_02_sem_preco_nunca_zero_em_silencio",
    ),
    Mutante(
        "minimo_por_linha_ignorado",
        "backend/app/services/precificacao_variacao.py",
        "    if regra.minimo is not None and total < _decimal(regra.minimo):",
        "    if False:",
        "tests/test_precificacao_variacao.py::test_T_VR_06_minimo_por_linha",
    ),
    Mutante(
        "residuo_do_desconto_perdido",
        "backend/app/services/precificacao_variacao.py",
        "    rateios[-1] = _centavos(rateios[-1] + residuo)",
        "    rateios[-1] = _centavos(rateios[-1])",
        "tests/test_precificacao_variacao.py::test_T_VR_07_rateio_de_desconto_residuo_na_ultima_linha",
    ),
    Mutante(
        "regra_ignorada_na_venda",
        "backend/app/services/venda_service.py",
        "        valor_unitario=unitario,\n        desconto=payload.desconto,",
        "        valor_unitario=payload.valor_unitario,\n        desconto=payload.desconto,",
        "tests/test_precificacao_documento.py::test_venda_com_regra_usa_o_motor",
    ),
    Mutante(
        "fornecedor_perde_soberania_do_preco",
        "backend/app/services/os_service.py",
        "    usa_motor = regra_efetiva is not None and payload.tipo != TipoItemOs.FORNECEDOR",
        "    usa_motor = regra_efetiva is not None",
        "tests/test_precificacao_documento.py::test_os_item_fornecedor_ignora_a_regra",
    ),
    Mutante(
        "total_recomputado_do_unitario",
        "backend/app/services/precificacao_documento.py",
        "    total = _centavos(linha.total - desconto)",
        "    total = _centavos(_centavos(linha.preco_unitario) * quantidade - desconto)",
        "tests/test_precificacao_documento.py::test_venda_com_regra_e_minimo_por_linha",
    ),
    Mutante(
        "explicacao_omitida_na_resposta",
        "backend/app/services/venda_service.py",
        '            explicacao=getattr(i, "_explicacao", []),',
        "            explicacao=[],",
        "tests/test_precificacao_documento.py::test_venda_com_regra_usa_o_motor",
    ),
    Mutante(
        "regra_cliente_ignorada",
        "backend/app/services/regra_preco_service.py",
        "        candidatas.append((ORIGEM_CLIENTE, tabela))",
        "        candidatas.append((ORIGEM_PADRAO, tabela))",
        "tests/test_regras_preco.py::test_precedencia_da_tabela_do_cliente",
    ),
    Mutante(
        "vigencia_futura_aceita",
        "backend/app/services/regra_preco_service.py",
        "                RegraPreco.vigencia_inicio <= agora,",
        "                RegraPreco.vigencia_inicio >= agora,",
        "tests/test_regras_preco.py::test_regra_com_vigencia_futura_nao_vale",
    ),
    Mutante(
        "regra_persistida_ignorada",
        "backend/app/services/venda_service.py",
        "    regra = resolvida.regra if resolvida else payload.regra_preco",
        "    regra = payload.regra_preco",
        "tests/test_regras_preco.py::test_venda_usa_regra_persistida_e_grava_snapshot",
    ),
    Mutante(
        "snapshot_nao_gravado",
        "backend/app/services/venda_service.py",
        "    if resolvida is not None:\n        item.preco_snapshot = gerar_snapshot(",
        "    if False:\n        item.preco_snapshot = gerar_snapshot(",
        "tests/test_regras_preco.py::test_venda_usa_regra_persistida_e_grava_snapshot",
    ),
    Mutante(
        "perda_ignorada_no_custo",
        "backend/app/services/custo_service.py",
        "        perda = _decimal(ficha.perda_percentual) / _CEM",
        "        perda = Decimal('0')",
        "tests/test_producao.py::test_calculo_de_custo_com_perda_e_processo",
    ),
    Mutante(
        "custo_de_processo_duplicado",
        "backend/app/services/custo_service.py",
        "        total += max(processos)",
        "        total += sum(processos)",
        "tests/test_producao.py::test_calculo_de_custo_com_perda_e_processo",
    ),
    Mutante(
        "previsao_de_consumo_nao_gravada",
        "backend/app/services/os_service.py",
        "        for item in os_obj.itens:\n            producao_service.prever_consumo(",
        "        for item in []:\n            producao_service.prever_consumo(",
        "tests/test_producao.py::test_consumo_previsto_ao_iniciar_producao",
    ),
    Mutante(
        "guarda_de_idempotencia_removida",
        "backend/app/services/producao_service.py",
        "    if all(c.baixado_em is not None for c in consumos):",
        "    if False:",
        "tests/test_producao.py::test_baixa_real_atomica_kardex_e_idempotencia",
    ),
    Mutante(
        "kardex_de_consumo_sinal_invertido",
        "backend/app/services/producao_service.py",
        "                quantidade=-quantidade,",
        "                quantidade=quantidade,",
        "tests/test_producao.py::test_baixa_real_atomica_kardex_e_idempotencia",
    ),
    Mutante(
        "margem_sem_protecao_de_zero",
        "backend/app/services/custo_service.py",
        "    if preco <= 0:",
        "    if preco < 0:",
        "tests/test_producao.py::test_margem_bruta",
    ),
    Mutante(
        "comparador_de_versao_desligado",
        "desktop/printgest/core/atualizacao.py",
        "    return _tupla_versao(disponivel) > _tupla_versao(atual)",
        "    return False",
        "tests/test_atualizacao.py::test_comparador_de_versao",
        pasta="desktop",
    ),
    Mutante(
        "url_do_manifesto_sem_validacao",
        "desktop/printgest/core/atualizacao.py",
        "        if httpx.URL(url).host.lower() != _HOST_GITHUB:",
        "        if False:",
        "tests/test_atualizacao.py::test_manifesto_com_url_fora_do_github_e_rejeitado",
        pasta="desktop",
    ),
    Mutante(
        "falha_de_rede_levanta_para_ui",
        "desktop/printgest/core/atualizacao.py",
        '        logger.info("Verificação de atualização indisponível: %s", type(exc).__name__)\n        return None',
        '        logger.info("Verificação de atualização indisponível: %s", type(exc).__name__)\n        raise',
        "tests/test_atualizacao.py::test_json_invalido_nao_levanta_e_nao_avisa",
        pasta="desktop",
    ),
    Mutante(
        "sha256_do_instalador_ignorado",
        "desktop/printgest/core/instalador_atualizacao.py",
        "    if _sha256(temporario) != esperado:",
        "    if False:",
        "tests/test_instalador_atualizacao.py::test_hash_divergente_nao_entrega_nem_executa",
        pasta="desktop",
    ),
    Mutante(
        "instalador_em_processo_atingido",
        "desktop/printgest/core/instalador_atualizacao.py",
        "        flags |= getattr(subprocess, nome, 0)",
        "        flags |= 0",
        "tests/test_instalador_atualizacao.py::test_iniciar_instalador_em_processo_destacado",
        pasta="desktop",
    ),
    Mutante(
        "gate_de_perfil_da_atualizacao_removido",
        "desktop/printgest/ui/tela_principal.py",
        '        return modo_estacao() or self._nivel in ("admin", "gerente")',
        "        return True",
        "tests/test_instalador_atualizacao.py::test_gate_de_perfil_para_instalar",
        pasta="desktop",
    ),
    Mutante(
        "banner_de_atualizacao_nao_reabre",
        "desktop/printgest/ui/tela_principal.py",
        "            anterior.mostrar()\n            self._banner_atualizacao = anterior",
        "            anterior.esconder()\n            self._banner_atualizacao = anterior",
        "tests/test_atualizacao.py::test_mostrar_atualizacao_reabre_banner_fechado",
        pasta="desktop",
    ),
    Mutante(
        "erro_423_sem_distincao_de_bloqueio",
        "desktop/printgest/core/notificacao.py",
        '        if "bloqueado" in mensagem_segura(msg).lower():',
        "        if False:",
        "tests/test_notificacao.py::test_titulo_erro",
        pasta="desktop",
    ),
    Mutante(
        "api_devolve_detalhe_sem_mascara",
        "desktop/printgest/core/api.py",
        "    def _resposta_completa(self, resp: httpx.Response) -> dict:\n        if resp.status_code >= 400:\n            self._log_erro(resp)\n            raise ApiError(mascarar(_detalhe(resp)), resp.status_code)",
        "    def _resposta_completa(self, resp: httpx.Response) -> dict:\n        if resp.status_code >= 400:\n            self._log_erro(resp)\n            raise ApiError(_detalhe(resp), resp.status_code)",
        "tests/test_notificacao.py::test_api_mascara_detalhe_e_guarda_ultimo_erro",
        pasta="desktop",
    ),
    Mutante(
        "ui_exibe_mensagem_crua",
        "desktop/printgest/ui/modulos/pagina_crud.py",
        "        texto = mensagem_segura(msg)\n        if status in (401, 423) or (",
        "        texto = str(msg)\n        if status in (401, 423) or (",
        "tests/test_notificacao.py::test_pagina_crud_rotula_423_corretamente",
        pasta="desktop",
    ),
    Mutante(
        "nome_acessivel_do_fechar_removido",
        "desktop/printgest/ui/widgets_atualizacao.py",
        '        self._btn_fechar.setAccessibleName("Fechar aviso de atualização")',
        '        self._btn_fechar.setAccessibleName("")',
        "tests/test_atualizacao.py::test_banner_tem_nomes_acessiveis_e_tooltips",
        pasta="desktop",
    ),
    Mutante(
        "foco_visivel_removido_do_tema",
        "desktop/printgest/ui/theme.py",
        "QPushButton:focus, QPushButton:focus-visible,\nQToolButton:focus, QToolButton:focus-visible {",
        "QPushButton:foco-inexistente, QPushButton:focus-visible,\nQToolButton:foco-inexistente, QToolButton:focus-visible {",
        "tests/test_atualizacao.py::test_tema_tem_foco_visivel_para_botoes",
        pasta="desktop",
    ),
    Mutante(
        "atalho_do_menu_de_atualizacao_removido",
        "desktop/printgest/ui/tela_principal.py",
        '        acao_atualizacao.setShortcut(QKeySequence("Ctrl+Alt+U"))',
        "        acao_atualizacao.setShortcut(QKeySequence())",
        "tests/test_atualizacao.py::test_menu_de_atualizacao_tem_atalho_e_statustip",
        pasta="desktop",
    ),
    Mutante(
        "banner_de_leitura_nao_reage_a_runtime",
        "desktop/printgest/ui/tela_principal.py",
        "        if em_leitura:\n            # Nunca reativa escritas automaticamente se o usuário entrou em",
        "        if False:\n            # Nunca reativa escritas automaticamente se o usuário entrou em",
        "tests/test_banner_leitura.py::test_banner_aparece_quando_licenca_muda_em_runtime",
        pasta="desktop",
    ),
    Mutante(
        "watchdog_do_daemon_desligado",
        "desktop/printgest/ui/tela_principal.py",
        "        if modo_estacao() or self._watchdog_em_curso:\n            return",
        "        if True:\n            return",
        "tests/test_watchdog.py::test_watchdog_tenta_reanimar_daemon",
        pasta="desktop",
    ),
    Mutante(
        "motivo_da_licenca_sem_tooltip",
        "desktop/printgest/ui/tela_principal.py",
        "        self._lbl_licenca.setToolTip(mensagem_segura(msg))",
        "        self._lbl_licenca.setToolTip('')",
        "tests/test_banner_leitura.py::test_motivo_da_falha_de_licenca_vai_para_tooltip",
        pasta="desktop",
    ),
    Mutante(
        "falha_de_boot_do_daemon_engolida",
        "desktop/printgest/main.py",
        "    if not pronto:\n        # Antes o retorno era descartado",
        "    if False:\n        # Antes o retorno era descartado",
        "tests/test_watchdog.py::test_boot_com_falha_do_daemon_avisa_usuario",
        pasta="desktop",
    ),
    Mutante(
        "exclusao_sem_confirmacao",
        "desktop/printgest/ui/modulos/pagina_crud.py",
        "        if resposta != QMessageBox.StandardButton.Yes:\n            return",
        "        if True:\n            return",
        "tests/test_excluir.py::test_excluir_confirmado_chama_delete",
        pasta="desktop",
    ),
    Mutante(
        "estoque_exclui_entidade_errada",
        "desktop/printgest/ui/modulos/estoque.py",
        '    ENTIDADE_EXCLUIR = "produtos"',
        '    ENTIDADE_EXCLUIR = "estoque"',
        "tests/test_excluir.py::test_estoque_exclui_o_produto_do_catalogo",
        pasta="desktop",
    ),
    Mutante(
        "vf_total_tratado_como_unitario",
        "backend/app/services/precificacao.py",
        '    if tipo == "unitario":\n        vo_unitario = vo',
        "    if True:\n        vo_unitario = vo",
        "tests/test_vf_total.py::test_snapshot_vf_total_24_unidades",
    ),
    Mutante(
        "total_recalculado_do_unitario_arredondado",
        "backend/app/services/cotacao_service.py",
        '    if vf_tipo == "total":\n        total = Decimal(snapshot["vo_total"])',
        '    if False:\n        total = Decimal(snapshot["vo_total"])',
        "tests/test_vf_total.py::test_cotacao_vf_total_ao_lancar",
    ),
    Mutante(
        "vf_tipo_nao_persistido_na_cotacao",
        "backend/app/services/cotacao_service.py",
        '        vf_tipo=dados.vf_tipo or "unitario",',
        '        vf_tipo="unitario",',
        "tests/test_vf_total.py::test_selecionar_cotacao_vf_total_preserva_tipo",
    ),
    Mutante(
        "split_sem_validacao_de_soma",
        "backend/app/services/venda_service.py",
        "    if soma != valor_total:",
        "    if False:",
        "tests/test_split_pagamento.py::test_split_soma_divergente_e_rejeitada",
    ),
    Mutante(
        "toggles_de_pagamento_desligados",
        "desktop/printgest/ui/modulos/venda_balcao.py",
        "        self._forma.definir(forma)  # dispara currentIndexChanged → _forma_mudou",
        '        self._forma.definir("dinheiro")  # dispara currentIndexChanged → _forma_mudou',
        "tests/test_pdv_ux.py::test_toggles_de_forma_de_pagamento",
        pasta="desktop",
    ),
    Mutante(
        "indicador_offline_desligado",
        "desktop/printgest/ui/modulos/venda_balcao.py",
        '        self._lbl_conexao_pdv.setText("● online" if ok else "○ offline")',
        '        self._lbl_conexao_pdv.setText("● online")',
        "tests/test_pdv_ux.py::test_indicador_offline_no_pdv",
        pasta="desktop",
    ),
    Mutante(
        "aliquota_ibs_cbs_sem_validacao",
        "backend/app/services/config_service.py",
        "    if all(valor is None for valor in informadas):",
        "    if False:",
        "tests/test_ibs_cbs.py::test_sem_aliquota_informada_e_rejeitado",
    ),
    Mutante(
        "flag_de_envio_ibs_cbs_invertida",
        "backend/app/services/fiscal_service.py",
        "    if snapshot and settings.fiscal_enviar_ibs_cbs:",
        "    if snapshot:",
        "tests/test_ibs_cbs.py::test_bloco_so_vai_ao_gateway_com_flag",
    ),
    Mutante(
        "resumo_ibs_cbs_desligado",
        "backend/app/services/fiscal_service.py",
        '        "ibs_cbs_parametrizado": _ibs_cbs_snapshot(db, filial_id=filial_id, data=None)\n        is not None,',
        '        "ibs_cbs_parametrizado": _ibs_cbs_snapshot(db, filial_id=filial_id, data=None)\n        is None,',
        "tests/test_ibs_cbs.py::test_resumo_fiscal_sinaliza_parametrizacao",
    ),
    Mutante(
        "estacoes_sem_envelope_data",
        "backend/app/api/plataforma.py",
        "    return ItemResponse(data=estacao_service.listar(db, filial_id=filial))",
        "    return estacao_service.listar(db, filial_id=filial)",
        "tests/test_plataforma.py::test_estacao_registro_limite_e_remocao",
    ),
    Mutante(
        "uvicorn_nao_propaga_para_arquivo",
        "backend/app/main.py",
        "        uv.propagate = True",
        "        uv.propagate = False",
        "tests/test_console_silencioso.py::test_loggers_do_uvicorn_propagram_para_o_arquivo",
    ),
    Mutante(
        "consolidacao_503_vira_popup",
        "desktop/printgest/ui/modulos/plataforma.py",
        "        if status == 503:",
        "        if False:",
        "tests/test_plataforma.py::test_consolidacao_erro_503_nao_vira_popup",
        pasta="desktop",
    ),
    Mutante(
        "mascara_chave_licenca_desligada",
        "desktop/printgest/core/logging_app.py",
        '    re.compile(r"\\b[A-Z0-9]{4}(?:-[A-Z0-9]{4}){3}\\b"),',
        '    re.compile(r"^$"),',
        "tests/test_logging_erros.py::test_mascara_chave_de_licenca_e_dsn",
        pasta="desktop",
    ),
    Mutante(
        "gate_bloqueio_pedidos_desligado",
        "backend/app/services/os_service.py",
        "    if cliente is not None and cliente.bloqueio_pedidos:",
        "    if False:",
        "tests/test_os.py::test_cliente_bloqueado_recusa_os_e_orcamento",
    ),
    Mutante(
        "checkbox_bloqueio_nao_enviado",
        "desktop/printgest/ui/modulos/clientes.py",
        '            "bloqueio_pedidos": self._bloqueio.valor(),',
        '            "bloqueio_pedidos": False,',
        "tests/test_clientes.py::test_bloqueio_de_pedidos_vai_no_payload",
        pasta="desktop",
    ),
    Mutante(
        "validacao_bloqueio_ignorada",
        "desktop/printgest/ui/modulos/os.py",
        '        if self._cliente_bloqueado():\n            return (\n                "Consultar financeiro: cliente bloqueado para novos pedidos.",',
        '        if False:\n            return (\n                "Consultar financeiro: cliente bloqueado para novos pedidos.",',
        "tests/test_os.py::test_cliente_bloqueado_abre_modal_e_bloqueia_salvar",
        pasta="desktop",
    ),
    Mutante(
        "ibs_cbs_sem_normalizacao_de_envelope",
        "desktop/printgest/core/api.py",
        '        resp = self._enviar(\n            "get", "/v1/config/ibs-cbs-aliquotas", headers=self._headers(self._token)\n        )\n        return self._paginar(self._resposta_completa(resp))',
        '        resp = self._enviar(\n            "get", "/v1/config/ibs-cbs-aliquotas", headers=self._headers(self._token)\n        )\n        return self._tratar(resp)',
        "tests/test_api.py::test_ibs_cbs_aliquotas_normaliza_envelope_de_lista",
        pasta="desktop",
    ),
    Mutante(
        "campo_oculto_ocupa_coluna",
        "desktop/printgest/ui/formulario.py",
        '    visiveis = [c for c in campos if getattr(c, "_visivel", True)]',
        "    visiveis = list(campos)",
        "tests/test_formulario.py::test_dispor_campos_ignora_campo_oculto",
        pasta="desktop",
    ),
    Mutante(
        "campo_impar_fica_orfao",
        "desktop/printgest/ui/formulario.py",
        "        grade.addWidget(em_volta(pendente[0]), linha, 0, 1, 2)",
        "        grade.addWidget(em_volta(pendente[0]), linha, 0)",
        "tests/test_formulario.py::test_dispor_campos_campo_impar_ocupa_linha_inteira",
        pasta="desktop",
    ),
    Mutante(
        "saldo_de_venda_parcial_zerado",
        "backend/app/services/venda_service.py",
        '        dados["saldo"] = max(venda.valor_total - pago, Decimal("0.00"))',
        '        dados["saldo"] = Decimal("0.00")',
        "tests/test_split_pagamento.py::test_recebido_menor_que_total_expoe_saldo",
    ),
    Mutante(
        "lancamentos_de_sinal_omitidos",
        "backend/app/services/venda_service.py",
        "            ContaReceber.venda_balcao_id == venda.id,",
        "            ContaReceber.venda_balcao_id == -1,",
        "tests/test_adiantamento.py::test_venda_sinal_bloqueia_e_confirmada_cria_conta",
    ),
    Mutante(
        "natureza_do_pagamento_ignora_sinal",
        "desktop/printgest/ui/modulos/venda_balcao.py",
        '        if tem_sinal:\n            natureza = "Sinal/adiantamento recebido"',
        '        if False:\n            natureza = "Sinal/adiantamento recebido"',
        "tests/test_venda_balcao.py::test_detalhes_venda_explicam_sinal_saldo_e_split",
        pasta="desktop",
    ),
    Mutante(
        "estacao_recebe_manifesto_de_servidor",
        "desktop/printgest/ui/tela_principal.py",
        "        if self._estacao:\n            return  # manifesto de servidor não se aplica a estações",
        "        if False:\n            return  # desligado",
        "tests/test_tela_principal.py::test_estacao_nao_oferece_instalador_de_servidor",
        pasta="desktop",
    ),
    Mutante(
        "toggles_pagamento_cortados",
        "desktop/printgest/ui/modulos/venda_balcao.py",
        "        linha_toggles = FlowLayout(margem=0, espaco_h=6, espaco_v=6)",
        "        linha_toggles = QHBoxLayout()",
        "tests/test_venda_balcao_layout.py::test_toggles_de_pagamento_cabem_no_painel",
        pasta="desktop",
    ),
    Mutante(
        "pdv_nao_indexa_sku",
        "desktop/printgest/ui/modulos/venda_balcao.py",
        "for chave in (codigo, sku, barras):",
        "for chave in (codigo, barras):",
        "tests/test_venda_balcao.py::test_sku_exato_adiciona_pelo_cache_sem_chamar_endpoint",
        pasta="desktop",
    ),
    # --------------------------------------------------------- classificacao CNPJ
    Mutante(
        "classificacao_ignora_ordem_0001",
        "shared/cnpj.py",
        'return Classificacao(\n        MATRIZ if ordem == "0001" else FILIAL,\n        FONTE_INFERIDO,\n    )',
        'return Classificacao(FILIAL, FONTE_INFERIDO)',
        "tests/test_cnpj.py::TestClassificar.test_heuristica_da_ordem",
    ),
    Mutante(
        "classificacao_ignora_dado_cadastral_receita",
        "shared/cnpj.py",
        "if dado_cadastral is not None:\n        dado = str(dado_cadastral).strip().upper()\n        if dado in {\"1\", MATRIZ}:\n            return Classificacao(MATRIZ, FONTE_RECEITA)\n        if dado in {\"2\", FILIAL}:\n            return Classificacao(FILIAL, FONTE_RECEITA)",
        "if False:\n        return Classificacao(MATRIZ, FONTE_RECEITA)",
        "tests/test_cnpj.py::TestClassificar.test_dado_cadastral_da_receita_prevalece",
    ),
    Mutante(
        "validacao_ignora_dv_cnpj",
        "shared/cnpj.py",
        "return cnpj[12:] == f\"{d1}{d2}\"\n",
        "return True\n",
        "tests/test_cnpj.py::TestValidar.test_dv_errado",
    ),
    Mutante(
        "mesma_empresa_ignora_raiz",
        "shared/cnpj.py",
        "raiz_a, raiz_b = partes(a).raiz, partes(b).raiz\n    return bool(raiz_a) and raiz_a == raiz_b",
        "raiz_a, raiz_b = partes(a).raiz, partes(b).raiz\n    return True",
        "tests/test_cnpj.py::TestMesmaEmpresa.test_raizes_diferentes",
    ),
]


def executar_teste(mutante: Mutante) -> int:
    return subprocess.run(
        _pytest(mutante.pasta) + [mutante.teste],
        cwd=RAIZ / mutante.pasta,
        capture_output=True,
        text=True,
        check=False,  # código é inspecionado para classificar o mutante
    ).returncode


def main() -> int:
    # Baseline: todos os testes devem passar antes de qualquer mutação.
    bases = {}
    for mutante in MUTANTES:
        bases.setdefault(mutante.teste, mutante.pasta)
    for teste, pasta in bases.items():
        codigo = subprocess.run(
            _pytest(pasta) + [teste],
            cwd=RAIZ / pasta,
            capture_output=True,
            text=True,
            check=False,
        ).returncode
        if codigo != 0:
            print(f"[BASE FALHOU] {teste} (pasta={pasta})")
            return 1
    print(f"[BASE] {len(bases)} testes passando.\n")

    sobreviventes: list[str] = []
    mortos = 0
    with tempfile.TemporaryDirectory() as tmp:
        for mutante in MUTANTES:
            caminho = RAIZ / mutante.arquivo
            backup = Path(tmp) / f"{mortos + len(sobreviventes)}_{caminho.name}"
            shutil.copy2(caminho, backup)
            original = caminho.read_text(encoding="utf-8")
            if mutante.antigo not in original:
                print(f"[MUTAÇÃO NÃO APLICADA] {mutante.nome}: trecho não encontrado")
                sobreviventes.append(mutante.nome)
                continue
            try:
                caminho.write_text(
                    original.replace(mutante.antigo, mutante.novo, 1),
                    encoding="utf-8",
                    newline="",
                )
                codigo = executar_teste(mutante)
            finally:
                shutil.copy2(backup, caminho)
            # returncode != 0: teste falhou -> DETECTOU mutação -> mutante MORTO
            # returncode == 0: teste passou -> mutação NÃO detectada -> SOBREVIVENTE
            if codigo != 0:
                mortos += 1
                print(f"[MORTO]     {mutante.nome}")
            else:
                sobreviventes.append(mutante.nome)
                print(f"[SOBREVIVENTE] {mutante.nome} — {mutante.teste}")

    print(f"\nResultado: {mortos} mortos, {len(sobreviventes)} sobreviventes")
    return 1 if sobreviventes else 0


if __name__ == "__main__":
    raise SystemExit(main())
