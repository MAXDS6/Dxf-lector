import cv2
import pymupdf as fitz  # <--- Cambio aquí
import torch
import torchvision
from torchvision.models.detection.retinanet import RetinaNetClassificationHead, RetinaNet_ResNet50_FPN_V2_Weights
import numpy as np
import tkinter as tk
from tkinter import simpledialog, messagebox
import pandas as pd
import os
import random
import time
from torch.utils.data import Dataset, DataLoader
from torch.amp import autocast, GradScaler
import warnings
warnings.filterwarnings("ignore")

# Inicialización de Interfaz
root = tk.Tk()
root.withdraw()
root.attributes('-topmost', True)

device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
SIZE = 640

# ==========================================
# FUNCIÓN DE LUPA (DOS FASES)
# ==========================================
def seleccionar_con_zoom(imagen_bgr, titulo, instruccion):
    h_img, w_img = imagen_bgr.shape[:2]
    escala_monitor = 850.0 / h_img
    img_show = cv2.resize(imagen_bgr, (0,0), fx=escala_monitor, fy=escala_monitor)
    
    cv2.putText(img_show, f"FASE 1: {instruccion}", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
    roi_coarse = cv2.selectROI(f"{titulo} - Encuadre General", img_show, showCrosshair=False)
    cv2.destroyWindow(f"{titulo} - Encuadre General")
    
    if roi_coarse[2] == 0 or roi_coarse[3] == 0: return None
        
    cx, cy = int(roi_coarse[0] / escala_monitor), int(roi_coarse[1] / escala_monitor)
    cw, ch = int(roi_coarse[2] / escala_monitor), int(roi_coarse[3] / escala_monitor)
    zona_zoom = imagen_bgr[cy:cy+ch, cx:cx+cw]
    
    escala_zoom = 800.0 / max(cw, ch)
    zona_zoom_show = cv2.resize(zona_zoom, (0,0), fx=escala_zoom, fy=escala_zoom)
    
    cv2.putText(zona_zoom_show, "FASE 2: Ajuste milimetrico y presione ENTER", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
    roi_fine = cv2.selectROI(f"{titulo} - Precision", zona_zoom_show, showCrosshair=True)
    cv2.destroyWindow(f"{titulo} - Precision")
    
    if roi_fine[2] == 0 or roi_fine[3] == 0: return None
        
    fx, fy = int(roi_fine[0] / escala_zoom), int(roi_fine[1] / escala_zoom)
    fw, fh = int(roi_fine[2] / escala_zoom), int(roi_fine[3] / escala_zoom)
    
    return (cx + fx, cy + fy, fw, fh)

# ==========================================
# 1. CARGA DEL PLANO
# ==========================================
print("Cargando plano...")
doc = fitz.open("test-08_ENCHUFES.pdf")
pix = doc.load_page(0).get_pixmap(matrix=fitz.Matrix(300/72.0, 300/72.0), alpha=False)
plano_bgr = cv2.cvtColor(np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n), cv2.COLOR_RGB2BGR)
h_p, w_p = plano_bgr.shape[:2]

# ==========================================
# 2. BUCLE DE RECOLECCIÓN INTERACTIVO
# ==========================================
diccionario_clases = {} # ID: Nombre
ejemplos_para_entrenar = [] # (roi_coords, class_id)

while True:
    id_actual = len(diccionario_clases) + 1
    
    # 1. Seleccionar elemento base
    roi_base = seleccionar_con_zoom(plano_bgr, f"Simbolo #{id_actual}", "Seleccione el elemento que quiere buscar")
    if not roi_base: break
    
    # 2. Pedir nombre
    nombre = simpledialog.askstring("Nombre del Simbolo", f"¿Como se llama el simbolo #{id_actual}?")
    if not nombre: nombre = f"Simbolo_{id_actual}"
    diccionario_clases[id_actual] = nombre
    
    # 3. Pedir al menos 2 ejemplos reales
    muestras_obtenidas = 0
    messagebox.showinfo("Entrenamiento", f"Ahora seleccione al menos 2 ejemplos reales de '{nombre}' en el plano para entrenar a la IA.")
    
    while muestras_obtenidas < 2:
        roi_ejemplo = seleccionar_con_zoom(plano_bgr, f"Ejemplo {muestras_obtenidas+1} de {nombre}", "Encuentre un ejemplo real en el plano")
        if roi_ejemplo:
            ejemplos_para_entrenar.append((roi_ejemplo, id_actual))
            muestras_obtenidas += 1
        else:
            messagebox.showwarning("Faltan Datos", f"Debe proporcionar al menos 2 ejemplos de '{nombre}'.")
            
    # 4. Preguntar si quiere otro
    if not messagebox.askyesno("Continuar", "¿Desea configurar OTRO simbolo diferente para buscar en este mismo escaneo?"):
        break

# ==========================================
# 3. ENTRENAMIENTO MULTICLASE
# ==========================================
print(f"Preparando red para {len(diccionario_clases)} clases...")
datos_aug = []
for (gx, gy, gw, gh), cid in ejemplos_para_entrenar:
    cx, cy = gx + gw//2, gy + gh//2
    x1, y1 = max(0, cx - SIZE//2), max(0, cy - SIZE//2)
    x2, y2 = min(w_p, x1 + SIZE), min(h_p, y1 + SIZE)
    if x2-x1 < SIZE: x1 = max(0, x2-SIZE)
    if y2-y1 < SIZE: y1 = max(0, y2-SIZE)
    
    parche = plano_bgr[y1:y2, x1:x2].copy()
    bx, by = gx - x1, gy - y1
    
    # Agregar original y rotaciones
    datos_aug.append((parche, [bx, by, bx+gw, by+gh], cid))
    for ang in [cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_180, cv2.ROTATE_90_COUNTERCLOCKWISE]:
        p_rot = cv2.rotate(parche, ang)
        # Simplificación de coordenadas para rotación en cuadrado de 640
        if ang == cv2.ROTATE_90_CLOCKWISE: nb = [SIZE-(by+gh), bx, SIZE-by, bx+gw]
        elif ang == cv2.ROTATE_180: nb = [SIZE-(bx+gw), SIZE-(by+gh), SIZE-bx, SIZE-by]
        else: nb = [by, SIZE-(bx+gw), by+gh, SIZE-bx]
        datos_aug.append((p_rot, nb, cid))

class CADDataset(Dataset):
    def __init__(self, d): self.d = d
    def __getitem__(self, i):
        img, box, cid = self.d[i]
        t_img = torch.tensor(cv2.cvtColor(img, cv2.COLOR_BGR2RGB).astype(np.float32)/255.).permute(2,0,1)
        target = {"boxes": torch.tensor([box], dtype=torch.float32), "labels": torch.tensor([cid], dtype=torch.int64)}
        return t_img, target
    def __len__(self): return len(self.d)

modelo = torchvision.models.detection.retinanet_resnet50_fpn_v2(weights=RetinaNet_ResNet50_FPN_V2_Weights.DEFAULT)
num_anchors = modelo.head.classification_head.num_anchors
modelo.head.classification_head = RetinaNetClassificationHead(in_channels=256, num_anchors=num_anchors, num_classes=len(diccionario_clases)+1)
modelo.to(device)

dl = DataLoader(CADDataset(datos_aug), batch_size=2, shuffle=True, collate_fn=lambda x: tuple(zip(*x)))
opt = torch.optim.AdamW(modelo.parameters(), lr=1e-4)
scaler = GradScaler('cuda')

modelo.train()
for ep in range(50):
    for imgs, targs in dl:
        imgs = [im.to(device) for im in imgs]; targs = [{k:v.to(device) for k,v in t.items()} for t in targs]
        opt.zero_grad()
        with autocast('cuda'):
            loss = sum(modelo(imgs, targs).values())
        scaler.scale(loss).backward(); scaler.step(opt); scaler.update()
    print(f"Entrenando... {int((ep+1)/50*100)}%", end='\r')

# ==========================================
# 4. INFERENCIA Y VALIDACIÓN
# ==========================================
modelo.eval()
print("\nEscaneando plano...")
cajas_raw, scores_raw, labels_raw = [], [], []
for y in range(0, h_p, SIZE-150):
    for x in range(0, w_p, SIZE-150):
        y_f, x_f = min(y+SIZE, h_p), min(x+SIZE, w_p)
        parche = plano_bgr[y:y_f, x:x_f]
        if parche.shape[0]<100: continue
        t = torch.tensor(cv2.cvtColor(parche, cv2.COLOR_BGR2RGB).astype(np.float32)/255.).permute(2,0,1).unsqueeze(0).to(device)
        with torch.no_grad(): p = modelo(t)[0]
        for i in range(len(p['scores'])):
            if p['scores'][i] > 0.65:
                b = p['boxes'][i].cpu().numpy()
                cajas_raw.append([x+int(b[0]), y+int(b[1]), int(b[2]-b[0]), int(b[3]-b[1])])
                scores_raw.append(float(p['scores'][i]))
                labels_raw.append(int(p['labels'][i]))

idx = cv2.dnn.NMSBoxes(cajas_raw, scores_raw, 0.65, 0.2)
validados = []

if len(idx) > 0:
    for i in idx.flatten():
        box, cid = cajas_raw[i], labels_raw[i]
        nom = diccionario_clases[cid]
        # Validacion Visual
        pad = 60
        r = plano_bgr[max(0,box[1]-pad):min(h_p,box[1]+box[3]+pad), max(0,box[0]-pad):min(w_p,box[0]+box[2]+pad)].copy()
        cv2.rectangle(r, (box[0]-max(0,box[0]-pad), box[1]-max(0,box[1]-pad)), (box[0]+box[2]-max(0,box[0]-pad), box[1]+box[3]-max(0,box[1]-pad)), (255,0,0), 2)
        r_disp = cv2.resize(r, (0,0), fx=2.5, fy=2.5)
        cv2.putText(r_disp, f"Es un '{nom}'? (Y/N)", (10,30), 1, 1.5, (0,0,255), 2)
        cv2.imshow("HITL", r_disp)
        if cv2.waitKey(0) in [ord('y'), ord('Y')]: validados.append((box, nom))
    cv2.destroyAllWindows()

# ==========================================
# 5. ADICIÓN MANUAL CON MARCADORES
# ==========================================
for cid, nom in diccionario_clases.items():
    while messagebox.askyesno("Revision", f"¿Faltan mas '{nom}' por marcar?"):
        ref = plano_bgr.copy()
        for b, n in validados:
            cv2.rectangle(ref, (b[0], b[1]), (b[0]+b[2], b[1]+b[3]), (0,255,0), 3)
            cv2.putText(ref, "OK", (b[0], b[1]-5), 1, 1.5, (0,255,0), 2)
        nuevo = seleccionar_con_zoom(ref, f"Agregar {nom}", "Marque el elemento faltante")
        if nuevo: validados.append((list(nuevo), nom))

# ==========================================
# 6. EXPORTACIÓN EXCEL Y CIERRE
# ==========================================
res = []
for b, n in validados:
    cv2.rectangle(plano_bgr, (b[0], b[1]), (b[0]+b[2], b[1]+b[3]), (0,255,0), 4)
    cv2.putText(plano_bgr, n, (b[0], b[1]-10), 1, 1.5, (0,255,0), 2)
    res.append({"Simbolo": n, "X": b[0], "Y": b[1], "W": b[2], "H": b[3]})

pd.DataFrame(res).to_excel("Reporte_Final.xlsx", index=False)
cv2.imwrite("Resultado_Final.jpg", cv2.resize(plano_bgr, (0,0), fx=0.5, fy=0.5))
messagebox.showinfo("Fin", f"Proceso terminado.\nExcel y JPG guardados.\nTotal: {len(res)} elementos.")