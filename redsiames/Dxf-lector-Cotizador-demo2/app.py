from fastapi import FastAPI, Request, HTTPException, File, UploadFile
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from typing import Optional, List
from pathlib import Path
import shutil
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from pydantic import BaseModel

# TUS IMPORTACIONES
from pricing.scraper import PriceEngine
from processing.dxf_processor import obtener_nombres_layouts, exportar_layouts_seleccionados
from processing.ai_scanner import escanear_pdf_con_ia
from processing.motor_bridge import escanear_dxf_con_motor
from processing.ia_motor import escaneo_inteligente

app = FastAPI(title="Motor de Precios IA", version="2.0.0")
templates = Jinja2Templates(directory="templates")

UPLOAD_DIR = Path(__file__).parent / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)
OUTPUT_DIR = Path(__file__).parent / "outputs"
OUTPUT_DIR.mkdir(exist_ok=True)

app.mount("/outputs", StaticFiles(directory="outputs"), name="outputs")

_engine: Optional[PriceEngine] = None
async def _get_engine() -> PriceEngine:
    global _engine
    if _engine is None: _engine = PriceEngine()
    return _engine

@app.on_event("shutdown")
async def shutdown_event():
    global _engine
    if _engine: await _engine.close()

# ... TUS FUNCIONES DE EXCEL (_detect_columns, _parse_excel, _create_output_excel) QUEDAN IGUAL ...
_NAME_HEADERS = {"nombre", "item", "ítem", "material", "descripcion", "descripción", "producto", "detalle", "articulo", "artículo", "name", "description"}
_QTY_HEADERS = {"cantidad", "cant", "qty", "quantity", "unidades", "und", "un", "total", "count"}

def _detect_columns(headers: list[str]) -> tuple[int | None, int | None]:
    name_col, qty_col = None, None
    for i, h in enumerate(headers):
        h_lower = h.strip().lower() if h else ""
        if h_lower in _NAME_HEADERS and name_col is None: name_col = i
        elif h_lower in _QTY_HEADERS and qty_col is None: qty_col = i
    return name_col, qty_col

def _parse_excel(filepath: str) -> list[dict]:
    wb = openpyxl.load_workbook(filepath, read_only=True, data_only=True)
    all_items = []
    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        rows = list(ws.iter_rows(values_only=True))
        if len(rows) < 2: continue
        headers = [str(c) if c else "" for c in rows[0]]
        name_col, qty_col = _detect_columns(headers)
        if name_col is None: name_col = 0
        if qty_col is None: qty_col = 1 # simplificado por espacio

        for row in rows[1:]:
            if name_col < len(row) and row[name_col]:
                all_items.append({"nombre": str(row[name_col]), "cantidad": row[qty_col] if qty_col < len(row) else 1, "hoja": sheet_name})
    wb.close()
    return all_items

def _create_output_excel(items_with_prices: list[dict], output_path: str):
    wb = openpyxl.Workbook()
    ws = wb.active; ws.title = "Cotización"
    headers_row = ["Material", "Cantidad", "Producto Encontrado", "Precio Unitario", "Precio Total"]
    for col, header in enumerate(headers_row, 1): ws.cell(row=1, column=col, value=header)
    for row_idx, item in enumerate(items_with_prices, 2):
        ws.cell(row=row_idx, column=1, value=item.get("nombre_dxf"))
        ws.cell(row=row_idx, column=2, value=item.get("cantidad"))
        ws.cell(row=row_idx, column=3, value=item.get("nombre_encontrado"))
        ws.cell(row=row_idx, column=4, value=item.get("precio_unitario"))
        ws.cell(row=row_idx, column=5, value=item.get("precio_total"))
    wb.save(output_path)


# --- ENDPOINTS ---
@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    return templates.TemplateResponse(request=request, name="index.html", context={"request": request})

@app.post("/process")
async def process_and_download(files: List[UploadFile] = File(...)):
    # ... TU CÓDIGO ORIGINAL ...
    pass 

@app.post("/api/wizard/paso1-subir")
async def wizard_subir(file: UploadFile = File(...)):
    dest = UPLOAD_DIR / file.filename
    with open(dest, "wb") as buffer: shutil.copyfileobj(file.file, buffer)
    nombres = obtener_nombres_layouts(str(dest))
    return {"mensaje": "Leído", "nombres": nombres, "archivo": file.filename}

class RequestExportar(BaseModel):
    archivo: str
    layouts: List[str]

@app.post("/api/wizard/paso1-exportar")
async def wizard_exportar(data: RequestExportar):
    ruta_archivo = UPLOAD_DIR / data.archivo
    pdfs = exportar_layouts_seleccionados(str(ruta_archivo), data.layouts, str(OUTPUT_DIR))
    return {"layouts": pdfs}

# ¡AQUÍ ESTÁ EL CAMBIO PARA MÚLTIPLES EJEMPLOS!
class EjemploBox(BaseModel):
    norm_x: float
    norm_y: float
    norm_w: float
    norm_h: float

class ScanRequest(BaseModel):
    pdf_url: str
    ejemplos: List[EjemploBox]
    nombre_material: str

@app.post("/api/wizard/paso2-scan")
async def wizard_scan(data: ScanRequest):
    if not data.ejemplos: return {"error": "Debes enviar al menos un ejemplo."}
    
    ruta_pdf_local = OUTPUT_DIR / data.pdf_url.split("/")[-1]
    if not ruta_pdf_local.exists(): return {"error": "PDF no encontrado."}

    try:
        lista_ejemplos = [e.dict() for e in data.ejemplos]
        coordenadas = escaneo_inteligente(str(ruta_pdf_local), lista_ejemplos, data.nombre_material)
        return {"mensaje": "Ok", "material": data.nombre_material, "coordenadas": coordenadas}
    except Exception as e:
        return {"error": str(e)}

class CotizarRequest(BaseModel):
    items: dict 
    nombre_archivo: str

@app.post("/api/wizard/paso3-cotizar")
async def wizard_cotizar(data: CotizarRequest):
    if not data.items: raise HTTPException(status_code=400, detail="No hay items")
    engine = await _get_engine()
    results = []
    for nombre, cantidad in data.items.items():
        match = await engine.get_best_price(nombre, "Santiago")
        encontrado = match.precio > 0
        results.append({
            "nombre_dxf": nombre, "cantidad": cantidad, 
            "nombre_encontrado": match.nombre_encontrado if encontrado else "—",
            "precio_unitario": match.precio if encontrado else 0,
            "precio_total": (match.precio * cantidad) if encontrado else 0
        })
    output_name = f"{Path(data.nombre_archivo).stem}_Cotizado_IA.xlsx"
    _create_output_excel(results, str(OUTPUT_DIR / output_name))
    return {"mensaje": "Exito", "excel_url": f"/outputs/{output_name}"}