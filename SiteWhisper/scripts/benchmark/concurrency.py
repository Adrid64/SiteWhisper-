"""Rendimiento de la aplicación en marcha con varios usuarios a la vez.

Cada usuario es un visitante anónimo con su propia sesión. Para cada número de usuarios
simultáneos (por defecto 1, 5 y 10) se mide:

- Ingesta: lo que tarda cada usuario en analizar la misma página, desde que envía la URL hasta
  que el servidor le redirige al chat.
- Respuesta durante las ingestas: el tiempo de respuesta de la página de inicio, que otro
  visitante pide cada medio segundo mientras los demás analizan su página. Si el servidor se
  bloqueara, este tiempo crecería tanto como las ingestas.
- Preguntas (con --preguntas): el tiempo hasta el primer trozo de la respuesta y hasta el final,
  con todos los usuarios preguntando a la vez. Usa el modelo por defecto y consume cuota de su
  API, así que entre una tanda y otra se espera un minuto.

Uso (con la aplicación en marcha):
    python scripts/benchmark/concurrency.py [--base http://localhost:8000] [--usuarios 1,5,10]
                                            [--preguntas]
"""

import argparse
import asyncio
import json
import statistics
import time
from pathlib import Path

import httpx

RESULTS_DIR = Path(__file__).resolve().parent / "results"
PAGE = "https://es.wikipedia.org/wiki/Sistema_solar"
QUESTION = "¿Cuántos planetas tiene el sistema solar?"
PROBE_INTERVAL_S = 0.5
QUOTA_PAUSE_S = 65


async def ingest(client: httpx.AsyncClient) -> dict:
    """Analiza la página como un visitante y devuelve el tiempo y la URL del chat."""
    await client.get("/")
    start = time.perf_counter()
    response = await client.post("/url", data={"url": PAGE, "origin": "index"})
    elapsed = time.perf_counter() - start
    location = response.headers.get("location", "")
    ok = response.status_code in (302, 303) and "url=" in location
    chat_url = httpx.URL(location).params.get("url") if ok else None
    return {"ok": ok, "seconds": elapsed, "chat_url": chat_url}


async def probe(client: httpx.AsyncClient, done: asyncio.Event) -> list[float]:
    """Pide la página de inicio cada medio segundo mientras dura la tanda."""
    times = []
    while not done.is_set():
        start = time.perf_counter()
        await client.get("/")
        times.append(time.perf_counter() - start)
        await asyncio.sleep(PROBE_INTERVAL_S)
    return times


async def ask(client: httpx.AsyncClient, chat_url: str) -> dict:
    """Hace la pregunta y mide el primer trozo de texto y el final de la respuesta."""
    start = time.perf_counter()
    first = None
    complete = False
    data = {"question": QUESTION, "url": chat_url}
    async with client.stream("POST", "/chat/stream", data=data) as r:
        async for line in r.aiter_lines():
            if line.startswith("data:") and first is None:
                first = time.perf_counter() - start
            if line.startswith("event: complete"):
                complete = True
    total = time.perf_counter() - start
    return {"ok": r.status_code == 200 and complete, "first": first, "total": total}


def summary(values: list[float]) -> dict:
    """
    Calcula la mediana y el máximo de una lista de tiempos, o devuelve un diccionario vacío si
    no hay ninguno.
    """
    return {"median": statistics.median(values), "max": max(values)} if values else {}


async def level(base: str, users: int, questions: bool) -> dict:
    """
    Mide una tanda con ``users`` visitantes a la vez: sus ingestas, la página de inicio
    mientras tanto y, si ``questions`` es verdadero, sus preguntas.
    """
    clients = [httpx.AsyncClient(base_url=base, timeout=600) for _ in range(users)]
    async with httpx.AsyncClient(base_url=base, timeout=60) as observer:
        try:
            done = asyncio.Event()
            watching = asyncio.create_task(probe(observer, done))
            ingests = await asyncio.gather(*(ingest(c) for c in clients))
            done.set()
            probe_times = await watching
            result = {
                "users": users,
                "ingest_ok": sum(i["ok"] for i in ingests),
                "ingest": summary([i["seconds"] for i in ingests if i["ok"]]),
                "home": summary(probe_times),
            }
            if questions:
                ready = [(c, i["chat_url"]) for c, i in zip(clients, ingests) if i["ok"]]
                answers = await asyncio.gather(*(ask(c, url) for c, url in ready))
                result["answers_ok"] = sum(a["ok"] for a in answers)
                result["first"] = summary([a["first"] for a in answers if a["ok"] and a["first"]])
                result["total"] = summary([a["total"] for a in answers if a["ok"]])
            return result
        finally:
            for c in clients:
                await c.aclose()


def fmt(stats: dict, unit: float = 1, digits: int = 1) -> str:
    """
    Formatea unos tiempos como «mediana / máximo», en la unidad y con los decimales indicados.
    """
    if not stats:
        return "-"
    return f"{stats['median'] * unit:.{digits}f} / {stats['max'] * unit:.{digits}f}"


def write_report(base: str, idle: float, results: list[dict], questions: bool) -> str:
    """Escribe results/concurrency.md con la tabla de resultados y devuelve su texto."""
    lines = [
        "# Rendimiento con varios usuarios a la vez",
        "",
        f"Página analizada por cada usuario: {PAGE}. Cada usuario es un visitante anónimo. "
        f"Mediana / máximo. La página de inicio tarda {idle * 1000:.0f} ms sin carga.",
        "",
        "| Usuarios | Ingestas correctas | Ingesta (s) | Inicio durante las ingestas (ms) |"
        + (" Respuestas correctas | Primer texto (s) | Respuesta completa (s) |"
           if questions else ""),
        "|---|---|---|---|" + ("---|---|---|" if questions else ""),
    ]
    for r in results:
        row = (f"| {r['users']} | {r['ingest_ok']} de {r['users']} | {fmt(r['ingest'])} | "
               f"{fmt(r['home'], 1000, 0)} |")
        if questions:
            row += (f" {r['answers_ok']} de {r['ingest_ok']} | {fmt(r['first'])} | "
                    f"{fmt(r['total'])} |")
        lines.append(row)
    report = "\n".join(lines) + "\n"
    RESULTS_DIR.mkdir(exist_ok=True)
    (RESULTS_DIR / "concurrency.md").write_text(report, encoding="utf-8")
    (RESULTS_DIR / "concurrency.json").write_text(
        json.dumps(
            {"base": base, "idle_home_s": idle, "levels": results}, ensure_ascii=False, indent=1
        ),
        encoding="utf-8",
    )
    return report


async def main() -> None:
    """Mide el inicio sin carga y cada tanda de usuarios, y escribe el informe."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--base", default="http://localhost:8000", help="dirección de la aplicación"
    )
    parser.add_argument("--usuarios", default="1,5,10", help="números de usuarios simultáneos")
    parser.add_argument(
        "--preguntas", action="store_true", help="mide también las preguntas (usa la API)"
    )
    args = parser.parse_args()

    async with httpx.AsyncClient(base_url=args.base, timeout=60) as client:
        await client.get("/")
        idle_times = []
        for _ in range(10):
            start = time.perf_counter()
            await client.get("/")
            idle_times.append(time.perf_counter() - start)
    idle = statistics.median(idle_times)

    results = []
    for n, users in enumerate(int(u) for u in args.usuarios.split(",")):
        if n and args.preguntas:
            await asyncio.sleep(QUOTA_PAUSE_S)
        print(f"{users} usuario(s)...", flush=True)
        results.append(await level(args.base, users, args.preguntas))
    print(write_report(args.base, idle, results, args.preguntas))


if __name__ == "__main__":
    asyncio.run(main())
