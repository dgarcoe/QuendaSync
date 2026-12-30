# QuendaSync

[![Licencia GPLv3+](https://img.shields.io/badge/License-GPLv3%2B-blue.svg)](LICENSE)

Cliente de escritorio y consola para iniciar sesión con QuendAward Plus. Muestra el operador y sus reservas activas (indicativo especial, banda y modo). La ventana actualiza la lista cada 30 segundos. La consola muestra una consulta puntual. Actualiza primero el servidor y después el cliente. Cierra la sesión anterior e inicia sesión de nuevo para autorizar el permiso qso_write.

## Windows x64

Ejecuta QuendaSync.exe. El cliente recuerda el puerto UDP tras una escucha correcta. El indicador de escucha confirma que el puerto está abierto. Al recibir un mensaje muestra el último corresponsal y la hora UTC.

La tabla muestra 100 contactos por página del operador conectado. Selecciona una fila para consultar el motivo del estado. Reintentar da prioridad a un envío pendiente o repite una solicitud rechazada con la reserva original cuando procede. Los conflictos, borrados, ediciones y duplicados se revisan manualmente. Marcar resuelto cambia únicamente el estado local tras confirmar. Exportar pendientes genera una copia ADIF sin detener los envíos. Evita importar la copia si esos mismos contactos ya se han sincronizado.

### Compilar en Windows

Con Python 3.12 x64 instalado, ejecuta `./build.ps1` en PowerShell desde el repositorio. El script instala dependencias, ejecuta las pruebas, construye dist/QuendaSync.exe con PyInstaller y prueba la apertura de la ventana sin conexión. El flujo Windows de GitHub Actions permite solicitar la compilación manualmente y descargar el artefacto QuendaSync-Windows-x64 si la ejecución termina correctamente.

## Preparación del servidor

En la rama feature/quendasync-v1 de QuendAward_Plus, instalar requirements.txt y ejecutar python manage.py migrate. Registrar una vez desde python manage.py shell:

```python
from oauth2_provider.models import Application
Application.objects.get_or_create(
    client_id="quendasync",
    defaults=dict(name="QuendaSync", client_type="public",
                  authorization_grant_type="authorization-code",
                  redirect_uris="http://127.0.0.1:48921/callback",
                  skip_authorization=False),
)
```

El servidor debe reconocer HTTPS detrás del proxy. Probar primero en un entorno de pruebas cambiando BASE en quendasync.py a su URL HTTPS con sufijo /sync/. La configuración incluida apunta a ea1rfi.es/quendaward.

## Uso en el escritorio

Con Python 3.12 y un almacén seguro del sistema disponible para keyring:

```sh
python -m pip install -r requirements.txt
python desktop.py
```

Pulsa **Iniciar sesión** y autoriza en el navegador. La ventana mostrará el operador conectado. Para interrumpir la espera pulsa **Cancelar**. Para salir de tu cuenta pulsa **Cerrar sesión**. Cerrar la ventana conserva la sesión.

La ventana requiere Tkinter (en Debian y Ubuntu, python3-tk). Para seguir usando la consola ejecuta `python quendasync.py`. La siguiente ejecución renueva la sesión automáticamente. Si el navegador ya tiene abierta otra cuenta, comprueba el operador antes de autorizar.

Ejecuta `python quendasync.py logout` para revocar la sesión del cliente. La sesión web sigue abierta. También puedes revocar el acceso desde /quendaward/sync/sessions/ en el servidor.

La captura del código requiere que el puerto local 48921 esté libre. No se guarda la contraseña. La ventana de escritorio envía automáticamente los contactos nuevos que coinciden con la reserva.

## N1MM Logger+ en el mismo ordenador

1. Ejecuta `python desktop.py`. El monitor local funciona incluso sin iniciar sesión.
2. En N1MM+ abre Config → Config Ports… → Broadcast Data. Activa Contact Info (Contacts) con destino `127.0.0.1:12060`. Si ya tienes otros destinos, conserva los existentes y separa las direcciones con espacios.
3. Al guardar un QSO aparecerán hora, corresponsal, indicativo de estación, banda, modo y frecuencia TX si está disponible. Si el puerto está ocupado, usa otro en ambos programas y pulsa Escuchar.

El receptor conserva hasta 50 eventos en memoria para identificar repeticiones, ediciones y borrados por ID. Detener la escucha conserva la cola y no detiene los envíos pendientes. UDP puede perder mensajes. Mantén el log de N1MM como copia original.

## Sincronización

Antes de operar, inicia sesión y espera a que se muestre la reserva. Configura mycall en N1MM con el indicativo especial. Sin sesión solo hay vista local. Durante una caída de red se usa la última reserva consultada. El servidor comprueba de nuevo el operador, la reserva original, la hora UTC, la banda, el modo y la frecuencia si se proporciona. No reasigna contactos a reservas posteriores.

La cola SQLite en ~/.quendasync/contacts.sqlite3 conserva los datos de contactos en claro, incluidos los enviados, sin credenciales. Protege tu cuenta del sistema. Los envíos sin confirmación se reintentan tras 15 segundos o al volver a iniciar sesión con la misma cuenta. Las reservas caducadas, los conflictos, las ediciones y los borrados requieren comprobación manual en Revisar contactos. No se modifica ni borra automáticamente un QSO ya registrado. Contrasta los datos con el libro y corrige o importa manualmente lo que falte.

[Documentación UDP de N1MM+](https://n1mmwp.hamdocs.com/appendices/external-udp-broadcasts/).

## Licencia

Copyright © 2026 Daniel García Coego.

QuendaSync se distribuye bajo la [Licencia Pública General de GNU, versión 3](LICENSE) o, a tu elección, cualquier versión posterior. Se ofrece sin garantía alguna.

SPDX-License-Identifier: GPL-3.0-or-later
