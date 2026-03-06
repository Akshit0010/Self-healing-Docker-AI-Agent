"""
Unit Tests for Docker Activities

Run with: pytest test_activities.py -v
"""

import asyncio
import pytest
from unittest.mock import Mock, patch, AsyncMock
from datetime import datetime

from activity import (
    check_container_health,
    restart_container,
    get_container_info,
    ContainerHealthStatus,
    ContainerRestartResult,
)


class TestCheckContainerHealth:
    """Test suite for check_container_health activity"""
    
    @pytest.mark.asyncio
    async def test_healthy_running_container(self):
        """Test health check on a healthy running container"""
        # Mock container object
        mock_container = Mock()
        mock_container.status = "running"
        mock_container.attrs = {
            "State": {
                "Health": {"Status": "healthy"},
                "ExitCode": 0,
                "OOMKilled": False,
            },
            "RestartCount": 0,
        }
        
        # Mock Docker client
        with patch("activity.docker_manager.get_client") as mock_client:
            mock_client.return_value.containers.get.return_value = mock_container
            
            result = await check_container_health("test-container")
            
            assert result.is_healthy is True
            assert result.container_status == "running"
            assert "running normally" in result.reason.lower()
    
    @pytest.mark.asyncio
    async def test_unhealthy_stopped_container(self):
        """Test health check on a stopped container"""
        mock_container = Mock()
        mock_container.status = "exited"
        mock_container.attrs = {
            "State": {
                "ExitCode": 1,
                "OOMKilled": False,
            },
        }
        
        with patch("activity.docker_manager.get_client") as mock_client:
            mock_client.return_value.containers.get.return_value = mock_container
            
            result = await check_container_health("test-container")
            
            assert result.is_healthy is False
            assert result.container_status == "exited"
            assert result.exit_code == 1
    
    @pytest.mark.asyncio
    async def test_oom_killed_container(self):
        """Test health check on OOM killed container"""
        mock_container = Mock()
        mock_container.status = "exited"
        mock_container.attrs = {
            "State": {
                "ExitCode": 137,
                "OOMKilled": True,
            },
        }
        
        with patch("activity.docker_manager.get_client") as mock_client:
            mock_client.return_value.containers.get.return_value = mock_container
            
            result = await check_container_health("test-container")
            
            assert result.is_healthy is False
            assert "out of memory" in result.reason.lower() or "oom" in result.reason.lower()
    
    @pytest.mark.asyncio
    async def test_container_not_found(self):
        """Test health check when container doesn't exist"""
        from docker.errors import NotFound
        
        with patch("activity.docker_manager.get_client") as mock_client:
            mock_client.return_value.containers.get.side_effect = NotFound("Container not found")
            
            result = await check_container_health("nonexistent-container")
            
            assert result.is_healthy is False
            assert "not found" in result.reason.lower()
            assert result.container_status == "not_found"


class TestRestartContainer:
    """Test suite for restart_container activity"""
    
    @pytest.mark.asyncio
    async def test_successful_restart(self):
        """Test successful container restart"""
        mock_container = Mock()
        mock_container.name = "test-container"
        mock_container.status = "running"
        
        with patch("activity.docker_manager.get_client") as mock_client:
            mock_client.return_value.containers.get.return_value = mock_container
            
            # Mock asyncio.sleep
            with patch("activity.asyncio.sleep", new_callable=AsyncMock):
                result = await restart_container("test-container")
            
            assert result.success is True
            assert result.restart_attempt is not None
            assert result.restart_attempt.success is True
            mock_container.restart.assert_called_once()
    
    @pytest.mark.asyncio
    async def test_force_restart_on_failure(self):
        """Test force restart when graceful restart fails"""
        mock_container = Mock()
        mock_container.name = "test-container"
        mock_container.status = "running"
        mock_container.restart.side_effect = Exception("Graceful restart failed")
        
        with patch("activity.docker_manager.get_client") as mock_client:
            mock_client.return_value.containers.get.return_value = mock_container
            
            with patch("activity.asyncio.sleep", new_callable=AsyncMock):
                result = await restart_container("test-container")
            
            assert result.success is True
            mock_container.kill.assert_called_once()
            mock_container.start.assert_called_once()
    
    @pytest.mark.asyncio
    async def test_restart_container_not_found(self):
        """Test restart when container doesn't exist"""
        from docker.errors import NotFound
        
        with patch("activity.docker_manager.get_client") as mock_client:
            mock_client.return_value.containers.get.side_effect = NotFound("Container not found")
            
            result = await restart_container("nonexistent-container")
            
            assert result.success is False
            assert "not found" in result.error.lower()


class TestGetContainerInfo:
    """Test suite for get_container_info activity"""
    
    @pytest.mark.asyncio
    async def test_get_info_success(self):
        """Test getting container information successfully"""
        mock_container = Mock()
        mock_container.id = "abc123"
        mock_container.short_id = "abc"
        mock_container.name = "test-container"
        mock_container.status = "running"
        mock_container.attrs = {
            "Config": {
                "Image": "nginx:latest",
                "Labels": {"app": "test"},
            },
            "State": {
                "StartedAt": "2024-01-01T00:00:00Z",
                "Health": {"Status": "healthy"},
            },
            "Created": "2024-01-01T00:00:00Z",
            "RestartCount": 0,
            "Platform": "linux",
        }
        
        with patch("activity.docker_manager.get_client") as mock_client:
            mock_client.return_value.containers.get.return_value = mock_container
            
            result = await get_container_info("test-container")
            
            assert result["id"] == "abc123"
            assert result["name"] == "test-container"
            assert result["status"] == "running"
            assert result["image"] == "nginx:latest"
            assert result["health"] == "healthy"
    
    @pytest.mark.asyncio
    async def test_get_info_container_not_found(self):
        """Test getting info when container doesn't exist"""
        from docker.errors import NotFound
        
        with patch("activity.docker_manager.get_client") as mock_client:
            mock_client.return_value.containers.get.side_effect = NotFound("Container not found")
            
            result = await get_container_info("nonexistent-container")
            
            assert result["status"] == "not_found"
            assert "error" in result


# Pytest fixtures
@pytest.fixture
def mock_docker_client():
    """Fixture to provide a mocked Docker client"""
    with patch("activity.docker_manager.get_client") as mock:
        yield mock


@pytest.fixture
def mock_container():
    """Fixture to provide a mocked container object"""
    container = Mock()
    container.status = "running"
    container.name = "test-container"
    container.id = "test123"
    container.short_id = "test"
    container.attrs = {
        "State": {
            "Health": {"Status": "healthy"},
            "ExitCode": 0,
            "OOMKilled": False,
            "StartedAt": "2024-01-01T00:00:00Z",
        },
        "Config": {
            "Image": "test:latest",
            "Labels": {},
        },
        "RestartCount": 0,
        "Created": "2024-01-01T00:00:00Z",
        "Platform": "linux",
    }
    return container


# Integration-style tests (require Docker)
@pytest.mark.integration
@pytest.mark.asyncio
async def test_real_docker_connection():
    """
    Integration test - requires Docker to be running
    
    Run with: pytest test_activities.py -v -m integration
    """
    try:
        from activity import docker_manager
        client = docker_manager.get_client()
        client.ping()
        assert True
    except Exception as e:
        pytest.skip(f"Docker not available: {e}")


if __name__ == "__main__":
    # Run tests
    pytest.main([__file__, "-v"])
