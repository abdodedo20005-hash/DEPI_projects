CREATE TABLE public.hire_confirmations (
    application_id integer PRIMARY KEY REFERENCES public.applications (id),
    actor_id integer NOT NULL REFERENCES public.users (id),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX hire_confirmations_actor_idx ON public.hire_confirmations (actor_id);
ALTER TABLE public.hire_confirmations ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.hire_confirmations FROM PUBLIC, anon, authenticated;
GRANT USAGE ON SCHEMA private TO tawzeef_runtime;

CREATE FUNCTION private.admin_change_role(actor integer, account integer, requested_role text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
AS $$
DECLARE
    previous text;
    next_id smallint;
BEGIN
    PERFORM pg_advisory_xact_lock(4261208002);
    IF NOT EXISTS (SELECT 1 FROM public.users u WHERE u.id = actor AND u.is_active AND u.role = 'admin') THEN
        RETURN 'forbidden';
    END IF;
    SELECT r.id INTO next_id FROM public.roles r WHERE r.name = requested_role;
    IF NOT FOUND THEN RETURN 'invalid'; END IF;
    SELECT u.role INTO previous FROM public.users u WHERE u.id = account FOR UPDATE;
    IF NOT FOUND THEN RETURN 'missing'; END IF;
    IF previous = requested_role THEN RETURN 'unchanged'; END IF;

    UPDATE public.users SET role_id = next_id, role = requested_role, updated_at = now() WHERE id = account;
    INSERT INTO public.audit_log (actor_id, actor_role, action, entity, entity_id, details, created_at)
    VALUES (actor, 'admin', 'role_changed', 'user', account::text,
            jsonb_build_object('previous_role', previous, 'new_role', requested_role), now());
    RETURN 'changed';
END;
$$;

CREATE FUNCTION private.confirm_final_hire(actor integer, application integer)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
AS $$
DECLARE
    recruiter_role text;
    applicant integer;
    application_status text;
    previous text;
BEGIN
    PERFORM pg_advisory_xact_lock(4261208002);
    SELECT u.role INTO recruiter_role FROM public.users u WHERE u.id = actor AND u.is_active;
    IF NOT FOUND OR recruiter_role NOT IN ('hr', 'admin') THEN RETURN 'forbidden'; END IF;
    SELECT a.candidate_id, a.status INTO applicant, application_status
    FROM public.applications a WHERE a.id = application FOR UPDATE;
    IF NOT FOUND THEN RETURN 'missing'; END IF;
    IF EXISTS (SELECT 1 FROM public.hire_confirmations h WHERE h.application_id = application) THEN
        RETURN 'unchanged';
    END IF;
    IF application_status NOT IN ('shortlisted', 'interview', 'interviewed', 'offer') THEN
        RETURN 'invalid';
    END IF;
    SELECT u.role INTO previous FROM public.users u WHERE u.id = applicant AND u.is_active FOR UPDATE;
    IF NOT FOUND OR previous <> 'candidate' THEN RETURN 'invalid'; END IF;

    INSERT INTO public.hire_confirmations (application_id, actor_id) VALUES (application, actor);
    UPDATE public.applications SET status = 'hired', updated_at = now() WHERE id = application;
    UPDATE public.users SET role_id = (SELECT id FROM public.roles WHERE name = 'employee'),
        role = 'employee', updated_at = now() WHERE id = applicant;
    INSERT INTO public.status_history (application_id, status, actor_id, actor_role, note, created_at)
    VALUES (application, 'hired', actor, recruiter_role, 'final hiring confirmed', now());
    INSERT INTO public.audit_log (actor_id, actor_role, action, entity, entity_id, details, created_at)
    VALUES (actor, recruiter_role, 'role_changed', 'user', applicant::text,
            jsonb_build_object('previous_role', previous, 'new_role', 'employee', 'application_id', application), now());
    RETURN 'changed';
END;
$$;

REVOKE ALL ON FUNCTION private.admin_change_role(integer, integer, text),
    private.confirm_final_hire(integer, integer) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION private.admin_change_role(integer, integer, text),
    private.confirm_final_hire(integer, integer) TO tawzeef_runtime;
