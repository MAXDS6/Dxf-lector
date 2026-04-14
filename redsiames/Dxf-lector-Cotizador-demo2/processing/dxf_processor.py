import os
import win32com.client
import pythoncom
import time
import ezdxf
from pathlib import Path
import logging

logger = logging.getLogger("autocad_processor")
logger.setLevel(logging.INFO)
if not logger.handlers:
    ch = logging.StreamHandler()
    ch.setFormatter(logging.Formatter('%(levelname)s: %(message)s'))
    logger.addHandler(ch)

def obtener_nombres_layouts(dxf_path: str) -> list:
    """Usa ezdxf para leer los nombres de las pestañas en 1 segundo."""
    try:
        doc = ezdxf.readfile(dxf_path)
        return [name for name in doc.layouts.names() if name.lower() != 'model']
    except Exception as e:
        logger.error(f"Error leyendo nombres: {e}")
        return []

def exportar_layouts_seleccionados(dxf_path: str, layouts_deseados: list, output_dir: str) -> list:
    """Usa AutoCAD para imprimir SOLO las pestañas elegidas."""
    pythoncom.CoInitialize()
    output_path = Path(output_dir).absolute()
    output_path.mkdir(exist_ok=True)
    rutas_pdfs = []
    dxf_abs_path = str(Path(dxf_path).absolute())

    try:
        try:
            acad = win32com.client.GetActiveObject("AutoCAD.Application")
        except:
            acad = win32com.client.Dispatch("AutoCAD.Application")
        acad.Visible = False 
    except Exception as e:
        logger.error(f"Error de conexión COM: {e}")
        return []

    doc = None
    try:
        for open_doc in acad.Documents:
            if open_doc.FullName.lower() == dxf_abs_path.lower():
                open_doc.Close(False)
                break

        doc = acad.Documents.Open(dxf_abs_path, True)
        time.sleep(1) 
        
        try: doc.SetVariable("BACKGROUNDPLOT", 0)
        except: pass
            
        for layout_name in layouts_deseados:
            try:
                layout = doc.Layouts.Item(layout_name)
            except:
                continue # Si no encuentra la pestaña, salta
                
            safe_name = "".join([c for c in layout_name if c.isalnum() or c=='_'])
            pdf_name = f"{Path(dxf_path).stem}_{safe_name}.pdf"
            full_pdf_path = str(output_path / pdf_name)
            
            if os.path.exists(full_pdf_path):
                try: os.remove(full_pdf_path)
                except: pass
            
            doc.ActiveLayout = layout
            layout.ConfigName = "DWG To PDF.pc3"
            
            # MAGIA PARA QUE NO SE VEA HORRIBLE:
            layout.StyleSheet = "monochrome.ctb" # Todo a blanco y negro limpio
            layout.StandardScale = 0 # Escalar para ajustar al papel
            layout.CenterPlot = True # Centrar el dibujo
            
            doc.Plot.PlotToFile(full_pdf_path, "DWG To PDF.pc3")
            
            timeout = 5
            while not os.path.exists(full_pdf_path) and timeout > 0:
                time.sleep(1)
                timeout -= 1

            if os.path.exists(full_pdf_path):
                rutas_pdfs.append({"nombre": layout_name, "url": f"/outputs/{pdf_name}"})

    except Exception as e:
        logger.error(f"Error imprimiendo: {e}")
    finally:
        if doc:
            try: doc.Close(False)
            except: pass
        pythoncom.CoUninitialize()
        
    return rutas_pdfs