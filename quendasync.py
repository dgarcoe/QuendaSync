"""QuendaSync browser sign-in and session management for QuendAward Plus."""
import secrets
import sys
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

import keyring
import requests
from requests_oauthlib import OAuth2Session
from oauthlib.oauth2 import OAuth2Error

BASE = "https://ea1rfi.es/quendaward/sync/"
CLIENT = "quendasync"
CALLBACK = "http://127.0.0.1:48921/callback"


class Callback(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def handle(self):
        self.connection.settimeout(3)
        super().handle()

    def do_GET(self):
        url = urlsplit(self.path)
        args = parse_qs(url.query)
        if (self.headers.get("Host") != urlsplit(CALLBACK).netloc
                or url.path != "/callback" or args.get("state") != [self.server.state]):
            self.send_error(400)
            return
        self.server.result = args
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b"Puedes cerrar esta ventana y volver a QuendaSync.")


def login(cancel=None):
    session = OAuth2Session(CLIENT, redirect_uri=CALLBACK, scope=["profile", "reservations", "qso_write", "qso_manage"], pkce="S256")
    url, state = session.authorization_url(BASE + "authorize/", state=secrets.token_urlsafe(32))
    with HTTPServer(("127.0.0.1", 48921), Callback) as server:
        server.state, server.result, server.timeout = state, None, 1
        if not webbrowser.open(url):
            raise RuntimeError("No se pudo abrir el navegador.")
        deadline = time.monotonic() + 180
        while server.result is None and time.monotonic() < deadline:
            if cancel is not None and cancel.is_set():
                return None
            server.handle_request()
        if not server.result or len(server.result.get("code", [])) != 1:
            raise RuntimeError("Autorización cancelada o caducada.")
        code = server.result["code"][0]
    session.register_compliance_hook("access_token_request",
        lambda url, headers, kwargs: (url, headers, dict(kwargs, allow_redirects=False)))
    return session.fetch_token(BASE + "token/", code=code, include_client_id=True,
                               timeout=15)


class AuthorizationRequired(RuntimeError):
    pass


current = None
_access = None
_deadline = 0


def station(access):
    response = requests.get(BASE + "station/", headers={
        "Authorization": "Bearer " + access
    }, timeout=12, allow_redirects=False)
    if response.status_code in (401, 403):
        return None
    if response.status_code != 200:
        raise RuntimeError("No se pudieron consultar las reservas.")
    return response.json()


def describe(data):
    lines = ["Conectado como " + data["username"]]
    lines.extend("{callsign}  ·  {band}  ·  {mode}".format(**row)
                 for row in data["reservations"])
    if not data["reservations"]:
        lines.append("Sin reservas activas")
    return "\n".join(lines)


def connect(logout=False, *, silent=False, cancel=None, poll=False):
    global _access, _deadline, current
    if poll and _access and time.monotonic() < _deadline:
        data = station(_access)
        if data is not None:
            current = (data, _access, _deadline)
            return describe(data)
    current = None
    _access = None
    refresh = keyring.get_password(BASE, CLIENT)
    if logout:
        if refresh:
            response = requests.post(BASE + "revoke/", data=dict(
                client_id=CLIENT, token=refresh, token_type_hint="refresh_token"
            ), timeout=15, allow_redirects=False)
            if response.status_code != 200:
                raise RuntimeError("No se pudo revocar la sesión.")
            keyring.delete_password(BASE, CLIENT)
        return "Sesión cerrada."
    if refresh:
        response = requests.post(BASE + "token/", data=dict(
            client_id=CLIENT, grant_type="refresh_token", refresh_token=refresh
        ), timeout=15, allow_redirects=False)
        if response.status_code == 400 and response.json().get("error") == "invalid_grant":
            keyring.delete_password(BASE, CLIENT)
            return None if silent else connect(cancel=cancel)
        if response.status_code != 200:
            raise RuntimeError("No se pudo renovar la sesión.")
        token = response.json()
    else:
        if silent:
            return None
        token = login(cancel)
        if token is None:
            return None
    keyring.set_password(BASE, CLIENT, token["refresh_token"])
    data = station(token["access_token"])
    if data is None:
        raise AuthorizationRequired("Cierra sesión y vuelve a entrar para autorizar el envío de QSOs.")
    _access = token["access_token"]
    _deadline = time.monotonic() + max(0, int(token.get("expires_in", 600)) - 45)
    current = (data, _access, _deadline)
    return describe(data)


if __name__ == "__main__":
    try:
        print(connect(sys.argv[1:] == ["logout"]))
    except (OSError, OAuth2Error, ValueError, KeyError, keyring.errors.KeyringError):
        sys.exit("Comprueba la conexión, el puerto 48921 y el almacén de credenciales.")
    except RuntimeError as error:
        sys.exit(str(error))
