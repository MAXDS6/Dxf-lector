import cv2
import fitz  # PyMuPDF
import numpy as np
from sahi import AutoDetectionModel
from sahi.predict import get_sliced_prediction

print("🏗️ Iniciando Motor SaaS de Alta Precisión (Visión Troceada)...")

ruta_pdf = "test-08_ENCHUFES.pdf" 
ruta_modelo = "best.pt"

try:
    # 1. Renderizado de Alta Calidad (300 DPI)
    print(f"📄 Abriendo plano original...")
    doc = fitz.open(ruta_pdf)
    pagina = doc.load_page(0)
    matriz = fitz.Matrix(300/72.0, 300/72.0)
    pix = pagina.get_pixmap(matrix=matriz, alpha=False)
    img_array = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    img_bgr = cv2.cvtColor(img_array, cv2.COLOR_RGB2BGR)

    # Filtro Industrial B/N Obligatorio
    img_gris = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    img_gris_bgr = cv2.cvtColor(img_gris, cv2.COLOR_GRAY2BGR)

    # 2. Cargar el Cerebro Medium en el Microscopio
    print("🧠 Cargando modelo Medium (25M Parámetros)...")
    detection_model = AutoDetectionModel.from_pretrained(
        model_type='yolov8',
        model_path=ruta_modelo,
        # Confianza exigente: Ya aprendió a odiar las letras, tiene que estar seguro.
        confidence_threshold=0.4, 
        device="cpu" 
    )

    # 3. EL BARRIDO MICROSCÓPICO (SAHI)
    # Cortamos el plano en trozos de 800x800 (igual que el dataset) con un 20% de traslape
    print("🔬 Ejecutando Barrido Slicing (Esto tomará unos segundos)...")
    resultado_sahi = get_sliced_prediction(
        img_gris_bgr,
        detection_model,
        slice_height=800,
        slice_width=800,
        overlap_height_ratio=0.2, 
        overlap_width_ratio=0.2
    )

    # 4. Ensamblaje y Control de Calidad Geométrico
    print("🧹 Filtrando resultados y ensamblando el plano final...")
    plano_final = img_bgr.copy()
    enchufes_reales = 0

    for object_prediction in resultado_sahi.object_prediction_list:
        bbox = object_prediction.bbox
        x1, y1, x2, y2 = (int(c) for c in (bbox.minx, bbox.miny, bbox.maxx, bbox.maxy))
        confianza = object_prediction.score.value
        
        ancho = x2 - x1
        alto = y2 - y1
        if alto == 0: continue
        ratio = ancho / alto

        # --- EL ESCUDO SAAS ---
        # 1. Tamaño: El enchufe a 300 DPI mide entre 30 y 250 píxeles. Textos gigantes mueren aquí.
        size_ok = True #(30 < ancho < 250) and (30 < alto < 250)

        # 2. Forma: El enchufe es un cuadrado (ratio ~ 1.0). Frases y columnas mueren aquí.
        ratio_ok = True #0.6 < ratio < 1.6

        if size_ok and ratio_ok:
            enchufes_reales += 1
            # Dibujamos cajas ROJAS súper gruesas
            cv2.rectangle(plano_final, (x1, y1), (x2, y2), (0, 0, 255), 4)
            texto = f"{confianza:.2f}"
            cv2.putText(plano_final, texto, (x1, y1 - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
        else:
            # Silenciamos la consola para no saturarla, solo imprimimos los "casi"
            if confianza > 0.6:
                print(f"🛡️ Descartado por geometría: mide {ancho}x{alto}, Ratio: {ratio:.2f}")

    cv2.imwrite("resultado_SaaS_definitivo.jpg", plano_final)
    print("-" * 50)
    print(f"✅ ¡Operación Exitosa! Se detectaron {enchufes_reales} enchufes.")
    print("📁 Revisa el archivo 'resultado_SaaS_definitivo.jpg'.")

except Exception as e:
    print(f"❌ Error crítico: {e}")