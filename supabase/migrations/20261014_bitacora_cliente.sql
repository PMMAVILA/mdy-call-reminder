-- Bitacora: el formulario del agente pedia el nombre del "Cliente" y lo
-- mostraba en la vista previa, pero no se guardaba en ninguna columna.
-- Aplicado en produccion el 2026-10-14. Solo agrega una columna (nula en
-- los registros anteriores); los permisos de la tabla ya la cubren.
alter table public.bitacora add column if not exists cliente text;
