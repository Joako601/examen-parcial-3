# Examen del tercer parcial: auditoría de un dashboard financiero

Estudiante: Joaquín Uriona

## 1. Ejecución

Se necesita Git y Python 3.10 o superior (verificado con Python 3.13). No hay variables de ambiente ni configuración adicional.

```bash
git clone <URL-de-este-repositorio> examen
cd examen
python3 -m venv .venv
source .venv/bin/activate        # En Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt
pytest
uvicorn app.main:app --reload
```

La aplicación queda en http://127.0.0.1:8000 y GraphiQL en http://127.0.0.1:8000/graphql. Si el puerto 8000 está ocupado, agregá `--port 8001`. En GraphiQL se autoriza desde el panel Headers con `{ "Authorization": "Bearer admin-empresa-a" }`.

| Token de demostración | Empresa | Permisos |
| --- | --- | --- |
| `admin-empresa-a` | A | `accounts.read`, `transactions.read`, `transactions.write` |
| `consulta-empresa-a` | A | `accounts.read`, `transactions.read` |
| `admin-empresa-b` | B | los tres |
| `sin-lectura-empresa-a` | A | ninguno |

El resultado esperado de `pytest` es `15 passed`, sin fallas ni omisiones (el aviso de deprecación de Starlette no cuenta). Los datos viven en memoria, así que para volver al estado inicial hay que reiniciar el servidor.

## 2. Diagnóstico y decisiones

### TODO 0: diagnóstico inicial

La ejecución inicial de `pytest` dio 4 correctas, 8 fallidas y 3 omitidas.

| Síntoma reproducido | Evidencia | Hipótesis inicial |
| --- | --- | --- |
| Banco del 1 al 7 abre en 1000.00, cierra en 11249.00 y devuelve 4 días | Consulta GraphQL | La serie suma movimientos inactivos, ignora los anteriores y solo recorre días con datos |
| Empresa A lee `account-b-private` (cierre 7500.00) y `account-a-closed` | Consulta GraphQL | El servicio solo comprueba que la cuenta exista |
| La misma llave crea `tx-100` y `tx-101` | Dos mutaciones iguales | El almacén guarda la llave pero nunca la busca |
| La respuesta lenta reemplaza al período más reciente | Navegador automatizado (Chromium) | El dashboard pinta cualquier respuesta que llegue |

El orden de trabajo fue aislamiento, serie, idempotencia, respuestas fuera de orden, pruebas y README, porque la fuga de datos entre empresas era el defecto de mayor daño y la serie y las mutaciones pasan por la misma validación de cuenta.

### TODO 1: aislamiento entre empresas

La causa era que `get_account_for_session` solo rechazaba cuentas inexistentes. Ahora rechaza también las inactivas y las de otra empresa con el mismo mensaje, `Cuenta no disponible`, y como consultas y mutaciones usan esa función, la regla queda en un solo lugar. Descarté filtrar en los resolvers de GraphQL porque habría que repetir la regla en cada operación y una nueva podría olvidarla. Lo confirman `test_foreign_account_is_not_visible`, `test_inactive_account_is_not_available` y `test_foreign_company_cannot_write_and_store_stays_unchanged`.

### TODO 2: serie financiera

Había tres causas: los movimientos anteriores a `fromDate` no ajustaban el saldo inicial, no se revisaba `is_active` y los puntos salían de las llaves del diccionario de días. La solución recorre los movimientos una vez (descarta inactivos y posteriores, acumula los anteriores y agrupa el resto) y después recorre el calendario completo, siempre con `Decimal`. Descarté rellenar los huecos en el navegador, ya que la API seguiría entregando una serie incompleta a otros clientes. Lo confirman las pruebas visibles de Banco, Caja y Ahorro, además de la prueba propia de un solo día.

### TODO 3: idempotencia

`Store.create_transaction` ignoraba la llave. Ahora busca, compara e inserta dentro del mismo `with self._lock`, de modo que dos reintentos simultáneos no pueden insertar ambos. Si cuenta, fecha, tipo e importe coinciden devuelve el movimiento existente, y si algo cambia lanza `ValidationError` con la frase `otros datos`. La llave es única por empresa, así una empresa no bloquea las llaves de otra ni puede deducir cuáles usó. Descarté la llave global por ese motivo y también comparar el texto del importe, porque `"25"` y `"25.00"` representan la misma operación. De paso, `NaN` e `Infinity` ahora responden `Importe inválido`. La búsqueda es lineal, suficiente para un almacén en memoria, aunque en una base de datos correspondería una restricción única sobre empresa y llave.

### TODO 4: respuestas fuera de orden

`loadSeries` pintaba cada respuesta sin comprobar si seguía vigente. Ahora cada consulta recibe un número de secuencia y un `AbortController`: al iniciar otra, el navegador cancela la anterior, y si de todos modos llega algo viejo (resultado o error), se descarta por su número, así que el `AbortError` nunca limpia el resultado nuevo. La cancelación ocurre en el cliente y no garantiza que el servidor deje de calcular, algo aceptable porque es una lectura.

El mismo defecto aparecía al cambiar de sesión: con una petición lenta de Ana en curso, al elegir a Samuel (sin permisos) volvían a verse los datos de Ana. Por eso `loadAccounts` también cancela la serie pendiente, limpia la pantalla y numera sus propias respuestas. Descarté deshabilitar el botón durante la consulta porque impediría cambiar de período y no cubre los selectores de cuenta y sesión.

Se comprobó en Chromium: tras pedir del 1 al 7 con 1.2 s y enseguida del 4 al 7 sin retraso, a los 1.8 s seguía el período 4 al 7 con saldo inicial 1400.00.

### TODO 5: pruebas propias

Las tres pruebas de `tests/test_student.py` cubren un período de un solo día con un movimiento inactivo y otro posterior, una escritura entre empresas que no debe insertar filas, y un reintento con el importe escrito distinto junto a una llave nueva. Descarté probar las funciones internas directamente, porque pasando por GraphQL se verifica también el mensaje que recibe el cliente.

### TODO 6: documentación

Este archivo reúne la ejecución, el diagnóstico, los resultados y la decisión arquitectónica.

## 3. Resultados

`pytest` termina con `15 passed`. Banco del 1 al 7 de noviembre de 2026 abre en 1200.00 y cierra en 1450.00. El 3 de noviembre no tiene movimientos activos (el de 9999.00 está inactivo), por lo que aparece con ingresos, egresos y net en 0.00 y conserva el saldo de 1400.00. Al repetir `exam-key-001` en un servidor recién iniciado, ambos envíos devuelven `tx-100`.

## 4. Decisión arquitectónica

Para avisar que una cuenta entró en números rojos usaría una cola para el trabajo interno y SSE (Server-Sent Events) hacia el navegador.

1. El servicio guarda el movimiento y, en la misma transacción de base de datos, un evento en una tabla outbox.
2. Un publicador envía el evento a una cola.
3. Un worker recalcula el saldo y, si pasa de cero o positivo a negativo, guarda una notificación.
4. La notificación se publica por publicación/suscripción a las instancias web.
5. Cada instancia la envía por SSE solo a las sesiones de esa empresa que tengan permiso de lectura.

La cola y la publicación/suscripción son comunicación interna entre procesos del backend, mientras que SSE es el transporte hasta el navegador. Elijo SSE porque el aviso viaja en una sola dirección y `EventSource` reconecta solo. WebSocket tendría sentido si el navegador necesitara enviar mensajes continuos, y el polling dejaría un retraso igual al intervalo, aunque sirve como respaldo.

Si el navegador está desconectado, la notificación sigue guardada y al reconectar envía `Last-Event-ID` para recibir las pendientes. Si el que está caído es el worker, el mensaje permanece en la cola hasta que lo confirme, y tras varios fallos pasa a una cola de mensajes fallidos.

Como la cola puede entregar dos veces, cada evento lleva un `eventId` y el worker lo registra con una restricción única en la misma transacción que crea la notificación, así un duplicado se confirma sin repetir el efecto. El navegador además ignora los identificadores que ya mostró.

## 5. Uso responsable de IA

Utilicé Claude (Anthropic) para reproducir los síntomas, escribir las correcciones y las pruebas, y redactar este README. En la revisión se amplió la corrección del dashboard, porque proteger solo `loadSeries` ante clics repetidos no explicaba el cambio de sesión, y se agregó la validación de `NaN` e `Infinity`. Las invariantes se comprobaron con las pruebas visibles sin modificar, las tres pruebas propias, consultas GraphQL antes y después, y la reproducción en Chromium.
