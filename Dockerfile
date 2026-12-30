FROM python:3.13-alpine
RUN apk add --no-cache ffmpeg
RUN pip install --no-cache-dir --no-compile pillow==13.0.0
WORKDIR /app
COPY shoebox ./shoebox
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SHOEBOX_EXPORTS=/exports SHOEBOX_DATA=/data
USER 99:100
EXPOSE 8080
VOLUME /data
HEALTHCHECK --start-period=20s CMD wget -qO- http://127.0.0.1:${SHOEBOX_PORT:-8080}/healthz || exit 1
CMD ["python", "-m", "shoebox"]
