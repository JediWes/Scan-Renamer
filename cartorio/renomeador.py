"""Lista temporaria de caminhos a ignorar (usada ao desfazer e ao descartar)."""
import os
import threading
import time


# Caminhos que devem ser ignorados por alguns segundos
# (ex.: arquivo que acabou de voltar ao nome original ao desfazer).
_ignorados = {}
_ignorados_lock = threading.Lock()


def _chave(caminho):
    return os.path.normcase(os.path.abspath(caminho))


def ignorar_temporariamente(caminho, segundos=10):
    with _ignorados_lock:
        _ignorados[_chave(caminho)] = time.monotonic() + segundos


def _ignorado(caminho):
    agora = time.monotonic()
    with _ignorados_lock:
        for k in [k for k, t in _ignorados.items() if t < agora]:
            del _ignorados[k]
        return _chave(caminho) in _ignorados
