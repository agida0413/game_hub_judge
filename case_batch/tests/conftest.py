"""공용 시험 설정 — CI(Jenkins)에는 pytest-asyncio 가 없다 (2026-11-22 빌드 #83 실패).
플러그인이 없으면 async 시험 함수를 asyncio.run 으로 직접 돌린다. 플러그인이 있으면 그쪽에 맡긴다."""
import asyncio
import inspect

import pytest


def pytest_configure(config):
    config.addinivalue_line("markers", "asyncio: async 시험 (pytest-asyncio 가 없으면 conftest 가 asyncio.run 으로 실행)")


@pytest.hookimpl(tryfirst=True)
def pytest_pyfunc_call(pyfuncitem):
    if pyfuncitem.config.pluginmanager.hasplugin("asyncio"):
        return None
    fn = pyfuncitem.obj
    if not inspect.iscoroutinefunction(fn):
        return None
    args = {name: pyfuncitem.funcargs[name] for name in pyfuncitem._fixtureinfo.argnames}
    asyncio.run(fn(**args))
    return True
