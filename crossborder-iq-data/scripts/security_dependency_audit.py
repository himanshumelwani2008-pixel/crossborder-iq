#!/usr/bin/env python3
"""Optional dependency audit wrapper. Requires `pip install pip-audit` and network access."""
import importlib.util, subprocess, sys
from pathlib import Path
def main():
    if importlib.util.find_spec("pip_audit") is None:
        print("BLOCKED: pip-audit is not installed. Install with: python -m pip install pip-audit")
        return 2
    return subprocess.call([sys.executable,"-m","pip_audit","-r","requirements.txt","--strict"],cwd=Path(__file__).resolve().parents[1])
if __name__=="__main__":sys.exit(main())
