FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY estilo ./estilo
COPY web/site ./web/site
ENV TZ=Europe/Madrid
EXPOSE 8000
# Railway y otros proveedores indican el puerto en $PORT
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
