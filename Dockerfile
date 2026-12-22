FROM node:22-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-pip git ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --break-system-packages --no-cache-dir \
      ytmusicapi yt-dlp bgutil-ytdlp-pot-provider PySocks sockshandler
RUN git clone --single-branch --branch 2.0.2 --depth 1 \
      https://github.com/Brainicism/bgutil-ytdlp-pot-provider.git /opt/bgutil \
    && cd /opt/bgutil/server && npm ci && npx tsc
RUN curl -fsSL -o /tmp/mihomo.gz https://github.com/MetaCubeX/mihomo/releases/download/v1.19.35/mihomo-linux-amd64-v1.19.35.gz \
    && gzip -d /tmp/mihomo.gz && mv /tmp/mihomo /usr/local/bin/mihomo && chmod +x /usr/local/bin/mihomo \
    && git clone --depth 1 https://github.com/erick-hj010/vpngate-auto-sub.git /opt/vgas
COPY app.py start.sh ./
ENV PORT=6969
EXPOSE 6969
ENV USE_VPNGATE=1
CMD ["sh", "start.sh"]
