"""
Historico persistente (CSV) de tudo que o app faz com os arquivos.
E a fonte da lista de atividade: cada registro tambem e avisado aos
ouvintes inscritos (a interface), em qualquer thread.
"""
import csv
import os
import threading
import time

from .config import BASE_DIR

ARQUIVO = os.path.join(BASE_DIR, "historico.csv")
CAMPOS = ["data_hora", "acao", "tipo", "pasta", "de", "para", "situacao", "detalhe"]

# Acoes registradas
RENOMEAR   = "renomear"    # numeracao pelo antigo monitoramento de pasta (registros antigos)
LOTE       = "lote"        # renomeacao em lote
SCANNER    = "scanner"     # PDF gerado pela digitalizacao
DESFAZER   = "desfazer"    # reversao de uma renomeacao
PROCURACAO = "procuracao"  # procuracao nomeada pelo conteudo
CORRIGIR   = "corrigir"    # nome corrigido manualmente
DESCARTAR  = "descartar"   # arquivo movido para a subpasta Descartados

DESFAZIVEIS = (RENOMEAR, LOTE, PROCURACAO, CORRIGIR, DESCARTAR)
PASTA_DESCARTADOS = "Descartados"

# Situacao de cada registro
OK, REVISAR, ERRO = "ok", "revisar", "erro"

_lock = threading.Lock()
_migrado = False
ouvintes = []   # funcoes chamadas com o registro (dict) apos gravar


def _migrar_cabecalho():
    """Arquivo de versao anterior (sem situacao/detalhe): regrava com as novas colunas."""
    try:
        with open(ARQUIVO, "r", encoding="utf-8-sig", newline="") as f:
            leitor = csv.DictReader(f, delimiter=";")
            if leitor.fieldnames is None or leitor.fieldnames == CAMPOS:
                return
            linhas = list(leitor)
        with open(ARQUIVO, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=CAMPOS, delimiter=";", extrasaction="ignore")
            w.writeheader()
            for ln in linhas:
                w.writerow({c: ln.get(c) or "" for c in CAMPOS})
    except (OSError, csv.Error):
        pass


def registrar(acao, tipo, pasta, de, para, situacao=OK, detalhe=""):
    linha = {
        "data_hora": time.strftime("%Y-%m-%d %H:%M:%S"),
        "acao": acao, "tipo": tipo or "", "pasta": pasta or "",
        "de": de or "", "para": para or "", "situacao": situacao or OK,
        "detalhe": (detalhe or "").replace("\n", " "),
    }
    with _lock:
        global _migrado
        novo = not os.path.exists(ARQUIVO)
        if not novo and not _migrado:
            _migrar_cabecalho()
        _migrado = True
        try:
            # utf-8-sig e ';' para abrir corretamente no Excel em portugues
            with open(ARQUIVO, "a", encoding="utf-8-sig" if novo else "utf-8",
                      newline="") as f:
                w = csv.DictWriter(f, fieldnames=CAMPOS, delimiter=";")
                if novo:
                    w.writeheader()
                w.writerow(linha)
        except OSError:
            pass
    for ouvinte in list(ouvintes):
        try:
            ouvinte(dict(linha))
        except Exception:
            pass
    return linha


def ler():
    with _lock:
        try:
            with open(ARQUIVO, "r", encoding="utf-8-sig", newline="") as f:
                linhas = list(csv.DictReader(f, delimiter=";"))
        except (OSError, csv.Error):
            return []
    for ln in linhas:
        for c in CAMPOS:
            if ln.get(c) is None:
                ln[c] = OK if c == "situacao" else ""
    return linhas


def _pilha_desfaziveis(linhas):
    """Renomeacoes ainda nao desfeitas, na ordem em que ocorreram."""
    pilha = []
    for ln in linhas:
        if ln.get("acao") in DESFAZIVEIS and ln.get("para") and ln.get("situacao") != ERRO:
            pilha.append(ln)
        elif ln.get("acao") == DESFAZER:
            # Remove a renomeacao mais recente que corresponde a esta reversao
            for i in range(len(pilha) - 1, -1, -1):
                p = pilha[i]
                if p["pasta"] == ln["pasta"] and p["para"] == ln["de"] and p["de"] == ln["para"]:
                    del pilha[i]
                    break
    return pilha


def ultima_desfazivel():
    pilha = _pilha_desfaziveis(ler())
    return pilha[-1] if pilha else None


def desfazer(entrada, antes_de_renomear=None):
    """
    Reverte a renomeacao 'entrada'. Retorna (ok, mensagem).
    antes_de_renomear(caminho_original) e chamado antes do os.rename, para que
    nada trate como novo o arquivo que volta ao nome original.
    """
    pasta = entrada["pasta"]
    atual = os.path.join(pasta, entrada["para"])
    original = os.path.join(pasta, entrada["de"])
    if not os.path.exists(atual):
        return False, f"{entrada['para']} não existe mais na pasta."
    if os.path.exists(original):
        return False, f"Já existe um arquivo chamado {entrada['de']} na pasta."
    if antes_de_renomear:
        antes_de_renomear(original)
    try:
        os.rename(atual, original)
    except OSError as e:
        return False, f"Não foi possível renomear: {e}"
    registrar(DESFAZER, entrada["tipo"], pasta, entrada["para"], entrada["de"])
    return True, f"{entrada['para']}  →  {entrada['de']}"


def descartar(caminho, tipo, antes_de_renomear=None):
    """
    Tira um arquivo da pasta movendo-o para a subpasta Descartados (nada e
    apagado; Ctrl+Z traz de volta). Retorna o novo caminho.
    """
    pasta, nome = os.path.split(caminho)
    destino_pasta = os.path.join(pasta, PASTA_DESCARTADOS)
    os.makedirs(destino_pasta, exist_ok=True)
    base, ext = os.path.splitext(nome)
    destino = os.path.join(destino_pasta, nome)
    n = 2
    while os.path.exists(destino):
        destino = os.path.join(destino_pasta, f"{base} ({n}){ext}")
        n += 1
    if antes_de_renomear:
        antes_de_renomear(caminho)
    os.rename(caminho, destino)
    relativo = PASTA_DESCARTADOS + "/" + os.path.basename(destino)
    registrar(DESCARTAR, tipo, pasta, nome, relativo, detalhe="Movido para a subpasta Descartados")
    return destino


def renomear(caminho, novo_nome, tipo, antes_de_renomear=None):
    """
    Renomeia um arquivo manualmente (correcao feita pelo usuario), mantendo a
    extensao e evitando sobrescrever. Registra como CORRIGIR. Retorna o novo caminho.
    """
    import re
    pasta, nome = os.path.split(caminho)
    ext = os.path.splitext(nome)[1]
    base = novo_nome[:-len(ext)] if ext and novo_nome.lower().endswith(ext.lower()) else novo_nome
    base = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", base)
    base = re.sub(r"\s+", " ", base).strip(" .")[:150].rstrip(" .")
    if not base:
        raise ValueError("Informe um nome.")
    destino = os.path.join(pasta, base + ext)
    n = 2
    while os.path.exists(destino) and os.path.normcase(destino) != os.path.normcase(caminho):
        destino = os.path.join(pasta, f"{base} ({n}){ext}")
        n += 1
    if os.path.normcase(destino) == os.path.normcase(caminho):
        return caminho
    if antes_de_renomear:
        antes_de_renomear(destino)
    os.rename(caminho, destino)
    registrar(CORRIGIR, tipo, pasta, nome, os.path.basename(destino))
    return destino
