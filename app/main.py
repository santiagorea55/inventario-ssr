"""Sistema de Inventario con renderizado del lado del servidor (SSR).

Stack: FastAPI + Jinja2 (HTML generado en el servidor) + PostgreSQL.
"""
import csv
import io
import math
import os
import re
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlencode

import psycopg2
import psycopg2.errors
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from app import database as db
from app.security import hashear_password, nuevo_token, verificar_password

BASE = Path(__file__).resolve().parent
POR_PAGINA = 10


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        db.inicializar_bd()
    except psycopg2.Error as e:
        print("\n[ERROR] No se pudo conectar o preparar la base de datos.")
        print("Revisa tu archivo .env (DB_HOST, DB_NAME, DB_USER, DB_PASSWORD o DATABASE_URL).")
        print(f"Detalle: {e}\n")
        raise
    yield


app = FastAPI(title="Sistema de Inventario SSR", lifespan=lifespan)
app.add_middleware(
    SessionMiddleware,
    secret_key=os.getenv("SECRET_KEY", "clave-solo-para-desarrollo"),
    max_age=8 * 3600,
    same_site="lax",
    https_only=os.getenv("HTTPS_ONLY", "0") == "1",
)
app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE / "templates"))


# ---------------------------------------------------------------- filtros Jinja
def _a_fecha(v):
    if isinstance(v, datetime):
        return v
    if isinstance(v, str):
        try:
            return datetime.fromisoformat(v[:19])
        except ValueError:
            return None
    return None


def filtro_fecha(v):
    d = _a_fecha(v)
    return d.strftime("%d/%m/%Y %H:%M") if d else "-"


def filtro_moneda(v):
    try:
        return "${:,.2f}".format(float(v or 0))
    except (TypeError, ValueError):
        return "-"


templates.env.filters["fecha"] = filtro_fecha
templates.env.filters["moneda"] = filtro_moneda


# ------------------------------------------------------------ sesión y helpers
class Redirigir(Exception):
    def __init__(self, url):
        self.url = url


def requerir(request: Request, admin=False):
    """Devuelve el usuario en sesión o redirige al login."""
    datos = request.session.get("usuario")
    if not datos:
        raise Redirigir("/login")
    u = db.consultar(
        "SELECT id, nombre, username, rol FROM usuarios WHERE id = %s AND activo = TRUE",
        (datos["id"],),
        uno=True,
    )
    if not u:
        request.session.clear()
        raise Redirigir("/login")
    if admin and u["rol"] != "admin":
        raise HTTPException(403, "Solo un administrador puede realizar esta acción.")
    return u


def token_csrf(request: Request) -> str:
    if "csrf" not in request.session:
        request.session["csrf"] = nuevo_token()
    return request.session["csrf"]


def verificar_csrf(request: Request, form):
    if form.get("csrf", "") != request.session.get("csrf"):
        raise HTTPException(403, "La sesión del formulario expiró. Recarga la página e inténtalo de nuevo.")


def flash(request: Request, mensaje: str, categoria="ok"):
    request.session.setdefault("flash", [])
    request.session["flash"] = request.session["flash"] + [[categoria, mensaje]]


def render(request: Request, nombre: str, status=200, usuario=None, **ctx):
    if usuario is None and request.session.get("usuario"):
        usuario = request.session["usuario"]
    ctx["usuario"] = usuario
    ctx["csrf"] = token_csrf(request)
    ctx["mensajes"] = request.session.pop("flash", [])
    ctx["ruta"] = request.url.path
    return templates.TemplateResponse(request, nombre, ctx, status_code=status)


def ir(url: str):
    return RedirectResponse(url, status_code=303)


def entero(valor, minimo=0):
    try:
        n = int(str(valor).strip())
    except (TypeError, ValueError):
        return None
    return n if n >= minimo else None


def decimal(valor):
    try:
        d = Decimal(str(valor).strip().replace(",", "."))
    except (InvalidOperation, AttributeError):
        return None
    if d < 0 or d > Decimal("99999999.99"):
        return None
    return d.quantize(Decimal("0.01"))


def pagina_actual(request: Request) -> int:
    return entero(request.query_params.get("pagina", "1"), 1) or 1


def paginar(total: int, pagina: int):
    paginas = max(1, math.ceil(total / POR_PAGINA))
    pagina = min(pagina, paginas)
    return pagina, paginas, (pagina - 1) * POR_PAGINA


def qs(**filtros) -> str:
    return urlencode({k: v for k, v in filtros.items() if v not in (None, "")})


# ------------------------------------------------------------ manejo de errores
@app.exception_handler(Redirigir)
async def manejar_redirigir(request: Request, exc: Redirigir):
    return ir(exc.url)


@app.exception_handler(StarletteHTTPException)
async def manejar_http(request: Request, exc: StarletteHTTPException):
    titulos = {403: "Acceso denegado", 404: "Página no encontrada"}
    return render(
        request, "error.html", status=exc.status_code,
        codigo=exc.status_code, titulo=titulos.get(exc.status_code, "Ocurrió un problema"),
        detalle=exc.detail if exc.status_code != 404 else "La dirección que buscas no existe.",
    )


@app.exception_handler(psycopg2.Error)
async def manejar_bd(request: Request, exc: psycopg2.Error):
    print("Error de base de datos:", exc)
    return render(
        request, "error.html", status=500, codigo=500, titulo="Error de base de datos",
        detalle="No se pudo completar la operación. Intenta de nuevo en un momento.",
    )


# ----------------------------------------------------------------- autenticación
@app.get("/salud")
async def salud():
    return {"estado": "ok"}


@app.get("/login")
async def login_form(request: Request):
    if request.session.get("usuario"):
        return ir("/")
    return render(request, "login.html")


@app.post("/login")
async def login(request: Request):
    form = await request.form()
    verificar_csrf(request, form)
    username = form.get("username", "").strip()
    password = form.get("password", "")
    u = db.consultar(
        "SELECT id, nombre, rol, password_hash FROM usuarios WHERE username = %s AND activo = TRUE",
        (username,), uno=True,
    )
    if not u or not verificar_password(password, u["password_hash"]):
        return render(request, "login.html", status=401, error="Usuario o contraseña incorrectos.",
                      valor_usuario=username)
    request.session.clear()
    request.session["usuario"] = {"id": u["id"], "nombre": u["nombre"], "rol": u["rol"]}
    return ir("/")


@app.post("/logout")
async def logout(request: Request):
    form = await request.form()
    verificar_csrf(request, form)
    request.session.clear()
    return ir("/login")


# --------------------------------------------------------------------- inicio
@app.get("/")
async def inicio(request: Request):
    u = requerir(request)
    resumen = db.consultar(
        "SELECT COUNT(*) AS productos, COALESCE(SUM(precio * existencia), 0) AS valor, "
        "COALESCE(SUM(existencia), 0) AS unidades, "
        "COALESCE(SUM(CASE WHEN existencia <= stock_minimo THEN 1 ELSE 0 END), 0) AS bajo "
        "FROM productos WHERE activo = TRUE", uno=True)
    desde = (date.today() - timedelta(days=7)).isoformat()
    mov = db.consultar(
        "SELECT tipo, COALESCE(SUM(cantidad), 0) AS total FROM movimientos "
        "WHERE fecha >= %s GROUP BY tipo", (desde,))
    semana = {"entrada": 0, "salida": 0}
    for fila in mov:
        semana[fila["tipo"]] = fila["total"]
    bajo = db.consultar(
        "SELECT id, sku, nombre, existencia, stock_minimo FROM productos "
        "WHERE activo = TRUE AND existencia <= stock_minimo ORDER BY existencia, nombre LIMIT 6")
    ultimos = db.consultar(
        "SELECT m.*, p.nombre AS producto, p.sku FROM movimientos m "
        "JOIN productos p ON p.id = m.producto_id ORDER BY m.fecha DESC, m.id DESC LIMIT 6")
    return render(request, "inicio.html", usuario=u, resumen=resumen, semana=semana,
                  bajo=bajo, ultimos=ultimos)


# ------------------------------------------------------------------- categorías
def _categorias():
    return db.consultar(
        "SELECT c.*, COUNT(p.id) AS productos FROM categorias c "
        "LEFT JOIN productos p ON p.categoria_id = c.id GROUP BY c.id, c.nombre, c.descripcion "
        "ORDER BY c.nombre")


@app.get("/categorias")
async def categorias_lista(request: Request):
    u = requerir(request)
    return render(request, "categorias.html", usuario=u, categorias=_categorias(), form={})


@app.post("/categorias")
async def categorias_crear(request: Request):
    u = requerir(request)
    form = await request.form()
    verificar_csrf(request, form)
    nombre = form.get("nombre", "").strip()
    descripcion = form.get("descripcion", "").strip()
    error = None
    if not nombre or len(nombre) > 80:
        error = "El nombre es obligatorio (máximo 80 caracteres)."
    else:
        try:
            db.ejecutar("INSERT INTO categorias (nombre, descripcion) VALUES (%s, %s)",
                        (nombre, descripcion or None))
        except psycopg2.errors.UniqueViolation:
            error = "Ya existe una categoría con ese nombre."
    if error:
        return render(request, "categorias.html", status=400, usuario=u, categorias=_categorias(),
                      form={"nombre": nombre, "descripcion": descripcion}, error=error)
    flash(request, "Categoría registrada correctamente.")
    return ir("/categorias")


@app.get("/categorias/{categoria_id}/editar")
async def categorias_editar_form(request: Request, categoria_id: int):
    u = requerir(request)
    c = db.consultar("SELECT * FROM categorias WHERE id = %s", (categoria_id,), uno=True)
    if not c:
        raise HTTPException(404)
    return render(request, "categoria_editar.html", usuario=u, c=c)


@app.post("/categorias/{categoria_id}/editar")
async def categorias_editar(request: Request, categoria_id: int):
    u = requerir(request)
    form = await request.form()
    verificar_csrf(request, form)
    c = db.consultar("SELECT * FROM categorias WHERE id = %s", (categoria_id,), uno=True)
    if not c:
        raise HTTPException(404)
    nombre = form.get("nombre", "").strip()
    descripcion = form.get("descripcion", "").strip()
    error = None
    if not nombre or len(nombre) > 80:
        error = "El nombre es obligatorio (máximo 80 caracteres)."
    else:
        try:
            db.ejecutar("UPDATE categorias SET nombre = %s, descripcion = %s WHERE id = %s",
                        (nombre, descripcion or None, categoria_id))
        except psycopg2.errors.UniqueViolation:
            error = "Ya existe otra categoría con ese nombre."
    if error:
        c = {"id": categoria_id, "nombre": nombre, "descripcion": descripcion}
        return render(request, "categoria_editar.html", status=400, usuario=u, c=c, error=error)
    flash(request, "Categoría actualizada.")
    return ir("/categorias")


@app.post("/categorias/{categoria_id}/eliminar")
async def categorias_eliminar(request: Request, categoria_id: int):
    requerir(request, admin=True)
    form = await request.form()
    verificar_csrf(request, form)
    try:
        n = db.ejecutar("DELETE FROM categorias WHERE id = %s", (categoria_id,))
        flash(request, "Categoría eliminada." if n else "La categoría no existe.",
              "ok" if n else "error")
    except psycopg2.errors.ForeignKeyViolation:
        flash(request, "No se puede eliminar: la categoría tiene productos asociados.", "error")
    return ir("/categorias")


# -------------------------------------------------------------------- productos
def _validar_producto(form):
    datos = {
        "sku": form.get("sku", "").strip().upper(),
        "nombre": form.get("nombre", "").strip(),
        "descripcion": form.get("descripcion", "").strip(),
        "categoria_id": form.get("categoria_id", "").strip(),
        "precio": form.get("precio", "").strip(),
        "stock_minimo": form.get("stock_minimo", "").strip(),
        "existencia": form.get("existencia", "0").strip() or "0",
        "activo": form.get("activo") == "on",
    }
    errores = []
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9\-_.]{1,29}", datos["sku"]):
        errores.append("El SKU debe tener de 2 a 30 caracteres (letras, números, guion o punto).")
    if not datos["nombre"] or len(datos["nombre"]) > 120:
        errores.append("El nombre es obligatorio (máximo 120 caracteres).")
    precio = decimal(datos["precio"])
    if precio is None:
        errores.append("El precio debe ser un número mayor o igual a 0.")
    minimo = entero(datos["stock_minimo"])
    if minimo is None:
        errores.append("El stock mínimo debe ser un entero mayor o igual a 0.")
    existencia = entero(datos["existencia"])
    if existencia is None:
        errores.append("La existencia inicial debe ser un entero mayor o igual a 0.")
    categoria = None
    if datos["categoria_id"]:
        categoria = entero(datos["categoria_id"], 1)
        if categoria is None or not db.consultar(
                "SELECT id FROM categorias WHERE id = %s", (categoria,), uno=True):
            errores.append("La categoría seleccionada no es válida.")
    return datos, errores, precio, minimo, existencia, categoria


@app.get("/productos")
async def productos_lista(request: Request):
    u = requerir(request)
    q = request.query_params.get("q", "").strip()
    categoria = request.query_params.get("categoria", "").strip()
    estado = request.query_params.get("estado", "activos")
    if estado not in ("activos", "inactivos", "bajo", "todos"):
        estado = "activos"
    cond, params = ["1 = 1"], []
    if q:
        cond.append("(LOWER(p.nombre) LIKE %s OR LOWER(p.sku) LIKE %s)")
        like = f"%{q.lower()}%"
        params += [like, like]
    if entero(categoria, 1):
        cond.append("p.categoria_id = %s")
        params.append(int(categoria))
    if estado == "activos":
        cond.append("p.activo = TRUE")
    elif estado == "inactivos":
        cond.append("p.activo = FALSE")
    elif estado == "bajo":
        cond.append("p.activo = TRUE AND p.existencia <= p.stock_minimo")
    donde = " AND ".join(cond)
    total = db.consultar(f"SELECT COUNT(*) AS n FROM productos p WHERE {donde}", params, uno=True)["n"]
    pagina, paginas, desplazamiento = paginar(total, pagina_actual(request))
    filas = db.consultar(
        "SELECT p.*, c.nombre AS categoria FROM productos p "
        f"LEFT JOIN categorias c ON c.id = p.categoria_id WHERE {donde} "
        "ORDER BY p.nombre LIMIT %s OFFSET %s", params + [POR_PAGINA, desplazamiento])
    return render(request, "productos.html", usuario=u, productos=filas, total=total,
                  categorias=db.consultar("SELECT id, nombre FROM categorias ORDER BY nombre"),
                  q=q, categoria=categoria, estado=estado, pagina=pagina, paginas=paginas,
                  base_qs=qs(q=q, categoria=categoria, estado=estado if estado != "activos" else ""))


@app.get("/productos/nuevo")
async def productos_nuevo_form(request: Request):
    u = requerir(request)
    return render(request, "producto_form.html", usuario=u, modo="nuevo", p={"activo": True,
                  "stock_minimo": 5, "existencia": 0}, categorias=db.consultar(
                      "SELECT id, nombre FROM categorias ORDER BY nombre"))


@app.post("/productos/nuevo")
async def productos_crear(request: Request):
    u = requerir(request)
    form = await request.form()
    verificar_csrf(request, form)
    datos, errores, precio, minimo, existencia, categoria = _validar_producto(form)
    if not errores:
        try:
            with db.conexion() as conn:
                cur = conn.cursor()
                cur.execute(
                    "INSERT INTO productos (sku, nombre, descripcion, categoria_id, precio, "
                    "existencia, stock_minimo, activo) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                    "RETURNING id",
                    (datos["sku"], datos["nombre"], datos["descripcion"] or None, categoria,
                     precio, existencia, minimo, datos["activo"]))
                pid = cur.fetchone()["id"]
                if existencia > 0:
                    cur.execute(
                        "INSERT INTO movimientos (producto_id, usuario_id, tipo, cantidad, motivo) "
                        "VALUES (%s, %s, 'entrada', %s, 'Existencia inicial')",
                        (pid, u["id"], existencia))
            flash(request, "Producto registrado correctamente.")
            return ir(f"/productos/{pid}")
        except psycopg2.errors.UniqueViolation:
            errores.append("Ya existe un producto con ese SKU.")
    return render(request, "producto_form.html", status=400, usuario=u, modo="nuevo", p=datos,
                  errores=errores, categorias=db.consultar(
                      "SELECT id, nombre FROM categorias ORDER BY nombre"))


def _producto_o_404(producto_id):
    p = db.consultar(
        "SELECT p.*, c.nombre AS categoria FROM productos p "
        "LEFT JOIN categorias c ON c.id = p.categoria_id WHERE p.id = %s", (producto_id,), uno=True)
    if not p:
        raise HTTPException(404)
    return p


@app.get("/productos/{producto_id}")
async def producto_detalle(request: Request, producto_id: int):
    u = requerir(request)
    p = _producto_o_404(producto_id)
    movs = db.consultar(
        "SELECT m.*, us.nombre AS usuario FROM movimientos m "
        "LEFT JOIN usuarios us ON us.id = m.usuario_id WHERE m.producto_id = %s "
        "ORDER BY m.fecha DESC, m.id DESC LIMIT 15", (producto_id,))
    return render(request, "producto_detalle.html", usuario=u, p=p, movimientos=movs)


@app.get("/productos/{producto_id}/editar")
async def productos_editar_form(request: Request, producto_id: int):
    u = requerir(request)
    p = _producto_o_404(producto_id)
    return render(request, "producto_form.html", usuario=u, modo="editar", p=p,
                  pid=producto_id, categorias=db.consultar(
                      "SELECT id, nombre FROM categorias ORDER BY nombre"))


@app.post("/productos/{producto_id}/editar")
async def productos_editar(request: Request, producto_id: int):
    u = requerir(request)
    form = await request.form()
    verificar_csrf(request, form)
    actual = _producto_o_404(producto_id)
    datos, errores, precio, minimo, _existencia, categoria = _validar_producto(form)
    datos["existencia"] = actual["existencia"]  # la existencia solo cambia con movimientos
    if not errores:
        try:
            db.ejecutar(
                "UPDATE productos SET sku = %s, nombre = %s, descripcion = %s, categoria_id = %s, "
                "precio = %s, stock_minimo = %s, activo = %s WHERE id = %s",
                (datos["sku"], datos["nombre"], datos["descripcion"] or None, categoria, precio,
                 minimo, datos["activo"], producto_id))
            flash(request, "Producto actualizado correctamente.")
            return ir(f"/productos/{producto_id}")
        except psycopg2.errors.UniqueViolation:
            errores.append("Ya existe otro producto con ese SKU.")
    return render(request, "producto_form.html", status=400, usuario=u, modo="editar", p=datos,
                  pid=producto_id, errores=errores, categorias=db.consultar(
                      "SELECT id, nombre FROM categorias ORDER BY nombre"))


@app.post("/productos/{producto_id}/eliminar")
async def productos_eliminar(request: Request, producto_id: int):
    requerir(request, admin=True)
    form = await request.form()
    verificar_csrf(request, form)
    try:
        n = db.ejecutar("DELETE FROM productos WHERE id = %s", (producto_id,))
        flash(request, "Producto eliminado." if n else "El producto no existe.",
              "ok" if n else "error")
    except psycopg2.errors.ForeignKeyViolation:
        flash(request, "No se puede eliminar: el producto tiene movimientos. "
                       "Desactívalo desde la edición para conservar el historial.", "error")
        return ir(f"/productos/{producto_id}")
    return ir("/productos")


# ------------------------------------------------------------------ movimientos
def _productos_activos():
    return db.consultar(
        "SELECT id, sku, nombre, existencia FROM productos WHERE activo = TRUE ORDER BY nombre")


@app.get("/movimientos")
async def movimientos_lista(request: Request):
    u = requerir(request)
    tipo = request.query_params.get("tipo", "")
    producto = request.query_params.get("producto", "")
    cond, params = ["1 = 1"], []
    if tipo in ("entrada", "salida"):
        cond.append("m.tipo = %s")
        params.append(tipo)
    else:
        tipo = ""
    if entero(producto, 1):
        cond.append("m.producto_id = %s")
        params.append(int(producto))
    donde = " AND ".join(cond)
    total = db.consultar(f"SELECT COUNT(*) AS n FROM movimientos m WHERE {donde}", params, uno=True)["n"]
    pagina, paginas, desplazamiento = paginar(total, pagina_actual(request))
    filas = db.consultar(
        "SELECT m.*, p.nombre AS producto, p.sku, us.nombre AS usuario FROM movimientos m "
        "JOIN productos p ON p.id = m.producto_id LEFT JOIN usuarios us ON us.id = m.usuario_id "
        f"WHERE {donde} ORDER BY m.fecha DESC, m.id DESC LIMIT %s OFFSET %s",
        params + [POR_PAGINA, desplazamiento])
    return render(request, "movimientos.html", usuario=u, movimientos=filas, total=total,
                  productos=db.consultar("SELECT id, sku, nombre FROM productos ORDER BY nombre"),
                  tipo=tipo, producto=producto, pagina=pagina, paginas=paginas,
                  base_qs=qs(tipo=tipo, producto=producto))


@app.get("/movimientos/nuevo")
async def movimiento_nuevo_form(request: Request):
    u = requerir(request)
    pre = entero(request.query_params.get("producto", ""), 1)
    tipo = request.query_params.get("tipo", "entrada")
    return render(request, "movimiento_form.html", usuario=u, productos=_productos_activos(),
                  m={"producto_id": pre, "tipo": tipo if tipo in ("entrada", "salida") else "entrada"})


@app.post("/movimientos/nuevo")
async def movimiento_crear(request: Request):
    u = requerir(request)
    form = await request.form()
    verificar_csrf(request, form)
    m = {"producto_id": entero(form.get("producto_id"), 1), "tipo": form.get("tipo", ""),
         "cantidad": form.get("cantidad", "").strip(), "motivo": form.get("motivo", "").strip()}
    errores = []
    cantidad = entero(m["cantidad"], 1)
    if not m["producto_id"]:
        errores.append("Selecciona un producto.")
    if m["tipo"] not in ("entrada", "salida"):
        errores.append("Selecciona el tipo de movimiento.")
    if cantidad is None or cantidad > 1_000_000:
        errores.append("La cantidad debe ser un entero mayor a 0.")
    if len(m["motivo"]) > 200:
        errores.append("El motivo no puede superar 200 caracteres.")
    if not errores:
        nueva = db.registrar_movimiento(m["producto_id"], u["id"], m["tipo"], cantidad,
                                        m["motivo"] or None)
        if nueva is None:
            errores.append("No se pudo registrar: el producto no existe, está inactivo o la "
                           "salida es mayor a la existencia disponible.")
        else:
            flash(request, f"Movimiento registrado. Nueva existencia: {nueva} unidades.")
            return ir(f"/productos/{m['producto_id']}")
    return render(request, "movimiento_form.html", status=400, usuario=u,
                  productos=_productos_activos(), m=m, errores=errores)


# ---------------------------------------------------------------------- reportes
def _rango(request: Request):
    hoy = date.today()
    def leer(clave, defecto):
        try:
            return datetime.strptime(request.query_params.get(clave, ""), "%Y-%m-%d").date()
        except ValueError:
            return defecto
    desde = leer("desde", hoy - timedelta(days=30))
    hasta = leer("hasta", hoy)
    if desde > hasta:
        desde, hasta = hasta, desde
    return desde, hasta


@app.get("/reportes")
async def reportes(request: Request):
    u = requerir(request)
    desde, hasta = _rango(request)
    fin = (hasta + timedelta(days=1)).isoformat()
    inventario = db.consultar(
        "SELECT p.sku, p.nombre, c.nombre AS categoria, p.existencia, p.precio, "
        "(p.existencia * p.precio) AS valor FROM productos p "
        "LEFT JOIN categorias c ON c.id = p.categoria_id WHERE p.activo = TRUE ORDER BY p.nombre")
    valor_total = sum(float(f["valor"]) for f in inventario)
    bajo = [f for f in db.consultar(
        "SELECT sku, nombre, existencia, stock_minimo FROM productos "
        "WHERE activo = TRUE AND existencia <= stock_minimo ORDER BY existencia, nombre")]
    totales = {"entrada": 0, "salida": 0}
    for f in db.consultar(
            "SELECT tipo, SUM(cantidad) AS total FROM movimientos WHERE fecha >= %s AND fecha < %s "
            "GROUP BY tipo", (desde.isoformat(), fin)):
        totales[f["tipo"]] = f["total"]
    top = db.consultar(
        "SELECT p.sku, p.nombre, SUM(m.cantidad) AS total FROM movimientos m "
        "JOIN productos p ON p.id = m.producto_id WHERE m.tipo = 'salida' AND m.fecha >= %s "
        "AND m.fecha < %s GROUP BY p.id, p.sku, p.nombre ORDER BY total DESC, p.nombre LIMIT 5",
        (desde.isoformat(), fin))
    movs = db.consultar(
        "SELECT m.fecha, m.tipo, m.cantidad, m.motivo, p.sku, p.nombre AS producto "
        "FROM movimientos m JOIN productos p ON p.id = m.producto_id "
        "WHERE m.fecha >= %s AND m.fecha < %s ORDER BY m.fecha DESC, m.id DESC LIMIT 50",
        (desde.isoformat(), fin))
    return render(request, "reportes.html", usuario=u, inventario=inventario,
                  valor_total=valor_total, bajo=bajo, totales=totales, top=top, movs=movs,
                  desde=desde.isoformat(), hasta=hasta.isoformat())


def _csv(nombre: str, encabezados, filas) -> Response:
    salida = io.StringIO()
    escritor = csv.writer(salida)
    escritor.writerow(encabezados)
    escritor.writerows(filas)
    return Response("﻿" + salida.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{nombre}"'})


@app.get("/reportes/inventario.csv")
async def csv_inventario(request: Request):
    requerir(request)
    f = db.consultar(
        "SELECT p.sku, p.nombre, c.nombre AS categoria, p.existencia, p.stock_minimo, p.precio, "
        "(p.existencia * p.precio) AS valor FROM productos p "
        "LEFT JOIN categorias c ON c.id = p.categoria_id WHERE p.activo = TRUE ORDER BY p.nombre")
    return _csv("inventario.csv",
                ["SKU", "Producto", "Categoría", "Existencia", "Stock mínimo", "Precio", "Valor"],
                [[r["sku"], r["nombre"], r["categoria"] or "", r["existencia"], r["stock_minimo"],
                  f"{float(r['precio']):.2f}", f"{float(r['valor']):.2f}"] for r in f])


@app.get("/reportes/movimientos.csv")
async def csv_movimientos(request: Request):
    requerir(request)
    desde, hasta = _rango(request)
    fin = (hasta + timedelta(days=1)).isoformat()
    f = db.consultar(
        "SELECT m.fecha, p.sku, p.nombre AS producto, m.tipo, m.cantidad, m.motivo, "
        "us.nombre AS usuario FROM movimientos m JOIN productos p ON p.id = m.producto_id "
        "LEFT JOIN usuarios us ON us.id = m.usuario_id WHERE m.fecha >= %s AND m.fecha < %s "
        "ORDER BY m.fecha, m.id", (desde.isoformat(), fin))
    return _csv(f"movimientos_{desde}_{hasta}.csv",
                ["Fecha", "SKU", "Producto", "Tipo", "Cantidad", "Motivo", "Usuario"],
                [[filtro_fecha(r["fecha"]), r["sku"], r["producto"], r["tipo"], r["cantidad"],
                  r["motivo"] or "", r["usuario"] or ""] for r in f])


# --------------------------------------------------------------------- usuarios
@app.get("/usuarios")
async def usuarios_lista(request: Request):
    u = requerir(request, admin=True)
    return render(request, "usuarios.html", usuario=u, form={}, usuarios=db.consultar(
        "SELECT id, nombre, username, rol, activo, creado_en FROM usuarios ORDER BY id"))


@app.post("/usuarios")
async def usuarios_crear(request: Request):
    u = requerir(request, admin=True)
    form = await request.form()
    verificar_csrf(request, form)
    f = {"nombre": form.get("nombre", "").strip(), "username": form.get("username", "").strip().lower(),
         "rol": form.get("rol", "operador")}
    password = form.get("password", "")
    errores = []
    if not f["nombre"] or len(f["nombre"]) > 100:
        errores.append("El nombre es obligatorio (máximo 100 caracteres).")
    if not re.fullmatch(r"[a-z0-9_.]{3,50}", f["username"]):
        errores.append("El usuario debe tener de 3 a 50 caracteres: minúsculas, números, punto o guion bajo.")
    if len(password) < 8:
        errores.append("La contraseña debe tener al menos 8 caracteres.")
    if f["rol"] not in ("admin", "operador"):
        errores.append("Rol no válido.")
    if not errores:
        try:
            db.ejecutar("INSERT INTO usuarios (nombre, username, password_hash, rol) "
                        "VALUES (%s, %s, %s, %s)",
                        (f["nombre"], f["username"], hashear_password(password), f["rol"]))
            flash(request, "Usuario creado correctamente.")
            return ir("/usuarios")
        except psycopg2.errors.UniqueViolation:
            errores.append("Ese nombre de usuario ya existe.")
    return render(request, "usuarios.html", status=400, usuario=u, form=f, errores=errores,
                  usuarios=db.consultar("SELECT id, nombre, username, rol, activo, creado_en "
                                        "FROM usuarios ORDER BY id"))


@app.post("/usuarios/{usuario_id}/estado")
async def usuarios_estado(request: Request, usuario_id: int):
    u = requerir(request, admin=True)
    form = await request.form()
    verificar_csrf(request, form)
    if usuario_id == u["id"]:
        flash(request, "No puedes desactivar tu propia cuenta.", "error")
    else:
        db.ejecutar("UPDATE usuarios SET activo = NOT activo WHERE id = %s", (usuario_id,))
        flash(request, "Estado del usuario actualizado.")
    return ir("/usuarios")


# -------------------------------------------------------------- API JSON (extra)
@app.get("/api/productos")
async def api_productos(request: Request):
    if not request.session.get("usuario"):
        return JSONResponse({"detail": "No autenticado"}, status_code=401)
    filas = db.consultar(
        "SELECT p.id, p.sku, p.nombre, c.nombre AS categoria, p.precio, p.existencia, "
        "p.stock_minimo FROM productos p LEFT JOIN categorias c ON c.id = p.categoria_id "
        "WHERE p.activo = TRUE ORDER BY p.id")
    for f in filas:
        f["precio"] = float(f["precio"])
    return filas
