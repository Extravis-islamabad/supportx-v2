-- A SupportX database owned by the migrator; only supportx_app, supportx_relay (and the owner) may
-- connect.
-- Character classes come from LC_CTYPE, never from the server's default: under C or POSIX,
-- pg_trgm sees no letters in Arabic or Urdu (no trigrams, so no typo or word-form search) and
-- lower() leaves non-ASCII letters alone. C.UTF-8 classifies every Unicode letter and still
-- compares bytes, like the dev stack's initdb (--locale=C.UTF-8). LC_CTYPE is fixed when a
-- database is created, hence template0; an existing database is never changed here.
SELECT format(
  'CREATE DATABASE %I OWNER supportx_migrator TEMPLATE template0 ENCODING %L'
  ' LC_COLLATE %L LC_CTYPE %L',
  :'database', 'UTF8', 'C.UTF-8', 'C.UTF-8'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = :'database') \gexec
REVOKE ALL ON DATABASE :"database" FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE :"database" TO supportx_app;
GRANT CONNECT ON DATABASE :"database" TO supportx_relay;
GRANT CONNECT ON DATABASE :"database" TO supportx_addresses;
GRANT CONNECT ON DATABASE :"database" TO supportx_platform_audit_writer;
