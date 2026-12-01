"""Janela de configuracoes."""
import tkinter as tk
from tkinter import messagebox

from ..tema import T, FONT_SM, FONT_XS, F_SECAO, F_TITULO
from ..constantes import EXTENSOES_PADRAO
from . import anim
from .widgets import Botao


class TelaConfiguracoes(tk.Toplevel):
    TODAS_EXTS = EXTENSOES_PADRAO

    def __init__(self, master, prefs, callback):
        super().__init__(master)
        self.title("Configurações")
        self.geometry("440x260")
        self.resizable(False, False)
        self.configure(bg=T("BG"))
        self.grab_set()
        self.callback = callback
        self.prefs    = dict(prefs)
        self._build()

    def _build(self):
        tk.Label(self, text="Configurações", font=F_TITULO,
                 bg=T("BG"), fg=T("TEXT"), anchor="w").pack(fill="x", padx=26, pady=(18, 0))

        body = tk.Frame(self, bg=T("BG"), padx=26, pady=18)
        body.pack(fill="both", expand=True)

        # Extensões
        self._sec(body, "Extensões consideradas")
        tk.Label(body, text="Tipos de arquivo contados na pasta e incluídos na renomeação em lote.",
                 font=FONT_XS, bg=T("BG"), fg=T("MUTED"), anchor="w").pack(fill="x")
        ativas = set(self.prefs.get("extensoes", self.TODAS_EXTS))
        self.ext_vars = {}
        ef = tk.Frame(body, bg=T("BG"))
        ef.pack(fill="x", pady=(4, 16))
        for i, ext in enumerate(self.TODAS_EXTS):
            var = tk.BooleanVar(value=ext in ativas)
            self.ext_vars[ext] = var
            tk.Checkbutton(ef, text=ext, variable=var,
                           font=FONT_SM, bg=T("BG"), fg=T("TEXT"),
                           selectcolor=T("CARD"),
                           activebackground=T("BG"), activeforeground=T("TEXT"),
                           highlightthickness=0, bd=0
                           ).grid(row=i//4, column=i%4, sticky="w", padx=8, pady=3)

        bf = tk.Frame(self, bg=T("BG"), padx=26, pady=12)
        bf.pack(fill="x")
        Botao(bf, "Cancelar", self.destroy, variante="secundario").pack(side="right", padx=(8, 0))
        Botao(bf, "Salvar", self._salvar, largura=96).pack(side="right")
        self.bind("<Escape>", lambda e: self.destroy())
        anim.surgir(self)

    def _sec(self, p, t):
        tk.Label(p, text=t, font=F_SECAO,
                 bg=T("BG"), fg=T("MUTED"), anchor="w").pack(fill="x", pady=(0, 2))

    def _salvar(self):
        exts = [e for e, v in self.ext_vars.items() if v.get()]
        if not exts:
            messagebox.showwarning("Atenção", "Selecione ao menos uma extensão.", parent=self)
            return
        # Guarda dados e callback ANTES de destruir a janela
        novas = {"extensoes": exts}
        cb = self.callback
        # Destrói a janela PRIMEIRO — evita que winfo_children() do App
        # a destrua no meio da execução ao chamar _aplicar_tema_live()
        self.destroy()
        # Agora chama o callback fora do contexto do Toplevel
        cb(novas)
