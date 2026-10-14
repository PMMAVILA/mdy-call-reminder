-- Racha actual (dias seguidos cumpliendo) de cada agente al corte del
-- ranking. Se publica al cargar el reporte (datos_kpi.publicar_ranking)
-- para que el agente vea el ranking de rachas de su campana sin poder
-- leer los datos diarios de los demas (RLS).
alter table public.kpi_ranking add column if not exists racha_tnps integer,
                               add column if not exists racha_tmg integer;
