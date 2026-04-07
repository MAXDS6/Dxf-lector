import cv2
import numpy as np
import math
import fitz  # PyMuPDF
import os
from google import genai
from PIL import Image

def convertir_pdf_a_imagen(ruta_pdf, dpi=400):
    try:
        doc = fitz.open(ruta_pdf)
        pagina = doc.load_page(0)
        zoom = dpi / 72.0
        matriz = fitz.Matrix(zoom, zoom)
        pix = pagina.get_pixmap(matrix=matriz, alpha=False)
        img_array = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
        return cv2.cvtColor(img_array, cv2.COLOR_RGB2BGR)
    except Exception as e:
        print(f"Error procesando PDF: {e}")
        return None

def capturar_multiples_recortes(imagen_bgr):
    """Permite seleccionar MÚLTIPLES símbolos en ráfaga."""
    # PASO 1: Acercamiento a la leyenda
    h, w = imagen_bgr.shape[:2]
    max_h = 850
    if h > max_h:
        scale = max_h / h
        img_display = cv2.resize(imagen_bgr, (int(w * scale), max_h))
    else:
        img_display, scale = imagen_bgr, 1.0

    roi_leyenda = cv2.selectROI("1. Encierra TODA la zona de las leyendas (ENTER continuar)", img_display, showCrosshair=False, fromCenter=False)
    cv2.destroyAllWindows()

    x, y, w_roi, h_roi = roi_leyenda
    if w_roi == 0 or h_roi == 0: return None

    x_orig, y_orig = int(x / scale), int(y / scale)
    w_orig, h_orig = int(w_roi / scale), int(h_roi / scale)
    img_leyenda = imagen_bgr[y_orig:y_orig+h_orig, x_orig:x_orig+w_orig]

    # PASO 2: Selección en Ráfaga
    h_leyenda = img_leyenda.shape[0]
    if h_leyenda > 900:
        escala_leyenda = 900 / h_leyenda
        img_leyenda_display = cv2.resize(img_leyenda, (int(img_leyenda.shape[1] * escala_leyenda), 900))
    else:
        img_leyenda_display, escala_leyenda = img_leyenda, 1.0

    instrucciones = "2. RECORTA SIMBOLO -> PRESIONA ESPACIO. REPITE. (PRESIONA ESC PARA TERMINAR)"
    # selectROIs permite hacer una lista de recortes
    rois = cv2.selectROIs(instrucciones, img_leyenda_display, showCrosshair=True, fromCenter=False)
    cv2.destroyAllWindows()

    if len(rois) == 0: return None

    lista_resultados = []
    
    # Procesamos todos los cuadritos que dibujaste
    for i, roi in enumerate(rois):
        xs, ys, ws, hs = roi
        if ws == 0 or hs == 0: continue

        x_final, y_final = int(xs / escala_leyenda), int(ys / escala_leyenda)
        w_final, h_final = int(ws / escala_leyenda), int(hs / escala_leyenda)
        
        template = img_leyenda[y_final:y_final+h_final, x_final:x_final+w_final]

        # Cortamos hacia la derecha para atrapar el texto de cada símbolo
        ctx_x1 = max(0, x_final - 100)
        ctx_y1 = max(0, y_final - 100)
        ctx_x2 = min(img_leyenda.shape[1], x_final + w_final + 1200)
        ctx_y2 = min(img_leyenda.shape[0], y_final + h_final + 100)

        context_img = img_leyenda[ctx_y1:ctx_y2, ctx_x1:ctx_x2]
        ruta_contexto = f"temp_contexto_{i}.png"
        cv2.imwrite(ruta_contexto, context_img)

        lista_resultados.append((template, ruta_contexto))

    return lista_resultados

def leer_texto_de_imagen(ruta_img_contexto):
    client = genai.Client(api_key="AIzaSyDbqZE6G7hWrBthgh5LEsPZGhfaqld4SOU")
    try:
        imagen = Image.open(ruta_img_contexto)
        prompt = """
        Eres un ingeniero evaluando la leyenda de un plano CAD. Extrae la descripción del símbolo principal.
        REGLAS:
        1. NO des explicaciones. Solo el nombre.
        2. IGNORA cantidades ("x3 unid").
        3. IGNORA letras sueltas de referencia.
        4. Devuelve ÚNICAMENTE la descripción en MAYÚSCULAS.
        """
        response = client.models.generate_content(model='gemini-2.5-flash', contents=[prompt, imagen])
        return response.text.strip().replace('\n', '')
    except: return "ELEMENTO DESCONOCIDO"

def contar_simbolos_visualmente(img_plano, template_img, threshold=0.70):
    plano_gray = cv2.cvtColor(img_plano, cv2.COLOR_BGR2GRAY)
    template_gray = cv2.cvtColor(template_img, cv2.COLOR_BGR2GRAY)

    puntos_detectados = []
    angulos = [
        (0, template_gray),
        (90, cv2.rotate(template_gray, cv2.ROTATE_90_CLOCKWISE)),
        (180, cv2.rotate(template_gray, cv2.ROTATE_180)),
        (270, cv2.rotate(template_gray, cv2.ROTATE_90_COUNTERCLOCKWISE))
    ]

    for angulo, templ in angulos:
        res = cv2.matchTemplate(plano_gray, templ, cv2.TM_CCOEFF_NORMED)
        loc = np.where(res >= threshold)
        for pt in zip(*loc[::-1]):
            centro_x = pt[0] + templ.shape[1] // 2
            centro_y = pt[1] + templ.shape[0] // 2
            pt_centro = (centro_x, centro_y)

            duplicado = False
            for p_guardado in puntos_detectados:
                if math.dist(pt_centro, p_guardado) < 20: 
                    duplicado = True
                    break
            if not duplicado: puntos_detectados.append(pt_centro)

    total = len(puntos_detectados)
    if total > 0: total -= 1 
    return total