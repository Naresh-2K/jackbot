FROM python:3.11-slim

WORKDIR /app

CMD ["python", "-c", "import time; print('Container started successfully', flush=True); time.sleep(3600)"]
