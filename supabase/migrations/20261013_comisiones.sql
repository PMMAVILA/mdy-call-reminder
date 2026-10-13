-- Modulo de comisiones (ver comisiones.py, datos_comisiones.py, comisiones_ui.py).
-- Unifica en el app la "Calculadora de Comisiones" que era una pagina web
-- aparte. Solo agrega tablas; RLS desactivado igual que el resto del esquema.

-- Tabla de comision de cada tipo de venta, por campana. El supervisor la
-- arma con "Usar tablas base" (comisiones.tipos_base) y la ajusta.
create table if not exists public.comisiones_tipos (
  campana text not null,
  tipo_id text not null,
  nombre text not null,
  color text,
  icono text,
  calc_mode text not null,          -- flatPercent, flatAmount, tierByAmount, tierByQty, tierByMonthlyCount, tierByMonthlyCumplimiento
  unidad text,                      -- 'percent' o 'monto' (tramos)
  tarifa numeric,                   -- modos flat
  tramos jsonb,                     -- [{min, max, value, label?}]
  aplica_amonestacion boolean not null default false,
  meta_mensual numeric,             -- solo tierByMonthlyCumplimiento
  fuente text,
  orden integer not null default 0,
  activo boolean not null default true,
  actualizado_por text,
  actualizado_en timestamptz not null default now(),
  primary key (campana, tipo_id)
);

-- Ventas registradas por los agentes (calculo referencial).
create table if not exists public.comisiones_ventas (
  id bigint generated always as identity primary key,
  usuario text not null,
  campana text not null,
  fecha date not null,
  tipo_id text not null,
  monto_plan numeric not null default 0,
  cantidad integer not null default 1,
  nota text,
  creado_en timestamptz not null default now()
);
create index if not exists comisiones_ventas_campana_fecha_idx on public.comisiones_ventas (campana, fecha);
create index if not exists comisiones_ventas_usuario_fecha_idx on public.comisiones_ventas (usuario, fecha);

-- Meta de comision y amonestaciones de cada agente por mes (mes = dia 1).
create table if not exists public.comisiones_metas (
  usuario text not null,
  mes date not null,
  campana text not null,
  meta_comision numeric not null default 0,
  amonestaciones integer not null default 0,
  actualizado_por text,
  actualizado_en timestamptz not null default now(),
  primary key (usuario, mes)
);

-- Configuracion por campana: dias habiles y factor segun amonestaciones.
create table if not exists public.comisiones_config (
  campana text primary key,
  excluir_domingos boolean not null default true,
  tramos_amonestacion jsonb not null default '[{"count": 0, "factor": 1}, {"count": 1, "factor": 0}]'::jsonb
);
