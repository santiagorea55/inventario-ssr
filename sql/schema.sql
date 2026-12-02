-- Esquema de la base de datos del Sistema de Inventario (PostgreSQL)

CREATE TABLE IF NOT EXISTS usuarios (
    id            SERIAL PRIMARY KEY,
    nombre        VARCHAR(100) NOT NULL,
    username      VARCHAR(50)  NOT NULL UNIQUE,
    password_hash TEXT         NOT NULL,
    rol           VARCHAR(20)  NOT NULL DEFAULT 'operador'
                  CHECK (rol IN ('admin', 'operador')),
    activo        BOOLEAN      NOT NULL DEFAULT TRUE,
    creado_en     TIMESTAMP    NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS categorias (
    id          SERIAL PRIMARY KEY,
    nombre      VARCHAR(80) NOT NULL UNIQUE,
    descripcion TEXT
);

CREATE TABLE IF NOT EXISTS productos (
    id           SERIAL PRIMARY KEY,
    sku          VARCHAR(30)   NOT NULL UNIQUE,
    nombre       VARCHAR(120)  NOT NULL,
    descripcion  TEXT,
    categoria_id INTEGER REFERENCES categorias(id) ON DELETE RESTRICT,
    precio       NUMERIC(10,2) NOT NULL CHECK (precio >= 0),
    existencia   INTEGER       NOT NULL DEFAULT 0 CHECK (existencia >= 0),
    stock_minimo INTEGER       NOT NULL DEFAULT 5 CHECK (stock_minimo >= 0),
    activo       BOOLEAN       NOT NULL DEFAULT TRUE,
    creado_en    TIMESTAMP     NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS movimientos (
    id          SERIAL PRIMARY KEY,
    producto_id INTEGER NOT NULL REFERENCES productos(id) ON DELETE RESTRICT,
    usuario_id  INTEGER REFERENCES usuarios(id) ON DELETE SET NULL,
    tipo        VARCHAR(10) NOT NULL CHECK (tipo IN ('entrada', 'salida')),
    cantidad    INTEGER     NOT NULL CHECK (cantidad > 0),
    motivo      VARCHAR(200),
    fecha       TIMESTAMP   NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_productos_categoria ON productos(categoria_id);
CREATE INDEX IF NOT EXISTS idx_movimientos_producto ON movimientos(producto_id);
CREATE INDEX IF NOT EXISTS idx_movimientos_fecha ON movimientos(fecha);
