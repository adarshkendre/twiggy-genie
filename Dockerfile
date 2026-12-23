FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8000
WORKDIR /srv/twiggy
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home twiggy
COPY app app
COPY scripts scripts
COPY templates templates
COPY static static
COPY data data
COPY alembic alembic
COPY alembic.ini .
USER twiggy
EXPOSE 8000
CMD ["sh","-ec","alembic upgrade head && python -m scripts.seed && exec uvicorn app.main:app --host 0.0.0.0 --port $PORT"]
