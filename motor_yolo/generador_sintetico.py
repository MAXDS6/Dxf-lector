import cv2
import numpy as np
import os
import random

# ==========================================
# CONFIGURACIÓN DE LA FÁBRICA
# ==========================================
# Aquí definimos las clases que la IA va a aprender. (0 = Enchufe, 1 = Foco, etc.)
CLASES = {
    "enchufe_fuerza": 0
}

# Carpetas necesarias
CARPETAS = ['fondos', 'simbolos', 'dataset/images/train', 'dataset/labels/train']
for c in CARPETAS:
    os.makedirs(c, exist_ok=True)

def superponer_simbolo_con_transparencia(fondo, simbolo, x_offset, y_offset):
    """Pega el símbolo PNG (con transparencia) sobre el plano de fondo."""
    h_fondo, w_fondo = fondo.shape[:2]
    h_simb, w_simb = simbolo.shape[:2]

    # Evitar que el símbolo se salga del mapa
    if x_offset + w_simb > w_fondo or y_offset + h_simb > h_fondo:
        return fondo, False

    # Separar la imagen del símbolo de su canal Alfa (transparencia)
    b, g, r, a = cv2.split(simbolo)
    simbolo_rgb = cv2.merge((b, g, r))
    mascara = a / 255.0
    mascara_inversa = 1.0 - mascara

    # Extraer la zona del fondo donde irá el símbolo
    zona_fondo = fondo[y_offset:y_offset+h_simb, x_offset:x_offset+w_simb]

    # Mezclar fondo y símbolo usando la máscara de transparencia
    for c in range(0, 3):
        zona_fondo[:, :, c] = (mascara * simbolo_rgb[:, :, c] + mascara_inversa * zona_fondo[:, :, c])

    fondo[y_offset:y_offset+h_simb, x_offset:x_offset+w_simb] = zona_fondo
    return fondo, True

def generar_dataset(cantidad_imagenes=100):
    print(f"🚀 Iniciando Fábrica de Datos: Generando {cantidad_imagenes} planos de entrenamiento...")
    
    # Cargar el símbolo (Debe ser un PNG con fondo transparente)
    # Reemplaza 'simbolo_enchufe.png' con tu archivo real más adelante
    ruta_simbolo = 'simbolos/enchufe.png' 
    if not os.path.exists(ruta_simbolo):
        # Si no existe, creamos un cuadrado rojo falso para que el script funcione ahora mismo
        print("⚠️ No hay símbolo PNG. Creando un 'Enchufe Falso' rojo de prueba...")
        simb_falso = np.zeros((40, 40, 4), dtype=np.uint8)
        cv2.rectangle(simb_falso, (5, 5), (35, 35), (0, 0, 255, 255), -1) # Rojo opaco
        cv2.imwrite(ruta_simbolo, simb_falso)
        
    simbolo_original = cv2.imread(ruta_simbolo, cv2.IMREAD_UNCHANGED)

    for i in range(cantidad_imagenes):
        # 1. Crear un fondo aleatorio (Simulando un pedazo de plano CAD)
        # Fondo blanco de 800x800
        fondo = np.ones((800, 800, 3), dtype=np.uint8) * 255 
        
        # Dibujamos unas "paredes" falsas grises al azar para confundir a la IA (que aprenda a ignorarlas)
        for _ in range(5):
            pt1 = (random.randint(0, 800), random.randint(0, 800))
            pt2 = (random.randint(0, 800), random.randint(0, 800))
            cv2.line(fondo, pt1, pt2, (150, 150, 150), 3)

        # 2. Decidir cuántos enchufes habrá en este plano falso (entre 1 y 5)
        num_enchufes = random.randint(1, 5)
        
        # Archivo de texto donde guardaremos las coordenadas para YOLO
        ruta_txt = f"dataset/labels/train/plano_sintetico_{i}.txt"
        with open(ruta_txt, 'w') as f_txt:
            
            for _ in range(num_enchufes):
                # Rotar el símbolo aleatoriamente (0, 90, 180, 270)
                angulos = [cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_180, cv2.ROTATE_90_COUNTERCLOCKWISE, None]
                ang = random.choice(angulos)
                simbolo_usar = cv2.rotate(simbolo_original, ang) if ang is not None else simbolo_original
                
                # Posición aleatoria
                h_s, w_s = simbolo_usar.shape[:2]
                x = random.randint(50, 750 - w_s)
                y = random.randint(50, 750 - h_s)
                
                # Pegar el símbolo
                fondo, exito = superponer_simbolo_con_transparencia(fondo, simbolo_usar, x, y)
                
                if exito:
                    # 3. MATEMÁTICA YOLO: YOLO no usa píxeles exactos, usa porcentajes del 0 al 1.
                    # x_centro, y_centro, ancho, alto (normalizados)
                    x_centro = (x + w_s / 2.0) / 800.0
                    y_centro = (y + h_s / 2.0) / 800.0
                    w_norm = w_s / 800.0
                    h_norm = h_s / 800.0
                    
                    # Escribir la etiqueta: "Clase X_centro Y_centro Ancho Alto"
                    clase_id = CLASES["enchufe_fuerza"]
                    f_txt.write(f"{clase_id} {x_centro:.6f} {y_centro:.6f} {w_norm:.6f} {h_norm:.6f}\n")

        # Guardar la imagen generada
        ruta_img = f"dataset/images/train/plano_sintetico_{i}.jpg"
        cv2.imwrite(ruta_img, fondo)

    print(f"✅ ¡Dataset completado! Revisa la carpeta 'dataset/images/train'.")

if __name__ == "__main__":
    generar_dataset(20) # Empezaremos generando solo 20 imágenes de prueba