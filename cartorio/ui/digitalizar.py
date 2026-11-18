"""
Digitalizacao como acao do tipo de documento selecionado. Cada tipo tem o
seu perfil (cor, resolucao, papel, frente e verso...), ajustado numa janela
propria. Uma sessao com paginas acumuladas fica presa ao tipo em que comecou.
"""
import os
import re
import shutil
import tempfile
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog

from .. import historico, tipos as tp
from ..procuracao import caminho_livre
from ..renomeador import ignorar_temporariamente
from ..scanner import (MODOS_COR_LABEL, PAPEIS, PAPEL_PADRAO, aparar_bordas, area_limitada,
                       pagina_em_branco, scanner_listar_dispositivos, scanner_uma_pagina,
                       tifs_para_pdf)
from ..tema import T, FONT_SM, FONT_XS, F_MONO_B, F_SECAO, F_TITULO
from . import anim
from .widgets import BarraAtividade, Botao, PontoStatus

RESOLUCOES = ["100", "150", "200", "300", "400", "600"]
COR_CHAVE = {v: k for k, v in tp.ROTULO_COR.items()}


class JanelaPerfil(tk.Toplevel):
    """Ajuste do perfil de digitalizacao de um tipo."""

    def __init__(self, master, tid, perfil, ao_salvar):
        super().__init__(master)
        self.title(f"Perfil de digitalização · {tid}")
        self.configure(bg=T("BG"))
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())
        self.grab_set()
        self._tid, self._ao_salvar = tid, ao_salvar
        p = dict(perfil)
        corpo = tk.Frame(self, bg=T("BG"), padx=24, pady=18)
        corpo.pack(fill="both", expand=True)
        tk.Label(corpo, text="Perfil de digitalização", font=F_TITULO, bg=T("BG"),
                 fg=T("TEXT"), anchor="w").pack(fill="x")
        tk.Label(corpo, text=f"Usado sempre que você digitalizar para {tid}.", font=FONT_XS,
                 bg=T("BG"), fg=T("MUTED"), anchor="w").pack(fill="x", pady=(0, 12))

        grade = tk.Frame(corpo, bg=T("BG"))
        grade.pack(fill="x")
        grade.columnconfigure(1, weight=1)

        def linha(rotulo, var, valores, r):
            tk.Label(grade, text=rotulo, font=FONT_XS, bg=T("BG"), fg=T("MUTED"),
                     anchor="w").grid(row=r, column=0, sticky="w", padx=(0, 12), pady=5)
            ttk.Combobox(grade, textvariable=var, values=valores, state="readonly", width=26,
                         font=FONT_SM).grid(row=r, column=1, sticky="ew", pady=5)

        self.res = tk.StringVar(value=str(p.get("resolucao", 300)))
        self.cor = tk.StringVar(value=tp.ROTULO_COR.get(p.get("cor"), "Colorido"))
        papel = p.get("papel", PAPEL_PADRAO)
        self.papel = tk.StringVar(value=papel if papel in PAPEIS else PAPEL_PADRAO)
        linha("Resolução (DPI)", self.res, RESOLUCOES, 0)
        linha("Modo de cor", self.cor, list(tp.ROTULO_COR.values()), 1)
        linha("Tamanho do papel", self.papel, list(PAPEIS), 2)

        opcoes = tk.Frame(corpo, bg=T("BG"))
        opcoes.pack(fill="x", pady=(10, 0))
        self.duplex = tk.BooleanVar(value=bool(p.get("duplex")))
        self.branco = tk.BooleanVar(value=bool(p.get("remover_branco", True)))
        self.multipag = tk.BooleanVar(value=bool(p.get("multipag")))
        self.a4 = tk.BooleanVar(value=bool(p.get("ajustar_a4")))
        self.perg = tk.BooleanVar(value=bool(p.get("perg_nome")))
        self._check(opcoes, "Frente e verso", self.duplex, self._atualizar)
        self._chk_branco = self._check(opcoes, "   Remover versos em branco", self.branco)
        self._check(opcoes, "Várias páginas por documento", self.multipag)
        self._check(opcoes, "Ajustar ao A4 no PDF", self.a4)
        if tp.POR_ID[tid]["regra"] == tp.MANUAL:
            self._check(opcoes, "Perguntar o nome ao salvar", self.perg)
        self._atualizar()

        rod = tk.Frame(self, bg=T("BG"), padx=24, pady=14)
        rod.pack(fill="x")
        Botao(rod, "Cancelar", self.destroy, variante="secundario").pack(side="right", padx=(8, 0))
        Botao(rod, "Salvar", self._salvar, largura=96).pack(side="right")
        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<Return>", lambda e: self._salvar())
        anim.surgir(self)

    def _check(self, pai, texto, var, comando=None):
        c = tk.Checkbutton(pai, text=texto, variable=var, command=comando, font=FONT_SM,
                           bg=T("BG"), fg=T("TEXT"), selectcolor=T("ENTRY_BG"),
                           activebackground=T("BG"), activeforeground=T("TEXT"),
                           disabledforeground=T("MUTED"), highlightthickness=0, bd=0)
        c.pack(anchor="w", pady=3)
        return c

    def _atualizar(self):
        self._chk_branco.configure(state="normal" if self.duplex.get() else "disabled")

    def _salvar(self):
        perfil = {
            "resolucao": int(self.res.get()), "cor": COR_CHAVE.get(self.cor.get(), "Colorido"),
            "papel": self.papel.get(), "duplex": self.duplex.get(),
            "remover_branco": self.branco.get(), "multipag": self.multipag.get(),
            "ajustar_a4": self.a4.get(), "perg_nome": self.perg.get(),
        }
        cb = self._ao_salvar
        self.destroy()
        cb(self._tid, perfil)


class PainelDigitalizar(tk.Frame):
    LARGURA = 290

    def __init__(self, pai, tipos, obter_cartao, procuracoes, notificar, log):
        super().__init__(pai, bg=T("PANEL"), highlightbackground=T("BORDER"), highlightthickness=1,
                         width=self.LARGURA)
        self.pack_propagate(False)
        self.tipos = tipos
        self._obter_cartao = obter_cartao
        self._procuracoes = procuracoes
        self.notificar = notificar
        self.log_cb = log
        self._tid = None             # tipo selecionado
        self._tid_sessao = None      # tipo da sessao com paginas acumuladas
        self._dev_id = ""
        self._tifs_sessao = []
        self._tmp_dir = None
        self._ocupado = False
        self._build()
        self.after(300, self._detectar_dispositivos)

    # Interface

    def _build(self):
        corpo = tk.Frame(self, bg=T("PANEL"), padx=16, pady=14)
        corpo.pack(fill="both", expand=True)
        topo = tk.Frame(corpo, bg=T("PANEL"))
        topo.pack(fill="x")
        tk.Label(topo, text="Digitalizar", font=F_SECAO, bg=T("PANEL"), fg=T("MUTED")).pack(side="left")
        Botao(topo, "Detectar", self._detectar_dispositivos, variante="fantasma", tamanho="sm",
              dica="Procura de novo scanners conectados").pack(side="right")
        dev = tk.Frame(corpo, bg=T("PANEL"))
        dev.pack(fill="x", pady=(4, 10))
        self._ponto_dev = PontoStatus(dev)
        self._ponto_dev.pack(side="left", padx=(0, 6))
        self._lbl_dev = tk.Label(dev, text="Procurando scanner…", font=FONT_XS, bg=T("PANEL"),
                                 fg=T("SUBTEXT"), anchor="w")
        self._lbl_dev.pack(side="left", fill="x")

        self._btn_scan = Botao(corpo, "Digitalizar", self._iniciar_sessao, tamanho="xl",
                               largura=250, dica="Digitaliza a folha inserida no scanner  (F7)")
        self._btn_scan.configure(state="disabled")
        self._btn_scan.pack(fill="x")
        self._lbl_destino = tk.Label(corpo, text="", font=FONT_XS, bg=T("PANEL"), fg=T("MUTED"))
        self._lbl_destino.pack(pady=(4, 0))
        self._atividade = BarraAtividade(corpo)
        self._atividade.pack(fill="x", pady=(6, 8))

        perfil = tk.Frame(corpo, bg=T("CARD"), padx=10, pady=8)
        perfil.pack(fill="x")
        cab = tk.Frame(perfil, bg=T("CARD"))
        cab.pack(fill="x")
        tk.Label(cab, text="Perfil deste tipo", font=FONT_XS, bg=T("CARD"),
                 fg=T("MUTED")).pack(side="left")
        Botao(cab, "Ajustar", self._ajustar_perfil, variante="secundario", tamanho="sm",
              dica="Cor, resolução, papel, frente e verso…").pack(side="right")
        self._lbl_perfil = tk.Label(perfil, text="", font=FONT_XS, bg=T("CARD"), fg=T("SUBTEXT"),
                                    anchor="w", justify="left", wraplength=240)
        self._lbl_perfil.pack(fill="x", pady=(4, 0))

        status = tk.Frame(corpo, bg=T("CARD"), highlightbackground=T("BORDER"), highlightthickness=1)
        status.pack(fill="x", pady=(10, 6))
        self._dot = tk.Frame(status, bg=T("MUTED"), width=4)
        self._dot.pack(side="left", fill="y")
        self._lbl_status = tk.Label(status, text="Pronto", font=FONT_XS, bg=T("CARD"),
                                    fg=T("SUBTEXT"), wraplength=230, justify="left", padx=8, pady=7)
        self._lbl_status.pack(side="left")
        self._pags_var = tk.StringVar(value="")
        self._lbl_pags = tk.Label(corpo, textvariable=self._pags_var, font=F_MONO_B,
                                  bg=T("PANEL"), fg=T("OK"), anchor="w")
        self._lbl_pags.pack(fill="x")
        acoes = tk.Frame(corpo, bg=T("PANEL"))
        acoes.pack(fill="x", pady=(4, 0))
        self._btn_concluir = Botao(acoes, "Salvar PDF agora", self._finalizar_pdf, tamanho="sm",
                                   dica="Gera o PDF com as páginas acumuladas")
        self._btn_concluir.pack(side="left", fill="x", expand=True)
        self._btn_descartar = Botao(acoes, "Descartar", self._descartar_sessao,
                                    variante="secundario", tamanho="sm")
        self._btn_descartar.pack(side="left", padx=(6, 0))
        self._atualizar_botoes_sessao()

    # Tipo selecionado

    @property
    def tipo_destino(self):
        """Tipo para onde vai a proxima pagina (o da sessao em andamento, se houver)."""
        return self._tid_sessao or self._tid

    def definir_tipo(self, tid):
        self._tid = tid
        self._atualizar_destino()

    def _perfil(self):
        return self.tipos.perfil(self.tipo_destino)

    def _atualizar_destino(self):
        tid = self.tipo_destino
        if not tid:
            return
        if self._tid_sessao and self._tid_sessao != self._tid:
            texto, cor = f"para {tid}  ·  sessão em andamento", T("WARN")
        else:
            texto, cor = f"para {tid}  ·  F7", T("MUTED")
        anim.trocar_texto(self._lbl_destino, texto, cor, 220)
        anim.trocar_texto(self._lbl_perfil, tp.resumo_perfil(self._perfil()), T("SUBTEXT"), 220)

    def _ajustar_perfil(self):
        tid = self.tipo_destino
        if tid:
            JanelaPerfil(self, tid, self.tipos.perfil(tid), self._perfil_salvo)

    def _perfil_salvo(self, tid, perfil):
        self.tipos.definir_perfil(tid, perfil)
        self._atualizar_destino()
        self.notificar("Perfil salvo", f"{tid}: {tp.resumo_perfil(self.tipos.perfil(tid))}", "ok")

    def _pasta_destino(self, tid=None):
        tid = tid or self.tipo_destino
        regra = tp.POR_ID[tid]["regra"]
        if regra == tp.CONTEUDO:
            return self._procuracoes.pasta_valida()
        cartao = self._obter_cartao(tid)
        return cartao.pasta_valida() if cartao else None

    # Dispositivo

    def _detectar_dispositivos(self):
        anim.trocar_texto(self._lbl_dev, "Procurando scanner…", T("SUBTEXT"), 200)
        self._ponto_dev.definir(T("WARN"), True)
        self._btn_scan.configure(state="disabled")

        def _busca():
            devs = scanner_listar_dispositivos()

            def _ui():
                try:
                    if not self.winfo_exists():
                        return
                except tk.TclError:
                    return
                if devs:
                    idx = next((i for i, (n, _) in enumerate(devs)
                                if "brother" in n.lower() or "ds-940" in n.lower()
                                or "ds940" in n.lower()), 0)
                    nome, did = devs[idx]
                    self._dev_id = did
                    anim.trocar_texto(self._lbl_dev, nome, T("SUBTEXT"), 200)
                    self._ponto_dev.definir(T("OK"), False)
                    if not self._ocupado:
                        self._btn_scan.configure(state="normal")
                else:
                    self._dev_id = ""
                    anim.trocar_texto(self._lbl_dev, "Nenhum scanner encontrado", T("ERR"), 200)
                    self._ponto_dev.definir(T("ERR"), False)
            try:
                self.after(0, _ui)
            except (RuntimeError, tk.TclError):
                pass
        threading.Thread(target=_busca, daemon=True).start()

    # Sessao

    def _set_status(self, txt, cor=None):
        anim.trocar_texto(self._lbl_status, txt, T("SUBTEXT"), 240)
        if cor:
            anim.animar_cor(self._dot, "bg", cor, 250, chave="status")

    def _limpar_sessao(self):
        self._tifs_sessao = []
        if self._tmp_dir and os.path.isdir(self._tmp_dir):
            shutil.rmtree(self._tmp_dir, ignore_errors=True)
        self._tmp_dir = None
        self._tid_sessao = None
        self._pags_var.set("")
        self._atualizar_botoes_sessao()
        self._atualizar_destino()

    def _atualizar_botoes_sessao(self):
        ativo = bool(self._tifs_sessao) and not self._ocupado
        self._btn_concluir.configure(state="normal" if ativo else "disabled")
        self._btn_descartar.configure(state="normal" if ativo else "disabled")

    def _descartar_sessao(self):
        n = len(self._tifs_sessao)
        if not n:
            return
        if not messagebox.askyesno("Descartar páginas", f"Descartar {n} página(s) acumulada(s)?",
                                   parent=self.winfo_toplevel()):
            return
        self._limpar_sessao()
        self._set_status("Páginas descartadas.")
        self.notificar("Páginas descartadas", tipo="aviso")

    def digitalizar(self):
        """Atalho F7."""
        if str(self._btn_scan["state"]) == "normal" and not self._ocupado:
            self._iniciar_sessao()

    def _iniciar_sessao(self):
        tid = self.tipo_destino
        if not tid:
            return
        if not self._pasta_destino(tid):
            self.notificar("Pasta não configurada",
                           f"Escolha a pasta de {tid} no cartão ao lado antes de digitalizar.", "erro")
            return
        if self._tmp_dir is None:
            self._tmp_dir = tempfile.mkdtemp(prefix="scan_")
            self._tifs_sessao = []
        self._tid_sessao = tid
        self._atualizar_destino()
        p = self.tipos.perfil(tid)
        self._ocupado = True
        self._btn_scan.configure(state="disabled")
        self._atualizar_botoes_sessao()
        self._set_status("Digitalizando…", T("WARN"))
        self._atividade.iniciar()
        self.update_idletasks()
        modo_cor = MODOS_COR_LABEL.get(p.get("cor", "Colorido"), "cor")
        res = int(p.get("resolucao", 300))
        duplex = bool(p.get("duplex"))
        remover = duplex and bool(p.get("remover_branco", True))
        multipag = bool(p.get("multipag"))
        papel = p.get("papel", PAPEL_PADRAO)
        device_id, tmp_dir = self._dev_id, self._tmp_dir
        nome_arq = "pag_" + str(len(self._tifs_sessao) + 1).zfill(3)

        def _run():
            try:
                novos = scanner_uma_pagina(tmp_dir=tmp_dir, nome_arquivo=nome_arq, resolucao=res,
                                           modo_cor=modo_cor, duplex=duplex, device_id=device_id,
                                           papel=papel)
                limitada = None
                if papel != PAPEL_PADRAO:
                    for f in novos:
                        try:
                            limitada = limitada or area_limitada(f, papel, res)
                            aparar_bordas(f, res)
                        except Exception:
                            pass
                removidas = 0
                if remover:
                    mantidas = []
                    for i, f in enumerate(novos):
                        try:
                            vazio = i % 2 == 1 and pagina_em_branco(f)
                        except Exception:
                            vazio = False
                        if vazio:
                            removidas += 1
                            try:
                                os.remove(f)
                            except OSError:
                                pass
                        else:
                            mantidas.append(f)
                    novos = mantidas
                self.after(0, lambda: self._pos_scan(novos, removidas, multipag, limitada, papel))
            except Exception as e:
                msg = str(e)
                self.after(0, lambda: self._erro_scan(msg))
        threading.Thread(target=_run, daemon=True).start()

    def _pos_scan(self, novos, removidas, multipag, limitada=None, papel=None):
        self._ocupado = False
        self._atividade.parar()
        if limitada:
            msg = (f"Pedido: {papel}. O scanner entregou {limitada[0]:.1f} × {limitada[1]:.1f} cm. "
                   "Experimente \"Máximo do scanner\" no perfil.")
            self.notificar("Página pode ter sido cortada", msg, "aviso", duracao_ms=9000)
        antes = len(self._tifs_sessao)
        self._tifs_sessao.extend(novos)
        n = len(self._tifs_sessao)
        if n:
            anim.contar(self, self._pags_var, antes, n, lambda k: f"{k} página(s) acumulada(s)", 450)
            anim.realcar(self._lbl_pags, "fg", T("TEXT"), T("OK"), 700)
        else:
            self._pags_var.set("")
        self._btn_scan.configure(state="normal")
        self._atualizar_botoes_sessao()
        if removidas:
            self.notificar("Verso em branco removido",
                           f"{removidas} página(s) vazia(s) não entraram no PDF.", "info")
        if not n:
            self._tid_sessao = None
            self._atualizar_destino()
            self._set_status("Nenhuma página com conteúdo.", T("WARN"))
            return
        if multipag:
            msg = f"{n} página(s) acumulada(s).\n\nSim: escanear a próxima página\nNão: salvar o PDF agora"
            if messagebox.askyesno("Continuar?", msg, parent=self.winfo_toplevel()):
                self._set_status("Escaneando a próxima página…", T("WARN"))
                self._iniciar_sessao()
            else:
                self._finalizar_pdf()
        else:
            self._finalizar_pdf()

    def _erro_scan(self, msg):
        self._ocupado = False
        self._atividade.parar()
        self._btn_scan.configure(state="normal")
        self._atualizar_botoes_sessao()
        if not self._tifs_sessao:
            self._tid_sessao = None
            self._atualizar_destino()
        self._set_status("Erro: " + msg[:60], T("DANGER"))
        self.notificar("Falha ao digitalizar", msg, "erro", duracao_ms=8000)

    def _caminho_manual(self, pasta, perguntar):
        """Nome do PDF de Outros documentos. Retorna None se o usuario cancelar."""
        sugestao = "scan_" + time.strftime("%Y%m%d_%H%M%S")
        nome_pdf = sugestao
        if perguntar:
            nome_pdf = simpledialog.askstring("Nome do arquivo", "Nome do arquivo PDF (sem extensão):",
                                              initialvalue=sugestao, parent=self.winfo_toplevel())
            if not nome_pdf or not nome_pdf.strip():
                self._set_status("Nome cancelado. Páginas mantidas.", T("WARN"))
                return None
            nome_pdf = re.sub(r'[<>:"/\\|?*]', "_", nome_pdf.strip())
            if nome_pdf.lower().endswith(".pdf"):
                nome_pdf = nome_pdf[:-4]
        caminho = os.path.join(pasta, nome_pdf + ".pdf")
        if os.path.exists(caminho) and not messagebox.askyesno(
                "Arquivo existente", f"O arquivo {nome_pdf}.pdf já existe.\nSobrescrever?",
                parent=self.winfo_toplevel()):
            self._set_status("Salvamento cancelado. Páginas mantidas.", T("WARN"))
            return None
        return caminho

    def _finalizar_pdf(self):
        if not self._tifs_sessao:
            self._set_status("Nenhuma página para salvar.")
            return
        tid = self.tipo_destino
        pasta = self._pasta_destino(tid)
        if not pasta:
            self.notificar("Pasta não configurada",
                           f"A pasta de {tid} não existe. Corrija e clique em “Salvar PDF agora”.",
                           "erro")
            self._set_status("Páginas mantidas. Defina a pasta e salve.", T("WARN"))
            return
        p = self.tipos.perfil(tid)
        res = int(p.get("resolucao", 300))
        regra = tp.POR_ID[tid]["regra"]
        cartao = self._obter_cartao(tid) if regra == tp.SEQUENCIA else None
        numero = None
        if cartao:
            pdf_path, numero = cartao.reservar_numero(".pdf")
        elif regra == tp.CONTEUDO:
            # Nome provisorio; a leitura do documento define o nome final
            pdf_path = caminho_livre(pasta, "scan_" + time.strftime("%Y%m%d_%H%M%S"), ".pdf")
            ignorar_temporariamente(pdf_path, 120)
        else:
            pdf_path = self._caminho_manual(pasta, bool(p.get("perg_nome")))
            if not pdf_path:
                return
        try:
            escala = tifs_para_pdf(self._tifs_sessao, pdf_path, resolucao=res,
                                   ajustar_a4=bool(p.get("ajustar_a4")))
        except Exception as e:
            if cartao:
                cartao.devolver_numero(numero)
            self.notificar("Erro ao salvar PDF", str(e), "erro", duracao_ms=8000)
            self._set_status("Falha ao salvar. Páginas mantidas.", T("ERR"))
            return
        n_pag = len(self._tifs_sessao)
        nome = os.path.basename(pdf_path)
        detalhe = f"{n_pag} página(s)"
        if escala < 0.995:
            detalhe += f", reduzido para {escala * 100:.0f}% (A4)"
        historico.registrar(historico.SCANNER, tid, pasta, "Digitalização", nome, detalhe=detalhe)
        self._limpar_sessao()
        self._set_status("Salvo: " + nome, T("OK"))
        if cartao:
            cartao.registrar_scan(pdf_path)
            self.notificar("PDF salvo", f"{nome}  ·  {detalhe}", "ok")
        elif regra == tp.CONTEUDO:
            self._procuracoes.processador.enfileirar(pdf_path)
            self.notificar("Lendo a procuração", "O nome será definido pela leitura do documento.", "info")
        else:
            self.notificar("PDF salvo", f"{nome}  ·  {detalhe}", "ok")

    # Estado para a troca de tema

    def estado(self):
        tmp, self._tmp_dir = self._tmp_dir, None
        return {"tifs": self._tifs_sessao, "tmp": tmp, "tid_sessao": self._tid_sessao}

    def restaurar(self, est):
        self._tifs_sessao, self._tmp_dir = est["tifs"], est["tmp"]
        self._tid_sessao = est["tid_sessao"]
        if self._tifs_sessao:
            self._pags_var.set(f"{len(self._tifs_sessao)} página(s) acumulada(s)")
        self._atualizar_botoes_sessao()
        self._atualizar_destino()
