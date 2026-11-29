# Integración MCP (Model Context Protocol) — PurgaLocal Studio

PurgaLocal Studio incluye un **servidor MCP nativo con doble transporte** para conectarlo con **ChatGPT**, **Google Antigravity**, **Claude Desktop**, **Cursor**, **Windsurf** o cualquier otro agente compatible con MCP.

---

## Herramientas MCP disponibles

| Herramienta | Transporte | Qué hace |
| :--- | :---: | :--- |
| `clean_text` | HTTP + STDIO | Purga Unicode oculto, suaviza guiones `—` y clichés IA, reestructura (ES/EN, modo 1:1 opcional) y compara Antes → Después (incluyendo detector neuronal `ai-detect` opcional). |
| `audit_text` | HTTP + STDIO | Audita sin modificar: mapa Unicode, clichés IA, ZipPy LZMA, *burstiness*, MATTR y puntaje neuronal opcional. |
| `scrub_unicode_text` | HTTP + STDIO | Purga quirúrgicamente Unicode invisible, *Tags*, controles *Bidi* y homóglifos sin tocar la redacción. |
| `detect_ai_neural` | HTTP + STDIO | Ejecuta el detector neuronal local `ai-detect` (`gpttrace-150m`) devolviendo puntaje calibrado y desglose por oración. |
| `system_status` | HTTP + STDIO | Muestra estado local, reglas ES/EN, modelos neuronales listos y estado de Ollama. |
| `clean_local_file` | Solo STDIO* | Limpia archivos locales en disco (`.docx`, `.pdf`, `.tex`, código, imágenes C2PA, `.zip`) generando copia limpia. |
| `audit_local_file` | Solo STDIO* | Audita metadatos, C2PA, Unicode y riesgo IA de un archivo local sin modificarlo. |

*\*Por seguridad, en el endpoint HTTP (`/mcp`) las herramientas que leen rutas del disco local están desactivadas por defecto (`MCP_ALLOW_HTTP_LOCAL_FILES=false`).*

---

## 1. Conectar con ChatGPT (Streamable HTTP remoto)

ChatGPT (Apps / Connectors / Developer Mode) requiere un endpoint MCP **HTTPS Streamable HTTP**:

1. Asegúrate de tener activo PurgaLocal Studio + tu túnel fijo (ej. `https://purgalocal.sistemazenit.com`).
2. En ChatGPT ve a **Settings → Apps & Connectors → Advanced settings → Developer Mode** (actívalo) y haz clic en **Create / Add MCP Connector**:
   - **Nombre:** `PurgaLocal Studio`
   - **URL del servidor MCP:** `https://purgalocal.sistemazenit.com/mcp`
   - **Autenticación:** `None` (o `Bearer Token` si activaste `APP_ACCESS_KEY` en `.env`).
3. Guarda y ya podrás pedirle a ChatGPT cosas como *"Usa PurgaLocal para auditar y limpiar este texto preservando las ecuaciones LaTeX"*.

---

## 2. Conectar con Google Antigravity (`~/.gemini/config/mcp_config.json`)

Puedes elegir entre **STDIO local** (recomendado en tu propia PC porque incluye limpieza directa de archivos `.docx`/`.pdf` en disco) o **Streamable HTTP** (útil desde cualquier otra máquina):

### Opción A — STDIO local (recomendada, incluye archivos `.docx`/`.pdf`/`.zip`)
```json
{
  "mcpServers": {
    "purgalocal-studio": {
      "command": "uv",
      "args": [
        "run",
        "--directory",
        "C:/Users/cabel/Videos/turniting/humanizer-local",
        "purgalocal-mcp"
      ]
    }
  }
}
```

### Opción B — Streamable HTTP (remoto o local)
```json
{
  "mcpServers": {
    "purgalocal-studio": {
      "url": "https://purgalocal.sistemazenit.com/mcp"
    }
  }
}
```

---

## 3. Conectar con Claude Desktop o Cursor

En `claude_desktop_config.json` o `.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "purgalocal-studio": {
      "command": "uv",
      "args": [
        "run",
        "--directory",
        "C:/Users/cabel/Videos/turniting/humanizer-local",
        "purgalocal-mcp"
      ]
    }
  }
}
```
