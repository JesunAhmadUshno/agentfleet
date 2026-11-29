# AgentFleet service image (v4).
# Stdlib-only package: the slim base is the whole dependency list.
FROM python:3.12-slim

RUN useradd --create-home --uid 10001 agentfleet
WORKDIR /app
COPY agentfleet/ ./agentfleet/
COPY serve.py ./serve.py

RUN mkdir -p /data && chown agentfleet:agentfleet /data
USER agentfleet

EXPOSE 8765
ENTRYPOINT ["python3", "serve.py", "--host", "0.0.0.0", "--port", "8765", "--store-dir", "/data"]
