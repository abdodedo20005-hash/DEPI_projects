-- Run after 20261208000500_hiring_and_role_management.sql. Test rows roll back.
BEGIN;
INSERT INTO auth.users (id, email, raw_app_meta_data, raw_user_meta_data) VALUES
    ('00000000-0000-4000-8000-000000000101', 'hiring-candidate@test.example', '{}', '{"role":"admin"}'),
    ('00000000-0000-4000-8000-000000000102', 'hiring-hr@test.example', '{"tawzeef_role":"hr"}', '{}'),
    ('00000000-0000-4000-8000-000000000103', 'hiring-admin@test.example', '{"tawzeef_role":"admin"}', '{}'),
    ('00000000-0000-4000-8000-000000000104', 'hiring-other@test.example', '{}', '{}');
INSERT INTO public.jobs (job_id, title, title_ar, tier, version, spec, created_at)
VALUES ('__hiring_test__', 'Hiring test', '', 'core', 1, '{}', now());
INSERT INTO public.applications (candidate_id, job_id, status, created_at, updated_at)
SELECT id, '__hiring_test__', 'shortlisted', now(), now()
FROM public.users WHERE email = 'hiring-candidate@test.example';

DO $$
DECLARE
    candidate integer := (SELECT id FROM public.users WHERE email = 'hiring-candidate@test.example');
    recruiter integer := (SELECT id FROM public.users WHERE email = 'hiring-hr@test.example');
    administrator integer := (SELECT id FROM public.users WHERE email = 'hiring-admin@test.example');
    account integer := (SELECT id FROM public.users WHERE email = 'hiring-other@test.example');
    application integer := (SELECT id FROM public.applications WHERE job_id = '__hiring_test__');
    next_role text;
BEGIN
    ASSERT (SELECT role FROM public.users WHERE id = candidate) = 'candidate';
    ASSERT NOT has_function_privilege('authenticated', 'private.admin_change_role(integer,integer,text)', 'EXECUTE');
    ASSERT NOT has_function_privilege('authenticated', 'private.confirm_final_hire(integer,integer)', 'EXECUTE');
    ASSERT NOT has_table_privilege('authenticated', 'public.hire_confirmations', 'INSERT');
    ASSERT NOT has_table_privilege('tawzeef_runtime', 'public.users', 'UPDATE');
    ASSERT private.admin_change_role(recruiter, account, 'admin') = 'forbidden';
    ASSERT private.admin_change_role(candidate, candidate, 'admin') = 'forbidden';
    ASSERT private.confirm_final_hire(candidate, application) = 'forbidden';
    FOREACH next_role IN ARRAY ARRAY['employee', 'hr', 'admin', 'candidate']
    LOOP
        ASSERT private.admin_change_role(administrator, account, next_role) = 'changed';
    END LOOP;
    ASSERT private.confirm_final_hire(recruiter, application) = 'changed';
    ASSERT private.confirm_final_hire(recruiter, application) = 'unchanged';
    ASSERT (SELECT role FROM public.users WHERE id = candidate) = 'employee';
    ASSERT (SELECT status FROM public.applications WHERE id = application) = 'hired';
    ASSERT (SELECT count(*) FROM public.hire_confirmations WHERE application_id = application) = 1;
    ASSERT (SELECT count(*) FROM public.audit_log
            WHERE action = 'role_changed' AND actor_id = recruiter
            AND details ->> 'application_id' = application::text) = 1;
END;
$$;
ROLLBACK;
