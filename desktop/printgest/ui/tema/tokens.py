"""Tokens semânticos dos temas claro e escuro.

Único lugar do cliente onde há cores literais. O conjunto `LIGHT` preserva
os valores atuais do tema único (`printgest/ui/theme.py:CORES`, chaves com
hífen convertidas para underscore) para o claro não mudar de aparência; as
chaves semânticas do pacote original (`bg`, `danger_bg`, …) coexistem para
as regras extras do `base.qss`. `DARK` deriva do pacote de tema (Slate),
com os estados legíveis sobre fundo escuro.
"""

LIGHT = {
    # legados do tema atual (valores de CORES, chaves com underscore)
    "canvas": "#F5F5F7",
    "surface": "#FFFFFF",
    "surface_muted": "#F5F5F7",
    "borda": "#D8D8DC",
    "borda_forte": "#C7C7CC",
    "texto": "#1D1D1F",
    "texto_muted": "#6E6E73",
    "primary": "#0071E3",
    # Hover escurecido (era #0077ED, 4,32:1 com on_primary): iguala o active.
    "primary_hover": "#0068C8",
    "primary_active": "#0068C8",
    "primary_container": "#EAF3FF",
    "on_primary": "#FFFFFF",
    "tertiary": "#AF52DE",
    "sucesso": "#1B7031",
    "sucesso_container": "#E3F3E7",
    "atencao": "#B25000",
    "atencao_hover": "#93400A",
    "atencao_container": "#FFF4E8",
    "atencao_borda": "#F3C99A",
    "erro": "#D70015",
    "erro_container": "#FCEEEE",
    "erro_borda": "#F2B8BC",
    "focus": "#0071E3",
    "acao": "#0066CC",
    "borda_campo": "#8E8E93",
    # semânticos do pacote de tema
    "bg": "#F8FAFC",
    "surface_alt": "#F1F5F9",
    "border": "#CBD5E1",
    "control_border": "#64748B",
    "text": "#0F172A",
    "text_muted": "#475569",
    "danger_bg": "#FEE2E2",
    "danger_fg": "#991B1B",
    "warning_bg": "#FEF3C7",
    "warning_fg": "#92400E",
    "success_bg": "#D1FAE5",
    "success_fg": "#065F46",
}

DARK = {
    # legados derivados para fundo escuro
    "canvas": "#020617",
    "surface": "#0F172A",
    "surface_muted": "#1E293B",
    "borda": "#334155",
    "borda_forte": "#475569",
    "texto": "#F1F5F9",
    "texto_muted": "#94A3B8",
    "primary": "#2563EB",
    "primary_hover": "#1D4ED8",
    "primary_active": "#1E40AF",
    "primary_container": "#172554",
    "on_primary": "#FFFFFF",
    "tertiary": "#C084FC",
    "sucesso": "#6EE7B7",
    "sucesso_container": "#064E3B",
    "atencao": "#FCD34D",
    "atencao_hover": "#FBBF24",
    "atencao_container": "#78350F",
    "atencao_borda": "#92400E",
    "erro": "#FCA5A5",
    "erro_container": "#7F1D1D",
    "erro_borda": "#991B1B",
    "focus": "#60A5FA",
    "acao": "#60A5FA",
    "borda_campo": "#64748B",
    # semânticos do pacote de tema (Slate 950/900)
    "bg": "#020617",
    "surface_alt": "#1E293B",
    "border": "#334155",
    "control_border": "#64748B",
    "text": "#F1F5F9",
    "text_muted": "#94A3B8",
    "danger_bg": "#7F1D1D",
    "danger_fg": "#FECACA",
    "warning_bg": "#78350F",
    "warning_fg": "#FDE68A",
    "success_bg": "#064E3B",
    "success_fg": "#A7F3D0",
}
