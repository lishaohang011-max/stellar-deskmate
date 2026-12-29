"""The tiny Windows executable invokes this source entry point."""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from deskmate.shim import run

raise SystemExit(run(sys.argv[1:]))
