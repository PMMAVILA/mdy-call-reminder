-- Ranking por dia y por semana para el asesor (aplicado en produccion el
-- 2026-10-14). El asesor solo puede leer sus propias filas de kpi_diario,
-- asi que no podia armar el ranking de un dia o una semana. Estas funciones
-- devuelven SOLO los totales por agente de su campana (lo mismo que ya ve en
-- el ranking mensual publicado), y solo si el que pregunta ve esa campana.
-- (Cuerpos entre comillas simples: la herramienta de migracion se colgaba con $$.)

create or replace function public.kpi_ranking_periodo(p_campana text, p_desde date, p_hasta date,
                                                      p_direccion text default null)
returns table(usuario text, nombre_agente text, encuestas bigint, promotores bigint, neutros bigint,
              detractores bigint, llamadas bigint, segundos bigint)
language sql stable security definer set search_path = '' as '
  select d.usuario, max(d.nombre_agente), sum(d.encuestas)::bigint, sum(d.promotores)::bigint, sum(d.neutros)::bigint,
         sum(d.detractores)::bigint, sum(d.llamadas)::bigint, sum(d.segundos_conversacion)::bigint
    from public.kpi_diario d
   where d.campana = p_campana and d.fecha between p_desde and p_hasta
     and (p_direccion is null or d.direccion = p_direccion)
     and mdy_priv.ve_campana(p_campana)
   group by d.usuario';

create or replace function public.kpi_dias_con_datos(p_campana text, p_desde date, p_hasta date)
returns setof date language sql stable security definer set search_path = '' as '
  select distinct d.fecha from public.kpi_diario d
   where d.campana = p_campana and d.fecha between p_desde and p_hasta and mdy_priv.ve_campana(p_campana)
   order by 1';

revoke all on function public.kpi_ranking_periodo(text, date, date, text) from public, anon;
revoke all on function public.kpi_dias_con_datos(text, date, date) from public, anon;
grant execute on function public.kpi_ranking_periodo(text, date, date, text) to authenticated;
grant execute on function public.kpi_dias_con_datos(text, date, date) to authenticated;

-- Totales de toda la campana por dia (banda "Resultado de toda la campana"
-- del dia/semana/mes elegido y graficos del asesor sin datos propios).
create or replace function public.kpi_campana_diaria(p_campana text, p_desde date, p_hasta date,
                                                     p_direccion text default null)
returns table(fecha date, encuestas bigint, promotores bigint, neutros bigint, detractores bigint,
              llamadas bigint, segundos bigint)
language sql stable security definer set search_path = '' as '
  select d.fecha, sum(d.encuestas)::bigint, sum(d.promotores)::bigint, sum(d.neutros)::bigint,
         sum(d.detractores)::bigint, sum(d.llamadas)::bigint, sum(d.segundos_conversacion)::bigint
    from public.kpi_diario d
   where d.campana = p_campana and d.fecha between p_desde and p_hasta
     and (p_direccion is null or d.direccion = p_direccion)
     and mdy_priv.ve_campana(p_campana)
   group by d.fecha order by d.fecha';
revoke all on function public.kpi_campana_diaria(text, date, date, text) from public, anon;
grant execute on function public.kpi_campana_diaria(text, date, date, text) to authenticated;
