"""
Workflow Starter for Self-Healing Docker AI Agent

This module provides utilities to start and manage self-healing workflows
for Docker containers.
"""

import asyncio
import logging
from typing import Optional, List

from temporalio.client import Client

from workflows import SelfHealingWorkflow, WorkflowConfig

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


async def start_self_healing_workflow(
    container_id: str,
    temporal_host: str = "localhost:7233",
    namespace: str = "default",
    task_queue: str = "self-healing-docker-queue",
    workflow_id: Optional[str] = None,
    config: Optional[WorkflowConfig] = None,
) -> str:
    """
    Start a self-healing workflow for a Docker container.
    
    Args:
        container_id: Docker container ID or name to monitor
        temporal_host: Temporal server address
        namespace: Temporal namespace
        task_queue: Task queue name
        workflow_id: Optional custom workflow ID. Defaults to f"self-heal-{container_id}"
        config: Optional workflow configuration
        
    Returns:
        Workflow ID
    """
    # Connect to Temporal
    client = await Client.connect(temporal_host, namespace=namespace)
    
    # Generate workflow ID if not provided
    if workflow_id is None:
        workflow_id = f"self-heal-{container_id}"
    
    logger.info(
        f"Starting self-healing workflow for container: {container_id} "
        f"(workflow_id: {workflow_id})"
    )
    
    # Start the workflow
    handle = await client.start_workflow(
        SelfHealingWorkflow.run,
        args=[container_id, config],
        id=workflow_id,
        task_queue=task_queue,
    )
    
    logger.info(
        f"Workflow started successfully. "
        f"Workflow ID: {handle.id}, Run ID: {handle.result_run_id}"
    )
    
    return workflow_id


async def query_workflow_status(
    workflow_id: str,
    temporal_host: str = "localhost:7233",
    namespace: str = "default",
) -> dict:
    """
    Query the status of a running workflow.
    
    Args:
        workflow_id: Workflow ID to query
        temporal_host: Temporal server address
        namespace: Temporal namespace
        
    Returns:
        Dictionary with workflow status information
    """
    client = await Client.connect(temporal_host, namespace=namespace)
    handle = client.get_workflow_handle(workflow_id)
    
    # Query restart count
    restart_count = await handle.query(SelfHealingWorkflow.get_restart_count)
    
    # Query backoff status
    backoff_status = await handle.query(SelfHealingWorkflow.get_backoff_status)
    
    # Query restart history
    restart_history = await handle.query(SelfHealingWorkflow.get_restart_history)
    
    status = {
        "workflow_id": workflow_id,
        "restart_count": restart_count,
        "backoff_status": backoff_status,
        "recent_restarts": restart_history[-10:] if restart_history else [],
    }
    
    logger.info(f"Workflow status: {status}")
    return status


async def send_reset_signal(
    workflow_id: str,
    temporal_host: str = "localhost:7233",
    namespace: str = "default",
) -> None:
    """
    Send a signal to reset the backoff state.
    
    Args:
        workflow_id: Workflow ID
        temporal_host: Temporal server address
        namespace: Temporal namespace
    """
    client = await Client.connect(temporal_host, namespace=namespace)
    handle = client.get_workflow_handle(workflow_id)
    
    await handle.signal(SelfHealingWorkflow.reset_backoff)
    logger.info(f"Reset backoff signal sent to workflow: {workflow_id}")


async def cancel_workflow(
    workflow_id: str,
    temporal_host: str = "localhost:7233",
    namespace: str = "default",
) -> None:
    """
    Cancel a running workflow.
    
    Args:
        workflow_id: Workflow ID to cancel
        temporal_host: Temporal server address
        namespace: Temporal namespace
    """
    client = await Client.connect(temporal_host, namespace=namespace)
    handle = client.get_workflow_handle(workflow_id)
    
    await handle.cancel()
    logger.info(f"Workflow cancelled: {workflow_id}")


async def start_multiple_containers(
    container_ids: List[str],
    temporal_host: str = "localhost:7233",
    namespace: str = "default",
    task_queue: str = "self-healing-docker-queue",
    config: Optional[WorkflowConfig] = None,
) -> List[str]:
    """
    Start self-healing workflows for multiple containers.
    
    Args:
        container_ids: List of container IDs to monitor
        temporal_host: Temporal server address
        namespace: Temporal namespace
        task_queue: Task queue name
        config: Optional workflow configuration
        
    Returns:
        List of workflow IDs
    """
    workflow_ids = []
    
    for container_id in container_ids:
        workflow_id = await start_self_healing_workflow(
            container_id=container_id,
            temporal_host=temporal_host,
            namespace=namespace,
            task_queue=task_queue,
            config=config,
        )
        workflow_ids.append(workflow_id)
        
        # Small delay between starts to avoid overwhelming Temporal
        await asyncio.sleep(0.5)
    
    logger.info(f"Started {len(workflow_ids)} workflows")
    return workflow_ids


async def main():
    """
    Example usage of the workflow starter.
    
    Modify this function to start workflows for your containers.
    """
    # Example: Start workflow for a single container
    container_id = "my-app-container"
    
    # Optional: Customize configuration
    config = WorkflowConfig(
        health_check_interval_seconds=30,
        max_restarts_in_window=3,
        restart_window_minutes=5,
        backoff_multiplier=2.0,
        max_backoff_seconds=300,
    )
    
    # Start the workflow
    workflow_id = await start_self_healing_workflow(
        container_id=container_id,
        config=config,
    )
    
    print(f"✅ Workflow started: {workflow_id}")
    print(f"   Monitoring container: {container_id}")
    print(f"   Health check interval: {config.health_check_interval_seconds}s")
    print(f"   Max restarts in window: {config.max_restarts_in_window}")
    
    # Wait a bit then query status
    await asyncio.sleep(5)
    
    status = await query_workflow_status(workflow_id)
    print(f"\n📊 Workflow Status:")
    print(f"   Total restarts: {status['restart_count']}")
    print(f"   In backoff: {status['backoff_status']['is_in_backoff']}")
    
    # Example: Start workflows for multiple containers
    # containers = ["web-server", "api-server", "database"]
    # workflow_ids = await start_multiple_containers(containers)
    
    # Example: Send reset signal
    # await send_reset_signal(workflow_id)
    
    # Example: Cancel workflow
    # await cancel_workflow(workflow_id)


if __name__ == "__main__":
    asyncio.run(main())
