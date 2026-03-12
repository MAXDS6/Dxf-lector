import tkinter as tk
from tkinter import filedialog, messagebox, ttk, simpledialog
import threading
import ezdxf
import os

import motorunitario
import motor_areas
import motor_vision
import exportador

class AppCubicacion:
    def __init__(self, root):
        self.root = root
        self.root.title("Motor de Cubicación IA & Visión PDF (Titiritero)")
        self.root.geometry("650x750")
        
        self.ruta_dxf = None
        self.reporte_actual = {}
        self.comboboxes_pestañas = {}

        self.crear_interfaz()

    def crear_interfaz(self):
        # 1. ARCHIVO
        frame_archivo = tk.LabelFrame(self.root, text="1. Archivo CAD (Para IA de Textos)", padx=10, pady=10)
        frame_archivo.pack(fill="x", padx=10, pady=5)
        
        self.lbl_archivo = tk.Label(frame_archivo, text="Ningún archivo seleccionado", fg="gray")
        self.lbl_archivo.pack(side="left")
        tk.Button(frame_archivo, text="Cargar DXF", command=self.cargar_archivo).pack(side="right")

        # 2. PESTAÑAS
        self.frame_pestañas = tk.LabelFrame(self.root, text="2. Categorizar Pestañas", padx=10, pady=10)
        self.frame_pestañas.pack(fill="x", padx=10, pady=5)
        tk.Label(self.frame_pestañas, text="Carga un archivo para ver las pestañas.", fg="gray").pack()

        # 3. ACCIONES Y VISIÓN ARTIFICIAL
        frame_acciones = tk.Frame(self.root, pady=10)
        frame_acciones.pack(fill="x", padx=10)
        
        self.btn_procesar = tk.Button(frame_acciones, text="⚙️ Extraer Textos (IA)", command=self.procesar_datos, state="disabled", bg="#4CAF50", fg="white", font=("Arial", 10, "bold"))
        self.btn_procesar.pack(side="left", expand=True, fill="x", padx=2)
        
        self.btn_vision = tk.Button(frame_acciones, text="👁️ Escáner Visual (AutoCAD)", command=self.lanzar_vision, state="disabled", bg="#9C27B0", fg="white", font=("Arial", 10, "bold"))
        self.btn_vision.pack(side="left", expand=True, fill="x", padx=2)
        
        self.btn_exportar = tk.Button(frame_acciones, text="📊 Exportar Excel", command=self.exportar_excel, state="disabled", bg="#2196F3", fg="white", font=("Arial", 10, "bold"))
        self.btn_exportar.pack(side="right", expand=True, fill="x", padx=2)

        # 4. CONSOLA
        frame_consola = tk.LabelFrame(self.root, text="3. Resultados", padx=10, pady=10)
        frame_consola.pack(fill="both", expand=True, padx=10, pady=5)
        
        self.txt_consola = tk.Text(frame_consola, height=15, state="disabled", bg="#f4f4f4")
        self.txt_consola.pack(fill="both", expand=True)

    def log(self, mensaje):
        self.root.after(0, self._escribir_log, mensaje)

    def _escribir_log(self, mensaje):
        self.txt_consola.config(state="normal")
        self.txt_consola.insert("end", mensaje + "\n")
        self.txt_consola.see("end")
        self.txt_consola.config(state="disabled")

    def cargar_archivo(self):
        ruta = filedialog.askopenfilename(filetypes=[("Archivos AutoCAD DXF", "*.dxf")])
        if not ruta: return
        self.ruta_dxf = ruta
        self.lbl_archivo.config(text=ruta.split("/")[-1], fg="black")
        
        try:
            doc = ezdxf.readfile(ruta)
            nombres = doc.layouts.names()
            self.construir_selector_pestañas([p for p in nombres if p != "Model"])
            self.btn_procesar.config(state="normal")
            self.btn_vision.config(state="normal")
            self.log("✅ Archivo cargado.")
        except Exception as e:
            messagebox.showerror("Error", str(e))

    def construir_selector_pestañas(self, nombres_pestañas):
        for widget in self.frame_pestañas.winfo_children(): widget.destroy()
        self.comboboxes_pestañas = {}
        for p in nombres_pestañas:
            fila = tk.Frame(self.frame_pestañas)
            fila.pack(fill="x", pady=2)
            tk.Label(fila, text=p, width=25, anchor="w").pack(side="left")
            combo = ttk.Combobox(fila, values=["Ignorar", "Unidades (IA)", "Áreas (Stand By)"], state="readonly")
            combo.set("Ignorar")
            combo.pack(side="right", fill="x", expand=True)
            self.comboboxes_pestañas[p] = combo

    # ========================================================
    # FLUJO 1: EXTRACCIÓN TRADICIONAL
    # ========================================================
    def procesar_datos(self):
        self.btn_procesar.config(state="disabled")
        self.txt_consola.config(state="normal")
        self.txt_consola.delete(1.0, "end")
        self.txt_consola.config(state="disabled")
        self.log("🚀 Iniciando extracción semántica por IA...")
        threading.Thread(target=self._tarea_pesada, daemon=True).start()

    def _tarea_pesada(self):
        lista_extracciones = []
        for pestaña, combo in self.comboboxes_pestañas.items():
            if combo.get() == "Unidades (IA)":
                palabra = pestaña.split("_")[-1] if "_" in pestaña else pestaña
                lista_extracciones.append({"pestaña_leyenda": pestaña, "tipo_calculo": "unidad", "palabra_clave_titulo": palabra})

        if not lista_extracciones:
            self.root.after(0, lambda: messagebox.showwarning("Atención", "Clasifica al menos una pestaña."))
            self.root.after(0, lambda: self.btn_procesar.config(state="normal"))
            return

        try:
            self.reporte_actual = motorunitario.procesar_todas_las_pestañas(self.ruta_dxf, {"extracciones": lista_extracciones})
            for pestaña, datos in self.reporte_actual.items():
                if datos: self.log(f"📌 {pestaña}: {sum(d['valor'] for d in datos.values())} ítems.")
            self.log("\n✅ Listo para exportar.")
            self.root.after(0, lambda: self.btn_exportar.config(state="normal"))
        except Exception as e: self.log(f"❌ Error: {e}")
        finally: self.root.after(0, lambda: self.btn_procesar.config(state="normal"))

   # ========================================================
    # FLUJO 2: VISIÓN IA TOTAL (CERO CLICKS)
    # ========================================================
    def lanzar_vision(self):
        pestañas_activas = [p for p, c in self.comboboxes_pestañas.items() if c.get() == "Unidades (IA)"]
        if not pestañas_activas:
            messagebox.showwarning("Atención", "Selecciona al menos una pestaña como 'Unidades (IA)'.")
            return
            
        pestaña_objetivo = pestañas_activas[0]

        self.btn_vision.config(state="disabled")
        self.log(f"🤖 Invocando a AutoCAD fantasma para exportar '{pestaña_objetivo}'...")
        
        threading.Thread(target=self._fase_exportacion_auto_ia, args=(pestaña_objetivo,), daemon=True).start()

    def _fase_exportacion_auto_ia(self, pestaña):
        import motor_autocad
        ruta_pdf_temp = "temp_auto.pdf"
        
        exito, msj = motor_autocad.generar_pdf_nativo(self.ruta_dxf, pestaña, ruta_pdf_temp)
        
        if not exito:
            self.log(f"❌ {msj}")
            self.root.after(0, lambda: self.btn_vision.config(state="normal"))
            return
            
        self.log("✅ PDF exportado. Enviando a Gemini 2.5 Pro para análisis global...")
        
        # Le enviamos el PDF completo a la IA
        resultados = motor_vision.analizar_pdf_completo_con_ia(ruta_pdf_temp)
        
        # Borramos el PDF temporal
        if os.path.exists(ruta_pdf_temp):
            try: os.remove(ruta_pdf_temp)
            except: pass
            
        self.root.after(0, self._procesar_resultados_ia_vision, resultados, pestaña)

    def _procesar_resultados_ia_vision(self, resultados, pestaña):
        if isinstance(resultados, dict) and "error" in resultados:
            self.log(f"❌ {resultados['error']}")
            self.btn_vision.config(state="normal")
            return
            
        if not resultados:
            self.log("⚠️ La IA no logró encontrar elementos cuantificables.")
            self.btn_vision.config(state="normal")
            return
            
        if pestaña not in self.reporte_actual:
            self.reporte_actual[pestaña] = {}
            
        # Agregamos todo lo que la IA encontró al reporte de Excel
        total_items = 0
        for item in resultados:
            desc = item.get("descripcion", "DESCONOCIDO").upper()
            cant = int(item.get("cantidad", 0))
            if cant > 0:
                self.reporte_actual[pestaña][f"[IA VISUAL] {desc}"] = {"valor": cant, "unidad": "u"}
                self.log(f"✅ IA encontró: {cant} unidades de {desc}.")
                total_items += cant
                
        if total_items > 0:
            self.btn_exportar.config(state="normal")
            
        self.btn_vision.config(state="normal")

    # ========================================================
    # EXPORTACIÓN
    # ========================================================
    def exportar_excel(self):
        ruta_salida = filedialog.asksaveasfilename(defaultextension=".xlsx", initialfile="Presupuesto_Automatico.xlsx", filetypes=[("Archivo Excel", "*.xlsx")])
        if ruta_salida: exportador.generar_excel_presupuesto(self.reporte_actual, ruta_salida)

if __name__ == "__main__":
    root = tk.Tk()
    app = AppCubicacion(root)
    root.mainloop()