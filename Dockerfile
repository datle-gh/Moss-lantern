FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && groupadd --gid 10001 scraper \
    && useradd --uid 10001 --gid scraper --no-create-home scraper \
    && mkdir /app/data \
    && chown scraper:scraper /app/data

COPY pipeline/*.py ./pipeline/

USER scraper

ENTRYPOINT ["python", "-m", "pipeline.main", "--auto-upload"]
CMD ["--limit", "30", "--article", "360051014713"]
