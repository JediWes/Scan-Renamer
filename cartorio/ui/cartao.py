"""Partes comuns dos cartoes de tipo de documento (cabecalho e status)."""
import tkinter as tk

from ..tema import T, FONT_SM, FONT_XS, F_TITULO
from . import anim
from .widgets import PontoStatus

TEXTO_ESTADO = {
    "pronto": ("Pronto", "OK", False),
    "lendo": ("Lendo documentos", "WARN", True),
    "configurar": ("Escolha a pasta", "WARN", False),
}


def cabecalho_cartao(dono, pai, titulo, descricao):
    """Titulo do tipo, regra de nome e status animado."""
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
    dono._ponto = PontoStatus(linha)
    dono._ponto.pack(side="left", padx=(0, 6))
    dono.lbl_status = tk.Label(linha, text="Pronto", font=FONT_SM, bg=T("CARD"), fg=T("SUBTEXT"))
    dono.lbl_status.pack(side="left")
    tk.Frame(pai, bg=T("SEP"), height=1).pack(fill="x", pady=(0, 12))
    return cab


def atualizar_status_cartao(dono, estado):
    texto, cor, pulsar = TEXTO_ESTADO.get(estado, TEXTO_ESTADO["pronto"])
    if dono.lbl_status.cget("text") != texto:
        anim.trocar_texto(dono.lbl_status, texto, T("SUBTEXT"))
    dono._ponto.definir(T(cor), pulsar)
