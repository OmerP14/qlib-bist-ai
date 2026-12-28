"""Prepare uploads for Google Colab: ``python -m qlib_bist.colab --help``."""

import argparse
import sys
from typing import List, Optional

from qlib_bist.config.paths import REPOSITORY_ROOT, RuntimePaths
from qlib_bist.data import DataPermissionError

from .archives import CODE, pack_code, pack_data


def main(arguments: Optional[List[str]] = None, *, paths: RuntimePaths = RuntimePaths()) -> int:
    parser = argparse.ArgumentParser(prog="python -m qlib_bist.colab")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("code", help="pack the modules that the notebooks need")
    data = commands.add_parser("data", help="pack a snapshot; real data needs a permission for cloud processing")
    data.add_argument("name")
    data.add_argument("--permission", help="who allowed processing on Google's servers, and where that is written")
    options = parser.parse_args(arguments)
    if options.command == "code":
        target = paths.colab / "qlib-bist-kod.zip"
        digest = pack_code(REPOSITORY_ROOT, target)
        print(f"{len(CODE)} dosya paketlendi.")
    else:
        target = paths.colab / f"veri-{options.name}.zip"
        try:
            digest = pack_data(paths.snapshots, options.name, target, permission=options.permission)
        except DataPermissionError as error:
            print(f"Paketlenmedi: {error}")
            return 1
    print(f"Dosya: {target}\nSHA-256: {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
