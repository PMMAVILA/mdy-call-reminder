-- Seguridad, parte 1: cada usuario del app (tabla agentes) tiene su propia
-- cuenta de Supabase Auth, y la base sabe quien hace cada pedido.
--
-- La cuenta de Auth se arma sola desde agentes (trigger), asi que el app no
-- cambia su forma de crear agentes ni de cambiar claves:
--   email     = <usuario en minusculas>@mdycallreminder.app (no se envian correos)
--   password  = el mismo hash SHA-256 que el app ya calcula de la clave
--               (contrasena_hash): nadie tiene que cambiar su clave.
--   app_metadata.usuario = usuario del app (solo lo escribe el servidor;
--               el cliente no puede falsificarlo).
-- Agentes inactivos quedan bloqueados (banned_until).
-- (En produccion se aplico por partes y con los cuerpos de funcion entre
-- comillas simples: la herramienta de migracion se colgaba con $$.)

create schema if not exists mdy_priv;
revoke all on schema mdy_priv from public, anon, authenticated;

create or replace function mdy_priv.email_de(p_usuario text) returns text
language sql immutable as $$
  select lower(trim(p_usuario)) || '@mdycallreminder.app'
$$;

create or replace function mdy_priv.sincronizar_auth(p_usuario text, p_hash text, p_activo boolean)
returns void language plpgsql security definer set search_path = '' as $$
declare
  v_email text := mdy_priv.email_de(p_usuario);
  v_id uuid;
begin
  select id into v_id from auth.users where email = v_email;
  if v_id is null then
    v_id := gen_random_uuid();
    insert into auth.users (instance_id, id, aud, role, email, encrypted_password, email_confirmed_at,
                            raw_app_meta_data, raw_user_meta_data, created_at, updated_at,
                            confirmation_token, recovery_token, email_change_token_new, email_change,
                            email_change_token_current, phone_change, phone_change_token, reauthentication_token,
                            banned_until)
    values ('00000000-0000-0000-0000-000000000000', v_id, 'authenticated', 'authenticated', v_email,
            extensions.crypt(p_hash, extensions.gen_salt('bf')), now(),
            jsonb_build_object('provider', 'email', 'providers', jsonb_build_array('email'), 'usuario', trim(p_usuario)),
            '{}'::jsonb, now(), now(), '', '', '', '', '', '', '', '',
            case when p_activo then null else 'infinity'::timestamptz end);
    insert into auth.identities (provider_id, user_id, identity_data, provider, last_sign_in_at, created_at, updated_at)
    values (v_id::text, v_id, jsonb_build_object('sub', v_id::text, 'email', v_email, 'email_verified', true),
            'email', null, now(), now());
  else
    update auth.users
       set encrypted_password = case
             when extensions.crypt(p_hash, encrypted_password) = encrypted_password then encrypted_password
             else extensions.crypt(p_hash, extensions.gen_salt('bf')) end,
           raw_app_meta_data = coalesce(raw_app_meta_data, '{}'::jsonb)
                               || jsonb_build_object('usuario', trim(p_usuario)),
           banned_until = case when p_activo then null else 'infinity'::timestamptz end,
           updated_at = now()
     where id = v_id;
  end if;
end $$;
revoke all on function mdy_priv.sincronizar_auth(text, text, boolean) from public, anon, authenticated;

create or replace function mdy_priv.trg_agentes_auth() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if tg_op = 'INSERT'
     or new.contrasena_hash is distinct from old.contrasena_hash
     or new.activo is distinct from old.activo then
    perform mdy_priv.sincronizar_auth(new.usuario, new.contrasena_hash, coalesce(new.activo, true));
  end if;
  return new;
end $$;

drop trigger if exists agentes_auth on public.agentes;
create trigger agentes_auth after insert or update on public.agentes
  for each row execute function mdy_priv.trg_agentes_auth();

-- Alta de las cuentas de los usuarios que ya existen
select mdy_priv.sincronizar_auth(usuario, contrasena_hash, coalesce(activo, true)) from public.agentes;
