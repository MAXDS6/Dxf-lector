import subprocess
import json
import logging
from pathlib import Path

logger = logging.getLogger("motor_c")
logger.setLevel(logging.INFO)
if not logger.handlers:
    ch = logging.StreamHandler()
    ch.setFormatter(logging.Formatter('%(levelname)s: %(message)s'))
    logger.addHandler(ch)

# ==========================================
# ⚠️ RUTA DE TU EJECUTABLE EN C
# (Cámbiala a donde tengas tu motor.exe)
# ==========================================
MOTOR_EXECUTABLE = "C:\\ruta\\a\\tu\\motor_extractor.exe"
# ==========================================

def escanear_dxf_con_motor(dxf_path: str, material: str) -> list:
    """
    Se conecta al motor nativo en C, le envía el archivo y devuelve 
    la lista de coordenadas matemáticas encontradas.
    """
    logger.info(f"⚙️ Arrancando motor C para buscar: {material}")
    
    try:
        # Ejecutamos tu motor
        resultado = subprocess.run(
            [MOTOR_EXECUTABLE, str(dxf_path), material],
            capture_output=True,
            text=True,
            check=True
        )
        
        # Leemos la respuesta de la consola
        salida_str = resultado.stdout.strip()
        
        # Intentamos convertir la respuesta a una lista de Python (asumiendo que tu C imprime JSON)
        try:
            coordenadas = json.loads(salida_str)
            logger.info(f"✅ Motor C encontró {len(coordenadas)} elementos.")
            return coordenadas
        except json.JSONDecodeError:
            logger.error(f"⚠️ El motor C no devolvió un formato JSON válido. Respondió: {salida_str}")
            return []
            
    except subprocess.CalledProcessError as e:
        logger.error(f"❌ El motor en C falló (Código {e.returncode}). Error interno: {e.stderr}")
        return []
    except Exception as e:
        logger.error(f"❌ Error al intentar abrir el motor en C: {e}")
        return []