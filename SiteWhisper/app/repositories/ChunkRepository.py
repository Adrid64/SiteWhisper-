"""Fragmentos de todas las fuentes, con sus vectores, en una colección de ChromaDB."""

import time
import uuid

from chromadb.api import ClientAPI

from app.models.RagModel import RetrievedChunk


def _now() -> int:
    """
    Obtiene la hora actual, que se guarda con cada fragmento.

    Returns:
        int: Segundos desde 1970.
    """
    return int(time.time())


def _root_filter(owner: str, root_id: int) -> dict:
    """
    Crea el filtro de ChromaDB para los fragmentos de un propietario y una fuente.

    Args:
        owner (str): Email del usuario o ID del visitante anónimo.
        root_id (int): ID en url.db de la URL raíz del rastreo.

    Returns:
        dict: Filtro ``where`` de ChromaDB.
    """
    return {"$and": [{"owner": owner}, {"root_source": root_id}]}


def _to_chunks(
    ids: list[str], documents: list[str], metadatas: list[dict]
) -> list[RetrievedChunk]:
    """
    Convierte el resultado de ChromaDB en fragmentos con su página de origen.

    Args:
        ids (list[str]): IDs de ChromaDB.
        documents (list[str]): Textos de los fragmentos.
        metadatas (list[dict]): Metadatos de cada fragmento.

    Returns:
        list[RetrievedChunk]: Fragmentos con su página de origen.
    """
    return [
        RetrievedChunk(text=text, url=meta.get("source", ""), title=meta.get("title"), id=chunk_id)
        for chunk_id, text, meta in zip(ids, documents, metadatas)
    ]


class ChunkRepository:
    """
    Da acceso a la colección de ChromaDB con los fragmentos de todas las webs y documentos
    procesados.

    Todos los usuarios comparten la colección. Cada fragmento lleva en sus metadatos su dueño
    y el ID en url.db de la URL raíz del rastreo.
    """

    def __init__(self, client: ClientAPI, collection_name: str):
        """
        Abre (o crea) la colección en el cliente de ChromaDB, que es HTTP en la aplicación y en
        memoria en los tests.

        Args:
            client (ClientAPI): Cliente de ChromaDB.
            collection_name (str): Nombre de la colección.
        """
        self._collection = client.get_or_create_collection(name=collection_name)
        self._batch_size = client.get_max_batch_size()

    def _delete_ids(self, ids: list[str]) -> None:
        """
        Borra los fragmentos con esos IDs en lotes del tamaño máximo que admite ChromaDB.

        Args:
            ids (list[str]): IDs de los fragmentos.
        """
        for start in range(0, len(ids), self._batch_size):
            self._collection.delete(ids=ids[start:start + self._batch_size])

    def add(
        self,
        chunks: list[str],
        embeddings: list[list[float]],
        metadatas: list[dict],
        owner: str,
        root_id: int,
        is_anonymous: bool,
    ) -> list[str]:
        """
        Guarda fragmentos en lotes del tamaño máximo que admite ChromaDB. Si falla un lote, se
        quitan los ya guardados: o se guardan todos o ninguno.

        Args:
            chunks (list[str]): Textos de los fragmentos.
            embeddings (list[list[float]]): Vector de cada fragmento.
            metadatas (list[dict]): Metadatos de cada fragmento.
            owner (str): Email del usuario o ID del visitante anónimo.
            root_id (int): ID en url.db de la URL raíz del rastreo.
            is_anonymous (bool): Si el dueño es un visitante anónimo.

        Returns:
            list[str]: IDs de los fragmentos.

        Raises:
            Exception: Si ChromaDB falla al guardar un lote.
        """
        common = {
            "owner": owner,
            "root_source": root_id,
            "is_anonymous": int(is_anonymous),
            "ingested_at": _now(),
        }
        full_metadatas = [
            {**{k: v for k, v in meta.items() if v is not None}, **common} for meta in metadatas
        ]
        ids = [f"chunk_{uuid.uuid4()}" for _ in chunks]

        try:
            for start in range(0, len(chunks), self._batch_size):
                end = start + self._batch_size
                self._collection.add(
                    ids=ids[start:end],
                    embeddings=embeddings[start:end],
                    documents=chunks[start:end],
                    metadatas=full_metadatas[start:end],
                )
        except Exception:
            self._delete_ids(ids)
            raise
        return ids

    def replace(
        self,
        chunks: list[str],
        embeddings: list[list[float]],
        metadatas: list[dict],
        owner: str,
        root_id: int,
        is_anonymous: bool,
    ) -> None:
        """
        Sustituye los fragmentos de un rastreo por otros nuevos.

        Los antiguos se borran solo cuando los nuevos ya están guardados, así que si
        algo falla el rastreo conserva su contenido anterior.

        Args:
            chunks (list[str]): Textos de los fragmentos.
            embeddings (list[list[float]]): Vector de cada fragmento.
            metadatas (list[dict]): Metadatos de cada fragmento.
            owner (str): Email del usuario o ID del visitante anónimo.
            root_id (int): ID en url.db de la URL raíz del rastreo.
            is_anonymous (bool): Si el dueño es un visitante anónimo.

        Raises:
            Exception: Si ChromaDB falla al guardar un lote.
        """
        old_ids = self.get_ids(owner, root_id)
        self.add(chunks, embeddings, metadatas, owner, root_id, is_anonymous)
        self._delete_ids(old_ids)

    def search(
        self, query_embedding: list[float], owner: str, root_id: int, n_results: int
    ) -> list[RetrievedChunk]:
        """
        Busca los fragmentos de un rastreo más parecidos a la pregunta.

        Args:
            query_embedding (list[float]): Vector de la pregunta.
            owner (str): Email del usuario o ID del visitante anónimo.
            root_id (int): ID en url.db de la URL raíz del rastreo.
            n_results (int): Número máximo de fragmentos.

        Returns:
            list[RetrievedChunk]: Fragmentos con su página de origen, del más parecido al
                menos.
        """
        results = self._collection.query(
            query_embeddings=[query_embedding],
            n_results=n_results,
            where=_root_filter(owner, root_id),
            include=["documents", "metadatas"],
        )
        return _to_chunks(results["ids"][0], results["documents"][0], results["metadatas"][0])

    def get_ids(self, owner: str, root_id: int) -> list[str]:
        """
        Lista los IDs de los fragmentos de un rastreo, sin traer sus textos.

        Args:
            owner (str): Email del usuario o ID del visitante anónimo.
            root_id (int): ID en url.db de la URL raíz del rastreo.

        Returns:
            list[str]: IDs de los fragmentos.
        """
        return self._collection.get(where=_root_filter(owner, root_id), include=[])["ids"]

    def get_all(self, owner: str, root_id: int) -> list[RetrievedChunk]:
        """
        Lee todos los fragmentos de un rastreo, para indexarlos por palabras clave.

        Args:
            owner (str): Email del usuario o ID del visitante anónimo.
            root_id (int): ID en url.db de la URL raíz del rastreo.

        Returns:
            list[RetrievedChunk]: Fragmentos con su página de origen.
        """
        results = self._collection.get(
            where=_root_filter(owner, root_id), include=["documents", "metadatas"]
        )
        return _to_chunks(results["ids"], results["documents"], results["metadatas"])

    def exists(self, owner: str, root_id: int) -> bool:
        """
        Indica si hay al menos un fragmento del dueño para ese rastreo.

        Args:
            owner (str): Email del usuario o ID del visitante anónimo.
            root_id (int): ID en url.db de la URL raíz del rastreo.

        Returns:
            bool: True si hay alguno.
        """
        results = self._collection.get(where=_root_filter(owner, root_id), limit=1, include=[])
        return bool(results["ids"])

    def reassign(self, old_owner: str, new_owner: str, old_root_id: int, new_root_id: int) -> int:
        """
        Cambia el dueño y la URL raíz de los fragmentos de un rastreo, al pasar el chat de un
        visitante anónimo a su cuenta.

        Args:
            old_owner (str): Dueño actual.
            new_owner (str): Dueño nuevo.
            old_root_id (int): ID actual de la URL raíz.
            new_root_id (int): ID nuevo de la URL raíz.

        Returns:
            int: Número de fragmentos reasignados.
        """
        results = self._collection.get(
            where=_root_filter(old_owner, old_root_id), include=["metadatas"]
        )
        ids = results["ids"]
        metadatas = [
            {**meta, "owner": new_owner, "root_source": new_root_id, "is_anonymous": 0}
            for meta in results["metadatas"]
        ]
        for start in range(0, len(ids), self._batch_size):
            end = start + self._batch_size
            self._collection.update(ids=ids[start:end], metadatas=metadatas[start:end])
        return len(ids)

    def delete(self, owner: str, root_id: int) -> None:
        """
        Borra todos los fragmentos del dueño para ese rastreo.

        Args:
            owner (str): Email del usuario o ID del visitante anónimo.
            root_id (int): ID en url.db de la URL raíz del rastreo.
        """
        self._collection.delete(where=_root_filter(owner, root_id))

    def delete_expired_anon(self, max_age_seconds: int) -> int:
        """
        Borra los fragmentos de visitantes anónimos más antiguos que el límite.

        Args:
            max_age_seconds (int): Antigüedad máxima, en segundos.

        Returns:
            int: Número de fragmentos borrados.
        """
        threshold = _now() - max_age_seconds
        expired = {"$and": [{"is_anonymous": 1}, {"ingested_at": {"$lt": threshold}}]}
        ids = self._collection.get(where=expired, include=[])["ids"]
        self._delete_ids(ids)
        return len(ids)
