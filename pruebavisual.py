import cv2
import fitz  # PyMuPDF
import numpy as np
import time

print("🏗️ Renderizando PDF en RAM (Capa Limpia autoexportada)...")
ruta_pdf = "test-08_ENCHUFES.pdf" 
start_time = time.time()

try:
    doc = fitz.open(ruta_pdf)
    pagina = doc.load_page(0)
    matriz = fitz.Matrix(300/72.0, 300/72.0)
    pix = pagina.get_pixmap(matrix=matriz, alpha=False)
    img_array = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
except Exception as e:
    print(f"❌ Error leyendo PDF: {e}")
    exit()

plano_bgr = cv2.cvtColor(img_array, cv2.COLOR_RGB2BGR)
plano_gris = cv2.cvtColor(plano_bgr, cv2.COLOR_BGR2GRAY)

# --- FRONTEND SIMULADO: DOBLE ZOOM (Modo Oscuro) ---
alto_original, ancho_original = plano_bgr.shape[:2]
escala = 850 / alto_original
plano_display = cv2.resize(plano_bgr, (int(ancho_original * escala), 850)) if escala < 1.0 else plano_bgr

plano_display_negativo = cv2.bitwise_not(plano_display)
print("🖱️ PASO 1: Encierra la HABITACION (Macro).")
roi_macro = cv2.selectROI("1. Selecciona la HABITACION (Macro)", plano_display_negativo, showCrosshair=False)
cv2.destroyAllWindows()

x_m, y_m, w_m, h_m = roi_macro
if w_m == 0: exit()

x1_g, y1_g = int(x_m / escala), int(y_m / escala)
x2_g, y2_g = int((x_m + w_m) / escala), int((y_m + h_m) / escala)
zona_alta_res_gris = plano_gris[y1_g:y2_g, x1_g:x2_g]
zona_alta_res_negativa = cv2.bitwise_not(zona_alta_res_gris)

print("🖱️ PASO 2: Encierra el ITEM EXACTO (Micro).")
roi_micro = cv2.selectROI("2. Selecciona el ITEM EXACTO", zona_alta_res_negativa, showCrosshair=True)
cv2.destroyAllWindows()

x_i, y_i, w_i, h_i = roi_micro
if w_i == 0: exit()

recorte_gris = zona_alta_res_gris[y_i:y_i+h_i, x_i:x_i+w_i]

# -----------------------------------------------------------
print("🔍 Iniciando OCR Geométrico (Extracción de Constelaciones SIFT)...")

# 1. Crear el detector SIFT
sift = cv2.SIFT_create()

# 2. Extraer "Huellas Dactilares"
kp_recorte, des_recorte = sift.detectAndCompute(recorte_gris, None)
kp_plano, des_plano = sift.detectAndCompute(plano_gris, None)

if des_recorte is None or len(kp_recorte) < 3:
    print("❌ ERROR: El símbolo es demasiado simple (como un círculo vacío). SIFT necesita más esquinas o detalles.")
    exit()

print(f"🌟 El sistema encontró {len(kp_recorte)} puntos clave en tu símbolo.")

# 3. Emparejamiento balístico (Flann / BFMatcher)
bf = cv2.BFMatcher()
matches = bf.knnMatch(des_recorte, des_plano, k=2)

# 4. Filtro estricto de Lowe (Descarta las coincidencias dudosas)
puntos_buenos = []
for m, n in matches:
    if m.distance < 0.70 * n.distance: # 0.70 es el estándar de la industria
        puntos_buenos.append(m)

print(f"🎯 Se encontraron {len(puntos_buenos)} coincidencias de puntos en el plano.")

# 5. Agrupación (Clustering Espacial)
# SIFT encuentra varios puntos por objeto. Los agrupamos si están a una distancia menor al tamaño del enchufe.
centros_objetos = []
radio_agrupacion = max(w_i, h_i) * 0.8 # El radio es el 80% del tamaño de tu selección

if len(puntos_buenos) > 0:
    puntos_destino = np.float32([kp_plano[m.trainIdx].pt for m in puntos_buenos]).reshape(-1, 2)
    
    for pt in puntos_destino:
        x, y = pt[0], pt[1]
        encontrado_en_grupo = False
        
        for i, centro in enumerate(centros_objetos):
            cx, cy = centro
            # Teorema de Pitágoras para calcular distancia entre puntos
            distancia = np.sqrt((x - cx)**2 + (y - cy)**2)
            
            if distancia < radio_agrupacion:
                encontrado_en_grupo = True
                break
                
        if not encontrado_en_grupo:
            centros_objetos.append((x, y))
            # Dibujamos una caja verde alrededor del centro detectado
            x_dibujo, y_dibujo = int(x - w_i/2), int(y - h_i/2)
            cv2.rectangle(plano_bgr, (x_dibujo, y_dibujo), (x_dibujo + w_i, y_dibujo + h_i), (0, 255, 0), 4)

end_time = time.time()
print("-" * 50)
print(f"✅ ¡Conteo Final! Se detectaron {len(centros_objetos)} símbolos estructurados en {end_time - start_time:.2f} segundos.")

plano_resultado_display = cv2.resize(plano_bgr, (0,0), fx=0.5, fy=0.5)
cv2.imwrite("resultado_SaaS_definitivo.jpg", plano_resultado_display)
print("📁 Revisa el archivo 'resultado_SaaS_definitivo.jpg'.")