"""Barra lateral com os tipos de documento, status de cada um e selecao animada."""
import tkinter as tk

from ..tema import T, FONT_XS, F_ABA, F_SECAO
from . import anim
from .cartao import TEXTO_ESTADO
from .widgets import PontoStatus


class BarraTipos(tk.Frame):
    LARGURA = 220

    def __init__(self, pai, definicoes, ao_selecionar):
        super().__init__(pai, bg=T("SIDEBAR"), width=self.LARGURA)
        self.pack_propagate(False)
        self._ao_selecionar = ao_selecionar
        self._itens = {}
        self._atual = None
        # Resumo do monitoramento geral (preenchido pela janela principal)
        self._resumo = tk.Label(self, text="", font=FONT_XS, bg=T("SIDEBAR"), fg=T("MUTED"),
                                anchor="w", justify="left")
        self._resumo.pack(fill="x", padx=18, pady=(14, 0))
        tk.Label(self, text="Tipos de documento", font=F_SECAO, bg=T("SIDEBAR"), fg=T("MUTED"),
                 anchor="w").pack(fill="x", padx=18, pady=(10, 8))
        self._lista = tk.Frame(self, bg=T("SIDEBAR"))
        self._lista.pack(fill="x")
        self._ind = tk.Frame(self._lista, bg=T("ACCENT"), width=3)
        for i, d in enumerate(definicoes):
            if i == 3:
                # Separa as declaracoes dos demais tipos
                tk.Frame(self._lista, bg=T("SEP"), height=1).pack(fill="x", padx=18, pady=6)
            self._criar_item(d)
        tk.Label(self, text="Atalhos: Ctrl+1 a Ctrl+5", font=FONT_XS, bg=T("SIDEBAR"),
                 fg=T("MUTED"), anchor="w").pack(side="bottom", fill="x", padx=18, pady=12)

    def _criar_item(self, d):
        tid = d["id"]
        f = tk.Frame(self._lista, bg=T("SIDEBAR"), cursor="hand2", padx=18, pady=8)
        f.pack(fill="x")
        linha = tk.Frame(f, bg=T("SIDEBAR"))
        linha.pack(fill="x")
        ponto = PontoStatus(linha)
        ponto.pack(side="left", padx=(0, 8))
        nome = tk.Label(linha, text=d["nome"], font=F_ABA, bg=T("SIDEBAR"), fg=T("SUBTEXT"), anchor="w")
        nome.pack(side="left")
        sub = tk.Label(f, text="", font=FONT_XS, bg=T("SIDEBAR"), fg=T("MUTED"), anchor="w")
        sub.pack(fill="x", padx=(20, 0))
        item = {"frame": f, "linha": linha, "ponto": ponto, "nome": nome, "sub": sub, "hover": False}
        self._itens[tid] = item
        for w in (f, linha, ponto, nome, sub):
            w.bind("<Button-1>", lambda e, t=tid: self.selecionar(t))
            w.bind("<Enter>", lambda e, t=tid: self._hover(t, True))
            w.bind("<Leave>", lambda e, t=tid: self._hover(t, False))

    def _cor_fundo(self, tid):
        if tid == self._atual:
            return T("CARD")
        return anim.misturar(T("SIDEBAR"), T("CARD"), 0.5) if self._itens[tid]["hover"] else T("SIDEBAR")

    def _pintar(self, tid, dur=160):
        item = self._itens[tid]
        destino = self._cor_fundo(tid)
        inicio = item["frame"].cget("bg")

        def quadro(p):
            cor = anim.misturar(inicio, destino, p)
            for k in ("frame", "linha", "nome", "sub"):
                item[k].configure(bg=cor)
            item["ponto"].configure(bg=cor)
            item["ponto"]._fundo = cor
        anim.animar(item["frame"], "fundo", dur, quadro)
        item["nome"].configure(fg=T("TEXT") if tid == self._atual else T("SUBTEXT"))

    def _hover(self, tid, dentro):
        self._itens[tid]["hover"] = dentro
        self._pintar(tid)

    def selecionar(self, tid, animar=True):
        if tid not in self._itens:
            return
        anterior, self._atual = self._atual, tid
        for t in self._itens:
            self._pintar(t, 200 if animar else 1)
        self.update_idletasks()
        f = self._itens[tid]["frame"]
        y1, h1 = f.winfo_y(), f.winfo_height()
        if animar and anterior and self._ind.winfo_ismapped():
            y0, h0 = self._ind.winfo_y(), self._ind.winfo_height()
            anim.animar(self, "indicador", 260,
                        lambda p: self._ind.place(x=0, y=int(y0 + (y1 - y0) * p),
                                                  width=3, height=int(h0 + (h1 - h0) * p)))
        else:
            self._ind.place(x=0, y=y1, width=3, height=h1)
        self._ind.lift()
        self._ao_selecionar(tid)

    def realinhar(self):
        if self._atual and (str(self), "indicador") not in anim._ativas:
            f = self._itens[self._atual]["frame"]
            self._ind.place(x=0, y=f.winfo_y(), width=3, height=f.winfo_height())

    def definir_estado(self, tid, estado, subtitulo):
        item = self._itens.get(tid)
        if not item:
            return
        _, cor, pulsar = TEXTO_ESTADO.get(estado, TEXTO_ESTADO["parado"])
        item["ponto"].definir(T(cor), pulsar)
        if item["sub"].cget("text") != subtitulo:
            anim.trocar_texto(item["sub"], subtitulo,
                              T("WARN") if estado == "configurar" else T("MUTED"), 220)

    def definir_resumo(self, texto, cor):
        if self._resumo.cget("text") != texto:
            anim.trocar_texto(self._resumo, texto, cor, 240)

    @property
    def atual(self):
        return self._atual
