import cv2
import fitz  # PyMuPDF
import numpy as np
from sahi import AutoDetectionModel
from sahi.predict import get_sliced_prediction

print("🏗️ Iniciando Motor de Inferencia SAHI (Nivel SaaS Blindado)...")

ruta_pdf = "test-08_ENCHUFES.pdf" 
ruta_modelo = "best.pt"

try:
    # 1. Convertir PDF a Imagen de Alta Resolución
    doc = fitz.open(ruta_pdf)
    pagina = doc.load_page(0)
    matriz = fitz.Matrix(300/72.0, 300/72.0)
    pix = pagina.get_pixmap(matrix=matriz, alpha=False)
    img_array = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    img_bgr = cv2.cvtColor(img_array, cv2.COLOR_RGB2BGR)

    # 2. Cargar modelo YOLOv8 dentro del motor SAHI
    print("🧠 Cargando modelo en el microscopio SAHI...")
    detection_model = AutoDetectionModel.from_pretrained(
        model_type='yolov8',
        model_path=ruta_modelo,
        # REGLA 1: Confianza media/baja (0.25). Dejaremos que entren datos, pero...
        confidence_threshold=0.25, 
        device="cpu"
    )

    # 3. EL BARRIDO MICROSCÓPICO (Slicing)
    print("🔬 Escaneando plano por cuadrantes (Barrer Militar)...")
    resultado_sahi = get_sliced_prediction(
        img_bgr,
        detection_model,
        slice_height=512,
        slice_width=512,
        overlap_height_ratio=0.2, # Superposición para no cortar enchufes
        overlap_width_ratio=0.2
    )

    # 4. Control de Calidad Geométrico y Dibujo
    print("🧹 Filtrando resultados y ensamblando el plano final...")
    plano_final = img_bgr.copy()
    enchufes_reales = 0

    for object_prediction in resultado_sahi.object_prediction_list:
        bbox = object_prediction.bbox
        x1, y1, x2, y2 = (int(c) for c in (bbox.minx, bbox.miny, bbox.maxx, bbox.maxy))
        confianza = object_prediction.score.value
        
        ancho = x2 - x1
        alto = y2 - y1
        if alto == 0: continue # Evitar división por cero
        ratio = ancho / alto

        # --- EL ESCUDO GEOMÉTRICO INDUSTRIAL ---
        
        # A) ¿Es demasiado grande? (Filtro de Tamaño Máximo)
        # Tus falsos positivos de texto miden 600+. Tu enchufe real mide < 250px.
        size_ok = ancho < 250 and alto < 250

        # B) ¿Tiene forma de enchufe? (Filtro de Aspecto)
        # Un enchufe real es casi cuadrado (ratio W/H ~ 1.0).
        # Un párrafo es rectangular (ratio W/H ~ 2.0 or > 3.0).
        # Permitimos una variación de forma entre 0.6 y 1.7 (casi cuadrado)
        ratio_ok = 0.6 < ratio < 1.7

        # Dibujar si pasa el control de calidad
        if size_ok and ratio_ok:
            enchufes_reales += 1
            # Dibujamos cajas Rojas súper gruesas (grosor 4) para que destaquen
            cv2.rectangle(plano_final, (x1, y1), (x2, y2), (0, 0, 255), 4)
            # Poner el texto arriba de la caja
            texto = f"Enchufe: {confianza:.2f}"
            cv2.putText(plano_final, texto, (x1, y1 - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
        else:
            # Si no cumple las reglas geométricas, lo delatamos en la consola pero NO lo dibujamos
            # Esto es oro puro para depurar
            print(f"🛡️ Bloqueado falso positivo geométrico: mide {ancho}x{alto}, Ratio: {ratio:.2f}, Conf: {confianza:.2f}")

    # Guardar el plano final blindado
    cv2.imwrite("resultado_final_blindado_saas.jpg", plano_final)
    print("-" * 50)
    print(f"🎉 ¡Inferencia SaaS Finalizada! Se encontraron {enchufes_reales} enchufes legítimos.")
    print("📁 Revisa el archivo 'resultado_final_blindado_saas.jpg'.")

except Exception as e:
    print(f"❌ Error crítico en el motor: {e}")