FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY alembic.ini .
COPY db db
COPY slotpilot slotpilot
USER 10001
CMD ["python","-m","uvicorn","slotpilot.api:app","--host","0.0.0.0","--port","8000"]

FROM runtime AS tests
USER root
COPY requirements-test.txt .
RUN python -m pip install --no-cache-dir -r requirements-test.txt
COPY tests tests
USER 10001
CMD ["sh","-ec","python -m alembic upgrade head && python -m pytest -p no:cacheprovider -q"]

FROM runtime AS gateway
COPY deploy/*.py deploy/
COPY deploy/web/ deploy/web/
COPY deploy/fixtures/ deploy/fixtures/
COPY database/grants.sql database/
CMD ["python","-m","deploy.entrypoint"]
