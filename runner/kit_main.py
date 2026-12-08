"""The public zipapp entry point. Only bundled code is imported."""
import sys

if sys.version_info < (3, 10):
    raise SystemExit("Harnessary needs Python 3.10 or newer. Nothing was run.")

# Use the executing archive, not the working directory or a user-supplied module.
# Existing checkout/wheel adapters use local absolute imports; this preserves them.
sys.path.insert(0, sys.argv[0] + "/runner")
if len(sys.argv) > 1 and sys.argv[1].startswith("suite-"):
    from benchmark_suite import main
else:
    from portable_kit import main

raise SystemExit(main())
