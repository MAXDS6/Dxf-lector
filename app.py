"""
app.py
Servidor FastAPI para el Motor de Precios de materiales de construcción.
Recibe un Excel del lector DXF, busca precios y devuelve un Excel con resultados.
"""

from fastapi import FastAPI, Request, HTTPException, File, UploadFile
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.templating import Jinja2Templates
from typing import Optional
from pathlib import Path
import shutil
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
import tempfile
import os
import json

from pricing.scraper import PriceEngine
from pricing import cache

# --- Configuración ---
app = FastAPI(
    title="Motor de Precios",
    description="Buscador de precios de materiales de construcción en sitios chilenos.",
    version="1.0.0",
)

templates = Jinja2Templates(directory="templates")

UPLOAD_DIR = Path(__file__).parent / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)
OUTPUT_DIR = Path(__file__).parent / "outputs"
OUTPUT_DIR.mkdir(exist_ok=True)

# Instancia global del motor de precios (reutiliza el browser)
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


# --- Heurísticas para detectar columnas ---
_NAME_HEADERS = {
    "nombre", "item", "ítem", "material", "descripcion", "descripción",
    "producto", "detalle", "articulo", "artículo", "name", "description",
}
_QTY_HEADERS = {
    "cantidad", "cant", "qty", "quantity", "unidades", "und", "un",
    "total", "count",
}


def _detect_columns(headers: list[str]) -> tuple[int | None, int | None]:
    name_col = None
    qty_col = None
    for i, h in enumerate(headers):
        h_lower = h.strip().lower() if h else ""
        if h_lower in _NAME_HEADERS and name_col is None:
            name_col = i
        elif h_lower in _QTY_HEADERS and qty_col is None:
            qty_col = i
    return name_col, qty_col


def _parse_excel(filepath: str) -> list[dict]:
    """Lee un Excel y extrae ítems con nombre, cantidad y hoja de origen."""
    wb = openpyxl.load_workbook(filepath, read_only=True, data_only=True)
    all_items = []

    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        rows = list(ws.iter_rows(values_only=True))
        if len(rows) < 2:
            continue

        headers = [str(c) if c else "" for c in rows[0]]
        name_col, qty_col = _detect_columns(headers)

        if name_col is None:
            for i, h in enumerate(headers):
                if h and len(h) > 3 and not h.replace(".", "").replace(",", "").isdigit():
                    name_col = i
                    break
            if name_col is None:
                name_col = 0

        if qty_col is None:
            for i in range(len(headers)):
                if i != name_col:
                    numeric_count = 0
                    for row in rows[1:min(6, len(rows))]:
                        if i < len(row) and row[i] is not None:
                            try:
                                float(row[i])
                                numeric_count += 1
                            except (ValueError, TypeError):
                                pass
                    if numeric_count >= len(rows[1:min(6, len(rows))]) * 0.5:
                        qty_col = i
                        break

        for row in rows[1:]:
            if name_col is not None and name_col < len(row):
                nombre = str(row[name_col]).strip() if row[name_col] else ""
                if not nombre or nombre.lower() in ("none", "nan", ""):
                    continue
                cantidad = 1
                if qty_col is not None and qty_col < len(row) and row[qty_col] is not None:
                    try:
                        cantidad = max(1, int(float(row[qty_col])))
                    except (ValueError, TypeError):
                        cantidad = 1
                all_items.append({
                    "nombre": nombre,
                    "cantidad": cantidad,
                    "hoja": sheet_name,
                })

    wb.close()
    return all_items


def _create_output_excel(items_with_prices: list[dict], output_path: str):
    """Genera un Excel formateado con los precios encontrados."""
    wb = openpyxl.Workbook()

    # Agrupar por hoja de origen
    sheets = {}
    for item in items_with_prices:
        hoja = item.get("hoja", "General")
        if hoja not in sheets:
            sheets[hoja] = []
        sheets[hoja].append(item)

    # Estilos
    header_font = Font(name="Calibri", bold=True, color="FFFFFF", size=11)
    header_fill = PatternFill(start_color="4A3AFF", end_color="4A3AFF", fill_type="solid")
    header_align = Alignment(horizontal="center", vertical="center", wrap_text=True)
    thin_border = Border(
        left=Side(style="thin", color="D0D0D0"),
        right=Side(style="thin", color="D0D0D0"),
        top=Side(style="thin", color="D0D0D0"),
        bottom=Side(style="thin", color="D0D0D0"),
    )
    price_font = Font(name="Calibri", size=11)
    price_fill_found = PatternFill(start_color="E8F5E9", end_color="E8F5E9", fill_type="solid")
    price_fill_not = PatternFill(start_color="FFF3E0", end_color="FFF3E0", fill_type="solid")
    total_font = Font(name="Calibri", bold=True, size=12)
    total_fill = PatternFill(start_color="E8EAF6", end_color="E8EAF6", fill_type="solid")
    link_font = Font(name="Calibri", color="1155CC", underline="single", size=10)

    first_sheet = True
    for sheet_name, sheet_items in sheets.items():
        if first_sheet:
            ws = wb.active
            ws.title = sheet_name[:31]  # Excel limita a 31 chars
            first_sheet = False
        else:
            ws = wb.create_sheet(title=sheet_name[:31])

        # Headers
        headers_row = [
            "Material (Original)",
            "Cantidad",
            "Producto Encontrado",
            "Precio Unitario",
            "Precio Total",
            "Similitud (%)",
            "Fuente",
            "Link",
            "Estado",
        ]
        for col, header in enumerate(headers_row, 1):
            cell = ws.cell(row=1, column=col, value=header)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = header_align
            cell.border = thin_border

        # Data rows
        for row_idx, item in enumerate(sheet_items, 2):
            precio_unitario = item.get("precio_unitario", 0)
            cantidad = item.get("cantidad", 1)
            precio_total = item.get("precio_total", 0)
            encontrado = precio_unitario > 0

            fill = price_fill_found if encontrado else price_fill_not

            ws.cell(row=row_idx, column=1, value=item.get("nombre_dxf", item.get("nombre", ""))).border = thin_border
            ws.cell(row=row_idx, column=2, value=cantidad).border = thin_border
            ws.cell(row=row_idx, column=2).alignment = Alignment(horizontal="center")

            ws.cell(row=row_idx, column=3, value=item.get("nombre_encontrado", "—")).border = thin_border

            price_cell = ws.cell(row=row_idx, column=4, value=precio_unitario if encontrado else None)
            price_cell.number_format = '#,##0'
            price_cell.fill = fill
            price_cell.border = thin_border

            total_cell = ws.cell(row=row_idx, column=5, value=precio_total if encontrado else None)
            total_cell.number_format = '#,##0'
            total_cell.fill = fill
            total_cell.border = thin_border

            sim_cell = ws.cell(row=row_idx, column=6, value=item.get("similitud", 0) if encontrado else None)
            sim_cell.number_format = '0.0'
            sim_cell.border = thin_border
            sim_cell.alignment = Alignment(horizontal="center")

            ws.cell(row=row_idx, column=7, value=item.get("fuente", "—")).border = thin_border

            link = item.get("link", "")
            if link:
                link_cell = ws.cell(row=row_idx, column=8, value="Ver producto")
                link_cell.hyperlink = link
                link_cell.font = link_font
            else:
                ws.cell(row=row_idx, column=8, value="—")
            ws.cell(row=row_idx, column=8).border = thin_border

            estado = item.get("error", "✅ Encontrado" if encontrado else "⚠ Sin precio")
            ws.cell(row=row_idx, column=9, value=estado).border = thin_border

        # Total row
        last_row = len(sheet_items) + 2
        ws.cell(row=last_row, column=4, value="TOTAL").font = total_font
        ws.cell(row=last_row, column=4).fill = total_fill
        ws.cell(row=last_row, column=4).border = thin_border

        total_sum = sum(it.get("precio_total", 0) for it in sheet_items)
        total_cell = ws.cell(row=last_row, column=5, value=total_sum)
        total_cell.font = total_font
        total_cell.fill = total_fill
        total_cell.number_format = '#,##0'
        total_cell.border = thin_border

        # Column widths
        col_widths = [30, 10, 35, 15, 15, 12, 15, 15, 18]
        for i, w in enumerate(col_widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w

        # Freeze top row
        ws.freeze_panes = "A2"

    wb.save(output_path)


# --- Endpoints ---

@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})


@app.post("/upload-excel")
async def upload_excel(file: UploadFile = File(...)):
    """Recibe Excel, parsea los ítems y los devuelve como JSON."""
    if not file.filename.lower().endswith((".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="Solo se aceptan archivos .xlsx")

    dest = UPLOAD_DIR / file.filename
    try:
        with open(dest, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error guardando archivo: {e}")

    try:
        items = _parse_excel(str(dest))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error procesando Excel: {e}")

    if not items:
        raise HTTPException(status_code=400, detail="No se encontraron ítems en el Excel")

    return {
        "archivo": file.filename,
        "total_items": len(items),
        "items": items,
    }


@app.post("/process")
async def process_and_download(file: UploadFile = File(...)):
    """
    Recibe Excel, busca precios para cada ítem en Sodimac/Easy/Construmart,
    y devuelve un Excel con todos los precios.
    """
    if not file.filename.lower().endswith((".xlsx", ".xls")):
        raise HTTPException(status_code=400, detail="Solo se aceptan archivos .xlsx")

    # Guardar archivo subido
    dest = UPLOAD_DIR / file.filename
    try:
        with open(dest, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error guardando archivo: {e}")

    # Parsear ítems
    try:
        items = _parse_excel(str(dest))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error leyendo Excel: {e}")

    if not items:
        raise HTTPException(status_code=400, detail="No se encontraron ítems en el Excel")

    # Buscar precios
    engine = await _get_engine()
    results = []

    for item in items:
        try:
            match = await engine.get_best_price(item["nombre"], "Santiago")
            if match.precio > 0 and match.confianza != "baja":
                results.append({
                    "nombre_dxf": item["nombre"],
                    "cantidad": item["cantidad"],
                    "hoja": item["hoja"],
                    "nombre_encontrado": match.nombre_encontrado,
                    "precio_unitario": match.precio,
                    "precio_total": match.precio * item["cantidad"],
                    "similitud": match.similitud,
                    "fuente": match.fuente,
                    "link": match.link,
                })
            else:
                results.append({
                    "nombre_dxf": item["nombre"],
                    "cantidad": item["cantidad"],
                    "hoja": item["hoja"],
                    "nombre_encontrado": match.nombre_encontrado or "—",
                    "precio_unitario": 0,
                    "precio_total": 0,
                    "similitud": match.similitud,
                    "fuente": match.fuente or "—",
                    "link": "",
                    "error": match.error or "Sin precio encontrado",
                })
        except Exception as e:
            results.append({
                "nombre_dxf": item["nombre"],
                "cantidad": item["cantidad"],
                "hoja": item["hoja"],
                "nombre_encontrado": "—",
                "precio_unitario": 0,
                "precio_total": 0,
                "similitud": 0,
                "fuente": "—",
                "link": "",
                "error": str(e),
            })

    # Generar Excel de salida
    base_name = Path(file.filename).stem
    output_name = f"{base_name}_cotizado.xlsx"
    output_path = OUTPUT_DIR / output_name

    try:
        _create_output_excel(results, str(output_path))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error generando Excel: {e}")

    return FileResponse(
        path=str(output_path),
        filename=output_name,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.get("/cache/stats")
async def cache_stats():
    return await cache.get_stats()


@app.delete("/cache")
async def clear_cache():
    deleted = await cache.clear_all()
    return {"deleted": deleted}
