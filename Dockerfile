FROM python:3.11-slim

WORKDIR /app

# Install Python dependencies first for faster layer caching
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy main.py, scanner.py, and any supporting modules
COPY . .

# Unbuffered stdout/stderr so Logs show live status and Telegram/Fyers errors
ENV PYTHONUNBUFFERED=1
ENV TZ=Asia/Kolkata

CMD ["python3", "main.py"]
