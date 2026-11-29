# Avisos y Licencias de Terceros (Third-Party Notices)

PurgaLocal Studio es software propio publicado bajo licencia **MIT** ([LICENSE](LICENSE)).

Cuando se construye o despliega con el detector neuronal local opcional activado (`INSTALL_NEURAL_DETECTOR=true`), se instalan componentes de terceros bajo sus propias licencias:

1. **houtini-ai/ai-detect** — Licencia **MIT**
   - Repositorio: https://github.com/houtini-ai/ai-detect
2. **GPTTrace Ettin-150M v5e (`nakas/gpttrace-ettin150-text-v5e`)** — Pesos bajo licencia **CC BY-SA 4.0**
   - Tarjeta del modelo: https://huggingface.co/nakas/gpttrace-ettin150-text-v5e
   - Si deseas una alternativa de pesos con licencia 100% MIT en despliegue comercial, puedes pasar `--build-arg NEURAL_MODEL=tabularis` o `NEURAL_MODEL=light` al construir el contenedor.
3. **Librerías Python estándar:** FastAPI (MIT), Uvicorn (BSD-3), python-docx (MIT), lxml (BSD-3), pypdf (BSD-3), Pillow (HPND), httpx (BSD-3), Typer (MIT), Rich (MIT), PyTorch (BSD-3), ONNX Runtime (MIT), Transformers (Apache-2.0).
