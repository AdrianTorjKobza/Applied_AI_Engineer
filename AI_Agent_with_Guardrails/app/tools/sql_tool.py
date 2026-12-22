"""Read-only customer query backed by the application database."""

from typing import Any

from app.db.repositories import CustomerRepository


class SqlReadTool:
    def __init__(self, customers: CustomerRepository) -> None:
        self._customers = customers

    def run(self, args: dict[str, Any]) -> dict[str, Any]:
        rows = self._customers.latest(int(args.get("limit", 10)))
        return {"rows": rows, "count": len(rows)}
