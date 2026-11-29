# Resultados del benchmark de recuperación en inglés

12 preguntas en inglés (6 exactas y 6 conceptuales) sobre la Wikipedia en inglés del sistema solar y de la Unión Europea, con multilingual-e5-small. Se recuperan 20 fragmentos por pregunta. Entre corchetes, el intervalo de confianza del 95 %.

| Configuración | Recall@1 | Recall@5 | Recall@20 | MRR | Recall@5 exactas | Recall@5 conceptuales |
|---|---|---|---|---|---|---|
| Vectorial | 42% | **67%** [42%–92%] | 100% | 0.54 | 100% | 33% |
| BM25 (stemmer en español) | 0% | **50%** [25%–75%] | 83% | 0.25 | 50% | 50% |
| BM25 (stemmer en inglés) | 17% | **50%** [25%–75%] | 92% | 0.35 | 50% | 50% |
| Híbrida (stemmer en español) | 33% | **83%** [58%–100%] | 92% | 0.50 | 100% | 67% |
| Híbrida (stemmer en inglés) | 33% | **75%** [50%–100%] | 100% | 0.50 | 100% | 50% |

## Comparación con las mismas fuentes en español

25 preguntas en español sobre la Wikipedia en español del sistema solar y de la Unión Europea, del benchmark en español.

| Configuración | Recall@5 inglés | Recall@5 español | Recall@20 inglés | Recall@20 español |
|---|---|---|---|---|
| Vectorial | 67% | 80% | 100% | 96% |
| BM25 (stemmer en español) | 50% | 80% | 83% | 96% |
| Híbrida (stemmer en español) | 83% | 84% | 92% | 96% |

## Preguntas sin la evidencia entre los 5 primeros fragmentos (búsqueda híbrida de la aplicación)

- en-ss-03: Where does the Sun's influence end?
- en-ue-03: Which body is in charge of watching the external frontiers?
