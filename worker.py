"""
Temporal Worker for Self-Healing Docker AI Agent

This module initializes and runs the Temporal worker that executes
self-healing workflows for Docker containers.
"""

import asyncio
import logging
from typing import Optional

from temporalio.client import Client
from temporalio.worker import Worker

from workflows import SelfHealingWorkflow
from activities import (
    check_container_health,
    restart_container,
    get_container_info,
    notify_failure,
    cleanup_container,
)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


class WorkerConfig:
    """Configuration for the Temporal worker"""
    
    def __init__(
        self,
        temporal_host: str = "localhost:7233",
        namespace: str = "default",
        task_queue: str = "self-healing-docker-queue",
        max_concurrent_activities: int = 10,
        max_concurrent_workflows: int = 100,
    ):
        self.temporal_host = temporal_host
        self.namespace = namespace
        self.task_queue = task_queue
        self.max_concurrent_activities = max_concurrent_activities
        self.max_concurrent_workflows = max_concurrent_workflows


async def create_temporal_client(config: WorkerConfig) -> Client:
    """
    Create and return a Temporal client connection.
    
    Args:
        config: Worker configuration object
        
    Returns:
        Connected Temporal client
        
    Raises:
        Exception: If connection to Temporal fails
    """
    try:
        client = await Client.connect(
            config.temporal_host,
            namespace=config.namespace,
        )
        logger.info(
            f"Connected to Temporal server at {config.temporal_host} "
            f"(namespace: {config.namespace})"
        )
        return client
    except Exception as e:
        logger.error(f"Failed to connect to Temporal: {e}")
        raise


async def run_worker(config: Optional[WorkerConfig] = None) -> None:
    """
    Initialize and run the Temporal worker.
    
    Args:
        config: Optional worker configuration. Uses defaults if not provided.
    """
    if config is None:
        config = WorkerConfig()
    
    # Create Temporal client
    client = await create_temporal_client(config)
    
    # Create worker with workflows and activities
    worker = Worker(
        client,
        task_queue=config.task_queue,
        workflows=[SelfHealingWorkflow],
        activities=[
            check_container_health,
            restart_container,
            get_container_info,
            notify_failure,
            cleanup_container,
        ],
        max_concurrent_activities=config.max_concurrent_activities,
        max_concurrent_workflow_tasks=config.max_concurrent_workflows,
    )
    
    logger.info(f"Starting worker on task queue: {config.task_queue}")
    logger.info(f"Max concurrent activities: {config.max_concurrent_activities}")
    logger.info(f"Max concurrent workflows: {config.max_concurrent_workflows}")
    
    try:
        await worker.run()
    except Exception as e:
        logger.error(f"Worker encountered an error: {e}")
        raise
    finally:
        logger.info("Worker shutting down")


async def main():
    """Main entry point for the worker"""
    # You can customize configuration here or load from environment variables
    config = WorkerConfig(
        temporal_host="localhost:7233",
        namespace="default",
        task_queue="self-healing-docker-queue",
        max_concurrent_activities=10,
        max_concurrent_workflows=100,
    )
    
    await run_worker(config)


if __name__ == "__main__":
    asyncio.run(main())
