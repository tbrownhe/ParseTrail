"""Exercise actual freezer hook selection and offline, lazy text processing."""

import ast
import json
import os
import runpy
import subprocess
import sys
from pathlib import Path

from PyInstaller import HOMEPATH
from PyInstaller.building.build_main import discover_hook_directories
from PyInstaller.depend.analysis import HOOK_PRIORITY_USER_HOOKS, PyiModuleGraph

CLIENT = Path(__file__).resolve().parents[1]
HOOKS = CLIENT / "pyinstaller_hooks"


def test_freezer_selects_application_analysis_and_lazy_runtime_hooks():
    graph = PyiModuleGraph(
        HOMEPATH,
        user_hook_dirs=[(str(HOOKS), HOOK_PRIORITY_USER_HOOKS), *discover_hook_directories()],
    )
    assert Path(graph._hooks["nltk"].hook_filename) == HOOKS / "hook-nltk.py"
    assert graph._available_rthooks["nltk"] == [str(HOOKS / "rthooks" / "pyi_rth_parsetrail_nltk.py")]
    # Runtime override must not import NLTK before the user requests Similar.
    runtime = ast.parse(Path(graph._available_rthooks["nltk"][0]).read_text(encoding="utf-8"))
    assert all(isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant) for item in runtime.body)


def test_analysis_hook_never_collects_user_corpora(tmp_path, monkeypatch):
    corpus = tmp_path / "nltk_data" / "private-corpus"
    corpus.mkdir(parents=True)
    (corpus / "sentinel.txt").write_text("must never be packaged", encoding="utf-8")
    monkeypatch.setenv("NLTK_DATA", str(corpus.parent))
    result = runpy.run_path(str(HOOKS / "hook-nltk.py"))
    assert result["hiddenimports"] == ["nltk.tokenize.regexp"]
    assert len(result["datas"]) == 1
    source, destination = result["datas"][0]
    assert Path(source).name == "VERSION"
    assert destination == "nltk"
    assert not Path(source).is_relative_to(tmp_path)


def test_engine_stays_lazy_and_clusters_with_network_and_corpus_access_refused(tmp_path):
    script = r"""
import json, sys, socket
from parsetrail.core.v2_description_clustering import DescriptionClusterInput, cluster_descriptions
for name in ('nltk', 'numpy', 'scipy', 'sklearn', 'PySide6', 'sqlite3'):
    assert name not in sys.modules, name
def refuse(*args, **kwargs):
    raise AssertionError('Offline description matching accessed network/corpora')
socket.create_connection = refuse
socket.socket.connect = refuse
import nltk
nltk.download = refuse
nltk.data.find = refuse
nltk.data.load = refuse
rows = tuple(DescriptionClusterInput(str(i), f'Juniper Cafe REF:{ref}', 'outlays', frozenset({'expense'}))
             for i, ref in enumerate(('834729105', '274916830')))
result = cluster_descriptions(rows)
assert result.fallback_reason is None, result.fallback_reason
assert len(result.groups) == 1
assert result.groups[0].method == 'similar'
assert set(result.groups[0].member_ids) == {'0', '1'}
print(json.dumps({'offline': True, 'members': len(result.groups[0].member_ids)}))
"""
    env = dict(os.environ, PYTHONPATH=str(CLIENT / "src"), NLTK_DATA=str(tmp_path / "absent-corpora"))
    completed = subprocess.run(
        [sys.executable, "-c", script], env=env, cwd=tmp_path, capture_output=True, text=True, timeout=45
    )
    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout) == {"offline": True, "members": 2}


def test_both_authoritative_builders_use_offline_hooks():
    windows = (CLIENT / "build_client_win64.ps1").read_text(encoding="utf-8")
    macos = (CLIENT / "build_client_macos.sh").read_text(encoding="utf-8")
    assert '--additional-hooks-dir (Join-Path $PSScriptRoot "pyinstaller_hooks")' in windows
    assert '--additional-hooks-dir "${SCRIPT_DIR}/pyinstaller_hooks"' in macos
