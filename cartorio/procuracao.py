"""
Nomeacao automatica de procuracoes a partir do texto do documento.

Regras de nome:
- Publica: "Procuracao publica <outorgante>"
- Particular de veiculo: "Procuracao referente ao veiculo de placa <placa>"
- Particular sem veiculo: "Procuracao particular <outorgante>"
- Sem dados suficientes: "Procuracao - revisar <data e hora>" (marcada para revisao)
"""
import os
import queue
import re
import threading
import time
import unicodedata
from dataclasses import dataclass, field

from watchdog.events import FileSystemEventHandler

from . import historico
from .renomeador import _ignorado, ignorar_temporariamente

PREFIXO = "Procuração"
TIPO_HISTORICO = "Procurações"   # mesmo id do tipo de documento
NOME_PUBLICA = "Procuração pública {outorgante}"
NOME_VEICULO = "Procuração referente ao veículo de placa {placa}"
NOME_PARTICULAR = "Procuração particular {outorgante}"
NOME_REVISAR = "Procuração - revisar {data}"
EXTENSOES = (".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff")
TAMANHO_MAX_NOME = 150

PUBLICA = "publica"
PARTICULAR = "particular"
INDEFINIDO = "indefinido"


# Normalizacao

def _sem_acento(texto):
    """Remove acentos mantendo o mesmo comprimento (posicoes continuam validas)."""
    return "".join(unicodedata.normalize("NFKD", c)[0] if c else c for c in texto)


def _preparar(texto):
    """Junta hifenizacao de quebra de linha e normaliza espacos."""
    texto = texto.replace("\r", "\n")
    texto = re.sub(r"-\n(?=\w)", "", texto)
    texto = re.sub(r"[ \t\f\v]+", " ", texto)
    texto = re.sub(r"\s*\n\s*", " ", texto)
    return texto.strip()


# Classificacao

_PUBLICA = [
    (r"PROCURACAO PUBLICA", 5), (r"ESCRITURA PUBLICA", 4), (r"SAIBAM QUANTOS", 4),
    (r"TABELI(?:AO|A|ONATO)", 2), (r"TRASLADO", 2), (r"\bLIVRO\b.{0,40}\b(?:FOLHAS?|FLS?)\b", 2),
    (r"\bLAVR(?:EI|ADA|ADO|OU)\b", 2), (r"ESCREVENTE", 1), (r"CERTIDAO", 1),
]
_PARTICULAR = [
    (r"PROCURACAO PARTICULAR", 5), (r"INSTRUMENTO PARTICULAR", 5),
    (r"RECONHE(?:CO|CIMENTO DE) (?:A )?FIRMA", 2), (r"POR (?:SEMELHANCA|AUTENTICIDADE)", 2),
]
_VEICULO = [
    (r"\bVEICULOS?\b", 2), (r"\bPLACAS?\b", 2), (r"RENAVAM", 3), (r"\bCHASSI", 3),
    (r"MARCA\s*/\s*MODELO", 1), (r"\bDETRAN\b", 1), (r"\bCR(?:L)?V\b", 1),
    (r"\bAUTOMOVEL|\bMOTOCICLETA|\bCAMINHONETE", 2),
]


def _pontuar(texto_norm, regras):
    return sum(peso for padrao, peso in regras if re.search(padrao, texto_norm))


# Placa

_PARA_DIGITO = str.maketrans({"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1", "S": "5",
                              "B": "8", "Z": "2", "G": "6", "T": "7"})
_PARA_LETRA = str.maketrans({"0": "O", "1": "I", "5": "S", "8": "B", "2": "Z", "6": "G", "7": "T"})
# Letras validas na 5a posicao da placa Mercosul (conversao das placas antigas: 0-9 -> A-J)
_LETRA_MERCOSUL_AMBIGUA = str.maketrans({"O": "0", "Q": "0", "S": "5", "Z": "2", "T": "7", "L": "1"})
_NAO_PLACA = {"LEI", "ART", "CEP", "CPF", "CNH", "RUA", "FLS", "SEL", "TEL", "APT", "NUM",
              "ANO", "COD", "REG", "MAT", "CRV", "CRLV", "PAG", "DOC", "NRO"}
_RE_PLACA = re.compile(r"(?<![A-Z0-9])([A-Z0-9]{3})\s?[-.–]?\s?([A-Z0-9]{4})(?![A-Z0-9])")


def _corrigir_placa(letras, resto):
    """Aplica correcoes tipicas de OCR por posicao e valida o formato."""
    letras = letras.translate(_PARA_LETRA)
    if not letras.isalpha():
        return None
    d1 = resto[0].translate(_PARA_DIGITO)
    meio = resto[1]
    fim = resto[2:].translate(_PARA_DIGITO)
    if not (d1.isdigit() and fim.isdigit()):
        return None
    if meio.isdigit():
        return f"{letras}-{d1}{meio}{fim}"          # formato antigo ABC-1234
    meio = meio.translate(_LETRA_MERCOSUL_AMBIGUA)
    if meio.isdigit():
        return f"{letras}-{d1}{meio}{fim}"
    return f"{letras}{d1}{meio}{fim}"                # Mercosul ABC1D23


def encontrar_placa(texto_norm):
    """Placa mais provavel: prioriza a que aparece logo apos a palavra 'placa'."""
    candidatos = []
    for m in _RE_PLACA.finditer(texto_norm):
        if m.group(1) in _NAO_PLACA:
            continue
        placa = _corrigir_placa(m.group(1), m.group(2))
        if not placa:
            continue
        antes = texto_norm[max(0, m.start() - 45):m.start()]
        perto = bool(re.search(r"PLACAS?\b", antes))
        candidatos.append((perto, m.start(), placa))
    if not candidatos:
        return None
    perto = [c for c in candidatos if c[0]]
    if perto:
        return perto[0][2]
    distintas = {c[2] for c in candidatos}
    return candidatos[0][2] if len(distintas) == 1 else None


# Outorgante

_FIM_NOME = (r"(?:,|;|\(|\bbrasileir|\bportador|\bnascid|\binscrit|\bCPF\b|\bC\.P\.F|\bRG\b|\bR\.G"
             r"|\bresident|\bdomiciliad|\bcasad|\bsolteir|\bvi[uú]v|\bdivorciad|\bseparad|\bmaior\b"
             r"|\bnatural\b|\bempres[aá]ri|\baposentad|\bcom\s+endere|\bnomeia|\bpelo\s+presente"
             r"|\bneste\s+ato|\bque\s+|\bOUTORGAD)")
_PADROES_OUTORGANTE = [
    r"OUTORGANTES?\s*(?:\(S\))?\s*[:\-–]\s*(?P<nome>.{3,120}?)" + _FIM_NOME,
    r"como\s+outorgantes?\s*[,:]?\s*(?:o\s+|a\s+|os\s+|as\s+)?(?:sr\.?\s+|sra\.?\s+|senhora?\s+)?(?P<nome>.{3,120}?)" + _FIM_NOME,
    r"instrumento\s+particular(?:\s+de\s+procura[cç][aã]o)?\s*,?\s*(?:eu\s*,?\s*)?(?P<nome>.{3,120}?)" + _FIM_NOME,
    r"(?:^|[.\s])EU\s*,\s*(?P<nome>.{3,120}?)" + _FIM_NOME,
]
_MINUSCULAS = {"da", "de", "do", "das", "dos", "e", "di", "du", "del", "la"}
_NAO_NOME = {"OUTORGANTE", "OUTORGADO", "ABAIXO", "ASSINADO", "PRESENTE", "INSTRUMENTO",
             "PROCURACAO", "PARTICULAR", "PUBLICA", "NOMEIA", "CONSTITUI", "SENHOR", "SENHORA"}


def _formatar_nome(nome):
    palavras = []
    for i, p in enumerate(nome.split()):
        baixa = p.lower()
        if i > 0 and baixa in _MINUSCULAS:
            palavras.append(baixa)
        else:
            palavras.append("-".join(x[:1].upper() + x[1:].lower() for x in p.split("-")))
    return " ".join(palavras)


def _nome_valido(nome):
    palavras = nome.split()
    if not 2 <= len(palavras) <= 12:
        return False
    if not re.fullmatch(r"[A-Za-zÀ-ÿ' .\-]+", nome):
        return False
    if _sem_acento(nome).upper().replace(".", "").split()[0] in _NAO_NOME:
        return False
    significativas = [p for p in palavras if p.lower() not in _MINUSCULAS]
    return len(significativas) >= 2 and all(len(p.strip(".")) >= 2 for p in significativas)


def encontrar_outorgante(texto):
    for padrao in _PADROES_OUTORGANTE:
        for m in re.finditer(padrao, texto, flags=re.IGNORECASE):
            nome = re.sub(r"\s+", " ", m.group("nome")).strip(" .:-–")
            nome = re.sub(r"^(?:o|a|os|as|sr\.?|sra\.?|dr\.?|dra\.?)\s+", "", nome, flags=re.IGNORECASE)
            if _nome_valido(nome):
                return _formatar_nome(nome)
    return None


@dataclass
class Analise:
    tipo: str = INDEFINIDO
    veiculo: bool = False
    placa: str = None
    outorgante: str = None
    pontos: dict = field(default_factory=dict)

    def nome_base(self, agora=None):
        """Nome do arquivo sem extensao e se precisa de revisao."""
        if self.tipo == PUBLICA and self.outorgante:
            return NOME_PUBLICA.format(outorgante=self.outorgante), False
        if self.tipo != PUBLICA and self.veiculo and self.placa:
            return NOME_VEICULO.format(placa=self.placa), False
        if self.tipo == PARTICULAR and self.outorgante:
            return NOME_PARTICULAR.format(outorgante=self.outorgante), False
        data = time.strftime("%Y-%m-%d %H%M%S", time.localtime(agora))
        return NOME_REVISAR.format(data=data), True

    def motivo(self):
        if self.tipo == PUBLICA and not self.outorgante:
            return "Pública, mas o nome do outorgante não foi encontrado."
        if self.veiculo and not self.placa:
            return "Procuração de veículo, mas a placa não foi encontrada."
        if self.tipo == INDEFINIDO:
            return "Não foi possível identificar se é pública ou particular."
        if self.tipo == PARTICULAR and not self.outorgante:
            return "Particular, mas o nome do outorgante não foi encontrado."
        return ""


def classificar(texto):
    texto = _preparar(texto)
    norm = _sem_acento(texto).upper()
    pub, part, vei = _pontuar(norm, _PUBLICA), _pontuar(norm, _PARTICULAR), _pontuar(norm, _VEICULO)
    if pub - part >= 2:
        tipo = PUBLICA
    elif part - pub >= 2:
        tipo = PARTICULAR
    elif "PROCURA" in norm and pub == 0:
        tipo = PARTICULAR      # procuracao simples, sem marcas de escritura publica
    else:
        tipo = INDEFINIDO
    placa = encontrar_placa(norm)
    return Analise(
        tipo=tipo,
        veiculo=vei >= 3 or (vei >= 2 and placa is not None),
        placa=placa,
        outorgante=encontrar_outorgante(texto),
        pontos={"publica": pub, "particular": part, "veiculo": vei},
    )


# Arquivos

def nome_seguro(nome):
    """Remove caracteres proibidos no Windows e limita o tamanho."""
    nome = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", nome)
    nome = re.sub(r"\s+", " ", nome).strip(" .")
    return nome[:TAMANHO_MAX_NOME].rstrip(" .")


def caminho_livre(pasta, base, ext, ignorar=None):
    """Caminho que nao existe ainda: acrescenta (2), (3)... se necessario."""
    candidato = os.path.join(pasta, base + ext)
    n = 2
    while os.path.exists(candidato) and os.path.normcase(candidato) != os.path.normcase(ignorar or ""):
        candidato = os.path.join(pasta, f"{base} ({n}){ext}")
        n += 1
    return candidato


def ja_nomeado(caminho):
    return os.path.basename(caminho).startswith(PREFIXO)


def aguardar_arquivo_pronto(caminho, estavel_s=1.0, limite_s=60):
    """Espera o arquivo parar de crescer (o scanner pode ainda estar gravando)."""
    fim = time.monotonic() + limite_s
    anterior = -1
    while time.monotonic() < fim:
        try:
            tam = os.path.getsize(caminho)
        except OSError:
            return False
        if tam == anterior and tam > 0:
            try:
                with open(caminho, "rb"):
                    return True
            except OSError:
                pass
        anterior = tam
        time.sleep(estavel_s)
    return os.path.exists(caminho)


@dataclass
class Resultado:
    original: str
    destino: str = None
    analise: Analise = None
    origem_texto: str = ""
    revisar: bool = False
    erro: str = ""
    hora: str = field(default_factory=lambda: time.strftime("%H:%M:%S"))

    @property
    def situacao(self):
        if self.erro:
            return "Erro"
        return "Revisar" if self.revisar else "OK"


class ProcessadorProcuracoes:
    """
    Fila de processamento em segundo plano: espera o arquivo ficar pronto,
    le o texto, classifica e renomeia. ao_resultado(Resultado) e chamado
    na thread de trabalho.
    """

    def __init__(self, ao_resultado=None, extrair=None):
        from .ocr import extrair_texto
        self._extrair = extrair or extrair_texto
        self.ao_resultado = ao_resultado or (lambda r: None)
        self._fila = queue.Queue()
        self._pendentes = set()
        self._lock = threading.Lock()
        self.resultados = []
        threading.Thread(target=self._trabalhar, daemon=True).start()

    def enfileirar(self, caminho):
        chave = os.path.normcase(os.path.abspath(caminho))
        with self._lock:
            if chave in self._pendentes:
                return False
            self._pendentes.add(chave)
        self._fila.put(caminho)
        return True

    @property
    def na_fila(self):
        return self._fila.qsize()

    def _trabalhar(self):
        while True:
            caminho = self._fila.get()
            try:
                r = self.processar(caminho)
            except Exception as e:
                r = Resultado(original=caminho, erro=str(e))
                historico.registrar(historico.PROCURACAO, TIPO_HISTORICO, os.path.dirname(caminho),
                                    os.path.basename(caminho), "", situacao=historico.ERRO,
                                    detalhe=f"Não foi possível ler: {e}")
            finally:
                with self._lock:
                    self._pendentes.discard(os.path.normcase(os.path.abspath(caminho)))
            if r is not None:
                self.resultados.append(r)
                del self.resultados[:-300]
                try:
                    self.ao_resultado(r)
                except Exception:
                    pass

    def processar(self, caminho):
        if not aguardar_arquivo_pronto(caminho):
            return None
        r = Resultado(original=caminho)
        texto, r.origem_texto = self._extrair(caminho)
        r.analise = classificar(texto)
        base, r.revisar = r.analise.nome_base()
        pasta = os.path.dirname(caminho)
        ext = os.path.splitext(caminho)[1].lower()
        destino = caminho_livre(pasta, nome_seguro(base), ext)
        ignorar_temporariamente(destino, 15)
        os.rename(caminho, destino)
        r.destino = destino
        historico.registrar(historico.PROCURACAO, TIPO_HISTORICO, pasta,
                            os.path.basename(caminho), os.path.basename(destino),
                            situacao=historico.REVISAR if r.revisar else historico.OK,
                            detalhe=descrever(r.analise, r.origem_texto))
        return r


def descrever(analise, origem=""):
    """Resumo do que foi lido, para a lista de atividade."""
    partes = [{PUBLICA: "Pública", PARTICULAR: "Particular"}.get(analise.tipo, "Tipo não identificado")]
    if analise.veiculo:
        partes.append("veículo")
    if analise.placa:
        partes.append(f"placa {analise.placa}")
    if analise.outorgante:
        partes.append(f"outorgante {analise.outorgante}")
    if origem:
        partes.append(f"leitura: {origem}")
    texto = "  ·  ".join(partes)
    motivo = analise.motivo()
    return f"{texto}. {motivo}" if motivo else texto


def renomear_manual(caminho, novo_nome):
    """Renomeia a partir da revisao do usuario. Retorna o novo caminho."""
    pasta = os.path.dirname(caminho)
    ext = os.path.splitext(caminho)[1]
    base = nome_seguro(novo_nome[:-len(ext)] if novo_nome.lower().endswith(ext.lower()) else novo_nome)
    if not base:
        raise ValueError("Nome vazio.")
    destino = caminho_livre(pasta, base, ext, ignorar=caminho)
    if os.path.normcase(destino) == os.path.normcase(caminho):
        return caminho
    ignorar_temporariamente(destino, 15)
    os.rename(caminho, destino)
    historico.registrar(historico.CORRIGIR, TIPO_HISTORICO, pasta,
                        os.path.basename(caminho), os.path.basename(destino))
    return destino


class MonitorProcuracoes(FileSystemEventHandler):
    """Envia para o processador os arquivos novos da pasta de procuracoes."""

    def __init__(self, processador, atraso=0.5):
        super().__init__()
        self.processador = processador
        self.atraso = atraso

    def _tratar(self, caminho):
        nome = os.path.basename(caminho)
        if nome.startswith(("~", ".")) or ja_nomeado(caminho):
            return
        if os.path.splitext(nome)[1].lower() not in EXTENSOES or _ignorado(caminho):
            return
        time.sleep(self.atraso)
        if not _ignorado(caminho):
            self.processador.enfileirar(caminho)

    def on_created(self, event):
        if not event.is_directory:
            self._tratar(event.src_path)

    def on_moved(self, event):
        if not event.is_directory:
            self._tratar(event.dest_path)


def pendentes_na_pasta(pasta):
    """Arquivos da pasta que ainda nao seguem o padrao de nome."""
    try:
        return sorted(os.path.join(pasta, f) for f in os.listdir(pasta)
                      if os.path.splitext(f)[1].lower() in EXTENSOES
                      and not f.startswith(("~", ".")) and not f.startswith(PREFIXO))
    except OSError:
        return []


class ControleProcuracoes:
    """
    Estado das procuracoes que sobrevive a reconstrucao da interface:
    pasta, monitoramento da pasta e fila de processamento.
    """
    SECAO = "_procuracoes"

    def __init__(self, ao_resultado=None, extrair=None):
        from .config import carregar_secao
        self.processador = ProcessadorProcuracoes(ao_resultado, extrair)
        cfg = carregar_secao(self.SECAO)
        self.pasta = cfg.get("pasta", "") if os.path.isdir(cfg.get("pasta", "")) else ""
        self.observer = None

    @property
    def monitorando(self):
        return self.observer is not None

    @property
    def ocupado(self):
        with self.processador._lock:
            return len(self.processador._pendentes)

    def pasta_valida(self):
        return self.pasta if self.pasta and os.path.isdir(self.pasta) else None

    def definir_pasta(self, pasta):
        from .config import salvar_secao
        if self.monitorando and os.path.normcase(pasta) != os.path.normcase(self.pasta):
            self.parar()
        self.pasta = pasta
        salvar_secao(self.SECAO, {"pasta": pasta})

    def iniciar(self):
        pasta = self.pasta_valida()
        if not pasta:
            raise ValueError("Escolha a pasta das procurações.")
        if self.monitorando:
            return
        try:
            from watchdog.observers.winapi import WindowsApiObserver as Observer
        except (ImportError, AttributeError, OSError):
            from watchdog.observers import Observer
        obs = Observer()
        obs.schedule(MonitorProcuracoes(self.processador), pasta, recursive=False)
        obs.start()
        self.observer = obs

    def parar(self):
        obs, self.observer = self.observer, None
        if obs:
            obs.stop()
            obs.join(timeout=5)

    def processar_pendentes(self):
        """Envia para a fila os arquivos da pasta que ainda nao foram nomeados."""
        pasta = self.pasta_valida()
        if not pasta:
            return 0
        return sum(1 for p in pendentes_na_pasta(pasta) if self.processador.enfileirar(p))
