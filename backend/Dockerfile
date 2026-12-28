# ==========================================
# SIGVER - Backend Dockerfile
# ==========================================
FROM python:3.12-slim

# Variables de entorno
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# Dependencias del sistema: solo lo que se usa al ejecutar.
# Sin compiladores ni paquetes -dev: todas las dependencias de Python llegan
# precompiladas (psycopg[binary], Pillow, WeasyPrint...), así la imagen pesa
# bastante menos. Si algún día un paquete de requirements.txt no trae versión
# precompilada para Python 3.12, pip va a fallar pidiendo un compilador: en ese
# caso, agregar build-essential (y el -dev que pida) solo mientras se instala.
# - postgresql-client: pg_isready en entrypoint.sh
# - gdal-bin: trae las librerías GDAL, PROJ y GEOS que usa GeoDjango
# - binutils: GeoDjango lo usa para ubicar esas librerías
# - pango/harfbuzz/cairo: WeasyPrint (actas PDF)
# - curl: para revisar el servicio desde dentro del contenedor
RUN apt-get update && apt-get install -y --no-install-recommends \
    postgresql-client \
    gdal-bin \
    binutils \
    libpango-1.0-0 \
    libpangoft2-1.0-0 \
    libharfbuzz0b \
    libcairo2 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Directorio de trabajo
WORKDIR /app

# Copiar requirements e instalar
COPY requirements.txt .
# --only-binary: si un paquete no trae versión precompilada, falla con un
# mensaje claro en lugar de intentar compilarlo sin compilador
RUN pip install --upgrade pip && pip install --only-binary :all: -r requirements.txt

# Copiar el proyecto
COPY . .

# Permisos del entrypoint
RUN chmod +x /app/entrypoint.sh 2>/dev/null || true

# Exponer el puerto
EXPOSE 8000

# Comando por defecto
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3"]