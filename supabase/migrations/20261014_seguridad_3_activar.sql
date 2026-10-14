-- Seguridad, parte 3: ACTIVAR el bloqueo. Aplicar SOLO cuando:
--   1) todas las PCs tengan la build 2026-10-14.35 o posterior (login con
--      Supabase Auth): las builds anteriores entran con la clave anonima y
--      dejan de funcionar;
--   2) la web (Vercel, proyecto call-reminder-web) tenga en SUPABASE_KEY la
--      clave service_role (legacy, formato JWT) en vez de la anon.
--
-- Despues de esto, la clave anonima que va dentro del instalador ya no lee
-- ni escribe nada: todo pedido necesita la sesion de un usuario del app, y
-- cada usuario solo alcanza lo que su rol y campana permiten (parte 2).

alter table public.agentes enable row level security;
alter table public.campanas enable row level security;
alter table public.agenda enable row level security;
alter table public.agenda_seguimiento enable row level security;
alter table public.estado_en_vivo enable row level security;
alter table public.config_remota enable row level security;
alter table public.bitacora enable row level security;
alter table public.eventos enable row level security;
alter table public.kpi_diario enable row level security;
alter table public.kpi_objetivos enable row level security;
alter table public.kpi_campana_alias enable row level security;
alter table public.kpi_cargas enable row level security;
alter table public.kpi_ranking enable row level security;
alter table public.kpi_logros enable row level security;
alter table public.comisiones_tipos enable row level security;
alter table public.comisiones_ventas enable row level security;
alter table public.comisiones_metas enable row level security;
alter table public.comisiones_config enable row level security;
-- Tablas de la web movil (call-reminder-web): sin politicas. La web es un
-- backend en Vercel que valida usuario y campana en su codigo y entra con
-- la clave service_role (variable SUPABASE_KEY de Vercel, nunca en el
-- navegador), que no pasa por RLS.
alter table public.push_subs enable row level security;
alter table public.push_notificados enable row level security;

-- Sin sesion (anon) no hay acceso a ninguna tabla del app.
revoke all on public.agentes, public.campanas, public.agenda, public.agenda_seguimiento,
  public.estado_en_vivo, public.config_remota, public.bitacora, public.eventos,
  public.kpi_diario, public.kpi_objetivos, public.kpi_campana_alias, public.kpi_cargas,
  public.kpi_ranking, public.kpi_logros, public.comisiones_tipos, public.comisiones_ventas,
  public.comisiones_metas, public.comisiones_config, public.push_subs, public.push_notificados
  from anon, authenticated;
-- (authenticated se vuelve a habilitar abajo solo en las tablas del app; las
-- de push quedan solo para la web via service_role)
grant select, insert, update, delete on public.agentes, public.campanas, public.agenda,
  public.agenda_seguimiento, public.estado_en_vivo, public.config_remota, public.bitacora,
  public.eventos, public.kpi_diario, public.kpi_objetivos, public.kpi_campana_alias,
  public.kpi_cargas, public.kpi_ranking, public.kpi_logros, public.comisiones_tipos,
  public.comisiones_ventas, public.comisiones_metas, public.comisiones_config to authenticated;

-- El hash de la clave no se puede leer desde el app (se valida en Auth);
-- se sigue pudiendo escribir (cambio de clave), y el trigger lo pasa a Auth.
revoke select on public.agentes from authenticated;
grant select (usuario, nombre_agente, campana, fecha_alta, debe_cambiar_clave, rol,
              campanas_asignadas, activo) on public.agentes to authenticated;

-- Aplicado en produccion el 2026-10-14. Ajuste posterior del linter:
alter function mdy_priv.email_de(text) set search_path = '';
