"""
구조 규칙 검사 — 모드 분리가 무너지지 않게 (코드를 고칠 때마다 자동으로 확인)

  1) 공용 계층(platform · judging · llm · catalog · core · domain · api)은 app.modes 를 import 하지 않는다
  2) 모드끼리 서로 import 하지 않는다 (single ↛ multi, multi ↛ single)
  3) 모드를 아는 곳은 조립하는 main.py 뿐
  4) 등록된 모드는 GameMode 를 구현하고, 다른 모드와 API 경로가 겹치지 않는다
"""
import ast
from pathlib import Path

from app.platform.mode import GameMode

APP = Path(__file__).resolve().parents[1] / "app"
SHARED = ("platform", "judging", "llm", "catalog", "core", "domain", "api")


def _imports(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            yield node.module
        elif isinstance(node, ast.Import):
            for a in node.names:
                yield a.name


def _files(sub: str):
    return [p for p in (APP / sub).rglob("*.py") if "__pycache__" not in p.parts]


def test_shared_layers_do_not_import_modes():
    bad = [f"{p.relative_to(APP)} → {m}" for sub in SHARED for p in _files(sub)
           for m in _imports(p) if m.startswith("app.modes")]
    assert not bad, "공용 계층이 모드를 import 함:\n" + "\n".join(bad)


def test_modes_do_not_import_each_other():
    modes = [d.name for d in (APP / "modes").iterdir() if d.is_dir() and not d.name.startswith("__")]
    bad = []
    for mode in modes:
        for p in _files(f"modes/{mode}"):
            for m in _imports(p):
                if m.startswith("app.modes.") and m.split(".")[2] != mode:
                    bad.append(f"{p.relative_to(APP)} → {m}")
    assert not bad, "모드끼리 import 함:\n" + "\n".join(bad)


def test_only_main_assembles_modes():
    outside = [p for p in APP.glob("*.py") if p.name not in ("main.py", "__init__.py")]
    bad = [f"{p.name} → {m}" for p in outside for m in _imports(p) if m.startswith("app.modes")]
    assert not bad


def test_registered_modes_implement_interface_and_have_distinct_routes():
    from tests.test_game import make_client
    client = make_client()
    modes = client.app.state.modes
    assert "single" in modes and all(isinstance(m, GameMode) for m in modes.values())
    seen = {}
    for name, m in modes.items():
        for r in m.router().routes:
            key = (tuple(sorted(getattr(r, "methods", []) or [])), r.path)
            assert key not in seen, f"API 경로 충돌: {key} ({seen.get(key)} · {name})"
            seen[key] = name
    health = client.get("/api/health").json()
    assert health["modes"]["single"]["judge"] in ("rule", "fake", "gemini", "anthropic")


def test_multi_skeleton_plugs_in_without_touching_single():
    """멀티플레이 뼈대를 등록해도 싱글플레이 API 와 충돌 없이 함께 뜬다 (등록 방식 검증)"""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.modes.multi.mode import MultiMode
    from tests.test_game import make_client
    single_app = make_client().app
    multi = MultiMode(single_app.state.modes["single"].ctx)
    app = FastAPI()
    for m in (single_app.state.modes["single"], multi):
        app.include_router(m.router(), prefix="/api")
    client = TestClient(app)
    assert client.get("/api/multi/status").json()["available"] is True
    assert client.get("/api/leaderboard").status_code == 404   # 명예의 전당 폐기 — 랭크는 인증 서비스
