# QuendaSync

Cliente de escritorio y consola para iniciar sesión con QuendAward Plus. Muestra el operador y sus reservas activas (indicativo especial, banda y modo). La ventana actualiza la lista cada 30 segundos. La consola muestra una consulta puntual. Si ya tenías una sesión con permiso solo de perfil, ciérrala y vuelve a entrar para autorizar la consulta de reservas.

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

La captura del código requiere que el puerto local 48921 esté libre. No se guarda la contraseña. El cliente no registra contactos en esta versión.
