import os
import subprocess
import sys
from pathlib import Path

from parsetrail.core.english_stopwords import ENGLISH_STOP_WORDS


def test_bundled_stopwords_are_stable_and_need_no_corpus() -> None:
    assert len(ENGLISH_STOP_WORDS) == 178


def test_importing_every_client_module_attempts_no_network(tmp_path: Path) -> None:
    client_root = Path(__file__).parents[1]
    code = """
import importlib
import pkgutil
import socket
import urllib.request

calls = []
def deny(*args, **kwargs):
    calls.append((args, kwargs))
    raise AssertionError("network access during module import")

socket.create_connection = deny
socket.getaddrinfo = deny
socket.socket.connect = deny
urllib.request.urlopen = deny

import requests
requests.sessions.Session.request = deny

import parsetrail
for module in pkgutil.walk_packages(parsetrail.__path__, parsetrail.__name__ + "."):
    # Alembic executes this script only with its explicit transaction context;
    # forward-migration tests exercise that owned entry separately.
    if module.name == "parsetrail.core.v2_migrations.env":
        continue
    importlib.import_module(module.name)

if calls:
    raise AssertionError(f"network functions were called {len(calls)} time(s)")
print("offline imports ok")
"""
    env = os.environ.copy()
    env.update(
        {
            "HOME": str(tmp_path),
            "USERPROFILE": str(tmp_path),
            "QT_QPA_PLATFORM": "offscreen",
        }
    )

    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=client_root,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "offline imports ok" in result.stdout
