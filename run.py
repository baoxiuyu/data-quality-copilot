#!/usr/bin/env python3
"""Zero-install-from-source entry point (after installing the Python dependencies).

Usage:
    python run.py -i data/shipments_raw.csv -o reports/my_first_run --llm offline
    python run.py serve                       # local browser workbench (upload / paste a table)

It puts ./src on sys.path and calls data_quality_copilot.cli.main, so you can
run the toolkit without `pip install -e .`. Install dependencies first:
    python -m pip install -r requirements.txt
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

if __name__ == "__main__":
    if sys.argv[1:2] in (["serve"], ["web"], ["ui"]):
        from data_quality_copilot.webui import main
        raise SystemExit(main(sys.argv[2:]))
    from data_quality_copilot.cli import main
    raise SystemExit(main())
