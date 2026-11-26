"""Cartoes de Procuracoes (nome pelo conteudo) e de Outros documentos (nome manual)."""
import os
import tkinter as tk
from tkinter import filedialog

from ..procuracao import NOME_PARTICULAR, NOME_PUBLICA, NOME_VEICULO, pendentes_na_pasta
from ..tema import T, FONT, FONT_XS, F_MONO_XS, F_SECAO
from . import anim
from .cartao import atualizar_status_cartao, cabecalho_cartao
from .widgets import BarraAtividade, Botao, CampoTexto


def _rotulo(pai, texto):
    tk.Label(pai, text=texto, font=F_SECAO, bg=T("PANEL"), fg=T("MUTED"),
             anchor="w").pack(fill="x", pady=(0, 2))


def _abrir(pasta, notificar):
    if not pasta or not os.path.isdir(pasta):
        notificar("Pasta não configurada", "Escolha a pasta primeiro.", "aviso")
        return
    try:
        os.startfile(pasta)
    except (AttributeError, OSError) as e:
        notificar("Não foi possível abrir", str(e), "erro")


class CartaoProcuracao(tk.Frame):
    def __init__(self, pai, controle, notificar, descricao="", monitorar=True,
                 ao_mudar_monitorar=None, ao_mudar_estado=None):
        super().__init__(pai, bg=T("PANEL"))
        self.tipo = "Procurações"
        self.controle = controle
        self.notificar = notificar
        self.monitorar_var = tk.BooleanVar(value=monitorar)
        self._ao_mudar_monitorar = ao_mudar_monitorar or (lambda t, v: None)
        self._ao_mudar_estado = ao_mudar_estado or (lambda t: None)
        self.pasta_var = tk.StringVar(value=controle.pasta)
        self.pend_var = tk.StringVar(value="—")
        self._contagem = None
        self._build(descricao)
        self.atualizar()

    def _build(self, descricao):
        root = tk.Frame(self, bg=T("PANEL"), padx=20, pady=14)
        root.pack(fill="both", expand=True)
        cabecalho_cartao(self, root, self.tipo, descricao, self.monitorar_var,
                         lambda: self._ao_mudar_monitorar(self.tipo, self.monitorar_var.get()))
        corpo = tk.Frame(root, bg=T("PANEL"))
        corpo.pack(fill="both", expand=True)

        esq = tk.Frame(corpo, bg=T("PANEL"))
        esq.pack(fill="x")
        _rotulo(esq, "Pasta das procurações")
        lp = tk.Frame(esq, bg=T("PANEL"))
        lp.pack(fill="x", pady=(4, 4))
        CampoTexto(lp, self.pasta_var, exemplo="Escolha a pasta onde as procurações são salvas",
                   font=FONT).pack(side="left", fill="x", expand=True, ipady=8, padx=(0, 8))
        Botao(lp, "Procurar", self._escolher_pasta, dica="Escolher pasta  (Ctrl+O)").pack(side="right")

        lf = tk.Frame(esq, bg=T("PANEL"))
        lf.pack(fill="x", pady=(4, 8))
        tk.Label(lf, text="Aguardando nome:", font=FONT_XS, bg=T("PANEL"),
                 fg=T("MUTED")).pack(side="left")
        tk.Label(lf, textvariable=self.pend_var, font=F_MONO_XS, bg=T("PANEL"),
                 fg=T("OK")).pack(side="left", padx=5)
        Botao(lf, "Abrir pasta", lambda: _abrir(self.controle.pasta, self.notificar),
              variante="fantasma", tamanho="sm").pack(side="right")
        Botao(lf, "Testar leitura", self.testar_leitura, variante="fantasma", tamanho="sm",
              dica="Confere se o computador consegue ler o texto dos documentos (OCR)"
              ).pack(side="right", padx=(0, 4))
        Botao(lf, "Nomear arquivos da pasta", self.processar_pendentes, variante="secundario",
              tamanho="sm", dica="Lê e nomeia agora os arquivos que já estão na pasta"
              ).pack(side="right", padx=(0, 6))
        self._leitura = tk.Label(esq, text="", font=FONT_XS, bg=T("PANEL"), fg=T("WARN"),
                                 anchor="w")
        self._leitura.pack(fill="x")
        self._atividade = BarraAtividade(esq)
        self._atividade.pack(fill="x", pady=(4, 0))

        regras = tk.Frame(corpo, bg=T("CARD2"), highlightbackground=T("BORDER"),
                          highlightthickness=1, padx=12, pady=6)
        regras.pack(fill="x", pady=(10, 0))
        regras.columnconfigure(1, weight=1)
        tk.Label(regras, text="Como os arquivos são nomeados", font=FONT_XS, bg=T("CARD2"),
                 fg=T("MUTED"), anchor="w").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 4))
        for i, (titulo, modelo) in enumerate((
                ("Pública", NOME_PUBLICA.format(outorgante="Nome do Outorgante")),
                ("Particular de veículo", NOME_VEICULO.format(placa="ABC1D23")),
                ("Particular (outros)", NOME_PARTICULAR.format(outorgante="Nome do Outorgante")),
                ("Não identificada", "Procuração - revisar <data>  (destacada na atividade)")), 1):
            tk.Label(regras, text=titulo, font=FONT_XS, bg=T("CARD2"),
                     fg=T("WARN") if i == 4 else T("MUTED"), anchor="w"
                     ).grid(row=i, column=0, sticky="w", padx=(0, 12), pady=1)
            tk.Label(regras, text=modelo, font=F_MONO_XS, bg=T("CARD2"), fg=T("SUBTEXT"),
                     anchor="w").grid(row=i, column=1, sticky="w", pady=1)

    # Estado

    def estado(self):
        if self.controle.monitorando:
            return "ativo"
        if not self.controle.pasta_valida():
            return "configurar"
        return "pausado" if not self.monitorar_var.get() else "parado"

    def subtitulo(self):
        if not self.controle.pasta_valida():
            return "Escolha a pasta"
        if self.controle.ocupado:
            return f"Lendo {self.controle.ocupado} documento(s)"
        return "Nome pela leitura"

    def pasta_valida(self):
        return self.controle.pasta_valida()

    def ao_exibir(self):
        self.atualizar()

    def atualizar(self):
        pasta = self.controle.pasta_valida()
        if pasta:
            n = len(pendentes_na_pasta(pasta))
            anim.contar(self, self.pend_var, self._contagem, n,
                        lambda k: f"{k} arquivo{'s' if k != 1 else ''}", 500)
            self._contagem = n
        else:
            self._contagem = None
            self.pend_var.set("—")
        ocupado = self.controle.ocupado
        if ocupado:
            self._atividade.iniciar()
            anim.trocar_texto(self._leitura, f"Lendo documento…  ({ocupado} na fila)", T("WARN"), 200)
        else:
            self._atividade.parar()
            if self._leitura.cget("text"):
                anim.trocar_texto(self._leitura, "", T("WARN"), 200)
        atualizar_status_cartao(self, self.estado())
        self._ao_mudar_estado(self.tipo)

    def iniciar(self, silencioso=False):
        if self.controle.monitorando:
            return True
        if not self.controle.pasta_valida():
            if not silencioso:
                self.notificar("Pasta não configurada", "Escolha a pasta das procurações.", "aviso")
            return False
        try:
            self.controle.iniciar()
        except Exception as e:
            self.notificar("Não foi possível monitorar procurações", str(e), "erro")
            return False
        self.atualizar()
        return True

    def parar(self):
        self.controle.parar()
        self.atualizar()

    @property
    def monitorando(self):
        return self.controle.monitorando

    def _escolher_pasta(self):
        p = filedialog.askdirectory(title="Pasta das procurações",
                                    initialdir=self.pasta_var.get() or None,
                                    parent=self.winfo_toplevel())
        if not p:
            return
        p = os.path.normpath(p)
        self.pasta_var.set(p)
        estava = self.controle.monitorando
        self.controle.definir_pasta(p)
        if estava:
            self.iniciar(silencioso=True)
        self.atualizar()

    def testar_leitura(self):
        """Roda o teste de OCR em segundo plano e mostra o resultado."""
        import threading
        from ..ocr import testar_leitura
        self._atividade.iniciar()
        anim.trocar_texto(self._leitura, "Testando a leitura de texto…", T("WARN"), 200)

        def _rodar():
            ok, origem, msg = testar_leitura()

            def _ui():
                self._atividade.parar()
                anim.trocar_texto(self._leitura, msg, T("OK") if ok else T("ERR"), 200)
                if ok:
                    self.notificar("Leitura de texto funcionando", msg, "ok")
                else:
                    self.notificar("A leitura de texto não funcionou", msg, "erro", duracao_ms=10000)
            try:
                self.after(0, _ui)
            except (RuntimeError, tk.TclError):
                pass
        threading.Thread(target=_rodar, daemon=True).start()

    def processar_pendentes(self):
        p = self.pasta_var.get().strip()
        if not p or not os.path.isdir(p):
            self.notificar("Pasta não configurada", "Escolha a pasta das procurações.", "aviso")
            return
        if os.path.normcase(p) != os.path.normcase(self.controle.pasta or ""):
            self.controle.definir_pasta(os.path.normpath(p))
        n = self.controle.processar_pendentes()
        if n:
            self.notificar("Lendo procurações", f"{n} arquivo(s) na fila.", "info")
        else:
            self.notificar("Nada a nomear", "Todos os arquivos da pasta já têm nome de procuração.",
                           "info")
        self.atualizar()


class CartaoOutros(tk.Frame):
    """Documentos avulsos: so digitalizacao, com nome por data/hora ou digitado."""

    def __init__(self, pai, tipos, notificar, descricao="", ao_mudar_estado=None):
        super().__init__(pai, bg=T("PANEL"))
        self.tipo = "Outros documentos"
        self.tipos = tipos
        self.notificar = notificar
        self.monitorando = False
        self._ao_mudar_estado = ao_mudar_estado or (lambda t: None)
        self.pasta_var = tk.StringVar(value=tipos.pasta_outros())
        root = tk.Frame(self, bg=T("PANEL"), padx=20, pady=14)
        root.pack(fill="both", expand=True)
        cabecalho_cartao(self, root, self.tipo, descricao)
        _rotulo(root, "Pasta de destino")
        lp = tk.Frame(root, bg=T("PANEL"))
        lp.pack(fill="x", pady=(4, 8))
        CampoTexto(lp, self.pasta_var, exemplo="Escolha onde salvar os documentos digitalizados",
                   font=FONT).pack(side="left", fill="x", expand=True, ipady=8, padx=(0, 8))
        Botao(lp, "Procurar", self._escolher_pasta).pack(side="right")
        Botao(lp, "Abrir", lambda: _abrir(self.pasta_var.get().strip(), self.notificar),
              variante="secundario").pack(side="right", padx=(0, 6))
        tk.Label(root, text="Os documentos digitalizados aqui recebem a data e a hora no nome "
                            "(scan_AAAAMMDD_HHMMSS). Para digitar o nome a cada documento, "
                            "ative “Perguntar o nome” no perfil de digitalização.",
                 font=FONT_XS, bg=T("PANEL"), fg=T("MUTED"), anchor="w", justify="left",
                 wraplength=420)
        info = root.winfo_children()[-1]
        info.pack(fill="x", pady=(4, 0))
        info.bind("<Configure>", lambda e: info.configure(wraplength=max(200, e.width - 8)))
        self.atualizar()

    def estado(self):
        return "manual" if self.pasta_valida() else "configurar"

    def subtitulo(self):
        return "Nome manual" if self.pasta_valida() else "Escolha a pasta"

    def pasta_valida(self):
        p = self.pasta_var.get().strip()
        return p if p and os.path.isdir(p) else None

    def ao_exibir(self):
        self.atualizar()

    def atualizar(self):
        atualizar_status_cartao(self, self.estado())
        self._ao_mudar_estado(self.tipo)

    def _escolher_pasta(self):
        p = filedialog.askdirectory(title="Pasta de outros documentos",
                                    initialdir=self.pasta_var.get() or None,
                                    parent=self.winfo_toplevel())
        if p:
            self.pasta_var.set(os.path.normpath(p))
            self.tipos.definir_pasta_outros(os.path.normpath(p))
            self.atualizar()
