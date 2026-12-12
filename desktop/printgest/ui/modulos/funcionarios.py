"""Módulo Cadastro de Funcionários sobre a base `PaginaCrud`.

Sem mockup dedicado (o mockup 2.4 é Usuários/RBAC); segue o padrão dos demais
cadastros. Campos conforme `FuncionarioBase`: dados pessoais, vínculo, papéis de
atendimento (vendedor/atendente/produção) e comissão.
"""

from __future__ import annotations

import re

from PySide6.QtWidgets import QMessageBox

from printgest.ui.formulario import (
    MASCARA_CPF,
    CampoArea,
    CampoCheck,
    CampoData,
    CampoTelefone,
    CampoTexto,
    CampoValor,
    data_iso,
    limpo,
    numero,
    primeiro_valor,
)
from printgest.ui.modulos.pagina_crud import PaginaCrud

ENTIDADE = "funcionarios"

CHAVES = ["id", "nome", "cargo", "cpf", "contato", "funcoes", "login"]
COLUNAS = ["Cód.", "Funcionário", "Cargo", "CPF", "Contato", "Funções", "Acesso"]
_LOGIN_VALIDO = re.compile(r"^[a-zA-Z0-9_.-]{3,60}$")


class PaginaFuncionarios(PaginaCrud):
    ENTIDADE = ENTIDADE
    ROTULO_PAGINA = "Cadastro de Funcionários"
    ROTULO_NOVO = "Novo Funcionário"
    GRUPO_LISTA = "EQUIPE DA GRÁFICA"
    CHAVES = CHAVES
    COLUNAS = COLUNAS
    LUGAR_BUSCA = "Buscar por nome, cargo ou CPF..."
    CAMPO_NOME = "nome"
    # Ciclo único com a conta de login: inativos aparecem na própria tela.
    CHAVE_FILTRO = "ativo"
    FILTROS = [("", "Ativos"), ("all", "Todos"), ("false", "Inativos")]

    # ----------------------------------------------------------- formulário

    def _secoes(self):
        self._nome = CampoTexto("Nome Completo", maximo=120).obrigatorio()
        self._cpf = CampoTexto("CPF", mono=True, maximo=14, mascara=MASCARA_CPF)
        self._nascimento = CampoData("Data de Nascimento")
        self._email = CampoTexto("E-mail", maximo=120)
        self._telefone = CampoTelefone("Telefone")

        self._cargo = CampoTexto("Cargo / Função", maximo=60)
        self._admissao = CampoData("Data de Admissão")
        self._comissao = CampoValor("Comissão (%)", prefixo="%")
        self._ativo = CampoCheck("Ativo (também ativa/desativa o login)")

        self._e_vendedor = CampoCheck("Vendedor")
        self._e_atendente = CampoCheck("Atendente")
        self._e_producao = CampoCheck("Produção")
        self._obs = CampoArea("Observações", linhas=2).larga()

        self._login = CampoTexto("Login de acesso", maximo=60)
        self._login.widget.setPlaceholderText(
            "ex.: maria.souza — o funcionário define a senha no primeiro acesso"
        )

        return [
            (
                "Dados Pessoais",
                [
                    self._nome,
                    self._cpf,
                    self._nascimento,
                    self._email,
                    self._telefone,
                ],
            ),
            (
                "Vínculo & Função",
                [self._cargo, self._admissao, self._comissao, self._ativo],
            ),
            (
                "Acesso ao Sistema",
                [self._login],
            ),
            (
                "Papéis no Atendimento",
                [self._e_vendedor, self._e_atendente, self._e_producao, self._obs],
            ),
        ]

    def _padroes_do_form(self) -> None:
        self._comissao.definir("0")
        self._ativo.definir(True)
        # O login é escolhido no cadastro e não muda depois (como em Usuários).
        self._login.habilitar(not self._modo_leitura)

    # -------------------------------------------------------------- leitura

    def _formatar_texto(self, dado: dict, chave: str) -> str:
        if chave == "contato":
            return primeiro_valor(dado, "telefone", "email")
        if chave == "funcoes":
            papéis = [
                rot
                for rot, ligado in (
                    ("Vend.", dado.get("e_vendedor")),
                    ("Atend.", dado.get("e_atendente")),
                    ("Prod.", dado.get("e_producao")),
                )
                if ligado
            ]
            return " / ".join(papéis)
        if chave == "nome":
            return dado.get("nome") or ""
        if chave == "login":
            login = dado.get("login")
            if not login:
                return "—"
            partes = [str(login)]
            nivel = dado.get("nivel_acesso")
            if nivel:
                partes.append(str(nivel).capitalize())
            if dado.get("primeiro_acesso"):
                partes.append("1º acesso")
            return " · ".join(partes)
        return super()._formatar_texto(dado, chave)

    def _preencher_campos(self, dado: dict) -> None:
        self._nome.definir(dado.get("nome"))
        self._cpf.definir(dado.get("cpf"))
        self._nascimento.definir(dado.get("data_nascimento"))
        self._email.definir(dado.get("email"))
        self._telefone.definir(dado.get("telefone"))
        self._cargo.definir(dado.get("cargo"))
        self._admissao.definir(dado.get("data_admissao"))
        self._comissao.definir(dado.get("comissao_pct"))
        self._ativo.definir(bool(dado.get("ativo", True)))
        self._e_vendedor.definir(dado.get("e_vendedor"))
        self._e_atendente.definir(dado.get("e_atendente"))
        self._e_producao.definir(dado.get("e_producao"))
        self._obs.definir(dado.get("observacoes"))
        self._login.definir(dado.get("login"))
        self._login.habilitar(False)  # login é imutável depois de criado

    # ---------------------------------------------------------------- salvar

    def _validar(self):
        if not self._nome.valido():
            return ("Informe o nome do funcionário.", self._nome)
        if self._editando_id is None:
            login = self._login.valor().strip()
            if not _LOGIN_VALIDO.match(login):
                return (
                    (
                        "Informe um login de 3 a 60 caracteres (letras, números, "
                        "ponto, hífen ou sublinhado)."
                    ),
                    self._login,
                )
        return None

    def _payload(self) -> dict:
        dados = {
            "nome": self._nome.valor(),
            "cpf": limpo(self._cpf.valor()),
            "cargo": limpo(self._cargo.valor()),
            "email": limpo(self._email.valor()),
            "telefone": limpo(self._telefone.valor()),
            "data_nascimento": data_iso(self._nascimento.valor()),
            "data_admissao": data_iso(self._admissao.valor()),
            "e_vendedor": self._e_vendedor.valor(),
            "e_atendente": self._e_atendente.valor(),
            "e_producao": self._e_producao.valor(),
            "comissao_pct": numero(self._comissao),
            "observacoes": limpo(self._obs.valor()),
        }
        if self._editando_id is None:
            dados["login"] = self._login.valor().strip()
        else:
            # Ciclo único: gravar Ativo aqui também ativa/desativa o login.
            dados["ativo"] = self._ativo.valor()
        return dados

    def _salvo(self, dado: dict) -> None:
        era_novo = self._editando_id is None
        super()._salvo(dado)
        if not era_novo:
            return
        login = dado.get("login") or self._login.valor().strip()
        codigo = dado.get("codigo_primeiro_acesso")
        trecho_codigo = (
            f"Código de primeiro acesso (entregue ao funcionário, válido por "
            f"7 dias): {codigo}\n\n"
            if codigo
            else ""
        )
        QMessageBox.information(
            self,
            "Funcionário cadastrado",
            f"Acesso criado para {dado.get('nome', 'o funcionário')}.\n\n"
            f"Login: {login}\n\n"
            f"{trecho_codigo}"
            "O funcionário define a senha no primeiro acesso: na tela de login, "
            'ele clica em "Primeiro acesso — definir senha", informa esse login, '
            "o código acima (se exibido) e escolhe a senha. O administrador não "
            "precisa (nem deve) definir uma senha inicial.",
        )
