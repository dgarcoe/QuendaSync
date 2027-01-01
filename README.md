<p align="center"><img src="QuendaSync.svg" width="104" alt=""></p>

<h1 align="center">QuendaSync</h1>

<p align="center"><strong>Live QSO logging from N1MM Logger+ to QuendAward Plus</strong></p>

Reserve a band and mode in [QuendAward Plus](https://github.com/dgarcoe/QuendAward_Plus), then log contacts in N1MM Logger+ as usual. QuendaSync runs on the same computer and sends matching QSOs to the special callsign's logbook.

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Windows](https://img.shields.io/badge/Windows-x64-0078D4)
[![License](https://img.shields.io/badge/License-GPLv3%2B-blue.svg)](LICENSE)

## ✨ Features

| Feature | How it works |
| --- | --- |
| Browser sign-in | Use your existing QuendAward account and resume your session on the next launch. |
| Active reservations | Check your special callsign, band and mode. The list refreshes every 30 seconds. |
| N1MM Logger+ | Receive contact messages over local UDP and preserve the original UTC timestamp. |
| Offline queue | Keep unconfirmed contacts on disk and retry them after reconnecting. |
| Contact review | Inspect rejected contacts, edits and deletions before making changes to the logbook. |
| ADIF export | Save a copy of pending QSOs for reconciliation. |

## 🚀 Quick start

Your QuendAward Plus server needs the [QuendaSync integration](https://github.com/dgarcoe/QuendaSync/blob/main/docs/setup.md). The desktop interface currently uses Spanish labels.

1. Run `QuendaSync.exe` on the Windows x64 computer running N1MM Logger+. To [run from source](https://github.com/dgarcoe/QuendaSync/blob/main/docs/setup.md#run-from-source), use `python desktop.py`.
2. Select **Iniciar sesión** (Sign in). Check the operator account in your browser and authorize QuendaSync. Select **Cancelar** (Cancel) to stop waiting for authorization.
3. Reserve a band and mode in QuendAward Plus. Wait for the reservation to appear in QuendaSync.
4. Configure N1MM Logger+ as described below. After saving your first QSO, check that its status changes to **Enviado** (Sent).

Select **Cerrar sesión** (Sign out) to revoke the desktop session. Closing the window keeps the session for next time.

## ⚙️ N1MM Logger+ configuration

In N1MM Logger+, open **Config → Config Ports… → Broadcast Data**.

| Setting | Value |
| --- | --- |
| Contact Info (Contacts) | Enabled |
| UDP destination | `127.0.0.1:12060` |
| Station callsign (`mycall`) | The special callsign on your reservation |

Keep any existing destinations and separate them with spaces. If the port is busy, choose another port in both programs. In QuendaSync, select **Detener** (Stop) if the listener is running, change the port and select **Escuchar** (Listen). QuendaSync remembers the port after a successful start.

The listening indicator confirms that the local port is open. The last callsign and UTC time confirm that a contact message arrived. Before sign-in, the receiver only monitors local activity. Contacts received while signed out are not queued.

Keep the N1MM log as your original record. UDP messages can be lost. See the [N1MM Logger+ UDP reference](https://n1mmwp.hamdocs.com/appendices/external-udp-broadcasts/).

## RadioInfo and digital contacts

All three programs can send to the same loopback address and port. The default destination is `127.0.0.1:12060`. Leave QuendaSync listening while operating.

- **N1MM Logger+** — Enable Radio Info alongside Contact Info in Broadcast Data. Point both at QuendaSync. The new status line uses the active radio's transmit frequency, including split operation. After 30 seconds without an update the last reading is marked stale. A matching band and mode do not confirm the station callsign.
- **WSJT-X and JTDX** — Set the UDP server to `127.0.0.1` and port to `12060` in the reporting settings. Set My Call to the reserved special callsign. Reserve FT8 or FT4 in QuendAward and accept the Log QSO dialog. Changing the UDP destination can disconnect an existing logger. If another program forwards the same contacts, use only one source.
- **Protocol support** — QuendaSync accepts QSO Logged messages (type 5, schema 2 or 3) with the station callsign, UTC or offset timestamp and FT8 or FT4 mode. It uses the QSO start time. Decodes and Logged ADIF messages are ignored. Older clients without the station field are unsupported.

The **Motivo** column shows why a contact needs attention. Select a new mismatched contact to compare its station, band and mode against the reservation snapshot. Older records may only have a generic reason. RadioInfo never changes a reservation or creates a QSO.

## 📖 Managing contacts

The table shows up to 100 contacts per page for the signed-in operator. Select a row to see its status or the reason it needs attention.

| Status | What to do |
| --- | --- |
| **Pendiente** (Pending) | Wait for the automatic retry or select **Reintentar** (Retry) to prioritize this contact. |
| **Enviado** (Sent) | QuendAward confirmed the contact. No further action is needed. |
| **Revisar** (Review) | Compare the N1MM record with the online logbook. Where available, **Reintentar** resubmits the original contact against its original reservation. |
| **Resuelto** (Resolved) | You confirmed the issue was handled. **Marcar resuelto** (Mark resolved) only changes the local status. |

QuendaSync keeps the last 50 events in memory to recognize repeated messages and changes. Edits and deletions in N1MM require manual review. Check the online log before correcting or importing a contact.

### If the connection drops

QuendaSync uses the last known reservations during an outage. Unconfirmed uploads are retried after 15 seconds or when the same operator signs in again. The server checks the operator, original reservation, callsign, UTC time, band, mode and frequency when supplied. A contact cannot move to a later reservation automatically.

**Exportar pendientes** (Export pending) saves an ADIF snapshot. Both exporting and stopping the UDP listener leave queued uploads running. Check which contacts have since been confirmed before importing the backup.

## Reconcile a log or recover ADIF contacts

Update the server first, then sign out and sign in to grant the new `qso_manage` permission. Open **Conciliar · ADIF** and select or type the special callsign, even after releasing a reservation.

1. Choose **Comparar cola** to compare local records with your own online QSOs, or **Comparar con ADIF** to include a local ADIF export. The file stays on the computer. The initial comparison does not change the logbook.
2. Select missing contacts individually or choose **Seleccionar faltantes**. Review the station, UTC, band and mode before confirming **Recuperar seleccionados**. The client queues them for upload. A unique historical reservation must cover the contact. The server checks ownership, time, permissions, activity and log lock again. Finished events require an open review window.
3. For an N1MM correction, compare the local and server values. Choose **Aplicar edición** to update callsign, time, reports and frequency within the original reservation, or **Conservar servidor** to update the QuendaSync copy only. N1MM's own log is never rewritten. If either copy changed, compare again.
4. Only a linked N1MM delete event offers **Borrar del libro**. Confirm each deletion separately. A missing local record never implies deletion. The server remembers deleted event IDs so delayed retries cannot recreate them.

ADIF files may be up to 20 MiB. Include STATION_CALLSIGN, CALL, QSO_DATE, TIME_ON in UTC, BAND or FREQ in MHz, and MODE or SUBMODE. Use second precision whenever possible. Records with missing or different station callsigns are skipped. The preview groups exact matches separately from differences and server-only records. Recovery imports core QSO data and reports, not the entire ADIF metadata set. Check the original file for skipped records.

## 🔧 Troubleshooting

| Symptom | Check |
| --- | --- |
| Browser sign-in does not finish | Make sure local port `48921` is available and the OS credential store is unlocked. |
| The client requests new permissions | Sign out and sign back in to grant `qso_write` and `qso_manage` after a server upgrade. |
| No contacts arrive | Check the N1MM broadcast destination, contact message setting and local UDP port. |
| A contact needs review | Compare the special callsign, band, mode and UTC time with the original reservation. |

## 📁 Documentation

See the [setup and development guide](https://github.com/dgarcoe/QuendaSync/blob/main/docs/setup.md) for server configuration, command-line usage, local storage, tests and Windows builds.

## 📄 License

Copyright © 2026 Daniel García Coego.

QuendaSync is free software distributed under the [GNU General Public License v3.0 or later](LICENSE), without warranty.

SPDX-License-Identifier: GPL-3.0-or-later

## 👨‍💻 Author

**Daniel García Coego (EA1RFI)**

## 🤝 Contributing

Issues and pull requests are welcome. Run `python -m unittest discover -v` before submitting changes. Use a test callsign and a staging server when testing uploads.

## QuendAward activity table

With an active reservation, the desktop client reports its presence every 20 seconds to the QuendAward Plus integration server. The indicator expires after 55 seconds without a report. A dot marks the connection to QuendaSync. It does not indicate that the radio is transmitting.

To show the N1MM transmit frequency to users who can see the activity table, enable **Compartir frecuencia TX de N1MM en QuendAward**. Sharing starts off each time you open the app. A reading must be at most 30 seconds old and match exactly one active reservation by band and mode. Changes are sent at most once every three seconds. Clearing the checkbox stops frequency sharing and retains the presence indicator. The desktop client does not send spots to the DX Cluster.

Server administrators should deploy the integration branch with migration 0040 before testing. Older servers can still accept contacts but cannot acknowledge presence.

## Linked devices and contact sources

In QuendAward Plus, open **Configuración → QuendaSync** to name a device, check its last communication and latest uploaded QSO, or revoke its authorization. Match the device number in the desktop window to the number on the website. A new authorization gets a new number. Refreshing a session keeps the same number.

The logbook records N1MM+, WSJT-X or JTDX for new contacts when the source is identifiable. Custom digital instance IDs may appear as QuendaSync. If a manager disables synchronization for an event, its reservations disappear from the desktop client's list. Check the original log before recovering missing contacts.
