# Sistema de Inventario con SSR

Aplicación web dinámica con **renderizado del lado del servidor (SSR)**: FastAPI + plantillas Jinja2 (el HTML se genera en el servidor) + PostgreSQL.
Proyecto de la Unidad 4 · Desarrollo Web SSR · ITGAM.

## Funcionalidades
- Inicio de sesión con roles (**admin** y **operador**), contraseñas con PBKDF2 y protección CSRF.
- **Productos**: alta, consulta (búsqueda, filtros, paginación), edición, desactivación y eliminación.
- **Categorías**: alta, edición y eliminación.
- **Movimientos**: entradas y salidas que actualizan la existencia en una sola transacción (no permite salidas mayores a la existencia).
- **Reportes**: existencias valuadas, bajo stock, movimientos por periodo, top de salidas y descarga en CSV.
- **Usuarios** (solo admin): crear cuentas y activar/desactivar.
- Interfaz responsiva y accesible; funciona incluso sin JavaScript.
- Extra: `GET /api/productos` (JSON, requiere sesión) y `GET /salud`.

## Estructura
```
app/main.py          rutas y lógica (FastAPI)
app/database.py      conexión a PostgreSQL y consultas
app/security.py      hash de contraseñas y token CSRF
app/templates/       vistas HTML (Jinja2, SSR)
app/static/          CSS y JS
sql/schema.sql       esquema de la base de datos
```

## Ejecutar en tu computadora (Windows)
1. Crea la base de datos en PostgreSQL (con pgAdmin o psql):
   ```sql
   CREATE DATABASE inventario_ssr;
   ```
2. En la carpeta del proyecto:
   ```powershell
   python -m venv venv
   venv\Scripts\activate
   pip install -r requirements.txt
   copy .env.example .env
   ```
3. Abre `.env` y escribe tu contraseña de PostgreSQL en `DB_PASSWORD`.
4. Inicia el servidor (usa 8001 si el 8000 te marca error de permisos):
   ```powershell
   uvicorn app.main:app --reload --port 8001
   ```
5. Abre http://127.0.0.1:8001 e inicia sesión con `admin` / `Admin2026!` (cámbiala en `.env` antes de publicar).

Las tablas y los datos de ejemplo se crean solos al iniciar.

## Publicar en Render (gratis)
1. Sube el proyecto a un repositorio de GitHub (el archivo `.env` NO se sube).
2. En Render: **New → Blueprint** y elige el repositorio (usa `render.yaml`); te pedirá `ADMIN_PASSWORD`.
   - Alternativa manual: crea un **PostgreSQL** y un **Web Service** con
     Build: `pip install -r requirements.txt` · Start: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
     y variables `DATABASE_URL` (URL interna de la base), `SECRET_KEY`, `ADMIN_PASSWORD`, `HTTPS_ONLY=1`.
3. Al terminar, Render te da la URL pública para entregar.

Nota: en el plan gratuito el servicio se duerme tras un rato sin uso y la primera visita tarda unos segundos; la base gratuita de Render caduca a los 30 días, así que conviene publicarla cerca de la fecha de entrega.
