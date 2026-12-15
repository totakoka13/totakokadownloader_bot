FROM mcr.microsoft.com/playwright/python:v1.49.0-jammy
WORKDIR /app
COPY requitementssts.txt .
RUN pip install --no-cache-dir -r requitementssts.txt
COPY . .
CMD ["python", "sts_test.py"]
