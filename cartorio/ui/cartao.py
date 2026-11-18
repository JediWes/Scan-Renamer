"""Partes comuns dos cartoes de tipo de documento (cabecalho e status)."""
import tkinter as tk

from ..tema import T, FONT_SM, FONT_XS, F_TITULO
from . import anim
from .widgets import Dica, PontoStatus

TEXTO_ESTADO = {
    "ativo": ("Monitorando", "OK", True),
    "parado": ("Parado", "MUTED", False),
    "pausado": ("Pausado", "WARN", False),
    "configurar": ("Escolha a pasta", "WARN", False),
    "manual": ("Sem renomeação automática", "MUTED", False),
}


def cabecalho_cartao(dono, pai, titulo, descricao, monitorar_var=None, ao_mudar=None):
    """Titulo do tipo, regra de nome, status animado e a opcao de monitorar."""
    cab = tk.Frame(pai, bg=T("PANEL"))
    cab.pack(fill="x", pady=(0, 10))
    esq = tk.Frame(cab, bg=T("PANEL"))
    esq.pack(side="left")
    tk.Label(esq, text=titulo, font=F_TITULO, bg=T("PANEL"), fg=T("TEXT"), anchor="w").pack(anchor="w")
    tk.Label(esq, text=descricao, font=FONT_XS, bg=T("PANEL"), fg=T("MUTED"), anchor="w").pack(anchor="w")

    dir_ = tk.Frame(cab, bg=T("PANEL"))
    dir_.pack(side="right")
    linha = tk.Frame(dir_, bg=T("CARD"), padx=10, pady=4)
    linha.pack(anchor="e")
    if monitorar_var is not None:
        chk = tk.Checkbutton(dir_, text="Monitorar este tipo", variable=monitorar_var,
                             command=ao_mudar, font=FONT_SM, bg=T("PANEL"), fg=T("TEXT"),
                             selectcolor=T("ENTRY_BG"), activebackground=T("PANEL"),
                             activeforeground=T("TEXT"), highlightthickness=0, bd=0)
        chk.pack(anchor="e", pady=(4, 0))
        Dica(chk, "Desmarque para pausar só este tipo. O botão Monitorar, no topo, "
                  "liga e desliga todos os tipos marcados.")
    dono._ponto = PontoStatus(linha)
    dono._ponto.pack(side="left", padx=(0, 6))
    dono.lbl_status = tk.Label(linha, text="Parado", font=FONT_SM, bg=T("CARD"), fg=T("SUBTEXT"))
    dono.lbl_status.pack(side="left")
    tk.Frame(pai, bg=T("SEP"), height=1).pack(fill="x", pady=(0, 12))
    return cab


def atualizar_status_cartao(dono, estado):
    texto, cor, pulsar = TEXTO_ESTADO.get(estado, TEXTO_ESTADO["parado"])
    if dono.lbl_status.cget("text") != texto:
        anim.trocar_texto(dono.lbl_status, texto, T("OK") if estado == "ativo" else T("SUBTEXT"))
    dono._ponto.definir(T(cor), pulsar)
