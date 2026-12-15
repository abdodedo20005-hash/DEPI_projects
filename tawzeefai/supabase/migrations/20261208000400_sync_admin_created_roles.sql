-- GoTrue may populate server-owned app_metadata after inserting the Auth identity.
CREATE FUNCTION private.sync_auth_profile_role() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
AS $$
BEGIN
    UPDATE public.users AS u
    SET role_id = r.id, role = r.name, updated_at = now()
    FROM public.roles AS r
    WHERE u.auth_uid = new.id AND r.name = new.raw_app_meta_data ->> 'tawzeef_role';

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Unknown TawzeefAI account role or missing profile';
    END IF;
    RETURN new;
END;
$$;
REVOKE ALL ON FUNCTION private.sync_auth_profile_role() FROM PUBLIC, anon, authenticated;

CREATE TRIGGER tawzeefai_sync_profile_role
    AFTER UPDATE OF raw_app_meta_data ON auth.users
    FOR EACH ROW WHEN (
        new.raw_app_meta_data ->> 'tawzeef_role' IS NOT NULL
        AND (old.raw_app_meta_data ->> 'tawzeef_role')
            IS DISTINCT FROM (new.raw_app_meta_data ->> 'tawzeef_role')
    )
    EXECUTE FUNCTION private.sync_auth_profile_role();
