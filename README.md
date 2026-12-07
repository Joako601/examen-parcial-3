# Examen del tercer parcial: auditoría de un dashboard financiero

Estudiante: Joaquín Uriona

## 1. Ejecución

Se necesita Git junto con Python 3.10 o superior (verificado con Python 3.13), no hay variables de ambiente ni configuración adicional.

```bash
git clone https://github.com/Joako601/examen-parcial-3.git examen
cd examen
python3 -m venv .venv
source .venv/bin/activate        # En Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt
pytest
uvicorn app.main:app --reload
```

La aplicación queda en http://127.0.0.1:8000, mientras que GraphiQL está en http://127.0.0.1:8000/graphql, si el puerto 8000 está ocupado se agrega `--port 8001`, además en GraphiQL se autoriza desde el panel Headers con `{ "Authorization": "Bearer admin-empresa-a" }`.

| Token de demostración | Empresa | Permisos |
| --- | --- | --- |
| `admin-empresa-a` | A | `accounts.read`, `transactions.read`, `transactions.write` |
| `consulta-empresa-a` | A | `accounts.read`, `transactions.read` |
| `admin-empresa-b` | B | los tres |
| `sin-lectura-empresa-a` | A | ninguno |

El resultado esperado de `pytest` es `15 passed`, sin fallas ni omisiones (el aviso de deprecación de Starlette no cuenta), además los datos viven en memoria, así que para volver al estado inicial hay que reiniciar el servidor.

### Comandos para Linux

Si Git o Python no están instalados, se instalan con el gestor de paquetes de cada distribución:

```bash
# Arch Linux
sudo pacman -S git python

# Debian / Ubuntu
sudo apt install git python3 python3-venv

# Fedora
sudo dnf install git python3
```

Después se ejecutan los comandos de arriba en una terminal, desde la carpeta del proyecto:

```bash
python3 -m venv .venv
source .venv/bin/activate        # con fish: source .venv/bin/activate.fish
python -m pip install -r requirements.txt
pytest
uvicorn app.main:app --reload
```

Para detener el servidor se usa `Ctrl+C`, para salir del ambiente virtual se usa `deactivate`.

## 2. Diagnóstico y decisiones

### TODO 0: diagnóstico inicial

La ejecución inicial de `pytest` dio 4 correctas, 8 fallidas, 3 omitidas.

| Síntoma reproducido | Evidencia | Hipótesis inicial |
| --- | --- | --- |
| Banco del 1 al 7 abre en 1000.00, cierra en 11249.00, devuelve 4 días | Consulta GraphQL | La serie suma movimientos inactivos, ignora los anteriores, además solo recorre días con datos |
| Empresa A lee `account-b-private` (cierre 7500.00), también `account-a-closed` | Consulta GraphQL | El servicio solo comprueba que la cuenta exista |
| La misma llave crea `tx-100`, luego `tx-101` | Dos mutaciones iguales | El almacén guarda la llave pero nunca la busca |
| La respuesta lenta reemplaza al período más reciente | Navegador automatizado (Chromium) | El dashboard pinta cualquier respuesta que llegue |

El orden de trabajo fue aislamiento, serie, idempotencia, respuestas fuera de orden, pruebas, README, porque la fuga de datos entre empresas era el defecto de mayor daño, además la serie junto con las mutaciones pasan por la misma validación de cuenta.

### TODO 1: aislamiento entre empresas

La causa era que `get_account_for_session` solo rechazaba cuentas inexistentes, ahora rechaza también las inactivas junto con las de otra empresa, siempre con el mismo mensaje, `Cuenta no disponible`, como tanto las consultas como las mutaciones usan esa función, la regla queda en un solo lugar, descarté filtrar en los resolvers de GraphQL porque habría que repetir la regla en cada operación, además una nueva podría olvidarla, lo confirman `test_foreign_account_is_not_visible`, `test_inactive_account_is_not_available`, junto con `test_foreign_company_cannot_write_and_store_stays_unchanged`.

### TODO 2: serie financiera

Había tres causas: los movimientos anteriores a `fromDate` no ajustaban el saldo inicial, no se revisaba `is_active`, además los puntos salían de las llaves del diccionario de días, por eso la solución recorre los movimientos una vez (descarta inactivos junto con posteriores, acumula los anteriores, agrupa el resto), después recorre el calendario completo, siempre con `Decimal`, descarté rellenar los huecos en el navegador, ya que la API seguiría entregando una serie incompleta a otros clientes, lo confirman las pruebas visibles de Banco, Caja, Ahorro, además de la prueba propia de un solo día.

### TODO 3: idempotencia

`Store.create_transaction` ignoraba la llave, ahora busca, compara, inserta dentro del mismo `with self._lock`, de modo que dos reintentos simultáneos no pueden insertar ambos, si cuenta, fecha, tipo, importe coinciden devuelve el movimiento existente, pero si algo cambia lanza `ValidationError` con la frase `otros datos`, la llave es única por empresa, así una empresa no bloquea las llaves de otra ni puede deducir cuáles usó, por ese motivo descarté la llave global, también descarté comparar el texto del importe, porque `"25"` equivale a `"25.00"` como la misma operación, de paso, `NaN` junto con `Infinity` ahora responden `Importe inválido`, por último, la búsqueda es lineal, suficiente para un almacén en memoria, aunque en una base de datos correspondería una restricción única sobre el par empresa-llave.

### TODO 4: respuestas fuera de orden

`loadSeries` pintaba cada respuesta sin comprobar si seguía vigente, ahora cada consulta recibe un número de secuencia junto con un `AbortController`: al iniciar otra, el navegador cancela la anterior, además si de todos modos llega algo viejo (resultado o error), se descarta por su número, así que el `AbortError` nunca limpia el resultado nuevo, la cancelación ocurre en el cliente, pero no garantiza que el servidor deje de calcular, algo aceptable porque es una lectura.

El mismo defecto aparecía al cambiar de sesión: con una petición lenta de Ana en curso, al elegir a Samuel (sin permisos) volvían a verse los datos de Ana, por eso `loadAccounts` también cancela la serie pendiente, limpia la pantalla, además numera sus propias respuestas, descarté deshabilitar el botón durante la consulta porque impediría cambiar de período, sin contar que no cubre los selectores de cuenta ni de sesión.

Se comprobó en Chromium: tras pedir del 1 al 7 con 1.2 s, enseguida del 4 al 7 sin retraso, a los 1.8 s seguía el período 4 al 7 con saldo inicial 1400.00.

### TODO 5: pruebas propias

Las tres pruebas de `tests/test_student.py` cubren un período de un solo día con un movimiento inactivo junto con otro posterior, una escritura entre empresas que no debe insertar filas, además de un reintento con el importe escrito distinto junto a una llave nueva, descarté probar las funciones internas directamente, porque pasando por GraphQL se verifica también el mensaje que recibe el cliente.

### TODO 6: documentación

Este archivo reúne la ejecución, el diagnóstico, los resultados, además de la decisión arquitectónica.

## 3. Resultados

`pytest` termina con `15 passed`, Banco del 1 al 7 de noviembre de 2026 abre en 1200.00, cierra en 1450.00, el 3 de noviembre no tiene movimientos activos (el de 9999.00 está inactivo), por lo que aparece con ingresos, egresos, net en 0.00, además conserva el saldo de 1400.00, por último, al repetir `exam-key-001` en un servidor recién iniciado, ambos envíos devuelven `tx-100`.

## 4. Decisión arquitectónica

Para avisar que una cuenta entró en números rojos usaría una cola para el trabajo interno, junto con SSE (Server-Sent Events) hacia el navegador.

1. El servicio guarda el movimiento, junto con un evento en una tabla outbox, dentro de la misma transacción de base de datos.
2. Un publicador envía el evento a una cola.
3. Un worker recalcula el saldo, luego, si pasa de cero o positivo a negativo, guarda una notificación.
4. La notificación se publica por publicación/suscripción a las instancias web.
5. Cada instancia la envía por SSE solo a las sesiones de esa empresa que tengan permiso de lectura.

La cola junto con la publicación/suscripción son comunicación interna entre procesos del backend, mientras que SSE es el transporte hasta el navegador, elijo SSE porque el aviso viaja en una sola dirección, además `EventSource` reconecta solo, WebSocket tendría sentido si el navegador necesitara enviar mensajes continuos, mientras que el polling dejaría un retraso igual al intervalo, aunque sirve como respaldo.

Si el navegador está desconectado, la notificación sigue guardada, al reconectar el navegador envía `Last-Event-ID` para recibir las pendientes, en cambio, si el que está caído es el worker, el mensaje permanece en la cola hasta que lo confirme, después de varios fallos pasa a una cola de mensajes fallidos.

Como la cola puede entregar dos veces, cada evento lleva un `eventId`, el worker lo registra con una restricción única en la misma transacción que crea la notificación, así un duplicado se confirma sin repetir el efecto, además el navegador ignora los identificadores que ya mostró.

## 5. Uso responsable de IA

Utilicé al final una AI por varios temas que no considere abuso de la misma, primero mi sistema es Arch-Linux, todavia no me se los comandos, por eso me apoye de la misma, ademas que me apoye luego de realizar las pruebas, junto con lo que solicitaba el maestro, me ayude un poco porque todavia nose mucho sobre automatizacion de test con codigo, por lo que me apoye de eso aunque no lo use mucho, por ultimo en la redaccion, ortografia del documento presentado porque siempre fui malo en la ortografia, gracias por leer hasta aca maestro, no tuve que corregir codigo de la AI, pero si le pedi cambios en la redaccion del README, para comprobar que todo funcionaba corri pytest con 15 pruebas correctas, ademas revise en mi navegador que el dashboard no mostrara datos viejos.