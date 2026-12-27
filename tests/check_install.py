"""Used by the automatic tests: did the installer start localgrab, did the uninstaller remove it?

python tests/check_install.py running | gone
"""
import json
import os
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))
import localgrab  # noqa: E402


def version():
    origin = "chrome-extension://" + min(localgrab.EXTENSION_IDS)
    ask = urllib.request.Request(f"http://127.0.0.1:{localgrab.PORT}/ping", b"{}",
                                 {"Origin": origin, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(ask, timeout=5) as reply:
            return json.load(reply)["version"]
    except OSError:
        return None


wanted = localgrab.VERSION if sys.argv[1] == "running" else None
for _ in range(60):
    if version() == wanted:
        break
    time.sleep(0.5)
else:
    sys.exit(f"expected {wanted}, got {version()}")
if wanted is None:
    left = [p for p in (os.path.join(ROOT, ".venv"), localgrab.data_dir()) if os.path.exists(p)]
    if left:
        sys.exit(f"still there: {left}")
print("ok")
