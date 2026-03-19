import cv2
import numpy as np
import fitz # PyMuPDF
import os
import random
import shutil

CLASE_ID = 0
CARPETA_ERRORES = "./errores_reales"

def convertir_pdf_a_imagen_masiva(ruta_pdf, dpi=300):
    print("📄 Extrayendo símbolo original del PDF...")
    doc = fitz.open(ruta_pdf)
    pagina = doc.load_page(0)
    matriz = fitz.Matrix(dpi/72.0, dpi/72.0)
    pix = pagina.get_pixmap(matrix=matriz, alpha=False)
    img_array = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    return cv2.cvtColor(img_array, cv2.COLOR_RGB2BGR)

def extraer_simbolo_con_mouse(imagen_masiva):
    h, w = imagen_masiva.shape[:2]
    max_h = 850
    scale = max_h / h if h > max_h else 1.0
    img_display = cv2.resize(imagen_masiva, (int(w * scale), max_h)) if h > max_h else imagen_masiva

    roi_macro = cv2.selectROI("1. Encierra la LEYENDA (Zoom)", img_display, showCrosshair=False)
    x_m, y_m, w_m, h_m = roi_macro
    cv2.destroyAllWindows()
    if w_m == 0: return None

    leyenda = imagen_masiva[int(y_m/scale):int((y_m+h_m)/scale), int(x_m/scale):int((x_m+w_m)/scale)]

    roi_micro = cv2.selectROI("2. Recorta el SIMBOLO EXACTO", leyenda, showCrosshair=True)
    cv2.destroyAllWindows()
    x, y, w_roi, h_roi = roi_micro
    if w_roi == 0: return None

    simbolo = leyenda[y:y+h_roi, x:x+w_roi]
    
    bgra = cv2.cvtColor(simbolo, cv2.COLOR_BGR2BGRA)
    blanco_bajo = np.array([200, 200, 200, 255])
    blanco_alto = np.array([255, 255, 255, 255])
    mascara_blanca = cv2.inRange(bgra, blanco_bajo, blanco_alto)
    bgra[mascara_blanca == 255] = [255, 255, 255, 0]
    return bgra

# LA NUEVA MAGIA: Fabricamos un plano falso sin enchufes reales
def generar_fondo_cad(w=800, h=800):
    fondo = np.ones((h, w, 3), dtype=np.uint8) * 255 # Lienzo Blanco
    
    # Dibujar 20 a 40 líneas de CAD al azar (muros, cables)
    for _ in range(random.randint(20, 40)):
        x1, y1 = random.randint(0, w), random.randint(0, h)
        x2, y2 = random.randint(0, w), random.randint(0, h)
        grosor = random.choice([1, 2, 3])
        color = random.choice([(0,0,0), (100,100,100), (200,200,200)]) # Tonos grises y negro
        cv2.line(fondo, (x1, y1), (x2, y2), color, grosor)
        
    # Dibujar 10 a 20 rectángulos (columnas, muebles)
    for _ in range(random.randint(10, 20)):
        x1, y1 = random.randint(0, w), random.randint(0, h)
        x2, y2 = x1 + random.randint(30, 150), y1 + random.randint(30, 150)
        cv2.rectangle(fondo, (x1, y1), (x2, y2), (0,0,0), 1)
        
    return fondo

def fabricar_dataset_seguro(ruta_pdf, cantidad_imagenes=600):
    plano_masivo = convertir_pdf_a_imagen_masiva(ruta_pdf, dpi=300)
    if plano_masivo is None: return

    simbolo_bgra = extraer_simbolo_con_mouse(plano_masivo)
    if simbolo_bgra is None: return

    print(f"🏭 1. Fabricando {cantidad_imagenes} muestras en el CUARTO LIMPIO...")
    for i in range(cantidad_imagenes):
        # Usamos el fondo sintético seguro
        trozo_fondo = generar_fondo_cad(800, 800)
        num_simbolos = random.randint(3, 7) 
        
        with open(f"dataset/labels/train/muestra_{i}.txt", 'w') as f_txt:
            for _ in range(num_simbolos):
                angulos = [cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_180, cv2.ROTATE_90_COUNTERCLOCKWISE, None]
                ang = random.choice(angulos)
                simbolo_usar = cv2.rotate(simbolo_bgra, ang) if ang is not None else simbolo_bgra
                h_s, w_s = simbolo_usar.shape[:2]
                
                x_peg = random.randint(0, 800 - w_s - 1)
                y_peg = random.randint(0, 800 - h_s - 1)
                alpha_s = simbolo_usar[:, :, 3] / 255.0
                
                for c in range(3):
                    trozo_fondo[y_peg:y_peg+h_s, x_peg:x_peg+w_s, c] = (alpha_s * simbolo_usar[:, :, c] + (1-alpha_s) * trozo_fondo[y_peg:y_peg+h_s, x_peg:x_peg+w_s, c])
                
                f_txt.write(f"{CLASE_ID} {(x_peg+w_s/2)/800:.6f} {(y_peg+h_s/2)/800:.6f} {w_s/800:.6f} {h_s/800:.6f}\n")
        
        cv2.imwrite(f"dataset/images/train/muestra_{i}.jpg", trozo_fondo)

    print(f"🛡️ 2. INYECCIÓN DE HARD NEGATIVES (El '4' y las letras)...")
    if os.path.exists(CARPETA_ERRORES):
        archivos_errores = [f for f in os.listdir(CARPETA_ERRORES) if f.endswith(('.png', '.jpg', '.jpeg'))]
        for i, archivo in enumerate(archivos_errores):
            img_error = cv2.imread(os.path.join(CARPETA_ERRORES, archivo))
            if img_error is None: continue
            
            img_error_gris = cv2.cvtColor(img_error, cv2.COLOR_BGR2GRAY)
            img_error_final = cv2.cvtColor(img_error_gris, cv2.COLOR_GRAY2BGR)
            
            nombre_final = f"error_real_{i}.jpg"
            cv2.imwrite(f"dataset/images/train/{nombre_final}", img_error_final)
            
            with open(f"dataset/labels/train/error_real_{i}.txt", 'w') as f_txt:
                pass # Archivo vacío: "ESTO NO ES UN ENCHUFE"
            print(f"✅ Inyectado veneno anti-falsos: {archivo}")

    print("🎉 Dataset Perfecto y Seguro generado.")

if __name__ == "__main__":
    if os.path.exists('dataset'): shutil.rmtree('dataset')
    CARPETAS_NUEVAS = ['dataset/images/train', 'dataset/labels/train', 'simbolos_extraidos']
    for c in CARPETAS_NUEVAS: os.makedirs(c, exist_ok=True)
    
    fabricar_dataset_seguro("test-08_ENCHUFES.pdf", cantidad_imagenes=600)