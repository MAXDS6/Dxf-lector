import cv2
import pymupdf as fitz
import torch
import torchvision
from torchvision.models.detection.retinanet import RetinaNetClassificationHead, RetinaNet_ResNet50_FPN_V2_Weights
import numpy as np
import logging
from torch.utils.data import Dataset, DataLoader
from torch.amp import autocast, GradScaler
import warnings
warnings.filterwarnings("ignore")

logger = logging.getLogger("ia_motor")
logger.setLevel(logging.INFO)

device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
SIZE = 640

class CADDataset(Dataset):
    def __init__(self, d): self.d = d
    def __getitem__(self, i):
        img, box, cid = self.d[i]
        t_img = torch.tensor(cv2.cvtColor(img, cv2.COLOR_BGR2RGB).astype(np.float32)/255.).permute(2,0,1)
        target = {"boxes": torch.tensor([box], dtype=torch.float32), "labels": torch.tensor([cid], dtype=torch.int64)}
        return t_img, target
    def __len__(self): return len(self.d)

def escaneo_inteligente(pdf_path: str, norm_x: float, norm_y: float, norm_w: float, norm_h: float, nombre_material: str) -> list:
    logger.info(f"Cargando PDF para IA: {pdf_path}")
    doc = fitz.open(pdf_path)
    pix = doc.load_page(0).get_pixmap(matrix=fitz.Matrix(300/72.0, 300/72.0), alpha=False)
    plano_bgr = cv2.cvtColor(np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n), cv2.COLOR_RGB2BGR)
    h_p, w_p = plano_bgr.shape[:2]

    # Convertimos los % de la web a píxeles de PyTorch
    click_x = int(norm_x * w_p)
    click_y = int(norm_y * h_p)
    
    # AHORA EL TAMAÑO ES EXACTAMENTE EL QUE DIBUJASTE EN LA WEB
    gw = int(norm_w * w_p)
    gh = int(norm_h * h_p) 
    
    gx, gy = int(click_x - gw/2), int(click_y - gh/2)
    gx, gy = max(0, min(gx, w_p - gw)), max(0, min(gy, h_p - gh))
    
    # ... EL RESTO DEL CÓDIGO (ENTRENAMIENTO E INFERENCIA) QUEDA EXACTAMENTE IGUAL ...
    logger.info(f"Entrenando '{nombre_material}' basado en coords: {gx}, {gy}")
    
    # --- PREPARACIÓN DE DATOS Y AUMENTO (TU CÓDIGO) ---
    datos_aug = []
    cid = 1
    cx, cy = gx + gw//2, gy + gh//2
    x1, y1 = max(0, cx - SIZE//2), max(0, cy - SIZE//2)
    x2, y2 = min(w_p, x1 + SIZE), min(h_p, y1 + SIZE)
    if x2-x1 < SIZE: x1 = max(0, x2-SIZE)
    if y2-y1 < SIZE: y1 = max(0, y2-SIZE)
    
    parche = plano_bgr[y1:y2, x1:x2].copy()
    bx, by = gx - x1, gy - y1
    
    datos_aug.append((parche, [bx, by, bx+gw, by+gh], cid))
    for ang in [cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_180, cv2.ROTATE_90_COUNTERCLOCKWISE]:
        p_rot = cv2.rotate(parche, ang)
        if ang == cv2.ROTATE_90_CLOCKWISE: nb = [SIZE-(by+gh), bx, SIZE-by, bx+gw]
        elif ang == cv2.ROTATE_180: nb = [SIZE-(bx+gw), SIZE-(by+gh), SIZE-bx, SIZE-by]
        else: nb = [by, SIZE-(bx+gw), by+gh, SIZE-bx]
        datos_aug.append((p_rot, nb, cid))

    # --- ENTRENAMIENTO ---
    modelo = torchvision.models.detection.retinanet_resnet50_fpn_v2(weights=RetinaNet_ResNet50_FPN_V2_Weights.DEFAULT)
    num_anchors = modelo.head.classification_head.num_anchors
    modelo.head.classification_head = RetinaNetClassificationHead(in_channels=256, num_anchors=num_anchors, num_classes=2)
    modelo.to(device)

    dl = DataLoader(CADDataset(datos_aug), batch_size=2, shuffle=True, collate_fn=lambda x: tuple(zip(*x)))
    opt = torch.optim.AdamW(modelo.parameters(), lr=1e-4)
    scaler = GradScaler('cuda' if torch.cuda.is_available() else 'cpu')

    modelo.train()
    for ep in range(30): # 30 épocas para que no se congele la web
        for imgs, targs in dl:
            imgs = [im.to(device) for im in imgs]
            targs = [{k:v.to(device) for k,v in t.items()} for t in targs]
            opt.zero_grad()
            with autocast('cuda' if torch.cuda.is_available() else 'cpu'):
                loss_dict = modelo(imgs, targs)
                loss = sum(loss_dict.values())
            scaler.scale(loss).backward(); scaler.step(opt); scaler.update()

    # --- INFERENCIA ---
    logger.info("Escaneando plano completo...")
    modelo.eval()
    cajas_raw, scores_raw = [], []
    for y in range(0, h_p, SIZE-150):
        for x in range(0, w_p, SIZE-150):
            y_f, x_f = min(y+SIZE, h_p), min(x+SIZE, w_p)
            parche_scan = plano_bgr[y:y_f, x:x_f]
            if parche_scan.shape[0]<100 or parche_scan.shape[1]<100: continue
            
            t = torch.tensor(cv2.cvtColor(parche_scan, cv2.COLOR_BGR2RGB).astype(np.float32)/255.).permute(2,0,1).unsqueeze(0).to(device)
            with torch.no_grad(): p = modelo(t)[0]
            
            for i in range(len(p['scores'])):
                if p['scores'][i] > 0.65: # Umbral de confianza
                    b = p['boxes'][i].cpu().numpy()
                    cajas_raw.append([x+int(b[0]), y+int(b[1]), int(b[2]-b[0]), int(b[3]-b[1])])
                    scores_raw.append(float(p['scores'][i]))

    idx = cv2.dnn.NMSBoxes(cajas_raw, scores_raw, 0.65, 0.2)
    
    resultados_web = []
    if len(idx) > 0:
        for i in idx.flatten():
            box = cajas_raw[i]
            # Convertimos las cajas que encontró a PORCENTAJES para mandarlas a la web
            resultados_web.append({
                "norm_x": (box[0] + box[2]/2) / w_p,
                "norm_y": (box[1] + box[3]/2) / h_p,
                "norm_w": box[2] / w_p,
                "norm_h": box[3] / h_p
            })

    logger.info(f"✅ Se encontraron {len(resultados_web)} coincidencias.")
    return resultados_web