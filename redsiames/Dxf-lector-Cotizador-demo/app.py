"""
app.py
Servidor FastAPI para la aplicación de lectura de archivos DXF.
"""

from fastapi import FastAPI, File, UploadFile, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pathlib import Path
import shutil

from processing.dxf_processor import process_dxf, listar_capas, listar_layouts

# --- Configuración ---
UPLOAD_DIR = Path(__file__).parent / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)

app = FastAPI(
    title="Lector DXF",
    description="Aplicación para subir archivos .dxf, aislar capas de iluminación y contar entidades.",
    version="0.1.0",
)

templates = Jinja2Templates(directory="templates")


# --- Endpoints ---

@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    """Muestra el formulario de subida de archivos."""
    return templates.TemplateResponse("index.html", {"request": request})


@app.post("/upload")
async def upload_dxf(file: UploadFile = File(...)):
    """
    Recibe un archivo .dxf, lo guarda temporalmente y lo procesa.
    Retorna un JSON con el conteo de entidades por capa de iluminación.
    """
    # Validar extensión
    if not file.filename.lower().endswith(".dxf"):
        raise HTTPException(
            status_code=400,
            detail="Solo se aceptan archivos con extensión .dxf",
        )

    # Guardar archivo temporalmente
    dest = UPLOAD_DIR / file.filename
    try:
        with open(dest, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al guardar el archivo: {e}")

    # Procesar el DXF
    try:
        resultado = process_dxf(str(dest))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al procesar el DXF: {e}")

    return resultado


@app.get("/capas/{filename}")
async def ver_capas(filename: str):
    """
    Endpoint de debug: lista todas las capas de un archivo ya subido.
    Útil para identificar nombres exactos de capas antes de ajustar filtros.
    """
    filepath = UPLOAD_DIR / filename
    if not filepath.exists():
        raise HTTPException(status_code=404, detail=f"Archivo '{filename}' no encontrado en uploads/")

    try:
        capas = listar_capas(str(filepath))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al leer capas: {e}")

    return {"archivo": filename, "total_capas": len(capas), "capas": capas}


@app.get("/layouts/{filename}")
async def ver_layouts(filename: str):
    """
    Endpoint de debug: lista todas las pestañas/layouts de un archivo ya subido.
    Útil para identificar nombres exactos de pestañas antes de ajustar configuración.
    """
    filepath = UPLOAD_DIR / filename
    if not filepath.exists():
        raise HTTPException(status_code=404, detail=f"Archivo '{filename}' no encontrado en uploads/")

    try:
        layouts = listar_layouts(str(filepath))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al leer layouts: {e}")

    return {"archivo": filename, "total_layouts": len(layouts), "layouts": layouts}
