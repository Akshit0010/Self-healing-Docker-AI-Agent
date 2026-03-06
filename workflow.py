"""
Self-Healing Docker Workflow

This module defines the Temporal workflow for monitoring and
self-healing Docker containers with intelligent backoff logic.
"""

import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import List, Optional

from temporalio import workflow
from temporalio.common import RetryPolicy

# Import activity types
with workflow.unsafe.imports_passed_through():
    from activities import (
        ContainerHealthStatus,
        ContainerRestartResult,
        RestartAttempt,
    )

logger = logging.getLogger(__name__)


@dataclass
class WorkflowConfig:
    """Configuration for the self-healing workflow"""
    
    # Health check interval
    health_check_interval_seconds: int = 30
    
    # Backoff configuration
    max_restarts_in_window: int = 3
    restart_window_minutes: int = 5
    backoff_multiplier: float = 2.0
    max_backoff_seconds: int = 300  # 5 minutes
    
    # Workflow timeout
    workflow_execution_timeout_hours: int = 24 * 7  # 1 week
    
    # Activity timeouts
    activity_start_to_close_timeout_seconds: int = 60
    activity_heartbeat_timeout_seconds: int = 30


@workflow.defn
class SelfHealingWorkflow:
    """
    Temporal workflow for self-healing Docker containers.
    
    This workflow continuously monitors container health and performs
    intelligent restarts with backoff logic to prevent restart loops.
    """
    
    def __init__(self) -> None:
        self.restart_history: List[RestartAttempt] = []
        self.current_backoff_seconds: int = 0
        self.is_in_backoff: bool = False
        self.total_restarts: int = 0
    
    @workflow.run
    async def run(
        self,
        container_id: str,
        config: Optional[WorkflowConfig] = None,
    ) -> str:
        """
        Main workflow execution method.
        
        Args:
            container_id: Docker container ID or name to monitor
            config: Optional workflow configuration
            
        Returns:
            Final status message
        """
        if config is None:
            config = WorkflowConfig()
        
        workflow.logger.info(
            f"Starting self-healing workflow for container: {container_id}"
        )
        
        # Activity retry policy
        retry_policy = RetryPolicy(
            initial_interval=timedelta(seconds=1),
            maximum_interval=timedelta(seconds=10),
            maximum_attempts=3,
            backoff_coefficient=2.0,
        )
        
        # Main monitoring loop
        while True:
            try:
                # Check if we're in backoff period
                if self.is_in_backoff:
                    workflow.logger.warning(
                        f"In backoff period. Waiting {self.current_backoff_seconds}s "
                        f"before next health check"
                    )
                    await workflow.wait_condition(
                        lambda: False,
                        timeout=timedelta(seconds=self.current_backoff_seconds)
                    )
                    self.is_in_backoff = False
                
                # Get container information
                container_info = await workflow.execute_activity(
                    "get_container_info",
                    container_id,
                    start_to_close_timeout=timedelta(
                        seconds=config.activity_start_to_close_timeout_seconds
                    ),
                    heartbeat_timeout=timedelta(
                        seconds=config.activity_heartbeat_timeout_seconds
                    ),
                    retry_policy=retry_policy,
                )
                
                workflow.logger.info(
                    f"Container info: {container_info.get('name', 'unknown')} - "
                    f"Status: {container_info.get('status', 'unknown')}"
                )
                
                # Check container health
                health_status: ContainerHealthStatus = await workflow.execute_activity(
                    "check_container_health",
                    container_id,
                    start_to_close_timeout=timedelta(
                        seconds=config.activity_start_to_close_timeout_seconds
                    ),
                    heartbeat_timeout=timedelta(
                        seconds=config.activity_heartbeat_timeout_seconds
                    ),
                    retry_policy=retry_policy,
                )
                
                workflow.logger.info(
                    f"Health check result: healthy={health_status.is_healthy}, "
                    f"reason={health_status.reason}"
                )
                
                # If unhealthy, attempt restart with backoff logic
                if not health_status.is_healthy:
                    workflow.logger.warning(
                        f"Container unhealthy: {health_status.reason}"
                    )
                    
                    # Check if we should restart based on backoff logic
                    should_restart = self._should_restart_container(config)
                    
                    if should_restart:
                        # Attempt container restart
                        restart_result: ContainerRestartResult = (
                            await workflow.execute_activity(
                                "restart_container",
                                container_id,
                                start_to_close_timeout=timedelta(seconds=120),
                                heartbeat_timeout=timedelta(
                                    seconds=config.activity_heartbeat_timeout_seconds
                                ),
                                retry_policy=retry_policy,
                            )
                        )
                        
                        # Record the restart attempt
                        self._record_restart_attempt(
                            restart_result.restart_attempt
                        )
                        
                        if restart_result.success:
                            workflow.logger.info(
                                f"Container restarted successfully. "
                                f"Total restarts: {self.total_restarts}"
                            )
                        else:
                            workflow.logger.error(
                                f"Container restart failed: {restart_result.error}"
                            )
                            
                            # Notify about failure
                            await workflow.execute_activity(
                                "notify_failure",
                                {
                                    "container_id": container_id,
                                    "reason": restart_result.error,
                                    "restart_count": self.total_restarts,
                                },
                                start_to_close_timeout=timedelta(seconds=30),
                                retry_policy=retry_policy,
                            )
                    else:
                        workflow.logger.error(
                            f"Restart limit exceeded. Container {container_id} has "
                            f"crashed {self._count_recent_restarts(config)} times in "
                            f"the last {config.restart_window_minutes} minutes. "
                            f"Entering backoff period."
                        )
                        
                        # Calculate and apply backoff
                        self._apply_backoff(config)
                        
                        # Notify about restart loop
                        await workflow.execute_activity(
                            "notify_failure",
                            {
                                "container_id": container_id,
                                "reason": "Restart loop detected - entering backoff",
                                "restart_count": self.total_restarts,
                                "backoff_seconds": self.current_backoff_seconds,
                            },
                            start_to_close_timeout=timedelta(seconds=30),
                            retry_policy=retry_policy,
                        )
                
                # Sleep until next health check
                await workflow.wait_condition(
                    lambda: False,
                    timeout=timedelta(seconds=config.health_check_interval_seconds)
                )
                
            except Exception as e:
                workflow.logger.error(f"Error in workflow loop: {e}")
                # Continue monitoring despite errors
                await workflow.wait_condition(
                    lambda: False,
                    timeout=timedelta(seconds=config.health_check_interval_seconds)
                )
    
    def _should_restart_container(self, config: WorkflowConfig) -> bool:
        """
        Determine if container should be restarted based on backoff logic.
        
        Args:
            config: Workflow configuration
            
        Returns:
            True if container should be restarted, False otherwise
        """
        recent_restarts = self._count_recent_restarts(config)
        
        workflow.logger.info(
            f"Recent restarts in last {config.restart_window_minutes} minutes: "
            f"{recent_restarts}/{config.max_restarts_in_window}"
        )
        
        return recent_restarts < config.max_restarts_in_window
    
    def _count_recent_restarts(self, config: WorkflowConfig) -> int:
        """
        Count restarts within the configured time window.
        
        Args:
            config: Workflow configuration
            
        Returns:
            Number of recent restarts
        """
        if not self.restart_history:
            return 0
        
        current_time = workflow.now()
        window_start = current_time - timedelta(
            minutes=config.restart_window_minutes
        )
        
        recent_restarts = [
            attempt for attempt in self.restart_history
            if attempt.timestamp >= window_start
        ]
        
        return len(recent_restarts)
    
    def _record_restart_attempt(self, attempt: RestartAttempt) -> None:
        """
        Record a restart attempt in history.
        
        Args:
            attempt: Restart attempt to record
        """
        self.restart_history.append(attempt)
        self.total_restarts += 1
        
        # Keep only last 100 restart attempts to prevent unbounded growth
        if len(self.restart_history) > 100:
            self.restart_history = self.restart_history[-100:]
    
    def _apply_backoff(self, config: WorkflowConfig) -> None:
        """
        Calculate and apply exponential backoff.
        
        Args:
            config: Workflow configuration
        """
        if self.current_backoff_seconds == 0:
            # First backoff - start with health check interval
            self.current_backoff_seconds = config.health_check_interval_seconds
        else:
            # Exponential backoff
            self.current_backoff_seconds = int(
                self.current_backoff_seconds * config.backoff_multiplier
            )
        
        # Cap at maximum backoff
        self.current_backoff_seconds = min(
            self.current_backoff_seconds,
            config.max_backoff_seconds
        )
        
        self.is_in_backoff = True
        
        workflow.logger.warning(
            f"Applied backoff: {self.current_backoff_seconds} seconds"
        )
    
    @workflow.signal
    async def reset_backoff(self) -> None:
        """Signal to manually reset backoff state"""
        workflow.logger.info("Backoff manually reset via signal")
        self.current_backoff_seconds = 0
        self.is_in_backoff = False
    
    @workflow.signal
    async def clear_restart_history(self) -> None:
        """Signal to clear restart history"""
        workflow.logger.info("Restart history cleared via signal")
        self.restart_history = []
    
    @workflow.query
    def get_restart_count(self) -> int:
        """Query to get total restart count"""
        return self.total_restarts
    
    @workflow.query
    def get_restart_history(self) -> List[dict]:
        """Query to get restart history"""
        return [
            {
                "timestamp": attempt.timestamp.isoformat(),
                "success": attempt.success,
                "reason": attempt.reason,
            }
            for attempt in self.restart_history
        ]
    
    @workflow.query
    def get_backoff_status(self) -> dict:
        """Query to get current backoff status"""
        return {
            "is_in_backoff": self.is_in_backoff,
            "current_backoff_seconds": self.current_backoff_seconds,
            "total_restarts": self.total_restarts,
        }
