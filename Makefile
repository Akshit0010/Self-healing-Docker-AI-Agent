.PHONY: help install test run-worker run-local clean docker-build docker-up docker-down logs format lint

# Default target
help:
	@echo "Self-Healing Docker AI Agent - Available Commands:"
	@echo ""
	@echo "  make install        - Install Python dependencies"
	@echo "  make test          - Run unit tests"
	@echo "  make run-worker    - Start the Temporal worker"
	@echo "  make run-local     - Start local Temporal server and worker"
	@echo "  make docker-build  - Build Docker image"
	@echo "  make docker-up     - Start all services with docker-compose"
	@echo "  make docker-down   - Stop all services"
	@echo "  make logs          - View worker logs"
	@echo "  make format        - Format code with black"
	@echo "  make lint          - Lint code with flake8"
	@echo "  make clean         - Remove build artifacts"
	@echo ""

# Install dependencies
install:
	@echo "Installing dependencies..."
	pip install --break-system-packages -r requirements.txt
	pip install --break-system-packages pytest pytest-asyncio black flake8

# Run tests
test:
	@echo "Running unit tests..."
	pytest test_activities.py -v

# Run worker locally
run-worker:
	@echo "Starting Temporal worker..."
	python worker.py

# Start example workflow
start-workflow:
	@echo "Starting example workflow..."
	python starter.py

# Run local development setup
run-local:
	@echo "Starting local Temporal server..."
	temporal server start-dev &
	@echo "Waiting for Temporal to start..."
	sleep 5
	@echo "Starting worker..."
	python worker.py

# Build Docker image
docker-build:
	@echo "Building Docker image..."
	docker build -t self-healing-agent:latest .

# Start all services with docker-compose
docker-up:
	@echo "Starting all services..."
	docker-compose up -d
	@echo "Services started. Access:"
	@echo "  - Temporal UI: http://localhost:8080"
	@echo "  - Example App: http://localhost:8888"

# Stop all services
docker-down:
	@echo "Stopping all services..."
	docker-compose down

# View worker logs
logs:
	docker-compose logs -f self-healing-worker

# Format code
format:
	@echo "Formatting code with black..."
	black worker.py workflow.py activity.py starter.py test_activities.py

# Lint code
lint:
	@echo "Linting code with flake8..."
	flake8 worker.py workflow.py activity.py starter.py test_activities.py \
		--max-line-length=100 \
		--ignore=E501,W503

# Clean build artifacts
clean:
	@echo "Cleaning build artifacts..."
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete 2>/dev/null || true
	find . -type d -name "*.egg-info" -exec rm -rf {} + 2>/dev/null || true
	rm -rf .pytest_cache 2>/dev/null || true
	@echo "Clean complete."

# Development setup
dev-setup: install
	@echo "Setting up development environment..."
	cp .env.example .env
	@echo "Development environment ready!"
	@echo "Edit .env file with your configuration."

# Quick start (for first time users)
quickstart: dev-setup docker-up
	@echo ""
	@echo "✅ Quick start complete!"
	@echo ""
	@echo "Services running:"
	@echo "  - Temporal UI: http://localhost:8080"
	@echo "  - Example App: http://localhost:8888"
	@echo ""
	@echo "To start monitoring a container:"
	@echo "  python starter.py"
	@echo ""
	@echo "To view logs:"
	@echo "  make logs"
	@echo ""

# Show workflow status
status:
	@echo "Temporal Workflow Status:"
	temporal workflow list

# Production deployment helpers
deploy-k8s:
	@echo "Deploying to Kubernetes..."
	kubectl apply -f k8s-deployment.yaml
	kubectl rollout status daemonset/self-healing-worker -n self-healing

# Rollback Kubernetes deployment
rollback-k8s:
	@echo "Rolling back Kubernetes deployment..."
	kubectl rollout undo daemonset/self-healing-worker -n self-healing
