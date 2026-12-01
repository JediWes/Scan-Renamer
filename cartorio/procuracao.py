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

from . import historico
from .renomeador import ignorar_temporariamente

PREFIXO = "Procuração"
TIPO_HISTORICO = "Procurações"   # mesmo id do tipo de documento
NOME_PUBLICA = "Procuração pública {outorgante}"
NOME_VEICULO = "Procuração referente ao veículo de placa {placa}"
NOME_VEICULOS = "Procuração referente aos veículos de placas {placas}"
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
#
# Cada indicio soma pontos para "publica" ou "particular". Os pesos refletem a
# forma dos documentos:
# - Escritura publica: redigida pelo tabeliao em 3a pessoa ("compareceu como
#   outorgante", "me foi dito", "nomeia e constitui"), com livro e folha,
#   "Saibam quantos", "lido e achado conforme", "dou fe", traslado ou certidao,
#   cabecalho do tabelionato no topo e, em geral, papel de seguranca.
# - Particular: redigida pelo proprio outorgante em 1a pessoa ("Eu, ...",
#   "nomeio e constituo", "meu procurador"), linha de assinatura e carimbo de
#   reconhecimento de firma. O carimbo tem palavras de cartorio (tabeliao,
#   escrevente, selo, livro de firmas), por isso e separado antes da contagem
#   dos indicios de escritura publica.

def _fz(padrao):
    """Tolera trocas comuns do OCR nas letras I e O (I/L/1 e O/0) dentro das palavras-chave."""
    return padrao.replace("I", "[IL1|]").replace("O", "[O0]")


# (padrao, peso, descricao)
_PUBLICA = [(re.compile(_fz(p)), w, d) for p, w, d in [
    (r"ESCRITURA PUBLICA", 6, "“escritura pública”"),
    (r"PROCURACAO PUBLICA", 6, "“procuração pública”"),
    (r"SAIBAM QUANTOS", 6, "“Saibam quantos”"),
    (r"PUBLICO INSTRUMENTO|INSTRUMENTO PUBLICO\b", 5, "“público instrumento”"),
    (r"BASTANTE QUE FAZE?M?\b", 4, "“procuração bastante que faz”"),
    (r"\bTRASLADO\b", 4, "traslado"),
    (r"\bCERTIFICO\b", 3, "certidão"),
    (r"\bLIVRO\b[^A-Z]{0,12}\d[\d.]*[^A-Z]{0,6}[A-Z]?\b.{0,25}?\b(?:FOLHAS?|FLS?)\b\.?\s*\d", 4, "livro e folha"),
    (r"PERANTE MIM\b", 4, "“perante mim”"),
    (r"\bLIDOS? E ACHADOS? CONFORME", 4, "“lido e achado conforme”"),
    (r"O REFERIDO E VERDADE", 3, "“o referido é verdade”"),
    (r"\bCOMPARECE(?:U|RAM|M)\b", 3, "“compareceu”"),
    (r"\bME FOI DITO|\bNOS FOI DITO", 3, "“me foi dito”"),
    (r"\bLAVREI\b|\bA LAVREI\b|\bLAVRAD[AO] (?:POR MIM|NESTAS NOTAS|NESTE)", 3, "“lavrei”"),
    (r"\bSUBSCREVO\b", 2, "“subscrevo”"),
    (r"\bNOMEIAM? E CONSTITUEM?\b|\bOUTORGAM? E CONSTITUEM?\b", 2, "texto em 3ª pessoa"),
    (r"\bDOU FE\b", 2, "“dou fé”"),
    (r"\bTABELI(?:AO|A|ONATO)\b|\bESCREVENTE\b|\bOFICIO DE NOTAS\b", 1, "tabelião/escrevente"),
]]
_PARTICULAR = [(re.compile(_fz(p)), w, d) for p, w, d in [
    (r"(?:POR ESTE|PELO PRESENTE) INSTRUMENTO PARTICULAR", 6, "“instrumento particular”"),
    (r"PROCURACAO PARTICULAR|INSTRUMENTO PARTICULAR DE PROCURACAO", 6, "“procuração particular”"),
    (r"\bAD JUDICIA\b|\bAD JUDICIA ET EXTRA\b", 4, "procuração ad judicia"),
    (r"(?:^|[.\s])EU\s*,", 3, "texto em 1ª pessoa"),
    (r"\bNOMEIO\b|\bCONSTITUO\b|\bOUTORGO\b|\bCONFIRO\b", 2, "“nomeio/constituo”"),
    (r"\bMEUS? (?:BASTANTES? )?PROCURADOR|\bMINHAS? (?:BASTANTES? )?PROCURADORA|\bREPRESENTAR-ME\b|\bME REPRESENTAR\b", 2, "“meu procurador”"),
    (r"_{6,}", 1, "linha de assinatura"),
]]
# Mencoes a outro documento que nao dizem nada sobre este
_NEGACOES = [re.compile(p) for p in (
    r"REVOGAD[AO].{0,60}PROCURACAO PARTICULAR", r"PROCURACAO PARTICULAR.{0,60}REVOGAD",
    r"INSTRUMENTOS PARTICULARES",
)]
_CARIMBO_FIRMA = re.compile(_fz(r"RECONHE(?:CO|CEMOS)\b.{0,60}FIRMAS?|RECONHECIMENTO DE FIRMA"
                                r"|\bPOR (?:SEMELHANCA|AUTENTICIDADE|VERDADEIRO)\b"))
_TABELIONATO = re.compile(_fz(r"TABELI(?:AO|A|ONATO)|OFICIO DE NOTAS|CARTORIO|NOTAS E PROTESTO"))

_VEICULO = [(re.compile(p), w) for p, w in [
    (r"\bVEICULOS?\b", 2), (r"\bPLACAS?\b", 2), (r"RENAVAM", 3), (r"\bCHASSI", 3),
    (r"MARCA\s*/\s*MODELO", 1), (r"\bDETRAN\b", 1), (r"\bCR(?:L)?V\b", 1),
    (r"\bAUTOMOVEL|\bMOTOCICLETA|\bCAMINHONETE|\bCAMINHAO|\bMOTONETA|\bREBOQUE", 2),
]]


def _separar_carimbos(norm):
    """
    Separa os carimbos de reconhecimento de firma (do cabecalho do tabelionato,
    logo antes, ate o fim do carimbo). Retorna (texto sem carimbos, quantidade).
    """
    trechos = []
    for m in _CARIMBO_FIRMA.finditer(norm):
        ini = max(0, m.start() - 160)
        anterior = norm[ini:m.start()]
        t = _TABELIONATO.search(anterior)
        ini = ini + t.start() if t else m.start()
        trechos.append((ini, min(len(norm), m.end() + 420)))
    if not trechos:
        return norm, 0
    trechos.sort()
    unidos = [list(trechos[0])]
    for a, b in trechos[1:]:
        if a <= unidos[-1][1]:
            unidos[-1][1] = max(unidos[-1][1], b)
        else:
            unidos.append([a, b])
    corpo, pos = [], 0
    for a, b in unidos:
        corpo.append(norm[pos:a])
        pos = b
    corpo.append(norm[pos:])
    return " ".join(corpo), len(unidos)


def _cabecalho_tabelionato(texto_original):
    """Cabecalho do tabelionato no topo da primeira pagina (papel do cartorio)."""
    linhas = [ln for ln in texto_original.replace("\r", "\n").split("\n") if ln.strip()][:7]
    topo = _sem_acento(" ".join(linhas)).upper()
    if _CARIMBO_FIRMA.search(topo):
        return False
    return bool(_TABELIONATO.search(topo))


def _pontuar(texto, regras, indicios):
    total = 0
    for padrao, peso, descricao in regras:
        if padrao.search(texto):
            total += peso
            indicios.append((peso, descricao))
    return total


# Placa

_PARA_DIGITO = str.maketrans({"O": "0", "Q": "0", "D": "0", "U": "0", "I": "1", "L": "1",
                              "J": "1", "S": "5", "B": "8", "Z": "2", "G": "6", "T": "7", "A": "4"})
_PARA_LETRA = str.maketrans({"0": "O", "1": "I", "5": "S", "8": "B", "2": "Z", "6": "G",
                             "7": "T", "4": "A"})
# 5a posicao da placa Mercosul: letras que o OCR costuma confundir com numeros
_LETRA_MERCOSUL_AMBIGUA = str.maketrans({"O": "0", "Q": "0", "S": "5", "Z": "2", "T": "7", "L": "1"})
_NAO_PLACA = {"LEI", "ART", "CEP", "CPF", "CNH", "RUA", "FLS", "SEL", "TEL", "APT", "NUM",
              "ANO", "COD", "REG", "MAT", "CRV", "PAG", "DOC", "NRO", "CNJ", "CTB", "OAB",
              "STF", "STJ", "TJS", "ISS", "UFM", "LIV", "FOL", "RGS", "CNP", "NIS", "PIS",
              "VOL", "SEC", "DEC", "INC", "PAR", "CAP", "EST", "AUT"}
_PREFIXO_NAO_PLACA = re.compile(
    r"(?:CPF|RG|CEP|CNPJ|CNH|OAB|LEI|ART(?:IGO)?|PROVIMENTO|PROCESSO|LIVRO|FOLHAS?|FLS|SELO|"
    r"MATRICULA|PROTOCOLO|RENAVAM|CHASSI|TELEFONE|FONE)\W{0,4}$")
_RE_PLACA = re.compile(r"(?<![A-Z0-9])([A-Z0-9]{3})[\s\-.–]{0,2}([A-Z0-9]{4})(?![A-Z0-9])")
_RE_PALAVRA_PLACA = re.compile(r"\bPLACAS?\b")
_RE_CONTEXTO_VEICULO = re.compile(r"RENAVAM|CHASSI|VEICULO|MARCA|MODELO|AUTOMOVEL|MOTOCICLETA|DETRAN")
_RE_UF_DEPOIS = re.compile(r"^\s*[/\-]?\s*(?:AC|AL|AP|AM|BA|CE|DF|ES|GO|MA|MT|MS|MG|PA|PB|PR|PE|"
                           r"PI|RJ|RN|RS|RO|RR|SC|SP|SE|TO)\b")


def _corrigir_placa(letras, resto):
    """Aplica correcoes tipicas de OCR por posicao e valida o formato. Retorna (placa, corrigida)."""
    letras_c = letras.translate(_PARA_LETRA)
    if not letras_c.isalpha():
        return None, False
    d1 = resto[0].translate(_PARA_DIGITO)
    meio = resto[1]
    fim = resto[2:].translate(_PARA_DIGITO)
    if not (d1.isdigit() and fim.isdigit()):
        return None, False
    corrigida = letras_c != letras or d1 != resto[0] or fim != resto[2:]
    if meio.isdigit():
        return f"{letras_c}-{d1}{meio}{fim}", corrigida      # formato antigo ABC-1234
    meio_d = meio.translate(_LETRA_MERCOSUL_AMBIGUA)
    if meio_d.isdigit():
        return f"{letras_c}-{d1}{meio_d}{fim}", True
    return f"{letras_c}{d1}{meio}{fim}", corrigida            # Mercosul ABC1D23


def pontuar_placas(norm):
    """Candidatas a placa com a pontuacao de cada uma, na ordem do texto."""
    candidatas = []
    ultimo_placa = [m.end() for m in _RE_PALAVRA_PLACA.finditer(norm)]
    for m in _RE_PLACA.finditer(norm):
        if m.group(1) in _NAO_PLACA:
            continue
        placa, corrigida = _corrigir_placa(m.group(1), m.group(2))
        if not placa:
            continue
        pontos = 0
        # Distancia ate a ultima palavra "placa" antes dela (formularios: cabecalho longo)
        antes = [p for p in ultimo_placa if p <= m.start()]
        if antes:
            dist = m.start() - antes[-1]
            entre = norm[antes[-1]:m.start()]
            outra_antes = any(_corrigir_placa(x.group(1), x.group(2))[0]
                              for x in _RE_PLACA.finditer(entre) if x.group(1) not in _NAO_PLACA)
            if dist <= 30:
                pontos += 7
            elif dist <= 160 and not outra_antes:
                pontos += 5
            elif dist <= 160:
                pontos += 2
        janela = norm[max(0, m.start() - 120):m.end() + 120]
        if _RE_CONTEXTO_VEICULO.search(janela):
            pontos += 2
        if _RE_UF_DEPOIS.match(norm[m.end():m.end() + 6]):
            pontos += 1
        if not corrigida:
            pontos += 1
        if _PREFIXO_NAO_PLACA.search(norm[max(0, m.start() - 14):m.start()]):
            pontos -= 8
        candidatas.append((m.start(), placa, pontos))
    return candidatas


def encontrar_placas(norm, documento_de_veiculo=False):
    """Placas mais provaveis (sem repeticao), na ordem em que aparecem."""
    candidatas = pontuar_placas(norm)
    fortes = []
    for _, placa, pontos in candidatas:
        if pontos >= 6 and placa not in fortes:
            fortes.append(placa)
    if fortes:
        return fortes
    # Sem a palavra "placa" perto: aceita so se houver uma unica candidata plausivel
    plausiveis = {placa for _, placa, pontos in candidatas if pontos >= 3}
    if documento_de_veiculo and len(plausiveis) == 1:
        return list(plausiveis)
    return []


def encontrar_placa(norm):
    """Compatibilidade: primeira placa encontrada."""
    placas = encontrar_placas(norm, documento_de_veiculo=True)
    return placas[0] if placas else None


# Outorgante

_FIM_NOME = (r"(?:,|;|\(|\bbrasileir|\bportador|\bnascid|\binscrit|\bCPF\b|\bC\.P\.F|\bRG\b|\bR\.G"
             r"|\bCNPJ\b|\bC\.N\.P\.J"
             r"|\bresident|\bdomiciliad|\bcasad|\bsolteir|\bvi[uú]v|\bdivorciad|\bseparad|\bmaior\b"
             r"|\bnatural\b|\bempres[aá]ri|\baposentad|\bcom\s+endere|\bnomeia|\bpelo\s+presente"
             r"|\bneste\s+ato|\bque\s+|\bOUTORGAD|\ba\s+favor|\bem\s+favor|\bpara\s+|\bproprietári"
             r"|\bpropriet[aá]ri|\.\s|\n)")
_PADROES_OUTORGANTE = [
    r"bastante\s+que\s+faze?m?\s+(?:o\s+|a\s+|os\s+|as\s+)?(?P<nome>.{3,120}?)" + _FIM_NOME,
    r"OUTORGANTES?\s*(?:\(S\))?\s*[:\-–]\s*(?P<nome>.{3,120}?)" + _FIM_NOME,
    r"como\s+outorgantes?\s*[,:]?\s*(?:o\s+|a\s+|os\s+|as\s+)?(?:sr\.?\s+|sra\.?\s+|senhora?\s+)?(?P<nome>.{3,120}?)" + _FIM_NOME,
    r"em\s+que\s+(?:[eé]|s[aã]o)\s+outorgantes?\s*:?\s*(?:o\s+|a\s+)?(?:sr\.?\s+|sra\.?\s+)?(?P<nome>.{3,120}?)" + _FIM_NOME,
    r"instrumento\s+particular(?:\s+de\s+procura[cç][aã]o)?\s*,?\s*(?:eu\s*,?\s*)?(?P<nome>.{3,120}?)" + _FIM_NOME,
    r"(?:^|[.\s])EU\s*,\s*(?P<nome>.{3,120}?)" + _FIM_NOME,
]
_MINUSCULAS = {"da", "de", "do", "das", "dos", "e", "di", "du", "del", "la"}
_NAO_NOME = {"OUTORGANTE", "OUTORGADO", "ABAIXO", "ASSINADO", "PRESENTE", "INSTRUMENTO",
             "PROCURACAO", "PARTICULAR", "PUBLICA", "NOMEIA", "CONSTITUI", "SENHOR", "SENHORA",
             "BASTANTE", "PODERES", "VEICULO", "TABELIAO", "ESCREVENTE"}


def _formatar_nome(nome):
    palavras = []
    for i, p in enumerate(nome.split()):
        baixa = p.lower()
        if i > 0 and baixa in _MINUSCULAS:
            palavras.append(baixa)
        else:
            # Maiuscula em cada parte de nomes compostos: Ana-Maria, D'Ávila
            palavras.append("-".join("'".join(y[:1].upper() + y[1:].lower() for y in x.split("'"))
                                     for x in p.split("-")))
    return " ".join(palavras)


def _nome_valido(nome):
    palavras = nome.split()
    if not 2 <= len(palavras) <= 12:
        return False
    if not re.fullmatch(r"[A-Za-zÀ-ÿ' .\-]+", nome):
        return False
    if any(_sem_acento(p).upper().strip(".") in _NAO_NOME for p in palavras):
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


# Tipo da folha

def analisar_folha(imagem):
    """
    Indica se o fundo da folha parece papel de seguranca (fundo colorido ou com
    desenho fino), usado nos traslados de escritura publica. Indicio fraco: um
    scan em preto e branco ou muito claro apaga o fundo.
    Retorna {"papel_seguranca": bool, "cor": float, "textura": float}.
    """
    from PIL import ImageFilter, ImageStat
    img = imagem.convert("RGB")
    img.thumbnail((700, 700))
    cinza = img.convert("L")
    # Fundo: pixels claros longe da tinta (a tinta e "engordada" e excluida)
    tinta = cinza.filter(ImageFilter.MinFilter(5))
    fundo = tinta.point(lambda v: 255 if v > 165 else 0)
    if not fundo.getbbox():
        return {"papel_seguranca": False, "cor": 0.0, "textura": 0.0}
    w, h = img.size
    caixa = (int(w * 0.04), int(h * 0.04), int(w * 0.96), int(h * 0.96))   # ignora bordas do scanner
    sat = img.convert("HSV").split()[1].crop(caixa)
    fundo_c = fundo.crop(caixa)
    cor = ImageStat.Stat(sat, fundo_c).mean[0]
    textura = ImageStat.Stat(cinza.crop(caixa), fundo_c).stddev[0]
    # Papel de seguranca: fundo com desenho (textura). Cor sozinha nao basta:
    # folha amarelada ou envelhecida tem fundo colorido, mas liso.
    seguranca = textura > 4.5 or (cor > 10 and textura > 2.5)
    return {"papel_seguranca": seguranca, "cor": round(cor, 1), "textura": round(textura, 1)}


def analisar_documento(caminho):
    """Analisa a folha da primeira pagina do arquivo (PDF ou imagem). None se nao der."""
    try:
        from PIL import Image
        if caminho.lower().endswith(".pdf"):
            import pypdfium2 as pdfium
            doc = pdfium.PdfDocument(caminho)
            try:
                img = doc[0].render(scale=60 / 72).to_pil()
            finally:
                doc.close()
        else:
            with Image.open(caminho) as im:
                img = im.convert("RGB")
        return analisar_folha(img)
    except Exception:
        return None


@dataclass
class Analise:
    tipo: str = INDEFINIDO
    veiculo: bool = False
    placa: str = None
    outorgante: str = None
    pontos: dict = field(default_factory=dict)
    placas: list = field(default_factory=list)
    indicios: list = field(default_factory=list)   # (peso, descricao, lado)

    def nome_base(self, agora=None):
        """Nome do arquivo sem extensao e se precisa de revisao."""
        if self.tipo == PUBLICA and self.outorgante:
            return NOME_PUBLICA.format(outorgante=self.outorgante), False
        if self.tipo != PUBLICA and self.veiculo and not self.placas:
            pass   # veiculo sem placa legivel: vai para revisao em vez de nome incompleto
        elif self.tipo != PUBLICA and self.veiculo and self.placas:
            if len(self.placas) > 1:
                lista = ", ".join(self.placas[:-1]) + " e " + self.placas[-1]
                return NOME_VEICULOS.format(placas=lista), False
            return NOME_VEICULO.format(placa=self.placas[0]), False
        elif self.tipo == PARTICULAR and self.outorgante:
            return NOME_PARTICULAR.format(outorgante=self.outorgante), False
        data = time.strftime("%Y-%m-%d %H%M%S", time.localtime(agora))
        return NOME_REVISAR.format(data=data), True

    def motivo(self):
        if self.tipo == PUBLICA and not self.outorgante:
            return "Pública, mas o nome do outorgante não foi encontrado."
        if self.veiculo and not self.placas and self.tipo != PUBLICA:
            return "Procuração de veículo, mas a placa não foi encontrada."
        if self.tipo == INDEFINIDO:
            return "Não foi possível identificar se é pública ou particular."
        if self.tipo == PARTICULAR and not self.outorgante:
            return "Particular, mas o nome do outorgante não foi encontrado."
        return ""

    def principais_indicios(self, n=4):
        lado = "pub" if self.tipo == PUBLICA else "part" if self.tipo == PARTICULAR else None
        escolhidos = sorted((i for i in self.indicios if lado is None or i[2] == lado),
                            key=lambda i: -i[0])
        return [d for _, d, _ in escolhidos[:n]]


def classificar(texto, folha=None):
    """
    Classifica a procuracao. folha: resultado de analisar_folha (opcional),
    usado como indicio de papel de seguranca.
    """
    original = texto
    texto = _preparar(texto)
    norm = _sem_acento(texto).upper()
    for neg in _NEGACOES:
        norm_contagem = neg.sub(" ", norm) if neg.search(norm) else norm
        norm = norm_contagem
    corpo, n_carimbos = _separar_carimbos(norm)

    ind_pub, ind_part = [], []
    pub = _pontuar(corpo, _PUBLICA, ind_pub)
    part = _pontuar(norm, _PARTICULAR, ind_part)
    if n_carimbos:
        part += 5
        ind_part.append((5, "reconhecimento de firma"))
    if _cabecalho_tabelionato(original):
        pub += 3
        ind_pub.append((3, "cabeçalho do tabelionato"))
    if folha and folha.get("papel_seguranca"):
        pub += 2
        ind_pub.append((2, "papel de segurança"))

    diferenca = pub - part
    if pub >= 5 and diferenca >= 3:
        tipo = PUBLICA
    elif part >= 3 and diferenca <= -2:
        tipo = PARTICULAR
    elif "PROCURA" in norm and pub <= 2:
        tipo = PARTICULAR      # procuracao simples, sem marcas de escritura publica
    else:
        tipo = INDEFINIDO

    vei = sum(peso for padrao, peso in _VEICULO if padrao.search(norm))
    placas = encontrar_placas(norm, documento_de_veiculo=vei >= 3)
    indicios = [(p, d, "pub") for p, d in ind_pub] + [(p, d, "part") for p, d in ind_part]
    return Analise(
        tipo=tipo,
        veiculo=vei >= 3 or (vei >= 2 and bool(placas)),
        placa=placas[0] if placas else None,
        placas=placas,
        outorgante=encontrar_outorgante(texto),
        pontos={"publica": pub, "particular": part, "veiculo": vei},
        indicios=indicios,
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
        r.analise = classificar(texto, folha=analisar_documento(caminho))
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
    indicios = analise.principais_indicios(3)
    if indicios:
        partes[0] += f" ({', '.join(indicios)})"
    if analise.veiculo:
        partes.append("veículo")
    placas = getattr(analise, "placas", None) or ([analise.placa] if analise.placa else [])
    if placas:
        partes.append(("placas " if len(placas) > 1 else "placa ") + ", ".join(placas))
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
    pasta e fila de processamento.
    """
    SECAO = "_procuracoes"

    def __init__(self, ao_resultado=None, extrair=None):
        from .config import carregar_secao
        self.processador = ProcessadorProcuracoes(ao_resultado, extrair)
        cfg = carregar_secao(self.SECAO)
        self.pasta = cfg.get("pasta", "") if os.path.isdir(cfg.get("pasta", "")) else ""

    @property
    def ocupado(self):
        with self.processador._lock:
            return len(self.processador._pendentes)

    def pasta_valida(self):
        return self.pasta if self.pasta and os.path.isdir(self.pasta) else None

    def definir_pasta(self, pasta):
        from .config import salvar_secao
        self.pasta = pasta
        salvar_secao(self.SECAO, {"pasta": pasta})

    def processar_pendentes(self):
        """Envia para a fila os arquivos da pasta que ainda nao foram nomeados."""
        pasta = self.pasta_valida()
        if not pasta:
            return 0
        return sum(1 for p in pendentes_na_pasta(pasta) if self.processador.enfileirar(p))
