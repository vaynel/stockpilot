"""Strategy modules. This folder holds what they share and the strategy put together from factors.

The rules of the investor's own strategies are not in the repository. They are modules in a folder of the server,
STOCKPILOT_STRATEGY_DIR, which is laid over this package: app.strategy.<name> finds them there. Without the folder the
server runs with no strategy of its own.
"""
import importlib
import os
import pkgutil

PRIVATE_DIR = os.environ.get("STOCKPILOT_STRATEGY_DIR", "/srv/stockpilot-strategies")
if os.path.isdir(PRIVATE_DIR):
    __path__.append(PRIVATE_DIR)


def private_modules() -> list:
    """The strategy modules of the private folder, by name. A module that can not be imported raises: a strategy must not go missing silently."""
    if not os.path.isdir(PRIVATE_DIR):
        return []
    names = sorted(m.name for m in pkgutil.iter_modules([PRIVATE_DIR]) if not m.ispkg)
    return [m for m in (importlib.import_module(f"{__name__}.{name}") for name in names) if hasattr(m, "KEY")]


def private_conditions() -> list:
    """Factors that the private folder adds to the catalog."""
    if not os.path.exists(os.path.join(PRIVATE_DIR, "conditions.py")):
        return []
    return importlib.import_module(f"{__name__}.conditions").CONDITIONS


def myfin_screens() -> tuple[dict, dict]:
    """How the screens describe the rules that came from MyFin, by rule key, and the strategy that runs a rule here under another name."""
    if not os.path.exists(os.path.join(PRIVATE_DIR, "myfin_screen.py")):
        return {}, {}
    module = importlib.import_module(f"{__name__}.myfin_screen")
    return module.SCREEN, module.MOVED
