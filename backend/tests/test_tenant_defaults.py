"""The tenant-defaults registry (PRT-032): every lazily seeding module is registered, once."""

import pytest

from app.core.modules import discover_modules
from app.shared import tenant_defaults


def test_the_modules_that_seed_lazily_are_registered() -> None:
    discover_modules()  # imports every module, so each registers
    assert {"knowledge", "organization", "work_items"} <= set(tenant_defaults.registered())


def test_a_module_registers_one_seeder() -> None:
    async def one(_: object) -> None: ...

    async def two(_: object) -> None: ...

    tenant_defaults.register("zz_test", one)
    tenant_defaults.register("zz_test", one)
    with pytest.raises(ValueError, match="another tenant seeder"):
        tenant_defaults.register("zz_test", two)
    tenant_defaults._SEEDERS.pop("zz_test")  # noqa: SLF001 - leave the registry as found
