FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    NORMAL_CPU_MILLICORES=97 \
    BOOST_CPU_MILLICORES=125 \
    PERIOD_SECONDS=1.0 \
    REPORT_EVERY_SECONDS=10

WORKDIR /app
COPY --chown=10001:10001 app.py /app/app.py
RUN mkdir -p /tmp/beek-cpu && chown 10001:10001 /tmp/beek-cpu

USER 10001:10001
CMD ["python", "-u", "/app/app.py", "run"]
