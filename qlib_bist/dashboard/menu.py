"""The Turkish start menu of ``panel.cmd``: the daily tasks without any command to remember."""

from typing import Callable, Optional

from qlib_bist.config.defaults import MARKET_DEFAULTS
from qlib_bist.config.paths import RuntimePaths
from qlib_bist.paper_trading.__main__ import main as bot
from qlib_bist.paper_trading.database import ReadOnlyDatabase
from qlib_bist.paper_trading.demo import DATABASE
from qlib_bist.paper_trading.monitoring import started
from qlib_bist.paper_trading.scheduler import is_running

from .jobs import explain
from .process import open_panel
from .theme import NAME

YES = "EVET"
MENU = """
1  Paneli aç (gerçek BIST verisi)
2  Sentetik demoyu aç
3  Sistem durumunu göster
4  Google Colab paketini hazırla
5  Sanal işlem botunu başlat
6  Sanal işlem botunu durdur
0  Çıkış"""


def _confirmed(ask: Callable[[str], str], question: str) -> bool:
    print(question)
    if ask(f"Onaylamak için {YES} yazın: ").strip() == YES:
        return True
    print("Onay verilmedi; hiçbir şey değişmedi.")
    return False


def _start(ask: Callable[[str], str], paths: RuntimePaths) -> None:
    from .actions import start_bot
    from .workspace import MODES, Workspace

    if is_running(paths.paper):
        print("Bot zaten çalışıyor.")
        return
    with ReadOnlyDatabase(paths.paper / DATABASE) as db:
        begun = [market for market in MARKET_DEFAULTS if started(db, market)]
    print(
        f"İzleme başlatılmış pazarlar: {', '.join(begun)}."
        if begun
        else "Hiçbir pazarda sanal izleme başlatılmadı: bot yalnızca veriyi denetler, portföy açmaz ve emir üretmez."
    )
    if _confirmed(ask, "Bot arka planda çalışır; bu pencere kapansa da sürer. Gerçek emir göndermez."):
        start_bot(Workspace(MODES["bist"], paths), print)


def _stop(ask: Callable[[str], str], paths: RuntimePaths) -> None:
    if not is_running(paths.paper):
        print("Bot zaten çalışmıyor.")
    elif _confirmed(ask, "Bot, süren işi bitirip kapanır. Kayıtlar korunur."):
        bot(["durdur"], paths=paths)


def run_menu(ask: Callable[[str], str] = input, paths: Optional[RuntimePaths] = None) -> int:
    """Ask what to do until the user leaves. Nothing starts without a choice."""
    paths = paths or RuntimePaths()
    choices = {
        "": lambda: open_panel("bist"),
        "1": lambda: open_panel("bist"),
        "2": lambda: open_panel("demo"),
        "3": lambda: bot(["durum"], paths=paths),
        "4": lambda: bot(["colab-paketi"], paths=paths),
        "5": lambda: _start(ask, paths),
        "6": lambda: _stop(ask, paths),
    }
    print(f"{NAME}: yalnızca bu bilgisayarda çalışır. Para sanaldır, gerçek emir yoktur.")
    while True:
        print(MENU)
        try:
            chosen = ask("\nSeçiminiz (Enter: paneli aç): ").strip()
            if chosen == "0":
                return 0
            if chosen not in choices:
                print("Listeden bir sayı yazın.")
                continue
            choices[chosen]()
        except (EOFError, KeyboardInterrupt):
            return 0
        except (OSError, ValueError, RuntimeError) as problem:
            print(f"HATA: {explain(problem)}")
