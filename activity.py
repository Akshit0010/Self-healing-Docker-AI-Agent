"""
Docker Activities for Self-Healing Agent

This module defines Temporal activities for interacting with Docker
containers including health checks, restarts, and monitoring.
"""

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, Any, Optional

import docker
from docker.errors import DockerException, NotFound, APIError
from temporalio import activity

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


@dataclass
class ContainerHealthStatus:
    """Container health check result"""
    is_healthy: bool
    reason: str
    container_status: str
    exit_code: Optional[int] = None


@dataclass
class RestartAttempt:
    """Record of a container restart attempt"""
    timestamp: datetime
    success: bool
    reason: str


@dataclass
class ContainerRestartResult:
    """Result of a container restart operation"""
    success: bool
    error: Optional[str] = None
    restart_attempt: Optional[RestartAttempt] = None


class DockerClientManager:
    """
    Singleton manager for Docker client connections.
    
    Ensures proper connection pooling and reuse across activities.
    """
    _instance = None
    _client = None
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(DockerClientManager, cls).__new__(cls)
        return cls._instance
    
    def get_client(self) -> docker.DockerClient:
        """
        Get or create Docker client.
        
        Returns:
            Docker client instance
            
        Raises:
            DockerException: If connection to Docker fails
        """
        if self._client is None:
            try:
                self._client = docker.from_env()
                logger.info("Docker client connection established")
            except DockerException as e:
                logger.error(f"Failed to connect to Docker: {e}")
                raise
        
        return self._client
    
    def close(self) -> None:
        """Close Docker client connection"""
        if self._client is not None:
            self._client.close()
            self._client = None
            logger.info("Docker client connection closed")


# Global client manager instance
docker_manager = DockerClientManager()


@activity.defn
async def check_container_health(container_id: str) -> ContainerHealthStatus:
    """
    Check the health status of a Docker container.
    
    This activity checks multiple indicators:
    - Container running status
    - Health check status (if defined)
    - Exit code (if stopped)
    - Restart count
    
    Args:
        container_id: Docker container ID or name
        
    Returns:
        ContainerHealthStatus object with health information
        
    Raises:
        Exception: If container cannot be found or accessed
    """
    activity.logger.info(f"Checking health for container: {container_id}")
    
    try:
        client = docker_manager.get_client()
        container = client.containers.get(container_id)
        
        # Get container status
        container.reload()  # Refresh container state
        status = container.status
        
        activity.logger.info(f"Container status: {status}")
        
        # Check if container is running
        if status != "running":
            exit_code = container.attrs.get("State", {}).get("ExitCode")
            activity.logger.warning(
                f"Container not running. Status: {status}, Exit code: {exit_code}"
            )
            return ContainerHealthStatus(
                is_healthy=False,
                reason=f"Container status is '{status}'",
                container_status=status,
                exit_code=exit_code,
            )
        
        # Check Docker health check if defined
        health_status = container.attrs.get("State", {}).get("Health", {})
        if health_status:
            health = health_status.get("Status", "none")
            activity.logger.info(f"Container health check status: {health}")
            
            if health in ["unhealthy", "starting"]:
                return ContainerHealthStatus(
                    is_healthy=False,
                    reason=f"Health check status: {health}",
                    container_status=status,
                )
        
        # Check restart count - high restart count may indicate issues
        restart_count = container.attrs.get("RestartCount", 0)
        if restart_count > 10:
            activity.logger.warning(
                f"High restart count detected: {restart_count}"
            )
        
        # Check if OOMKilled
        oom_killed = container.attrs.get("State", {}).get("OOMKilled", False)
        if oom_killed:
            activity.logger.error("Container was OOM killed")
            return ContainerHealthStatus(
                is_healthy=False,
                reason="Container was killed due to out of memory (OOM)",
                container_status=status,
            )
        
        # Container appears healthy
        activity.logger.info(f"Container {container_id} is healthy")
        return ContainerHealthStatus(
            is_healthy=True,
            reason="Container is running normally",
            container_status=status,
        )
        
    except NotFound:
        activity.logger.error(f"Container {container_id} not found")
        return ContainerHealthStatus(
            is_healthy=False,
            reason="Container not found",
            container_status="not_found",
        )
    except Exception as e:
        activity.logger.error(f"Error checking container health: {e}")
        raise


@activity.defn
async def restart_container(container_id: str) -> ContainerRestartResult:
    """
    Restart a Docker container.
    
    This activity attempts to gracefully restart the container with
    a timeout. If the graceful restart fails, it will force kill
    and restart.
    
    Args:
        container_id: Docker container ID or name
        
    Returns:
        ContainerRestartResult with restart outcome
    """
    activity.logger.info(f"Attempting to restart container: {container_id}")
    
    restart_attempt = RestartAttempt(
        timestamp=datetime.now(),
        success=False,
        reason="",
    )
    
    try:
        client = docker_manager.get_client()
        container = client.containers.get(container_id)
        
        # Get container name for logging
        container_name = container.name
        activity.logger.info(f"Restarting container: {container_name}")
        
        # Send heartbeat to Temporal
        activity.heartbeat(f"Stopping container {container_name}")
        
        # Try graceful restart first (10 second timeout)
        try:
            container.restart(timeout=10)
            activity.logger.info(
                f"Container {container_name} restarted gracefully"
            )
        except Exception as restart_error:
            activity.logger.warning(
                f"Graceful restart failed: {restart_error}. "
                f"Attempting force restart..."
            )
            
            # Send heartbeat
            activity.heartbeat(f"Force restarting container {container_name}")
            
            # Force kill and start
            container.kill()
            container.start()
            activity.logger.info(
                f"Container {container_name} force restarted"
            )
        
        # Wait a moment and verify container started
        activity.heartbeat("Verifying container started")
        await asyncio.sleep(2)
        
        container.reload()
        if container.status == "running":
            restart_attempt.success = True
            restart_attempt.reason = "Container restarted successfully"
            
            activity.logger.info(
                f"Container {container_name} successfully restarted and running"
            )
            
            return ContainerRestartResult(
                success=True,
                restart_attempt=restart_attempt,
            )
        else:
            restart_attempt.reason = f"Container status after restart: {container.status}"
            
            activity.logger.error(
                f"Container {container_name} not running after restart. "
                f"Status: {container.status}"
            )
            
            return ContainerRestartResult(
                success=False,
                error=f"Container status is {container.status} after restart",
                restart_attempt=restart_attempt,
            )
            
    except NotFound:
        error_msg = f"Container {container_id} not found"
        activity.logger.error(error_msg)
        restart_attempt.reason = error_msg
        
        return ContainerRestartResult(
            success=False,
            error=error_msg,
            restart_attempt=restart_attempt,
        )
    except Exception as e:
        error_msg = f"Error restarting container: {str(e)}"
        activity.logger.error(error_msg)
        restart_attempt.reason = error_msg
        
        return ContainerRestartResult(
            success=False,
            error=error_msg,
            restart_attempt=restart_attempt,
        )


@activity.defn
async def get_container_info(container_id: str) -> Dict[str, Any]:
    """
    Get detailed information about a Docker container.
    
    Args:
        container_id: Docker container ID or name
        
    Returns:
        Dictionary with container information
    """
    activity.logger.info(f"Getting info for container: {container_id}")
    
    try:
        client = docker_manager.get_client()
        container = client.containers.get(container_id)
        container.reload()
        
        attrs = container.attrs
        state = attrs.get("State", {})
        config = attrs.get("Config", {})
        
        info = {
            "id": container.id,
            "short_id": container.short_id,
            "name": container.name,
            "status": container.status,
            "image": config.get("Image", "unknown"),
            "created": attrs.get("Created", "unknown"),
            "started_at": state.get("StartedAt", "unknown"),
            "restart_count": attrs.get("RestartCount", 0),
            "platform": attrs.get("Platform", "unknown"),
            "labels": config.get("Labels", {}),
        }
        
        # Add health check info if available
        if "Health" in state:
            info["health"] = state["Health"].get("Status", "none")
        
        activity.logger.info(
            f"Container info retrieved: {info['name']} ({info['status']})"
        )
        
        return info
        
    except NotFound:
        activity.logger.error(f"Container {container_id} not found")
        return {
            "id": container_id,
            "status": "not_found",
            "error": "Container not found",
        }
    except Exception as e:
        activity.logger.error(f"Error getting container info: {e}")
        raise


@activity.defn
async def notify_failure(notification_data: Dict[str, Any]) -> None:
    """
    Send notification about container failure or restart loop.
    
    This is a placeholder that can be extended to send notifications
    via email, Slack, PagerDuty, etc.
    
    Args:
        notification_data: Dictionary with notification details
    """
    container_id = notification_data.get("container_id", "unknown")
    reason = notification_data.get("reason", "unknown")
    restart_count = notification_data.get("restart_count", 0)
    backoff_seconds = notification_data.get("backoff_seconds")
    
    message = (
        f"🚨 Container Alert: {container_id}\n"
        f"Reason: {reason}\n"
        f"Total Restarts: {restart_count}"
    )
    
    if backoff_seconds:
        message += f"\nBackoff Period: {backoff_seconds}s"
    
    activity.logger.warning(f"NOTIFICATION: {message}")
    
    # TODO: Implement actual notification logic here
    # Examples:
    # - Send email via SMTP or SendGrid
    # - Post to Slack webhook
    # - Create PagerDuty incident
    # - Send to monitoring system (Datadog, New Relic, etc.)
    
    # For now, just log the notification
    activity.logger.info("Notification sent successfully")


@activity.defn
async def cleanup_container(container_id: str) -> bool:
    """
    Clean up a failed container (optional activity).
    
    This can be used to remove containers that have permanently failed
    after exhausting all restart attempts.
    
    Args:
        container_id: Docker container ID or name
        
    Returns:
        True if cleanup successful, False otherwise
    """
    activity.logger.info(f"Cleaning up container: {container_id}")
    
    try:
        client = docker_manager.get_client()
        container = client.containers.get(container_id)
        
        # Stop container if running
        if container.status == "running":
            activity.logger.info(f"Stopping container {container.name}")
            container.stop(timeout=10)
        
        # Remove container
        activity.logger.info(f"Removing container {container.name}")
        container.remove(force=True)
        
        activity.logger.info(f"Container {container_id} cleaned up successfully")
        return True
        
    except NotFound:
        activity.logger.warning(f"Container {container_id} not found for cleanup")
        return True  # Already gone, cleanup successful
    except Exception as e:
        activity.logger.error(f"Error cleaning up container: {e}")
        return False


# Import asyncio for sleep in restart activity
import asyncio
