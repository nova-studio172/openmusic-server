FROM node:22-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-pip git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --break-system-packages --no-cache-dir \
      ytmusicapi yt-dlp bgutil-ytdlp-pot-provider
RUN git clone --single-branch --branch 2.0.2 --depth 1 \
      https://github.com/Brainicism/bgutil-ytdlp-pot-provider.git /opt/bgutil \
    && cd /opt/bgutil/server && npm ci && npx tsc
COPY app.py .
ENV PORT=6969
EXPOSE 6969
CMD ["sh", "-c", "node /opt/bgutil/server/build/main.js & exec python3 app.py"]
