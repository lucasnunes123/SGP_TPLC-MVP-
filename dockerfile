FROM python:3.13-slim

# Impede que o Python gere arquivos .pyc e permite logs em tempo real
ENV PYTHONDONTWRITEBYTECODE 1
ENV PYTHONUNBUFFERED 1

WORKDIR /app

# Instala o Poetry no container
RUN pip install poetry

# Copia apenas os arquivos de dependências primeiro (otimiza o cache do Docker)
COPY pyproject.toml poetry.lock /app/

# Instala as dependências sem criar ambiente virtual dentro do container
RUN poetry config virtualenvs.create false && poetry install --only main --no-root --no-interaction --no-ansi

COPY . /app/

# Produção/teste (Render, Koyeb...): aplica migrations, coleta estáticos e sobe o gunicorn.
# O docker-compose local sobrescreve isto com o runserver.
CMD python manage.py migrate --noinput && \
    python manage.py collectstatic --noinput && \
    gunicorn config.wsgi:application --bind 0.0.0.0:${PORT:-8000} --workers 2 --timeout 120
