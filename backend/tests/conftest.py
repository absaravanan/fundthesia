"""Pytest helpers shared across backend tests (async tests without a plugin)."""

import asyncio
import inspect


def pytest_pyfunc_call(pyfuncitem):
    test_func = pyfuncitem.obj
    if not asyncio.iscoroutinefunction(test_func):
        return None
    signature = inspect.signature(test_func)
    kwargs = {name: value for name, value in pyfuncitem.funcargs.items() if name in signature.parameters}
    # Cancel and await background graph tasks before closing their loop. Bare
    # loop.close() leaves database pipelines and ContextVar managers to be
    # finalized later in an unrelated test/context.
    asyncio.run(test_func(**kwargs))
    return True
