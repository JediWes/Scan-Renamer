"""Aba de procuracoes: le o documento e nomeia pelo conteudo."""
import os
import tkinter as tk
from tkinter import ttk, filedialog, simpledialog

from ..procuracao import (NOME_PARTICULAR, NOME_PUBLICA, NOME_VEICULO, PARTICULAR, PUBLICA,
                          pendentes_na_pasta, renomear_manual)
from ..tema import T, FONT_SM, FONT_XS, F_MINI, F_MONO_XS, F_SECAO, espacado
from . import anim
from .widgets import BarraAtividade, Botao, CampoTexto

ROTULO_TIPO = {PUBLICA: "Pública", PARTICULAR: "Particular"}


class AbaProcuracao(tk.Frame):
    def __init__(self, parent, controle, notificar, log):
        super().__init__(parent, bg=T("BG"))
        self.controle = controle
        self.notificar = notificar
        self.log = log
        self.pasta_var = tk.StringVar(value=controle.pasta)
        self.pend_var = tk.StringVar(value="—")
        self._linhas = {}      # id da linha -> Resultado
        self._contagem = None
        self._build()
        for r in controle.processador.resultados:
            self.adicionar(r, animar=False)
        self._visual_monitorando(controle.monitorando, animar=False)
        self.atualizar()

    # Interface

    def _build(self):
        corpo = tk.Frame(self, bg=T("BG"), padx=20, pady=14)
        corpo.pack(fill="both", expand=True)

        painel = tk.Frame(corpo, bg=T("PANEL"), highlightbackground=T("BORDER"),
                          highlightthickness=1)
        painel.pack(fill="x")
        interno = tk.Frame(painel, bg=T("PANEL"), padx=20, pady=16)
        interno.pack(fill="both", expand=True)

        esq = tk.Frame(interno, bg=T("PANEL"))
        esq.pack(side="left", fill="both", expand=True, padx=(0, 16))
        self._rotulo(esq, "Pasta das procurações")
        lp = tk.Frame(esq, bg=T("PANEL"))
        lp.pack(fill="x", pady=(4, 4))
        CampoTexto(lp, self.pasta_var, exemplo="Escolha a pasta onde as procurações são salvas"
                   ).pack(side="left", fill="x", expand=True, ipady=8, padx=(0, 8))
        Botao(lp, "Procurar", self._escolher_pasta).pack(side="right")

        lf = tk.Frame(esq, bg=T("PANEL"))
        lf.pack(fill="x", pady=(4, 12))
        tk.Label(lf, text="Aguardando nome:", font=FONT_XS, bg=T("PANEL"),
                 fg=T("MUTED")).pack(side="left")
        tk.Label(lf, textvariable=self.pend_var, font=F_MONO_XS, bg=T("PANEL"),
                 fg=T("OK")).pack(side="left", padx=5)
        Botao(lf, "Nomear arquivos da pasta", self._processar_pendentes, variante="secundario",
              tamanho="sm", dica="Lê e nomeia agora os arquivos que já estão na pasta"
              ).pack(side="right")

        self.btn_var = tk.StringVar(value="Iniciar monitoramento  [F5]")
        self.btn = Botao(esq, comando=self.alternar, tamanho="lg", textvariable=self.btn_var,
                         largura=200)
        self.btn.pack(fill="x", pady=(0, 8))

        barra = tk.Frame(esq, bg=T("CARD"), highlightbackground=T("BORDER"), highlightthickness=1)
        barra.pack(fill="x")
        self._dot = tk.Frame(barra, bg=T("MUTED"), width=4)
        self._dot.pack(side="left", fill="y")
        self._resp = anim.Respiracao(self._dot, "bg", T("OK"),
                                     anim.misturar(T("OK"), T("CARD"), 0.75))
        tk.Label(barra, text=espacado("STATUS"), font=F_MINI, bg=T("CARD"),
                 fg=T("MUTED")).pack(side="left", padx=(10, 6), pady=7)
        self.lbl_status = tk.Label(barra, text="Parado", font=FONT_SM, bg=T("CARD"),
                                   fg=T("SUBTEXT"))
        self.lbl_status.pack(side="left")
        self._atividade = BarraAtividade(esq)
        self._atividade.pack(fill="x", pady=(6, 0))

        # Regras de nome
        dir_ = tk.Frame(interno, bg=T("CARD2"), highlightbackground=T("BORDER"),
                        highlightthickness=1)
        dir_.pack(side="right", fill="y")
        tk.Frame(dir_, bg=T("CARD2"), width=330, height=1).pack()
        tk.Label(dir_, text="Como os arquivos são nomeados", font=F_SECAO, bg=T("CARD2"),
                 fg=T("TEXT"), anchor="w").pack(fill="x", padx=14, pady=(10, 6))
        for titulo, modelo in (
                ("Pública", NOME_PUBLICA.format(outorgante="Nome do Outorgante")),
                ("Particular de veículo", NOME_VEICULO.format(placa="ABC1D23")),
                ("Particular (outros)", NOME_PARTICULAR.format(outorgante="Nome do Outorgante"))):
            tk.Label(dir_, text=titulo, font=FONT_XS, bg=T("CARD2"), fg=T("MUTED"),
                     anchor="w").pack(fill="x", padx=14)
            tk.Label(dir_, text=modelo, font=F_MONO_XS, bg=T("CARD2"), fg=T("SUBTEXT"),
                     anchor="w", justify="left", wraplength=300).pack(fill="x", padx=14, pady=(0, 4))
        tk.Label(dir_, text="Quando algo não é encontrado, o arquivo fica como "
                            "“Procuração - revisar” e aparece destacado abaixo.",
                 font=FONT_XS, bg=T("CARD2"), fg=T("WARN"), anchor="w", justify="left",
                 wraplength=300).pack(fill="x", padx=14, pady=(2, 8))

        # Resultados
        cab = tk.Frame(corpo, bg=T("BG"))
        cab.pack(fill="x", pady=(14, 6))
        tk.Label(cab, text="Procurações nomeadas", font=F_SECAO, bg=T("BG"),
                 fg=T("MUTED")).pack(side="left")
        Botao(cab, "Abrir pasta", self._abrir_pasta, variante="secundario", tamanho="sm"
              ).pack(side="right")
        Botao(cab, "Abrir arquivo", self._abrir_arquivo, variante="secundario", tamanho="sm"
              ).pack(side="right", padx=(0, 6))
        self._btn_corrigir = Botao(cab, "Corrigir nome", self._corrigir, tamanho="sm",
                                   dica="Renomeia o arquivo selecionado (ou dê dois cliques na linha)")
        self._btn_corrigir.pack(side="right", padx=(0, 6))

        self._detalhe = tk.Label(corpo, text="Selecione uma linha para ver o que foi lido.",
                                 font=FONT_XS, bg=T("BG"), fg=T("MUTED"), anchor="w",
                                 justify="left", wraplength=900)
        self._detalhe.pack(side="bottom", fill="x", pady=(6, 0))
        tabela = tk.Frame(corpo, bg=T("BG"))
        tabela.pack(fill="both", expand=True)
        cols = ("hora", "novo", "original", "situacao")
        self.tv = ttk.Treeview(tabela, columns=cols, show="headings", selectmode="browse")
        for col, titulo, larg, est in (("hora", "Hora", 70, False), ("novo", "Novo nome", 380, True),
                                       ("original", "Arquivo original", 200, True),
                                       ("situacao", "Situação", 90, False)):
            self.tv.heading(col, text=titulo, anchor="w")
            self.tv.column(col, width=larg, minwidth=60, stretch=est, anchor="w")
        sb = ttk.Scrollbar(tabela, orient="vertical", command=self.tv.yview)
        self.tv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tv.pack(side="left", fill="both", expand=True)
        self.tv.tag_configure("revisar", foreground=T("WARN"))
        self.tv.tag_configure("erro", foreground=T("ERR"))
        self.tv.bind("<Double-1>", lambda e: self._corrigir())
        self.tv.bind("<<TreeviewSelect>>", lambda e: self._mostrar_detalhe())


    def _rotulo(self, pai, texto):
        tk.Label(pai, text=texto, font=F_SECAO, bg=T("PANEL"), fg=T("MUTED"),
                 anchor="w").pack(fill="x", pady=(0, 2))

    # Estado

    def _visual_monitorando(self, ativo, animar=True):
        if ativo:
            self.btn_var.set("Parar monitoramento  [F5]")
            self.btn.configure(variante="perigo")
            self._resp.iniciar()
            pasta = self.controle.pasta
            texto = f"Monitorando  ·  {os.path.basename(pasta) or pasta}"
            if animar:
                anim.trocar_texto(self.lbl_status, texto, T("OK"))
            else:
                self.lbl_status.configure(text=texto, fg=T("OK"))
        else:
            self.btn_var.set("Iniciar monitoramento  [F5]")
            self.btn.configure(variante="primario")
            self._resp.parar(T("MUTED"))
            if animar:
                anim.trocar_texto(self.lbl_status, "Parado", T("SUBTEXT"))
            else:
                self.lbl_status.configure(text="Parado", fg=T("SUBTEXT"))

    def atualizar(self):
        """Contador de pendentes e indicador de atividade."""
        pasta = self.controle.pasta_valida()
        if pasta:
            n = len(pendentes_na_pasta(pasta))
            anim.contar(self, self.pend_var, self._contagem, n,
                        lambda k: f"{k} arquivo{'s' if k != 1 else ''}", 500)
            self._contagem = n
        else:
            self._contagem = None
            self.pend_var.set("—")
        if self.controle.ocupado:
            self._atividade.iniciar()
            anim.trocar_texto(self.lbl_status, f"Lendo documento…  ({self.controle.ocupado} na fila)",
                              T("WARN"))
        else:
            self._atividade.parar()
            if self.lbl_status.cget("text").startswith("Lendo"):
                self._visual_monitorando(self.controle.monitorando)

    def alternar(self):
        if self.controle.monitorando:
            self.controle.parar()
            self._visual_monitorando(False)
            self.log("Procurações: monitoramento encerrado.", "info")
            return
        if not self._aplicar_pasta():
            return
        try:
            self.controle.iniciar()
        except Exception as e:
            self.notificar("Não foi possível monitorar", str(e), "erro")
            return
        self._visual_monitorando(True)
        self.log(f"Procurações: monitorando {self.controle.pasta}", "info")
        self.notificar("Monitorando procurações", self.controle.pasta, "ok")
        pend = pendentes_na_pasta(self.controle.pasta)
        if pend:
            self.notificar(f"{len(pend)} arquivo(s) já na pasta",
                           "Use “Nomear arquivos da pasta” para processá-los.", "info")

    def _aplicar_pasta(self):
        p = self.pasta_var.get().strip()
        if not p or not os.path.isdir(p):
            self.notificar("Pasta não configurada", "Escolha a pasta das procurações.", "aviso")
            return False
        if os.path.normcase(p) != os.path.normcase(self.controle.pasta or ""):
            self.controle.definir_pasta(os.path.normpath(p))
        return True

    def _escolher_pasta(self):
        p = filedialog.askdirectory(title="Pasta das procurações",
                                    initialdir=self.pasta_var.get() or None,
                                    parent=self.winfo_toplevel())
        if p:
            self.pasta_var.set(os.path.normpath(p))
            era = self.controle.monitorando
            self._aplicar_pasta()
            if era and not self.controle.monitorando:
                self._visual_monitorando(False)
            self.atualizar()

    def _processar_pendentes(self):
        if not self._aplicar_pasta():
            return
        n = self.controle.processar_pendentes()
        if n:
            self.notificar("Lendo procurações", f"{n} arquivo(s) na fila.", "info")
        else:
            self.notificar("Nada a nomear", "Todos os arquivos da pasta já têm nome de procuração.",
                           "info")
        self.atualizar()

    # Resultados

    def adicionar(self, r, animar=True):
        novo = os.path.basename(r.destino) if r.destino else "—"
        tag = ("erro",) if r.erro else (("revisar",) if r.revisar else ())
        iid = self.tv.insert("", 0, tags=tag, values=(r.hora, novo, os.path.basename(r.original),
                                                      r.situacao))
        self._linhas[iid] = r
        if animar:
            self.tv.selection_set(iid)
            self.tv.see(iid)
        self.atualizar()

    def caminho_alterado(self, antigo, novo):
        """Atualiza a lista quando um arquivo foi renomeado por fora (ex.: desfazer)."""
        chave = os.path.normcase(antigo)
        for iid, r in self._linhas.items():
            if r.destino and os.path.normcase(r.destino) == chave:
                r.destino = novo
                self.tv.item(iid, values=(r.hora, os.path.basename(novo),
                                          os.path.basename(r.original), "Desfeito"), tags=())
        self.atualizar()

    def _selecionado(self):
        sel = self.tv.selection()
        return (sel[0], self._linhas.get(sel[0])) if sel else (None, None)

    def _mostrar_detalhe(self):
        _, r = self._selecionado()
        if not r:
            return
        if r.erro:
            texto, cor = f"Erro: {r.erro}", T("ERR")
        else:
            a = r.analise
            partes = [f"Tipo: {ROTULO_TIPO.get(a.tipo, 'não identificado')}",
                      f"Veículo: {'sim' if a.veiculo else 'não'}"]
            if a.placa:
                partes.append(f"Placa: {a.placa}")
            if a.outorgante:
                partes.append(f"Outorgante: {a.outorgante}")
            partes.append(f"Leitura: {r.origem_texto}")
            texto = "   ·   ".join(partes)
            if r.revisar:
                texto += f"\n{a.motivo()}  Dê dois cliques na linha para corrigir o nome."
            cor = T("WARN") if r.revisar else T("SUBTEXT")
        anim.trocar_texto(self._detalhe, texto, cor, 200)

    def _corrigir(self):
        iid, r = self._selecionado()
        if not r or not r.destino:
            self.notificar("Selecione uma procuração", "Escolha uma linha da lista.", "info")
            return
        if not os.path.exists(r.destino):
            self.notificar("Arquivo não encontrado", os.path.basename(r.destino), "erro")
            return
        atual = os.path.splitext(os.path.basename(r.destino))[0]
        sugestao = atual if not r.revisar else "Procuração "
        novo = simpledialog.askstring("Corrigir nome", "Novo nome do arquivo (sem extensão):",
                                      initialvalue=sugestao, parent=self.winfo_toplevel())
        if not novo or not novo.strip() or novo.strip() == atual:
            return
        try:
            destino = renomear_manual(r.destino, novo.strip())
        except Exception as e:
            self.notificar("Não foi possível renomear", str(e), "erro")
            return
        self.log(f"Procuração renomeada: {os.path.basename(r.destino)}  →  "
                 f"{os.path.basename(destino)}", "ok")
        r.destino, r.revisar = destino, False
        self.tv.item(iid, values=(r.hora, os.path.basename(destino), os.path.basename(r.original),
                                  r.situacao), tags=())
        self._mostrar_detalhe()
        self.notificar("Nome corrigido", os.path.basename(destino), "ok")

    def _abrir_arquivo(self):
        _, r = self._selecionado()
        alvo = r.destino if r and r.destino else None
        if alvo and os.path.exists(alvo):
            try:
                os.startfile(alvo)
            except (AttributeError, OSError) as e:
                self.notificar("Não foi possível abrir", str(e), "erro")
        else:
            self.notificar("Selecione uma procuração", "Escolha uma linha da lista.", "info")

    def _abrir_pasta(self):
        p = self.controle.pasta_valida()
        if not p:
            self.notificar("Pasta não configurada", "Escolha a pasta das procurações.", "aviso")
            return
        try:
            os.startfile(p)
        except (AttributeError, OSError) as e:
            self.notificar("Não foi possível abrir", str(e), "erro")
