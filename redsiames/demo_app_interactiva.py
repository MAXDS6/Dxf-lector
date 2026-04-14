import cv2
import fitz
import torch
import torchvision
from torchvision.models.detection.retinanet import RetinaNetClassificationHead, RetinaNet_ResNet50_FPN_V2_Weights
import numpy as np
import tkinter as tk
from tkinter import simpledialog, messagebox
import time
from torch.utils.data import Dataset, DataLoader
from torch.amp import autocast, GradScaler
from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
import warnings
warnings.filterwarnings("ignore")

root = tk.Tk()
root.withdraw()
root.attributes('-topmost', True)

device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
SIZE = 640

def seleccionar_con_zoom(imagen_bgr, titulo):
    h_img, w_img = imagen_bgr.shape[:2]
    escala_monitor = 800.0 / h_img
    img_show = cv2.resize(imagen_bgr, (0,0), fx=escala_monitor, fy=escala_monitor)
    
    cv2.putText(img_show, "1. Dibuja un cuadro grande de la zona (ENTER para acercar)", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
    roi_coarse = cv2.selectROI(f"Fase 1: Acercamiento - {titulo}", img_show, showCrosshair=False)
    cv2.destroyWindow(f"Fase 1: Acercamiento - {titulo}")
    
    if roi_coarse[2] == 0 or roi_coarse[3] == 0: return None
        
    cx, cy = int(roi_coarse[0] / escala_monitor), int(roi_coarse[1] / escala_monitor)
    cw, ch = int(roi_coarse[2] / escala_monitor), int(roi_coarse[3] / escala_monitor)
    zona_zoom = imagen_bgr[cy:cy+ch, cx:cx+cw]
    
    escala_zoom = 800.0 / max(cw, ch)
    zona_zoom_show = cv2.resize(zona_zoom, (0,0), fx=escala_zoom, fy=escala_zoom)
    
    cv2.putText(zona_zoom_show, "2. Dibuja el cuadro EXACTO (ENTER confirmar)", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 2)
    roi_fine = cv2.selectROI(f"Fase 2: Seleccion Exacta - {titulo}", zona_zoom_show, showCrosshair=True)
    cv2.destroyWindow(f"Fase 2: Seleccion Exacta - {titulo}")
    
    if roi_fine[2] == 0 or roi_fine[3] == 0: return None
        
    fx, fy = int(roi_fine[0] / escala_zoom), int(roi_fine[1] / escala_zoom)
    fw, fh = int(roi_fine[2] / escala_zoom), int(roi_fine[3] / escala_zoom)
    
    return (cx + fx, cy + fy, fw, fh)

# ==========================================
# 1. RENDERIZAR PLANO
# ==========================================
print("Renderizando plano PDF...")
doc = fitz.open("test-07_ILUMINACIÓN.pdf")
pix = doc.load_page(0).get_pixmap(matrix=fitz.Matrix(300/72.0, 300/72.0), alpha=False)
plano_bgr = cv2.cvtColor(np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n), cv2.COLOR_RGB2BGR)
h_p, w_p = plano_bgr.shape[:2]

# ==========================================
# 2. RECOLECCIÓN DE DATOS REALES (In-App)
# ==========================================
messagebox.showinfo("Recolección de Muestras", "Para que la IA no se confunda, necesita ver ejemplos reales del símbolo que deseas buscar.\n\nUsa la lupa para encuadrar entre 5 y 10 ejemplos diferentes directamente en el plano.\n\nPresiona CANCELAR o ESC en la ventana de recorte cuando termines de recolectar.")
ejemplos_reales = []

while True:
    roi = seleccionar_con_zoom(plano_bgr, f"Recopilando Ejemplo {len(ejemplos_reales)+1} (ESC para terminar)")
    if not roi: break
    ejemplos_reales.append(roi)
    
if len(ejemplos_reales) < 2:
    print("Necesitas al menos 2 ejemplos para entrenar la red.")
    exit()

# AHORA pedimos el nombre, una vez recolectados los ejemplos
nombre_simbolo = simpledialog.askstring("Configuración", "Ingresa el nombre del símbolo que acabas de seleccionar\n(Ej: Enchufe, Letra A):")
if not nombre_simbolo: exit()

# ==========================================
# 3. PREPARACIÓN DE DATASET DINÁMICO
# ==========================================
print(f"Preparando {len(ejemplos_reales)} capturas para entrenamiento de '{nombre_simbolo}'...")
datos_entrenamiento = []

for (gx, gy, gw, gh) in ejemplos_reales:
    cx, cy = gx + gw//2, gy + gh//2
    x1_recorte, y1_recorte = max(0, cx - SIZE//2), max(0, cy - SIZE//2)
    x2_recorte, y2_recorte = min(w_p, x1_recorte + SIZE), min(h_p, y1_recorte + SIZE)
    
    if x2_recorte - x1_recorte < SIZE: x1_recorte = max(0, x2_recorte - SIZE)
    if y2_recorte - y1_recorte < SIZE: y1_recorte = max(0, y2_recorte - SIZE)
    
    parche = plano_bgr[y1_recorte:y2_recorte, x1_recorte:x2_recorte].copy()
    
    bx1, by1 = gx - x1_recorte, gy - y1_recorte
    bx2, by2 = bx1 + gw, by1 + gh
    
    datos_entrenamiento.append((parche.copy(), [bx1, by1, bx2, by2]))
    
    for angulo in [cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_180, cv2.ROTATE_90_COUNTERCLOCKWISE]:
        parche_rot = cv2.rotate(parche, angulo)
        if angulo == cv2.ROTATE_90_CLOCKWISE:
            nbx1, nby1 = SIZE - by2, bx1
            nbx2, nby2 = SIZE - by1, bx2
        elif angulo == cv2.ROTATE_180:
            nbx1, nby1 = SIZE - bx2, SIZE - by2
            nbx2, nby2 = SIZE - bx1, SIZE - by1
        else: 
            nbx1, nby1 = by1, SIZE - bx2
            nbx2, nby2 = by2, SIZE - bx1
            
        datos_entrenamiento.append((parche_rot.copy(), [nbx1, nby1, nbx2, nby2]))

class AppDataset(Dataset):
    def __init__(self, data): self.data = data
    def __getitem__(self, idx):
        img_np, box = self.data[idx]
        img_tensor = torch.tensor(cv2.cvtColor(img_np, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0).permute(2, 0, 1)
        target = {"boxes": torch.tensor([box], dtype=torch.float32), "labels": torch.ones((1,), dtype=torch.int64)}
        return img_tensor, target
    def __len__(self): return len(self.data)

# ==========================================
# 4. ENTRENAMIENTO EXPRÉS
# ==========================================
print(f"Iniciando entrenamiento con {len(datos_entrenamiento)} variaciones reales...")
modelo = torchvision.models.detection.retinanet_resnet50_fpn_v2(weights=RetinaNet_ResNet50_FPN_V2_Weights.DEFAULT)
num_anchors = modelo.head.classification_head.num_anchors
modelo.head.classification_head = RetinaNetClassificationHead(in_channels=256, num_anchors=num_anchors, num_classes=2)
modelo.to(device)

dataloader = DataLoader(AppDataset(datos_entrenamiento), batch_size=2, shuffle=True, collate_fn=lambda x: tuple(zip(*x)))
optimizador = torch.optim.AdamW(modelo.parameters(), lr=1e-4)
scaler = GradScaler('cuda')

modelo.train()
epocas = 60 
for epoca in range(epocas):
    for images, targets in dataloader:
        images = list(img.to(device) for img in images)
        targets = [{k: v.to(device) for k, v in t.items()} for t in targets]
        optimizador.zero_grad()
        with autocast('cuda'):
            loss_dict = modelo(images, targets)
            losses = sum(loss for loss in loss_dict.values())
        scaler.scale(losses).backward()
        scaler.step(optimizador)
        scaler.update()
    print(f"Entrenando red neuronal... {int((epoca+1)/epocas*100)}%", end='\r')

modelo.eval()
print("\n✅ Entrenamiento completado. Escaneando plano...")

# ==========================================
# 5. INFERENCIA SAHI EN EL PLANO
# ==========================================
cajas_propuestas, scores_propuestos = [], []
PASO = SIZE - 150

for y in range(0, h_p, PASO):
    for x in range(0, w_p, PASO):
        y_fin, x_fin = min(y + SIZE, h_p), min(x + SIZE, w_p)
        parche = plano_bgr[y:y_fin, x:x_fin]
        if parche.shape[0] < 50 or parche.shape[1] < 50: continue
        
        tensor = torch.tensor(cv2.cvtColor(parche, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0).permute(2, 0, 1).unsqueeze(0).to(device)
        with torch.no_grad(): pred = modelo(tensor)[0]
            
        bxs, scrs = pred['boxes'].cpu().numpy(), pred['scores'].cpu().numpy()
        for i in range(len(scrs)):
            if scrs[i] >= 0.70:
                bx1, by1, bx2, by2 = bxs[i]
                cajas_propuestas.append([x + int(bx1), y + int(by1), int(bx2 - bx1), int(by2 - by1)])
                scores_propuestos.append(float(scrs[i]))

indices = cv2.dnn.NMSBoxes(cajas_propuestas, scores_propuestos, score_threshold=0.70, nms_threshold=0.15)
detecciones_ia = [cajas_propuestas[i] for i in indices.flatten()] if len(indices) > 0 else []

# ==========================================
# 6. FASE HITL 1: VALIDACIÓN MANUAL
# ==========================================
cajas_validadas = []
if detecciones_ia:
    messagebox.showinfo("Validación", f"La IA encontró {len(detecciones_ia)} posibles '{nombre_simbolo}'.\n\nPresiona 'Y' para confirmar o 'N' para eliminar.")
    for idx, (gx, gy, gw, gh) in enumerate(detecciones_ia):
        pad = 60
        y1, y2 = max(0, gy - pad), min(h_p, gy + gh + pad)
        x1, x2 = max(0, gx - pad), min(w_p, gx + gw + pad)
        
        recorte = plano_bgr[y1:y2, x1:x2].copy()
        cv2.rectangle(recorte, (gx - x1, gy - y1), (gx + gw - x1, gy + gh - y1), (255, 0, 0), 2)
        recorte_display = cv2.resize(recorte, (0,0), fx=2.5, fy=2.5)
        
        cv2.putText(recorte_display, f"Es un '{nombre_simbolo}'? (Y/N)", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
        cv2.imshow("Validacion Humana", recorte_display)
        
        while True:
            key = cv2.waitKey(0)
            if key in [ord('y'), ord('Y')]:
                cajas_validadas.append((gx, gy, gw, gh))
                break
            elif key in [ord('n'), ord('N')]:
                break
    cv2.destroyAllWindows()

# ==========================================
# 7. FASE HITL 2: ADICIÓN CON LUPA + MARCADORES
# ==========================================
while True:
    agregar = messagebox.askyesno("Adición Manual", f"Llevamos {len(cajas_validadas)} validados.\n\n¿Quedan más '{nombre_simbolo}' en el plano que la IA no haya visto?")
    if not agregar: break
    
    # Clonar el plano y dibujar las cajas ya validadas para que el usuario las vea como referencia
    plano_referencia = plano_bgr.copy()
    for (gx, gy, gw, gh) in cajas_validadas:
        cv2.rectangle(plano_referencia, (gx, gy), (gx+gw, gy+gh), (0, 255, 0), 3)
        cv2.putText(plano_referencia, "OK", (gx, gy-5), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 0), 2)
        
    roi_add = seleccionar_con_zoom(plano_referencia, f"Agregar {nombre_simbolo} faltante")
    if roi_add: cajas_validadas.append(roi_add)

# ==========================================
# 8. RENDERIZADO FINAL
# ==========================================
for (gx, gy, gw, gh) in cajas_validadas:
    cv2.rectangle(plano_bgr, (gx, gy), (gx+gw, gy+gh), (0, 255, 0), 4)
    cv2.putText(plano_bgr, nombre_simbolo, (gx, gy-10), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 150, 0), 2)

cv2.imwrite(f"Demo_Resultados_{nombre_simbolo}.jpg", cv2.resize(plano_bgr, (0,0), fx=0.5, fy=0.5))

# ==========================================
# 9. EXPORTAR EXCEL CON CONTEO
# ==========================================
excel_nombre = f"Conteo_{nombre_simbolo}.xlsx"
wb = Workbook()
ws = wb.active
ws.title = "Conteo"

# Estilos
header_font = Font(name='Calibri', bold=True, size=12, color='FFFFFF')
header_fill = PatternFill(start_color='4472C4', end_color='4472C4', fill_type='solid')
title_font = Font(name='Calibri', bold=True, size=14)
thin_border = Border(
    left=Side(style='thin'), right=Side(style='thin'),
    top=Side(style='thin'), bottom=Side(style='thin')
)

# Titulo y resumen
ws.merge_cells('A1:F1')
ws['A1'] = f"Conteo de símbolo: {nombre_simbolo}"
ws['A1'].font = title_font
ws['A1'].alignment = Alignment(horizontal='center')

ws['A3'] = 'Símbolo'
ws['B3'] = nombre_simbolo
ws['A3'].font = Font(bold=True)

ws['A4'] = 'Total encontrados'
ws['B4'] = len(cajas_validadas)
ws['A4'].font = Font(bold=True)
ws['B4'].font = Font(bold=True, size=12, color='008000')

# Encabezados de tabla
encabezados = ['#', 'X', 'Y', 'Ancho', 'Alto', 'Centro X', 'Centro Y']
for col_idx, enc in enumerate(encabezados, 1):
    celda = ws.cell(row=6, column=col_idx, value=enc)
    celda.font = header_font
    celda.fill = header_fill
    celda.alignment = Alignment(horizontal='center')
    celda.border = thin_border

# Datos de cada detección
for i, (gx, gy, gw, gh) in enumerate(cajas_validadas, 1):
    fila = 6 + i
    datos_fila = [i, gx, gy, gw, gh, gx + gw // 2, gy + gh // 2]
    for col_idx, valor in enumerate(datos_fila, 1):
        celda = ws.cell(row=fila, column=col_idx, value=valor)
        celda.alignment = Alignment(horizontal='center')
        celda.border = thin_border

# Ajustar anchos de columna
for col_idx in range(1, len(encabezados) + 1):
    ws.column_dimensions[chr(64 + col_idx)].width = 14

wb.save(excel_nombre)
print(f"📊 Excel guardado: {excel_nombre}")

messagebox.showinfo("Finalizado", f"Total de '{nombre_simbolo}' contabilizados: {len(cajas_validadas)}\n\nArchivos generados:\n• Plano: 'Demo_Resultados_{nombre_simbolo}.jpg'\n• Excel: '{excel_nombre}'")