import os
import sys
from pathlib import Path
f=Path(sys.argv[1]) if len(sys.argv)>1 else Path(os.environ.get("ROUTE_DIR","build/fast"))/"activity.vcd"
lines=f.read_text().splitlines()
t0=next(int(x[1:]) for x in lines if x.startswith('#') and x[1:].isdigit())
f.write_text('\n'.join('#'+str(int(x[1:])-t0) if x.startswith('#') and x[1:].isdigit() else x for x in lines)+'\n')
