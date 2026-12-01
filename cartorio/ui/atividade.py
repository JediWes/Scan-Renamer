"""Lista de atividade unificada: tudo que o app fez com os arquivos, de todos os tipos."""
import os
import time
import tkinter as tk
from tkinter import ttk, simpledialog

from .. import historico
from ..renomeador import ignorar_temporariamente
from ..tema import T, FONT_SM, FONT_XS, F_SECAO
from . import anim
from .widgets import Botao, CampoTexto, Dica

LIMITE = 800
TODOS = "Todos os tipos"

ROTULO_ACAO = {
    historico.RENOMEAR: "Numerado", historico.LOTE: "Lote", historico.SCANNER: "Digitalizado",
    historico.PROCURACAO: "Lido", historico.CORRIGIR: "Corrigido", historico.DESFAZER: "Desfeito",
    historico.DESCARTAR: "Descartado",
}
ROTULO_SITUACAO = {historico.OK: "OK", historico.REVISAR: "Revisar", historico.ERRO: "Erro"}


def _quando(data_hora):
    hoje = time.strftime("%Y-%m-%d")
    if data_hora.startswith(hoje):
        return data_hora[11:16]
    try:
        return f"{data_hora[8:10]}/{data_hora[5:7]} {data_hora[11:16]}"
    except IndexError:
        return data_hora


class ListaAtividade(tk.Frame):
    def __init__(self, pai, tipos_ids, notificar, desfazer, descartar=None):
        super().__init__(pai, bg=T("BG"))
        self.notificar = notificar
        self._desfazer = desfazer
        self._descartar_cb = descartar
        self._resolveu = {}           # id(registro que resolve) -> id(registro resolvido)
        self._registros = []          # dicts do historico, mais antigo primeiro
        self._resolvidos = {}         # id(registro) -> "Corrigido" | "Desfeito"
        self._por_iid = {}
        self.filtro_tipo = tk.StringVar(value=TODOS)
        self.so_revisar = tk.BooleanVar(value=False)
        self.busca = tk.StringVar(value="")
        self._build(tipos_ids)
        for ln in historico.ler()[-LIMITE:]:
            self._incorporar(ln)
        self._redesenhar()

    # Interface

    def _build(self, tipos_ids):
        cab = tk.Frame(self, bg=T("BG"))
        cab.pack(fill="x", pady=(0, 6))
        tk.Label(cab, text="Atividade", font=F_SECAO, bg=T("BG"), fg=T("MUTED")).pack(side="left")
        cb = ttk.Combobox(cab, textvariable=self.filtro_tipo, values=[TODOS] + list(tipos_ids),
                          state="readonly", width=15, font=FONT_SM)
        cb.pack(side="left", padx=(12, 6))
        cb.bind("<<ComboboxSelected>>", lambda e: self._redesenhar())
        chk = tk.Checkbutton(cab, text="Só revisar", variable=self.so_revisar,
                             command=self._redesenhar, font=FONT_SM, bg=T("BG"), fg=T("TEXT"),
                             selectcolor=T("ENTRY_BG"), activebackground=T("BG"),
                             activeforeground=T("TEXT"), highlightthickness=0, bd=0)
        chk.pack(side="left", padx=(0, 8))
        Dica(chk, "Mostra só os arquivos que precisam de conferência")
        campo = CampoTexto(cab, self.busca, exemplo="Buscar nome ou placa", width=16)
        campo.pack(side="left", ipady=4)
        self.busca.trace_add("write", lambda *_: self._agendar_busca())
        self._job_busca = None

        Botao(cab, "Planilha", self._abrir_csv, variante="fantasma", tamanho="sm",
              dica="Abre o histórico completo no Excel").pack(side="right")
        Botao(cab, "Desfazer", lambda: self._desfazer(), variante="secundario",
              tamanho="sm", dica="Volta a última renomeação ao nome anterior  (Ctrl+Z)"
              ).pack(side="right", padx=(0, 6))
        Botao(cab, "Abrir", self._abrir_arquivo, variante="secundario", tamanho="sm",
              dica="Abre o arquivo selecionado").pack(side="right", padx=(0, 6))
        Botao(cab, "Descartar", self._descartar, variante="secundario", tamanho="sm",
              dica="Escaneou errado? Tira o arquivo da pasta (vai para a subpasta Descartados) "
                   "e, se era o último número, a numeração volta  (Delete)"
              ).pack(side="right", padx=(0, 6))
        Botao(cab, "Corrigir", self._corrigir, tamanho="sm",
              dica="Renomeia o arquivo selecionado (ou dê dois cliques numa linha a revisar)"
              ).pack(side="right", padx=(0, 6))

        self._detalhe = tk.Label(self, text="Selecione uma linha para ver os detalhes.",
                                 font=FONT_XS, bg=T("BG"), fg=T("MUTED"), anchor="w",
                                 justify="left", wraplength=1000)
        self._detalhe.pack(side="bottom", fill="x", pady=(6, 0))

        caixa = tk.Frame(self, bg=T("BG"))
        caixa.pack(fill="both", expand=True)
        cols = ("quando", "tipo", "acao", "de", "para", "situacao")
        self.tv = ttk.Treeview(caixa, columns=cols, show="headings", selectmode="browse")
        for col, titulo, larg, est in (("quando", "Quando", 70, False), ("tipo", "Tipo", 104, False),
                                       ("acao", "Ação", 84, False), ("de", "Arquivo original", 140, True),
                                       ("para", "Novo nome", 240, True), ("situacao", "Situação", 76, False)):
            self.tv.heading(col, text=titulo, anchor="w")
            self.tv.column(col, width=larg, minwidth=50, stretch=est, anchor="w")
        sb = ttk.Scrollbar(caixa, orient="vertical", command=self.tv.yview)
        self.tv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tv.pack(side="left", fill="both", expand=True)
        self.tv.tag_configure("revisar", foreground=T("WARN"))
        self.tv.tag_configure("erro", foreground=T("ERR"))
        self.tv.tag_configure("apagado", foreground=T("MUTED"))
        self.tv.bind("<<TreeviewSelect>>", lambda e: self._mostrar_detalhe())
        self.tv.bind("<Double-1>", self._duplo_clique)
        self.tv.bind("<Delete>", lambda e: self._descartar())
        self._vazio = tk.Label(caixa, text="Nada por aqui ainda.\nAs renomeações e "
                                           "digitalizações de todos os tipos aparecem aqui.",
                               font=FONT_SM, bg=T("PANEL"), fg=T("MUTED"), justify="center")

    # Dados

    def _incorporar(self, ln):
        """Adiciona um registro e marca o registro anterior que ele resolve."""
        acao = ln.get("acao")
        if acao in (historico.CORRIGIR, historico.DESFAZER, historico.DESCARTAR):
            for anterior in reversed(self._registros):
                arquivo = anterior.get("para") or anterior.get("de")   # erro: ficou o original
                if anterior.get("pasta") == ln.get("pasta") and arquivo == ln.get("de") \
                        and id(anterior) not in self._resolvidos:
                    self._resolvidos[id(anterior)] = ROTULO_ACAO[acao]
                    self._resolveu[id(ln)] = id(anterior)
                    # Desfazer um descarte devolve a linha original ao estado anterior
                    if acao == historico.DESFAZER and anterior.get("acao") == historico.DESCARTAR:
                        self._resolvidos.pop(self._resolveu.get(id(anterior)), None)
                    break
        self._registros.append(ln)
        del self._registros[:-LIMITE]

    def adicionar(self, ln):
        """Registro novo vindo do historico (thread da interface)."""
        self._incorporar(ln)
        self._redesenhar(destacar=ln)

    def _situacao(self, ln):
        resolvido = self._resolvidos.get(id(ln))
        if resolvido:
            return resolvido, "apagado"
        sit = ln.get("situacao") or historico.OK
        if ln.get("acao") == historico.DESFAZER:
            return "Desfeito", "apagado"
        return ROTULO_SITUACAO.get(sit, sit), (sit if sit in (historico.REVISAR, historico.ERRO) else "")

    def _visivel(self, ln):
        tipo = self.filtro_tipo.get()
        if tipo != TODOS and ln.get("tipo") != tipo:
            return False
        if self.so_revisar.get():
            if self._situacao(ln)[0] not in ("Revisar", "Erro"):
                return False
        termo = self.busca.get().strip().lower()
        if termo:
            alvo = " ".join(ln.get(c, "") for c in ("tipo", "de", "para", "detalhe")).lower()
            if termo not in alvo:
                return False
        return True

    def _agendar_busca(self):
        if self._job_busca:
            self.after_cancel(self._job_busca)
        self._job_busca = self.after(200, self._redesenhar)

    def _redesenhar(self, destacar=None):
        self._job_busca = None
        selecionado = self._selecionado()
        self.tv.delete(*self.tv.get_children())
        self._por_iid.clear()
        novo_iid = None
        for ln in reversed(self._registros):
            if not self._visivel(ln):
                continue
            situacao, tag = self._situacao(ln)
            iid = self.tv.insert("", "end", tags=(tag,) if tag else (), values=(
                _quando(ln.get("data_hora", "")), ln.get("tipo", ""),
                ROTULO_ACAO.get(ln.get("acao"), ln.get("acao", "")),
                ln.get("de", ""), ln.get("para", "") or "—", situacao))
            self._por_iid[iid] = ln
            if ln is destacar:
                novo_iid = iid
            elif ln is selecionado:
                self.tv.selection_set(iid)
        if self._por_iid:
            self._vazio.place_forget()
        else:
            filtrado = self.filtro_tipo.get() != TODOS or self.so_revisar.get() or self.busca.get()
            self._vazio.configure(text="Nenhum registro com esses filtros." if filtrado else
                                  "Nada por aqui ainda.\nAs renomeações e digitalizações "
                                  "de todos os tipos aparecem aqui.")
            self._vazio.place(relx=0.5, rely=0.5, anchor="center")
        if novo_iid:
            self._realcar(novo_iid)

    def _realcar(self, iid):
        """Linha nova surge destacada e o destaque se desfaz."""
        tag = f"novo{iid}"
        tags = tuple(self.tv.item(iid, "tags")) + (tag,)
        self.tv.item(iid, tags=tags)
        base, destaque = T("PANEL"), T("NOTIF_BG")

        def quadro(p):
            try:
                self.tv.tag_configure(tag, background=anim.misturar(destaque, base, p))
            except tk.TclError:
                pass
        anim.animar(self.tv, tag, 1400, quadro, easing=anim.ease_in_out_cubic)

    # Selecao e acoes

    def _selecionado(self):
        sel = self.tv.selection()
        return self._por_iid.get(sel[0]) if sel else None

    def _caminho(self, ln):
        """
        Arquivo da linha: o novo nome; se nao houve renomeacao (ex.: erro de
        leitura), o arquivo original, que continua na pasta com o nome de antes.
        """
        if not ln:
            return None
        pasta = ln.get("pasta", "")
        candidatos = [ln.get("para")]
        if ln.get("acao") != historico.SCANNER:
            candidatos.append(ln.get("de"))
        candidatos = [os.path.join(pasta, c) for c in candidatos if c]
        for c in candidatos:
            if os.path.exists(c):
                return c
        return candidatos[0] if candidatos else None

    def _mostrar_detalhe(self):
        ln = self._selecionado()
        if not ln:
            return
        situacao, tag = self._situacao(ln)
        partes = [ln.get("data_hora", ""), ln.get("pasta", "")]
        if ln.get("detalhe"):
            partes.append(ln["detalhe"])
        texto = "   ·   ".join(p for p in partes if p)
        if situacao == "Revisar":
            texto += "\nDê dois cliques na linha para corrigir o nome."
        elif situacao == "Erro":
            texto += ("\nO arquivo ficou com o nome original. Dê dois cliques para nomeá-lo à mão, "
                      "ou use “Nomear arquivos da pasta” para tentar ler de novo.")
        cor = T("WARN") if tag == historico.REVISAR else (T("ERR") if tag == historico.ERRO
                                                          else T("SUBTEXT"))
        anim.trocar_texto(self._detalhe, texto, cor, 200)

    def _duplo_clique(self, _):
        ln = self._selecionado()
        if ln and self._situacao(ln)[0] in ("Revisar", "Erro"):
            self._corrigir()
        else:
            self._abrir_arquivo()

    def _corrigir(self):
        ln = self._selecionado()
        caminho = self._caminho(ln)
        if not caminho:
            self.notificar("Selecione um arquivo", "Escolha uma linha da lista.", "info")
            return
        if not os.path.exists(caminho):
            self.notificar("Arquivo não encontrado",
                           f"{os.path.basename(caminho)} não está mais em {os.path.dirname(caminho)}.",
                           "erro")
            return
        atual = os.path.splitext(os.path.basename(caminho))[0]
        situacao = self._situacao(ln)[0]
        sugestao = "Procuração " if situacao in ("Revisar", "Erro") and ln.get("tipo") == "Procurações" \
            else atual
        novo = simpledialog.askstring("Corrigir nome", "Novo nome do arquivo (sem extensão):",
                                      initialvalue=sugestao, parent=self.winfo_toplevel())
        if not novo or not novo.strip() or novo.strip() == atual:
            return
        try:
            destino = historico.renomear(caminho, novo.strip(), ln.get("tipo", ""),
                                         antes_de_renomear=lambda p: ignorar_temporariamente(p, 15))
        except Exception as e:
            self.notificar("Não foi possível renomear", str(e), "erro")
            return
        self.notificar("Nome corrigido", os.path.basename(destino), "ok")

    def _descartar(self):
        ln = self._selecionado()
        caminho = self._caminho(ln)
        if not caminho or ln.get("acao") in (historico.DESCARTAR, historico.DESFAZER) \
                and historico.PASTA_DESCARTADOS in (ln.get("para") or ""):
            self.notificar("Selecione um arquivo", "Escolha na lista o arquivo a descartar.", "info")
            return
        if not os.path.exists(caminho):
            self.notificar("Arquivo não encontrado", os.path.basename(caminho), "erro")
            return
        if self._descartar_cb:
            self._descartar_cb(caminho, ln.get("tipo", ""))

    def _abrir_arquivo(self):
        caminho = self._caminho(self._selecionado())
        if not caminho:
            self.notificar("Selecione um arquivo", "Escolha uma linha da lista.", "info")
            return
        if not os.path.exists(caminho):
            self.notificar("Arquivo não encontrado", os.path.basename(caminho), "erro")
            return
        try:
            os.startfile(caminho)
        except (AttributeError, OSError) as e:
            self.notificar("Não foi possível abrir", str(e), "erro")

    def _abrir_csv(self):
        if not os.path.exists(historico.ARQUIVO):
            self.notificar("Sem registros", "O histórico ainda está vazio.", "info")
            return
        try:
            os.startfile(historico.ARQUIVO)
        except (AttributeError, OSError) as e:
            self.notificar("Não foi possível abrir", str(e), "erro")

    def selecionar_ultimo_revisar(self):
        for iid, ln in self._por_iid.items():
            if self._situacao(ln)[0] == "Revisar":
                self.tv.selection_set(iid)
                self.tv.see(iid)
                return True
        return False
