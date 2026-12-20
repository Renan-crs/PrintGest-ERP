__version__ = "0.6.37"
# Pré-release SemVer (https://semver.org §9): o empacotar gera este módulo
# com o sufixo do build (ex.: "-beta.1") antes do PyInstaller e o apaga
# depois. Ausente em dev/release → versão final.
try:
    from printgest._versao_build import SUFIXO as _SUFIXO
except ImportError:  # módulo só existe em builds de pré-release
    _SUFIXO = ""
if _SUFIXO:
    __version__ += _SUFIXO
APP_NAME = "PrintGest ERP"
