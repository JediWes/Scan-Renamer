"""
Extracao de texto de documentos escaneados.

Ordem de tentativa:
1. Camada de texto do PDF (PDF digital ou ja pesquisavel): instantaneo.
2. OCR do proprio Windows 10/11 (Windows.Media.Ocr), sem instalar nada.
3. Tesseract, se estiver instalado (reserva).
Nada sai do computador: todo o processamento e local.
"""
import os
import shutil
import subprocess
import tempfile

MIN_CARACTERES = 80      # abaixo disso a camada de texto do PDF e considerada vazia
PAGINAS_MAX = 3          # procuracoes trazem os dados nas primeiras paginas
DPI_OCR = 300

ORIGEM_PDF = "texto do PDF"
ORIGEM_WINDOWS = "OCR do Windows"
ORIGEM_TESSERACT = "Tesseract"


class SemOCR(Exception):
    """Nenhum mecanismo de OCR disponivel."""


def _texto_do_pdf(caminho, paginas):
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(caminho)
    try:
        partes = []
        for i in range(min(paginas, len(doc))):
            tp = doc[i].get_textpage()
            partes.append(tp.get_text_range())
            tp.close()
        return "\n".join(partes)
    finally:
        doc.close()


def _imagens(caminho, paginas, pasta_tmp):
    """Gera PNGs das primeiras paginas (PDF renderizado ou imagem convertida)."""
    from PIL import Image
    saida = []
    if caminho.lower().endswith(".pdf"):
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(caminho)
        try:
            for i in range(min(paginas, len(doc))):
                img = doc[i].render(scale=DPI_OCR / 72).to_pil().convert("L")
                p = os.path.join(pasta_tmp, f"pag{i + 1}.png")
                img.save(p)
                saida.append(p)
        finally:
            doc.close()
    else:
        with Image.open(caminho) as im:
            n = getattr(im, "n_frames", 1)
            for i in range(min(paginas, n)):
                im.seek(i)
                p = os.path.join(pasta_tmp, f"pag{i + 1}.png")
                im.convert("L").save(p)
                saida.append(p)
    return saida


_SCRIPT_OCR_WINDOWS = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
# Tipos do Windows Runtime usados abaixo. Cada um carregado separadamente:
# o nome do "assembly" de alguns tipos varia entre versoes do Windows.
try { $null = [Windows.Foundation.IAsyncOperation`1, Windows.Foundation, ContentType=WindowsRuntime] } catch {}
try { $null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime] } catch {}
try { $null = [Windows.Storage.FileAccessMode, Windows.Storage, ContentType=WindowsRuntime] } catch {}
try { $null = [Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime] } catch {}
try { $null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType=WindowsRuntime] } catch {}
try { $null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics, ContentType=WindowsRuntime] } catch {}
try { $null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Foundation, ContentType=WindowsRuntime] } catch {}
try { $null = [Windows.Graphics.Imaging.BitmapPixelFormat, Windows.Graphics, ContentType=WindowsRuntime] } catch {}
try { $null = [Windows.Graphics.Imaging.BitmapAlphaMode, Windows.Graphics, ContentType=WindowsRuntime] } catch {}
try { $null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] } catch {}
try { $null = [Windows.Media.Ocr.OcrEngine, Windows.Media, ContentType=WindowsRuntime] } catch {}
try { $null = [Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime] } catch {}
try { $null = [Windows.Media.Ocr.OcrResult, Windows.Media, ContentType=WindowsRuntime] } catch {}
try { $null = [Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime] } catch {}
try { $null = [Windows.Globalization.Language, Windows.Foundation, ContentType=WindowsRuntime] } catch {}

$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Aguardar($op, $tipo) {
    $t = $asTask.MakeGenericMethod($tipo).Invoke($null, @($op))
    $t.Wait(-1) | Out-Null
    $t.Result
}

# Motor de OCR: portugues do Brasil; se nao der, os idiomas do usuario no Windows
$motor = $null
try {
    $idioma = New-Object Windows.Globalization.Language 'pt-BR'
    $motor = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($idioma)
} catch {}
if ($null -eq $motor) {
    try { $motor = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() } catch {}
}
if ($null -eq $motor) {
    throw 'OCR do Windows indisponivel. Instale o idioma Portugues (Brasil) em Configuracoes > Hora e idioma > Idioma.'
}

$saida = @()
foreach ($caminho in @(__ARQUIVOS__)) {
    $arq = Aguardar ([Windows.Storage.StorageFile]::GetFileFromPathAsync($caminho)) ([Windows.Storage.StorageFile])
    $fluxo = Aguardar ($arq.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $dec = Aguardar ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($fluxo)) ([Windows.Graphics.Imaging.BitmapDecoder])
    # Bgra8 e um dos formatos que o OCR sempre aceita
    $bmp = Aguardar ($dec.GetSoftwareBitmapAsync([Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8,
                     [Windows.Graphics.Imaging.BitmapAlphaMode]::Premultiplied)) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $res = Aguardar ($motor.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
    foreach ($linha in $res.Lines) { $saida += $linha.Text }
    $fluxo.Dispose()
}
$saida -join "`n"
"""


def _ocr_windows(imagens):
    if os.name != "nt":
        raise SemOCR("OCR do Windows disponivel apenas no Windows.")
    from .scanner import _ps
    lista = ", ".join("'" + p.replace("'", "''") + "'" for p in imagens)
    out, err = _ps(_SCRIPT_OCR_WINDOWS.replace("__ARQUIVOS__", lista), timeout=180)
    if err and not out:
        ultima = err.strip().splitlines()[-1] if err.strip() else "falha desconhecida"
        raise SemOCR(f"OCR do Windows: {ultima}")
    return out


def _executavel_tesseract():
    exe = shutil.which("tesseract")
    if exe:
        return exe
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")):
        p = os.path.join(base, "Tesseract-OCR", "tesseract.exe")
        if os.path.exists(p):
            return p
    return None


def _ocr_tesseract(imagens):
    exe = _executavel_tesseract()
    if not exe:
        raise SemOCR("Tesseract (opcional) não instalado")
    extra = {}
    if os.name == "nt":
        extra["creationflags"] = subprocess.CREATE_NO_WINDOW
    partes = []
    for p in imagens:
        r = subprocess.run([exe, p, "stdout", "-l", "por", "--psm", "3"],
                           capture_output=True, timeout=180, **extra)
        if r.returncode != 0:
            raise SemOCR(r.stderr.decode("utf-8", "replace").strip()[:200] or "Falha no Tesseract.")
        partes.append(r.stdout.decode("utf-8", "replace"))
    return "\n".join(partes)


def extrair_texto(caminho, paginas=PAGINAS_MAX):
    """Retorna (texto, origem). Lanca SemOCR se nao houver como ler o documento."""
    if caminho.lower().endswith(".pdf"):
        try:
            texto = _texto_do_pdf(caminho, paginas)
            if len(texto.strip()) >= MIN_CARACTERES:
                return texto, ORIGEM_PDF
        except Exception:
            pass
    pasta_tmp = tempfile.mkdtemp(prefix="ocr_")
    try:
        imagens = _imagens(caminho, paginas, pasta_tmp)
        if not imagens:
            raise SemOCR("Documento sem paginas.")
        erros = []
        leu_vazio = None
        for origem, funcao in ((ORIGEM_WINDOWS, _ocr_windows), (ORIGEM_TESSERACT, _ocr_tesseract)):
            try:
                texto = funcao(imagens)
                if texto.strip():
                    return texto, origem
                leu_vazio = leu_vazio or origem
            except SemOCR as e:
                erros.append(str(e))
            except Exception as e:
                erros.append(f"{origem}: {e}")
        if leu_vazio:
            # O leitor funcionou, mas a pagina nao tem texto legivel: vai para revisao
            return "", leu_vazio
        raise SemOCR("; ".join(erros) or "Nenhum texto reconhecido.")
    finally:
        shutil.rmtree(pasta_tmp, ignore_errors=True)


TEXTO_TESTE = "PROCURAÇÃO PÚBLICA TESTE DE LEITURA 2026"


def testar_leitura():
    """
    Gera uma imagem com um texto conhecido e tenta le-la pelos mesmos meios
    usados nas procuracoes. Retorna (ok, origem, mensagem).
    """
    from PIL import Image, ImageDraw, ImageFont
    pasta_tmp = tempfile.mkdtemp(prefix="ocr_teste_")
    try:
        try:
            from .config import BASE_DIR
            fonte = ImageFont.truetype(os.path.join(BASE_DIR, "assets", "fonts",
                                                    "IBMPlexSans-SemiBold.ttf"), 64)
        except OSError:
            fonte = ImageFont.load_default()
        img = Image.new("L", (2000, 400), 250)
        ImageDraw.Draw(img).text((80, 150), TEXTO_TESTE, font=fonte, fill=20)
        caminho = os.path.join(pasta_tmp, "teste.png")
        img.save(caminho)
        try:
            texto, origem = extrair_texto(caminho, paginas=1)
        except SemOCR as e:
            return False, "", str(e)
        lido = " ".join(texto.split())
        if "TESTE" in lido.upper() and "LEITURA" in lido.upper():
            return True, origem, f"Leitura funcionando ({origem})."
        return False, origem, f"{origem} respondeu, mas leu: “{lido[:80] or 'nada'}”."
    finally:
        shutil.rmtree(pasta_tmp, ignore_errors=True)
