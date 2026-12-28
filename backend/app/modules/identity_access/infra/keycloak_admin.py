"""Keycloak's admin API, as SupportX's identity service account (WP-039, ADR-036).

Signs in with client credentials as `supportx-identity`, whose roles are only those
`tooling/keycloak_identity.py` grants (people, identity providers, organizations, reading login
events). Everything a tenant admin changes about sign-in goes through here; no tenant admin ever
gets Keycloak console rights (REQ-SEC-017 AC2).

The realm is shared by every tenant (D-010), so this client never takes a tenant's word for what
it may touch: callers pass the tenant, and organization lookups check the organization's
`tenant_id` attribute as well as its alias; identity providers are named and linked per tenant
(service/sso.py checks the link before every change).
"""

import time
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import quote, urlsplit, urlunsplit

import httpx

from app.core.config import Settings
from app.core.errors import ServiceUnavailable
from app.modules.identity_access.domain import sso
from app.modules.identity_access.domain.sign_in_import import KeycloakEvent

_TOKEN_MARGIN_SECONDS = 30
_PAGE = 100  # users per page when clearing a provider's group attributes


class IdentityAdminNotConfigured(ServiceUnavailable):
    """No service account secret: the installation has not run the identity set-up step."""

    code = "identity_admin_not_configured"


class IdentityAdminUnavailable(ServiceUnavailable):
    """Keycloak's admin API could not be reached, or refused the service account."""

    code = "identity_admin_unavailable"


class IdentityAdminRefused(Exception):
    """Keycloak refused a change (4xx other than not found); `status` and its message kept."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"{status}: {message}")
        self.status = status
        self.message = message


class IdentityAdminNotApplied(Exception):
    """Keycloak answered a write with success but didn't store it (read back): the keys only.

    Keycloak 26.8.1 accepts some writes and changes nothing: a component config key left out of
    a PUT is kept, and an identity provider updated without its secret loses it (#655 run 5).
    Never a value: config can hold a bind password or a client secret.
    """

    def __init__(self, keys: list[str]) -> None:
        super().__init__(f"not applied: {', '.join(keys)}")
        self.keys = keys


# Config keys Keycloak never returns as stored (secrets come back masked): not compared.
_MASKED_CONFIG_KEYS = frozenset({"bindCredential", "clientSecret"})


def _unapplied_config(sent: dict[str, Any], stored: dict[str, Any]) -> list[str]:
    """The config keys whose stored values differ from what was sent (names only).

    Lists compare in order: right for today's single-valued keys. A multi-valued key (one whose
    order Keycloak may change) must compare as a set (lane C's #657 note).

    A key sent with no values must be absent or empty once stored (`[]` or `[""]`).
    """
    wrong: list[str] = []
    for key, values in sent.items():
        if key in _MASKED_CONFIG_KEYS:
            continue
        kept = stored.get(key)
        if not values:
            if kept not in (None, [], [""]):
                wrong.append(key)
        elif kept != values:
            wrong.append(key)
    return sorted(wrong)


@dataclass(frozen=True)
class Organization:
    """A tenant's Keycloak organization (alias = tenant slug)."""

    id: str
    alias: str
    name: str
    domains: tuple[str, ...]
    raw: dict[str, Any]


@dataclass(frozen=True)
class Credential:
    """One of a user's Keycloak credentials (type: password, otp, recovery-authn-codes …)."""

    id: str
    type: str
    created_ms: int | None = None


@dataclass(frozen=True)
class KeycloakUser:
    """A realm user (only what SupportX reads)."""

    id: str
    email: str
    enabled: bool
    has_password: bool


@dataclass(frozen=True)
class LoginEvent:
    """One login event (only the parts SupportX reads)."""

    type: str
    time_ms: int
    error: str | None
    identity_provider: str | None
    user_id: str | None


class IdentityAdmin(Protocol):
    """What the identity services need from Keycloak (a fake in database tests)."""

    async def organization(self, slug: str, tenant_id: str) -> Organization | None: ...  # noqa: D102 - see KeycloakAdmin

    async def set_organization_domains(  # noqa: D102
        self, organization: Organization, domains: list[dict[str, Any]]
    ) -> None: ...

    async def provider(self, alias: str) -> dict[str, Any] | None: ...  # noqa: D102

    async def create_provider(self, representation: dict[str, Any]) -> None: ...  # noqa: D102

    async def update_provider(self, alias: str, representation: dict[str, Any]) -> None: ...  # noqa: D102

    async def delete_provider(self, alias: str) -> None: ...  # noqa: D102

    async def link_provider(self, organization_id: str, alias: str) -> None: ...  # noqa: D102

    async def linked_providers(self, organization_id: str) -> list[str]: ...  # noqa: D102

    async def replace_mappers(self, alias: str, mappers: list[dict[str, Any]]) -> None: ...  # noqa: D102

    async def clear_group_attributes(self, alias: str) -> int: ...  # noqa: D102

    async def parse_saml_metadata(self, metadata: str) -> dict[str, str]: ...  # noqa: D102

    async def logout_user(self, user_id: str) -> None: ...  # noqa: D102

    async def user_attributes(self, user_id: str) -> dict[str, list[str]]: ...  # noqa: D102
    async def take_attributes(  # noqa: D102
        self, user_id: str, names: tuple[str, ...]
    ) -> dict[str, list[str]]: ...

    async def find_user(self, email: str) -> KeycloakUser | None: ...  # noqa: D102

    async def create_user(  # noqa: D102, PLR0913 - Keycloak's user fields, keyword-only
        self,
        *,
        email: str | None,
        first_name: str,
        last_name: str,
        locale: str,
        email_verified: bool = True,
        username: str | None = None,
    ) -> str: ...

    async def delete_user(self, user_id: str) -> None: ...  # noqa: D102

    async def drop_default_roles(self, user_id: str) -> None: ...  # noqa: D102

    async def set_enabled(self, user_id: str, *, enabled: bool) -> None: ...  # noqa: D102

    async def add_member(self, organization_id: str, user_id: str) -> None: ...  # noqa: D102

    async def remove_member(self, organization_id: str, user_id: str) -> None: ...  # noqa: D102

    async def set_attributes(self, user_id: str, values: dict[str, str]) -> None: ...  # noqa: D102

    async def send_actions_email(  # noqa: D102
        self, user_id: str, actions: list[str], lifespan_seconds: int
    ) -> None: ...

    async def require_actions(self, user_id: str, actions: list[str]) -> None: ...  # noqa: D102

    async def clear_actions(self, user_id: str, actions: list[str]) -> None: ...  # noqa: D102

    async def set_password(  # noqa: D102
        self, user_id: str, password: str, *, temporary: bool = False
    ) -> None: ...

    async def member_tenants(self, user_id: str) -> list[str]: ...  # noqa: D102

    async def credentials(self, user_id: str) -> list[Credential]: ...  # noqa: D102

    async def delete_credential(self, user_id: str, credential_id: str) -> None: ...  # noqa: D102

    async def login_events(  # noqa: D102
        self, types: list[str], since_ms: int, user_id: str | None = None
    ) -> list[LoginEvent]: ...


class RealmAdmin(Protocol):
    """The realm settings SupportX changes as `supportx-realm` (manage-realm; worker only)."""

    async def set_password_policy(self, policy: str) -> None: ...  # noqa: D102 - see KeycloakAdmin

    async def close(self) -> None: ...  # noqa: D102


class EventsReader(Protocol):
    """Keycloak's login events as `supportx-events` (view-events only; consumers worker only)."""

    realm: str

    async def realm_events(  # noqa: D102 - see KeycloakAdmin
        self, types: tuple[str, ...], since_ms: int, until_ms: int, *, first: int, limit: int
    ) -> list[KeycloakEvent]: ...

    async def close(self) -> None: ...  # noqa: D102


def admin_base(settings: Settings) -> tuple[str, str] | None:
    """(Keycloak base URL, realm) from the back-channel realm URL; None when not configured."""
    realm_url = settings.oidc_internal_url or settings.oidc_issuer
    if realm_url is None:
        return None
    parts = urlsplit(realm_url.rstrip("/"))
    head, marker, realm = parts.path.rpartition("/realms/")
    if not marker or not realm:
        return None
    return urlunsplit((parts.scheme, parts.netloc, head, "", "")), realm


class KeycloakAdmin:
    """`IdentityAdmin` over httpx, with the service account's token cached until near expiry."""

    def __init__(  # noqa: PLR0913 - connection settings, keyword-only
        self,
        base_url: str,
        realm: str,
        *,
        client_id: str,
        client_secret: str,
        timeout: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.realm = realm
        self._client_id = client_id
        self._secret = client_secret
        self._http = httpx.AsyncClient(base_url=base_url, timeout=timeout, transport=transport)
        self._token: tuple[str, float] | None = None

    @classmethod
    def from_settings(cls, settings: Settings) -> "KeycloakAdmin | None":
        """The client for this installation, or None when the service account is not set up."""
        found = admin_base(settings)
        secret = settings.keycloak_identity_client_secret
        if found is None or secret is None or not secret.get_secret_value():
            return None
        base, realm = found
        return cls(
            base,
            realm,
            client_id=settings.keycloak_identity_client_id,
            client_secret=secret.get_secret_value(),
            timeout=settings.oidc_timeout_seconds,
        )

    @classmethod
    def realm_from_settings(cls, settings: Settings) -> "KeycloakAdmin | None":
        """The realm-settings client (`supportx-realm`), or None when not set up.

        Its service account holds manage-realm, so only the consumers worker gets the secret
        (the chart gives it to no other pod): an API process can never change the realm.
        """
        found = admin_base(settings)
        secret = settings.keycloak_realm_client_secret
        if found is None or secret is None or not secret.get_secret_value():
            return None
        base, realm = found
        return cls(
            base,
            realm,
            client_id=settings.keycloak_realm_client_id,
            client_secret=secret.get_secret_value(),
            timeout=settings.oidc_timeout_seconds,
        )

    @classmethod
    def federation_from_settings(cls, settings: Settings) -> "KeycloakAdmin | None":
        """The directory-federation client (`supportx-federation`), or None when LDAP is off.

        Its service account holds manage-realm for the AD/LDAP component only; the chart gives
        the secret to the consumers worker alone, and only on an install with LDAP on (D-118).
        """
        found = admin_base(settings)
        secret = settings.keycloak_federation_client_secret
        if found is None or secret is None or not secret.get_secret_value():
            return None
        base, realm = found
        return cls(
            base,
            realm,
            client_id=settings.keycloak_federation_client_id,
            client_secret=secret.get_secret_value(),
            timeout=settings.oidc_timeout_seconds,
        )

    @classmethod
    def events_from_settings(cls, settings: Settings) -> "KeycloakAdmin | None":
        """The login-events reader (`supportx-events`, view-events only), or None when not set up.

        The consumers worker makes one per import run, so its token lives for that run only.
        """
        found = admin_base(settings)
        secret = settings.keycloak_events_client_secret
        if found is None or secret is None or not secret.get_secret_value():
            return None
        base, realm = found
        return cls(
            base,
            realm,
            client_id=settings.keycloak_events_client_id,
            client_secret=secret.get_secret_value(),
            timeout=settings.oidc_timeout_seconds,
        )

    async def close(self) -> None:
        """Close the HTTP connection pool."""
        await self._http.aclose()

    # --- directory federation (supportx-federation only; WP-040, D-118) -----------------------

    async def realm_id(self) -> str:
        """The realm's internal ID (the parent of a user-federation component)."""
        body = await self._json("GET", "")
        return str(body["id"])

    async def federation_component(
        self, name: str
    ) -> dict[str, Any] | None:  # Any: Keycloak's JSON
        """The user-federation component SupportX made under `name`, if any."""
        found = await self._json(
            "GET",
            "/components",
            params={"type": "org.keycloak.storage.UserStorageProvider", "name": name},
        )
        return next((c for c in found or [] if c.get("name") == name), None)

    async def put_federation_component(self, body: dict[str, Any]) -> str:  # Any: Keycloak's JSON
        """Create or replace the component (matched by its name); its ID.

        Read back after the write: a config value Keycloak didn't store (a cleared filter it
        kept, #655 run 5) raises `IdentityAdminNotApplied` naming the keys, never a value.
        """
        current = await self.federation_component(str(body["name"]))
        if current is None:
            response = await self._call("POST", "/components", json=body)
            assert response is not None  # noqa: S101 - _call returns None only with missing_ok
            location = str(response.headers.get("Location", ""))
            component_id = location.rstrip("/").rsplit("/", 1)[-1]
        else:
            component_id = str(current["id"])
            await self._call(
                "PUT", f"/components/{component_id}", json={**body, "id": component_id}
            )
        stored = await self._json("GET", f"/components/{component_id}", missing_ok=True)
        wrong = _unapplied_config(
            dict(body.get("config") or {}), dict((stored or {}).get("config") or {})
        )
        if stored is None or wrong:
            raise IdentityAdminNotApplied(wrong or ["component"])
        return component_id

    async def replace_federation_mappers(
        self,
        component_id: str,
        mappers: list[dict[str, Any]],  # Any: Keycloak's JSON
    ) -> None:
        """The component's mappers become exactly `mappers` (SupportX owns them all)."""
        current = await self._json("GET", "/components", params={"parent": component_id}) or []
        for mapper in current:
            await self._call("DELETE", f"/components/{mapper['id']}", missing_ok=True)
        for mapper in mappers:
            await self._call("POST", "/components", json=mapper)

    async def sync_federation(
        self, component_id: str, *, full: bool
    ) -> dict[str, Any]:  # Any: Keycloak's JSON
        """Ask Keycloak to import now (changed people, or everyone): its counts."""
        action = "triggerFullSync" if full else "triggerChangedUsersSync"
        found = await self._json(
            "POST", f"/user-storage/{component_id}/sync", params={"action": action}
        )
        return dict(found or {})

    async def check_ldap_connection(self, component_id: str) -> None:
        """Keycloak's own LDAP test of the stored component: connect, then bind (VMQA-70).

        `POST /testLDAPConnection` (manage-realm, so the federation account), action
        `testAuthentication`. The body repeats the component's URL and bind DN with its ID and
        the password's mask as Keycloak reads it back (`**********`): Keycloak then binds with
        the password it stores, so the password never comes here. 204 is a pass; a refusal raises
        `IdentityAdminRefused(400, <Keycloak's error code>)`, such as `SSLHandshakeFailed` (an
        untrusted certificate), `ConnectionFailed` or `AuthenticationFailure` (checked against
        Keycloak 26.8.1's `LDAPServerCapabilitiesManager.getErrorCode`).
        """
        stored = await self._json("GET", f"/components/{component_id}", missing_ok=True)
        if stored is None:
            raise IdentityAdminRefused(httpx.codes.NOT_FOUND, "component_missing")
        config: dict[str, list[str]] = dict(stored.get("config") or {})

        def first(key: str, default: str = "") -> str:
            values = config.get(key) or []
            return str(values[0]) if values else default

        await self._call(
            "POST",
            "/testLDAPConnection",
            json={
                "action": "testAuthentication",
                "componentId": component_id,
                "connectionUrl": first("connectionUrl"),
                "authType": first("authType", "simple"),
                "bindDn": first("bindDn"),
                "bindCredential": first("bindCredential"),  # Keycloak's mask, never the value
                "useTruststoreSpi": first("useTruststoreSpi", "always"),
                "connectionTimeout": first("connectionTimeout"),
                "startTls": first("startTls", "false"),
            },
        )

    async def federated_users(
        self, component_id: str, *, page: int = 200
    ) -> list[dict[str, Any]]:  # Any: Keycloak's JSON
        """Every user the component imported, with attributes (read a page at a time).

        Keycloak cannot filter users by component, so the realm's users are read and those
        linked to this component kept. The realm serves one tenant (D-118), so that is the
        tenant's own people.
        """
        found: list[dict[str, Any]] = []  # Any: Keycloak's JSON
        first = 0
        while True:
            batch = await self._json(
                "GET",
                "/users",
                params={"first": first, "max": page, "briefRepresentation": "false"},
            )
            batch = list(batch or [])
            found += [u for u in batch if u.get("federationLink") == component_id]
            if len(batch) < page:
                return found
            first += page

    async def delete_federation_component(self, component_id: str) -> None:
        """Remove the component (Keycloak drops the people it imported, never SupportX's)."""
        await self._call("DELETE", f"/components/{component_id}", missing_ok=True)

    async def _bearer(self) -> str:
        now = time.monotonic()
        if self._token is not None and self._token[1] > now:
            return self._token[0]
        try:
            response = await self._http.post(
                f"/realms/{self.realm}/protocol/openid-connect/token",
                data={
                    "grant_type": "client_credentials",
                    "client_id": self._client_id,
                    "client_secret": self._secret,
                },
            )
        except httpx.TransportError as exc:
            raise IdentityAdminUnavailable from exc
        if response.status_code != httpx.codes.OK:
            raise IdentityAdminUnavailable
        body = response.json()
        token = str(body["access_token"])
        lifetime = float(body.get("expires_in", 60))
        self._token = (token, now + max(lifetime - _TOKEN_MARGIN_SECONDS, 1))
        return token

    async def _call(  # noqa: PLR0913 - one request helper for every admin call
        self,
        method: str,
        path: str,
        *,
        json: Any = None,  # noqa: ANN401 - any JSON body Keycloak takes
        params: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        data: dict[str, str] | None = None,
        content: str | None = None,
        missing_ok: bool = False,
    ) -> httpx.Response | None:
        headers = {"Authorization": f"Bearer {await self._bearer()}"}
        if content is not None:
            headers["Content-Type"] = "application/json"
        try:
            response = await self._http.request(
                method,
                f"/admin/realms/{self.realm}{path}",
                headers=headers,
                json=json,
                params=params,
                files=files,
                data=data,
                content=content,
            )
        except httpx.TransportError as exc:
            raise IdentityAdminUnavailable from exc
        if response.status_code == httpx.codes.NOT_FOUND and missing_ok:
            return None
        if response.status_code in (httpx.codes.UNAUTHORIZED, httpx.codes.FORBIDDEN):
            self._token = None
            raise IdentityAdminUnavailable
        if response.status_code >= httpx.codes.INTERNAL_SERVER_ERROR:
            raise IdentityAdminUnavailable
        if response.status_code >= httpx.codes.BAD_REQUEST:
            try:
                body = response.json()
                # Most refusals say `errorMessage`; a password policy's says `error` (checked on
                # 26.8.1: {"error": "invalidPasswordMinLengthMessage", "error_description": ...}).
                message = str(body.get("errorMessage") or body.get("error") or "")
            except (ValueError, AttributeError):
                message = ""
            raise IdentityAdminRefused(response.status_code, message)
        return response

    async def _json(self, method: str, path: str, **kwargs: Any) -> Any:  # noqa: ANN401 - Keycloak's JSON
        response = await self._call(method, path, **kwargs)
        return None if response is None else response.json()

    async def organization(self, slug: str, tenant_id: str) -> Organization | None:
        """The organization with alias `slug` whose `tenant_id` attribute is `tenant_id`.

        Found by the attribute (`q=tenant_id:<id>`; lists leave attributes out), then read in
        full and checked on both: a renamed alias or a copied attribute never matches.
        """
        found = await self._json("GET", "/organizations", params={"q": f"tenant_id:{tenant_id}"})
        for brief in found or []:
            if brief.get("alias") != slug:
                continue
            item = await self._json("GET", f"/organizations/{brief['id']}", missing_ok=True) or {}
            ids = (item.get("attributes") or {}).get("tenant_id") or []
            if item.get("alias") == slug and tenant_id in ids:
                domains = tuple(d["name"] for d in item.get("domains") or [])
                return Organization(item["id"], item["alias"], item["name"], domains, item)
        return None

    async def external_links(self, user_id: str) -> list[str]:
        """Where else the account comes from (none for an account made only here).

        Its identity providers' aliases (SSO), plus `user-federation` when a directory (LDAP/AD)
        owns it. An unknown account: none.
        """
        found = await self._json("GET", f"/users/{user_id}", missing_ok=True) or {}
        links = await self._json("GET", f"/users/{user_id}/federated-identity", missing_ok=True)
        aliases = [str(item.get("identityProvider")) for item in links or []]
        return [*aliases, *(["user-federation"] if found.get("federationLink") else [])]

    async def create_organization(
        self, *, name: str, slug: str, tenant_id: str, domain: str
    ) -> Organization:
        """A tenant's organization (the installer's first tenant): alias `slug`, its `tenant_id`.

        An organization already there with both is returned as it is (a re-run). The domain is
        unverified: it only names where the admin's address belongs, never routes sign-in.
        """
        found = await self.organization(slug, tenant_id)
        if found is not None:
            return found
        await self._call(
            "POST",
            "/organizations",
            json={
                "name": name,
                "alias": slug,
                "enabled": True,
                "attributes": {"tenant_id": [tenant_id]},
                "domains": [{"name": domain, "verified": False}],
            },
        )
        made = await self.organization(slug, tenant_id)
        if made is None:  # Keycloak said created and then can't find it: say so, never guess
            raise IdentityAdminNotApplied(["organization"])
        return made

    async def set_organization_domains(
        self, organization: Organization, domains: list[dict[str, Any]]
    ) -> None:
        """Replace the organization's domains (name, verified, routing).

        Keycloak keeps a domain in one organization only and refuses one another organization has.
        """
        body = {**organization.raw, "domains": domains}
        await self._call("PUT", f"/organizations/{organization.id}", json=body)

    async def provider(self, alias: str) -> dict[str, Any] | None:
        """An identity provider's representation (secrets come back masked)."""
        found = await self._json("GET", f"/identity-provider/instances/{alias}", missing_ok=True)
        return None if found is None else dict(found)

    async def create_provider(self, representation: dict[str, Any]) -> None:
        """A new identity provider."""
        await self._call("POST", "/identity-provider/instances", json=representation)

    async def update_provider(self, alias: str, representation: dict[str, Any]) -> None:
        """Replace an identity provider's settings (a masked secret keeps the stored one)."""
        await self._call("PUT", f"/identity-provider/instances/{alias}", json=representation)

    async def delete_provider(self, alias: str) -> None:
        """Remove an identity provider (and its links); already gone is fine."""
        await self._call("DELETE", f"/identity-provider/instances/{alias}", missing_ok=True)

    async def link_provider(self, organization_id: str, alias: str) -> None:
        """Link an identity provider to an organization (members are onboarded through it)."""
        await self._call(
            "POST", f"/organizations/{organization_id}/identity-providers", content=f'"{alias}"'
        )

    async def linked_providers(self, organization_id: str) -> list[str]:
        """Aliases of the providers linked to the organization."""
        found = await self._json("GET", f"/organizations/{organization_id}/identity-providers")
        return [str(item["alias"]) for item in found or []]

    async def replace_mappers(self, alias: str, mappers: list[dict[str, Any]]) -> None:
        """Make the provider's mappers exactly `mappers`."""
        path = f"/identity-provider/instances/{alias}/mappers"
        for existing in await self._json("GET", path) or []:
            await self._call("DELETE", f"{path}/{existing['id']}", missing_ok=True)
        for mapper in mappers:
            await self._call("POST", path, json={**mapper, "identityProviderAlias": alias})

    async def clear_group_attributes(self, alias: str) -> int:
        """Clear the provider's group attributes from everyone linked to it; how many changed.

        Before the provider (and its links) is deleted, so a later set-up re-using the alias
        never reads a stale list. Each person is read in full and written back without them:
        a partial write would replace every other attribute too.

        Paging by offset is stable: the page is "people linked to `alias`", and clearing
        attributes never removes a link. The read-then-write is not atomic (Keycloak has no
        partial update): an admin's edit to the same person in between, or a sign-in's
        department/site import, can be overwritten. The group importers are already gone
        (callers change the mappers first), so no group value comes back, and a lost
        department or site is rewritten at that person's next sign-in (lane A's #632 notes).
        """
        names = set(sso.group_attributes(alias).all())
        cleared = first = 0
        while True:
            page = (
                await self._json(
                    "GET",
                    "/users",
                    params={
                        "idpAlias": alias,
                        "first": first,
                        "max": _PAGE,
                        "briefRepresentation": "false",
                    },
                )
                or []
            )
            for user in page:
                if not names & set(user.get("attributes") or {}):
                    continue
                full = await self._json("GET", f"/users/{user['id']}")
                if full is None:
                    continue
                attributes = {
                    k: v for k, v in (full.get("attributes") or {}).items() if k not in names
                }
                await self._call(
                    "PUT", f"/users/{user['id']}", json={**full, "attributes": attributes}
                )
                cleared += 1
            if len(page) < _PAGE:
                return cleared
            first += _PAGE

    async def parse_saml_metadata(self, metadata: str) -> dict[str, str]:
        """Keycloak's own reading of SAML metadata (D-089: no XML parser in SupportX)."""
        found = await self._json(
            "POST",
            "/identity-provider/import-config",
            data={"providerId": "saml"},
            files={"file": ("metadata.xml", metadata.encode(), "application/xml")},
        )
        return {str(k): str(v) for k, v in (found or {}).items()}

    async def logout_user(self, user_id: str) -> None:
        """End every Keycloak session of a person (REQ-SEC-031); unknown is fine."""
        await self._call("POST", f"/users/{user_id}/logout", missing_ok=True)

    async def revoke_offline_sessions(self, user_id: str) -> int:
        """Revoke a person's consents, and with them every offline token (D-209); unknown is fine.

        Keycloak keeps an offline token's grant as a consent on its client; deleting the consent
        (`DELETE /users/{id}/consents/{client}`) ends that client's offline sessions. Returns how
        many clients had one. SupportX's own clients ask for no offline access today: this is
        so that nothing issued another way (a mobile build, a later client) outlives a block.
        """
        user = quote(user_id, safe="")
        found = await self._json("GET", f"/users/{user}/consents", missing_ok=True)
        clients = [
            str(c["clientId"]) for c in (found or []) if isinstance(c, dict) and c.get("clientId")
        ]
        for client in clients:
            await self._call(
                "DELETE", f"/users/{user}/consents/{quote(client, safe='')}", missing_ok=True
            )
        return len(clients)

    async def end_session(self, session_id: str) -> bool:
        """End one Keycloak session by its ID (ADR-051); False if it was already gone.

        Keycloak's `DELETE /admin/realms/{realm}/sessions/{id}` (manage-users, which the
        identity service account holds): a back-channel logout of that session only, the
        person's other devices keep theirs.
        """
        path = f"/sessions/{quote(session_id, safe='')}"
        found = await self._call("DELETE", path, missing_ok=True)
        return found is not None

    async def user_attributes(self, user_id: str) -> dict[str, list[str]]:
        """A person's Keycloak attributes (set by identity provider mappers); unknown: none."""
        found = await self._json("GET", f"/users/{user_id}", missing_ok=True) or {}
        return {
            str(k): [str(v) for v in values]
            for k, values in (found.get("attributes") or {}).items()
        }

    async def take_attributes(self, user_id: str, names: tuple[str, ...]) -> dict[str, list[str]]:
        """Read these attributes of a person, then clear them; what they held (WP-057 S5c-1b).

        A sign-in's groups are this sign-in's only once read and cleared: the next brokered
        sign-in writes them again (FORCE), with its own `seen` marker. The person is read in full
        and written back without them (a partial write would replace every other attribute).
        Nothing to clear: no write. Any admin-API failure raises, and the caller refuses the
        sign-in (lane B's condition 4).
        """
        found = await self._json("GET", f"/users/{user_id}")
        if found is None:
            return {}
        attributes = dict(found.get("attributes") or {})
        held = {n: [str(v) for v in attributes[n]] for n in names if n in attributes}
        if held:
            kept = {k: v for k, v in attributes.items() if k not in names}
            await self._call("PUT", f"/users/{user_id}", json={**found, "attributes": kept})
        return held

    async def find_user(self, email: str) -> KeycloakUser | None:
        """The realm user with this email (exact), or None."""
        found = await self._json(
            "GET", "/users", params={"email": email, "exact": "true", "briefRepresentation": "true"}
        )
        for item in found or []:
            if str(item.get("email", "")).lower() == email.lower():
                credentials = await self._json("GET", f"/users/{item['id']}/credentials") or []
                return KeycloakUser(
                    id=str(item["id"]),
                    email=str(item["email"]),
                    enabled=bool(item.get("enabled", True)),
                    has_password=any(c.get("type") == "password" for c in credentials),
                )
        return None

    async def create_user(  # noqa: PLR0913 - Keycloak's user fields, keyword-only
        self,
        *,
        email: str | None,
        first_name: str,
        last_name: str,
        locale: str,
        email_verified: bool = True,
        username: str | None = None,
    ) -> str:
        """A new realm user without a password (they set one from the e-mail); its ID.

        `email_verified` False for a copied invite link (REQ-SEC-021, lane B): nothing has
        reached that mailbox, so the address is not proven.
        """
        response = await self._call(
            "POST",
            "/users",
            json={
                # A person's sign-in name is their address; a vendor support account's is a
                # generated login and it holds no address at all (WP-057 S4c-1, D-177).
                "username": username or email,
                **({"email": email, "emailVerified": email_verified} if email else {}),
                "firstName": first_name,
                "lastName": last_name,
                "enabled": True,
                "attributes": {"locale": [locale]},
            },
        )
        assert response is not None  # noqa: S101 - not missing_ok
        return response.headers["location"].rsplit("/", 1)[1]

    async def drop_default_roles(self, user_id: str) -> None:
        """Take the realm's default roles (`default-roles-<realm>`) off a user.

        For a vendor support account (lane B's condition 3 on #566): the default composite holds
        the account console's manage-account, which would let it change its own address.
        manage-users may unmap it (checked on a fresh realm, 2026-11-23). None mapped is fine.
        """
        found = await self._call("GET", f"/users/{user_id}/role-mappings/realm")
        assert found is not None  # noqa: S101 - not missing_ok
        default = f"default-roles-{self.realm}"
        mapped = [r for r in found.json() if r.get("name") == default]
        if mapped:
            await self._call("DELETE", f"/users/{user_id}/role-mappings/realm", json=mapped)

    async def delete_user(self, user_id: str) -> None:
        """Remove a realm user (an unused invitation's); already gone is fine."""
        await self._call("DELETE", f"/users/{user_id}", missing_ok=True)

    async def set_enabled(self, user_id: str, *, enabled: bool) -> None:
        """Enable or disable a realm user (a support account before its delete, lane B (5)).

        Disabled first, so a failed delete still leaves an account no one can sign in with;
        already gone is fine.
        """
        await self._call("PUT", f"/users/{user_id}", json={"enabled": enabled}, missing_ok=True)

    async def add_member(self, organization_id: str, user_id: str) -> None:
        """Make a user a member of the organization (already one is fine)."""
        try:
            await self._call(
                "POST", f"/organizations/{organization_id}/members", content=f'"{user_id}"'
            )
        except IdentityAdminRefused as exc:
            if exc.status != httpx.codes.CONFLICT:
                raise

    async def remove_member(self, organization_id: str, user_id: str) -> None:
        """End a user's membership of the organization; not a member is fine."""
        await self._call(
            "DELETE", f"/organizations/{organization_id}/members/{user_id}", missing_ok=True
        )

    async def set_attributes(self, user_id: str, values: dict[str, str]) -> None:
        """Set some attributes of a user, keeping the others (and the profile)."""
        current = await self._json("GET", f"/users/{user_id}")
        if current is None:
            return
        attributes = dict(current.get("attributes") or {})
        attributes.update({name: [value] for name, value in values.items()})
        await self._call("PUT", f"/users/{user_id}", json={**current, "attributes": attributes})

    async def send_actions_email(
        self, user_id: str, actions: list[str], lifespan_seconds: int
    ) -> None:
        """Keycloak's own e-mail asking the user to do `actions` (D-099), valid that long."""
        await self._call(
            "PUT",
            f"/users/{user_id}/execute-actions-email",
            params={"lifespan": lifespan_seconds},
            json=actions,
        )

    async def require_actions(self, user_id: str, actions: list[str]) -> None:
        """Actions the user must do at their next sign-in (e.g. UPDATE_PASSWORD)."""
        current = await self._json("GET", f"/users/{user_id}")
        if current is None:
            return
        wanted = sorted({*(current.get("requiredActions") or []), *actions})
        await self._call("PUT", f"/users/{user_id}", json={**current, "requiredActions": wanted})

    async def clear_actions(self, user_id: str, actions: list[str]) -> None:
        """Take these required actions off the user (a copied invite link set the password).

        Only these: any other required action (MFA enrolment, terms) stays. Nothing else of the
        user changes; `emailVerified` is never touched (lane B, REQ-SEC-021).
        """
        current = await self._json("GET", f"/users/{user_id}")
        if current is None:
            return
        held = list(current.get("requiredActions") or [])
        kept = [action for action in held if action not in actions]
        if kept != held:
            # Only the field changed (lane B): a full representation would put back whatever
            # another change made to the user in between.
            await self._call("PUT", f"/users/{user_id}", json={"requiredActions": kept})

    async def set_password(self, user_id: str, password: str, *, temporary: bool = False) -> None:
        """Set the user's password; the realm's policy applies.

        `temporary`: Keycloak makes the user choose their own at the next sign-in (a vendor support
        account's first password, D-177).

        A policy refusal raises `IdentityAdminRefused` with Keycloak's message key (e.g.
        `invalidPasswordMinLengthMessage`), never the password. Signs nobody in.
        """
        await self._call(
            "PUT",
            f"/users/{user_id}/reset-password",
            json={"type": "password", "value": password, "temporary": temporary},
        )

    async def credentials(self, user_id: str) -> list[Credential]:
        """The user's credentials (types and IDs only; never their secrets)."""
        found = await self._json("GET", f"/users/{user_id}/credentials", missing_ok=True) or []
        return [
            Credential(str(item["id"]), str(item["type"]), item.get("createdDate"))
            for item in found
        ]

    async def delete_credential(self, user_id: str, credential_id: str) -> None:
        """Remove one credential (an MFA reset removes the authenticator and recovery codes)."""
        await self._call("DELETE", f"/users/{user_id}/credentials/{credential_id}", missing_ok=True)

    async def member_tenants(self, user_id: str) -> list[str]:
        """The tenant IDs of the organizations the user is a member of."""
        # A user already deleted (an erasure resumed after its delete) is in no organization.
        found = (
            await self._json(
                "GET", f"/organizations/members/{user_id}/organizations", missing_ok=True
            )
            or []
        )
        tenants: list[str] = []
        for brief in found:
            item = await self._json("GET", f"/organizations/{brief['id']}", missing_ok=True) or {}
            tenants += (item.get("attributes") or {}).get("tenant_id") or []
        return tenants

    async def login_events(
        self, types: list[str], since_ms: int, user_id: str | None = None
    ) -> list[LoginEvent]:
        """Login events of `types` since `since_ms`, newest first."""
        params: dict[str, Any] = {"type": types, "dateFrom": _day(since_ms), "max": 50}
        if user_id is not None:
            params["user"] = user_id
        events = []
        for item in await self._json("GET", "/events", params=params) or []:
            if int(item.get("time", 0)) < since_ms:
                continue
            details = item.get("details") or {}
            events.append(
                LoginEvent(
                    type=str(item["type"]),
                    time_ms=int(item["time"]),
                    error=item.get("error"),
                    identity_provider=details.get("identity_provider"),
                    user_id=item.get("userId"),
                )
            )
        return events

    async def realm_events(
        self, types: tuple[str, ...], since_ms: int, until_ms: int, *, first: int, limit: int
    ) -> list[KeycloakEvent]:
        """Events of `types` from `since_ms` to `until_ms` (both inclusive), oldest first."""
        params: dict[str, Any] = {
            "type": list(types),
            "dateFrom": since_ms,  # milliseconds, inclusive (Keycloak 26)
            "dateTo": until_ms,
            "direction": "asc",
            "first": first,
            "max": limit,
        }
        found = []
        for item in await self._json("GET", "/events", params=params) or []:
            details = item.get("details") or {}
            found.append(
                KeycloakEvent(
                    id=str(item.get("id") or ""),
                    type=str(item.get("type", "")),
                    time_ms=int(item.get("time", 0)),
                    client_id=item.get("clientId"),
                    error=item.get("error"),
                    user_id=item.get("userId"),
                    ip=item.get("ipAddress"),
                    identity_provider=details.get("identity_provider"),
                    redirect_uri=details.get("redirect_uri"),
                    credential_type=details.get("credential_type"),
                )
            )
        return found

    async def set_password_policy(self, policy: str) -> None:
        """The realm's password policy (a partial representation: nothing else changes)."""
        await self._call("PUT", "", json={"passwordPolicy": policy})


def _day(epoch_ms: int) -> str:
    """Keycloak's `dateFrom` takes a day (yyyy-MM-dd); finer filtering happens on `time`."""
    return time.strftime("%Y-%m-%d", time.gmtime(epoch_ms / 1000))
