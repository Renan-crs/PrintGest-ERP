"""Sistema central de notificações (banners reutilizáveis)."""

from printgest.ui.notificacoes import (
    AcaoNotificacao,
    CentralNotificacoes,
    Notificacao,
    Severidade,
)
from printgest.ui.tela_principal import TelaPrincipal
from PySide6.QtWidgets import QPushButton


def _notificacao(chave="teste", acoes=()):
    return Notificacao(
        chave=chave,
        titulo="Aviso de teste",
        mensagem="Detalhe do aviso",
        severidade=Severidade.ATENCAO,
        acoes=tuple(acoes),
    )


def test_publicar_e_remover(app):
    central = CentralNotificacoes()
    assert central.quantidade() == 0
    banner = central.publicar(_notificacao())
    assert central.quantidade() == 1
    assert central.tem("teste")
    assert central.obter("teste") is banner
    central.remover("teste")
    assert central.quantidade() == 0
    assert not central.tem("teste")


def test_republicar_mesma_chave_nao_duplica(app):
    central = CentralNotificacoes()
    primeiro = central.publicar(_notificacao())
    segundo = central.publicar(_notificacao(chave="teste"))
    assert central.quantidade() == 1
    assert central.obter("teste") is segundo
    assert primeiro is not segundo


def test_botao_de_acao_e_fechamento(app):
    chamadas = []
    central = CentralNotificacoes()
    central.publicar(
        _notificacao(
            acoes=[AcaoNotificacao("Ver detalhes", lambda: chamadas.append("acao"))]
        )
    )
    banner = central.obter("teste")
    botoes = [b for b in banner.findChildren(QPushButton) if b.text() == "Ver detalhes"]
    assert len(botoes) == 1
    botoes[0].click()
    assert chamadas == ["acao"]

    banner._btn_fechar.click()
    assert central.quantidade() == 0


def test_esconder_e_mostrar_mantem_estado(app):
    central = CentralNotificacoes()
    banner = central.publicar(_notificacao())
    assert banner.esta_visivel()
    banner.esconder()
    assert not banner.esta_visivel()
    assert not banner._btn_fechar.isEnabled()
    banner.mostrar()
    assert banner.esta_visivel()
    assert banner._btn_fechar.isEnabled()


def test_severidade_vira_propriedade_do_widget(app):
    central = CentralNotificacoes()
    banner = central.publicar(_notificacao())
    assert banner.property("severidade") == "atencao"
    assert banner.accessibleName() == "Aviso de teste"


def test_publicar_emite_sinal_para_o_sistema(app):
    central = CentralNotificacoes()
    vistos: list[tuple[str, str, str]] = []
    central.publicada.connect(lambda t, m, s: vistos.append((t, m, s)))
    central.publicar(_notificacao())
    assert vistos == [("Aviso de teste", "Detalhe do aviso", "atencao")]


def test_tela_principal_tem_uma_unica_area_de_banners(app):
    tela = TelaPrincipal(api=object(), usuario={"id": 1, "nome": "Ana", "login": "ana"})
    central = tela._central_notificacoes
    # Leitura, tolerância e atualização vivem na mesma central.
    assert central.tem("modo-leitura")
    assert central.tem("tolerancia")
    assert central.obter("modo-leitura") is tela._banner_leitura
    assert central.obter("tolerancia") is tela._banner_tol


def test_limpar_remove_todos(app):
    central = CentralNotificacoes()
    central.publicar(_notificacao("a"))
    central.publicar(_notificacao("b"))
    assert central.quantidade() == 2
    central.limpar()
    assert central.quantidade() == 0
