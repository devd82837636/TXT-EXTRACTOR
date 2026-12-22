import glob
from os.path import basename, dirname, isfile


def _discover():
    files = glob.glob(dirname(__file__) + "/*.py")
    return sorted(
        basename(f)[:-3]
        for f in files
        if isfile(f) and not f.endswith("__init__.py") and not basename(f).startswith("_")
    )


ALL_MODULES = _discover()
__all__ = ALL_MODULES + ["ALL_MODULES"]
