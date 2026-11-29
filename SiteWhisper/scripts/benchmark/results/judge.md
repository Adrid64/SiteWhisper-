# Evaluación de las respuestas con un LLM como juez

61 preguntas. Respuestas generadas con gemini-2.5-flash (búsqueda híbrida, multilingual-e5-small) y juzgadas por openai/gpt-oss-120b frente a la respuesta de referencia. Puntuación de 1 a 5; entre corchetes, el intervalo de confianza del 95 % de la media.

| Criterio | Todas | Exactas | Conceptuales | Puntuación ≥ 4 |
|---|---|---|---|---|
| Grounding | 4.95 [4.89–5.00] | 4.96 [4.89–5.00] | 4.94 [4.85–5.00] | 100% |
| Faithfulness | 4.98 [4.95–5.00] | 5.00 [5.00–5.00] | 4.97 [4.91–5.00] | 100% |
| Completeness | 4.85 [4.69–4.97] | 4.93 [4.78–5.00] | 4.79 [4.56–4.97] | 95% |
| Nuggets | 4.90 [4.77–5.00] | 4.96 [4.89–5.00] | 4.85 [4.65–5.00] | 97% |

Preguntas con algún criterio puntuado con 2 o menos:

- ue-13 · ¿La Unión Europea tiene una ciudad oficial como sede principal? — Completeness 2: No aborda el hecho de que los tratados no designan una sede oficial; solo menciona el carácter de facto de Bruselas, por lo que la respuesta está incompleta respecto a la pregunta.; Nuggets 2: Incluye el dato de que Bruselas es de facto la capital, pero falta el hecho clave de que no hay una ciudad oficial designada por los tratados.
