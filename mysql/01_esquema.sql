-- =====================================================
-- MDY CALL REMINDER - ESQUEMA PARA MYSQL 8.0+
-- =====================================================
-- Equivalente a la base actual en Supabase (PostgreSQL), tabla por tabla.
-- Mismos nombres de tablas y columnas, para que la migracion de datos sea
-- 1 a 1. Ver mysql/README.md y el documento de estructura.
--
-- Convenciones:
--   * utf8mb4 + collation utf8mb4_0900_ai_ci: sin distinguir mayusculas
--     (el app compara usuarios y campanas asi).
--   * Fechas y horas en DATETIME(6) con la hora de Lima (UTC-5), igual que
--     hoy guarda el escritorio. El servidor debe tener time_zone='-05:00'.
--   * Listas (text[]) y JSON (jsonb) pasan a columnas JSON.
--   * Las reglas de acceso por rol y campana (RLS en Supabase) NO existen en
--     MySQL: las aplica la API intermedia (ver documento, seccion de
--     seguridad). Ningun agente se conecta directo a esta base.
-- =====================================================

CREATE DATABASE IF NOT EXISTS mdy_call_reminder
  DEFAULT CHARACTER SET utf8mb4 DEFAULT COLLATE utf8mb4_0900_ai_ci;
USE mdy_call_reminder;

-- ---------- Catalogos y usuarios ----------

CREATE TABLE campanas (
  nombre              VARCHAR(100) NOT NULL,
  PRIMARY KEY (nombre)
) ENGINE=InnoDB COMMENT='Campanas (lineas de negocio) disponibles';

CREATE TABLE agentes (
  usuario             VARCHAR(64)  NOT NULL COMMENT 'Codigo de login (ej. E3072236)',
  nombre_agente       VARCHAR(150) NOT NULL,
  campana             VARCHAR(100) NULL     COMMENT 'Campana principal',
  contrasena_hash     CHAR(64)     NOT NULL COMMENT 'SHA-256 hex de la clave',
  fecha_alta          DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  debe_cambiar_clave  BOOLEAN      NOT NULL DEFAULT TRUE,
  rol                 VARCHAR(20)  NOT NULL DEFAULT 'Agente' COMMENT 'Agente | Supervisor | Ejecutivo | Master',
  campanas_asignadas  JSON         NULL     COMMENT 'Lista de campanas extra (Supervisor/Ejecutivo)',
  activo              BOOLEAN      NOT NULL DEFAULT TRUE,
  PRIMARY KEY (usuario),
  CONSTRAINT agentes_rol_chk CHECK (rol IN ('Agente', 'Supervisor', 'Ejecutivo', 'Master'))
) ENGINE=InnoDB COMMENT='Usuarios del app (agentes, supervisores, ejecutivos, master)';

-- ---------- Recordatorios (agenda) ----------

CREATE TABLE agenda (
  id                  BIGINT       NOT NULL AUTO_INCREMENT,
  usuario             VARCHAR(64)  NOT NULL COMMENT 'Agente duenio del recordatorio',
  nombre_agente       VARCHAR(150) NULL,
  tipo_seguimiento    VARCHAR(100) NULL,
  fecha_hora_evento   DATETIME(6)  NULL     COMMENT 'Cuando hay que llamar',
  notas_evento        TEXT         NULL,
  anticipacion_minutos INT         NULL DEFAULT 0 COMMENT 'Minutos de aviso previo',
  fecha_creacion      DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  notificado          BOOLEAN      NOT NULL DEFAULT FALSE,
  status              VARCHAR(40)  NOT NULL DEFAULT 'Pendiente' COMMENT 'Pendiente | Atencion confirmada',
  enlace_evidencia    TEXT         NULL,
  titulo              VARCHAR(255) NULL,
  customer_id         VARCHAR(100) NULL,
  contacto            TEXT         NULL     COMMENT 'Telefono cifrado por el app (crypto.key)',
  asunto              TEXT         NULL,
  nro_sot             VARCHAR(100) NULL,
  motivo              TEXT         NULL,
  detalle             TEXT         NULL,
  prioridad           VARCHAR(20)  NULL     COMMENT '"Si" si lo asigno un supervisor como prioritario',
  asignado_por        VARCHAR(64)  NULL,
  sheets_fila         BIGINT       NULL     COMMENT 'Fila de origen en Google Sheets (historico)',
  actualizado_en      DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  usuario_anterior    VARCHAR(64)  NULL     COMMENT 'Agente previo si se reasigno',
  PRIMARY KEY (id),
  UNIQUE KEY agenda_sheets_fila_key (sheets_fila),
  KEY agenda_actualizado_en_idx (actualizado_en),
  KEY idx_agenda_fecha_hora_evento (fecha_hora_evento),
  KEY idx_agenda_status (status),
  KEY idx_agenda_usuario (usuario),
  CONSTRAINT agenda_usuario_fkey FOREIGN KEY (usuario) REFERENCES agentes (usuario) ON UPDATE CASCADE
) ENGINE=InnoDB COMMENT='Recordatorios de llamada';

-- En Supabase lo hacia el trigger agenda_marcar_actualizado.
DELIMITER //
CREATE TRIGGER agenda_marcar_actualizado BEFORE UPDATE ON agenda
FOR EACH ROW
BEGIN
  SET NEW.actualizado_en = CURRENT_TIMESTAMP(6);
  IF NOT (NEW.usuario <=> OLD.usuario) THEN
    SET NEW.usuario_anterior = OLD.usuario;
  END IF;
END//
DELIMITER ;

CREATE TABLE agenda_seguimiento (
  id                  BIGINT       NOT NULL AUTO_INCREMENT,
  fila_agenda         BIGINT       NOT NULL COMMENT 'agenda.id',
  usuario             VARCHAR(64)  NULL,
  nombre_agente       VARCHAR(150) NULL,
  fecha_hora          DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  comentario          TEXT         NULL,
  PRIMARY KEY (id),
  KEY idx_agenda_seguimiento_fila (fila_agenda),
  CONSTRAINT agenda_seguimiento_fila_agenda_fkey FOREIGN KEY (fila_agenda) REFERENCES agenda (id)
) ENGINE=InnoDB COMMENT='Hilo de comentarios de un recordatorio';

-- ---------- Bitacora, estado en vivo, eventos ----------

CREATE TABLE bitacora (
  id                  BIGINT       NOT NULL AUTO_INCREMENT,
  fecha_guardado      DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  fecha_modificacion  DATETIME(6)  NULL,
  usuario             VARCHAR(64)  NOT NULL,
  nombre_agente       VARCHAR(150) NULL,
  sn_llamada          VARCHAR(100) NULL     COMMENT 'Numero de serie de la llamada',
  motivo              TEXT         NULL,
  notas               TEXT         NULL,
  solucion            TEXT         NULL,
  customer_id         VARCHAR(100) NULL,
  sheets_fila         BIGINT       NULL,
  cliente             VARCHAR(255) NULL     COMMENT 'Nombre del cliente',
  PRIMARY KEY (id),
  UNIQUE KEY bitacora_sheets_fila_key (sheets_fila),
  KEY idx_bitacora_fecha_guardado (fecha_guardado),
  KEY idx_bitacora_sn_llamada (sn_llamada),
  KEY idx_bitacora_usuario (usuario),
  CONSTRAINT bitacora_usuario_fkey FOREIGN KEY (usuario) REFERENCES agentes (usuario) ON UPDATE CASCADE
) ENGINE=InnoDB COMMENT='Bitacora de atenciones';

CREATE TABLE estado_en_vivo (
  usuario             VARCHAR(64)  NOT NULL,
  nombre_agente       VARCHAR(150) NULL,
  campana             VARCHAR(100) NULL,
  en_mute             BOOLEAN      NOT NULL DEFAULT FALSE,
  ultima_actualizacion DATETIME(6) NULL,
  ultimo_latido       DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT 'Senal cada 60 s; conectado si < 120 s',
  PRIMARY KEY (usuario),
  KEY idx_estado_en_vivo_campana (campana),
  CONSTRAINT estado_en_vivo_usuario_fkey FOREIGN KEY (usuario) REFERENCES agentes (usuario) ON UPDATE CASCADE
) ENGINE=InnoDB COMMENT='Un registro por agente: conectado / en mute';

CREATE TABLE eventos (
  id                  BIGINT       NOT NULL AUTO_INCREMENT,
  usuario             VARCHAR(64)  NOT NULL,
  nombre_agente       VARCHAR(150) NULL,
  campana             VARCHAR(100) NULL,
  fecha_hora          DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  status              VARCHAR(40)  NULL     COMMENT 'INICIO_SESION | MUTEO | ESPERA ...',
  tiempo_espera       DECIMAL(12,3) NULL    COMMENT 'Duracion en segundos',
  estado              VARCHAR(40)  NULL     COMMENT 'Revision del supervisor',
  sustento_evidencia  TEXT         NULL,
  PRIMARY KEY (id),
  KEY idx_eventos_fecha_hora (fecha_hora),
  KEY idx_eventos_status (status),
  KEY idx_eventos_usuario (usuario),
  CONSTRAINT eventos_usuario_fkey FOREIGN KEY (usuario) REFERENCES agentes (usuario) ON UPDATE CASCADE
) ENGINE=InnoDB COMMENT='Eventos de sesion, muteo y espera (TME)';

CREATE TABLE config_remota (
  usuario             VARCHAR(64)  NOT NULL,
  config_json         JSON         NOT NULL COMMENT 'Ajustes parciales que el supervisor envia',
  aplicado            BOOLEAN      NOT NULL DEFAULT FALSE,
  fecha               DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (usuario),
  CONSTRAINT config_remota_usuario_fkey FOREIGN KEY (usuario) REFERENCES agentes (usuario) ON UPDATE CASCADE
) ENGINE=InnoDB COMMENT='Configuracion enviada por el supervisor al escritorio del agente';

-- ---------- Desempeno: TNPS / TMG ----------

CREATE TABLE kpi_campana_alias (
  reporte             VARCHAR(150) NOT NULL COMMENT 'Nombre de campana como viene en el reporte',
  campana             VARCHAR(100) NOT NULL COMMENT 'Campana del app',
  PRIMARY KEY (reporte)
) ENGINE=InnoDB;

CREATE TABLE kpi_cargas (
  id                  BIGINT       NOT NULL AUTO_INCREMENT,
  campana             VARCHAR(100) NOT NULL,
  archivo             VARCHAR(255) NULL,
  fecha_desde         DATE         NULL,
  fecha_hasta         DATE         NULL,
  filas               INT          NULL,
  agentes             INT          NULL,
  cargado_por         VARCHAR(64)  NULL,
  cargado_en          DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id)
) ENGINE=InnoDB COMMENT='Historial de cargas de reportes';

CREATE TABLE kpi_diario (
  fecha               DATE         NOT NULL,
  usuario             VARCHAR(64)  NOT NULL,
  direccion           VARCHAR(20)  NOT NULL COMMENT 'Entrante | Saliente',
  campana             VARCHAR(100) NOT NULL,
  nombre_agente       VARCHAR(150) NULL,
  encuestas           INT          NOT NULL DEFAULT 0,
  promotores          INT          NOT NULL DEFAULT 0,
  neutros             INT          NOT NULL DEFAULT 0,
  detractores         INT          NOT NULL DEFAULT 0,
  llamadas            INT          NOT NULL DEFAULT 0,
  segundos_conversacion BIGINT     NOT NULL DEFAULT 0,
  cargado_por         VARCHAR(64)  NULL,
  cargado_en          DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (fecha, usuario, direccion),
  KEY kpi_diario_campana_fecha_idx (campana, fecha)
) ENGINE=InnoDB COMMENT='Totales diarios por agente (base de TNPS y TMG)';

CREATE TABLE kpi_logros (
  usuario             VARCHAR(64)  NOT NULL,
  medalla             VARCHAR(60)  NOT NULL,
  fecha               DATE         NOT NULL,
  campana             VARCHAR(100) NOT NULL,
  PRIMARY KEY (usuario, medalla, fecha)
) ENGINE=InnoDB COMMENT='Medallas ganadas';

CREATE TABLE kpi_objetivos (
  campana             VARCHAR(100) NOT NULL,
  semana_inicio       DATE         NOT NULL COMMENT 'Lunes desde el que rige',
  usuario             VARCHAR(64)  NOT NULL DEFAULT '' COMMENT 'Vacio = objetivo de toda la campana',
  tnps_objetivo       DECIMAL(6,2) NULL,
  tmg_objetivo_seg    INT          NULL,
  actualizado_por     VARCHAR(64)  NULL,
  actualizado_en      DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (campana, semana_inicio, usuario)
) ENGINE=InnoDB;

CREATE TABLE kpi_ranking (
  campana             VARCHAR(100) NOT NULL,
  mes                 DATE         NOT NULL COMMENT 'Primer dia del mes',
  usuario             VARCHAR(64)  NOT NULL,
  nombre_agente       VARCHAR(150) NULL,
  puesto              INT          NOT NULL,
  puesto_tnps         INT          NULL,
  puesto_tmg          INT          NULL,
  tnps                DECIMAL(8,2) NULL,
  tmg_seg             DECIMAL(10,2) NULL,
  encuestas           INT          NOT NULL DEFAULT 0,
  llamadas            INT          NOT NULL DEFAULT 0,
  total_agentes       INT          NOT NULL,
  puesto_semana_anterior INT       NULL,
  corte               DATE         NOT NULL COMMENT 'Ultimo dia con datos incluido',
  actualizado_en      DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  racha_tnps          INT          NULL,
  racha_tmg           INT          NULL,
  PRIMARY KEY (campana, mes, usuario)
) ENGINE=InnoDB COMMENT='Foto del ranking mensual (se recalcula en cada carga)';

-- ---------- Comisiones ----------

CREATE TABLE comisiones_config (
  campana             VARCHAR(100) NOT NULL,
  excluir_domingos    BOOLEAN      NOT NULL DEFAULT TRUE,
  tramos_amonestacion JSON         NOT NULL COMMENT '[{"count":n,"factor":f}, ...]',
  PRIMARY KEY (campana)
) ENGINE=InnoDB;

CREATE TABLE comisiones_tipos (
  campana             VARCHAR(100) NOT NULL,
  tipo_id             VARCHAR(60)  NOT NULL,
  nombre              VARCHAR(150) NOT NULL,
  color               VARCHAR(20)  NULL,
  icono               VARCHAR(60)  NULL,
  calc_mode           VARCHAR(40)  NOT NULL COMMENT 'flatAmount | tierByAmount | tierByQty | tierByMonthlyCumplimiento',
  unidad              VARCHAR(20)  NULL     COMMENT 'percent | amount',
  tarifa              DECIMAL(14,4) NULL,
  tramos              JSON         NULL,
  aplica_amonestacion BOOLEAN      NOT NULL DEFAULT FALSE,
  meta_mensual        DECIMAL(14,2) NULL,
  fuente              VARCHAR(40)  NULL,
  orden               INT          NOT NULL DEFAULT 0,
  activo              BOOLEAN      NOT NULL DEFAULT TRUE,
  actualizado_por     VARCHAR(64)  NULL,
  actualizado_en      DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (campana, tipo_id)
) ENGINE=InnoDB COMMENT='Tipos de venta y como se comisionan';

CREATE TABLE comisiones_metas (
  usuario             VARCHAR(64)  NOT NULL,
  mes                 DATE         NOT NULL,
  campana             VARCHAR(100) NOT NULL,
  meta_comision       DECIMAL(14,2) NOT NULL DEFAULT 0,
  amonestaciones      INT          NOT NULL DEFAULT 0,
  actualizado_por     VARCHAR(64)  NULL,
  actualizado_en      DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (usuario, mes)
) ENGINE=InnoDB;

CREATE TABLE comisiones_ventas (
  id                  BIGINT       NOT NULL AUTO_INCREMENT,
  usuario             VARCHAR(64)  NOT NULL,
  campana             VARCHAR(100) NOT NULL,
  fecha               DATE         NOT NULL,
  tipo_id             VARCHAR(60)  NOT NULL,
  monto_plan          DECIMAL(14,2) NOT NULL DEFAULT 0,
  cantidad            INT          NOT NULL DEFAULT 1,
  nota                TEXT         NULL,
  creado_en           DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY comisiones_ventas_campana_fecha_idx (campana, fecha),
  KEY comisiones_ventas_usuario_fecha_idx (usuario, fecha)
) ENGINE=InnoDB COMMENT='Ventas registradas por el agente';

-- ---------- Panel web (notificaciones push) ----------

CREATE TABLE push_subs (
  endpoint            VARCHAR(512) NOT NULL,
  usuario             VARCHAR(64)  NOT NULL,
  suscripcion         JSON         NOT NULL,
  fecha               DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (endpoint),
  CONSTRAINT push_subs_usuario_fkey FOREIGN KEY (usuario) REFERENCES agentes (usuario) ON UPDATE CASCADE
) ENGINE=InnoDB COMMENT='Suscripciones push del panel web';

CREATE TABLE push_notificados (
  clave               VARCHAR(191) NOT NULL,
  fecha               DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (clave)
) ENGINE=InnoDB COMMENT='Avisos push ya enviados (para no repetir)';

-- ---------- Consultas que hoy son funciones (RPC) en Supabase ----------
-- En MySQL quedan como vistas; la API filtra por campana y fechas y
-- verifica que el usuario pueda ver esa campana.

CREATE VIEW v_kpi_ranking_dia AS
  SELECT campana, fecha, direccion, usuario, MAX(nombre_agente) AS nombre_agente,
         SUM(encuestas) AS encuestas, SUM(promotores) AS promotores, SUM(neutros) AS neutros,
         SUM(detractores) AS detractores, SUM(llamadas) AS llamadas, SUM(segundos_conversacion) AS segundos
    FROM kpi_diario GROUP BY campana, fecha, direccion, usuario;

CREATE VIEW v_kpi_campana_dia AS
  SELECT campana, fecha, direccion,
         SUM(encuestas) AS encuestas, SUM(promotores) AS promotores, SUM(neutros) AS neutros,
         SUM(detractores) AS detractores, SUM(llamadas) AS llamadas, SUM(segundos_conversacion) AS segundos
    FROM kpi_diario GROUP BY campana, fecha, direccion;
