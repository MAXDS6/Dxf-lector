import pandas as pd
import os

def generar_excel_presupuesto(reporte_unidades, ruta_salida):
    """Convierte el reporte de unidades en un archivo Excel."""
    filas = []
    
    # Transformar el diccionario a un formato de tabla
    for pestaña, datos in reporte_unidades.items():
        if datos:
            for descripcion, info in datos.items():
                filas.append({
                    "Planta / Pestaña": pestaña,
                    "Descripción del Elemento": descripcion,
                    "Cantidad": info['valor'],
                    "Unidad": info['unidad']
                })
                
    if not filas:
        return False, "No hay datos unitarios para exportar."

    try:
        df = pd.DataFrame(filas)
        # Ordenamos la tabla para que se vea ordenada por planta
        df = df.sort_values(by=["Planta / Pestaña", "Cantidad"], ascending=[True, False])
        
        # Guardar en Excel
        df.to_excel(ruta_salida, index=False, engine='openpyxl')
        return True, "Excel exportado exitosamente."
    except Exception as e:
        return False, f"Error al guardar Excel: {e}"
