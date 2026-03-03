import sys
import codecs
import json
sys.stdout = codecs.getwriter("utf-8")(sys.stdout.detach())

from processing.dxf_processor import process_dxf

try:
    data = process_dxf('uploads/ACAD-LDS_PAK - (LC) Copia Clean.dxf')
    with open('final_build.json', 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
except Exception as e:
    print(f"Error: {e}")
