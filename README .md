# Self-Healing Docker AI Agent with Temporal.io

A production-ready self-healing Docker monitoring system built with Python and Temporal.io. This agent continuously monitors Docker containers and automatically restarts them when they become unhealthy, with intelligent backoff logic to prevent restart loops.

## 🌟 Features

- **Continuous Health Monitoring**: Polls container health at configurable intervals
- **Intelligent Auto-Restart**: Automatically restarts unhealthy containers
- **Backoff Logic**: Prevents infinite restart loops with exponential backoff
- **Crash Detection**: Tracks restart frequency (default: max 3 restarts in 5 minutes)
- **Production Ready**: Built with Temporal.io for reliability and fault tolerance
- **Observable**: Supports queries and signals for runtime introspection
- **Scalable**: Monitor multiple containers simultaneously
- **Configurable**: Extensive configuration options for different use cases

## 📋 Prerequisites

- Python 3.8+
- Docker Engine (with access to Docker socket)
- Temporal Server (local or cloud)

## 🚀 Quick Start

### 1. Install Dependencies

```bash
pip install -r requirements.txt
```

### 2. Start Temporal Server

For local development, use Temporal CLI:

```bash
# Install Temporal CLI
brew install temporal  # macOS
# or download from https://github.com/temporalio/cli

# Start local Temporal server
temporal server start-dev
```

### 3. Start the Worker

```bash
python worker.py
```

The worker will connect to Temporal and wait for workflow tasks.

### 4. Start Monitoring a Container

In a separate terminal:

```bash
python starter.py
```

Or programmatically:

```python
import asyncio
from starter import start_self_healing_workflow
from workflows import WorkflowConfig

async def monitor_container():
    config = WorkflowConfig(
        health_check_interval_seconds=30,
        max_restarts_in_window=3,
        restart_window_minutes=5,
    )
    
    workflow_id = await start_self_healing_workflow(
        container_id="my-app-container",
        config=config
    )
    print(f"Started monitoring: {workflow_id}")

asyncio.run(monitor_container())
```

## 📁 Project Structure

```
.
├── worker.py           # Temporal worker that executes workflows
├── workflow.py         # Self-healing workflow with polling and backoff logic
├── activity.py         # Docker operations (health check, restart, etc.)
├── starter.py          # Utilities to start and manage workflows
├── requirements.txt    # Python dependencies
└── README.md          # This file
```

## 🔧 Configuration

### WorkflowConfig Parameters

```python
@dataclass
class WorkflowConfig:
    # How often to check container health (seconds)
    health_check_interval_seconds: int = 30
    
    # Maximum restarts allowed in the time window
    max_restarts_in_window: int = 3
    
    # Time window for counting restarts (minutes)
    restart_window_minutes: int = 5
    
    # Exponential backoff multiplier
    backoff_multiplier: float = 2.0
    
    # Maximum backoff period (seconds)
    max_backoff_seconds: int = 300  # 5 minutes
    
    # Activity timeout (seconds)
    activity_start_to_close_timeout_seconds: int = 60
```

### Worker Configuration

```python
config = WorkerConfig(
    temporal_host="localhost:7233",      # Temporal server address
    namespace="default",                  # Temporal namespace
    task_queue="self-healing-docker-queue",  # Task queue name
    max_concurrent_activities=10,         # Max parallel activities
    max_concurrent_workflows=100,         # Max parallel workflows
)
```

## 🔍 Monitoring & Queries

### Query Workflow Status

```python
from starter import query_workflow_status

status = await query_workflow_status("self-heal-my-container")
print(f"Total restarts: {status['restart_count']}")
print(f"In backoff: {status['backoff_status']['is_in_backoff']}")
```

### Reset Backoff (Manual Override)

```python
from starter import send_reset_signal

await send_reset_signal("self-heal-my-container")
```

### Cancel Monitoring

```python
from starter import cancel_workflow

await cancel_workflow("self-heal-my-container")
```

## 🧠 How It Works

### Health Monitoring Flow

1. **Continuous Polling**: Every N seconds (default: 30), the workflow checks container health
2. **Health Assessment**: Activities check:
   - Container running status
   - Docker health check status (if configured)
   - Exit codes and OOM kills
   - Restart counts

3. **Auto-Restart Decision**:
   - If unhealthy AND within restart limits → Restart container
   - If unhealthy AND exceeds restart limits → Enter backoff period

4. **Backoff Logic**:
   - First backoff: 30 seconds (health check interval)
   - Exponential increase: 30s → 60s → 120s → 240s → 300s (max)
   - Prevents infinite restart loops

### Architecture

```
┌─────────────────┐
│  Temporal       │
│  Server         │
└────────┬────────┘
         │
         │ Workflow Tasks
         │
┌────────▼────────┐
│  Worker         │
│  (worker.py)    │
└────────┬────────┘
         │
         │ Executes
         │
┌────────▼──────────────────────┐
│  SelfHealingWorkflow          │
│  - Health polling loop        │
│  - Backoff logic              │
│  - Restart orchestration      │
└────────┬──────────────────────┘
         │
         │ Calls Activities
         │
┌────────▼──────────────────────┐
│  Docker Activities            │
│  - check_container_health()   │
│  - restart_container()        │
│  - get_container_info()       │
│  - notify_failure()           │
└───────────────────────────────┘
         │
         │ Docker API
         │
┌────────▼────────┐
│  Docker Engine  │
│  Containers     │
└─────────────────┘
```

## 🎯 Use Cases

### Monitor Critical Services

```python
# Monitor multiple critical containers
containers = [
    "production-api",
    "production-web",
    "production-worker",
    "production-redis",
]

workflow_ids = await start_multiple_containers(
    container_ids=containers,
    config=WorkflowConfig(
        health_check_interval_seconds=10,  # More frequent checks
        max_restarts_in_window=5,          # Allow more restarts
    )
)
```

### Development Environment

```python
# Relaxed settings for development
config = WorkflowConfig(
    health_check_interval_seconds=60,     # Less frequent
    max_restarts_in_window=10,            # More tolerant
    restart_window_minutes=10,
)
```

### High-Availability Production

```python
# Strict settings for production
config = WorkflowConfig(
    health_check_interval_seconds=15,     # Very frequent
    max_restarts_in_window=2,             # Low tolerance
    restart_window_minutes=3,
    max_backoff_seconds=600,              # 10 min max backoff
)
```

## 🔔 Notifications

The `notify_failure()` activity is a placeholder that can be extended to send alerts:

```python
@activity.defn
async def notify_failure(notification_data: Dict[str, Any]) -> None:
    # Example: Send to Slack
    webhook_url = os.getenv("SLACK_WEBHOOK_URL")
    requests.post(webhook_url, json={"text": message})
    
    # Example: Send email
    # send_email(to="ops@company.com", subject="Container Alert", body=message)
    
    # Example: PagerDuty
    # pagerduty_client.create_incident(...)
```

## 🧪 Testing

### Test Container Health Check

```python
import asyncio
from activity import check_container_health

async def test():
    status = await check_container_health("test-container")
    print(f"Healthy: {status.is_healthy}")
    print(f"Reason: {status.reason}")

asyncio.run(test())
```

### Test Container Restart

```python
from activity import restart_container

async def test():
    result = await restart_container("test-container")
    print(f"Success: {result.success}")

asyncio.run(test())
```

## 🔒 Security Considerations

1. **Docker Socket Access**: The worker needs access to Docker socket
   - In production, use proper authentication and authorization
   - Consider using Docker API over TCP with TLS

2. **Temporal Access**: Use proper authentication for Temporal
   ```python
   client = await Client.connect(
       "temporal.company.com:7233",
       namespace="production",
       tls=TLSConfig(
           client_cert=cert,
           client_private_key=key,
       )
   )
   ```

3. **Container Permissions**: Ensure worker has minimal required permissions

## 📊 Production Deployment

### Docker Compose Example

```yaml
version: '3.8'
services:
  self-healing-worker:
    build: .
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
    environment:
      - TEMPORAL_HOST=temporal:7233
      - TEMPORAL_NAMESPACE=production
    restart: unless-stopped
    depends_on:
      - temporal
```

### Kubernetes Deployment

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: self-healing-worker
spec:
  replicas: 3
  template:
    spec:
      containers:
      - name: worker
        image: self-healing-agent:latest
        env:
        - name: TEMPORAL_HOST
          value: "temporal.temporal-system:7233"
        volumeMounts:
        - name: docker-sock
          mountPath: /var/run/docker.sock
      volumes:
      - name: docker-sock
        hostPath:
          path: /var/run/docker.sock
```

## 🐛 Troubleshooting

### Worker Can't Connect to Docker

```bash
# Check Docker socket permissions
ls -la /var/run/docker.sock

# Add user to docker group
sudo usermod -aG docker $USER

# Restart Docker daemon
sudo systemctl restart docker
```

### Temporal Connection Issues

```bash
# Check Temporal server is running
temporal server status

# Test connection
temporal workflow list
```

### Containers Not Restarting

- Check worker logs for errors
- Verify container exists: `docker ps -a`
- Check backoff status with queries
- Verify Docker socket access

## 📚 Additional Resources

- [Temporal.io Documentation](https://docs.temporal.io/)
- [Docker SDK for Python](https://docker-py.readthedocs.io/)
- [Temporal Python SDK](https://github.com/temporalio/sdk-python)

## 🤝 Contributing

This is a production template. Customize for your needs:

1. Add notification integrations (Slack, PagerDuty, etc.)
2. Implement custom health check logic
3. Add metrics and observability
4. Extend with ML-based anomaly detection

## 📄 License

MIT License - Feel free to use and modify for your needs.

## 🎓 Best Practices Implemented

✅ **Temporal Best Practices**:
- Workflows are deterministic
- Activities are idempotent
- Proper retry policies
- Heartbeats for long-running activities
- Queries and signals for observability

✅ **Production Ready**:
- Comprehensive error handling
- Structured logging
- Configuration management
- Resource cleanup
- Backoff and circuit breaking

✅ **Docker Best Practices**:
- Connection pooling
- Graceful restarts with fallback
- Health check validation
- Resource monitoring

---

**Built with ❤️ using Temporal.io and Python**
