# Manual de Uso — PurgaLocal Studio

Guía práctica y completa para cualquier persona que utilice **PurgaLocal Studio** (en su PC 100 % local o mediante URL privada) o que necesite interpretar los **Informes Forenses y Neuronales** descargados por la plataforma.

---

## 1. ¿Cómo funciona el sistema? (Las 2 partes que trabajan como una sola)

PurgaLocal Studio está diseñado con una arquitectura modular de **2 servicios locales** que trabajan coordinados de manera transparente desde una única pantalla:

| Servicio | Dirección interna | Qué hace | ¿Visible en pantalla? |
| :--- | :--- | :--- | :--- |
| **1. PurgaLocal Studio (El Purgador)** | `http://127.0.0.1:8000` | Interfaz web, limpieza forense Unicode/C2PA/metadatos, purga de texto blanco, motor determinístico (0 % IA), barra de progreso `%`, exportación a Word/PDF limpios, informes descargables y servidor MCP. | **Sí** — es toda la interfaz que ves en el navegador. |
| **2. Detector Neuronal (`ai-detect`)** | `http://127.0.0.1:8765` | Motor offline de inferencia neuronal (`gpttrace-150m` ONNX) que analiza el texto **Antes → Después** para estimar la probabilidad de detección de IA por oración. | **Integrado** — aparece como la pastilla verde superior `Detector Neuronal: gpttrace-150m`, las casillas del panel izquierdo y la tarjeta de la pestaña `Inspector del Sistema y CLI`. |

> **Privacidad y degradación segura:** `ai-detect` corre estrictamente en `127.0.0.1:8765` sin acceso a internet (`HF_HUB_OFFLINE=1`). Si alguna vez está apagado, PurgaLocal Studio **sigue limpiando y exportando tus archivos al 100 %** sin errores; simplemente omite la puntuación neuronal.

---

## 2. Cómo procesar una tesis o documento paso a paso (100+ páginas)

1. Abre **PurgaLocal Studio** (`http://127.0.0.1:8000` en local o tu URL privada) y entra a la pestaña **Archivos, C2PA y Lotes ZIP**.
2. Arrastra o selecciona tu archivo (`.docx`, `.pdf`, `.tex`, `.md`, `.txt`, código fuente, imagen `.png`/`.jpg`/`.webp` o lote `.zip`, hasta **150 MB**).
3. Ajusta las opciones del panel izquierdo (ver sección 3).
4. Haz clic en **Procesar archivo en memoria**:
   - Verás en vivo la **barra de progreso (`0 % → 100 %`)**, la etapa actual, los segundos transcurridos y el tiempo estimado restante (ETA).
   - La limpieza forense de un documento de **135 páginas** toma solo ~2–4 segundos; el resto del tiempo corresponde al análisis neuronal **Antes → Después**.
5. Al llegar al `100 %`, usa los botones de descarga directa:
   - **Descargar Word (`.docx`) limpio:** conserva tablas, estilos, encabezados, pies de página, notas al pie e imágenes, pero sin autor, historial de revisiones (`w:rsid*`) ni trazas ocultas.
   - **Descargar PDF (`.pdf`) limpio:** convierte el `.docx` limpio con fidelidad exacta (Microsoft Word en Windows o LibreOffice en Linux/Docker) y vuelve a purgar `/Author`, `/Creator` y metadatos XMP con `pypdf`.
   - **Descargar Informe (`.html`):** informe visual autónomo que abre en cualquier navegador sin internet e incluye botón **Imprimir / Guardar como PDF**.
   - **Descargar Informe (`.json`):** reporte técnico estructurado para auditoría o automatización.

---

## 3. Qué significa cada opción del panel de configuración

### Intensidad de reestructuración (`0 %` a `100 %`)

Controla qué tan agresivo es el motor determinístico (0 % IA) sobre el texto, protegiendo siempre citas, ecuaciones LaTeX, URLs, código y términos bloqueados:

| Nivel | Qué hace exactamente | Cuándo usarlo |
| :---: | :--- | :--- |
| **0 %** | Solo purga caracteres Unicode invisibles, texto oculto y metadatos/C2PA. **No cambia ninguna palabra.** | Cuando solo quieres limpiar trazas técnicas/metadatos sin tocar la redacción. |
| **25 % – 50 %** | Elimina clichés evidentes de IA (*AI slop*) y hace pocos cambios de sinónimos (~20 %–30 %). | Revisiones muy conservadoras (artículos legales o textos ya redactados por humano). |
| **65 % (Recomendado)** | **Punto equilibrado:** elimina casi todos los clichés de IA, rota **~41 %** de palabras repetitivas candidatas por sinónimos naturales y divide **~37 %** de oraciones excesivamente largas (24+ palabras) para variar el ritmo (*burstiness*) sin perder precisión académica. | **Uso general para tesis, informes y ensayos.** |
| **85 % – 100 %** | Máxima variación determinística (**~60 %–66 %** de sinónimos y división de oraciones largas). | Cuando deseas mayor variación léxica manteniendo 0 % de IA generativa. |

### Otras opciones clave

- **Política de metadatos:**
  - *Purgar completamente (estilo MAT2):* elimina autor, fechas, revisiones `w:rsid*`, `docProps/custom.xml`, EXIF, XMP y manifiestos C2PA.
  - *Neutralizar (estilo DMS):* reemplaza los campos por valores neutros genéricos.
- **Modo Cero Expansión (1:1 en palabras):** garantiza que los reemplazos no aumenten el número de palabras (ideal para textos con límite estricto).
- **Purgar texto oculto / blanco (`#FFFFFF`) en Word:** detecta y elimina texto escondido en color blanco, fondo de página (`background1`) o atributo oculto (`w:vanish`), respetando siempre el texto visible normal.
- **Evaluar con Detector Neuronal:** activa la comparación **Antes → Después** mediante `ai-detect` local. Si la desmarcas, el archivo se limpia y descarga en pocos segundos.
- **Alcance en tesis extensas (100+ págs):**
  - *Rápido (recomendado):* limpia el **100 % del documento** y evalúa con el detector neuronal una muestra estratificada de inicio, centro y fin (30,000 caracteres, ~15–45 s).
  - *Completo:* limpia el **100 % del documento** y evalúa neuronalmente **bloque por bloque** de principio a fin (tarda varios minutos en CPU, sin cortarse).
- **Términos protegidos:** lista separada por comas de nombres propios, siglas o tecnicismos que el motor nunca tocará (ej.: `PhET, SPSS, UNESCO, ISO-27001`).

---

## 4. Cómo leer e interpretar el Informe Forense y el Semáforo Turnitin

Tanto en la pantalla web como en el informe `.html` (y `.json`) descargable verás un **Diagnóstico de Preparación Académica (Referencia Turnitin)** con escala visual y una respuesta directa sobre si conviene hacer otra pasada automática:

| Banda de referencia (Indicador IA Turnitin) | Significado | Qué hacer |
| :---: | :--- | :--- |
| **`0 % – 19 %` (Verde · Zona segura)** | Debajo del umbral de reporte fiable de 20 % de Turnitin (en Turnitin suele mostrarse como `0 %` o `* %`). | Si las huellas Unicode son `0` y los clichés IA son `0`, tu documento está listo para revisión final de citas y estilo. |
| **`20 % – 39 %` (Ámbar · Revisión focalizada)** | Limpieza forense completa, pero conviene mejorar algunos párrafos. | **No repitas el limpiador 0 % IA** si ya llegó a 0 clichés; revisa y parafrasea únicamente los párrafos narrativos en rojo (ignorando carátula en mayúsculas). |
| **`40 % – 100 %` (Rojo · Riesgo alto)** | Alta uniformidad o sintaxis muy predecible. | Reescribe sintácticamente los bloques marcados (manual, Ollama local o agente IA por MCP) y vuelve a auditar. |

> **Recuerda:** Turnitin evalúa **dos reportes independientes**: (1) **Escritura IA** (referenciado por PurgaLocal Studio) y (2) **Índice de Similitud / Plagio contra Internet y repositorios universitarios** (que depende de tus comillas, parafraseo y citas APA/IEEE, y no puede contrastarse contra la web desde un motor 100 % offline).

El informe `.html` (y `.json`) agrupa los hallazgos en cuatro bloques:

1. **Tarjetas de resumen (KPIs):**
   - **Riesgo Estilométrico (`0–100`):** mide uniformidad mecánica, clichés IA y ritmo repetitivo. **Mientras más bajo, más natural** (ideal `< 20`).
   - **Detector Neuronal (`Antes % → Después %`):** probabilidad estimada de escritura automática por el modelo neuronal local (`gpttrace-150m`).
   - **Unicode Purgados:** caracteres invisibles (`ZWSP`, `ZWNJ`, `Tag Block`, controles `Bidi`) o homóglifos eliminados.
   - **Metadatos / C2PA:** número de trazas internas de Word/PDF/imagen eliminadas.
2. **Tabla Estilométrica (`Antes → Después`):** compara palabras, clichés IA, *Burstiness* (variación de longitud entre oraciones), *MATTR* (riqueza léxica móvil) y entropía *ZipPy (LZMA)*.
3. **Diagnóstico Neuronal por Oración (semáforo):**
   - **Verde (`< 55 %`):** redacción natural; no requiere intervención.
   - **Ámbar (`55 % – 74 %`):** ritmo algo predecible; conviene revisar si es texto narrativo.
   - **Rojo (`>= 75 %` o `MARCADA`):** prioridad de reescritura manual o asistida.
   - *Nota importante sobre el idioma:* `gpttrace-150m` está calibrado principalmente para **inglés**, por lo que en tesis en español suele puntuar artificialmente alto bloques institucionales en MAYÚSCULAS (carátulas, índices o fórmulas). Enfócate en los párrafos redactados del cuerpo de la tesis.
4. **Registro Forense de Metadatos:** lista exacta de cada bloque OOXML, autor, fecha, sesión `w:rsid*`, EXIF o manifiesto C2PA purgado.

---

## 5. Cómo bajar aún más el porcentaje de IA

Un limpiador **0 % IA** elimina por completo huellas técnicas, metadatos y clichés superficiales, pero tiene un techo natural frente a detectores neuronales porque estos analizan la **sintaxis completa** de cada párrafo. Para reducir más ese porcentaje sin dañar el rigor académico:

1. **Enfocarse solo en las frases rojas del Informe HTML:** abre el informe descargado, ignora carátula/índices y reformula con tu propia voz únicamente los párrafos marcados en rojo.
2. **Subir la intensidad a `80 %–90 %`:** incrementa la rotación léxica y la ruptura de oraciones largas homogéneas.
3. **Modo Híbrido 100 % offline con Ollama (opcional):** instala Ollama en tu PC (`http://127.0.0.1:11434`) con un modelo ligero en español (ej. `qwen2.5:3b`) y activa la casilla **Pasada opcional con Ollama local**.
4. **Flujo asistido por MCP (recomendado para tesis largas):** conecta tu IA preferida (Antigravity, ChatGPT, Claude Desktop o Cursor) al servidor MCP de PurgaLocal Studio para auditar, reescribir únicamente los párrafos marcados conservando citas APA/datos, y volver a limpiar y verificar en bucle.

---

## 6. Conexión automática por MCP (Antigravity, ChatGPT, Claude, Cursor)

El servidor MCP se registra **una sola vez** y queda disponible automáticamente en tus conversaciones futuras:

- **En modo 100 % local (PC sin túnel público):**
  - **STDIO (recomendado para Antigravity, Claude Desktop y Cursor — incluye acceso a archivos locales `.docx`/`.pdf`):** ejecuta `uv run purgalocal-mcp` desde la carpeta del proyecto.
  - **HTTP local:** `http://127.0.0.1:8000/mcp` (solo herramientas en memoria RAM).
- **Con URL pública vía Cloudflare Tunnel:** `https://purgalocal.sistemazenit.com/mcp` (ideal para conectar con ChatGPT Apps/Connectors).

Ver ejemplos exactos de JSON y comandos en [`docs/MCP_INTEGRATION.md`](MCP_INTEGRATION.md).

---

## 7. Inicio y actualización en una PC 100 % local (sin túnel)

### Actualizar a la última versión desde GitHub

```powershell
git pull --ff-only origin main
uv sync --extra dev
uv run pytest -v
```

### Arrancar en local

```powershell
# (Opcional) Ventana 1: Detector neuronal local offline en :8765
$env:HF_HUB_OFFLINE="1"; $env:TRANSFORMERS_OFFLINE="1"
uv run ai-detect serve --port 8765 --no-browser

# Ventana 2: PurgaLocal Studio en :8000
uv run purgalocal serve --host 127.0.0.1 --port 8000
```

Luego abre **`http://127.0.0.1:8000`** en tu navegador.
