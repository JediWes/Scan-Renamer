"""
Janela principal: uma tela so, organizada por tipo de documento.

  topo      logo, botao geral de monitoramento, tema, configuracoes, atalhos
  esquerda  tipos de documento com o status de cada um
  centro    cartao do tipo selecionado + painel Digitalizar (perfil do tipo)
  baixo     atividade de todos os tipos (historico, revisao, correcao, desfazer)
"""
import os
import re
import time
import tkinter as tk
from tkinter import messagebox

from .. import historico, tema, tipos as tp
from ..config import BASE_DIR, carregar_preferencias, salvar_preferencias
from ..constantes import VERSAO, EXTENSOES_PADRAO
from ..procuracao import ControleProcuracoes
from ..renomeador import ignorar_temporariamente
from ..scanner import aquecer_powershell, encerrar_powershell
from ..tema import (T, FONT_XS, F_SUBTITULO, aplicar_estilo_ttk, carregar_logo,
                    configurar_fontes, registrar_fontes_embutidas)
from . import anim
from .aba_declaracao import AbaDeclaracao
from .aba_procuracao import CartaoOutros, CartaoProcuracao
from .atividade import ListaAtividade
from .barra_tipos import BarraTipos
from .configuracoes import TelaConfiguracoes
from .digitalizar import PainelDigitalizar
from .splash import SplashScreen
from .widgets import Botao, Notificador

ALTURA_SUPERIOR = 372


class App(tk.Tk):
    def __init__(self):
        registrar_fontes_embutidas()   # antes de criar a janela Tk
        super().__init__()
        configurar_fontes(self)
        self.tipos = tp.Tipos()
        # Procuracoes: fila de leitura e monitoramento vivem fora da interface,
        # para continuar durante a troca de tema
        self._ctrl_proc = ControleProcuracoes(
            ao_resultado=lambda r: self.after(0, lambda: self._ao_resultado_proc(r)))
        historico.ouvintes.append(lambda ln: self.after(0, lambda: self._ao_registro(ln)))
        prefs = carregar_preferencias()
        tema.definir_tema(prefs.get("tema", "escuro"))
        self._prefs = {
            "delay":        prefs.get("delay", 0.3),
            "extensoes":    prefs.get("extensoes", EXTENSOES_PADRAO),
            "tema":         tema.tema_atual(),
            "auto_iniciar": prefs.get("auto_iniciar", False),
            "geometria":    prefs.get("geometria", ""),
            "tipo_selecionado": prefs.get("tipo_selecionado", tp.IDS[0]),
        }
        self._geral_ligado = False
        self.withdraw()
        for cls in ("Button", "Checkbutton", "Menubutton"):
            self.option_add(f"*{cls}.highlightThickness", 0)
            self.option_add(f"*{cls}.borderWidth", 0)
        self.title("Renomeador de Declarações — Cartório Santa Cruz 2° Subdistrito")
        # Tamanho padrao: 1200x800, limitado a tela (monitores de 1366x768, por exemplo)
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        padrao = f"{min(1200, sw - 40)}x{min(800, sh - 80)}"
        try:
            self.geometry(self._prefs["geometria"] or padrao)
        except tk.TclError:
            self.geometry(padrao)
        self.minsize(min(1000, sw - 40), min(700, sh - 80))
        self.configure(bg=T("BG"))
        self.protocol("WM_DELETE_WINDOW", self._fechar)
        self._build_ui()
        self._bind_shortcuts()
        aquecer_powershell()
        self.selecionar_tipo(self._prefs["tipo_selecionado"]
                             if self._prefs["tipo_selecionado"] in tp.IDS else tp.IDS[0], animar=False)
        splash = SplashScreen(self)
        splash.bind("<<SplashDone>>", lambda e: self._abrir(splash))

    # Construcao

    def _build_ui(self):
        aplicar_estilo_ttk(self)
        self.notificar = Notificador(self).mostrar

        # Cabecalho
        hdr = tk.Frame(self, bg=T("SIDEBAR"))
        hdr.pack(fill="x")
        hi = tk.Frame(hdr, bg=T("SIDEBAR"), padx=22, pady=10)
        hi.pack(fill="x")
        try:
            self._logo_hdr = carregar_logo(48)
            tk.Label(hi, image=self._logo_hdr, bg=T("SIDEBAR")).pack(side="left")
        except Exception:
            tk.Label(hi, text="Cartório Santa Cruz", font=F_SUBTITULO,
                     bg=T("SIDEBAR"), fg=T("TEXT")).pack(side="left")
        tit = tk.Frame(hi, bg=T("SIDEBAR"))
        tit.pack(side="left", padx=(16, 0))
        tk.Label(tit, text="Renomeador de Declarações", font=F_SUBTITULO,
                 bg=T("SIDEBAR"), fg=T("TEXT"), anchor="w").pack(anchor="w")
        tk.Label(tit, text=f"Versão {VERSAO}", font=FONT_XS,
                 bg=T("SIDEBAR"), fg=T("MUTED"), anchor="w").pack(anchor="w")

        bf = tk.Frame(hi, bg=T("SIDEBAR"))
        bf.pack(side="right")
        tema_ico = "Modo claro" if tema.tema_atual() == "escuro" else "Modo escuro"
        for txt, cmd, dica in [(tema_ico, self._toggle_tema, "Alternar tema"),
                               ("Configurações", self._abrir_configs,
                                "Extensões, tempo de espera e início automático  (Ctrl+,)"),
                               ("Atalhos", self._mostrar_atalhos, "Atalhos de teclado  (F1)")]:
            Botao(bf, txt, cmd, variante="fantasma", dica=dica).pack(side="left", padx=(0, 2))

        geral = tk.Frame(hi, bg=T("SIDEBAR"))
        geral.pack(side="right", padx=(0, 20))
        self._btn_geral_var = tk.StringVar(value="Monitorar tudo  F5")
        self._btn_geral = Botao(geral, comando=self.alternar_geral, textvariable=self._btn_geral_var,
                                tamanho="lg", largura=230,
                                dica="Liga ou desliga o monitoramento de todos os tipos marcados")
        self._btn_geral.pack(side="right")
        tk.Frame(self, bg=T("BORDER"), height=1).pack(fill="x")

        # Rodape
        tk.Frame(self, bg=T("BORDER"), height=1).pack(fill="x", side="bottom")
        ft = tk.Frame(self, bg=T("SIDEBAR"), pady=5)
        ft.pack(fill="x", side="bottom")
        tk.Label(ft, text="Cartório Santa Cruz · 2º Subdistrito    Wesley Lucas Assunção",
                 font=FONT_XS, bg=T("SIDEBAR"), fg=T("MUTED")).pack()

        corpo = tk.Frame(self, bg=T("BG"))
        corpo.pack(fill="both", expand=True)
        self._barra = BarraTipos(corpo, tp.DEFINICOES, self._ao_selecionar_tipo)
        self._barra.pack(side="left", fill="y")
        tk.Frame(corpo, bg=T("BORDER"), width=1).pack(side="left", fill="y")

        direita = tk.Frame(corpo, bg=T("BG"), padx=16, pady=14)
        direita.pack(side="left", fill="both", expand=True)
        superior = tk.Frame(direita, bg=T("BG"), height=ALTURA_SUPERIOR)
        superior.pack(fill="x")
        superior.pack_propagate(False)

        # Cartoes por tipo (um visivel por vez)
        self._area_cartoes = tk.Frame(superior, bg=T("BG"))
        self._area_cartoes.pack(side="left", fill="both", expand=True, padx=(0, 14))
        self.cartoes = {}
        self.abas = {}     # declaracoes (numeracao), usadas pelo desfazer e pelo scanner
        for d in tp.DEFINICOES:
            tid = d["id"]
            moldura = tk.Frame(self._area_cartoes, bg=T("PANEL"), highlightbackground=T("BORDER"),
                               highlightthickness=1)
            if d["regra"] == tp.SEQUENCIA:
                c = AbaDeclaracao(moldura, tid, self._log_global, self.get_prefs,
                                  notificar=self._notificar, monitorar=self.tipos.monitorar(tid),
                                  ao_mudar_monitorar=self._ao_mudar_monitorar,
                                  ao_mudar_estado=self._atualizar_tipo, descricao=d["descricao"])
                self.abas[tid] = c
            elif d["regra"] == tp.CONTEUDO:
                c = CartaoProcuracao(moldura, self._ctrl_proc, self._notificar, d["descricao"],
                                     monitorar=self.tipos.monitorar(tid),
                                     ao_mudar_monitorar=self._ao_mudar_monitorar,
                                     ao_mudar_estado=self._atualizar_tipo)
            else:
                c = CartaoOutros(moldura, self.tipos, self._notificar, d["descricao"],
                                 ao_mudar_estado=self._atualizar_tipo)
            c.pack(fill="both", expand=True)
            c._moldura = moldura
            self.cartoes[tid] = c

        self._painel = PainelDigitalizar(superior, self.tipos, self.cartoes.get, self._ctrl_proc,
                                         self._notificar, self._log_global)
        self._painel.pack(side="right", fill="y")

        self._atividade = ListaAtividade(direita, tp.IDS, self._notificar, self._desfazer_ultima,
                                         descartar=self._descartar_arquivo)
        self._atividade.pack(fill="both", expand=True, pady=(14, 0))

        self._tipo_atual = None
        for tid in tp.IDS:
            self._atualizar_tipo(tid)
        self._atualizar_geral()

    def _notificar(self, *a, **k):
        self.notificar(*a, **k)

    # Tipos

    def selecionar_tipo(self, tid, animar=True):
        self._barra.selecionar(tid, animar=animar)

    def _ao_selecionar_tipo(self, tid):
        anterior, self._tipo_atual = self._tipo_atual, tid
        for t, c in self.cartoes.items():
            if t != tid:
                c._moldura.place_forget()
        moldura = self.cartoes[tid]._moldura
        if anterior is None or anterior == tid:
            moldura.place(x=0, y=0, relwidth=1, relheight=1)
        else:
            dy = 18 if tp.IDS.index(tid) > tp.IDS.index(anterior) else -18
            anim.animar(moldura, "entrada", 220,
                        lambda p: moldura.place(x=0, y=int(dy * (1 - p)), relwidth=1, relheight=1))
        moldura.lift()
        self.cartoes[tid].ao_exibir()
        self._painel.definir_tipo(tid)

    def _atualizar_tipo(self, tid):
        """Reflete o estado de um cartao na barra lateral e no cabecalho."""
        if not hasattr(self, "_barra") or tid not in getattr(self, "cartoes", {}):
            return
        c = self.cartoes[tid]
        self._barra.definir_estado(tid, c.estado(), c.subtitulo())
        self._atualizar_geral()

    def _monitoraveis(self):
        return [(tid, c) for tid, c in self.cartoes.items()
                if tp.POR_ID[tid]["regra"] != tp.MANUAL]

    # Monitoramento geral

    def _iniciar_tipo(self, tid):
        c = self.cartoes[tid]
        return c._iniciar(silencioso=True) if isinstance(c, AbaDeclaracao) else c.iniciar(silencioso=True)

    def _parar_tipo(self, tid):
        c = self.cartoes[tid]
        if not c.monitorando:
            return
        if isinstance(c, AbaDeclaracao):
            c._parar()
        else:
            c.parar()

    def alternar_geral(self):
        if self._geral_ligado or any(c.monitorando for _, c in self._monitoraveis()):
            self.parar_todos()
        else:
            self.iniciar_todos()

    def iniciar_todos(self, silencioso=False):
        iniciados, sem_pasta = [], []
        for tid, c in self._monitoraveis():
            if not self.tipos.monitorar(tid):
                continue
            (iniciados if self._iniciar_tipo(tid) else sem_pasta).append(tid)
        self._geral_ligado = bool(iniciados)
        self._atualizar_geral()
        if not iniciados:
            self.notificar("Nada para monitorar",
                           "Escolha a pasta de pelo menos um tipo de documento.", "aviso")
            return
        if not silencioso:
            self.notificar("Monitorando", ", ".join(iniciados), "ok")
        if sem_pasta:
            self.notificar("Sem pasta configurada", ", ".join(sem_pasta) + " ficou de fora.", "aviso")

    def parar_todos(self):
        for tid, _ in self._monitoraveis():
            self._parar_tipo(tid)
        self._geral_ligado = False
        self._atualizar_geral()
        self.notificar("Monitoramento encerrado", tipo="info")

    def _ao_mudar_monitorar(self, tid, valor):
        self.tipos.definir_monitorar(tid, valor)
        if self._geral_ligado:
            if valor:
                if not self._iniciar_tipo(tid):
                    self.notificar("Sem pasta configurada", f"Escolha a pasta de {tid}.", "aviso")
            else:
                self._parar_tipo(tid)
        c = self.cartoes[tid]
        if isinstance(c, AbaDeclaracao):
            c._visual_monitorando(c.monitorando)
        else:
            c.atualizar()

    def _atualizar_geral(self):
        if not hasattr(self, "_btn_geral"):
            return
        ativos = [tid for tid, c in self._monitoraveis() if c.monitorando]
        total = sum(1 for tid, _ in self._monitoraveis() if self.tipos.monitorar(tid))
        if ativos:
            self._geral_ligado = True
        if self._geral_ligado:
            if self._btn_geral_var.get() != "Parar monitoramento  F5":
                self._btn_geral_var.set("Parar monitoramento  F5")
                self._btn_geral.configure(variante="perigo")
            texto = f"Monitorando {len(ativos)} de {total} tipo(s)"
            cor = T("OK")
        else:
            if self._btn_geral_var.get() != "Monitorar tudo  F5":
                self._btn_geral_var.set("Monitorar tudo  F5")
                self._btn_geral.configure(variante="primario")
            texto, cor = "Monitoramento desligado", T("MUTED")
        self._barra.definir_resumo(texto, cor)

    # Eventos de outras partes

    def _ao_registro(self, ln):
        """Novo registro no historico (vem de qualquer thread, ja na thread da interface)."""
        try:
            self._atividade.adicionar(ln)
        except (AttributeError, tk.TclError):
            pass
        c = self.cartoes.get(ln.get("tipo"))
        if c is not None and isinstance(c, (CartaoProcuracao,)):
            c.atualizar()

    def _ao_resultado_proc(self, r):
        nome = os.path.basename(r.destino) if r.destino else os.path.basename(r.original)
        if r.erro:
            self.notificar("Não foi possível ler a procuração", r.erro, "erro", duracao_ms=8000)
        elif r.revisar:
            self.notificar("Procuração precisa de revisão", f"{nome}. {r.analise.motivo()}", "aviso",
                           duracao_ms=7000)
        else:
            self.notificar("Procuração nomeada", nome, "ok")
        try:
            self.cartoes[tp.PROCURACOES].atualizar()
        except (KeyError, tk.TclError):
            pass

    def _log_global(self, msg, tag="info"):
        """Mensagens avulsas: avisos e erros viram notificacao; o resto esta na atividade."""
        if tag == "err":
            self.after(0, lambda: self.notificar("Erro", msg, "erro", duracao_ms=7000))
        elif tag == "warn":
            self.after(0, lambda: self.notificar("Atenção", msg, "aviso"))

    # Atalhos

    def _bind_shortcuts(self):
        self.bind_all("<F5>",            lambda e: self.alternar_geral())
        self.bind_all("<F7>",            lambda e: self._digitalizar_atalho())
        self.bind_all("<F2>",            lambda e: self._no_cartao("_verificar_numeracao"))
        self.bind_all("<Control-o>",     lambda e: self._no_cartao("_escolher_pasta"))
        self.bind_all("<Control-comma>", lambda e: self._abrir_configs())
        self.bind_all("<Control-z>",     lambda e: self._desfazer_ultima())
        self.bind_all("<Control-f>",     lambda e: self._focar_busca())
        self.bind_all("<F1>",            lambda e: self._mostrar_atalhos())
        for i, tid in enumerate(tp.IDS, start=1):
            self.bind_all(f"<Control-Key-{i}>", lambda e, t=tid: self.selecionar_tipo(t))

    def _no_cartao(self, metodo):
        c = self.cartoes.get(self._tipo_atual)
        if c is not None and hasattr(c, metodo) and self.grab_current() is None:
            getattr(c, metodo)()

    def _focar_busca(self):
        for w in self._atividade.winfo_children()[0].winfo_children():
            if isinstance(w, tk.Entry):
                w.focus_set()
                return

    def _digitalizar_atalho(self):
        if self.grab_current() is None:
            self._painel.digitalizar()

    def _mostrar_atalhos(self):
        messagebox.showinfo("Atalhos de Teclado",
            "F5          Ligar / desligar o monitoramento geral\n"
            "F7          Digitalizar para o tipo selecionado\n"
            "Ctrl+1..5   Selecionar tipo de documento\n"
            "F2          Detectar numeração da pasta\n"
            "Ctrl+O      Escolher pasta do tipo selecionado\n"
            "Ctrl+F      Buscar na atividade\n"
            "Ctrl+Z      Desfazer última renomeação\n"
            "Ctrl+,      Configurações\n"
            "F1          Esta janela", parent=self)

    def trazer_para_frente(self):
        """Chamado quando outra instancia tenta abrir: mostra esta janela."""
        self.deiconify()
        if self.state() == "iconic":
            self.state("normal")
        self.lift()
        self.attributes("-topmost", True)
        self.after(300, lambda: self.attributes("-topmost", False))
        self.focus_force()

    # Descartar

    def _descartar_arquivo(self, caminho, tipo):
        """Escaneamento errado: tira o arquivo da pasta e, se era o ultimo, volta a numeracao."""
        nome = os.path.basename(caminho)
        aba = self.abas.get(tipo)
        m = re.fullmatch(r"image(\d{6})\.\w+", nome, re.IGNORECASE)
        n = int(m.group(1)) if m else None
        volta = aba is not None and n is not None and aba._numero_atual() == n + 1
        aviso = (f"A numeração volta para image{n:06d}." if volta else
                 "A numeração não muda (há arquivos depois dele)." if aba is not None and n is not None
                 else "")
        if not messagebox.askyesno(
                "Descartar arquivo",
                f"Descartar {nome}?\n\nEle vai para a subpasta “Descartados” da mesma pasta "
                f"(nada é apagado; Ctrl+Z traz de volta). {aviso}", parent=self):
            return
        try:
            historico.descartar(caminho, tipo, antes_de_renomear=lambda p: ignorar_temporariamente(p, 15))
        except OSError as e:
            self.notificar("Não foi possível descartar", str(e), "erro")
            return
        if volta:
            aba.definir_numero(n)
            aba._atualizar_contador_pasta()
            self.notificar("Arquivo descartado", f"{nome}. Próximo número: image{n:06d}.", "aviso")
        else:
            self.notificar("Arquivo descartado", nome, "aviso")
        c = self.cartoes.get(tipo)
        if isinstance(c, CartaoProcuracao):
            c.atualizar()

    # Desfazer

    def _desfazer_ultima(self, confirmar=True, parent=None):
        """Reverte a ultima renomeacao. Retorna True se desfez."""
        parent = parent or self
        entrada = historico.ultima_desfazivel()
        if not entrada:
            self.notificar("Nada para desfazer", "Não há renomeações recentes.", "info")
            return False
        if confirmar and not messagebox.askyesno(
                "Desfazer última renomeação",
                f"Voltar {entrada['para']} para {entrada['de']}?\n\n"
                f"Pasta: {entrada['pasta']}\nRenomeado em: {entrada['data_hora']}",
                parent=parent):
            return False
        ok, msg = historico.desfazer(entrada, antes_de_renomear=ignorar_temporariamente)
        if not ok:
            self.notificar("Não foi possível desfazer", msg, "erro")
            return False
        self.notificar("Renomeação desfeita", msg, "aviso")
        aba = self.abas.get(entrada["tipo"])
        if entrada.get("acao") == historico.DESCARTAR:
            # Arquivo voltou da subpasta: se a numeracao tinha voltado por causa dele, avanca de novo
            m = re.fullmatch(r"image(\d{6})\.\w+", entrada["de"], re.IGNORECASE)
            if aba and m and aba._numero_atual() == int(m.group(1)):
                aba.definir_numero(int(m.group(1)) + 1)
            if aba:
                aba._atualizar_contador_pasta()
        else:
            m = re.fullmatch(r"image(\d{6})\.\w+", entrada["para"], re.IGNORECASE)
            if aba and m and entrada.get("acao") != historico.CORRIGIR:
                aba.devolver_numero(int(m.group(1)))
                aba._atualizar_contador_pasta()
        c = self.cartoes.get(entrada["tipo"])
        if isinstance(c, CartaoProcuracao):
            c.atualizar()
        return True

    # Configuracoes e tema

    def get_prefs(self):
        return dict(self._prefs)

    def _abrir_configs(self):
        TelaConfiguracoes(self, self._prefs, self._aplicar_prefs)

    def _aplicar_prefs(self, novas):
        novas["tema"] = tema.tema_atual()
        self._prefs.update(novas)
        salvar_preferencias(self._prefs)

    def _toggle_tema(self):
        tema.definir_tema("claro" if tema.tema_atual() == "escuro" else "escuro")
        self._prefs["tema"] = tema.tema_atual()
        salvar_preferencias(self._prefs)

        def _reconstruir():
            self._aplicar_tema_live()
            anim.surgir(self, 220)
        anim.sumir(self, _reconstruir, 140)

    def _aplicar_tema_live(self):
        """Reconstroi a interface no novo tema mantendo monitoramento, numeracao e sessao de scan."""
        tipo_atual = self._tipo_atual
        geral = self._geral_ligado
        estados = {}
        for tipo, aba in self.abas.items():
            estados[tipo] = {
                "pasta": aba.pasta_var.get(), "num": aba.num_var.get(),
                "observer": aba.observer if aba.monitorando else None,
                "handler": aba.handler if aba.monitorando else None,
                "proximo": aba.proximo_numero, "total": aba.total_renomeados,
                "ultimo": aba._ultimo_caminho,
            }
            aba.monitorando = False
            aba.observer = None
        sessao = self._painel.estado()

        for w in list(self.winfo_children()):
            try:
                w.destroy()
            except Exception:
                pass
        self.configure(bg=T("BG"))
        self._build_ui()
        self._bind_shortcuts()

        for tipo, est in estados.items():
            aba = self.abas[tipo]
            aba.pasta_var.set(est["pasta"])
            aba.num_var.set(est["num"])
            aba.proximo_numero = est["proximo"]
            aba.total_renomeados = est["total"]
            aba._ultimo_caminho = est["ultimo"]
            if est["observer"]:
                aba.observer = est["observer"]
                aba.handler = est["handler"]
                aba.handler.aba = aba   # o monitor passa a atualizar o cartao novo
                aba.monitorando = True
            aba._visual_monitorando(aba.monitorando)
            if est["pasta"] and os.path.isdir(est["pasta"]):
                aba._atualizar_contador_pasta()
        self._geral_ligado = geral
        self._painel.restaurar(sessao)
        self.update_idletasks()
        self.selecionar_tipo(tipo_atual or tp.IDS[0], animar=False)
        for tid in tp.IDS:
            self._atualizar_tipo(tid)

    # Abertura e fechamento

    def _abrir(self, splash):
        def _mostrar():
            splash.fechar()
            self.deiconify()
            self.lift()
            anim.surgir(self, 260)
            self.after(50, self._barra.realinhar)
        anim.sumir(splash, _mostrar, 180)
        if self._prefs.get("auto_iniciar", False):
            self.after(600, lambda: self.iniciar_todos(silencioso=False))

    def report_callback_exception(self, exc, val, tb):
        """Erros em callbacks do Tk ficam visiveis e registrados em erros.log."""
        import traceback
        # Particularidade do Tkinter: callback agendado em widget ja destruido
        # falha ao ser limpo. Nao afeta o app; ignorado.
        if isinstance(val, AttributeError) and "'remove'" in str(val):
            ultimo = traceback.extract_tb(tb)[-1] if tb else None
            if ultimo and ultimo.name in ("deletecommand", "callit"):
                return
        detalhe = "".join(traceback.format_exception(exc, val, tb))
        try:
            with open(os.path.join(BASE_DIR, "erros.log"), "a", encoding="utf-8") as f:
                f.write(time.strftime("[%Y-%m-%d %H:%M:%S]\n") + detalhe + "\n")
        except Exception:
            pass
        messagebox.showerror("Erro", f"Ocorreu um erro inesperado:\n\n{val}", parent=self)

    def _fechar(self):
        pend = len(self._painel._tifs_sessao)
        if pend and not messagebox.askyesno(
                "Páginas não salvas",
                f"Há {pend} página(s) digitalizada(s) sem salvar.\n\nFechar e descartar?",
                icon="warning", parent=self):
            return
        if self._ctrl_proc.ocupado and not messagebox.askyesno(
                "Procurações na fila",
                f"{self._ctrl_proc.ocupado} procuração(ões) ainda sendo lida(s).\n\n"
                "Fechar mesmo assim? Os arquivos ficam com o nome original.",
                icon="warning", parent=self):
            return
        ativos = [tid for tid, c in self._monitoraveis() if c.monitorando]
        if ativos and not messagebox.askyesno(
                "Monitoramento ativo", f"Ativo em: {', '.join(ativos)}\n\nFechar mesmo assim?",
                icon="warning", parent=self):
            return
        for tid, _ in self._monitoraveis():
            self._parar_tipo(tid)
        for aba in self.abas.values():
            aba._persistir()
        self._prefs["geometria"] = self.geometry()
        self._prefs["tipo_selecionado"] = self._tipo_atual or tp.IDS[0]
        salvar_preferencias(self._prefs)
        self._painel._limpar_sessao()
        encerrar_powershell()
        self.destroy()
