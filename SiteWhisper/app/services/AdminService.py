"""
Prepara los datos del panel de administración
"""

from app.models.AdminModel import TableView
from app.repositories.AdminRepository import AdminRepository

MIN_ROWS = 10
MAX_ROWS = 500

# Tabla que se muestra como árbol de rastreo en lugar de como filas
URL_TREE_TABLE = ("url", "urls")


def _build_url_tree(rows: list[dict]) -> list[dict]:
    """
    Construye el árbol de URLs a partir de las filas de la tabla urls.

    Args:
        rows (list[dict]): Filas de la tabla.

    Returns:
        list[dict]: Nodos raíz, cada uno con sus subpáginas en ``children``.
    """
    nodes = [
        {
            "id": row.get("id"),
            "owner": row.get("owner"),
            "url": row.get("url"),
            "title": row.get("title") or row.get("url"),
            "created_at": row.get("created_at"),
            "depth": row.get("depth") or 1,
            "parent_url": row.get("parent_url"),
            "children": [],
        }
        for row in rows
    ]
    nodes.sort(key=lambda node: (node["depth"], node["id"] or 0))

    by_owner_url = {(node["owner"], node["url"]): node for node in nodes}
    roots: list[dict] = []
    for node in nodes:
        parent = by_owner_url.get((node["owner"], node["parent_url"]))
        if parent:
            parent["children"].append(node)
        else:
            roots.append(node)
    return roots


class AdminService:
    """Consulta las bases de datos locales para el panel de administración."""

    def __init__(self, repositories: dict[str, AdminRepository]):
        """
        Prepara el servicio del panel de administración.

        Args:
            repositories (dict[str, AdminRepository]): Repositorio de cada base de datos que
                se puede explorar.
        """
        self.repositories = repositories

    def get_table_view(self, db_key: str, table: str, limit: int) -> TableView:
        """
        Prepara los datos para mostrar una tabla de una base de datos.

        Si la base de datos o la tabla no existen, usa la primera. El número de filas se limita
        entre MIN_ROWS y MAX_ROWS.

        Args:
            db_key (str): Base de datos elegida.
            table (str): Tabla elegida.
            limit (int): Número de filas pedido.

        Returns:
            TableView: Datos de la tabla, o el error si el fichero no existe.
        """
        db_key = db_key if db_key in self.repositories else next(iter(self.repositories))
        repo = self.repositories[db_key]
        view = TableView(
            db=db_key,
            db_options=list(self.repositories),
            limit=max(MIN_ROWS, min(limit, MAX_ROWS)),
        )

        if not repo.exists():
            view.error_key = "db.error_missing_db"
            view.error_params = {"path": str(repo.db_path)}
            return view

        view.tables = repo.list_tables()
        view.selected_table = (
            table if table in view.tables else (view.tables[0] if view.tables else "")
        )
        if not view.selected_table:
            return view

        view.row_count = repo.count_rows(view.selected_table)
        if (db_key, view.selected_table) == URL_TREE_TABLE:
            view.is_url_tree = True
            view.url_tree = _build_url_tree(repo.get_rows(view.selected_table, view.limit))
        else:
            view.columns = repo.get_columns(view.selected_table)
            view.rows = repo.get_rows(view.selected_table, view.limit)
        return view
