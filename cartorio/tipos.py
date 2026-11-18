"""
Tipos de documento: cada um tem uma pasta, uma regra de nome e um perfil de
digitalizacao. E o modelo que organiza a interface inteira.
"""
from .config import (PRESET_ULTIMO, carregar_presets, carregar_secao, salvar_secao)
from .constantes import TIPOS

SEQUENCIA = "sequencia"   # imageNNNNNN (declaracoes)
CONTEUDO = "conteudo"     # nome pela leitura do documento (procuracoes)
MANUAL = "manual"         # data/hora ou nome digitado

PROCURACOES = "Procurações"
OUTROS = "Outros documentos"

# Ordem da barra lateral
DEFINICOES = [
    *({"id": t, "nome": t, "regra": SEQUENCIA, "descricao": "Declaração · numeração sequencial"}
      for t in TIPOS),
    {"id": PROCURACOES, "nome": PROCURACOES, "regra": CONTEUDO,
     "descricao": "Nome pela leitura do documento"},
    {"id": OUTROS, "nome": OUTROS, "regra": MANUAL,
     "descricao": "Nome com data ou digitado"},
]
IDS = [d["id"] for d in DEFINICOES]
POR_ID = {d["id"]: d for d in DEFINICOES}

PERFIL_PADRAO = {
    "resolucao": 300, "cor": "Colorido", "duplex": False, "remover_branco": True,
    "multipag": False, "perg_nome": False, "papel": "Padrão do driver", "ajustar_a4": False,
}
CAMPOS_PERFIL = tuple(PERFIL_PADRAO)

# Rotulos exibidos para os modos de cor (chaves gravadas no perfil)
ROTULO_COR = {"Colorido": "Colorido", "Cinza": "Tons de cinza", "PretoBranco": "Preto e branco"}

SECAO = "_tipos"


def _estado_inicial():
    """Primeira execucao desta versao: aproveita a ultima configuracao do scanner."""
    ultimo = carregar_presets().get(PRESET_ULTIMO, {}) or {}
    perfil = dict(PERFIL_PADRAO)
    perfil.update({k: ultimo[k] for k in CAMPOS_PERFIL if k in ultimo})
    estado = {tid: {"monitorar": True, "perfil": dict(perfil)} for tid in IDS}
    estado[OUTROS]["monitorar"] = False
    estado[OUTROS]["pasta"] = ultimo.get("pasta", "") if not ultimo.get("destino") else ""
    return estado


def carregar():
    estado = carregar_secao(SECAO)
    if not estado:
        estado = _estado_inicial()
        salvar_secao(SECAO, estado)
    for tid in IDS:
        item = estado.setdefault(tid, {})
        item.setdefault("monitorar", tid != OUTROS)
        perfil = dict(PERFIL_PADRAO)
        perfil.update({k: v for k, v in (item.get("perfil") or {}).items() if k in PERFIL_PADRAO})
        item["perfil"] = perfil
    return estado


class Tipos:
    """Acesso ao estado persistido dos tipos (perfil, monitorar, pasta de Outros)."""

    def __init__(self):
        self.estado = carregar()

    def salvar(self):
        salvar_secao(SECAO, self.estado)

    def perfil(self, tid):
        return dict(self.estado[tid]["perfil"])

    def definir_perfil(self, tid, perfil):
        atual = self.estado[tid]["perfil"]
        atual.update({k: v for k, v in perfil.items() if k in PERFIL_PADRAO})
        self.salvar()

    def monitorar(self, tid):
        return bool(self.estado[tid].get("monitorar", True)) and POR_ID[tid]["regra"] != MANUAL

    def definir_monitorar(self, tid, valor):
        self.estado[tid]["monitorar"] = bool(valor)
        self.salvar()

    def pasta_outros(self):
        return self.estado[OUTROS].get("pasta", "")

    def definir_pasta_outros(self, pasta):
        self.estado[OUTROS]["pasta"] = pasta
        self.salvar()


def resumo_perfil(perfil):
    """Texto curto do perfil, ex.: 'Cinza · 300 dpi · Ofício · frente e verso'."""
    partes = [ROTULO_COR.get(perfil.get("cor"), perfil.get("cor", "")),
              f"{perfil.get('resolucao', 300)} dpi"]
    papel = perfil.get("papel", "Padrão do driver")
    if papel != "Padrão do driver":
        partes.append(papel.split(" (")[0])
    if perfil.get("duplex"):
        partes.append("frente e verso")
    if perfil.get("multipag"):
        partes.append("várias páginas")
    if perfil.get("ajustar_a4"):
        partes.append("ajusta ao A4")
    return "  ·  ".join(p for p in partes if p)
