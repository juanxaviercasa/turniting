---
title: PurgaLocal Studio
emoji: 🛡️
colorFrom: blue
colorTo: green
sdk: docker
app_port: 7860
pinned: false
license: mit
---

# PurgaLocal Studio (`humanizer-local`)

Plataforma **100% local / autoalojable** (0 APIs externas, 0 CDNs, 0 telemetría y 0 retención en disco) que integra **5 capas de limpieza forense + detector neuronal local**:

1. **Forense Unicode:** purga caracteres de ancho cero (`U+200B`–`U+200F`, `U+2060`, `U+FEFF`, `U+00AD`), *Unicode Tag Block* (`U+E0000`–`U+E007F`), controles *Bidi/Trojan Source*, espacios anómalos y homóglifos cirílicos/griegos preservando emojis compuestos `ZWJ`.
2. **Limpieza binaria C2PA/JUMBF y Metadatos:** purga *lossless* en Python puro de manifiestos C2PA (`PNG caBX`, `JPEG APP11`, `WebP C2PA/JUMB`), prompts IA (`tEXt`/`iTXt`/`zTXt`), EXIF/XMP; edición `.docx` *in-place* (preservando estilos, tablas, encabezados e imágenes), `.pdf` (`/Info` + XMP), `.tex` (LaTeX protegido), `.md`, `.txt`, código fuente (solo comentarios) y lotes `.zip`.
3. **Motor Determinístico Bilingüe (ES/EN, 0% IA):** reglas JSON desacopladas (`rules/es/` y `rules/en/`), eliminación de clichés LLM (*Wikipedia Signs of AI Writing*), modo **Cero Expansión (1:1)** y variación de ritmo (*burstiness*).
4. **Detector Neuronal Local integrado (`ai-detect`):** conecta por loopback (`127.0.0.1:8765`) con modelos ONNX/PyTorch locales (`gpttrace-150m`, #4/61 en RAID) para evaluar texto, `.docx` y `.pdf` **Antes → Después** completamente offline (modo rápido estratificado o completo bloque por bloque para tesis de 135+ páginas).
5. **Auditor Estilométrico + Informes Descargables + Conector opcional Ollama local:** calcula entropía ZipPy (`lzma`), *burstiness* (`CV`), `TTR`/`MATTR`, vista *Diff* interactiva, **barra de progreso en vivo (`%`, etapa y ETA)**, descarga binaria *streaming* en **Word (`.docx`) y PDF (`.pdf`) limpios**, **informes forenses descargables (`.html` imprimible a PDF y `.json`)**, purga de texto oculto/blanco (`#FFFFFF`) y conector opcional Ollama en `127.0.0.1:11434`.

> 📖 **¿Primera vez usando la herramienta o interpretando un informe?** Lee el **[Manual de Uso Completo (`docs/MANUAL_DE_USO.md`)](docs/MANUAL_DE_USO.md)** (explica las 2 partes del sistema, el significado de la intensidad `65 %`, cómo interpretar el informe forense/neuronal, cómo bajar aún más el porcentaje de IA y cómo conectar MCP automáticamente).

---

## Ejecución local rápida

```powershell
uv sync
uv run purgalocal serve --host 127.0.0.1 --port 8000
```

Abre `http://127.0.0.1:8000` en tu navegador.

## Uso por consola (CLI)

```powershell
uv run purgalocal audit documento.docx
uv run purgalocal clean documento.docx --output documento_limpio.docx --intensity 65 --report reporte.json
```

## Despliegue gratuito con URL pública (Hugging Face Spaces — Docker)

Este repositorio ya incluye la cabecera YAML de Hugging Face Spaces y un `Dockerfile` unificado (puerto `7860`, usuario no-root `UID 1000`, PyTorch CPU + ONNX `gpttrace-150m` pre-descargado en *build*):

1. Crea un Space nuevo en [huggingface.co/new-space](https://huggingface.co/new-space) eligiendo **SDK: Docker (Blank)** y hardware **CPU basic (16 GB RAM — Gratis)**.
2. Vincula tu repositorio de GitHub (o agrega el Space como remoto `git remote add hf https://huggingface.co/spaces/TU_USUARIO/purgalocal-studio && git push hf main`) o configura el workflow `.github/workflows/sync-hf-space.yml` con tu `HF_TOKEN` (Secret) y `HF_SPACE_REPO` (Variable: `TU_USUARIO/purgalocal-studio`).
3. *(Opcional — Privacidad)* Si deseas proteger tu URL pública con contraseña, añade `APP_ACCESS_KEY=tu_clave_segura` en **Settings → Variables and secrets** del Space.

## Conectar por MCP (ChatGPT, Antigravity, Claude Desktop, Cursor)

PurgaLocal Studio expone un servidor **MCP nativo** con doble transporte:
- **Streamable HTTP (para ChatGPT y agentes remotos):** `http://127.0.0.1:8000/mcp` (o `https://purgalocal.sistemazenit.com/mcp` vía Cloudflare Tunnel).
- **STDIO local (para Antigravity, Claude Desktop y Cursor, con soporte de archivos locales `.docx`/`.pdf`):** `uv run purgalocal-mcp`.

Consulta la guía completa con configuraciones listas para copiar en [`docs/MCP_INTEGRATION.md`](docs/MCP_INTEGRATION.md).

## Variables de entorno relevantes

Consulta `.env.example` para ver todas las opciones (`APP_ACCESS_KEY`, `AIDETECT_ENABLED`, `OLLAMA_ENABLED`, `MAX_UPLOAD_MB`, `CORS_ORIGINS`).
