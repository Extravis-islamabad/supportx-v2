#!/bin/sh
# Build slapd's configuration and data as the openldap user, from the admin password the test
# passes (stored only as its hash), then run in the foreground on port 1389.
set -eu
: "${LDAP_ADMIN_PASSWORD:?the test passes it}"
STATE=/opt/sx/state
mkdir -p "$STATE/slapd.d" "$STATE/data" "$STATE/run"
hash=$(slappasswd -s "$LDAP_ADMIN_PASSWORD")
# LDAPS too when the test mounts a server certificate (D-250: a directory signed by a private CA).
# Without one, plain LDAP on 1389 only, as before.
TLS=/opt/sx/tls
LISTEN="ldap://:1389/"
[ -f "$TLS/server.crt" ] && LISTEN="ldap://:1389/ ldaps://:1636/"
{
  echo "dn: cn=config"
  echo "objectClass: olcGlobal"
  echo "cn: config"
  echo "olcPidFile: $STATE/run/slapd.pid"
  if [ -f "$TLS/server.crt" ]; then
    echo "olcTLSCertificateFile: $TLS/server.crt"
    echo "olcTLSCertificateKeyFile: $TLS/server.key"
  fi
  echo
} > "$STATE/config.ldif"
cat >> "$STATE/config.ldif" <<LDIF
dn: cn=module{0},cn=config
objectClass: olcModuleList
cn: module{0}
olcModulePath: /usr/lib/ldap
olcModuleLoad: back_mdb

dn: cn=schema,cn=config
objectClass: olcSchemaConfig
cn: schema

include: file:///etc/ldap/schema/core.ldif
include: file:///etc/ldap/schema/cosine.ldif
include: file:///etc/ldap/schema/nis.ldif
include: file:///etc/ldap/schema/inetorgperson.ldif

# Just enough of Active Directory's schema for an AD-style entry (REQ-SEC-012): the attributes
# Keycloak's AD settings read (sAMAccountName, objectGUID as bytes, userAccountControl) and the
# user class, under AD's own OIDs. A test fixture, not a model of AD.
dn: cn=adtest,cn=schema,cn=config
objectClass: olcSchemaConfig
cn: adtest
olcAttributeTypes: ( 1.2.840.113556.1.4.221 NAME 'sAMAccountName' EQUALITY caseIgnoreMatch SUBSTR caseIgnoreSubstringsMatch SYNTAX 1.3.6.1.4.1.1466.115.121.1.15 SINGLE-VALUE )
olcAttributeTypes: ( 1.2.840.113556.1.4.2 NAME 'objectGUID' EQUALITY octetStringMatch SYNTAX 1.3.6.1.4.1.1466.115.121.1.40 SINGLE-VALUE )
olcAttributeTypes: ( 1.2.840.113556.1.4.8 NAME 'userAccountControl' EQUALITY integerMatch SYNTAX 1.3.6.1.4.1.1466.115.121.1.27 SINGLE-VALUE )
olcObjectClasses: ( 1.2.840.113556.1.5.9 NAME 'user' SUP inetOrgPerson STRUCTURAL MAY ( sAMAccountName $ objectGUID $ userAccountControl ) )

dn: olcDatabase={-1}frontend,cn=config
objectClass: olcDatabaseConfig
objectClass: olcFrontendConfig
olcDatabase: {-1}frontend

dn: olcDatabase={0}config,cn=config
objectClass: olcDatabaseConfig
olcDatabase: {0}config
olcAccess: {0}to * by * none

dn: olcDatabase={1}mdb,cn=config
objectClass: olcDatabaseConfig
objectClass: olcMdbConfig
olcDatabase: {1}mdb
olcDbDirectory: $STATE/data
olcSuffix: dc=example,dc=org
olcRootDN: cn=admin,dc=example,dc=org
olcRootPW: $hash
olcAccess: {0}to * by self write by anonymous auth by * read
LDIF
slapadd -n 0 -F "$STATE/slapd.d" -l "$STATE/config.ldif" >/dev/null
slapadd -n 1 -F "$STATE/slapd.d" -l /opt/sx/seed.ldif >/dev/null
exec slapd -d 0 -h "$LISTEN" -F "$STATE/slapd.d"
