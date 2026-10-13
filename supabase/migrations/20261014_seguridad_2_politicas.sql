-- Seguridad, parte 2: reglas de acceso (RLS) por rol y campana.
-- Copian las reglas que el app ya aplica en pantalla, ahora en la base:
--   Agente      solo sus filas (y lo general de su campana: objetivos,
--               ranking, tablas de comision).
--   Supervisor  todo lo de su campana (o sus campanas asignadas).
--   Ejecutivo   sus campanas asignadas, o todas si no tiene asignadas.
--   Master      todo.
-- Las funciones son SECURITY DEFINER para leer agentes sin chocar con su
-- propia politica. La identidad sale de app_metadata.usuario del token de
-- Supabase Auth (ver parte 1), que el cliente no puede falsificar.
-- Las politicas no tienen efecto hasta activar RLS (parte 3).

grant usage on schema mdy_priv to authenticated;

-- Usuario (en minusculas) del que hace el pedido; null si no hay sesion o
-- si el usuario esta inactivo.
create or replace function mdy_priv.yo() returns text
language sql stable security definer set search_path = '' as '
  select lower(a.usuario) from public.agentes a
   where lower(a.usuario) = lower(auth.jwt() -> ''app_metadata'' ->> ''usuario'')
     and coalesce(a.activo, true)
   limit 1';

create or replace function mdy_priv.mi_rol() returns text
language sql stable security definer set search_path = '' as '
  select a.rol from public.agentes a where lower(a.usuario) = mdy_priv.yo() limit 1';

-- Sin restriccion de campana: Master, o Ejecutivo sin campanas asignadas.
create or replace function mdy_priv.es_global() returns boolean
language sql stable security definer set search_path = '' as '
  select coalesce((select a.rol = ''Master''
                       or (a.rol = ''Ejecutivo'' and coalesce(cardinality(a.campanas_asignadas), 0) = 0)
                     from public.agentes a where lower(a.usuario) = mdy_priv.yo() limit 1), false)';

-- Campanas al alcance (si no es global): asignadas, o la propia.
create or replace function mdy_priv.alcance() returns text[]
language sql stable security definer set search_path = '' as '
  select case when coalesce(cardinality(a.campanas_asignadas), 0) > 0 and a.rol <> ''Agente''
              then a.campanas_asignadas else array[a.campana] end
    from public.agentes a where lower(a.usuario) = mdy_priv.yo() limit 1';

create or replace function mdy_priv.es_jefe() returns boolean
language sql stable security definer set search_path = '' as '
  select coalesce(mdy_priv.mi_rol() in (''Supervisor'', ''Ejecutivo'', ''Master''), false)';

-- Puede ver datos generales de la campana (todo usuario activo ve la suya).
create or replace function mdy_priv.ve_campana(p_campana text) returns boolean
language sql stable security definer set search_path = '' as '
  select mdy_priv.yo() is not null
     and (mdy_priv.es_global() or p_campana = any(coalesce(mdy_priv.alcance(), ''{}'')))';

-- Puede administrar la campana (supervisor/ejecutivo/master con alcance).
create or replace function mdy_priv.jefe_de(p_campana text) returns boolean
language sql stable security definer set search_path = '' as '
  select mdy_priv.es_jefe()
     and (mdy_priv.es_global() or p_campana = any(coalesce(mdy_priv.alcance(), ''{}'')))';

-- Puede ver/gestionar las filas del usuario p_usuario.
create or replace function mdy_priv.ve_usuario(p_usuario text) returns boolean
language sql stable security definer set search_path = '' as '
  select lower(p_usuario) = mdy_priv.yo()
      or (mdy_priv.es_jefe() and (mdy_priv.es_global() or exists (
            select 1 from public.agentes a
             where lower(a.usuario) = lower(p_usuario)
               and (a.campana = any(coalesce(mdy_priv.alcance(), ''{}''))
                    or a.campanas_asignadas && coalesce(mdy_priv.alcance(), ''{}'')))))';

revoke all on all functions in schema mdy_priv from public, anon;
grant execute on function mdy_priv.yo(), mdy_priv.mi_rol(), mdy_priv.es_global(), mdy_priv.alcance(),
  mdy_priv.es_jefe(), mdy_priv.ve_campana(text), mdy_priv.jefe_de(text), mdy_priv.ve_usuario(text)
  to authenticated;

-- Evita que alguien se suba de rol o se cambie de campana por su cuenta.
create or replace function mdy_priv.trg_agentes_guardia() returns trigger
language plpgsql security definer set search_path = '' as '
declare v_rol text := mdy_priv.mi_rol();
begin
  if auth.uid() is null or v_rol = ''Master'' then
    return new;   -- SQL del servidor / Master: sin restriccion
  end if;
  if tg_op = ''INSERT'' then
    if not mdy_priv.es_jefe() or new.rol not in (''Agente'', ''Supervisor'')
       or coalesce(cardinality(new.campanas_asignadas), 0) > 0 or not mdy_priv.jefe_de(new.campana) then
      raise exception ''No tienes permiso para crear este usuario'' using errcode = ''42501'';
    end if;
    return new;
  end if;
  if lower(new.usuario) <> lower(old.usuario) then
    raise exception ''No se puede cambiar el usuario'' using errcode = ''42501'';
  end if;
  if lower(old.usuario) = mdy_priv.yo() then
    -- sobre si mismo: solo su clave
    if new.rol is distinct from old.rol or new.campana is distinct from old.campana
       or new.campanas_asignadas is distinct from old.campanas_asignadas
       or new.activo is distinct from old.activo then
      raise exception ''Solo puedes cambiar tu contrasena'' using errcode = ''42501'';
    end if;
    return new;
  end if;
  if old.rol in (''Ejecutivo'', ''Master'') or new.rol not in (''Agente'', ''Supervisor'')
     or new.campanas_asignadas is distinct from old.campanas_asignadas
     or not mdy_priv.jefe_de(new.campana) then
    raise exception ''No tienes permiso para este cambio'' using errcode = ''42501'';
  end if;
  return new;
end';
revoke all on function mdy_priv.trg_agentes_guardia() from public, anon, authenticated;

drop trigger if exists agentes_guardia on public.agentes;
create trigger agentes_guardia before insert or update on public.agentes
  for each row execute function mdy_priv.trg_agentes_guardia();

-- ---------- Politicas (solo rol authenticated; anon no tiene ninguna) ----------

-- agentes: nadie lee el hash de la clave (se valida en Supabase Auth)
create policy agentes_sel on public.agentes for select to authenticated using (mdy_priv.ve_usuario(usuario));
create policy agentes_ins on public.agentes for insert to authenticated with check ((select mdy_priv.es_jefe()));
create policy agentes_upd on public.agentes for update to authenticated
  using (mdy_priv.ve_usuario(usuario)) with check (mdy_priv.ve_usuario(usuario) or (select mdy_priv.es_jefe()));

create policy campanas_sel on public.campanas for select to authenticated using (true);
create policy campanas_ins on public.campanas for insert to authenticated with check ((select mdy_priv.mi_rol()) = 'Master');
create policy campanas_upd on public.campanas for update to authenticated using ((select mdy_priv.mi_rol()) = 'Master');

create policy agenda_todo on public.agenda for all to authenticated
  using (mdy_priv.ve_usuario(usuario)) with check (mdy_priv.ve_usuario(usuario));
create policy agenda_seg_sel on public.agenda_seguimiento for select to authenticated
  using (exists (select 1 from public.agenda g where g.id = fila_agenda and mdy_priv.ve_usuario(g.usuario)));
create policy agenda_seg_ins on public.agenda_seguimiento for insert to authenticated
  with check (exists (select 1 from public.agenda g where g.id = fila_agenda and mdy_priv.ve_usuario(g.usuario)));

create policy estado_todo on public.estado_en_vivo for all to authenticated
  using (mdy_priv.ve_usuario(usuario)) with check (mdy_priv.ve_usuario(usuario));
create policy config_remota_todo on public.config_remota for all to authenticated
  using (mdy_priv.ve_usuario(usuario)) with check (mdy_priv.ve_usuario(usuario));
create policy bitacora_todo on public.bitacora for all to authenticated
  using (mdy_priv.ve_usuario(usuario)) with check (mdy_priv.ve_usuario(usuario));
create policy eventos_todo on public.eventos for all to authenticated
  using (mdy_priv.ve_usuario(usuario)) with check (mdy_priv.ve_usuario(usuario));

create policy kpi_diario_sel on public.kpi_diario for select to authenticated
  using (lower(usuario) = (select mdy_priv.yo()) or mdy_priv.jefe_de(campana));
create policy kpi_diario_esc on public.kpi_diario for all to authenticated
  using (mdy_priv.jefe_de(campana)) with check (mdy_priv.jefe_de(campana));
create policy kpi_objetivos_sel on public.kpi_objetivos for select to authenticated using (mdy_priv.ve_campana(campana));
create policy kpi_objetivos_esc on public.kpi_objetivos for all to authenticated
  using (mdy_priv.jefe_de(campana)) with check (mdy_priv.jefe_de(campana));
create policy kpi_alias_sel on public.kpi_campana_alias for select to authenticated using (true);
create policy kpi_alias_esc on public.kpi_campana_alias for all to authenticated
  using ((select mdy_priv.es_jefe())) with check ((select mdy_priv.es_jefe()));
create policy kpi_cargas_todo on public.kpi_cargas for all to authenticated
  using (mdy_priv.jefe_de(campana)) with check (mdy_priv.jefe_de(campana));
create policy kpi_ranking_sel on public.kpi_ranking for select to authenticated using (mdy_priv.ve_campana(campana));
create policy kpi_ranking_esc on public.kpi_ranking for all to authenticated
  using (mdy_priv.jefe_de(campana)) with check (mdy_priv.jefe_de(campana));
create policy kpi_logros_sel on public.kpi_logros for select to authenticated
  using (lower(usuario) = (select mdy_priv.yo()) or mdy_priv.jefe_de(campana));
create policy kpi_logros_esc on public.kpi_logros for all to authenticated
  using (mdy_priv.jefe_de(campana)) with check (mdy_priv.jefe_de(campana));

create policy com_tipos_sel on public.comisiones_tipos for select to authenticated using (mdy_priv.ve_campana(campana));
create policy com_tipos_esc on public.comisiones_tipos for all to authenticated
  using (mdy_priv.jefe_de(campana)) with check (mdy_priv.jefe_de(campana));
create policy com_ventas_sel on public.comisiones_ventas for select to authenticated
  using (lower(usuario) = (select mdy_priv.yo()) or mdy_priv.jefe_de(campana));
create policy com_ventas_ins on public.comisiones_ventas for insert to authenticated
  with check (lower(usuario) = (select mdy_priv.yo()) and mdy_priv.ve_campana(campana));
create policy com_ventas_del on public.comisiones_ventas for delete to authenticated
  using (lower(usuario) = (select mdy_priv.yo()));
create policy com_metas_sel on public.comisiones_metas for select to authenticated
  using (lower(usuario) = (select mdy_priv.yo()) or mdy_priv.jefe_de(campana));
create policy com_metas_esc on public.comisiones_metas for all to authenticated
  using (mdy_priv.jefe_de(campana)) with check (mdy_priv.jefe_de(campana));
create policy com_config_sel on public.comisiones_config for select to authenticated using (mdy_priv.ve_campana(campana));
create policy com_config_esc on public.comisiones_config for all to authenticated
  using (mdy_priv.jefe_de(campana)) with check (mdy_priv.jefe_de(campana));
