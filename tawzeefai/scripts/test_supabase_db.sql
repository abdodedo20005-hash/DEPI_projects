-- Run on a dedicated test database after applying all Supabase migrations.
-- Every inserted test row is rolled back.
BEGIN;

INSERT INTO auth.users (id, email, raw_app_meta_data, raw_user_meta_data)
VALUES
    ('00000000-0000-4000-8000-000000000001', 'owner@test.example', '{}', '{"role":"admin","full_name":"Owner"}'),
    ('00000000-0000-4000-8000-000000000002', 'other@test.example', '{}', '{}'),
    ('00000000-0000-4000-8000-000000000003', 'hr@test.example', '{}', '{}'),
    ('00000000-0000-4000-8000-000000000004', 'employee@test.example', '{"tawzeef_role":"employee"}', '{}');

UPDATE auth.users SET raw_app_meta_data = '{"tawzeef_role":"hr"}'
WHERE id = '00000000-0000-4000-8000-000000000003';

INSERT INTO public.cvs (id, candidate_id, file_name, storage_path, file_type, file_size, file_hash, status)
SELECT '00000000-0000-4000-8000-000000000010', id, 'test.pdf',
       '00000000-0000-4000-8000-000000000001/00000000-0000-4000-8000-000000000010/cv.pdf',
       'application/pdf', 100, repeat('a', 64), 'ready'
FROM public.users WHERE email = 'owner@test.example';

INSERT INTO storage.objects (id, bucket_id, name)
SELECT '00000000-0000-4000-8000-000000000020', 'cvs', storage_path FROM public.cvs
WHERE id = '00000000-0000-4000-8000-000000000010';

DO $$
BEGIN
    ASSERT (SELECT count(*) FROM public.roles) = 4;
    ASSERT (SELECT role FROM public.users WHERE email = 'owner@test.example') = 'candidate';
    ASSERT (SELECT role FROM public.users WHERE email = 'hr@test.example') = 'hr';
    ASSERT (SELECT hashed_password IS NULL FROM public.users WHERE email = 'owner@test.example');
    ASSERT (SELECT NOT public AND file_size_limit = 5242880 FROM storage.buckets WHERE id = 'cvs');
    ASSERT NOT has_table_privilege('anon', 'public.cvs', 'SELECT');
    ASSERT NOT has_column_privilege('authenticated', 'public.users', 'hashed_password', 'SELECT');
    ASSERT NOT has_table_privilege('authenticated', 'public.users', 'UPDATE');
    ASSERT NOT has_table_privilege('tawzeef_runtime', 'public.audit_log', 'DELETE');
END;
$$;

SET LOCAL ROLE authenticated;
SELECT set_config('request.jwt.claim.sub', '00000000-0000-4000-8000-000000000001', true);
DO $$
BEGIN
    ASSERT (SELECT count(id) FROM public.cvs) = 1;
    ASSERT (SELECT count(id) FROM storage.objects WHERE bucket_id = 'cvs') = 1;
    ASSERT (SELECT count(id) FROM public.users) = 1;
END;
$$;

SELECT set_config('request.jwt.claim.sub', '00000000-0000-4000-8000-000000000002', true);
DO $$
BEGIN
    ASSERT (SELECT count(id) FROM public.cvs) = 0;
    ASSERT (SELECT count(id) FROM storage.objects WHERE bucket_id = 'cvs') = 0;
END;
$$;

SELECT set_config('request.jwt.claim.sub', '00000000-0000-4000-8000-000000000003', true);
DO $$
BEGIN
    ASSERT (SELECT count(id) FROM public.cvs) = 1;
    ASSERT (SELECT count(id) FROM storage.objects WHERE bucket_id = 'cvs') = 1;
END;
$$;

SELECT set_config('request.jwt.claim.sub', '00000000-0000-4000-8000-000000000004', true);
DO $$
BEGIN
    ASSERT (SELECT count(id) FROM public.cvs) = 0;
    ASSERT (SELECT count(id) FROM storage.objects WHERE bucket_id = 'cvs') = 0;
END;
$$;

ROLLBACK;
