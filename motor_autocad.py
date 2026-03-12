import win32com.client
import os
import time

def generar_pdf_nativo(ruta_dxf, nombre_pestaña, ruta_pdf_salida):
    """Controla AutoCAD en modo fantasma para exportar un PDF perfecto."""
    try:
        # Aseguramos rutas absolutas (Windows COM las exige)
        ruta_dxf = os.path.abspath(ruta_dxf)
        ruta_pdf_salida = os.path.abspath(ruta_pdf_salida)
        
        if os.path.exists(ruta_pdf_salida):
            try: os.remove(ruta_pdf_salida)
            except: pass

        # 1. Iniciar AutoCAD como un "fantasma"
        acad = win32com.client.Dispatch("AutoCAD.Application")
        acad.Visible = False 
        
        # 2. Abrir el archivo (¡EL FIX CLAVE ESTÁ AQUÍ!)
        acad.Documents.Open(ruta_dxf)
        
        # Obligamos a Python a capturar el documento que está activo en AutoCAD
        doc = acad.ActiveDocument
        
        # 3. Desactivar el ploteo en 2do plano para que Python no se impaciente
        doc.SetVariable("BACKGROUNDPLOT", 0)
        
        # 4. Buscador inteligente de pestañas (Ignora espacios invisibles y mayúsculas)
        layout_objetivo = None
        for layout in doc.Layouts:
            if layout.Name.strip().lower() == nombre_pestaña.strip().lower():
                layout_objetivo = layout
                break
                
        if not layout_objetivo:
            doc.Close(False)
            return False, f"AutoCAD no encontró la pestaña '{nombre_pestaña}' internamente."
            
        # 5. Cambiar a la pestaña correcta y configurar la impresora PDF
        doc.ActiveLayout = layout_objetivo
        doc.ActiveLayout.ConfigName = "DWG To PDF.pc3"
        
        # 6. ¡Ejecutar la exportación!
        doc.Plot.PlotToFile(ruta_pdf_salida, "DWG To PDF.pc3")
        
        # 7. Cerrar el documento sin guardar cambios
        doc.Close(False)
        
        # 8. Esperar a que el archivo se termine de escribir en el disco
        timeout = 15
        start = time.time()
        while not os.path.exists(ruta_pdf_salida) and (time.time() - start) < timeout:
            time.sleep(1)
            
        if os.path.exists(ruta_pdf_salida):
            return True, "PDF nativo exportado por AutoCAD."
        else:
            return False, "AutoCAD no generó el archivo a tiempo."
            
    except Exception as e:
        # Si algo falla, intentamos cerrar el documento para que no quede AutoCAD trabado en el fondo
        try:
            acad = win32com.client.Dispatch("AutoCAD.Application")
            if acad.ActiveDocument:
                acad.ActiveDocument.Close(False)
        except: pass
        
        return False, f"Error interno controlando AutoCAD: {str(e)}"