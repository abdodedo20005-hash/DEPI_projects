-- Read-only inventory for the hosted project. Run as a database administrator.
-- This works with and without the managed auth and storage schemas.
WITH tables AS (
    SELECT c.oid, n.nspname AS schema_name, c.relname AS table_name,
           c.relrowsecurity AS rls_enabled, c.relforcerowsecurity AS rls_forced
    FROM pg_catalog.pg_class AS c
    JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
    WHERE n.nspname IN ('public', 'private', 'auth', 'storage', 'supabase_migrations')
      AND c.relkind IN ('r', 'p')
),
api_roles AS (
    SELECT oid, rolname
    FROM pg_catalog.pg_roles
    WHERE rolname IN ('anon', 'authenticated')
),
inventory AS (
    SELECT 'schemas' AS section, jsonb_build_object('name', nspname) AS item
    FROM pg_catalog.pg_namespace
    WHERE nspname <> 'information_schema' AND nspname !~ '^pg_'

    UNION ALL
    SELECT 'tables', jsonb_build_object(
        'schema', schema_name, 'table', table_name,
        'rls_enabled', rls_enabled, 'rls_forced', rls_forced
    ) AS item
    FROM tables

    UNION ALL
    SELECT 'columns', jsonb_build_object(
        'schema', t.schema_name, 'table', t.table_name, 'column', a.attname,
        'position', a.attnum, 'type', pg_catalog.format_type(a.atttypid, a.atttypmod),
        'required', a.attnotnull, 'identity', a.attidentity <> '',
        'has_default', a.atthasdef
    )
    FROM tables AS t
    JOIN pg_catalog.pg_attribute AS a ON a.attrelid = t.oid
    WHERE a.attnum > 0 AND NOT a.attisdropped
      AND (t.schema_name = 'public' OR
           (t.schema_name, t.table_name) IN (
               ('auth', 'users'), ('storage', 'buckets'), ('storage', 'objects')
           ))

    UNION ALL
    SELECT 'keys', jsonb_build_object(
        'schema', t.schema_name, 'table', t.table_name, 'name', k.conname,
        'definition', pg_catalog.pg_get_constraintdef(k.oid), 'validated', k.convalidated
    )
    FROM tables AS t
    JOIN pg_catalog.pg_constraint AS k ON k.conrelid = t.oid
    WHERE t.schema_name = 'public' AND k.contype IN ('p', 'u', 'f')

    UNION ALL
    SELECT 'indexes', jsonb_build_object(
        'schema', schemaname, 'table', tablename, 'name', indexname
    )
    FROM pg_catalog.pg_indexes
    WHERE schemaname = 'public'

    UNION ALL
    SELECT 'extensions', jsonb_build_object(
        'name', e.extname, 'version', e.extversion, 'schema', n.nspname
    )
    FROM pg_catalog.pg_extension AS e
    JOIN pg_catalog.pg_namespace AS n ON n.oid = e.extnamespace

    UNION ALL
    SELECT 'functions', jsonb_build_object(
        'schema', n.nspname, 'name', p.proname,
        'arguments', pg_catalog.pg_get_function_identity_arguments(p.oid),
        'security_definer', p.prosecdef
    )
    FROM pg_catalog.pg_proc AS p
    JOIN pg_catalog.pg_namespace AS n ON n.oid = p.pronamespace
    WHERE n.nspname IN ('public', 'private')

    UNION ALL
    SELECT 'triggers', jsonb_build_object(
        'schema', t.schema_name, 'table', t.table_name, 'name', g.tgname,
        'function', p.proname, 'function_schema', n.nspname, 'enabled', g.tgenabled <> 'D'
    )
    FROM tables AS t
    JOIN pg_catalog.pg_trigger AS g ON g.tgrelid = t.oid
    JOIN pg_catalog.pg_proc AS p ON p.oid = g.tgfoid
    JOIN pg_catalog.pg_namespace AS n ON n.oid = p.pronamespace
    WHERE NOT g.tgisinternal

    UNION ALL
    SELECT 'policies', jsonb_build_object(
        'schema', schemaname, 'table', tablename, 'name', policyname,
        'roles', roles, 'command', cmd, 'permissive', permissive,
        'using', qual, 'with_check', with_check
    )
    FROM pg_catalog.pg_policies
    WHERE schemaname IN ('public', 'storage')

    UNION ALL
    SELECT 'data_api_grants', jsonb_build_object(
        'schema', t.schema_name, 'table', t.table_name, 'role', r.rolname,
        'select', pg_catalog.has_table_privilege(r.oid, t.oid, 'SELECT'),
        'insert', pg_catalog.has_table_privilege(r.oid, t.oid, 'INSERT'),
        'update', pg_catalog.has_table_privilege(r.oid, t.oid, 'UPDATE'),
        'delete', pg_catalog.has_table_privilege(r.oid, t.oid, 'DELETE')
    )
    FROM tables AS t
    CROSS JOIN api_roles AS r
    WHERE t.schema_name = 'public'
)
SELECT section, jsonb_agg(item ORDER BY item::text) AS details
FROM inventory
GROUP BY section
ORDER BY section;

-- Run separately after confirming these tables exist in the inventory.
-- SELECT id, public, file_size_limit, allowed_mime_types FROM storage.buckets ORDER BY id;
-- SELECT count(*) FROM auth.users;
-- SELECT count(*) FROM public.users;
-- SELECT count(*) AS duplicate_email_groups
-- FROM (SELECT 1 FROM public.users GROUP BY lower(btrim(email)) HAVING count(*) > 1) AS duplicates;
