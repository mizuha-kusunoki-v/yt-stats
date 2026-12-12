FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MPLCONFIGDIR=/tmp/mpl

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

# ホストの一般ユーザー(通常 uid 1000)に合わせて、./data に書き込めるようにする
USER 1000:1000

CMD ["python", "-m", "app.bot"]
