"""Integrations module (architecture.md §6.1): connections to systems outside SupportX.

WP-024 starts it with support mailboxes: reading mail over IMAP, Microsoft Graph or the Gmail
API, turning it into incidents and replies, and the mail page. Outgoing mail stays
in the one sender, `app.shared.mail` (D-089). WP-040 adds the connector catalogue, which lists
every module's connectors through `app.shared.connectors`.

Public interface for other modules: the connector secrets store (`store_connector_secret`,
`read_connector_secret`, `forget_connector_secrets`, `connector_secret_info`; WP-053 S6, for
monitoring_integrations' MonetX token).
"""

from fastapi import FastAPI

from app.core.authorization import PermissionSpec
from app.core.database import Database
from app.core.modules import ModuleSpec
from app.modules.integrations.api.block_rules import router as block_rules_router
from app.modules.integrations.api.catalogue import catalogue_router
from app.modules.integrations.api.connector_settings import router as connector_settings_router
from app.modules.integrations.api.directories import router as directories_router
from app.modules.integrations.api.ldap_directories import router as ldap_directories_router
from app.modules.integrations.api.routes import oauth_router, router
from app.modules.integrations.api.trusted_certificates import router as trusted_certificates_router
from app.modules.integrations.events import EVENTS
from app.modules.integrations.infra import models  # noqa: F401 - tables known to Alembic
from app.modules.integrations.service import (
    catalogue,
    connector_notifications,
    directories,
    notifications,
    person_data,
    person_mentions,
    runs,
)
from app.modules.integrations.service import trusted_certificates as _trust
from app.modules.integrations.service import trusted_certificates as trusted_certificate_store
from app.modules.integrations.service.catalogue import register_set_up_permission
from app.modules.integrations.service.directory_sync import sync_schedule
from app.modules.integrations.service.fetching import fetch_schedule
from app.modules.integrations.service.ldap_directories import LDAP_FEDERATION_APPLY
from app.modules.integrations.service.ldap_people import ldap_people_schedule
from app.modules.integrations.service.mailboxes import LEGACY_MANAGE, MANAGE
from app.modules.integrations.service.realtime import ROUTES
from app.modules.integrations.service.secret_store import (
    EXTERNAL_OWNER_KINDS,
    ConnectorSecretInfo,
    connector_secret_info,
    forget_connector_secrets,
    read_connector_secret,
    store_connector_secret,
)
from app.shared.connectors.ports import ConnectorCategory
from app.shared.schedules import ScheduleSpec
from app.shared.tenants import Keep

# Read-only licences (ADR-055, D-201): what this module keeps running.
_KEEP_DIRECTORY = Keep("D-201: directory sync keeps sign-in and leavers right")

notifications.register()  # mail admins hear about failing mailboxes (WP-024 session 2)
catalogue.register()  # mailboxes are the catalogue's first connectors (WP-040)
catalogue.register_directories()  # directory sync (WP-040 session 2)
directories.register_mapping_source()  # a group mapping's directory source (WP-057 S5c)
connector_notifications.register()  # failing and recovered connectors (WP-040)

# Integrations' slice of a person's erasure (ADR-052): at import.
person_data.register()
person_mentions.register()


async def _check_set_up_overrides(app: FastAPI) -> None:
    """A set-up override naming no registered right stops start-up (lane A's S6 condition a)."""
    known = frozenset(
        permission.key for spec in app.state.modules.modules for permission in spec.permissions
    )
    unknown = catalogue.unknown_overrides(known)
    if unknown:
        msg = f"connector set-up overrides name unknown rights: {', '.join(unknown)}"
        raise RuntimeError(msg)


def register_trust(database: Database) -> None:
    """Every outbound connection of this process trusts the installation's CAs (D-250).

    The API calls it at start (below); each worker that makes outbound calls calls it too
    (tests/test_trust_registered.py checks they do).
    """
    _trust.register_loader(database)


async def _register_trust(app: FastAPI) -> None:
    database = getattr(app.state, "db", None)
    if database is not None:
        register_trust(database)


module = ModuleSpec(
    on_startup=[_check_set_up_overrides, _register_trust],
    name="integrations",
    routers=[
        router,
        oauth_router,
        catalogue_router,
        directories_router,
        ldap_directories_router,
        connector_settings_router,
        block_rules_router,
        trusted_certificates_router,  # D-250: installation admins only
    ],
    # Tenant admins hold every permission; mailboxes are theirs (and custom roles').
    permissions=(
        PermissionSpec(MANAGE),
        PermissionSpec(LEGACY_MANAGE),  # replaced by MANAGE; kept until the contract step
        # Directory sync (WP-040 session 2). A category gets its key when its first kind comes.
        PermissionSpec(catalogue.manage_permission(ConnectorCategory.IDENTITY)),
        # D-250: the installation's trusted CA certificates (installation admins only).
        PermissionSpec(_trust.MANAGE_TRUST),
        # Technicians see the catalogue read-only (REQ-INT-013 AC1); set-up is per category.
        PermissionSpec(
            catalogue.VIEW, defaults=(("technician", "all"), ("service_desk_manager", "all"))
        ),
    ),
    schedules=[
        ScheduleSpec(
            "integrations__mail_fetch",
            60,
            fetch_schedule,
            when_read_only=Keep("D-201: inbound mail is intake"),
        ),
        ScheduleSpec(
            "integrations__connector_purge",
            86400,
            runs.purge_schedule,
            when_read_only=Keep("D-201: housekeeping keeps running"),
        ),
        # Directory sync: every minute, each connector when due (every 30 minutes, D-118).
        ScheduleSpec(
            "integrations__directory_sync", 60, sync_schedule, when_read_only=_KEEP_DIRECTORY
        ),
        # AD/LDAP: the people Keycloak imported, into SupportX when due (D-118).
        ScheduleSpec(
            "integrations__ldap_people", 60, ldap_people_schedule, when_read_only=_KEEP_DIRECTORY
        ),
    ],
    # AD/LDAP: the consumers worker writes each directory into Keycloak (WP-040, D-118).
    consumers=[LDAP_FEDERATION_APPLY],
    events=EVENTS,
    realtime=ROUTES,
)

__all__ = [
    "EXTERNAL_OWNER_KINDS",
    "ConnectorSecretInfo",
    "connector_secret_info",
    "forget_connector_secrets",
    "module",
    "read_connector_secret",
    "register_set_up_permission",
    "register_trust",
    "store_connector_secret",
    "trusted_certificate_store",
]
