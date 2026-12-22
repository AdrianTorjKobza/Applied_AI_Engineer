"""Tool gateway: the only place where tools are executed.

* ``delete_database`` is deliberately NOT registered: even if every other
  check failed, there is nothing to execute.
* Every call has a timeout.
* Every call has an idempotency key, so a retried/resumed run never repeats a side effect.
"""

import logging
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Any

from app.core.errors import ToolExecutionError
from app.db.repositories import CustomerRepository, ExecutionLedger
from app.schemas.agent import ToolProposal
from app.tools.base import Tool
from app.tools.email_tools import SimulatedEmailTool
from app.tools.file_tools import FileListTool, FileReadTool, FileWriteTool
from app.tools.sql_tool import SqlReadTool

logger = logging.getLogger(__name__)


class ToolGateway:
    def __init__(self, tools: dict[str, Tool], ledger: ExecutionLedger, timeout_seconds: float) -> None:
        self._tools = tools
        self._ledger = ledger
        self._timeout = timeout_seconds
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="tool")

    def execute(self, proposal: ToolProposal, idempotency_key: str) -> dict[str, Any]:
        """Run an already-authorized proposal.

        Raises:
            ToolExecutionError: unknown tool, timeout, or failure inside the tool.
        """
        tool = self._tools.get(proposal.tool)
        if tool is None:
            raise ToolExecutionError("Unsupported tool")

        if (previous := self._ledger.get(idempotency_key)) is not None:
            logger.info("idempotent_replay key=%s", idempotency_key)
            return previous

        future = self._pool.submit(tool.run, dict(proposal.args))
        try:
            result = future.result(timeout=self._timeout)
        except FutureTimeout as exc:
            # Python threads cannot be killed; the call may still finish later.
            # Side-effecting tools must therefore be idempotent or reconciled.
            raise ToolExecutionError(f"Tool timed out after {self._timeout:.0f}s") from exc
        except (OSError, ValueError, KeyError, TypeError) as exc:
            # PermissionError is a subclass of OSError.
            raise ToolExecutionError(f"Tool failed safely ({type(exc).__name__})") from exc

        self._ledger.save(idempotency_key, proposal.tool, result)
        return result

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)


def build_default_gateway(
    workspace: str,
    outbox_dir: str,
    customers: CustomerRepository,
    ledger: ExecutionLedger,
    timeout_seconds: float,
) -> ToolGateway:
    return ToolGateway(
        {
            "sql_read": SqlReadTool(customers),
            "file_list": FileListTool(workspace),
            "file_read": FileReadTool(workspace),
            "file_write": FileWriteTool(workspace),
            "email_draft": SimulatedEmailTool(outbox_dir, "drafted"),
            "email_send": SimulatedEmailTool(outbox_dir, "simulated_sent"),
        },
        ledger=ledger,
        timeout_seconds=timeout_seconds,
    )
