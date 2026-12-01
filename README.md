# SiteWhisper

Chatbot que responde preguntas sobre una web o un documento usando solo su contenido. Rastrea el sitio, divide el texto en fragmentos y, para cada pregunta, recupera los más relevantes y pide al modelo que responda citando de dónde sale cada dato.

Trabajo Fin de Grado de la Escuela de Ingeniería Informática de la Universidad de Oviedo (calificación: **9/10**).

📄 **Memoria del TFG:** [MemoriaTFG_signed.pdf](./MemoriaTFG_signed.pdf)

## Cómo funciona (Flujos principales)

### 1. Ingesta y rastreo asíncrono

Cuando el usuario introduce una URL (con profundidad y límite de páginas configurables) o sube un documento (`.pdf`, `.txt`, `.md`), la plataforma valida la seguridad de la petición, extrae el contenido, lo divide en fragmentos solapados (`150` palabras, `30` de solapamiento) y lo indexa en `ChromaDB` y `SQLite`:

```mermaid
flowchart TD
    A["1. Entrada: URL o Documento (PDF, TXT, MD)"] --> B["2. Validación SSRF + robots.txt (Protego)"]
    B --> C["3. Extracción: Crawl4AI (Chromium) / PyMuPDF4LLM"]
    C --> D["4. Chunking: 150 palabras · 30 de solapamiento"]
    D --> E["5. Embeddings: multilingual-e5-small"]
    E --> F["6. Almacenamiento: ChromaDB (Vectores) + SQLite (Metadatos)"]
```

### 2. Flujo RAG híbrido y generación con citas

Para cada pregunta, SiteWhisper combina búsqueda semántica y léxica en paralelo, fusiona ambos rankings con *Reciprocal Rank Fusion* (`k = 60`), agrupa y numera las fuentes por URL eliminando notas al pie originales, y transmite la respuesta en *streaming* con citas verificables `[1]`, `[2]`:

```mermaid
flowchart TD
    Q["1. Pregunta del usuario + Historial (10 turnos)"] --> V["2a. Búsqueda Vectorial (ChromaDB · Top-20)"]
    Q --> K["2b. Búsqueda Léxica (BM25 · Top-20)"]
    V --> RRF["3. Reciprocal Rank Fusion (k = 60 · Top-20)"]
    K --> RRF
    RRF --> S["4. Numeración de fuentes por URL [1] [2]"]
    S --> LLM["5. Streaming LLM (Gemini / Groq) con citas en línea"]
```

### 3. Arquitectura en capas y seguridad

El backend sigue una arquitectura en capas sobre **FastAPI** (`Controllers → Services → Repositories → SQLite / ChromaDB`) con inyección de dependencias, cifrado **Fernet** para las claves de API propias de cada usuario, sesiones firmadas, panel de administración de bases de datos y limpieza automática de sesiones anónimas a las **24 horas**.

## Resultados de evaluación

Evaluado sobre un banco propio de **61 preguntas** (27 exactas y 34 conceptuales) sobre 5 fuentes reales (`SiteWhisper/scripts/benchmark`):

| Configuración | Recall@5 | Recall@20 | MRR | Latencia mediana |
|---|---|---|---|---|
| **Híbrida (multilingual-e5-small + BM25 + RRF)** | **82 %** | **95 %** | **0,60** | **22 ms** |
| Vectorial (`multilingual-e5-small`) | 75 % | 90 % | 0,53 | 18 ms |
| Léxica (`BM25`) | 69 % | 93 % | 0,49 | 2 ms |

En la evaluación de respuestas con un LLM como juez (`gemini-2.5-flash` evaluado por `openai/gpt-oss-120b`), obtuvo **4,95/5 en Grounding**, **4,98/5 en Faithfulness** (100 % con puntuación ≥ 4) y **4,85/5 en Completeness**.

## Funcionalidades

- Análisis de una URL, con rastreo de enlaces internos, PDF enlazados y descripción de imágenes.
- Subida de documentos PDF, TXT y Markdown.
- Chat con respuestas en streaming y citas a las fuentes.
- Búsqueda híbrida: embeddings (multilingual-e5-small) y BM25 combinados con Reciprocal Rank Fusion.
- Cuentas de usuario, historial de chats y claves de API propias para elegir modelo (Gemini o Groq).
- Uso sin cuenta: los datos de los visitantes se borran a las 24 horas.
- Interfaz en español e inglés.

## Tecnologías

FastAPI, Jinja2 y Bootstrap · LangChain · ChromaDB · SQLite · Crawl4AI · sentence-transformers · Docker

## Requisitos

- Docker con Docker Compose.
- Una clave de Google Gemini para el modelo por defecto: <https://aistudio.google.com/apikey>.

## Puesta en marcha

1. Copia `SiteWhisper/.env.example` como `SiteWhisper/.env` y rellena sus tres variables:

   - `GEMINI_API_KEY`: la clave de Gemini.
   - `SESSION_SECRET_KEY`: una cadena aleatoria larga, por ejemplo:

     ```bash
     python -c "import secrets; print(secrets.token_urlsafe(32))"
     ```

   - `API_KEY_ENCRYPTION_KEY`: la clave Fernet con la que se cifran las claves de API de los usuarios:

     ```bash
     python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
     ```

2. Desde la raíz del repositorio, arranca los contenedores:

   ```bash
   docker compose up --build
   ```

   La primera vez tarda varios minutos, porque la imagen descarga el modelo de embeddings y el navegador Chromium con el que se rastrean las webs.

3. Abre <http://localhost:8000>.

La aplicación se ejecuta en el contenedor con un usuario sin privilegios (UID 1000). En Linux, la carpeta `SiteWhisper` debe poder escribirla ese usuario, porque en ella se guardan las bases de datos y los ficheros subidos. Si tu usuario tiene otro UID, constrúyela con `docker compose build --build-arg APP_UID=$(id -u)`.

### Cuenta de administrador

El administrador puede consultar las bases de datos desde la propia aplicación. Para crear la cuenta, o dar el rol a una que ya existe:

```bash
docker compose exec sitewhisper python scripts/create_admin.py <email> <contraseña>
```

## Pruebas

Con los contenedores arrancados, los scripts ejecutan los tests dentro del contenedor de la aplicación. Se pueden lanzar desde cualquier carpeta:

```bash
./SiteWhisper/scripts/run_tests.sh          # Linux, macOS o Git Bash
.\SiteWhisper\scripts\run_tests.ps1         # PowerShell
```

La primera vez instalan las dependencias de desarrollo en el contenedor. Con `--cov` muestran la cobertura y dejan el informe en `SiteWhisper/coverage_html/`, y cualquier otra opción se pasa a pytest (por ejemplo, `-m "not integration"`).

También se pueden ejecutar sin Docker, con Python 3.11:

```bash
cd SiteWhisper
pip install -r requirements-dev.txt -c constraints.txt
playwright install chromium
pytest
```

Hay pruebas individuales, de integración y de aceptación. Se ejecutan también en GitHub Actions con cada cambio.

Las pruebas de aceptación y las de accesibilidad recorren la aplicación en marcha con un navegador, con webs reales y respuestas reales del modelo, así que necesitan conexión a internet y una cuenta de administrador. Solo se ejecutan si se indica la dirección de la aplicación:

```bash
cd SiteWhisper
SITEWHISPER_URL=http://localhost:8000 ADMIN_EMAIL=... ADMIN_PASSWORD=... pytest tests/aceptacion
```

## Evaluación

`SiteWhisper/scripts/benchmark` contiene el banco de pruebas del RAG: 61 preguntas sobre cinco fuentes reales, con su versión en inglés.

- `build_corpus.py` guarda una vez el contenido de las fuentes, para evaluar siempre sobre el mismo texto.
- `evaluate.py` mide la recuperación (Recall@k y MRR con pytrec_eval).
- `judge.py` evalúa las respuestas con un modelo de lenguaje como juez. Necesita además `GROQ_API_KEY` en el `.env`.

Se ejecutan dentro del contenedor, con las dependencias de desarrollo instaladas. La imagen solo trae el modelo de embeddings de la aplicación y trabaja sin conexión con Hugging Face, así que, para que `evaluate.py` descargue los otros dos modelos que compara, hay que permitirle la conexión e indicarle una carpeta en la que pueda escribir:

```bash
docker compose exec sitewhisper pip install --user -r requirements-dev.txt -c constraints.txt
docker compose exec -e HF_HUB_OFFLINE=0 -e HF_HOME=/tmp/huggingface sitewhisper python scripts/benchmark/evaluate.py
docker compose exec sitewhisper python scripts/benchmark/judge.py --report
```

`judge.py --report` rehace el informe con las respuestas y las puntuaciones guardadas en `results/judge.json`; sin `--report`, solo evalúa las preguntas que faltan en ese fichero.

## Estructura del repositorio

```text
docker-compose.yml        aplicación y ChromaDB
SiteWhisper/
  main.py                 arranque de la aplicación
  app/                    controladores, servicios, repositorios, modelos y plantillas
  tests/                  pruebas individuales, de integración y de aceptación
  scripts/                cuenta de administrador, ejecución de los tests y banco de pruebas
  requirements.txt        dependencias de la aplicación
  requirements-dev.txt    dependencias de los tests y del banco de pruebas
  constraints.txt         versiones exactas de todas las dependencias
```
