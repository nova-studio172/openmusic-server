FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir ytmusicapi
COPY app.py .
ENV PORT=6969
EXPOSE 6969
CMD ["python", "app.py"]
