"""Event contracts published by the organization module (WP-016).

Sites and support groups and their memberships: memberships change what users may see
(`site`/`group` scopes), so identity_access consumes the membership events to refresh compiled
permissions. Payloads carry IDs only (architecture.md §8.2).
"""

import uuid
from typing import ClassVar, Literal

from app.shared.events import DomainEvent

UnitKind = Literal["site", "group"]


class SiteChanged(DomainEvent):
    """A site was created, changed, made inactive or removed."""

    event_type: ClassVar[str] = "organization.site.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "site"

    site_id: uuid.UUID
    changed_fields: list[str]


class SupportGroupChanged(DomainEvent):
    """A support group was created, changed, made inactive or removed."""

    event_type: ClassVar[str] = "organization.support_group.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "support_group"

    group_id: uuid.UUID
    changed_fields: list[str]


class DepartmentChanged(DomainEvent):
    """A department was created, changed, made inactive or removed (WP-021)."""

    event_type: ClassVar[str] = "organization.department.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "department"

    department_id: uuid.UUID
    changed_fields: list[str]


class DeskChanged(DomainEvent):
    """A desk was created or changed (WP-021, ESM)."""

    event_type: ClassVar[str] = "organization.desk.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "desk"

    desk_id: uuid.UUID
    changed_fields: list[str]


class MembershipChanged(DomainEvent):
    """A user was added to or removed from a site or support group."""

    event_type: ClassVar[str] = "organization.membership.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "membership"

    kind: UnitKind
    unit_id: uuid.UUID
    user_id: uuid.UUID
    change: Literal["added", "removed"]


class BrandingChanged(DomainEvent):
    """The tenant's branding was saved or reset (WP-017): open screens reload the brand."""

    event_type: ClassVar[str] = "organization.branding.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "tenant_branding"

    version: int
    changed_fields: list[str]


class DomainChanged(DomainEvent):
    """A custom domain was added, checked, given a certificate or removed (WP-017)."""

    event_type: ClassVar[str] = "organization.domain.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "tenant_domain"

    domain_id: uuid.UUID
    change: Literal["added", "verified", "failed", "certificate", "removed"]


class TenantProvisioned(DomainEvent):
    """A tenant is ready for use (WP-031, D-138): modules seed their starting content from it.

    Only the tenant's ID. Whatever creates tenants (tooling today; tenant provisioning later,
    once its identity side is ready) emits it once; consumers stay idempotent per tenant, so a
    retried provisioning never seeds twice.
    """

    event_type: ClassVar[str] = "organization.tenant.provisioned"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "tenant"

    tenant_id: uuid.UUID


class TenantSettingsChanged(DomainEvent):
    """The tenant's instance settings changed (WP-042): defaults and languages refetch."""

    event_type: ClassVar[str] = "organization.tenant_settings.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "tenant_settings"

    version: int
    changed_fields: list[str]


CostCentreChange = Literal["created", "updated", "deleted"]


class CostCentreChanged(DomainEvent):
    """A cost centre was added, changed (code, names, owner, retired) or removed (D-231).

    IDs and changed field names only: pickers and lists showing cost centres refetch them.
    """

    event_type: ClassVar[str] = "organization.cost_centre.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "cost_centre"

    cost_centre_id: uuid.UUID
    action: CostCentreChange
    changed_fields: list[str]


EVENTS: tuple[type[DomainEvent], ...] = (
    CostCentreChanged,
    TenantProvisioned,
    SiteChanged,
    SupportGroupChanged,
    DepartmentChanged,
    DeskChanged,
    MembershipChanged,
    BrandingChanged,
    DomainChanged,
    TenantSettingsChanged,
)
