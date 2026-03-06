# Multi-stage build for production-ready Self-Healing Docker AI Agent

FROM python:3.11-slim as builder

# Install build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# Create virtual environment
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Copy requirements and install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# Final stage
FROM python:3.11-slim

# Install runtime dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Copy virtual environment from builder
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Create non-root user
RUN useradd -m -u 1000 temporal && \
    mkdir -p /app && \
    chown -R temporal:temporal /app

# Set working directory
WORKDIR /app

# Copy application code
COPY --chown=temporal:temporal worker.py .
COPY --chown=temporal:temporal workflow.py .
COPY --chown=temporal:temporal activity.py .
COPY --chown=temporal:temporal starter.py .

# Switch to non-root user
USER temporal

# Environment variables
ENV PYTHONUNBUFFERED=1
ENV TEMPORAL_HOST=localhost:7233
ENV TEMPORAL_NAMESPACE=default
ENV TASK_QUEUE=self-healing-docker-queue

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD python -c "import sys; sys.exit(0)"

# Run the worker
CMD ["python", "worker.py"]
