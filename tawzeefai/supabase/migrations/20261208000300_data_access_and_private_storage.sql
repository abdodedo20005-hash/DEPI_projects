-- The backend connects as a login that inherits these grants. Provision that login separately.
CREATE ROLE tawzeef_runtime NOLOGIN;
GRANT USAGE ON SCHEMA public, extensions TO tawzeef_runtime;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO tawzeef_runtime;
GRANT SELECT ON public.users, public.roles, public.jobs TO tawzeef_runtime;
GRANT SELECT, INSERT, UPDATE ON public.applications, public.candidate_profiles,
    public.interview_slots TO tawzeef_runtime;
GRANT SELECT, INSERT ON public.status_history, public.audit_log TO tawzeef_runtime;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.scores, public.chunks, public.cvs TO tawzeef_runtime;

DO $$
DECLARE
    table_name text;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'users', 'roles', 'jobs', 'applications', 'candidate_profiles', 'scores',
        'status_history', 'audit_log', 'interview_slots', 'chunks', 'cvs'
    ]
    LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', table_name);
        EXECUTE format(
            'CREATE POLICY backend_access ON public.%I FOR ALL TO tawzeef_runtime USING (true) WITH CHECK (true)',
            table_name
        );
    END LOOP;
END;
$$;

CREATE FUNCTION private.current_user_id() RETURNS integer
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = ''
AS $$
    SELECT u.id FROM public.users AS u WHERE u.auth_uid = (SELECT auth.uid()) AND u.is_active;
$$;

CREATE FUNCTION private.current_user_role() RETURNS varchar
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = ''
AS $$
    SELECT u.role FROM public.users AS u WHERE u.auth_uid = (SELECT auth.uid()) AND u.is_active;
$$;

REVOKE ALL ON FUNCTION private.current_user_id(), private.current_user_role()
    FROM PUBLIC, anon, authenticated;
GRANT USAGE ON SCHEMA private TO authenticated;
GRANT EXECUTE ON FUNCTION private.current_user_id(), private.current_user_role() TO authenticated;

-- Profiles, PII and CV reads go through the FastAPI audit and authorization checks.
GRANT SELECT (id, email, full_name, role, is_active, created_at, updated_at)
    ON public.users TO authenticated;
GRANT SELECT ON public.roles, public.jobs TO authenticated;
GRANT SELECT (id, candidate_id, job_id, status, cv_filename, hr_decision, created_at, updated_at)
    ON public.applications TO authenticated;
GRANT SELECT (id, application_id, status, created_at) ON public.status_history TO authenticated;
GRANT SELECT (id, start_at, end_at, interviewer, booked_application_id)
    ON public.interview_slots TO authenticated;
GRANT SELECT (id, candidate_id, file_name, file_type, file_size, status, created_at, updated_at)
    ON public.cvs TO authenticated;

CREATE POLICY users_own_or_admin ON public.users FOR SELECT TO authenticated
    USING (id = (SELECT private.current_user_id()) OR (SELECT private.current_user_role()) = 'admin');
CREATE POLICY roles_active_user ON public.roles FOR SELECT TO authenticated
    USING ((SELECT private.current_user_id()) IS NOT NULL);
CREATE POLICY jobs_active_user ON public.jobs FOR SELECT TO authenticated
    USING ((SELECT private.current_user_id()) IS NOT NULL);
CREATE POLICY applications_own_or_recruiter ON public.applications FOR SELECT TO authenticated
    USING ((SELECT private.current_user_role()) IN ('hr', 'admin') OR
           ((SELECT private.current_user_role()) = 'candidate' AND
            candidate_id = (SELECT private.current_user_id())));
-- Subqueries on applications inherit its ownership and recruiter policies.
CREATE POLICY status_visible_application ON public.status_history FOR SELECT TO authenticated
    USING (EXISTS (SELECT 1 FROM public.applications AS a WHERE a.id = application_id));
CREATE POLICY slots_own_or_recruiter ON public.interview_slots FOR SELECT TO authenticated
    USING ((SELECT private.current_user_role()) IN ('hr', 'admin') OR
           ((SELECT private.current_user_role()) = 'candidate' AND
            EXISTS (SELECT 1 FROM public.applications AS a WHERE a.id = booked_application_id)));
CREATE POLICY cvs_own_or_recruiter ON public.cvs FOR SELECT TO authenticated
    USING (status = 'ready' AND ((SELECT private.current_user_role()) IN ('hr', 'admin') OR
           ((SELECT private.current_user_role()) = 'candidate' AND
            candidate_id = (SELECT private.current_user_id()))));

INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
VALUES ('cvs', 'cvs', false, 5242880,
        ARRAY['application/pdf', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document']);

CREATE FUNCTION private.can_read_cv(object_path text) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = ''
AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.cvs AS c
        WHERE c.storage_path = object_path AND c.status = 'ready'
          AND ((SELECT private.current_user_role()) IN ('hr', 'admin') OR
               ((SELECT private.current_user_role()) = 'candidate' AND
                c.candidate_id = (SELECT private.current_user_id())))
    );
$$;
REVOKE ALL ON FUNCTION private.can_read_cv(text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION private.can_read_cv(text) TO authenticated;

CREATE POLICY cvs_read_authorized ON storage.objects FOR SELECT TO authenticated
    USING (bucket_id = 'cvs' AND private.can_read_cv(name));
