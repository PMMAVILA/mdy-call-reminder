-- Modulo de desempeno TNPS / TMG (ver kpi_calculo.py, kpi_importador.py, datos_kpi.py).
-- Solo agrega tablas; no modifica las existentes. RLS desactivado igual que
-- el resto del esquema (ver MIGRACION_SUPABASE.md, seccion 9).

-- Una fila por agente, dia y direccion (Entrante/Saliente), ya agregada
-- desde el Report De Trazabilidad(BPO). Sin FK a agentes: el reporte puede
-- traer usuarios que todavia no existen en el app.
create table if not exists public.kpi_diario (
  fecha date not null,
  usuario text not null,
  direccion text not null,
  campana text not null,
  nombre_agente text,
  encuestas integer not null default 0,
  promotores integer not null default 0,
  neutros integer not null default 0,
  detractores integer not null default 0,
  llamadas integer not null default 0,
  segundos_conversacion bigint not null default 0,
  cargado_por text,
  cargado_en timestamptz not null default now(),
  primary key (fecha, usuario, direccion)
);
create index if not exists kpi_diario_campana_fecha_idx on public.kpi_diario (campana, fecha);

-- Objetivos semanales por campana (usuario = '') o por agente.
create table if not exists public.kpi_objetivos (
  campana text not null,
  semana_inicio date not null,
  usuario text not null default '',
  tnps_objetivo numeric,
  tmg_objetivo_seg integer,
  actualizado_por text,
  actualizado_en timestamptz not null default now(),
  primary key (campana, semana_inicio, usuario)
);

-- Nombre de la campana en el reporte (linea "BPO ...") -> campana del app.
create table if not exists public.kpi_campana_alias (
  reporte text primary key,
  campana text not null
);
insert into public.kpi_campana_alias (reporte, campana)
values ('PREMIUM_MDY', 'CLARO PREMIUM')
on conflict (reporte) do nothing;

-- Historial de cargas del reporte.
create table if not exists public.kpi_cargas (
  id bigint generated always as identity primary key,
  campana text not null,
  archivo text,
  fecha_desde date,
  fecha_hasta date,
  filas integer,
  agentes integer,
  cargado_por text,
  cargado_en timestamptz not null default now()
);

-- Ranking del mes ya calculado (lo escribe el supervisor al cargar el
-- reporte): cada agente lee solo su fila en vez de descargar los datos de
-- toda la campana. puesto_semana_anterior = puesto en el acumulado del mes
-- al cierre de la semana anterior (para "subiste N puestos").
create table if not exists public.kpi_ranking (
  campana text not null,
  mes date not null,
  usuario text not null,
  nombre_agente text,
  puesto integer not null,
  puesto_tnps integer,
  puesto_tmg integer,
  tnps numeric,
  tmg_seg numeric,
  encuestas integer not null default 0,
  llamadas integer not null default 0,
  total_agentes integer not null,
  puesto_semana_anterior integer,
  corte date not null,
  actualizado_en timestamptz not null default now(),
  primary key (campana, mes, usuario)
);

-- Medallas de ranking (Numero 1, Remontada): dependen de todo el equipo,
-- asi que se calculan al cargar el reporte. Las individuales (rachas) se
-- derivan en cada PC de los datos propios del agente.
create table if not exists public.kpi_logros (
  usuario text not null,
  medalla text not null,
  fecha date not null,
  campana text not null,
  primary key (usuario, medalla, fecha)
);
