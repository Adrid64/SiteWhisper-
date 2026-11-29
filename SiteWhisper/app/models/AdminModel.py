from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class TableView:
    """Datos del panel de administración para mostrar una tabla."""
    db: str
    db_options: list[str]
    limit: int
    tables: list[str] = field(default_factory=list)
    selected_table: str = ""
    columns: list[str] = field(default_factory=list)
    rows: list[dict] = field(default_factory=list)
    row_count: int = 0
    is_url_tree: bool = False
    url_tree: list[dict] = field(default_factory=list)
    error_key: Optional[str] = None
    error_params: dict = field(default_factory=dict)
