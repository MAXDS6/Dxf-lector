import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import ezdxf
import threading # <--- ¡AQUÍ ESTÁ LA LIBRERÍA MÁGICA QUE FALTABA!

# Importamos nuestros motores independientes
import motorunitario
import motor_areas
import exportador

class AppCubicacion:
    def __init__(self, root):
        self.root = root
        self.root.title("Motor de Cubicación IA - MVP")
        self.root.geometry("600x700")
        
        # Variables de estado
        self.ruta_dxf = None
        self.reporte_actual = {}
        self.comboboxes_pestañas = {} # Guarda la selección del usuario para cada pestaña

        self.crear_interfaz()

    def crear_interfaz(self):
        # --- SECCIÓN 1: CARGA DE ARCHIVO ---
        frame_archivo = tk.LabelFrame(self.root, text="1. Archivo CAD", padx=10, pady=10)
        frame_archivo.pack(fill="x", padx=10, pady=5)
        
        self.lbl_archivo = tk.Label(frame_archivo, text="Ningún archivo seleccionado", fg="gray")
        self.lbl_archivo.pack(side="left")
        
        btn_cargar = tk.Button(frame_archivo, text="Cargar DXF", command=self.cargar_archivo)
        btn_cargar.pack(side="right")

        # --- SECCIÓN 2: CATEGORIZACIÓN DE PESTAÑAS ---
        self.frame_pestañas = tk.LabelFrame(self.root, text="2. Categorizar Pestañas", padx=10, pady=10)
        self.frame_pestañas.pack(fill="x", padx=10, pady=5)
        
        tk.Label(self.frame_pestañas, text="Carga un archivo para ver las pestañas.", fg="gray").pack()

        # --- SECCIÓN 3: ACCIONES ---
        frame_acciones = tk.Frame(self.root, pady=10)
        frame_acciones.pack(fill="x", padx=10)
        
        self.btn_procesar = tk.Button(frame_acciones, text="⚙️ Iniciar Extracción", command=self.procesar_datos, state="disabled", bg="#4CAF50", fg="white", font=("Arial", 10, "bold"))
        self.btn_procesar.pack(side="left", expand=True, fill="x", padx=5)
        
        self.btn_exportar = tk.Button(frame_acciones, text="📊 Exportar Excel", command=self.exportar_excel, state="disabled", bg="#2196F3", fg="white", font=("Arial", 10, "bold"))
        self.btn_exportar.pack(side="right", expand=True, fill="x", padx=5)

        # --- SECCIÓN 4: CONSOLA DE RESULTADOS ---
        frame_consola = tk.LabelFrame(self.root, text="3. Resultados", padx=10, pady=10)
        frame_consola.pack(fill="both", expand=True, padx=10, pady=5)
        
        self.txt_consola = tk.Text(frame_consola, height=15, state="disabled", bg="#f4f4f4")
        self.txt_consola.pack(fill="both", expand=True)

    def log(self, mensaje):
        """Escribe un mensaje en la consola de la UI."""
        self.txt_consola.config(state="normal")
        self.txt_consola.insert("end", mensaje + "\n")
        self.txt_consola.see("end")
        self.txt_consola.config(state="disabled")
        self.root.update()

    def cargar_archivo(self):
        ruta = filedialog.askopenfilename(filetypes=[("Archivos AutoCAD DXF", "*.dxf")])
        if not ruta: return
        
        self.ruta_dxf = ruta
        nombre_archivo = ruta.split("/")[-1]
        self.lbl_archivo.config(text=nombre_archivo, fg="black")
        
        # Leer las pestañas rápido (solo los nombres)
        try:
            doc = ezdxf.readfile(ruta)
            nombres_pestañas = doc.layouts.names()
            self.construir_selector_pestañas(nombres_pestañas)
            self.btn_procesar.config(state="normal")
            self.log(f"✅ Archivo cargado: {nombre_archivo}. Selecciona qué hacer con cada pestaña.")
        except Exception as e:
            messagebox.showerror("Error", f"No se pudo leer el archivo CAD: {e}")

    def construir_selector_pestañas(self, nombres_pestañas):
        # Limpiar el frame anterior
        for widget in self.frame_pestañas.winfo_children():
            widget.destroy()
            
        self.comboboxes_pestañas = {}
        
        # Ignorar Model y Layouts vacíos si quieres
        pestañas_validas = [p for p in nombres_pestañas if p != "Model"]
        
        for p in pestañas_validas:
            fila = tk.Frame(self.frame_pestañas)
            fila.pack(fill="x", pady=2)
            
            tk.Label(fila, text=p, width=25, anchor="w").pack(side="left")
            
            # Selector
            combo = ttk.Combobox(fila, values=["Ignorar", "Unidades (IA)", "Áreas (Stand By)"], state="readonly")
            combo.set("Ignorar") # Por defecto ignoramos
            combo.pack(side="right", fill="x", expand=True)
            
            self.comboboxes_pestañas[p] = combo

    def procesar_datos(self):
        """Inicia el proceso, pero lo manda a un hilo secundario para no congelar la UI."""
        # Desactivamos el botón para que el usuario no le haga clic 20 veces
        self.btn_procesar.config(state="disabled")
        self.txt_consola.config(state="normal")
        self.txt_consola.delete(1.0, "end")
        self.txt_consola.config(state="disabled")
        
        self.log("🚀 Iniciando procesamiento en segundo plano...")
        
        # Creamos un trabajador invisible (hilo) que hará la tarea pesada
        hilo_trabajador = threading.Thread(target=self._tarea_pesada)
        hilo_trabajador.daemon = True # Si cierras la ventana, el hilo muere
        hilo_trabajador.start()

    def _tarea_pesada(self):
        lista_extracciones = []
        for pestaña, combo in self.comboboxes_pestañas.items():
            seleccion = combo.get()
            
            # ✨ MAGIA: Deducir la palabra clave automáticamente (ej: "08_ENCHUFES" -> "ENCHUFES")
            palabra_clave = pestaña.split("_")[-1] if "_" in pestaña else pestaña

            if seleccion == "Unidades (IA)":
                lista_extracciones.append({
                    "pestaña_leyenda": pestaña, 
                    "tipo_calculo": "unidad",
                    "palabra_clave_titulo": palabra_clave
                })
            elif seleccion == "Áreas (Stand By)":
                lista_extracciones.append({
                    "pestaña_leyenda": pestaña, 
                    "tipo_calculo": "area",
                    "palabra_clave_titulo": palabra_clave
                })

        if not lista_extracciones:
            self.root.after(0, lambda: messagebox.showwarning("Atención", "Clasifica al menos una pestaña."))
            self.root.after(0, lambda: self.btn_procesar.config(state="normal"))
            return

        master_config = {"extracciones": lista_extracciones}

        try:
            # 🚀 Llamamos al motor enviando SOLO la configuración (sin caja_infinita)
            self.reporte_actual = motorunitario.procesar_todas_las_pestañas(self.ruta_dxf, master_config)
            
            self.log("\n--- RESULTADOS OBTENIDOS ---")
            for pestaña, datos in self.reporte_actual.items():
                if datos:
                    total = sum(d['valor'] for d in datos.values())
                    self.log(f"📌 {pestaña}: {total} ítems encontrados.")
                else:
                    self.log(f"📌 {pestaña}: Sin datos válidos.")

            self.log("\n✅ Procesamiento terminado. Listo para exportar.")
            self.root.after(0, lambda: self.btn_exportar.config(state="normal"))
            
        except Exception as e:
            self.log(f"\n❌ Error crítico: {e}")
        finally:
            self.root.after(0, lambda: self.btn_procesar.config(state="normal"))

    def exportar_excel(self):
        ruta_salida = filedialog.asksaveasfilename(
            defaultextension=".xlsx",
            initialfile="Presupuesto_Automatico.xlsx",
            filetypes=[("Archivo Excel", "*.xlsx")]
        )
        if not ruta_salida: return
        
        exito, msj = exportador.generar_excel_presupuesto(self.reporte_actual, ruta_salida)
        if exito:
            messagebox.showinfo("Éxito", msj)
        else:
            messagebox.showerror("Error", msj)

# Arranque de la app
if __name__ == "__main__":
    root = tk.Tk()
    app = AppCubicacion(root)
    root.mainloop()