# SkinPulse (CS2 Skin Market Analytics): ön yüz + API tek konteynerde.
# Render, Koyeb, Fly.io veya herhangi bir Docker sunucusunda çalışır.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CS2_PUBLIC_MODE=1 \
    MALLOC_ARENA_MAX=2 \
    PORT=8000

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Dosyalar burada sıkıştırılır; ilk ziyaretçi beklemez.
RUN python tools/hazirla.py

# Root olmayan kullanıcı; veritabanı /app altında oluşur.
RUN useradd --create-home appuser && chown -R appuser /app
USER appuser

EXPOSE 8000
# exec: kapanma sinyali doğrudan uygulamaya ulaşsın (son fiyat kayıtları kapanırken yazılır).
CMD ["sh", "-c", "exec uvicorn main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
