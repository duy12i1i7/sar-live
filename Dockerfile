FROM node:22-bookworm-slim AS ui
WORKDIR /ui
COPY dashboard/package*.json ./
RUN npm ci --no-audit
COPY dashboard/ ./
RUN npm run build

FROM nvidia/cuda:12.8.1-cudnn-runtime-ubuntu24.04
RUN apt-get update && apt-get install -y --no-install-recommends python3-venv ca-certificates libgomp1 && rm -rf /var/lib/apt/lists/*
WORKDIR /srv
ENV PATH="/venv/bin:$PATH" PYTHONUNBUFFERED=1 NVIDIA_DRIVER_CAPABILITIES=compute,utility,video
COPY requirements.txt .
RUN python3 -m venv /venv && pip install --no-cache-dir -r requirements.txt
ADD --checksum=sha256:1561cd57674e2f956e42f68944423903a3aaf456d94370e6e7a0de069354647f https://raw.githubusercontent.com/duy12i1i7/sar-windows/8f86e7e338d5962cb6b5276c2854d2fc6971d521/yolo26n.onnx /srv/yolo26n.onnx
RUN chmod 644 yolo26n.onnx
COPY --from=ui /ui/dist dashboard/dist
COPY engine.py server.py media.py ./
USER 1000
CMD ["python","server.py"]
