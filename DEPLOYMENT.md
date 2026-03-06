# Production Deployment Guide

This guide covers deploying the Self-Healing Docker AI Agent in production environments.

## 🎯 Pre-Deployment Checklist

- [ ] Temporal cluster is running and accessible
- [ ] Docker Engine is installed on worker nodes
- [ ] Network connectivity between workers and Temporal
- [ ] Monitoring and alerting configured
- [ ] Security policies reviewed and implemented
- [ ] Backup and disaster recovery plan in place

## 🏗️ Architecture Options

### Option 1: Standalone Docker Compose (Small Scale)

Best for: 1-10 containers, single host, development/staging

```bash
# Clone repository
git clone <your-repo>
cd self-healing-agent

# Configure environment
cp .env.example .env
nano .env  # Edit configuration

# Start all services
docker-compose up -d

# Check logs
docker-compose logs -f self-healing-worker

# Access Temporal UI
open http://localhost:8080
```

**Pros:**
- Simple setup
- Easy to manage
- Good for testing

**Cons:**
- Single point of failure
- Limited scalability
- Not suitable for production at scale

---

### Option 2: Kubernetes (Production Scale)

Best for: 10+ containers, multi-host, high availability

#### Prerequisites

```bash
# Install kubectl
curl -LO "https://dl.k8s.io/release/$(curl -L -s https://dl.k8s.io/release/stable.txt)/bin/linux/amd64/kubectl"

# Install Helm
curl https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | bash
```

#### Deploy Temporal to Kubernetes

```bash
# Add Temporal Helm repository
helm repo add temporalio https://go.temporal.io/helm-charts
helm repo update

# Create namespace
kubectl create namespace temporal

# Install Temporal with PostgreSQL
helm install temporal temporalio/temporal \
  --namespace temporal \
  --set server.replicaCount=3 \
  --set server.resources.requests.memory=2Gi \
  --set server.resources.requests.cpu=1000m \
  --set cassandra.enabled=false \
  --set postgresql.enabled=true

# Wait for Temporal to be ready
kubectl wait --for=condition=ready pod -l app.kubernetes.io/name=temporal -n temporal --timeout=300s
```

#### Deploy Self-Healing Worker

Create `k8s-deployment.yaml`:

```yaml
apiVersion: v1
kind: Namespace
metadata:
  name: self-healing

---
apiVersion: v1
kind: ConfigMap
metadata:
  name: self-healing-config
  namespace: self-healing
data:
  TEMPORAL_HOST: "temporal-frontend.temporal:7233"
  TEMPORAL_NAMESPACE: "default"
  TASK_QUEUE: "self-healing-docker-queue"
  HEALTH_CHECK_INTERVAL_SECONDS: "30"
  MAX_RESTARTS_IN_WINDOW: "3"
  RESTART_WINDOW_MINUTES: "5"

---
apiVersion: v1
kind: Secret
metadata:
  name: self-healing-secrets
  namespace: self-healing
type: Opaque
stringData:
  slack-webhook-url: "https://hooks.slack.com/services/YOUR/WEBHOOK"

---
apiVersion: apps/v1
kind: DaemonSet  # Runs on every node
metadata:
  name: self-healing-worker
  namespace: self-healing
spec:
  selector:
    matchLabels:
      app: self-healing-worker
  template:
    metadata:
      labels:
        app: self-healing-worker
    spec:
      serviceAccountName: self-healing-sa
      containers:
      - name: worker
        image: your-registry/self-healing-agent:latest
        imagePullPolicy: Always
        envFrom:
        - configMapRef:
            name: self-healing-config
        env:
        - name: SLACK_WEBHOOK_URL
          valueFrom:
            secretKeyRef:
              name: self-healing-secrets
              key: slack-webhook-url
        volumeMounts:
        - name: docker-sock
          mountPath: /var/run/docker.sock
          readOnly: true
        resources:
          requests:
            memory: "256Mi"
            cpu: "100m"
          limits:
            memory: "512Mi"
            cpu: "500m"
        livenessProbe:
          exec:
            command:
            - python
            - -c
            - "import sys; sys.exit(0)"
          initialDelaySeconds: 30
          periodSeconds: 60
      volumes:
      - name: docker-sock
        hostPath:
          path: /var/run/docker.sock
          type: Socket

---
apiVersion: v1
kind: ServiceAccount
metadata:
  name: self-healing-sa
  namespace: self-healing

---
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRole
metadata:
  name: self-healing-role
rules:
- apiGroups: [""]
  resources: ["pods"]
  verbs: ["get", "list", "watch"]

---
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRoleBinding
metadata:
  name: self-healing-binding
roleRef:
  apiGroup: rbac.authorization.k8s.io
  kind: ClusterRole
  name: self-healing-role
subjects:
- kind: ServiceAccount
  name: self-healing-sa
  namespace: self-healing
```

Deploy:

```bash
# Build and push image
docker build -t your-registry/self-healing-agent:latest .
docker push your-registry/self-healing-agent:latest

# Apply Kubernetes manifests
kubectl apply -f k8s-deployment.yaml

# Check deployment
kubectl get pods -n self-healing
kubectl logs -f daemonset/self-healing-worker -n self-healing
```

---

### Option 3: AWS ECS/Fargate

Best for: AWS-native deployments, serverless approach

#### Create Task Definition

```json
{
  "family": "self-healing-worker",
  "networkMode": "awsvpc",
  "requiresCompatibilities": ["FARGATE"],
  "cpu": "512",
  "memory": "1024",
  "containerDefinitions": [
    {
      "name": "worker",
      "image": "your-ecr-repo/self-healing-agent:latest",
      "essential": true,
      "environment": [
        {
          "name": "TEMPORAL_HOST",
          "value": "temporal.yourcompany.com:7233"
        },
        {
          "name": "TEMPORAL_NAMESPACE",
          "value": "production"
        }
      ],
      "secrets": [
        {
          "name": "SLACK_WEBHOOK_URL",
          "valueFrom": "arn:aws:secretsmanager:region:account:secret:slack-webhook"
        }
      ],
      "logConfiguration": {
        "logDriver": "awslogs",
        "options": {
          "awslogs-group": "/ecs/self-healing-worker",
          "awslogs-region": "us-east-1",
          "awslogs-stream-prefix": "ecs"
        }
      }
    }
  ]
}
```

#### Note on Docker Socket in ECS

ECS/Fargate doesn't expose Docker socket. For ECS, you'll need to:

1. Use ECS Task metadata endpoint instead of Docker socket
2. Modify activities to use ECS API
3. Grant appropriate IAM permissions

Alternative: Use Amazon ECS Anywhere for on-premises with Docker socket access.

---

## 🔐 Security Hardening

### 1. Docker Socket Security

**Problem:** Direct Docker socket access is a security risk.

**Solutions:**

#### Option A: Docker Socket Proxy (Recommended)

```yaml
# docker-compose.yml addition
services:
  docker-proxy:
    image: tecnativa/docker-socket-proxy
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock:ro
    environment:
      - CONTAINERS=1
      - IMAGES=0
      - NETWORKS=0
      - VOLUMES=0
      - POST=1  # Allow restart
    networks:
      - temporal-network

  self-healing-worker:
    # ... other config ...
    environment:
      - DOCKER_HOST=tcp://docker-proxy:2375
    # Remove docker.sock volume mount
```

#### Option B: Use TLS for Docker API

```python
# In activity.py
import docker

tls_config = docker.tls.TLSConfig(
    client_cert=('/path/to/cert.pem', '/path/to/key.pem'),
    verify='/path/to/ca.pem'
)

client = docker.DockerClient(
    base_url='tcp://docker-host:2376',
    tls=tls_config
)
```

### 2. Temporal Authentication

```python
# In worker.py
from temporalio.client import Client, TLSConfig

async def create_temporal_client(config: WorkerConfig) -> Client:
    tls_config = TLSConfig(
        client_cert=await load_cert("client.pem"),
        client_private_key=await load_key("client-key.pem"),
        server_root_ca_cert=await load_cert("ca.pem"),
    )
    
    client = await Client.connect(
        config.temporal_host,
        namespace=config.namespace,
        tls=tls_config,
    )
    return client
```

### 3. Secrets Management

Never hardcode secrets. Use:

- **Kubernetes**: Secrets or external secret managers (Vault, AWS Secrets Manager)
- **Docker Compose**: Environment files (not committed to git)
- **Cloud**: Native secret managers (AWS Secrets Manager, GCP Secret Manager)

---

## 📊 Monitoring & Observability

### 1. Metrics Collection

Add Prometheus metrics:

```python
# metrics.py
from prometheus_client import Counter, Gauge, Histogram

# Metrics
container_restarts_total = Counter(
    'container_restarts_total',
    'Total container restarts',
    ['container_id']
)

container_health_check_duration = Histogram(
    'container_health_check_duration_seconds',
    'Health check duration',
    ['container_id']
)

containers_monitored = Gauge(
    'containers_monitored_total',
    'Number of containers being monitored'
)
```

### 2. Temporal Metrics

Temporal provides built-in metrics via Prometheus:

```yaml
# prometheus.yml
scrape_configs:
  - job_name: 'temporal'
    static_configs:
      - targets: ['temporal:9090']
```

### 3. Logging

Structured logging with JSON:

```python
# In worker.py
import logging
import json_logging

json_logging.init_non_web(enable_json=True)
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
```

### 4. Alerting Rules

```yaml
# prometheus-alerts.yml
groups:
  - name: self-healing
    rules:
      - alert: HighRestartRate
        expr: rate(container_restarts_total[5m]) > 0.1
        for: 5m
        labels:
          severity: warning
        annotations:
          summary: "High container restart rate"
          
      - alert: WorkerDown
        expr: up{job="self-healing-worker"} == 0
        for: 2m
        labels:
          severity: critical
        annotations:
          summary: "Self-healing worker is down"
```

---

## 🔄 Continuous Deployment

### GitHub Actions Example

```yaml
# .github/workflows/deploy.yml
name: Deploy Self-Healing Agent

on:
  push:
    branches: [main]

jobs:
  deploy:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v3
      
      - name: Build Docker image
        run: docker build -t self-healing-agent:${{ github.sha }} .
      
      - name: Push to registry
        run: |
          docker tag self-healing-agent:${{ github.sha }} your-registry/self-healing-agent:latest
          docker push your-registry/self-healing-agent:latest
      
      - name: Deploy to Kubernetes
        run: |
          kubectl set image daemonset/self-healing-worker \
            worker=your-registry/self-healing-agent:${{ github.sha }} \
            -n self-healing
```

---

## 🧪 Testing in Production

### Canary Deployment

```yaml
# k8s-canary.yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: self-healing-worker-canary
  namespace: self-healing
spec:
  replicas: 1  # Start with 1 replica
  selector:
    matchLabels:
      app: self-healing-worker
      version: canary
  template:
    # ... same as main deployment but with canary label
```

### Blue-Green Deployment

```bash
# Deploy new version
kubectl apply -f k8s-deployment-green.yaml

# Switch traffic
kubectl patch service self-healing-worker \
  -p '{"spec":{"selector":{"version":"green"}}}'

# Rollback if needed
kubectl patch service self-healing-worker \
  -p '{"spec":{"selector":{"version":"blue"}}}'
```

---

## 📈 Scaling Considerations

### Horizontal Scaling

```bash
# Kubernetes - scale workers
kubectl scale deployment self-healing-worker --replicas=5 -n self-healing

# Each worker can handle ~100 concurrent workflows
# Scale based on: (number_of_containers / 100) workers
```

### Vertical Scaling

```yaml
resources:
  requests:
    memory: "512Mi"   # Increase for more containers
    cpu: "500m"
  limits:
    memory: "1Gi"
    cpu: "1000m"
```

---

## 🔧 Troubleshooting Production Issues

### Issue: Worker can't connect to Temporal

```bash
# Check network connectivity
kubectl run -it --rm debug --image=busybox --restart=Never -- \
  wget -O- temporal-frontend.temporal:7233

# Check DNS resolution
kubectl run -it --rm debug --image=busybox --restart=Never -- \
  nslookup temporal-frontend.temporal
```

### Issue: High restart rate

```bash
# Check workflow backoff status
temporal workflow query \
  --workflow-id self-heal-container \
  --query-type get_backoff_status

# Reset if needed
temporal workflow signal \
  --workflow-id self-heal-container \
  --signal-name reset_backoff
```

### Issue: Memory leaks

```bash
# Monitor memory usage
kubectl top pods -n self-healing

# Check for memory leaks in logs
kubectl logs -f deployment/self-healing-worker -n self-healing | grep -i "memory"

# Restart workers if needed
kubectl rollout restart deployment/self-healing-worker -n self-healing
```

---

## 🎓 Best Practices

1. **Start Small**: Begin with monitoring a few critical containers
2. **Test Thoroughly**: Use staging environment that mirrors production
3. **Monitor Everything**: Set up comprehensive logging and metrics
4. **Plan for Failure**: Have rollback procedures ready
5. **Document**: Keep runbooks for common scenarios
6. **Review Regularly**: Check restart patterns and adjust thresholds
7. **Security First**: Follow principle of least privilege
8. **Automate**: Use CI/CD for deployments
9. **Backup**: Keep Temporal workflow history backed up
10. **Communicate**: Alert relevant teams about restarts

---

## 📚 Additional Resources

- [Temporal Production Checklist](https://docs.temporal.io/self-hosted/production-checklist)
- [Docker Security Best Practices](https://docs.docker.com/engine/security/)
- [Kubernetes Best Practices](https://kubernetes.io/docs/concepts/configuration/overview/)

---

**For questions or issues, consult the main README.md or open an issue.**
