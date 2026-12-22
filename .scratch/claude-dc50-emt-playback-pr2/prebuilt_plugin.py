import os, pathlib, pytest
_real = pytest.TempPathFactory.mktemp
def mktemp(self, basename, numbered=True):
    return pathlib.Path(os.environ["PREBUILT"]) if basename == "built" else _real(self, basename, numbered)
pytest.TempPathFactory.mktemp = mktemp
