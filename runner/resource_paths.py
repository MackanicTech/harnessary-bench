"""Resolve the same logical resources in a checkout and an installed wheel."""
from pathlib import Path
from importlib import resources
import json
RUNNER_DIR=Path(__file__).resolve().parent
ROOT=RUNNER_DIR.parent
REGISTRY_DIR=ROOT/("_registry" if RUNNER_DIR.name=="_runner" else "registry")

def registry_text(name):
    """Read a pinned registry in a checkout, wheel, or the public zipapp.

    The filename comes from the bundled adapters, never user input. Zip resources
    are read directly: the portable kit does not extract or execute user files.
    """
    if name not in ("bench-release.json", "chat-smoke-v1.json", "tool-smoke-v1.json", "benchmark-suite-v1.json", "benchmark-depths-v1.json", "suite-workloads-v1.json", "suite-upstream-v1.json", "paired-v3.json", "ranked-v2.json", "ranked-v3.json", "arc-v1.json"):
        raise ValueError("Unknown portable registry")
    path = REGISTRY_DIR / name
    if path.is_file():
        return path.read_text(encoding="utf-8")
    package = "harnessary._registry" if RUNNER_DIR.name == "_runner" else "registry"
    return resources.files(package).joinpath(name).read_text(encoding="utf-8")


def bench_release():
    """Distribution identities, independent of the protocol in a saved run."""
    return json.loads(registry_text("bench-release.json"))
