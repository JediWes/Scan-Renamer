"""Cartao de cada tipo de declaracao (Nascimento, Obito, Natimorto)."""
import os
import re
import threading
import tkinter as tk
from tkinter import filedialog

from ..tema import T, FONT, FONT_XS, F_MONO_B, F_PEQ_B, F_SECAO
from . import anim
from .widgets import Botao, CampoTexto, Odometro
from .cartao import atualizar_status_cartao, cabecalho_cartao

try:
    from watchdog.observers.winapi import WindowsApiObserver as Observer
except (ImportError, AttributeError, OSError):
    from watchdog.observers import Observer

from ..arquivos import detectar_proximo_numero, contar_arquivos_pasta
from ..config import carregar_config, salvar_config
from ..constantes import EXTENSOES_PADRAO
from ..renomeador import RenomeadorHandler
from .lote import JanelaLote
from .visualizador import JanelaVisualizacao


class AbaDeclaracao(tk.Frame):
    PH = 120

    def __init__(self, parent, tipo, app_log, get_prefs, notificar=None,
                 monitorar=True, ao_mudar_monitorar=None, ao_mudar_estado=None, descricao=""):
        super().__init__(parent, bg=T("PANEL"))
        self.tipo = tipo; self.app_log = app_log; self.get_prefs = get_prefs
        self.notificar = notificar or (lambda *a, **k: None)
        self.descricao = descricao
        self.monitorar_var = tk.BooleanVar(value=monitorar)
        self._ao_mudar_monitorar = ao_mudar_monitorar or (lambda tipo, valor: None)
        self._ao_mudar_estado = ao_mudar_estado or (lambda tipo: None)
        self.observer = None; self.handler = None; self.monitorando = False
        self.proximo_numero = 0; self.total_renomeados = 0
        # Protege a numeracao entre monitoramento, lote e scanner
        self.lock_numero = threading.RLock()
        self._flash_job = None; self._preview_ref = None; self._ultimo_caminho = None
        cfg = carregar_config().get(tipo, {})
        _p = cfg.get("pasta", ""); _n = cfg.get("numero", "image000001")
        if _p and not os.path.isdir(_p): _p = ""
        self.pasta_var = tk.StringVar(value=_p)
        self.num_var   = tk.StringVar(value=_n)
        self.count_var = tk.StringVar(value="—")
        self.proximo_numero = self._numero_digitado() or 0
        self._build()
        # Qualquer mudanca no numero (Detectar, edicao manual, descarte) vale na hora,
        # inclusive para o monitoramento em andamento
        self._persistido = self.num_var.get()
        self.num_var.trace_add("write", self._numero_editado)
        if _p and os.path.isdir(_p): self._atualizar_contador_pasta()

    def _build(self):
        root = tk.Frame(self, bg=T("PANEL"), padx=20, pady=14)
        root.pack(fill="both", expand=True)
        cabecalho_cartao(self, root, self.tipo, self.descricao, self.monitorar_var,
                         lambda: self._ao_mudar_monitorar(self.tipo, self.monitorar_var.get()))

        corpo = tk.Frame(root, bg=T("PANEL"))
        corpo.pack(fill="both", expand=True)
        left = tk.Frame(corpo, bg=T("PANEL"))
        left.pack(side="left", fill="both", expand=True, padx=(0, 16))

        self._lbl(left, "Pasta monitorada")
        rp = tk.Frame(left, bg=T("PANEL"))
        rp.pack(fill="x", pady=(4, 4))
        CampoTexto(rp, self.pasta_var, exemplo="Escolha a pasta onde o scanner salva os arquivos",
                   font=FONT).pack(side="left", fill="x", expand=True, ipady=8, padx=(0, 8))
        Botao(rp, "Procurar", self._escolher_pasta, dica="Escolher pasta  (Ctrl+O)").pack(side="right")
        Botao(rp, "Abrir", self._abrir_pasta, variante="secundario",
              dica="Abrir a pasta no Explorer").pack(side="right", padx=(0, 6))

        cr = tk.Frame(left, bg=T("PANEL"))
        cr.pack(fill="x", pady=(4, 10))
        tk.Label(cr, text="Arquivos já numerados:", font=FONT_XS,
                 bg=T("PANEL"), fg=T("MUTED")).pack(side="left")
        tk.Label(cr, textvariable=self.count_var, font=F_MONO_B,
                 bg=T("PANEL"), fg=T("OK")).pack(side="left", padx=5)
        Botao(cr, "Atualizar", self._atualizar_contador_pasta, variante="fantasma", tamanho="sm",
              dica="Contar novamente os arquivos imageNNNNNN da pasta").pack(side="left")
        Botao(cr, "Renomear em lote", self._abrir_lote, variante="secundario", tamanho="sm",
              dica="Renomeia de uma vez os arquivos da pasta que ainda não seguem o padrão"
              ).pack(side="right")

        self._lbl(left, "Próximo número")
        rn = tk.Frame(left, bg=T("PANEL"))
        rn.pack(fill="x", pady=(4, 8))
        self._num_entry = Odometro(rn, self.num_var,
                                   validar=lambda v: re.fullmatch(r"image\d{6}", v) is not None,
                                   dica="Clique para editar. Enter confirma, Esc cancela.")
        self._num_entry.pack(side="left", padx=(0, 10))
        Botao(rn, "Detectar", self._verificar_numeracao, variante="secundario",
              dica="Procura o maior imageNNNNNN da pasta e sugere o seguinte  (F2)").pack(side="left")
        self.lbl_counter = tk.Label(rn, text="", font=FONT_XS, bg=T("PANEL"), fg=T("MUTED"))
        self.lbl_counter.pack(side="left", padx=12)

        # Faixa com o ultimo arquivo nomeado; clique abre a visualizacao
        self.lbl_notif = tk.Label(left, text="", font=F_PEQ_B,
                                  bg=T("NOTIF_BG"), fg=T("NOTIF_FG"),
                                  anchor="center", pady=4, cursor="hand2")
        self.lbl_notif.bind("<Button-1>", self._abrir_visualizacao)


    def ao_exibir(self):
        """Chamado quando o cartao fica visivel."""
        if self.pasta_valida():
            self._atualizar_contador_pasta()

    def estado(self):
        """'ativo', 'pausado' (tipo desligado), 'configurar' (sem pasta) ou 'parado'."""
        if self.monitorando:
            return "ativo"
        if not self.pasta_valida():
            return "configurar"
        return "pausado" if not self.monitorar_var.get() else "parado"

    def subtitulo(self):
        if not self.pasta_valida():
            return "Escolha a pasta"
        return f"Próx. image{self._numero_atual():06d}"

    def _visual_monitorando(self, ativo):
        atualizar_status_cartao(self, self.estado())
        if not ativo and self.total_renomeados:
            anim.trocar_texto(self.lbl_counter,
                              f"{self.total_renomeados} renomeado(s) na última sessão", T("MUTED"))
        self._ao_mudar_estado(self.tipo)

    def _lbl(self, p, t):
        tk.Label(p, text=t, font=F_SECAO,
                 bg=T("PANEL"), fg=T("MUTED"), anchor="w").pack(fill="x", pady=(0, 2))

    def flash_notificacao(self, nome, caminho):
        self._ultimo_caminho = caminho
        def _show():
            self.lbl_notif.configure(text=f"{nome}   ·   clique para ver")
            self.lbl_notif.pack(fill="x", pady=(4, 0))
            anim.realcar(self.lbl_notif, "bg", T("ACCENT"), T("NOTIF_BG"), 700)
            if self._flash_job: self.after_cancel(self._flash_job)
            self._flash_job = self.after(8000, _hide)
        def _hide():
            self.lbl_notif.pack_forget(); self._flash_job = None
        self.after(0, _show)

    def _abrir_pasta(self):
        p = self.pasta_var.get().strip()
        if p and os.path.isdir(p):
            os.startfile(p)
        else:
            self.notificar("Pasta não configurada", f"Escolha a pasta de {self.tipo} primeiro.", "aviso")

    def _abrir_visualizacao(self, event=None):
        if self._ultimo_caminho and os.path.exists(self._ultimo_caminho):
            JanelaVisualizacao(self, self._ultimo_caminho)

    def _abrir_visualizacao_btn(self):
        if self._ultimo_caminho and os.path.exists(self._ultimo_caminho):
            JanelaVisualizacao(self, self._ultimo_caminho)
        else:
            self.notificar("Nenhum arquivo ainda", "O último arquivo renomeado aparece aqui.", "info")

    def _abrir_lote(self):
        p = self.pasta_var.get().strip()
        if not p or not os.path.isdir(p):
            self.notificar("Pasta não configurada", "Escolha a pasta antes de renomear em lote.", "aviso")
            return
        prefs = self.get_prefs()
        JanelaLote(self, self.tipo, p,
                   prefs.get("extensoes", EXTENSOES_PADRAO),
                   self._numero_atual(),
                   self._lote_concluido)

    def _lote_concluido(self, novo_proximo):
        self.proximo_numero = novo_proximo
        self.num_var.set(f"image{novo_proximo:06d}")
        self._atualizar_contador_pasta()
        self._persistir()

    def _atualizar_contador_pasta(self):
        p = self.pasta_var.get().strip()
        if p and os.path.isdir(p):
            exts = set(self.get_prefs().get("extensoes", EXTENSOES_PADRAO))
            n = contar_arquivos_pasta(p, exts)
            anterior = getattr(self, "_contagem", None)
            self._contagem = n
            anim.contar(self, self.count_var, anterior, n,
                        lambda k: f"{k} arquivo{'s' if k != 1 else ''}", 700)
        else:
            self._contagem = None
            self.count_var.set("—")

    def _escolher_pasta(self):
        p = filedialog.askdirectory(title=f"Pasta de {self.tipo}",
                                    initialdir=self.pasta_var.get() or None,
                                    parent=self.winfo_toplevel())
        if not p: return
        self.pasta_var.set(os.path.normpath(p))
        self._verificar_numeracao(silencioso=True)
        self._atualizar_contador_pasta()
        self._persistir()
        if self.monitorando:
            # A pasta mudou: o monitoramento passa a vigiar a pasta nova
            self._parar()
            self._iniciar(silencioso=True)
        self._visual_monitorando(self.monitorando)

    def _verificar_numeracao(self, silencioso=False):
        p = self.pasta_var.get().strip()
        if not p or not os.path.isdir(p):
            if not silencioso: self.notificar("Pasta não configurada", "Escolha a pasta antes de detectar a numeração.", "aviso")
            return
        prox = detectar_proximo_numero(p)
        if prox is None:
            if not silencioso:
                self.notificar("Nenhum arquivo numerado na pasta",
                               "A numeração foi mantida. Para mudar, clique no número e digite.", "info")
            return
        anterior = self._numero_atual()
        self.num_var.set(f"image{prox:06d}")
        if not silencioso:
            if prox == anterior:
                msg = f"O próximo já era image{prox:06d} (último na pasta: image{prox-1:06d})."
            else:
                msg = f"Último na pasta: image{prox-1:06d}   ·   Próximo: image{prox:06d}"
            self.notificar("Numeração detectada", msg, "ok")

    def _numero_editado(self, *_):
        n = self._numero_digitado()
        if n is None:
            return
        with self.lock_numero:
            if self.monitorando and n != self.proximo_numero:
                self.proximo_numero = n
        if self.num_var.get() != self._persistido:
            self._persistido = self.num_var.get()
            self._persistir()
        self._ao_mudar_estado(self.tipo)

    def definir_numero(self, n):
        """Define o proximo numero (usado ao descartar um arquivo)."""
        self.num_var.set(f"image{n:06d}")

    def _toggle(self):
        if self.monitorando: self._parar()
        else:                self._iniciar()

    def _iniciar(self, silencioso=False):
        """Inicia o monitoramento. Retorna True se iniciou."""
        if self.monitorando:
            return True
        p = self.pasta_var.get().strip()
        if not p or not os.path.isdir(p):
            if not silencioso:
                self.notificar("Pasta não configurada", f"Escolha a pasta de {self.tipo} antes de iniciar.", "erro")
            return False
        m = re.fullmatch(r"image(\d{6})", self.num_var.get().strip().lower())
        if not m:
            self.notificar("Numeração inválida", "Use image seguido de 6 dígitos, por exemplo image397568.", "erro")
            self._num_entry.realcar(anim.misturar(T("ERR"), T("ENTRY_BG"), 0.55))
            return False
        self._persistir()
        prefs = self.get_prefs()
        self.proximo_numero = int(m.group(1)); self.total_renomeados = 0
        handler = self.handler = RenomeadorHandler(self,
            extensoes=prefs.get("extensoes", EXTENSOES_PADRAO),
            delay=prefs.get("delay", 0.3))
        self.observer = Observer()
        self.observer.schedule(handler, p, recursive=False)
        self.observer.start()
        self.monitorando = True
        self._visual_monitorando(True)
        return True

    def _parar(self):
        if self.observer:
            self.observer.stop(); self.observer.join(); self.observer = None
        self.handler = None
        self.monitorando = False
        self._visual_monitorando(False)
        self._atualizar_contador_pasta(); self._persistir()

    def _numero_digitado(self):
        m = re.fullmatch(r"image(\d{6})", self.num_var.get().strip().lower())
        return int(m.group(1)) if m else None

    def _numero_atual(self):
        """Proximo numero: o do monitoramento se ativo, senao o digitado no campo."""
        if self.monitorando:
            return self.proximo_numero
        n = self._numero_digitado()
        return n if n is not None else self.proximo_numero

    def _persistir(self):
        salvar_config(self.tipo, self.pasta_var.get().strip(), f"image{self._numero_atual():06d}")

    # Integracao com o scanner e com o desfazer

    def pasta_valida(self):
        p = self.pasta_var.get().strip()
        return p if p and os.path.isdir(p) else None

    def previsao_proximo(self, ext=".pdf"):
        """Nome que o proximo scan recebera, sem reservar."""
        p = self.pasta_valida()
        n = self._numero_atual()
        if p:
            while os.path.exists(os.path.join(p, f"image{n:06d}{ext}")):
                n += 1
        return f"image{n:06d}{ext}"

    def reservar_numero(self, ext):
        """Reserva o proximo imageNNNNNN livre. Retorna (caminho, numero)."""
        p = self.pasta_valida()
        if not p:
            raise ValueError(f"A pasta de {self.tipo} não está configurada.")
        with self.lock_numero:
            n = self._numero_atual()
            while os.path.exists(os.path.join(p, f"image{n:06d}{ext}")):
                n += 1
            self.proximo_numero = n + 1
            self.num_var.set(f"image{n + 1:06d}")
            self._persistir()
        return os.path.join(p, f"image{n:06d}{ext}"), n

    def devolver_numero(self, n):
        """Desfaz uma reserva ou renomeacao se ela ainda for a ultima numeracao usada."""
        with self.lock_numero:
            if self._numero_atual() == n + 1:
                self.proximo_numero = n
                self.num_var.set(f"image{n:06d}")
                self._persistir()
                self.atualizar_contador()

    def registrar_scan(self, caminho):
        self._atualizar_contador_pasta()
        self.flash_notificacao(os.path.basename(caminho), caminho)

    def log(self, msg, tag="info"): self.app_log(msg, tag)

    def atualizar_contador(self):
        def _u():
            if self.monitorando:
                self.lbl_counter.configure(
                    text=f"{self.total_renomeados} renomeado(s) nesta sessão")
            self.num_var.set(f"image{self._numero_atual():06d}")
            self._atualizar_contador_pasta()
            self._ao_mudar_estado(self.tipo)
        self.after(0, _u)

    def parar_se_ativo(self):
        if self.monitorando: self._parar()
