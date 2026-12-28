"""Run the notebooks outside Colab, without network access and with synthetic data.

This needs the separate environment of ``requirements/colab.lock``; see
docs/development/dependencies.md. It tests the notebooks' code, not Google Colab.
"""

import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
_BLOCK_NETWORK = """import socket
def _refuse(*args, **kwargs):
    raise OSError("network access is blocked in this check")
socket.create_connection = socket.getaddrinfo = _refuse"""


def run(name: str, archive: str) -> str:
    """Execute one notebook in a temporary directory and return its outcome."""
    import os

    import nbformat
    from nbclient import NotebookClient
    from nbclient.exceptions import CellExecutionError

    os.environ.update(QLIB_BIST_KOD=archive, OMP_NUM_THREADS="2")
    notebook = nbformat.read(HERE / name, as_version=4)
    nbformat.validate(notebook)
    notebook.cells.insert(0, nbformat.v4.new_code_cell(_BLOCK_NETWORK))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        client = NotebookClient(notebook, timeout=600, resources={"metadata": {"path": directory}})
        try:
            client.execute()
        except CellExecutionError as error:
            return f"FAILED {name}\n{error}"
    return f"ok {name}"


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: check_notebooks.py PATH_TO_qlib-bist-kod.zip")
    names = sorted(path.name for path in HERE.glob("*.ipynb"))
    with ProcessPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(run, names, [str(Path(sys.argv[1]).resolve())] * len(names)))
    print("\n".join(results))
    sys.exit(any(not result.startswith("ok") for result in results))
