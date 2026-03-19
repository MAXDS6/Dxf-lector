import os
import yaml
from ultralytics import YOLO

# ESTO ES OBLIGATORIO EN WINDOWS PARA ENTRENAR SIN QUE SE CONGELE
if __name__ == '__main__':
    
    print("🗺️ 1. Configurando el mapa de datos local...")
    
    # Le decimos a YOLO que la carpeta 'dataset' está exactamente donde estamos parados
    ruta_actual = os.getcwd()
    ruta_dataset = os.path.join(ruta_actual, 'dataset')
    
    config = {
        'path': ruta_dataset,
        'train': 'images/train',
        'val': 'images/train',
        'nc': 1,
        'names': ['enchufe']
    }
    
    with open('data.yaml', 'w') as f:
        yaml.dump(config, f, default_flow_style=False)

    print("🔥 2. INICIANDO ENTRENAMIENTO LOCAL (YOLOv8 SMALL - 1024px)...")
    
    # Cargamos el modelo Small (Ideal para laptop, rápido y preciso)
    model = YOLO('yolov8s.pt')

    # Configuración de Grado Industrial Local
    results = model.train(
        data='data.yaml',
        epochs=35,           # Tus 35 épocas
        imgsz=1024,          # Alta resolución
        batch=2,             # Si tu laptop se queda sin memoria, bájalo a 2
        
        workers=0,           # 🛡️ ESCUDO WINDOWS: Evita que la terminal colapse
        
        # Optimizador estricto
        optimizer='AdamW',   
        lr0=0.001,           
        
        # Augmentation CAD-Safe
        degrees=180.0,       
        scale=0.3,           
        fliplr=0.5,
        flipud=0.5,
        
        # Prohibimos la destrucción de líneas
        mosaic=0.0,
        mixup=0.0,
        erasing=0.0,
        
        patience=25
    )

    print("🏆 ¡Entrenamiento Local completado!")
    print("📁 Tu nuevo cerebro está en: runs/detect/train/weights/best.pt")