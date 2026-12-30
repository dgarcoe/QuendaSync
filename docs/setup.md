# QuendaSync setup and development

[Back to the README](../README.md)

## Server setup

Deploy the [QuendAward Plus integration branch](https://github.com/dgarcoe/QuendAward_Plus/tree/feature/quendasync-v1) or a version that includes its sync endpoints before updating the desktop client. Run the following in the **QuendAward Plus** environment with the deployment settings loaded.

```sh
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py shell
```

Register the desktop application once in the Django shell.

```python
from oauth2_provider.models import Application

app, created = Application.objects.get_or_create(
    client_id="quendasync",
    defaults=dict(
        name="QuendaSync",
        client_type="public",
        authorization_grant_type="authorization-code",
        redirect_uris="http://127.0.0.1:48921/callback",
        skip_authorization=False,
    ),
)
```

If the client already exists, check its settings. `get_or_create` leaves existing values unchanged. The callback runs on the operator's computer. The server must recognize HTTPS behind the reverse proxy.

The desktop client requests four permissions.

| Scope | Purpose |
| --- | --- |
| `profile` | Identify the signed-in operator |
| `reservations` | Read that operator's active reservations |
| `qso_write` | Submit contacts for an authorized reservation |
| `qso_manage` | Compare the operator's own log and correct or remove linked QuendaSync records |

Apply migration 0042 before deploying the recovery client. Sign out of older clients and sign in again to consent to log management. Existing upload-only grants cannot use the ledger or correction endpoints. To serve the new package, place QuendaSync-Windows-x64-Recovery.zip at the server repository root before rebuilding the image.

## Run from source

In the **QuendaSync** repository, use Python 3.12 with Tkinter and a system credential store supported by `keyring`. On Debian and Ubuntu, install `python3-tk` if Tkinter is missing.

```sh
python -m venv .venv
```

Activate the environment with `.\.venv\Scripts\Activate.ps1` in Windows PowerShell or `. .venv/bin/activate` on Linux. Then run the following commands.

```sh
python -m pip install -r requirements.txt
python desktop.py
```

For staging, set `BASE` in [quendasync.py](../quendasync.py) to the staging HTTPS URL ending in `/sync/` before starting or building the client. The default is `https://ea1rfi.es/quendaward/sync/`. Use a separate OS account for staging because the local queue is shared by installations under the same home directory.

## Authentication and storage

QuendaSync opens the system browser and uses OAuth authorization code flow with PKCE. The refresh token is stored in the OS credential store. The client keeps the access token in memory and does not store the operator's password.

| Command | Result |
| --- | --- |
| `python desktop.py` | Start the desktop client, UDP listener and upload queue |
| `python quendasync.py` | Sign in or refresh the session, print reservations and exit |
| `python quendasync.py logout` | Revoke the client session and remove its saved refresh token |

Closing the window keeps the saved session. Signing out of QuendaSync leaves the browser session open. Operators can also revoke access at `/quendaward/sync/sessions/` on the default deployment.

The SQLite database at `~/.quendasync/contacts.sqlite3` stores the UDP port and contact records, including sent contacts, in plain text. Protect the OS account and any backups. The database does not contain OAuth credentials.

## Tests and Windows builds

Run the test suite from the repository root. The window test needs a graphical display.

```sh
python -m unittest discover -v
```

On Windows with 64-bit Python 3.12, run the [build script](../build.ps1) in PowerShell.

```powershell
.\build.ps1
```

The script installs dependencies, runs the tests, packages `dist/QuendaSync.exe` with PyInstaller and checks that the window can initialize offline. Test the complete sign-in and upload flow separately with a staging account and a test callsign.

The [Windows workflow](../.github/workflows/windows.yml) supports manual runs, selected changes on `main` and version tags beginning with `v`. A successful run publishes the **QuendaSync-Windows-x64** artifact with the executable, README and license. The build does not sign the executable.
