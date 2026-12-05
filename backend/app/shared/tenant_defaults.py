"""Tenant defaults seeded ahead of a read-only preview (PRT-032; the coordinator's ruling).

Some modules create a tenant's default rows on first read (settings, built-in types, the default
desk, a record type's configuration). A preview's transactions cannot write (D-143), so the
preview start, the admin's own writable request, runs every registered seeder once, before the
handoff is issued; during the preview those reads then find their rows and only read.

Lane B's conditions: a seeder is idempotent and writes tenant defaults only, never a person's
data; modules register at import (so every process agrees); a seeder that fails fails the start
(no half-seeded preview). The preview walk test is the backstop: a module that seeds lazily and
is not registered fails it.
"""

from collections.abc import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

TenantSeeder = Callable[[AsyncSession], Awaitable[None]]

_SEEDERS: dict[str, TenantSeeder] = {}


def register(module: str, seeder: TenantSeeder) -> None:
    """Add `module`'s seeder (once per module; registering the same one again changes nothing)."""
    known = _SEEDERS.get(module)
    if known is not None and known is not seeder:
        msg = f"{module} already registered another tenant seeder"
        raise ValueError(msg)
    _SEEDERS[module] = seeder


def registered() -> tuple[str, ...]:
    """The modules with a seeder, in the order they run."""
    return tuple(sorted(_SEEDERS))


async def seed_all(session: AsyncSession) -> None:
    """Run every seeder in `session` (a tenant session that may write), by module name."""
    for module in registered():
        await _SEEDERS[module](session)
