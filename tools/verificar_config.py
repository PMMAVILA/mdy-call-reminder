# Chequeo previo al build: supabase_config.json debe existir y llevar la
# clave publishable/anon, nunca la service_role (esa salta RLS y quedaria
# instalada en todas las PCs). Lo llama build_exe.bat; sale con error 1 si
# algo no esta bien.
import json
import os
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
from datos_supabase import clave_es_secreta  # noqa: E402

ruta = os.path.join(RAIZ, "supabase_config.json")
if not os.path.exists(ruta):
    sys.exit("ERROR: falta supabase_config.json en la carpeta del proyecto.")
try:
    cfg = json.load(open(ruta, encoding="utf-8"))
except Exception as e:
    sys.exit(f"ERROR: supabase_config.json no es un JSON valido ({e}).")
if not cfg.get("url") or not cfg.get("key"):
    sys.exit("ERROR: supabase_config.json debe tener \"url\" y \"key\".")
if clave_es_secreta(cfg["key"]):
    sys.exit("ERROR: supabase_config.json tiene la clave service_role/secret. Usa la "
             "publishable (Supabase > Project Settings > API Keys).")
if not os.path.exists(os.path.join(RAIZ, "crypto.key")):
    sys.exit("ERROR: falta crypto.key en la carpeta del proyecto.")
print("OK: supabase_config.json usa la clave publica y crypto.key esta presente.")
