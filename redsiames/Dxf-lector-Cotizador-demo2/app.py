"""
app.py
Servidor FastAPI para el Motor de Precios y Lector CAD.
"""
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
from pricing.scraper import PriceEngine
from pricing import cache
from processing.dxf_processor import obtener_nombres_layouts, exportar_layouts_seleccionados
from processing.ai_scanner import escanear_pdf_con_ia
from processing.motor_bridge import escanear_dxf_con_motor
from processing.ia_motor import escaneo_inteligente

# --- Configuración ---
app = FastAPI(
    title="Motor de Precios IA",
    description="Lector de CAD, Extractor de Excel y Buscador de precios.",
    version="2.0.0",
)

templates = Jinja2Templates(directory="templates")

UPLOAD_DIR = Path(__file__).parent / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)
OUTPUT_DIR = Path(__file__).parent / "outputs"
OUTPUT_DIR.mkdir(exist_ok=True)

# --- Configurar carpeta estática ---
app.mount("/outputs", StaticFiles(directory="outputs"), name="outputs")

_engine: Optional[PriceEngine] = None

async def _get_engine() -> PriceEngine:
    global _engine
    if _engine is None:
        _engine = PriceEngine()
    return _engine

@app.on_event("shutdown")
async def shutdown_event():
    global _engine
    if _engine:
        await _engine.close()
        _engine = None

# --- Heurísticas para detectar columnas en Excel ---
_NAME_HEADERS = {"nombre", "item", "ítem", "material", "descripcion", "descripción", "producto", "detalle", "articulo", "artículo", "name", "description"}
_QTY_HEADERS = {"cantidad", "cant", "qty", "quantity", "unidades", "und", "un", "total", "count"}

def _detect_columns(headers: list[str]) -> tuple[int | None, int | None]:
    name_col, qty_col = None, None
    for i, h in enumerate(headers):
        h_lower = h.strip().lower() if h else ""
        if h_lower in _NAME_HEADERS and name_col is None:
            name_col = i
        elif h_lower in _QTY_HEADERS and qty_col is None:
            qty_col = i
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

        if name_col is None:
            for i, h in enumerate(headers):
                if h and len(h) > 3 and not h.replace(".", "").replace(",", "").isdigit():
                    name_col = i; break
            if name_col is None: name_col = 0

        if qty_col is None:
            for i in range(len(headers)):
                if i != name_col:
                    numeric_count = sum(1 for row in rows[1:min(6, len(rows))] if i < len(row) and row[i] is not None and str(row[i]).replace('.','',1).isdigit())
                    if numeric_count >= len(rows[1:min(6, len(rows))]) * 0.5:
                        qty_col = i; break

        for row in rows[1:]:
            if name_col is not None and name_col < len(row):
                nombre = str(row[name_col]).strip() if row[name_col] else ""
                if not nombre or nombre.lower() in ("none", "nan", ""): continue
                cantidad = 1
                if qty_col is not None and qty_col < len(row) and row[qty_col] is not None:
                    try: cantidad = max(1, int(float(row[qty_col])))
                    except (ValueError, TypeError): cantidad = 1
                all_items.append({"nombre": nombre, "cantidad": cantidad, "hoja": sheet_name})
    wb.close()
    return all_items

def _create_output_excel(items_with_prices: list[dict], output_path: str):
    wb = openpyxl.Workbook()
    sheets = {}
    for item in items_with_prices:
        hoja = item.get("hoja", "General")
        if hoja not in sheets: sheets[hoja] = []
        sheets[hoja].append(item)

    header_font = Font(name="Calibri", bold=True, color="FFFFFF", size=11)
    header_fill = PatternFill(start_color="4A3AFF", end_color="4A3AFF", fill_type="solid")
    header_align = Alignment(horizontal="center", vertical="center", wrap_text=True)
    thin_border = Border(left=Side(style="thin", color="D0D0D0"), right=Side(style="thin", color="D0D0D0"), top=Side(style="thin", color="D0D0D0"), bottom=Side(style="thin", color="D0D0D0"))
    price_fill_found = PatternFill(start_color="E8F5E9", end_color="E8F5E9", fill_type="solid")
    price_fill_not = PatternFill(start_color="FFF3E0", end_color="FFF3E0", fill_type="solid")
    total_font = Font(name="Calibri", bold=True, size=12)
    total_fill = PatternFill(start_color="E8EAF6", end_color="E8EAF6", fill_type="solid")
    link_font = Font(name="Calibri", color="1155CC", underline="single", size=10)

    first_sheet = True
    for sheet_name, sheet_items in sheets.items():
        if first_sheet:
            ws = wb.active; ws.title = sheet_name[:31]; first_sheet = False
        else:
            ws = wb.create_sheet(title=sheet_name[:31])

        headers_row = ["Material (Original)", "Cantidad", "Producto Encontrado", "Precio Unitario", "Precio Total", "Similitud (%)", "Fuente", "Link", "Estado"]
        for col, header in enumerate(headers_row, 1):
            cell = ws.cell(row=1, column=col, value=header)
            cell.font = header_font; cell.fill = header_fill; cell.alignment = header_align; cell.border = thin_border

        for row_idx, item in enumerate(sheet_items, 2):
            precio_unitario = item.get("precio_unitario", 0)
            encontrado = precio_unitario > 0
            fill = price_fill_found if encontrado else price_fill_not

            ws.cell(row=row_idx, column=1, value=item.get("nombre_dxf", item.get("nombre", ""))).border = thin_border
            ws.cell(row=row_idx, column=2, value=item.get("cantidad", 1)).border = thin_border
            ws.cell(row=row_idx, column=2).alignment = Alignment(horizontal="center")
            ws.cell(row=row_idx, column=3, value=item.get("nombre_encontrado", "—")).border = thin_border

            price_cell = ws.cell(row=row_idx, column=4, value=precio_unitario if encontrado else None)
            price_cell.number_format = '#,##0'; price_cell.fill = fill; price_cell.border = thin_border

            total_cell = ws.cell(row=row_idx, column=5, value=item.get("precio_total", 0) if encontrado else None)
            total_cell.number_format = '#,##0'; total_cell.fill = fill; total_cell.border = thin_border

            sim_cell = ws.cell(row=row_idx, column=6, value=item.get("similitud", 0) if encontrado else None)
            sim_cell.number_format = '0.0'; sim_cell.border = thin_border; sim_cell.alignment = Alignment(horizontal="center")
            ws.cell(row=row_idx, column=7, value=item.get("fuente", "—")).border = thin_border

            link = item.get("link", "")
            if link:
                link_cell = ws.cell(row=row_idx, column=8, value="Ver producto")
                link_cell.hyperlink = link; link_cell.font = link_font
            else:
                ws.cell(row=row_idx, column=8, value="—")
            ws.cell(row=row_idx, column=8).border = thin_border

            ws.cell(row=row_idx, column=9, value=item.get("error", "✅ Encontrado" if encontrado else "⚠ Sin precio")).border = thin_border

        last_row = len(sheet_items) + 2
        ws.cell(row=last_row, column=4, value="TOTAL").font = total_font
        ws.cell(row=last_row, column=4).fill = total_fill; ws.cell(row=last_row, column=4).border = thin_border
        total_cell = ws.cell(row=last_row, column=5, value=sum(it.get("precio_total", 0) for it in sheet_items))
        total_cell.font = total_font; total_cell.fill = total_fill; total_cell.number_format = '#,##0'; total_cell.border = thin_border

        for i, w in enumerate([30, 10, 35, 15, 15, 12, 15, 15, 18], 1): ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = "A2"
    wb.save(output_path)


# --- Endpoints del Wizard (Reemplaza los anteriores) ---

@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    return templates.TemplateResponse(request=request, name="index.html", context={"request": request})

@app.post("/process")
async def process_and_download(files: List[UploadFile] = File(...)):
    """
    Recibe múltiples archivos. Fusiona el análisis de DXF (IA) con Excel, y cotiza todo.
    """
    if not files:
        raise HTTPException(status_code=400, detail="No se enviaron archivos.")

    items_totales = []
    base_name = "Cotizacion_Integrada"

    for file in files:
        ext = file.filename.lower().split('.')[-1]
        if ext not in ["xlsx", "xls", "dxf"]: continue
            
        dest = UPLOAD_DIR / file.filename
        try:
            with open(dest, "wb") as buffer:
                shutil.copyfileobj(file.file, buffer)
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Error guardando {file.filename}: {e}")

        # FLUJO DXF (IA)
        if ext == "dxf":
            base_name = Path(file.filename).stem
            try:
                pdfs_generados = exportar_layouts_pdf(str(dest), str(UPLOAD_DIR))
                for pdf_path in pdfs_generados:
                    conteos_ia = escanear_pdf_con_ia(pdf_path)
                    hoja_nombre = Path(pdf_path).stem.split('_')[-1] 
                    for nombre_material, cantidad in conteos_ia.items():
                        items_totales.append({"nombre": nombre_material, "cantidad": cantidad, "hoja": f"Plano CAD ({hoja_nombre})"})
            except Exception as e:
                raise HTTPException(status_code=500, detail=f"Error procesando IA en {file.filename}: {e}")

        # FLUJO EXCEL
        else:
            if base_name == "Cotizacion_Integrada": base_name = Path(file.filename).stem
            try:
                excel_items = _parse_excel(str(dest))
                for it in excel_items: it["hoja"] = f"Excel ({it['hoja']})"
                items_totales.extend(excel_items)
            except Exception as e:
                raise HTTPException(status_code=500, detail=f"Error leyendo {file.filename}: {e}")

    if not items_totales:
        raise HTTPException(status_code=400, detail="No se detectaron materiales en los archivos.")

    # COTIZADOR
    engine = await _get_engine()
    results = []
    for item in items_totales:
        try:
            match = await engine.get_best_price(item["nombre"], "Santiago")
            if match.precio > 0 and match.confianza != "baja":
                results.append({
                    "nombre_dxf": item["nombre"], "cantidad": item["cantidad"], "hoja": item["hoja"],
                    "nombre_encontrado": match.nombre_encontrado, "precio_unitario": match.precio,
                    "precio_total": match.precio * item["cantidad"], "similitud": match.similitud,
                    "fuente": match.fuente, "link": match.link,
                })
            else:
                results.append({
                    "nombre_dxf": item["nombre"], "cantidad": item["cantidad"], "hoja": item["hoja"],
                    "nombre_encontrado": match.nombre_encontrado or "—", "precio_unitario": 0, "precio_total": 0,
                    "similitud": match.similitud, "fuente": match.fuente or "—", "link": "", "error": match.error or "Sin precio",
                })
        except Exception as e:
            results.append({"nombre_dxf": item["nombre"], "cantidad": item["cantidad"], "hoja": item["hoja"], "nombre_encontrado": "—", "precio_unitario": 0, "precio_total": 0, "similitud": 0, "fuente": "—", "link": "", "error": str(e)})

    output_name = f"{base_name}_Cotizado.xlsx"
    output_path = OUTPUT_DIR / output_name
    _create_output_excel(results, str(output_path))

    return FileResponse(path=str(output_path), filename=output_name, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# --- Endpoints del Wizard ---

from pydantic import BaseModel
from typing import List

@app.post("/api/wizard/paso1-subir")
async def wizard_subir(file: UploadFile = File(...)):
    """Paso 1: Sube el archivo y lee los nombres rápido con ezdxf."""
    dest = UPLOAD_DIR / file.filename
    with open(dest, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    nombres = obtener_nombres_layouts(str(dest))
    return {"mensaje": "Leído", "nombres": nombres, "archivo": file.filename}

class RequestExportar(BaseModel):
    archivo: str
    layouts: List[str]

@app.post("/api/wizard/paso1-exportar")
async def wizard_exportar(data: RequestExportar):
    """Paso 1.5: Envía la lista a AutoCAD para crear los PDFs finales."""
    ruta_archivo = UPLOAD_DIR / data.archivo
    pdfs = exportar_layouts_seleccionados(str(ruta_archivo), data.layouts, str(OUTPUT_DIR))
    return {"layouts": pdfs}

class ScanRequest(BaseModel):
    x: float
    y: float
    nombre_material: str

@app.post("/api/wizard/paso2-scan")
async def wizard_scan(data: dict):
    pdf_url = data.get("pdf_url") 
    norm_x = data.get("norm_x")
    norm_y = data.get("norm_y")
    norm_w = data.get("norm_w") # NUEVO
    norm_h = data.get("norm_h") # NUEVO
    material = data.get("nombre_material")
    
    if not pdf_url or norm_x is None:
        return {"error": "Faltan datos para el escaneo."}
    
    nombre_archivo_pdf = pdf_url.split("/")[-1]
    ruta_pdf_local = OUTPUT_DIR / nombre_archivo_pdf
    
    if not ruta_pdf_local.exists():
        return {"error": "PDF no encontrado."}

    try:
        coordenadas = escaneo_inteligente(str(ruta_pdf_local), norm_x, norm_y, norm_w, norm_h, material)
        return {"mensaje": "Ok", "material": material, "coordenadas": coordenadas}
    except Exception as e:
        return {"error": str(e)}

class CotizarRequest(BaseModel):
    items: dict 
    nombre_archivo: str

@app.post("/api/wizard/paso3-cotizar")
async def wizard_cotizar(data: CotizarRequest):
    if not data.items:
        raise HTTPException(status_code=400, detail="No hay items para cotizar")

    engine = await _get_engine()
    results = []

    for nombre, cantidad in data.items.items():
        match = await engine.get_best_price(nombre, "Santiago")
        encontrado = match.precio > 0 and match.confianza != "baja"
        
        results.append({
            "nombre_dxf": nombre, "cantidad": cantidad, "hoja": "Planta General (PDF)",
            "nombre_encontrado": match.nombre_encontrado if encontrado else "—",
            "precio_unitario": match.precio if encontrado else 0,
            "precio_total": (match.precio * cantidad) if encontrado else 0,
            "similitud": match.similitud if encontrado else 0,
            "fuente": match.fuente if encontrado else "—",
            "link": match.link if encontrado else "",
            "error": "✅ Encontrado" if encontrado else (match.error or "Sin precio")
        })

    base_name = Path(data.nombre_archivo).stem
    output_name = f"{base_name}_Cotizado_IA.xlsx"
    output_path = OUTPUT_DIR / output_name
    _create_output_excel(results, str(output_path))

    return {"mensaje": "Cotización exitosa", "excel_url": f"/outputs/{output_name}"}