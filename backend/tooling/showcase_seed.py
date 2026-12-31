"""`make showcase-seed`: Showcase Company, a tenant for demos (D-124 (5)).

Fills the tenant with the slug `showcase` and nothing else: never `demo` (the e2e suite's tenant)
or `other`. Any other slug is refused. D-242: the tenant-specific data sits in a `Profile`, so a
second demo tenant can reuse these steps; `PROFILES` lists the slugs it may fill. Idempotent:
what exists is left alone, what is missing is added, nothing is ever updated or deleted
(CLAUDE.md rule 5h).

1. The tenant, its IT desk and an Enterprise plan, as the migrator (like `make db-seed`).
2. Keycloak: the organization `showcase` and two sign-ins, an admin and a technician, through
   the admin API (the dev realm file lists them for fresh installs, without passwords). Their
   password comes from `SUPPORTX_SHOWCASE_PASSWORD` and is only set when a user is created here.
3. Both are signed in once through the first-sign-in path (`provision_user`), so their records
   and role assignments are exactly what a real first login makes.
4. Everything else goes through the public API, in process, as the showcase admin (P2): so
   permissions, validation, history, events and RLS apply as for a person at the console. Sites,
   groups and their members, people, incidents in realistic states with replies, and a shared
   dashboard.

5. Dates (the product owner's choice (b), 2026-11-04): the API never backdates, so every record
   would carry the day the seed ran, with flat trend charts and "0 min to resolve". One SQL step
   outside the API, in this tenant only (`app.tenant_id` set, RLS applies), then spreads the
   incidents over the 30 days before the tenant was created. Each incident moves by one delta,
   applied to every timestamp of the incident and of its rows (conversation, tasks, worklogs,
   followers, SLA applications, targets, pauses and escalation runs, field history). Only the
   records this run made itself move (QA 2026-11-09: a record made by hand, INC-62, was moved
   and its history re-dated): the API helper notes each record it creates (a 201, not an
   idempotent replay) and the step moves those ids, never "every record in the tenant". A
   record is moved once, in the run that makes it, with the history that run wrote for it; a
   record someone else made, or edited, is never selected, and a re-run makes nothing, so
   moves nothing. The order of its times (created <= first response <= resolved) and its SLA
   clocks stay as they were. The target time is fixed (the tenant's creation minus a
   per-incident offset). This step is dev tooling; no API or product code path ever backdates.
   Append-only and signed tables are never touched: the audit log (its entries, queue and hash
   chain still verify; a test proves it), the outbox and the event log. So an incident may now
   predate its own audit entries, which is acceptable for demo data.

6. SLAs from creation (Haider, 2026-11-09): a seed incident made before any SLA applied (the
   shared stack's older showcase data) gets its SLA as if it had applied from its creation, on
   its own (backdated) times: due from `created_at` on the business calendars, met or breached
   by its real first response and resolution. Only the incidents the seed describes, by its
   stable key (`is_seed_incident`) and made by its admin, never one a person made; only those
   with no SLA at all; only in this tenant (a guard refuses any other). Through the work items
   service (`on_change` per step), so field history (source `api`), the change event and a new
   audit entry are written as for any save; never SQL on business rows, and history is never
   re-dated. A re-run changes nothing.
"""

import asyncio
import hashlib
import json
import os
import re
import sys
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any

import asyncpg
import httpx
from fastapi import FastAPI, Request
from sqlalchemy import text, update

from app.core.config import Settings
from app.core.database import Database, create_engine
from app.core.modules import ModuleRegistry, discover_modules
from app.core.recent_auth import SignInFreshness, record_freshness
from app.core.tenancy import SESSION_RESOLVER_STATE, TenantContext
from app.main import create_app
from app.modules import sla
from app.modules.assets import ScanFailure, ScanResult, ScanSource, ScanType, record_scan
from app.modules.audit import RequestFacts
from app.modules.audit import record as record_audit
from app.modules.audit.domain.catalogue import AuditClient
from app.modules.identity_access.domain import mfa as mfa_rules
from app.modules.identity_access.domain import quick_sign_in as quick
from app.modules.identity_access.domain.identity import Identity
from app.modules.identity_access.infra.models import User
from app.modules.identity_access.service.users import provision_user
from app.modules.licensing import Edition, SubscriptionPlan, apply_subscription
from app.modules.service_catalog.service.starter import seed_empty_catalog
from app.modules.work_items.service.work_items import apply_sla_from_creation
from app.shared.api.idempotency import REPLAYED_HEADER
from tooling import showcase_assets as assets
from tooling import showcase_bank as bank
from tooling import showcase_branding as branding
from tooling import showcase_cmdb as cmdb
from tooling import showcase_history as history
from tooling import showcase_lane_a as lane_a
from tooling import showcase_procurement as procurement
from tooling import showcase_software as software
from tooling.keycloak_identity import ensure_user_profile
from tooling.keycloak_theme import admin_token

# Every module's tables on the shared metadata before ensure_tenant seeds the catalog: its items
# point at work_items' templates (QA 2026-11-05: NoReferencedTableError in a bare process).
discover_modules()

SLUG = "showcase"
TENANT_ID = uuid.UUID("01900000-0000-7000-8000-00000005ca5e")
TENANT_NAME = "Showcase Company"
DOMAIN = "showcase.test"
PLAN = SubscriptionPlan(edition=Edition.ENTERPRISE, starts_at=datetime(2026, 1, 1, tzinfo=UTC))
PASSWORD_ENV = "SUPPORTX_SHOWCASE_PASSWORD"  # noqa: S105 - the variable's name, not a password
# Every Idempotency-Key is derived from this, so a retried run never makes a second copy.
KEYS = uuid.UUID("5ca5e5ee-d000-4000-8000-000000000000")
SEED_HEADER = "x-showcase-seed-user"


@dataclass(frozen=True)
class SignIn:
    """A Keycloak user of the showcase organization."""

    email: str
    first_name: str
    last_name: str
    roles: tuple[str, ...]
    # D-255 (lane C's condition): made once and never changed. A user found by this e-mail that
    # does not hold the seed's own authenticator is someone else's and is left alone.
    add_only: bool = False


ADMIN = SignIn("admin@showcase.test", "Sana", "Malik", ("tenant_admin", "technician"))
TECHNICIAN = SignIn("tech@showcase.test", "Omar", "Farooq", ("technician",))
# The dev quick sign-in's personas (D-151; app/modules/identity_access/domain/quick_sign_in.py).
LEAD = SignIn("lead@showcase.test", "Nadia", "Iqbal", ("technician",))
APPROVER = SignIn("approver@showcase.test", "Tariq", "Mehmood", ("requester",))
REQUESTER = SignIn("requester@showcase.test", "Rabia", "Aslam", ("requester",))
NEW_STARTER = SignIn("newstarter@showcase.test", "Ali", "Raza", ("requester",))
SIGN_INS = (ADMIN, TECHNICIAN, LEAD, APPROVER, REQUESTER, NEW_STARTER)
# WP-065's purchasing demo (the coordinator, 2026-12-16): who holds each purchasing role. The one
# place to swap a persona. Neither is the admin nor the approver, so the demo shows separation of
# duties: the buyer can't approve, the approver isn't the buyer. Nadia is staff already, so
# Rabia's and Tariq's portal journeys stay as they are (a custom role opens the console, D-129).
PURCHASING_PEOPLE = {procurement.BUYER: TECHNICIAN, procurement.FINANCE: LEAD}
TOTP_KEY_ENV = "SUPPORTX_SHOWCASE_TOTP_KEY"
# The authenticator's label carries which key it came from (a fingerprint, never the key), so a
# changed key in the dev .env re-enrols on the next run. A label, as Keycloak's user profile
# keeps no attribute it does not define.
TOTP_LABEL = "Dev quick sign-in"
# D-255: the attribute the seed sets on each user it makes, so an add-only persona it made is
# its own on every later run, enrolled or not (no TOTP key, or a run stopped before enrolling:
# #1128's CI). Keycloak 26 keeps it only under the realm's unmanaged-attribute policy
# (ADMIN_EDIT, D-187), which the realm file does not set: the seed sets it itself before making
# anyone (a real Keycloak dropped it otherwise, #1128), and refuses to go on if it is lost.
SEED_ATTRIBUTE = "supportx_showcase_seed"
# Exactly the label `_ensure_totp` writes (the label, a space, 16 hex of the key's fingerprint):
# D-255 removes only these, never a device a person happened to name like it (lane C's #1128 note).
SEED_TOTP_LABEL = re.compile(rf"{re.escape(TOTP_LABEL)} [0-9a-f]{{16}}")

SITES = (
    ("Islamabad headquarters", "Asia/Karachi"),
    ("Dubai office", "Asia/Dubai"),
)
GROUPS = (
    ("Service desk", ("Islamabad headquarters", "Dubai office")),
    ("Network and access", ("Islamabad headquarters",)),
    ("Business applications", ("Islamabad headquarters", "Dubai office")),
)


@dataclass(frozen=True)
class Person:
    """Someone made in Admin > People (no sign-in of their own)."""

    first_name: str
    last_name: str
    email: str
    user_type: str  # technician | requester
    site: str
    groups: tuple[str, ...] = ()
    job_title: str = ""
    locale: str = "en"


PEOPLE = (
    Person(
        "Ayesha",
        "Khan",
        "ayesha.khan@showcase.test",
        "technician",
        "Islamabad headquarters",
        ("Service desk",),
        "Service desk analyst",
    ),
    Person(
        "Bilal",
        "Ahmed",
        "bilal.ahmed@showcase.test",
        "technician",
        "Islamabad headquarters",
        ("Network and access",),
        "Network engineer",
    ),
    Person(
        "Fatima",
        "Noor",
        "fatima.noor@showcase.test",
        "technician",
        "Dubai office",
        ("Service desk", "Business applications"),
        "Applications specialist",
        "ar",
    ),
    Person(
        "Hamza",
        "Ali",
        "hamza.ali@showcase.test",
        "technician",
        "Islamabad headquarters",
        ("Business applications",),
        "ERP administrator",
    ),
    Person(
        "Zainab",
        "Hussain",
        "zainab.hussain@showcase.test",
        "requester",
        "Islamabad headquarters",
        job_title="Finance manager",
    ),
    Person(
        "Usman",
        "Tariq",
        "usman.tariq@showcase.test",
        "requester",
        "Islamabad headquarters",
        job_title="Sales lead",
    ),
    Person(
        "Mariam",
        "Saeed",
        "mariam.saeed@showcase.test",
        "requester",
        "Dubai office",
        job_title="HR officer",
        locale="ar",
    ),
    Person(
        "Khalid",
        "Rahman",
        "khalid.rahman@showcase.test",
        "requester",
        "Dubai office",
        job_title="Operations director",
        locale="ar",
    ),
    Person(
        "Hira",
        "Javed",
        "hira.javed@showcase.test",
        "requester",
        "Islamabad headquarters",
        job_title="Marketing executive",
    ),
    Person(
        "Saad",
        "Qureshi",
        "saad.qureshi@showcase.test",
        "requester",
        "Islamabad headquarters",
        job_title="Procurement officer",
    ),
)
# Who sits in which group besides the people above: the sign-ins. The technician is in two of
# the three, so a search of Business applications finds nothing for them (D-151).
SIGN_IN_GROUPS = {
    ADMIN.email: ("Service desk",),
    TECHNICIAN.email: ("Service desk", "Network and access"),
    LEAD.email: ("Service desk", "Business applications"),
}
# Departments and their heads; each sign-in's site, department and manager (D-151). A manager of
# None leaves theirs as it is: lane A's approvers give the admin the technician as manager
# (showcase_lane_a.ensure_managers), and the managers here must never close a loop with it.
DEPARTMENTS = (
    ("Information technology", "Islamabad headquarters", LEAD.email),
    ("Finance", "Islamabad headquarters", APPROVER.email),
)
SIGN_IN_PLACES: dict[str, tuple[str, str, str | None]] = {
    ADMIN.email: ("Islamabad headquarters", "Information technology", None),
    TECHNICIAN.email: ("Islamabad headquarters", "Information technology", LEAD.email),
    LEAD.email: ("Islamabad headquarters", "Information technology", None),
    APPROVER.email: ("Islamabad headquarters", "Finance", ADMIN.email),
    REQUESTER.email: ("Islamabad headquarters", "Finance", APPROVER.email),
    NEW_STARTER.email: ("Dubai office", "Finance", APPROVER.email),
}
GROUP_LEADS = {"Service desk": LEAD.email}
# SupportX roles (not Keycloak realm roles), given in SupportX.
SIGN_IN_ROLES = {LEAD.email: ("service_desk_manager",)}
# The showcase tenant's own session limits (D-151): the longest the caps allow (a day idle, a
# week in all); the dev realm keeps Keycloak's own session for a week.
SESSION_LIMITS = {
    "console_idle_seconds": 86400,
    "console_absolute_seconds": 7 * 86400,
    "portal_idle_seconds": 86400,
    "portal_absolute_seconds": 7 * 86400,
}


class Step(StrEnum):
    """A step of `fill` (and the date steps after it) that a profile may run or leave out.

    D-242: a second tenant (the bank) reuses this seed with its own data, and not every showcase
    step has bank data yet. The tenant, Keycloak, first sign-in, sites, groups, people and
    placements always run: every other step builds on them. Listed in the order they run; a
    profile only chooses which run, never their order.
    """

    CATALOG = "catalog"
    SLA_POLICIES = "sla_policies"
    INCIDENTS = "incidents"
    LANE_A = "lane_a"  # approvers, service requests, problems, rules, featured, board
    DASHBOARD = "dashboard"
    KNOWLEDGE = "knowledge"
    RELEASES = "releases"
    ASSETS = "assets"
    STOCK = "stock"
    AUDIT = "audit"
    SCANS = "scans"
    CMDB = "cmdb"
    SOFTWARE = "software"  # VMQA-85: categories and titles, each with its maker
    PO_NUMBERING = "po_numbering"
    PURCHASING = "purchasing"
    # D-242: Northwind's own data (PKR, its roles, cost centres, products, Dell contract).
    BANK = "bank"
    BRANDING = "branding"  # Haider 12-25: the bank's invented logo and colour (BANK profile only)
    HISTORY = "history"  # a year of past work for the dashboards (showcase_history)
    BACKDATE = "backdate"  # step 5
    SLA_FROM_CREATION = "sla_from_creation"  # step 6
    FRESHEN = "freshen"  # step 7


@dataclass(frozen=True)
class Profile:
    """Everything tenant-specific about one seeded tenant (D-242).

    The showcase was the only tenant, so these were module constants; D-242 adds a second demo
    tenant (Northwind Islamic Bank, slug `bank`) filled by the same steps. The module constants
    above stay as the showcase's data, for the modules and tests that import them.
    """

    slug: str
    tenant_id: uuid.UUID
    name: str
    domain: str
    plan: SubscriptionPlan
    # The Keycloak organization's description, written once when it is made.
    org_description: str
    password_env: str
    totp_key_env: str
    # Every Idempotency-Key of this tenant is derived from this, so a retried run never makes a
    # second copy; its own namespace keeps two tenants' keys apart.
    keys: uuid.UUID
    sign_ins: tuple[SignIn, ...]
    admin: SignIn  # acts for the seed through the API; one of sign_ins
    technician: SignIn  # writes the knowledge articles, fulfils requests; one of sign_ins
    # The assets steps' holders: a requester with a laptop and a loan, a new starter waiting
    # for theirs (showcase_assets). One of sign_ins each.
    requester: SignIn
    new_starter: SignIn
    sites: tuple[tuple[str, str], ...]
    groups: tuple[tuple[str, tuple[str, ...]], ...]
    people: tuple[Person, ...]
    sign_in_groups: Mapping[str, tuple[str, ...]]
    departments: tuple[tuple[str, str, str], ...]
    sign_in_places: Mapping[str, tuple[str, str, str | None]]
    group_leads: Mapping[str, str]
    sign_in_roles: Mapping[str, tuple[str, ...]]
    session_limits: Mapping[str, int]
    purchasing_people: Mapping[str, SignIn]
    steps: frozenset[Step]
    # Each sign-in's job title, shown on their profile (D-242: the bank's people carry their
    # role there). The showcase sets none.
    sign_in_titles: Mapping[str, str] = field(default_factory=dict)

    def key(self, *parts: str) -> str:
        """A stable Idempotency-Key for one thing this seed makes in this tenant."""
        return str(uuid.uuid5(self.keys, "/".join(parts)))


SHOWCASE = Profile(
    slug=SLUG,
    tenant_id=TENANT_ID,
    name=TENANT_NAME,
    domain=DOMAIN,
    plan=PLAN,
    org_description="Showcase tenant for demos (SupportX showcase seed)",
    password_env=PASSWORD_ENV,
    totp_key_env=TOTP_KEY_ENV,
    keys=KEYS,
    sign_ins=SIGN_INS,
    admin=ADMIN,
    technician=TECHNICIAN,
    requester=REQUESTER,
    new_starter=NEW_STARTER,
    sites=SITES,
    groups=GROUPS,
    people=PEOPLE,
    sign_in_groups=SIGN_IN_GROUPS,
    departments=DEPARTMENTS,
    sign_in_places=SIGN_IN_PLACES,
    group_leads=GROUP_LEADS,
    sign_in_roles=SIGN_IN_ROLES,
    session_limits=SESSION_LIMITS,
    purchasing_people=PURCHASING_PEOPLE,
    # Every step but the bank's own (D-242): a tenant-specific step is excluded here by name.
    steps=frozenset(Step) - {Step.BANK, Step.BRANDING},
)
# The tenants this seed may fill, by slug; any other slug is refused (D-242).

# D-242: Northwind Islamic Bank, the 8 Jan demo's tenant. Invented people (Haider 12-21: never a
# real person), each with their job on their profile; console users all (staff screens).
_B = bank.DOMAIN
BANK_ADMIN = SignIn(f"admin@{_B}", "Hina", "Rashid", ("tenant_admin",))
# Haider 12-27: the buyer, storekeeper, contract manager and finance work only in purchasing,
# stores, contracts and finance: no technician role (their custom roles open the console, D-129,
# and they raise their own requests in the portal like anyone). See bank.drop_technician.
BANK_BUYER = SignIn(f"buyer@{_B}", "Usman", "Siddiqui", ())
BANK_APPROVER = SignIn(f"approver@{_B}", "Mariam", "Javed", ())
BANK_STOREKEEPER = SignIn(f"storekeeper@{_B}", "Faisal", "Butt", ())
BANK_ASSET_MANAGER = SignIn(f"assets@{_B}", "Sadia", "Pervez", ())
BANK_CONTRACT_MANAGER = SignIn(f"contracts@{_B}", "Adeel", "Khawaja", ())
BANK_FINANCE = SignIn(f"finance@{_B}", "Rukhsana", "Tahir", ())
BANK_BUSINESS_PEOPLE = (BANK_BUYER, BANK_STOREKEEPER, BANK_CONTRACT_MANAGER, BANK_FINANCE)
# Haider <date>: nobody at the bank holds the technician role but the demo's technician (Kamran):
# the approver and the asset manager work through their custom roles, the admin through
# tenant_admin. bank.drop_technician takes it from a stack seeded before.
BANK_NO_TECHNICIAN = (*BANK_BUSINESS_PEOPLE, BANK_APPROVER, BANK_ASSET_MANAGER, BANK_ADMIN)
# D-255 (Haider 12-27): the demo sign-in page's technician and requester. Invented people; the
# built-in roles only (a requester holds none: the portal). Not business people (#1126).
BANK_TECHNICIAN = SignIn(f"kamran.aslam@{_B}", "Kamran", "Aslam", ("technician",), add_only=True)
BANK_REQUESTER = SignIn(f"saima.qureshi@{_B}", "Saima", "Qureshi", (), add_only=True)
_IT, _PROC, _FIN = "Information technology", "Procurement", "Finance"
BANK = Profile(
    slug="bank",
    tenant_id=uuid.UUID("01900000-0000-7000-8000-0000000ba4c0"),
    name="Northwind Islamic Bank",
    domain=bank.DOMAIN,
    plan=PLAN,
    org_description="Northwind Islamic Bank: an invented bank for demos (D-242)",
    password_env="SUPPORTX_BANK_PASSWORD",  # noqa: S106 - the variable's name, not a password
    totp_key_env="SUPPORTX_BANK_TOTP_KEY",
    keys=uuid.UUID("ba4c0000-d000-4000-8000-000000000242"),
    sign_ins=(
        BANK_ADMIN,
        BANK_BUYER,
        BANK_APPROVER,
        BANK_STOREKEEPER,
        BANK_ASSET_MANAGER,
        BANK_CONTRACT_MANAGER,
        BANK_FINANCE,
        BANK_TECHNICIAN,
        BANK_REQUESTER,
    ),
    admin=BANK_ADMIN,
    technician=BANK_ASSET_MANAGER,
    # The assets steps' holders; the bank doesn't run those steps (its laptops arrive in the
    # demo, by receiving the order), so these are never used.
    requester=BANK_BUYER,
    new_starter=BANK_BUYER,
    sites=bank.SITES,
    groups=bank.GROUPS,
    people=(),
    sign_in_groups={
        BANK_ADMIN.email: ("IT service desk",),
        BANK_ASSET_MANAGER.email: ("IT service desk",),
        BANK_TECHNICIAN.email: ("IT service desk",),
    },
    departments=(
        (_IT, bank.HEAD_OFFICE, BANK_APPROVER.email),
        (_PROC, bank.HEAD_OFFICE, BANK_BUYER.email),
        (_FIN, bank.HEAD_OFFICE, BANK_FINANCE.email),
    ),
    sign_in_places={
        BANK_ADMIN.email: (bank.HEAD_OFFICE, _IT, BANK_APPROVER.email),
        BANK_APPROVER.email: (bank.HEAD_OFFICE, _IT, None),
        BANK_ASSET_MANAGER.email: (bank.HEAD_OFFICE, _IT, BANK_APPROVER.email),
        BANK_STOREKEEPER.email: (bank.STORE, _IT, BANK_ASSET_MANAGER.email),
        BANK_BUYER.email: (bank.HEAD_OFFICE, _PROC, BANK_FINANCE.email),
        BANK_CONTRACT_MANAGER.email: (bank.HEAD_OFFICE, _PROC, BANK_FINANCE.email),
        BANK_FINANCE.email: (bank.HEAD_OFFICE, _FIN, None),
        BANK_TECHNICIAN.email: (bank.HEAD_OFFICE, _IT, BANK_APPROVER.email),
        BANK_REQUESTER.email: (bank.HEAD_OFFICE, _FIN, BANK_FINANCE.email),
    },
    group_leads={},
    sign_in_roles={},
    session_limits=SESSION_LIMITS,
    purchasing_people={
        procurement.BUYER: BANK_BUYER,
        procurement.FINANCE: BANK_FINANCE,
        bank.STOREKEEPER.name: BANK_STOREKEEPER,
        bank.ASSET_MANAGER.name: BANK_ASSET_MANAGER,
        bank.CONTRACT_MANAGER.name: BANK_CONTRACT_MANAGER,
        bank.PURCHASE_APPROVER.name: BANK_APPROVER,
    },
    # No incidents, knowledge, CMDB or assets yet (the rest of the bank's data comes from 9 Jan,
    # Haider 12-21); never PURCHASING, which would add the showcase's own contracts.
    steps=frozenset({Step.PO_NUMBERING, Step.BANK, Step.BRANDING}),
    sign_in_titles={
        BANK_ADMIN.email: "IT systems administrator",
        BANK_BUYER.email: "Procurement officer (buyer)",
        BANK_APPROVER.email: "Head of IT (approver)",
        BANK_STOREKEEPER.email: "IT storekeeper",
        BANK_ASSET_MANAGER.email: "IT asset manager",
        BANK_CONTRACT_MANAGER.email: "Vendor contract manager",
        BANK_FINANCE.email: "Finance controller",
        BANK_TECHNICIAN.email: "IT service desk technician",
        BANK_REQUESTER.email: "Finance officer",
    },
)
PROFILES: dict[str, Profile] = {SHOWCASE.slug: SHOWCASE, BANK.slug: BANK}

# (subject, group, urgency, impact). Each is logged twice, for two requesters, so lists look
# lived-in; four Arabic subjects show right-to-left text in an English list.
SUBJECTS = (
    ("Laptop will not connect to the office Wi-Fi", "Network and access", "medium", "one_person"),
    (
        "VPN drops every few minutes when working from home",
        "Network and access",
        "high",
        "one_person",
    ),
    (
        "Shared drive for Finance is read-only since this morning",
        "Network and access",
        "high",
        "team",
    ),
    ("Printer on the second floor keeps jamming", "Service desk", "low", "team"),
    ("Outlook asks for my password again and again", "Service desk", "medium", "one_person"),
    ("New starter needs a laptop and accounts on Monday", "Service desk", "medium", "one_person"),
    ("Monitor flickers after the latest update", "Service desk", "low", "one_person"),
    ("Cannot join Teams meetings with video", "Service desk", "medium", "one_person"),
    ("ERP invoice approval screen shows an error", "Business applications", "high", "team"),
    (
        "Payroll export file is missing last week's overtime",
        "Business applications",
        "critical",
        "department_or_site",
    ),
    ("CRM is very slow for the whole sales team", "Business applications", "high", "team"),
    ("Request access to the procurement module", "Business applications", "low", "one_person"),
    (
        "Website contact form stopped sending e-mails",
        "Business applications",
        "high",
        "organisation",
    ),
    ("Phone extension 214 has no dial tone", "Network and access", "medium", "one_person"),
    ("Meeting room screen does not detect HDMI", "Service desk", "low", "team"),
    ("Password reset for the HR portal", "Service desk", "medium", "one_person"),
    ("Two-factor codes arrive late on my phone", "Service desk", "medium", "one_person"),
    ("Antivirus blocked a supplier's spreadsheet", "Service desk", "medium", "one_person"),
    (
        "Backup job for the file server failed overnight",
        "Network and access",
        "critical",
        "organisation",
    ),
    ("Keyboard missing keys, need a replacement", "Service desk", "low", "one_person"),
    ("Dubai office internet is down", "Network and access", "critical", "department_or_site"),
    ("Expense claims cannot attach receipts", "Business applications", "medium", "team"),
    ("Mobile e-mail stopped syncing after a phone change", "Service desk", "medium", "one_person"),
    ("Install the drawing software for the design team", "Service desk", "low", "team"),
    ("Calendar invites show the wrong time zone", "Service desk", "medium", "one_person"),
    ("Sales dashboard numbers do not match the ERP", "Business applications", "high", "team"),
    ("الطابعة في الطابق الأول لا تطبع", "Service desk", "low", "team"),
    ("لا أستطيع الدخول إلى البريد الإلكتروني", "Service desk", "high", "one_person"),
    ("طلب صلاحية الوصول إلى نظام الموارد البشرية", "Business applications", "low", "one_person"),
    ("الشبكة بطيئة جدًا في مكتب دبي", "Network and access", "high", "department_or_site"),
)
# What happens to each incident after it is logged, by position (60 in all): a realistic mix.
STATES = (
    ("new",) * 10
    + ("assigned",) * 14
    + ("in_progress",) * 12
    + ("awaiting_requester",) * 6
    + ("resolved",) * 10
    + ("closed",) * 8
)
REPLIES = (
    "Thanks for reporting this. I'm looking into it now.",
    "Could you tell me when this started and whether anything changed on your side?",
    "We've found the cause and are applying a fix.",
)
RESOLUTION = "<p>Found the cause and fixed it; confirmed working with the requester.</p>"


def key(*parts: str, profile: Profile = SHOWCASE) -> str:
    """A stable Idempotency-Key for one thing this seed makes (the showcase's by default)."""
    return profile.key(*parts)


class SeedError(RuntimeError):
    """A step the seed cannot do; the message says which and why (never a secret)."""


# --- 1. Tenant -------------------------------------------------------------------------------


BACKDATE_DAYS = 30
# The incident and every row of it (table, how a row points at the incident `s.id`).
_BACKDATE_TARGETS = (
    ("work_items", "t.id = s.id"),
    ("work_item_conversations", "t.work_item_id = s.id"),
    ("work_item_tasks", "t.work_item_id = s.id"),
    ("work_item_worklogs", "t.work_item_id = s.id"),
    ("work_item_followers", "t.work_item_id = s.id"),
    ("work_item_approvals", "t.work_item_id = s.id"),
    ("sla_applications", "t.record_id = s.id"),
    ("sla_targets", "t.record_id = s.id"),
    (
        "sla_pauses",
        "t.target_id IN (SELECT g.id FROM sla_targets g WHERE g.record_id = s.id)",
    ),
    (
        "sla_escalation_runs",
        "t.target_id IN (SELECT g.id FROM sla_targets g WHERE g.record_id = s.id)",
    ),
    ("field_changes", "t.record_type = 'work_item' AND t.record_id = s.id"),
    # A-08 (Haider 12-17): every other row of the record whose times are all in its past, so the
    # record never reads older than what it holds ("Written by AI 2 weeks ago" on an incident
    # "made today": ai_summaries was not moved). tests/db/test_showcase_backdate_tables.py keeps
    # this list and _NOT_MOVED covering every per-record table with a time.
    ("ai_summaries", "t.record_id = s.id"),
    ("approval_clarifications", "t.work_item_id = s.id"),
    ("asset_consumable_movements", "t.work_item_id = s.id"),
    ("change_approval_snapshots", "t.work_item_id = s.id"),
    ("file_links", "t.record_id = s.id"),
    ("kb_record_links", "t.record_id = s.id"),
    ("monitoring_problems", "t.work_item_id = s.id"),
    ("notifications", "t.record_id = s.id"),
    ("problem_repeat_hit_incidents", "t.work_item_id = s.id"),
    ("sla_record_breach_reasons", "t.record_id = s.id"),
    ("survey_responses", "t.work_item_id = s.id"),
    ("work_item_aliases", "t.work_item_id = s.id"),
    ("work_item_announcements", "t.work_item_id = s.id"),
    ("work_item_assets", "t.work_item_id = s.id"),
    ("work_item_cancellation_requests", "t.work_item_id = s.id"),
    ("work_item_checklist_items", "t.work_item_id = s.id"),
    ("work_item_checklists", "t.work_item_id = s.id"),
    ("work_item_cis", "t.work_item_id = s.id"),
    ("work_item_conflict_acks", "t.work_item_id = s.id"),
    ("work_item_external_keys", "t.work_item_id = s.id"),
    ("work_item_plan_sections", "t.work_item_id = s.id"),
    ("work_item_reads", "t.work_item_id = s.id"),
    ("work_item_role_holders", "t.work_item_id = s.id"),
    ("work_item_stage_entries", "t.work_item_id = s.id"),
    ("work_item_task_dependencies", "t.work_item_id = s.id"),
    ("work_item_timers", "t.work_item_id = s.id"),
    ("work_item_worklog_costs", "t.work_item_id = s.id"),
)
# Per-record tables with a time that are NOT moved, each with why (the test above's other half).
_NOT_MOVED: dict[str, str] = {
    # Future-facing: step 7 caps every moved time at now, which would expire or fire them.
    "survey_invites": "expires_at: capped at now, every invite would expire",
    "work_item_notify_links": "expires_at: capped at now, every link would expire",
    "work_item_reminders": "remind_at: capped at now, every reminder would fire",
    "work_item_downtimes": "planned windows (starts_at, ends_at) belong to the calendar",
    "work_item_stage_schedules": "planned schedule belongs to the calendar",
    "work_item_change_details": "review and schedule dates belong to the calendar",
    "work_item_release_details": "releases keep their dates (never shifted, as above)",
    "workflow_instances": "wake_at: capped at now, every waiting workflow would wake",
    "workflow_test_runs": "an admin's test runs, not the record's life",
    # Logs and append-only records: what happened when, never rewritten.
    "ai_calls": "the AI usage log (append-only)",
    "import_rows": "an import's row log: what came in when (ADR-061)",
    # WP-065 B6: when the incident was linked is the call-out's period (REQ-CON-009), never the
    # incident's own time; the showcase seed makes no links.
    "contract_line_uses": "a contract line's link: its time is when the work was linked",
    "automation_runs": "the automation log (append-only)",
    "field_change_redactions": "erasure redactions (append-only)",
    "mail_fetched": "the mailbox fetch log (append-only)",
    "notification_deliveries": "the delivery log (append-only)",
    "personal_data_access": "the personal-data access log (append-only)",
    "person_erasure_mentions": "erasure bookkeeping (append-only)",
    # Derived: rebuilt from the record, never moved by hand.
    "rpt_work_items_task": "the reporting copy, rebuilt from the record",
    "rpt_work_items_worklog": "the reporting copy, rebuilt from the record",
    "work_item_field_index": "the custom-field index, rebuilt from the record",
}
# Each record's fixed target (incidents, requests, problems; never releases): 1 to 30 days and
# 0 to 8 hours before the tenant was created.
_BACKDATE_DELTAS = """
CREATE TEMP TABLE showcase_shift ON COMMIT DROP AS
SELECT w.id,
       (t.created_at
        - make_interval(days => 1 + ((w.display_number * 7) % $2)::int,
                        hours => ((w.display_number * 5) % 9)::int))
       - w.created_at AS delta
  FROM work_items w JOIN tenants t ON t.id = w.tenant_id
 WHERE w.tenant_id = $1 AND w.type <> 'release'  -- a release's stage history keeps its dates
   AND w.id = ANY($3::uuid[])  -- only what this run made: never anyone else's record
"""


async def backdate(
    migrator_url: str, made: Sequence[uuid.UUID], profile: Profile = SHOWCASE
) -> int:
    """Step 5: spread the records this run made over the past 30 days (module docstring).

    `made` is the API helper's list; returns how many records moved (0 on a re-run).
    """
    if not made:
        return 0
    conn = await asyncpg.connect(migrator_url)
    try:
        async with conn.transaction():
            await conn.execute(
                "SELECT set_config('app.tenant_id', $1, true)", str(profile.tenant_id)
            )
            await conn.execute(_BACKDATE_DELTAS, profile.tenant_id, BACKDATE_DAYS, list(made))
            await conn.execute("DELETE FROM showcase_shift WHERE delta = interval '0'")
            return await _shift(conn, tenant_id=profile.tenant_id)
    finally:
        await conn.close()


async def _shift(
    conn: asyncpg.Connection, cap: datetime | None = None, *, tenant_id: uuid.UUID = TENANT_ID
) -> int:
    """Move each record in `showcase_shift` by its delta: every timestamp of it and of its rows.

    One delta per record keeps the order of its own times; append-only tables (audit, outbox,
    events) are never in the list. With `cap` (step 7), a time that would land after it lands
    at it instead, so nothing reads as in the future (an empty time stays empty). Returns how
    many records moved.
    """
    moved: int = await conn.fetchval("SELECT count(*) FROM showcase_shift")
    if moved == 0:
        return 0
    for table, link in _BACKDATE_TARGETS:
        columns = [
            row["column_name"]
            for row in await conn.fetch(
                "SELECT column_name FROM information_schema.columns"
                " WHERE table_schema = 'public' AND table_name = $1"
                " AND data_type = 'timestamp with time zone' ORDER BY column_name",
                table,
            )
        ]
        if not columns:
            continue
        # LEAST skips a NULL, so an empty time is kept empty by hand.
        moved_to = (
            "CASE WHEN t.{c} IS NULL THEN NULL ELSE least(t.{c} + s.delta, $2::timestamptz) END"
            if cap
            else "t.{c} + s.delta"
        )
        shift = ", ".join(f"{c} = " + moved_to.format(c=c) for c in columns)
        await conn.execute(
            f"UPDATE {table} t SET {shift} FROM showcase_shift s"  # noqa: S608 - names from the fixed list above and the catalogue
            f" WHERE t.tenant_id = $1 AND {link}",
            *((tenant_id, cap) if cap else (tenant_id,)),
        )
    return moved


async def ensure_tenant(migrator_url: str, profile: Profile = SHOWCASE) -> list[str]:
    """The tenant, its IT desk and its plan, each only if absent. Returns what was made now."""
    made: list[str] = []
    conn = await asyncpg.connect(migrator_url)
    try:
        taken = await conn.fetchval(
            "SELECT id FROM tenants WHERE slug = $1 AND id <> $2", profile.slug, profile.tenant_id
        )
        if taken is not None:
            msg = f"the slug {profile.slug!r} belongs to another tenant; nothing was changed"
            raise SeedError(msg)
        status = await conn.execute(
            "INSERT INTO tenants (id, name, slug, status) VALUES ($1, $2, $3, 'active')"
            " ON CONFLICT DO NOTHING",
            profile.tenant_id,
            profile.name,
            profile.slug,
        )
        if status.endswith(" 1"):
            made.append("tenant")
        async with conn.transaction():
            await conn.execute(
                "SELECT set_config('app.tenant_id', $1, true)", str(profile.tenant_id)
            )
            await conn.execute(
                "INSERT INTO desks (id, tenant_id, code, labels, is_default)"
                " VALUES (gen_random_uuid(), $1, 'it', '{\"en\": \"IT\"}'::jsonb, true)"
                " ON CONFLICT DO NOTHING",
                profile.tenant_id,
            )
    finally:
        await conn.close()
    database = Database(
        create_engine(migrator_url, application_name="showcase-seed", use_null_pool=True)
    )
    try:
        async with database.tenant_session(TenantContext(profile.tenant_id)) as session:
            if await apply_subscription(session, profile.plan, only_if_absent=True):
                made.append("subscription")
        # The starter catalog (D-138), only into an empty catalog; published in step 4.
        async with database.tenant_session(TenantContext(profile.tenant_id)) as session:
            if (await seed_empty_catalog(session)).items:
                made.append("starter_catalog")
    finally:
        await database.dispose()
    return made


# --- 2. Keycloak -----------------------------------------------------------------------------


@dataclass(frozen=True)
class KeycloakTarget:
    """Which Keycloak and realm, as whom (the bootstrap admin), and the sign-ins' password."""

    base_url: str
    user: str
    password: str = field(repr=False)
    sign_in_password: str = field(repr=False)
    realm: str = "supportx"
    # The dev quick sign-in's key (D-151): None, and no persona gets an authenticator.
    totp_key: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class KeycloakResult:
    """Each sign-in's Keycloak user ID, and what was made now."""

    subjects: dict[str, str]
    made: list[str]
    # One line per persona about its authenticator (D-151): "enrolled", "already enrolled",
    # "sets it up in QA" or why none was made. Never the secret.
    enrolment: list[str] = field(default_factory=list)
    # The personas holding the dev authenticator now: SupportX records them as enrolled.
    pre_enrolled: list[str] = field(default_factory=list)
    # D-255: sign-ins that lost the seed's authenticator in this run (no longer a persona, such
    # as the bank's admin): SupportX forgets their enrolment, so the schedule asks for a real one.
    unenrolled: list[str] = field(default_factory=list)
    # D-255: add-only sign-ins whose user is someone else's: no later step touches them.
    left_alone: list[str] = field(default_factory=list)


async def _ensure_user(  # noqa: PLR0913, PLR0917 - the realm call context and the person, explicit
    client: httpx.AsyncClient,
    realm: str,
    headers: dict[str, str],
    org_id: str,
    person: SignIn,
    password: str,
    profile: Profile = SHOWCASE,
) -> tuple[str, list[str]]:
    """One sign-in: the user, its password where none, its roles and membership."""
    made: list[str] = []
    users = await client.get(
        f"{realm}/users", params={"email": person.email, "exact": "true"}, headers=headers
    )
    users.raise_for_status()
    if users.json():
        user_id = str(users.json()[0]["id"])
    else:
        response = await client.post(
            f"{realm}/users",
            headers=headers,
            json={
                "username": person.email,
                "email": person.email,
                "emailVerified": True,
                "enabled": True,
                "firstName": person.first_name,
                "lastName": person.last_name,
                "attributes": {"locale": ["en"], SEED_ATTRIBUTE: ["true"]},
            },
        )
        response.raise_for_status()
        user_id = response.headers["Location"].rsplit("/", 1)[-1]
        made.append(f"user {person.email}")
        # Never a persona the next run would take for someone else's (#1128, a real Keycloak).
        kept = await client.get(f"{realm}/users/{user_id}", headers=headers)
        kept.raise_for_status()
        if (kept.json().get("attributes") or {}).get(SEED_ATTRIBUTE) != ["true"]:
            msg = f"Keycloak dropped the seed's attribute on {person.email}: check the user profile"
            raise SeedError(msg)
    # A password only where there is none (made now, or imported from the dev realm file
    # without one): a password set or changed since is never overwritten.
    held_credentials = await client.get(f"{realm}/users/{user_id}/credentials", headers=headers)
    held_credentials.raise_for_status()
    if not any(c.get("type") == "password" for c in held_credentials.json()):
        reset = await client.put(
            f"{realm}/users/{user_id}/reset-password",
            headers=headers,
            json={"type": "password", "value": password, "temporary": False},
        )
        if reset.status_code == 400:  # noqa: PLR2004 - Keycloak's answer to a weak password
            msg = f"Keycloak refused {profile.password_env} for {person.email}: {reset.text[:200]}"
            raise SeedError(msg)
        reset.raise_for_status()
        made.append(f"password {person.email}")
    held = await client.get(f"{realm}/users/{user_id}/role-mappings/realm", headers=headers)
    held.raise_for_status()
    missing = [r for r in person.roles if r not in {h["name"] for h in held.json()}]
    if missing:
        roles = []
        for name in missing:
            role = await client.get(f"{realm}/roles/{name}", headers=headers)
            role.raise_for_status()
            roles.append(role.json())
        granted = await client.post(
            f"{realm}/users/{user_id}/role-mappings/realm", headers=headers, json=roles
        )
        granted.raise_for_status()
        made.append(f"roles {person.email}")
    members = await client.get(
        f"{realm}/organizations/{org_id}/members",
        params={"search": person.email},
        headers=headers,
    )
    members.raise_for_status()
    if not any(m.get("id") == user_id for m in members.json()):
        # Keycloak takes the user ID as a bare JSON string.
        joined = await client.post(
            f"{realm}/organizations/{org_id}/members",
            headers={**headers, "Content-Type": "application/json"},
            content=f'"{user_id}"',
        )
        if joined.status_code not in (201, 204, 409):
            joined.raise_for_status()
        made.append(f"member {person.email}")
    return user_id, made


async def ensure_keycloak(
    client: httpx.AsyncClient, target: KeycloakTarget, profile: Profile = SHOWCASE
) -> KeycloakResult:
    """The organization and the sign-ins with their roles and membership, each only if absent."""
    token = await admin_token(client, target.user, target.password)
    if token is None:
        msg = "Keycloak refused the bootstrap admin (SUPPORTX_KEYCLOAK_ADMIN_USER/PASSWORD)"
        raise SeedError(msg)
    headers = {"Authorization": f"Bearer {token}"}
    realm = f"/admin/realms/{target.realm}"
    made: list[str] = []
    # D-255: the seed's own attribute must survive (see SEED_ATTRIBUTE): the same user profile
    # `make keycloak-identity` sets, whichever runs first.
    made += await ensure_user_profile(client, headers, target.realm)

    found = await client.get(
        # Keycloak searches organizations by name, not alias: find by name, match the alias.
        f"{realm}/organizations",
        params={"search": profile.name, "exact": "true"},
        headers=headers,
    )
    found.raise_for_status()
    orgs = [o for o in found.json() if o.get("alias") == profile.slug]
    if orgs:
        org_id = str(orgs[0]["id"])
        # Search answers in brief, without attributes: read the organization itself.
        whole = await client.get(f"{realm}/organizations/{org_id}", headers=headers)
        whole.raise_for_status()
        if whole.json().get("attributes", {}).get("tenant_id") != [str(profile.tenant_id)]:
            msg = (
                f"the Keycloak organization {profile.slug!r} points at another tenant;"
                " nothing changed"
            )
            raise SeedError(msg)
    else:
        response = await client.post(
            f"{realm}/organizations",
            headers=headers,
            json={
                "name": profile.name,
                "alias": profile.slug,
                "enabled": True,
                "description": profile.org_description,
                "attributes": {"tenant_id": [str(profile.tenant_id)]},
                "domains": [{"name": profile.domain, "verified": False}],
            },
        )
        response.raise_for_status()
        org_id = response.headers["Location"].rsplit("/", 1)[-1]
        made.append("organization")

    subjects: dict[str, str] = {}
    enrolment: list[str] = []
    pre_enrolled: list[str] = []
    unenrolled: list[str] = []
    left_alone = await _left_alone(client, realm, headers, profile)
    enrolment += [f"{e}: exists and is not the seed's, left alone (D-255)" for e in left_alone]
    for person in (p for p in profile.sign_ins if p.email not in left_alone):
        user_id, done = await _ensure_user(
            client, realm, headers, org_id, person, target.sign_in_password, profile
        )
        made += done
        persona = _persona(person, profile)
        if persona is None:
            # Not a quick sign-in persona of this tenant. One that was (the bank's admin before
            # D-255) loses the seed's authenticator; one a person enrolled is never touched.
            if await _drop_seed_totp(client, realm, headers, user_id):
                enrolment.append(f"{person.email}: the seed's authenticator removed (D-255)")
                unenrolled.append(person.email)
        elif not persona.enrolled:
            enrolment.append(f"{person.email}: not enrolled (sets it up the normal way)")
        elif not target.totp_key:
            enrolment.append(f"{person.email}: NOT enrolled, no {profile.totp_key_env}")
        elif await _ensure_totp(client, realm, headers, user_id, person, target.totp_key, profile):
            # Keycloak's partial import replaced the user (same ID) without its password, roles
            # and membership: put them back the same way as above.
            _, done = await _ensure_user(
                client, realm, headers, org_id, person, target.sign_in_password, profile
            )
            made += [f"authenticator {person.email}"]
            enrolment.append(
                f"{person.email}: enrolled" + await _clear_enrol(client, realm, headers, user_id)
            )
            pre_enrolled.append(person.email)
        else:
            enrolment.append(
                f"{person.email}: already enrolled"
                + await _clear_enrol(client, realm, headers, user_id)
            )
            pre_enrolled.append(person.email)
        subjects[person.email] = user_id
    return KeycloakResult(subjects, made, enrolment, pre_enrolled, unenrolled, list(left_alone))


def without(profile: Profile, emails: Sequence[str]) -> Profile:
    """The profile without some sign-ins (D-255: someone else's user, left alone).

    The later steps (first sign-in, places, groups, titles, roles) then never touch them. Only
    add-only sign-ins can be left out, and none of them is the profile's admin, technician,
    requester, new starter or a purchasing role holder.
    """
    if not emails:
        return profile
    gone = set(emails)
    return replace(
        profile,
        sign_ins=tuple(p for p in profile.sign_ins if p.email not in gone),
        sign_in_groups={k: v for k, v in profile.sign_in_groups.items() if k not in gone},
        sign_in_places={k: v for k, v in profile.sign_in_places.items() if k not in gone},
        sign_in_roles={k: v for k, v in profile.sign_in_roles.items() if k not in gone},
        sign_in_titles={k: v for k, v in profile.sign_in_titles.items() if k not in gone},
        # Group name to its lead's e-mail: the lead is what may be left out (lane A's note).
        group_leads={k: v for k, v in profile.group_leads.items() if v not in gone},
    )


async def _seed_totp(
    client: httpx.AsyncClient, realm: str, headers: dict[str, str], user_id: str
) -> list[dict[str, object]]:
    """The user's authenticators the seed made (labelled TOTP_LABEL), never anyone else's."""
    found = await client.get(f"{realm}/users/{user_id}/credentials", headers=headers)
    found.raise_for_status()
    return [
        c
        for c in found.json()
        if c.get("type") == "otp" and SEED_TOTP_LABEL.fullmatch(str(c.get("userLabel") or ""))
    ]


async def _left_alone(
    client: httpx.AsyncClient, realm: str, headers: dict[str, str], profile: Profile
) -> dict[str, str]:
    """Add-only sign-ins whose user exists but was not made by the seed: e-mail to user ID.

    D-255 (lane C's condition): the seed makes such a persona once. A user with its e-mail that
    has neither the seed's attribute nor the seed's authenticator was made by someone else and
    is left exactly as it is.
    """
    found: dict[str, str] = {}
    for person in (p for p in profile.sign_ins if p.add_only):
        users = await client.get(
            f"{realm}/users", params={"email": person.email, "exact": "true"}, headers=headers
        )
        users.raise_for_status()
        if users.json():
            user = users.json()[0]
            user_id = str(user["id"])
            if (user.get("attributes") or {}).get(SEED_ATTRIBUTE) == ["true"]:
                continue
            if not await _seed_totp(client, realm, headers, user_id):
                found[person.email] = user_id
    return found


async def _drop_seed_totp(
    client: httpx.AsyncClient, realm: str, headers: dict[str, str], user_id: str
) -> bool:
    """Remove the seed's own authenticators from a sign-in that is no longer a persona."""
    mine = await _seed_totp(client, realm, headers, user_id)
    for credential in mine:
        gone = await client.delete(
            f"{realm}/users/{user_id}/credentials/{credential['id']}", headers=headers
        )
        gone.raise_for_status()
    return bool(mine)


async def _clear_enrol(
    client: httpx.AsyncClient, realm: str, headers: dict[str, str], user_id: str
) -> str:
    """Drop a pending two-step set-up from a persona that holds its authenticator (D-151).

    SupportX adds Keycloak's enrol actions once a tenant's grace period ends to everyone it has
    not seen enrol, and Keycloak then refuses the persona's password grant ("not fully set up").
    The persona is enrolled, so the actions go; SupportX records it as enrolled (step 3).
    """
    found = await client.get(f"{realm}/users/{user_id}", headers=headers)
    found.raise_for_status()
    user = found.json()
    pending = [a for a in user.get("requiredActions") or [] if a in mfa_rules.ENROL_ACTIONS]
    if not pending:
        return ""
    kept = [a for a in user["requiredActions"] if a not in mfa_rules.ENROL_ACTIONS]
    put = await client.put(
        f"{realm}/users/{user_id}", headers=headers, json={**user, "requiredActions": kept}
    )
    put.raise_for_status()
    return " (cleared a pending two-step set-up)"


def _persona(person: SignIn, profile: Profile) -> quick.Persona | None:
    """The sign-in's quick sign-in persona, only if it is this profile's tenant's (D-242).

    Each tenant's personas are enrolled from that tenant's own key (`profile.totp_key_env`), so
    a persona of another tenant is never enrolled here, whatever key this run has.
    """
    who = quick.persona_by_email(person.email)
    return who if who is not None and who.tenant == profile.slug else None


async def _ensure_totp(  # noqa: PLR0913, PLR0917 - the realm call context and the person, explicit
    client: httpx.AsyncClient,
    realm: str,
    headers: dict[str, str],
    user_id: str,
    person: SignIn,
    key: str,
    profile: Profile = SHOWCASE,
) -> bool:
    """A dev-only TOTP authenticator for a pre-enrolled persona (D-151); True if made now.

    Keycloak has no admin call that adds an OTP credential, so the user is re-imported (partial
    import, OVERWRITE: the same ID) with it. The secret is derived from the dev .env's key and is
    never printed or logged; the credential's label keeps only a fingerprint of the key.
    """
    who = _persona(person, profile)
    if who is None or not who.enrolled:
        return False
    value = quick.totp_value(key.encode(), person.email)
    fingerprint = hashlib.sha256(f"{key}:{person.email.lower()}".encode()).hexdigest()[:16]
    label = f"{TOTP_LABEL} {fingerprint}"
    credentials = await client.get(f"{realm}/users/{user_id}/credentials", headers=headers)
    credentials.raise_for_status()
    if any(c.get("type") == "otp" and c.get("userLabel") == label for c in credentials.json()):
        return False
    found = await client.get(f"{realm}/users/{user_id}", headers=headers)
    found.raise_for_status()
    user = found.json()
    user["credentials"] = [
        {
            "type": "otp",
            "userLabel": label,
            "secretData": json.dumps({"value": value}),
            "credentialData": json.dumps(
                {"subType": "totp", "digits": quick.TOTP_DIGITS, "counter": 0,
                 "period": quick.TOTP_PERIOD, "algorithm": "HmacSHA1"}
            ),
        }
    ]  # fmt: skip
    imported = await client.post(
        f"{realm}/partialImport",
        headers=headers,
        json={"ifResourceExists": "OVERWRITE", "users": [user]},
    )
    if imported.status_code >= 400:  # noqa: PLR2004 - HTTP error range
        msg = f"Keycloak refused the authenticator for {person.email}: {imported.status_code}"
        raise SeedError(msg)  # never the body: it could echo the secret
    return True


# --- 3. First sign-in ------------------------------------------------------------------------


async def sign_in_once(
    database: Database,
    subjects: Mapping[str, str],
    pre_enrolled: Sequence[str] = (),
    profile: Profile = SHOWCASE,
    unenrolled: Sequence[str] = (),
) -> dict[str, uuid.UUID]:
    """Each sign-in's SupportX person, made or linked as a first login would.

    The personas holding the dev authenticator are recorded as enrolled, as a sign-in would
    after Keycloak reported their credential, so the schedule never asks them to set it up.
    """
    users: dict[str, uuid.UUID] = {}
    for person in profile.sign_ins:
        identity = Identity(
            subject=subjects[person.email],
            email=person.email,
            display_name=f"{person.first_name} {person.last_name}",
            locale="en",
            roles=person.roles,
            memberships=(),
            keycloak_session_id=None,
        )
        provisioned = await provision_user(
            database,
            profile.tenant_id,
            identity,
            datetime.now(UTC),
            client="console",
            reason="login",
        )
        users[person.email] = provisioned.user_id
    enrolled = [users[email] for email in pre_enrolled if email in users]
    if enrolled:
        async with database.tenant_session(TenantContext(profile.tenant_id)) as session:
            await session.execute(
                update(User)
                .where(User.id.in_(enrolled), User.mfa_enrolled_at.is_(None))
                .values(mfa_enrolled_at=datetime.now(UTC))
            )
    # D-255: the seed's authenticator was removed now, so the enrolment it stood for goes too (a
    # person who enrolled their own is recorded again at their next sign-in).
    forgotten = [users[email] for email in unenrolled if email in users]
    if forgotten:
        async with database.tenant_session(TenantContext(profile.tenant_id)) as session:
            await session.execute(
                update(User).where(User.id.in_(forgotten)).values(mfa_enrolled_at=None)
            )
    return users


# --- 4. Through the public API ---------------------------------------------------------------


@asynccontextmanager
async def console_api(
    settings: Settings, contexts: Mapping[uuid.UUID, TenantContext]
) -> AsyncIterator[httpx.AsyncClient]:
    """The API in process; each request acts as the person its seed header names."""
    app: FastAPI = create_app(settings, ModuleRegistry.from_specs(discover_modules()))

    async def resolve(request: Request) -> TenantContext | None:
        named = request.headers.get(SEED_HEADER)
        context = None if named is None else contexts.get(uuid.UUID(named))
        if context is not None:
            # The seed acts for the people it names in its own app, which is never served: as
            # a browser that confirmed just now, so sensitive routes (role grants, REQ-SEC-027's
            # RecentAuth) let it through as they let a person who has just signed in. Only for
            # a person it knows: anything else resolves to nobody, with nothing recorded.
            record_freshness(request, SignInFreshness(interactive=True, recent=True))
        return context

    async with app.router.lifespan_context(app):
        # This app object is the seed's own and is never served: only it trusts the header.
        setattr(app.state, SESSION_RESOLVER_STATE, resolve)
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=True)
        async with httpx.AsyncClient(transport=transport, base_url="http://seed") as client:
            yield client


# The creates whose records step 5 may move (releases never: their stage history keeps its dates).
# The history step's changes are noted too (on its own helper's list; the base seed makes none).
BACKDATED_CREATES = frozenset({"/api/v1/incidents", lane_a.SR, "/api/v1/problems", history.CHANGES})


class Api:
    """Calls as one person; a refusal stops the seed with what was refused.

    `made` collects the id of every record this run created through BACKDATED_CREATES (shared
    by `as_user`): step 5 moves those and nothing else.
    """

    def __init__(
        self, client: httpx.AsyncClient, user: uuid.UUID, made: list[uuid.UUID] | None = None
    ) -> None:
        self.client = client
        self.headers = {SEED_HEADER: str(user)}
        self.made: list[uuid.UUID] = [] if made is None else made

    def as_user(self, user: uuid.UUID) -> "Api":
        """The same API, acting as someone else."""
        return Api(self.client, user, self.made)

    async def call(  # noqa: PLR0913 - one request helper for every endpoint
        self,
        method: str,
        path: str,
        *,
        json: Any = None,  # noqa: ANN401 - request bodies of every endpoint
        params: Mapping[str, Any] | None = None,
        idempotency: str | None = None,
        version: int | None = None,
    ) -> Any:  # noqa: ANN401 - the endpoint's JSON
        """One request as this person; the JSON answer, or SeedError on a refusal."""
        headers = dict(self.headers)
        if idempotency is not None:
            headers["Idempotency-Key"] = idempotency
        if version is not None:
            headers["If-Match"] = f'"{version}"'
        response = await self.client.request(
            method, path, json=json, params=params, headers=headers
        )
        if response.status_code >= 400:  # noqa: PLR2004 - HTTP error range
            msg = f"{method} {path} was refused: {response.status_code} {response.text[:300]}"
            raise SeedError(msg)
        body: Any = response.json() if response.content else None
        if (
            isinstance(body, dict)
            and method == "POST"
            and path in BACKDATED_CREATES
            and response.status_code == 201  # noqa: PLR2004 - Created
            and response.headers.get(REPLAYED_HEADER) != "true"  # made now, not an earlier run
        ):
            self.made.append(uuid.UUID(body["id"]))
        return body

    async def all_pages(self, path: str, params: Mapping[str, Any] | None = None) -> list[Any]:
        """Every row of a cursor-paged list."""
        rows: list[Any] = []
        cursor: str | None = None
        while True:
            page = await self.call(
                "GET",
                path,
                params={**(params or {}), "limit": 100, **({"cursor": cursor} if cursor else {})},
            )
            rows.extend(page["items"])
            cursor = page.get("next_cursor")
            if not page.get("has_more") or cursor is None:
                return rows


async def ensure_units(
    api: Api, profile: Profile = SHOWCASE
) -> tuple[dict[str, str], dict[str, str]]:
    """Sites and groups by name, made when missing."""
    sites = {s["name"]: s["id"] for s in await api.call("GET", "/api/v1/organization/sites")}
    for name, zone in profile.sites:
        if name not in sites:
            made = await api.call(
                "POST",
                "/api/v1/organization/sites",
                json={"name": name, "time_zone": zone},
                idempotency=profile.key("site", name),
            )
            sites[name] = made["id"]
    groups = {g["name"]: g["id"] for g in await api.call("GET", "/api/v1/organization/groups")}
    for name, at in profile.groups:
        if name not in groups:
            made = await api.call(
                "POST",
                "/api/v1/organization/groups",
                json={"name": name, "site_ids": [sites[s] for s in at]},
                idempotency=profile.key("group", name),
            )
            groups[name] = made["id"]
    return sites, groups


async def ensure_people(
    api: Api,
    sites: Mapping[str, str],
    groups: Mapping[str, str],
    signed_in: Mapping[str, uuid.UUID],
    profile: Profile = SHOWCASE,
) -> dict[str, str]:
    """People by e-mail, made when missing; then group and site memberships."""
    known = {u["email"]: u["id"] for u in await api.all_pages("/api/v1/users") if u.get("email")}
    for person in profile.people:
        if person.email not in known:
            made = await api.call(
                "POST",
                "/api/v1/users",
                json={
                    "first_name": person.first_name,
                    "last_name": person.last_name,
                    "email": person.email,
                    "user_type": person.user_type,
                    "site_id": sites[person.site],
                    "job_title": person.job_title or None,
                    "locale": person.locale,
                    "can_sign_in": False,
                },
                idempotency=profile.key("person", person.email),
            )
            known[person.email] = made["id"]
    memberships = [(p.email, g) for p in profile.people for g in p.groups]
    memberships += [(email, g) for email, gs in profile.sign_in_groups.items() for g in gs]
    for email, group in memberships:
        user = known.get(email) or str(signed_in[email])
        # PUT is idempotent: an existing membership stays as it is.
        await api.call("PUT", f"/api/v1/organization/groups/{groups[group]}/members/{user}")
    for email in profile.sign_in_groups:
        known.setdefault(email, str(signed_in[email]))
    return known


async def _place_people(
    api: Api,
    sites: Mapping[str, str],
    departments: Mapping[str, str],
    signed_in: Mapping[str, uuid.UUID],
    profile: Profile = SHOWCASE,
) -> list[str]:
    """Each sign-in's site, department and manager, changed only where they differ."""
    done: list[str] = []
    for email, (site, department, manager) in profile.sign_in_places.items():
        user = str(signed_in[email])
        person = await api.call("GET", f"/api/v1/users/{user}")
        wanted = {"site_id": sites[site], "department_id": departments[department]}
        if manager is not None:
            wanted["manager_id"] = str(signed_in[manager])
        title = profile.sign_in_titles.get(email)
        if title is not None:
            wanted["job_title"] = title
        changes = {k: v for k, v in wanted.items() if person.get(k) != v}
        if changes:
            await api.call(
                "PATCH", f"/api/v1/users/{user}/person", json=changes, version=person["version"]
            )
            done.append(f"place {email}")
    return done


async def ensure_placements(
    api: Api,
    sites: Mapping[str, str],
    groups: Mapping[str, str],
    signed_in: Mapping[str, uuid.UUID],
    profile: Profile = SHOWCASE,
) -> list[str]:
    """The sign-ins as real people of the organisation (D-151), each only where missing.

    Departments with their heads; each sign-in's site, department and manager; the Service desk
    lead; the SupportX roles; the tenant's own session limits. Through the public API.
    """
    done: list[str] = []
    departments = {
        d["name"]: d["id"] for d in await api.call("GET", "/api/v1/organization/departments")
    }
    for name, site, head in profile.departments:
        if name not in departments:
            made = await api.call(
                "POST",
                "/api/v1/organization/departments",
                json={"name": name, "site_id": sites[site], "head_id": str(signed_in[head])},
                idempotency=profile.key("department", name),
            )
            departments[name] = made["id"]
            done.append(f"department {name}")
    done += await _place_people(api, sites, departments, signed_in, profile)
    for group in await api.call("GET", "/api/v1/organization/groups"):
        lead = profile.group_leads.get(group["name"])
        if lead is not None and group.get("lead_id") != str(signed_in[lead]):
            await api.call(
                "PATCH",
                f"/api/v1/organization/groups/{groups[group['name']]}",
                json={"lead_id": str(signed_in[lead])},
                version=group["version"],
            )
            done.append(f"lead {group['name']}")
    roles = {r["key"]: r["id"] for r in await api.call("GET", "/api/v1/roles")}
    for email, keys in profile.sign_in_roles.items():
        for role in keys:  # PUT is idempotent: a role already held stays
            await api.call("PUT", f"/api/v1/users/{signed_in[email]}/roles/{roles[role]}")
    current = await api.call("GET", "/api/v1/identity/settings")
    if any(current.get(k) != v for k, v in profile.session_limits.items()):
        await api.call(
            "PUT",
            "/api/v1/identity/settings",
            json=dict(profile.session_limits),
            version=current["version"],
        )
        done.append("session limits")
    # Haider 12-27: what technicians see, answered "group" (the default that applies anyway)
    # while nobody has answered it, so the admin pages stop asking. An answer someone gave stays.
    visibility = await api.call("GET", "/api/v1/access-settings")
    if visibility.get("answered_at") is None:
        await api.call(
            "PUT",
            "/api/v1/access-settings",
            json={"technician_scope": "group"},
            version=visibility["version"],
        )
        done.append("technician visibility: group")
    return done


@dataclass(frozen=True)
class Catalogue:
    """What the tenant's incident settings allow: transitions' reasons and closure codes."""

    transitions: list[dict[str, Any]]
    reasons: list[dict[str, Any]]
    closure_codes: list[str]

    def reason(self, action: str, status: str) -> dict[str, Any]:
        """The reason fields a move needs, if any (the first reason of its list)."""
        for move in self.transitions:
            if move["action"] == action and move.get("from_status") in (status, None):
                mode = move.get("reason_mode") or "none"
                if mode == "none":
                    return {}
                body: dict[str, Any] = {"reason_text": "Logged by the showcase seed."}
                codes = [
                    r["code"]
                    for r in self.reasons
                    if r.get("list") == move.get("reason_list") and not r.get("disabled")
                ]
                if codes:
                    body["reason_code"] = codes[0]
                return body
        return {}

    def reassign_reason(self) -> dict[str, Any]:
        """A reassignment reason: moving a record that already has a group to another needs one.

        Routing may already have placed a new incident (by site, REQ-ASG-013), so the seed's own
        assignment can be a move between groups.
        """
        codes = [
            r["code"] for r in self.reasons if r.get("list") == "reassign" and not r.get("disabled")
        ]
        if not codes:
            msg = "no reassign reason is enabled: the seed cannot move a routed incident"
            raise SeedError(msg)
        return {"reason_code": codes[0], "reason_text": "Moved to its team by the showcase seed."}


async def catalogue(api: Api, base: str = "/api/v1/incidents") -> Catalogue:
    """The type's settings the seed's moves need (incidents unless `base` says otherwise)."""
    found = await api.call("GET", f"{base}/settings")
    codes = [c["code"] for c in found["closure_codes"] if not c.get("disabled")]
    return Catalogue(found["transitions"], found["reasons"], codes)


def defined_incidents(
    people: Mapping[str, str], profile: Profile = SHOWCASE
) -> frozenset[tuple[str, str]]:
    """The (subject, requester id) of every incident this seed defines (ensure_incidents' key).

    The one definition of "the seed's own incidents" (QA 2026-11-09): ensure_incidents makes
    them and any later step that changes old showcase incidents must pick only these (with
    is_seed_incident), never every incident in the tenant.
    """
    requesters = [people[p.email] for p in profile.people if p.user_type == "requester"]
    return frozenset(
        (SUBJECTS[n % len(SUBJECTS)][0], requesters[(n * 7) % len(requesters)])
        for n in range(len(STATES))
    )


def is_seed_incident(
    record: Mapping[str, Any], people: Mapping[str, str], profile: Profile = SHOWCASE
) -> bool:
    """Is this incident (an API row) one the seed defines? See defined_incidents."""
    return (record["subject"], record["requester_id"]) in defined_incidents(people, profile)


async def ensure_incidents(  # noqa: C901 - one branch per state, flat
    api: Api,
    people: Mapping[str, str],
    groups: Mapping[str, str],
    signed_in: Mapping[str, uuid.UUID],
    profile: Profile = SHOWCASE,
) -> int:
    """Sixty incidents, each once (by subject and requester); returns how many were made now."""
    existing = {(i["subject"], i["requester_id"]) for i in await api.all_pages("/api/v1/incidents")}
    # VMQA-56: each with its category ("Open by category" shows real ones, not "Not set").
    categories = await history.category_ids(api)
    requesters = [people[p.email] for p in profile.people if p.user_type == "requester"]
    technicians: dict[str, list[str]] = {name: [] for name in groups}
    for person in profile.people:
        for group in person.groups:
            technicians[group].append(people[person.email])
    for email, gs in profile.sign_in_groups.items():
        for group in gs:
            technicians[group].append(str(signed_in[email]))
    rules = await catalogue(api)
    made = 0
    for n, state in enumerate(STATES):
        subject, group, urgency, impact = SUBJECTS[n % len(SUBJECTS)]
        requester = requesters[(n * 7) % len(requesters)]
        if (subject, requester) in existing:
            continue
        record = await api.call(
            "POST",
            "/api/v1/incidents",
            json={
                "subject": subject,
                "requester_id": requester,
                "urgency": urgency,
                "impact": impact,
                "channel": "phone" if n % 3 else "walk_up",
                "description": f"<p>{subject}.</p>",
                **history.known_id(
                    "category_id", categories, history.category_code(subject, group)
                ),
            },
            idempotency=profile.key("incident", str(n)),
        )
        made += 1
        if state == "new":
            continue
        pool = technicians[group]
        technician = pool[n % len(pool)]
        record = await api.call(
            "POST",
            f"/api/v1/incidents/{record['id']}/assign",
            json={
                "group_id": groups[group],
                "technician_id": technician,
                **rules.reason("assign", record["status"]),
                # Routing may have placed it already (by site, REQ-ASG-013): a move needs a reason.
                **(
                    rules.reassign_reason()
                    if record.get("group_id") not in (None, groups[group])
                    else {}
                ),
            },
            version=record["version"],
        )
        if state == "assigned":
            continue
        # A technician who can sign in works their own incidents; the admin moves the others.
        worker = (
            api.as_user(uuid.UUID(technician))
            if technician in {str(u) for u in signed_in.values()}
            else api
        )
        record = await act(worker, rules, record, "start_work")
        await worker.call(
            "POST",
            f"/api/v1/incidents/{record['id']}/conversation",
            json={"kind": "reply", "body": f"<p>{REPLIES[n % len(REPLIES)]}</p>"},
            idempotency=profile.key("reply", str(n)),
        )
        record = await worker.call("GET", f"/api/v1/incidents/{record['id']}")
        if state == "in_progress":
            continue
        if state == "awaiting_requester":
            await act(worker, rules, record, "wait_requester")
            continue
        record = await act(
            worker, rules, record, "resolve", {"resolution": RESOLUTION, "confirm_open_work": True}
        )
        if state == "closed":
            await act(
                worker,
                rules,
                record,
                "close",
                {
                    "closure_code": rules.closure_codes[0] if rules.closure_codes else None,
                    "confirm_open_work": True,
                },
            )
    return made


async def act(
    worker: Api,
    rules: Catalogue,
    record: Mapping[str, Any],
    action: str,
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """One status move with the reason it needs; returns the record after it."""
    moved = await worker.call(
        "POST",
        f"/api/v1/incidents/{record['id']}/actions/{action}",
        json={**rules.reason(action, record["status"]), **(extra or {})},
        version=record["version"],
    )
    return dict(moved)


DASHBOARD = "Showcase overview"


async def ensure_catalog(api: Api, groups: Mapping[str, str]) -> int:
    """The starter drafts get the service desk as their group and are published (D-138)."""
    waiting = await api.call("GET", "/api/v1/catalog/starter")
    if not waiting["drafts"]:
        return 0
    done = await api.call(
        "POST", "/api/v1/catalog/starter/publish", json={"group_id": groups["Service desk"]}
    )
    return int(done["published"])


async def ensure_dashboard(api: Api, profile: Profile = SHOWCASE) -> bool:
    """A shared copy of the built-in Service desk dashboard, once."""
    found = await api.call("GET", "/api/v1/dashboards")
    if any(d.get("name") == DASHBOARD for d in found["items"]):
        return False
    builtin = next((d for d in found["items"] if d.get("builtin")), None)
    await api.call(
        "POST",
        "/api/v1/dashboards",
        json={
            "name": DASHBOARD,
            "shared": True,
            **({"copied_from": builtin["ref"], "body": builtin["body"]} if builtin else {}),
        },
        idempotency=profile.key("dashboard", DASHBOARD),
    )
    return True


# Knowledge for the showcase (QA6-DATA-01): topics with articles, published and in review, in
# English, Arabic and Urdu names. The technician writes them; the admin approves (self-approval is
# off by default, so the author never approves their own).
KB_TOPICS: tuple[Mapping[str, str], ...] = (
    {"en": "Accounts and access", "ar": "الحسابات والوصول", "ur": "اکاؤنٹس اور رسائی"},
    {"en": "Network and VPN", "ar": "الشبكة والشبكة الخاصة", "ur": "نیٹ ورک اور وی پی این"},
    {"en": "Printers", "ar": "الطابعات", "ur": "پرنٹر"},
)
# (topic, title, body, published?)
KB_ARTICLES: tuple[tuple[str, str, str, bool], ...] = (
    (
        "Accounts and access",
        "Reset your password",
        "<p>Open the portal, choose <strong>Forgot password</strong> and follow the e-mail.</p>",
        True,
    ),
    (
        "Accounts and access",
        "Set up two-step sign-in",
        "<p>Install an authenticator app, then scan the code under <em>Profile</em>.</p>",
        True,
    ),
    (
        "Network and VPN",
        "Connect to the VPN from home",
        (
            "<p>Start the VPN client, sign in with your work account and choose "
            "<em>Head office</em>.</p>"
        ),
        True,
    ),
    (
        "Network and VPN",
        "Wi-Fi drops in meeting rooms",
        "<p>Forget the network, then join <em>Office-Secure</em> again with your work account.</p>",
        False,
    ),
    (
        "Printers",
        "Clear a paper jam on floor 3",
        "<p>Open tray 2, remove the sheet slowly and close the front cover.</p>",
        True,
    ),
)


async def ensure_knowledge(admin: Api, author: Api, profile: Profile = SHOWCASE) -> int:
    """Topics and articles once: most published, one waiting in review. Returns articles made."""
    topics = {
        t["names"]["en"]: t["id"] for t in await admin.call("GET", "/api/v1/knowledge/topics")
    }
    for names in KB_TOPICS:
        if names["en"] not in topics:
            made = await admin.call(
                "POST",
                "/api/v1/knowledge/topics",
                json={"names": dict(names)},
                idempotency=profile.key("kb-topic", names["en"]),
            )
            topics[names["en"]] = made["id"]
    have = {a["title"] for a in await admin.call("GET", "/api/v1/knowledge/articles")}
    made_now = 0
    for topic, title, body, published in KB_ARTICLES:
        if title in have:
            continue
        article = await author.call(
            "POST",
            "/api/v1/knowledge/articles",
            json={
                "topic_id": topics[topic],
                "type_code": "how_to",
                "title": title,
                "body_html": body,
            },
            idempotency=profile.key("kb-article", title),
        )
        url = f"/api/v1/knowledge/articles/{article['id']}"
        found = await author.call("GET", url)
        draft = found["drafts"].get("en")
        if draft is None:  # already published on an earlier run (the list keeps titles once)
            continue
        made_now += 1 if draft["status"] == "draft" else 0
        # Each step only from the state before it: a re-run picks up where the last one stopped
        # (the version in review is not in the article list, so its title is not "had").
        if draft["status"] == "draft":
            draft = await author.call(
                "POST", f"{url}/drafts/en/submit", json={"note": "Ready"}, version=draft["version"]
            )
        if published and draft["status"] == "in_review":
            await admin.call("POST", f"{url}/drafts/en/approve", version=draft["version"])
    return made_now


# Two releases in different stages (QA6-DATA-01): one just submitted, one in planning.
RELEASES: tuple[tuple[str, str | None], ...] = (
    ("Payroll system 4.2 upgrade", "submission_accepted"),
    ("VPN client 5.3 rollout", None),
)


async def ensure_releases(admin: Api, requester: str, profile: Profile = SHOWCASE) -> int:
    """The releases once, the first moved on to planning. Returns releases made."""
    have = {r["subject"] for r in await admin.all_pages("/api/v1/releases")}
    made_now = 0
    for subject, move in RELEASES:
        if subject in have:
            continue
        release = await admin.call(
            "POST",
            "/api/v1/releases",
            json={"subject": subject, "requester_id": requester},
            idempotency=profile.key("release", subject),
        )
        made_now += 1
        if move is not None:
            await admin.call(
                "POST",
                f"/api/v1/releases/{release['id']}/moves",
                json={"to_status": move},
                version=release["version"],
            )
    return made_now


async def ensure_po_numbering(admin: Api) -> bool:
    """D-234: the showcase numbers its purchase orders PO-2026-0142 (the bid's screenshots).

    Saved once: a tenant that already chose a format (or this one) is left as it is.
    """
    current = await admin.call("GET", "/api/v1/procurement/settings")
    if current["version"] > 0:
        return False
    await admin.call(
        "PATCH",
        "/api/v1/procurement/settings",
        json={"prefix": "PO", "with_year": True, "padding": 4},
        version=0,
    )
    return True


async def fill_lane_a(  # noqa: PLR0913 - the step's inputs and the profile (D-242), explicit
    admin: Api,
    people: Mapping[str, str],
    groups: Mapping[str, str],
    signed_in: Mapping[str, uuid.UUID],
    report: "Report",
    *,
    profile: Profile = SHOWCASE,
) -> None:
    """Approvers, service requests, problems and rules (tooling/showcase_lane_a.py, QA6-DATA-01)."""
    requesters = [people[p.email] for p in profile.people if p.user_type == "requester"]
    omar = str(signed_in[profile.technician.email])
    sana = str(signed_in[profile.admin.email])
    # Everyone's request needing their manager's approval has a manager who can decide it
    # (QA6-SR-01): Omar for the requesters and the admin. Omar's own go to the admin, the
    # approval administrator (a manager cycle is refused).
    report.managers = await lane_a.ensure_managers(admin, [*requesters, sana], uuid.UUID(omar))
    report.service_requests = await lane_a.ensure_service_requests(
        admin,
        admin.as_user(uuid.UUID(omar)),
        rules=await catalogue(admin, lane_a.SR),
        requesters=requesters,
        worker=(groups["Service desk"], omar),
        admin_id=sana,
    )
    incidents = await admin.all_pages("/api/v1/incidents")
    report.problems = await lane_a.ensure_problems(admin, sana, incidents)
    report.rules = await lane_a.ensure_rules(admin, groups)
    report.featured = await lane_a.ensure_featured(admin)
    report.board_incidents = await lane_a.ensure_board_technicians(
        admin,
        known=people,
        # Where the signed-in technician works (the seed puts Omar at headquarters).
        site_id=str((await admin.call("GET", f"/api/v1/users/{omar}"))["site_id"]),
        group_id=groups["Service desk"],
        requester_id=requesters[0],
    )


@dataclass
class Report:
    """What this run made (empty lists and zero: everything was already there)."""

    tenant: list[str] = field(default_factory=list)
    keycloak: list[str] = field(default_factory=list)
    enrolment: list[str] = field(default_factory=list)  # D-151: one line per persona
    placed: list[str] = field(default_factory=list)  # D-151: departments, places, lead, roles
    incidents: int = 0
    managers: int = 0
    service_requests: int = 0
    problems: int = 0
    rules: int = 0
    board_incidents: int = 0  # WP-046b S3b: more than twelve technicians holding records
    featured: int = 0  # catalog items featured on the portal's home now
    sla_policies: int = 0
    sla_from_creation: int = 0
    dashboard: bool = False
    catalog_published: int = 0
    articles: int = 0
    releases: int = 0
    assets: int = 0  # products, assets, holders, a loan and a group (showcase_assets)
    # VMQA-33: seed assets whose serial someone else's asset holds (left alone, never made).
    asset_clashes: list[str] = field(default_factory=list)
    stock: int = 0  # consumables, their stock, movements and minimum, a booking (WP-049b)
    audit: int = 0  # a running audit, started, with its marks (WP-049b s3)
    scans: int = 0  # scans of one asset through the discovery port (WP-049b s3)
    cmdb: int = 0  # CI types, CIs, relationships, views, subscribers, a rule (showcase_cmdb)
    po_numbering: bool = False  # D-234: PO-YYYY-NNNN saved now
    purchasing: list[str] = field(default_factory=list)  # roles, vendors, contracts (WP-065)
    software: list[str] = field(default_factory=list)  # categories, makers, titles (VMQA-85)
    history: list[str] = field(default_factory=list)  # what the history step made and moved
    # One line per record the history made now (RUN_NOTES_HEADER's columns), for the run notes.
    history_records: list[str] = field(default_factory=list, repr=False)
    backdated: int = 0
    freshened: int = 0  # step 7: seed records moved to read as of today
    # Between the steps only: step 6's candidates and who acts.
    without_sla: list[uuid.UUID] = field(default_factory=list, repr=False, compare=False)
    admin_id: uuid.UUID | None = field(default=None, repr=False, compare=False)
    # Between the steps only: the records step 4 made now, which step 5 may move.
    made: list[uuid.UUID] = field(default_factory=list, repr=False, compare=False)


async def _ensure_scans(settings: Settings, admin: Api, profile: Profile = SHOWCASE) -> int:
    """Scans have no API (discovery calls the assets port): written in this tenant's session."""
    database = Database.from_settings(settings)
    if database is None:
        return 0

    async def record(asset_id: str, days_ago: int, **scan: Any) -> None:  # noqa: ANN401 - scan
        async with database.tenant_session(TenantContext(profile.tenant_id)) as session:
            await record_scan(
                session,
                asset_id=uuid.UUID(asset_id),
                scanned_at=datetime.now(UTC) - timedelta(days=days_ago),
                source=ScanSource.AGENT,
                result=ScanResult(scan["result"]),
                scan_type=None if scan.get("scan_type") is None else ScanType(scan["scan_type"]),
                failure_reason=None
                if scan.get("failure_reason") is None
                else ScanFailure(scan["failure_reason"]),
                changes=scan.get("changes", ()),
            )

    try:
        seeder = admin.headers[SEED_HEADER]
        return await assets.ensure_scans(admin, record, seeder=uuid.UUID(seeder))
    finally:
        await database.dispose()


# How the branding step waits for its logo's malware scan: reading the file's state, at most a
# minute (a test runs the scan sweep itself instead).
BRANDING_WAIT: Callable[[Api], branding.WaitClean] = branding.polling


def _uploader(
    client: httpx.AsyncClient, admin: uuid.UUID, profile: Profile
) -> Callable[[bytes, str], Awaitable[str]]:
    """Upload one branding file as the seed's admin (the files API takes the raw body)."""

    async def upload(content: bytes, name: str) -> str:
        response = await client.post(
            "/api/v1/files",
            params={"owner_type": "branding", "owner_id": str(profile.tenant_id), "name": name},
            content=content,
            headers={
                SEED_HEADER: str(admin),
                "Content-Type": "image/png",
                "Idempotency-Key": profile.key("branding", name),
            },
        )
        if response.status_code >= 400:  # noqa: PLR2004 - HTTP error range
            msg = f"the logo upload was refused: {response.status_code} {response.text[:300]}"
            raise SeedError(msg)
        return str(response.json()["id"])

    return upload


async def fill(  # noqa: C901, PLR0912, PLR0913, PLR0915 - one guarded line per step, flat
    settings: Settings,
    subjects: Mapping[str, str],
    report: Report,
    pre_enrolled: Sequence[str] = (),
    profile: Profile = SHOWCASE,
    *,
    unenrolled: Sequence[str] = (),
) -> None:
    """Steps 3 and 4, inside the running app (sign-in needs its entitlements service).

    Sites, groups, people and placements always run; every later step only when the profile
    lists it (D-242), in this fixed order.
    """
    steps = profile.steps
    contexts: dict[uuid.UUID, TenantContext] = {}
    async with console_api(settings, contexts) as client:
        database = Database.from_settings(settings)
        if database is None:
            msg = "SUPPORTX_DATABASE_URL is not set"
            raise SeedError(msg)
        try:
            signed_in = await sign_in_once(database, subjects, pre_enrolled, profile, unenrolled)
        finally:
            await database.dispose()
        for person in profile.sign_ins:
            uid = signed_in[person.email]
            contexts[uid] = TenantContext(profile.tenant_id, uid, roles=frozenset(person.roles))
        admin = Api(client, signed_in[profile.admin.email], report.made)
        sites, groups = await ensure_units(admin, profile)
        if Step.CATALOG in steps:
            report.catalog_published = await ensure_catalog(admin, groups)
        people = await ensure_people(admin, sites, groups, signed_in, profile)
        report.placed = await ensure_placements(admin, sites, groups, signed_in, profile)
        if Step.SLA_POLICIES in steps:
            # Before the incidents, which take their SLA when they are created (QA9, Haider).
            report.sla_policies = await lane_a.ensure_sla_policies(admin, groups)
        if Step.INCIDENTS in steps:
            report.incidents = await ensure_incidents(admin, people, groups, signed_in, profile)
        if Step.LANE_A in steps:
            await fill_lane_a(admin, people, groups, signed_in, report, profile=profile)
        if Step.DASHBOARD in steps:
            report.dashboard = await ensure_dashboard(admin, profile)
        if Step.KNOWLEDGE in steps:
            author = admin.as_user(signed_in[profile.technician.email])
            report.articles = await ensure_knowledge(admin, author, profile)
        if Step.RELEASES in steps:
            report.releases = await ensure_releases(
                admin, str(signed_in[profile.admin.email]), profile
            )
        if Step.ASSETS in steps:
            # BID-055 seeds: two cost centres with their financial owners, before the assets,
            # so each new asset is made charged to its own (and keeps the seed's version).
            centres, made_centres = await assets.ensure_cost_centres(
                admin,
                profile.key,
                {
                    "it": signed_in[profile.admin.email],
                    "finance": signed_in[profile.purchasing_people[procurement.FINANCE].email],
                },
            )
            report.assets = made_centres + await assets.ensure_assets(
                admin,
                profile.key,
                sites,
                signed_in[profile.requester.email],
                signed_in[profile.new_starter.email],
                seeder=signed_in[profile.admin.email],
                clashes=report.asset_clashes,
                centres=centres,
            )
            # A stack seeded before cost centres: fill the seed's own assets that lack one.
            report.assets += await assets.ensure_owners_and_sites(
                admin, sites, centres, seeder=signed_in[profile.admin.email]
            )
        if Step.STOCK in steps:
            report.stock = await assets.ensure_stock(
                admin,
                profile.key,
                sites,
                signed_in[profile.requester.email],
                seeder=signed_in[profile.admin.email],
            )
        if Step.AUDIT in steps:
            # WP-049b s3: a running audit with marks, and scans through the discovery port.
            report.audit = await assets.ensure_audit(
                admin,
                profile.key,
                sites,
                signed_in[profile.technician.email],
                seeder=signed_in[profile.admin.email],
            )
        if Step.SCANS in steps:
            report.scans = await _ensure_scans(settings, admin, profile)
        if Step.CMDB in steps:
            # WP-053: CIs and their relationships, so the map and the impact tab show real depth.
            report.cmdb = await cmdb.ensure_cmdb(
                admin, profile.key, sites, groups, seeder=signed_in[profile.admin.email]
            )
        if Step.SOFTWARE in steps:
            # VMQA-85: Software > Categories and Titles with something to show (add-only).
            report.software = await software.ensure_software(admin, profile.key)
        if Step.PO_NUMBERING in steps:
            report.po_numbering = await ensure_po_numbering(admin)
        if Step.PURCHASING in steps:
            # WP-065's purchasing demo: the two roles on their people, vendors and three contracts.
            holders = {
                role: signed_in[person.email] for role, person in profile.purchasing_people.items()
            }
            report.purchasing = await procurement.ensure_roles(admin, profile.key, holders)
            report.purchasing += await procurement.ensure_contracts(
                admin, profile.key, signed_in[profile.admin.email], datetime.now(UTC).date()
            )
            # VMQA-83: the support and warranty contracts cover the seed's own laptops.
            own = await assets.seen(admin, signed_in[profile.admin.email])
            report.purchasing += await procurement.ensure_coverage(
                admin,
                {
                    spec.serial: str(own.rows[spec.ref]["id"])
                    for spec in assets.ASSETS
                    if spec.ref in own.rows
                },
            )
        if Step.BANK in steps:
            # D-242: Northwind's purchasing and assets data for the 8 Jan demo (never an order
            # or a receipt: PO-2027-0001 and RCV-1 are the demo's own).
            holders = {
                role: signed_in[person.email] for role, person in profile.purchasing_people.items()
            }
            today = datetime.now(UTC).date()
            if await bank.ensure_settings(admin):
                report.purchasing.append("settings: PKR, Asia/Karachi")
            report.purchasing += await bank.ensure_roles(admin, profile.key, holders)
            report.purchasing += await bank.drop_technician(
                admin, {p.email: signed_in[p.email] for p in BANK_NO_TECHNICIAN}
            )
            report.purchasing += await bank.ensure_cost_centres(
                admin, profile.key, holders[procurement.FINANCE]
            )
            report.purchasing += await bank.ensure_products(admin, profile.key)
            report.purchasing += await bank.ensure_approval_limits(
                admin,
                profile.key,
                {
                    "approver": holders[bank.PURCHASE_APPROVER.name],
                    "finance": holders[procurement.FINANCE],
                },
            )
            report.purchasing += await procurement.ensure_contracts(
                admin,
                profile.key,
                holders[bank.CONTRACT_MANAGER.name],
                today,
                vendor_names=procurement.VENDORS,
                contracts=bank.CONTRACTS,
            )
        if Step.BRANDING in steps:
            # Haider 12-25: the bank's own logo and colour, once, never over its own branding.
            try:
                made = await branding.ensure_branding(
                    admin,
                    _uploader(client, signed_in[profile.admin.email], profile),
                    profile.tenant_id,
                    BRANDING_WAIT(admin),
                )
            except branding.BrandingError as stopped:
                raise SeedError(str(stopped)) from stopped
            if made:
                report.purchasing.append(f"branding: logo and {branding.COLOUR}")
        if Step.HISTORY in steps:
            await fill_history(
                settings,
                client,
                people=people,
                groups=groups,
                signed_in=signed_in,
                report=report,
                profile=profile,
                months=history_months(os.environ),
            )
        report.admin_id = signed_in[profile.admin.email]
        if Step.SLA_FROM_CREATION in steps:
            # Only the seed's own incidents (lane C's shared definition), never others; step 6
            # also checks each was made by the seed's admin.
            report.without_sla = [
                uuid.UUID(i["id"])
                for i in await admin.all_pages("/api/v1/incidents")
                if i["sla_policy_id"] is None and is_seed_incident(i, people, profile)
            ]


def password_problem(password: str) -> str | None:
    """What the realm's password policy would refuse, said before Keycloak is asked."""
    if len(password) < 12:  # noqa: PLR2004 - the realm's minimum length
        return "must be set, 12 characters or more"
    needs = {
        "an upper-case letter": any(c.isupper() for c in password),
        "a lower-case letter": any(c.islower() for c in password),
        "a digit": any(c.isdigit() for c in password),
        "a special character": any(not c.isalnum() for c in password),
    }
    missing = [what for what, ok in needs.items() if not ok]
    return None if not missing else "needs " + ", ".join(missing)


def refuse(slug: str, settings: Settings) -> str | None:
    """Why this run must not go ahead, or None: only a known profile's tenant (D-242)."""
    if slug not in PROFILES:
        known = ", ".join(repr(s) for s in PROFILES)
        tenants = "tenant" if len(PROFILES) == 1 else "tenants"
        return f"this seed only fills the {tenants} {known}, never {slug!r}"
    if settings.profile == "production":
        return "refusing to run against production"
    return None


async def run(settings: Settings, keycloak: KeycloakTarget, profile: Profile = SHOWCASE) -> Report:
    """All the steps the profile runs (D-242), in their fixed order."""
    report = Report()
    migrator = settings.migration_database_url
    if migrator is None or settings.database_url is None:
        msg = "SUPPORTX_DATABASE_URL and SUPPORTX_MIGRATION_DATABASE_URL must be set"
        raise SeedError(msg)
    report.tenant = await ensure_tenant(migrator.get_secret_value(), profile)
    async with httpx.AsyncClient(base_url=keycloak.base_url, timeout=20) as client:
        found = await ensure_keycloak(client, keycloak, profile)
    report.keycloak = found.made
    report.enrolment = found.enrolment
    await fill(
        settings,
        found.subjects,
        report,
        found.pre_enrolled,
        without(profile, found.left_alone),
        unenrolled=found.unenrolled,
    )
    if Step.BACKDATE in profile.steps:
        report.backdated = await backdate(migrator.get_secret_value(), report.made, profile)
    if Step.SLA_FROM_CREATION in profile.steps:
        report.sla_from_creation = await sla_from_creation(
            settings, profile.tenant_id, report.admin_id, report.without_sla, profile
        )
    if Step.FRESHEN in profile.steps:
        report.freshened = await freshen(
            settings, profile.tenant_id, now=datetime.now(UTC), profile=profile
        )
    return report


# Who and where for step 6's audit entries: the seed through the service, not a browser.
SEED_FACTS = RequestFacts(
    client=AuditClient.API, request_id=None, ip=None, user_agent="supportx-showcase-seed"
)


async def sla_from_creation(
    settings: Settings,
    tenant_id: uuid.UUID,
    admin_id: uuid.UUID | None,
    candidates: Sequence[uuid.UUID],
    profile: Profile = SHOWCASE,
) -> int:
    """Step 6: each incident without an SLA gets its SLA from creation; how many changed.

    Each in its own transaction with `app.tenant_id` set (RLS applies), with its audit entry.
    """
    if tenant_id != profile.tenant_id:  # the profile's tenant only, whatever a caller passes
        msg = f"SLAs from creation are only for the {profile.slug} tenant, not {tenant_id}"
        raise SeedError(msg)
    if admin_id is None or not candidates:
        return 0
    database = Database.from_settings(settings)
    if database is None:
        msg = "SUPPORTX_DATABASE_URL is not set"
        raise SeedError(msg)
    roles = frozenset(profile.admin.roles)
    now = datetime.now(UTC)
    changed = 0
    try:
        for record_id in candidates:
            async with database.tenant_session(
                TenantContext(profile.tenant_id, admin_id, roles=roles)
            ) as session:
                if await apply_sla_from_creation(session, record_id, now=now, created_by=admin_id):
                    # What fell due on the way (breaches, warnings) fires now, as the SLA
                    # waker would within its minute: the record shows its true state at once.
                    await sla.fire(session, record_id, now=now)
                    await record_audit(
                        session,
                        action_code="incident.sla_applied_from_creation",
                        facts=SEED_FACTS,
                        object_type="incident",
                        object_id=record_id,
                    )
                    changed += 1
    finally:
        await database.dispose()
    return changed


async def _rebase_and_stamp(
    session: Any,  # noqa: ANN401 - a tenant AsyncSession
    code: str,
    record_id: uuid.UUID,
    *,
    now: datetime,
    tenant_id: uuid.UUID,
) -> None:
    """Set a moved record's open clocks right (`sla.rebase`) and stamp them on the record."""
    stamp = await sla.rebase(session, code, record_id, now=now)
    await session.execute(
        text(
            "UPDATE work_items SET first_response_due_at = :frd,"
            " resolution_due_at = :rd, first_response_sla_state = :frs,"
            " resolution_sla_state = :rs, first_response_breached = :frb,"
            " resolution_breached = :rb, updated_at = :now, version = version + 1"
            " WHERE tenant_id = :t AND id = :id"
            " AND (first_response_due_at, resolution_due_at, first_response_sla_state,"
            "      resolution_sla_state, first_response_breached, resolution_breached)"
            "     IS DISTINCT FROM (:frd, :rd, :frs, :rs, :frb, :rb)"
        ),
        {
            "frd": stamp.first_response_due_at,
            "rd": stamp.resolution_due_at,
            "frs": stamp.first_response_sla_state,
            "rs": stamp.resolution_sla_state,
            "frb": stamp.first_response_breached,
            "rb": stamp.resolution_breached,
            "now": now,  # stamped again now (QA WP-029 BUG-05: every write)
            "t": tenant_id,
            "id": record_id,
        },
    )


# --- 4b. History (coordinator, 2026-12-24) -----------------------------------------------------

HISTORY_MONTHS_ENV = "SUPPORTX_SHOWCASE_HISTORY_MONTHS"


def history_months(env: Mapping[str, str]) -> int:
    """How many months of history to make: the environment's number, else the default."""
    raw = env.get(HISTORY_MONTHS_ENV, "").strip()
    if not raw:
        return history.MONTHS_DEFAULT
    if not raw.isdigit() or not 1 <= int(raw) <= history.MONTHS_MAX:
        msg = f"{HISTORY_MONTHS_ENV} must be a whole number within 1..{history.MONTHS_MAX}"
        raise SeedError(msg)
    return int(raw)


async def _move_each(
    migrator_url: str, deltas: Mapping[uuid.UUID, timedelta], profile: Profile
) -> int:
    """Move each record by its own delta (step 5's shift: every timestamp of it and its rows).

    Only the ids given, which the caller made in this run; the profile's tenant only.
    """
    if not deltas:
        return 0
    conn = await asyncpg.connect(migrator_url)
    try:
        async with conn.transaction():
            await conn.execute(
                "SELECT set_config('app.tenant_id', $1, true)", str(profile.tenant_id)
            )
            await conn.execute(
                "CREATE TEMP TABLE showcase_shift (id uuid PRIMARY KEY, delta interval)"
                " ON COMMIT DROP"
            )
            await conn.executemany(
                "INSERT INTO showcase_shift (id, delta) VALUES ($1, $2)", list(deltas.items())
            )
            return await _shift(conn, tenant_id=profile.tenant_id)
    finally:
        await conn.close()


async def _created_at(
    migrator_url: str, ids: Sequence[uuid.UUID], profile: Profile
) -> dict[uuid.UUID, datetime]:
    conn = await asyncpg.connect(migrator_url)
    try:
        async with conn.transaction():
            await conn.execute(
                "SELECT set_config('app.tenant_id', $1, true)", str(profile.tenant_id)
            )
            rows = await conn.fetch(
                "SELECT id, created_at FROM work_items"
                " WHERE tenant_id = $1 AND id = ANY($2::uuid[])",
                profile.tenant_id,
                list(ids),
            )
        return {r["id"]: r["created_at"] for r in rows}
    finally:
        await conn.close()


async def _display_ids(
    migrator_url: str, ids: Sequence[uuid.UUID], profile: Profile
) -> dict[uuid.UUID, str]:
    conn = await asyncpg.connect(migrator_url)
    try:
        async with conn.transaction():
            await conn.execute(
                "SELECT set_config('app.tenant_id', $1, true)", str(profile.tenant_id)
            )
            rows = await conn.fetch(
                "SELECT id, display_id FROM work_items"
                " WHERE tenant_id = $1 AND id = ANY($2::uuid[])",
                profile.tenant_id,
                list(ids),
            )
        return {r["id"]: r["display_id"] for r in rows}
    finally:
        await conn.close()


async def _history_records(
    migrator_url: str,
    profile: Profile,
    plans: Sequence[history.Planned],
    seeder: uuid.UUID,
) -> dict[uuid.UUID, bool]:
    """The history's own incidents and requests (any run), and whether each breached.

    Never chosen by subject alone (lane B's #1086 review): a hand-raised record may share a
    history subject. Each history record is the seeder's, placed at exactly its planned start
    (the plan is pure and stable per month), so only a record of that subject, made by the
    seeder, created at exactly that moment is one; anything else is left as it is.
    """
    planned = {(p.subject, p.start) for p in plans if p.kind in {"incident", "request"}}
    subjects = sorted({subject for subject, _ in planned})
    conn = await asyncpg.connect(migrator_url)
    try:
        async with conn.transaction():
            await conn.execute(
                "SELECT set_config('app.tenant_id', $1, true)", str(profile.tenant_id)
            )
            rows = await conn.fetch(
                "SELECT id, subject, created_at, coalesce(resolution_breached, false) AS breached"
                " FROM work_items WHERE tenant_id = $1 AND subject = ANY($2::text[])"
                " AND created_by = $3 AND type IN ('incident', 'service_request')"
                " AND resolved_at IS NOT NULL",
                profile.tenant_id,
                subjects,
                seeder,
            )
        return {r["id"]: r["breached"] for r in rows if (r["subject"], r["created_at"]) in planned}
    finally:
        await conn.close()


# An invite is sent a few minutes after its record resolved; its answer comes hours later. Only
# invites still dated after this much past their record are placed, so a re-run moves none.
CSAT_SENT_AFTER = timedelta(minutes=5)
CSAT_PLACED_WITHIN = timedelta(days=2)


async def _place_csat(migrator_url: str, profile: Profile, records: Sequence[uuid.UUID]) -> int:
    """Date the history's invites and answers by their record, not by when the seed ran.

    The invite's expiry stays (step 5's reason for leaving survey_invites alone): only when it
    was sent and answered move. Returns the invites and answers placed now.
    """
    conn = await asyncpg.connect(migrator_url)
    try:
        async with conn.transaction():
            await conn.execute(
                "SELECT set_config('app.tenant_id', $1, true)", str(profile.tenant_id)
            )
            # Sent: once, while still dated by the seed's run (an invite may come before or
            # after its record was placed, as the consumer gets to it).
            sent = await conn.execute(
                "UPDATE survey_invites i SET sent_at = w.resolved_at + $3::interval"
                " FROM work_items w WHERE w.tenant_id = $1 AND i.tenant_id = $1"
                " AND w.id = i.work_item_id AND w.id = ANY($2::uuid[])"
                " AND i.sent_at > w.resolved_at + $4::interval",
                profile.tenant_id,
                list(records),
                CSAT_SENT_AFTER,
                CSAT_PLACED_WITHIN,
            )
            # Answered: in the run after (pass 2), so on its own; 2 to 47 hours after resolving.
            invites = await conn.execute(
                "UPDATE survey_invites i SET answered_at = w.resolved_at"
                " + make_interval(hours => 2 + (abs(hashtext(i.id::text)::bigint) % 46)::int)"
                " FROM work_items w WHERE w.tenant_id = $1 AND i.tenant_id = $1"
                " AND w.id = i.work_item_id AND w.id = ANY($2::uuid[])"
                " AND i.answered_at > w.resolved_at + $3::interval",
                profile.tenant_id,
                list(records),
                CSAT_PLACED_WITHIN,
            )
            answers = await conn.execute(
                "UPDATE survey_responses r SET answered_at = i.answered_at"
                " FROM survey_invites i WHERE r.tenant_id = $1 AND i.tenant_id = $1"
                " AND r.invite_id = i.id AND i.work_item_id = ANY($2::uuid[])"
                " AND i.answered_at IS NOT NULL AND r.answered_at <> i.answered_at",
                profile.tenant_id,
                list(records),
            )
        return sum(int(done.split()[-1]) for done in (sent, invites, answers))
    finally:
        await conn.close()


# Haider, 12-25: every record the history makes is logged (display ID, seed key, id), so it can
# be found later. One tab-separated line each, appended to this file by the CLI (add-only).
RUN_NOTES_ENV = "SUPPORTX_SHOWCASE_RUN_NOTES"
RUN_NOTES_DEFAULT = "showcase-history-records.tsv"
RUN_NOTES_HEADER = "display_id\tkind\tmonth\tseed_key\tid"


async def fill_history(  # noqa: PLR0913 - the step's lookups, explicit
    settings: Settings,
    client: httpx.AsyncClient,
    *,
    people: Mapping[str, str],
    groups: Mapping[str, str],
    signed_in: Mapping[str, uuid.UUID],
    report: "Report",
    profile: Profile = SHOWCASE,
    months: int = history.MONTHS_DEFAULT,
    now: datetime | None = None,
) -> history.HistoryMade:
    """The history step: make and work each planned record, age it, resolve it, place it.

    Its own API helper (its own list of what it made now), so step 5 never moves a history
    record; only the ids made in this run are aged and placed.
    """
    migrator = settings.migration_database_url
    database = Database.from_settings(settings)
    if migrator is None or database is None:
        msg = "SUPPORTX_MIGRATION_DATABASE_URL and SUPPORTX_DATABASE_URL must be set"
        raise SeedError(msg)
    moment = now or datetime.now(UTC)
    admin_id = signed_in[profile.admin.email]
    api = Api(client, admin_id, [])
    technicians: dict[str, list[str]] = {name: [] for name in groups}
    for person in profile.people:
        for group in person.groups:
            technicians[group].append(people[person.email])
    for email, gs in profile.sign_in_groups.items():
        for group in gs:
            technicians[group].append(str(signed_in[email]))
    personas = [str(signed_in[p.email]) for p in (profile.requester, profile.new_starter)]
    cast = history.Cast(
        requesters=[people[p.email] for p in profile.people if p.user_type == "requester"],
        personas=personas,
        technicians={name: pool for name, pool in technicians.items() if pool},
        groups=groups,
        signed_in=frozenset(str(u) for u in signed_in.values()),
        approver=str(signed_in[profile.technician.email]),
    )
    incident_rules = await catalogue(api)
    request_rules = await catalogue(api, lane_a.SR)
    change_rules = await catalogue(api, history.CHANGES)
    # Pass 1 of satisfaction: the survey sends from here on, so the history's closures get invites.
    surveyed = await history.ensure_csat(api, profile.key("history", "csat"))
    made = await history.ensure_history(
        api,
        approver=api.as_user(signed_in[profile.technician.email]),
        rules=incident_rules,
        request_rules=request_rules,
        change_rules=change_rules,
        cast=cast,
        plans=history.plan(moment, months),
        key=profile.key,
    )
    worked = [*made.incidents, *made.requests]
    url = migrator.get_secret_value()
    # Aged by their planned time, so resolving now takes that long; clocks set from their start.
    await _move_each(url, {i: -timedelta(hours=p.hours) for i, p in worked}, profile)
    try:
        for record_id, planned in worked:
            code = "incident" if planned.kind == "incident" else "service_request"
            async with database.tenant_session(TenantContext(profile.tenant_id)) as session:
                await _rebase_and_stamp(
                    session, code, record_id, now=moment, tenant_id=profile.tenant_id
                )
    finally:
        await database.dispose()
    await history.resolve_incidents(api, incident_rules, made.incidents)
    await history.resolve_requests(api, request_rules, made.requests)
    # Placed in their months: each creation lands on its planned start, its life with it.
    created = await _created_at(url, [i for i, _ in made.all], profile)
    placed = await _move_each(
        url, {i: p.start - created[i] for i, p in made.all if i in created}, profile
    )
    # Pass 2: the invites the last run's closures got are answered now, and placed in time.
    sign_in = [api.as_user(signed_in[p.email]) for p in (profile.requester, profile.new_starter)]
    breached = await _history_records(url, profile, history.plan(moment, months), admin_id)
    answered = await history.answer_csat(sign_in, breached)
    csat_placed = await _place_csat(url, profile, list(breached))
    shown = await _display_ids(url, [i for i, _ in made.all], profile)
    report.history_records = [
        f"{shown.get(i, '?')}\t{p.kind}\t{p.month}\t{profile.key(*p.key)}\t{i}" for i, p in made.all
    ]
    report.history = [
        f"{len(made.incidents)} incidents ({made.majors} major)",
        f"{len(made.requests)} service requests",
        f"{len(made.changes)} changes",
        f"{placed} placed in their months",
        f"satisfaction survey published now: {surveyed}",
        f"{len(answered)} satisfaction answers (sign-in requesters; a later run answers the rest)",
        f"{csat_placed} invites and answers placed after their record",
    ]
    return made


# --- 7. Fresh dates (Haider, 2026-11-10) ------------------------------------------------------

# A move shorter than this is no move: a re-run the same day changes nothing.
FRESHEN_MIN = timedelta(hours=12)
DONE_CATEGORIES = ("resolved", "closed", "canceled")


def freshened_created(display_number: int, status_category: str, now: datetime) -> datetime:
    """Where a seed record's creation lands: open ones recent, done ones spread out.

    Open and paused records: 30 minutes to 20 hours ago, so most are running or at risk and
    only those with the shortest targets are past due. Resolved, closed and canceled: 3 to 30
    days ago. By display number, so each record lands in the same place on every re-seed.
    """
    if status_category in DONE_CATEGORIES:
        return now - timedelta(days=3 + (display_number * 5) % 27, hours=display_number % 9)
    return now - timedelta(minutes=30 + (display_number * 47) % 1170)


async def _seed_owned(
    conn: asyncpg.Connection, profile: Profile = SHOWCASE
) -> list[asyncpg.Record]:
    """The seed's own records, untouched by anyone else (lane C's rule for step 7).

    Defined by the seed (`is_seed_incident`; lane A's request and problem subjects), made by
    one of its sign-ins, and with no history written by any other person. Never a release.
    """
    people = {
        r["email"]: str(r["id"])
        for r in await conn.fetch(
            "SELECT email, id FROM users WHERE tenant_id = $1 AND email = ANY($2::text[])",
            profile.tenant_id,
            [p.email for p in profile.people],
        )
    }
    sign_ins = [
        r["id"]
        for r in await conn.fetch(
            "SELECT id FROM users WHERE tenant_id = $1 AND email = ANY($2::text[])",
            profile.tenant_id,
            [s.email for s in profile.sign_ins],
        )
    ]
    requests = {s for s, *_ in (*lane_a.REQUESTS, *lane_a.LOCAL_REQUESTS)} | lane_a.FIRST_SUBJECTS
    problems = {p[0] for p in lane_a.PROBLEMS}
    rows = await conn.fetch(
        "SELECT w.id, w.type, w.subject, w.requester_id, w.display_number, w.status_category,"
        "       w.created_at"
        "  FROM work_items w"
        " WHERE w.tenant_id = $1 AND w.type <> 'release' AND w.deleted_at IS NULL"
        "   AND w.created_by = ANY($2::uuid[])"
        "   AND NOT EXISTS (SELECT 1 FROM field_changes f"
        "                    WHERE f.tenant_id = $1 AND f.record_type = 'work_item'"
        "                      AND f.record_id = w.id AND f.actor_id IS NOT NULL"
        # field_changes.actor_id is text (a person, or a service's id): compared as text.
        "                      AND NOT (f.actor_id = ANY($2::uuid[]::text[])))",
        profile.tenant_id,
        sign_ins,
    )

    def defined(row: asyncpg.Record) -> bool:
        if row["type"] == "incident":
            # Lane A's board technicians' incidents (WP-046b S3b) are the seed's own too.
            return row["subject"] in lane_a.BOARD_SUBJECTS or (
                len(people) == len(profile.people)
                and is_seed_incident(
                    {"subject": row["subject"], "requester_id": str(row["requester_id"])},
                    people,
                    profile,
                )
            )
        if row["type"] == "service_request":
            return row["subject"] in requests
        if row["type"] == "problem":
            return row["subject"] in problems
        return False

    return [row for row in rows if defined(row)]


async def freshen(
    settings: Settings, tenant_id: uuid.UUID, *, now: datetime, profile: Profile = SHOWCASE
) -> int:
    """Step 7: the seed's own records move so the demo reads as of today; how many moved.

    Each record moves as a whole by one delta (step 5's shift: every timestamp of it and of
    its rows), its creation landing where `freshened_created` says; a later time (the seed's
    own SLA stamps of today) is held at now, never moved into the future. Then its SLA clocks are
    set right through the sla module (`rebase`: due moments from their start on their
    calendars, the state from now, silently) and stamped on the record. The showcase tenant
    only, in its own RLS context; audit, outbox and events are never touched.
    """
    if tenant_id != profile.tenant_id:  # the profile's tenant only, whatever a caller passes
        msg = f"fresh dates are only for the {profile.slug} tenant, not {tenant_id}"
        raise SeedError(msg)
    migrator = settings.migration_database_url
    if migrator is None:
        msg = "SUPPORTX_MIGRATION_DATABASE_URL is not set"
        raise SeedError(msg)
    moves: list[tuple[uuid.UUID, str, timedelta]] = []
    owned: list[tuple[uuid.UUID, str]] = []
    moved = 0
    conn = await asyncpg.connect(migrator.get_secret_value())
    try:
        async with conn.transaction():
            await conn.execute(
                "SELECT set_config('app.tenant_id', $1, true)", str(profile.tenant_id)
            )
            for row in await _seed_owned(conn, profile):
                owned.append((row["id"], row["type"]))
                land = freshened_created(row["display_number"], row["status_category"], now)
                delta = land - row["created_at"]
                if abs(delta) >= FRESHEN_MIN:
                    moves.append((row["id"], row["type"], delta))
        if moves:
            async with conn.transaction():
                await conn.execute(
                    "SELECT set_config('app.tenant_id', $1, true)", str(profile.tenant_id)
                )
                await conn.execute(
                    "CREATE TEMP TABLE showcase_shift (id uuid PRIMARY KEY, delta interval)"
                    " ON COMMIT DROP"
                )
                await conn.executemany(
                    "INSERT INTO showcase_shift (id, delta) VALUES ($1, $2)",
                    [(record_id, delta) for record_id, _, delta in moves],
                )
                moved = await _shift(conn, cap=now, tenant_id=profile.tenant_id)
    finally:
        await conn.close()
    database = Database.from_settings(settings)
    if database is None:
        msg = "SUPPORTX_DATABASE_URL is not set"
        raise SeedError(msg)
    try:
        async with database.tenant_session(TenantContext(profile.tenant_id)) as session:
            # Every seed record, moved now or not (lanes B and C): a rebase that failed after
            # an earlier move is finished by the next run; on clocks already right it changes
            # nothing.
            for record_id, code in owned:
                await _rebase_and_stamp(
                    session, code, record_id, now=now, tenant_id=profile.tenant_id
                )
    finally:
        await database.dispose()
    return moved


def _settings_totp_key(settings: Settings, profile: Profile) -> str | None:
    """The API's own setting of this profile's TOTP key (D-242: the bank's, or the showcase's)."""
    key = settings.bank_totp_key if profile.slug == BANK.slug else settings.showcase_totp_key
    return key.get_secret_value() if key is not None else None


def main(argv: Sequence[str]) -> int:  # pragma: no cover - thin CLI over the tested steps
    """`python -m tooling.showcase_seed showcase`."""
    settings = Settings.load(service_name="supportx-showcase-seed")
    slug = argv[0] if argv else SLUG
    why = refuse(slug, settings)
    if why is not None:
        sys.stderr.write(f"showcase seed: {why}\n")
        return 2
    profile = PROFILES[slug]
    env = os.environ
    password = env.get(profile.password_env, "")
    weak = password_problem(password)
    if weak is not None:
        sys.stderr.write(f"showcase seed: {profile.password_env} {weak}\n")
        return 2
    target = KeycloakTarget(
        env["SUPPORTX_KEYCLOAK_URL"],
        user=env.get("SUPPORTX_KEYCLOAK_ADMIN_USER", "admin"),
        password=env["SUPPORTX_KEYCLOAK_ADMIN_PASSWORD"],
        sign_in_password=password,
        realm=env.get("SUPPORTX_KEYCLOAK_REALM", "supportx"),
        # The make target passes deploy/compose/.env's key; the API's own setting (backend/.env)
        # is the same key, so either one enrols (they must match, or sign-in codes are refused).
        # D-242: always this profile's own key, never another tenant's.
        totp_key=env.get(profile.totp_key_env) or _settings_totp_key(settings, profile),
    )
    try:
        report = asyncio.run(run(settings, target, profile))
    except SeedError as error:
        sys.stderr.write(f"showcase seed: {error}\n")
        return 1
    sys.stdout.write(
        f"showcase seed: tenant {profile.slug} ({profile.tenant_id})\n"
        f"  made now: {', '.join(report.tenant + report.keycloak) or 'nothing (all present)'}\n"
        f"  incidents made now: {report.incidents}; dashboard made now: {report.dashboard}\n"
        f"  articles made now: {report.articles}; releases made now: {report.releases}\n"
        f"  assets made now (products, assets, holders, a loan, a group): {report.assets}\n"
        f"  assets left alone (their serial is someone else's asset):"
        f" {', '.join(report.asset_clashes) or 'none'}\n"
        f"  stock made now (consumables, movements, a minimum, a booking): {report.stock}\n"
        f"  CMDB made now (types, CIs, relationships, views, subscribers, a rule): {report.cmdb}\n"
        f"  purchase order numbering set now (PO-YYYY-NNNN): {report.po_numbering}\n"
        f"  purchasing made now (roles, vendors, contracts, with their IDs for dibpl-seed-ids.txt):"
        f" {'; '.join(report.purchasing) or 'nothing (all present)'}\n"
        f"  service requests made now: {report.service_requests}; problems made now:"
        f" {report.problems}; rules made now: {report.rules}; managers set now:"
        f" {report.managers}; catalog items featured now: {report.featured}\n"
        f"  incidents moved into the past 30 days now: {report.backdated}\n"
        f"  history made now: {'; '.join(report.history) or 'nothing (all present)'}\n"
        f"  sign in as {profile.admin.email} or {profile.technician.email}"
        f" with ${profile.password_env}\n"
    )
    for line in report.enrolment:
        sys.stdout.write(f"  quick sign-in authenticator: {line}\n")
    if report.history_records:
        notes = Path(os.environ.get(RUN_NOTES_ENV) or RUN_NOTES_DEFAULT)
        write_run_notes(notes, report.history_records, datetime.now(UTC))
        sys.stdout.write(
            f"  history records logged ({len(report.history_records)}): {notes.resolve()}\n"
        )
    return 0


def write_run_notes(path: Path, records: Sequence[str], at: datetime) -> None:
    """Append this run's history records to the run notes (never rewritten: add-only)."""
    fresh = not path.exists()
    with path.open("a", encoding="utf-8") as notes:
        if fresh:
            notes.write(RUN_NOTES_HEADER + "\n")
        notes.write(f"# run {at.isoformat(timespec='seconds')}\n")
        notes.writelines(line + "\n" for line in records)


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    sys.exit(main(sys.argv[1:]))
