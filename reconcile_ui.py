"""Interactive review of one callsign at a time."""
import json
from collections import Counter
from pathlib import Path
from queue import Queue
from threading import Thread
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import requests
import quendasync as auth
from recovery import compare, parse_adif

LABELS = dict(missing="Falta en el libro", delete="Borrado local", edit="Diferencias",
              different="Otra procedencia", same="Coincide", remote="Solo servidor",
              deleted="Borrado confirmado", absent="Sin envío", outside="Sin reserva válida")


def summary(row):
    if not row:
        return "—"
    return (f"{row['utc'].replace('T', ' ')} UTC   {row['call']}   {row['band']} {row['mode']}   "
            f"{row['frequency'] or '—'} MHz   RST {row['rst_sent'] or '—'} / {row['rst_rcvd'] or '—'}")


class Review:
    def __init__(self, monitor):
        self.monitor = monitor
        self.owner = monitor.profile["operator_id"]
        self.window = win = tk.Toplevel(monitor.table)
        win.title("QuendaSync · Conciliación")
        win.minsize(830, 480)
        pane = ttk.Frame(win, padding=16)
        pane.pack(fill="both", expand=True)
        bar = ttk.Frame(pane)
        bar.pack(fill="x")
        ttk.Label(bar, text="Indicativo especial").pack(side="left")
        self.station = ttk.Combobox(bar, width=15, values=[
            s["callsign"] for s in monitor.profile["reservations"]])
        self.station.pack(side="left", padx=8)
        selected = monitor.selected()
        if selected:
            self.station.set(selected[1]["station"])
        elif self.station["values"]:
            self.station.current(0)
        ttk.Button(bar, text="Comparar cola", command=self.load).pack(side="left")
        ttk.Button(bar, text="Comparar con ADIF…", command=lambda: self.load(True)).pack(side="left")
        self.info = ttk.Label(pane, text="También puedes escribir el indicativo de una reserva anterior.",
                              wraplength=800)
        self.info.pack(anchor="w", pady=10)
        frame = ttk.Frame(pane)
        frame.pack(fill="both", expand=True)
        columns = ("Estado", "UTC", "Corresponsal", "Banda", "Modo", "Origen")
        self.table = ttk.Treeview(frame, columns=columns, show="headings", selectmode="extended")
        for col, width in zip(columns, (170, 170, 115, 80, 80, 100)):
            self.table.heading(col, text=col)
            self.table.column(col, width=width, anchor="center")
        scroll = ttk.Scrollbar(frame, command=self.table.yview)
        scroll.pack(side="right", fill="y")
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(fill="both", expand=True)
        self.table.bind("<<TreeviewSelect>>", lambda e: self.detail())
        self.preview = ttk.Label(pane, justify="left", wraplength=805)
        self.preview.pack(anchor="w", pady=8)
        buttons = ttk.Frame(pane)
        buttons.pack(fill="x")
        self.add = ttk.Button(buttons, text="Recuperar seleccionados", command=self.recover)
        self.apply = ttk.Button(buttons, text="Aplicar cambio", command=self.correct)
        self.keep = ttk.Button(buttons, text="Conservar servidor", command=self.accept)
        for button in (self.add, self.apply, self.keep):
            button.pack(side="left", padx=3)
        ttk.Button(buttons, text="Seleccionar faltantes", command=self.select_missing).pack(side="right")
        self.busy = False
        self.records = {}
        self.locked = True
        self.detail()
        self.watch()

    def valid(self):
        return bool(auth.current and auth.current[0]["operator_id"] == self.owner
                    and self.monitor.profile and self.monitor.profile["operator_id"] == self.owner)

    def watch(self):
        if not self.monitor.profile or self.monitor.profile["operator_id"] != self.owner:
            self.window.destroy()
        else:
            self.window.after(400, self.watch)

    def request(self, route, data, callback):
        if self.busy or not self.valid():
            self.info.configure(text="Espera a que termine la operación o se renueve la sesión.")
            return
        self.busy = True
        self.detail()
        self.info.configure(text="Consultando QuendAward…")
        result = Queue()
        token = auth.current[1]

        def worker():
            try:
                args = dict(headers={"Authorization": "Bearer " + token},
                            timeout=25, allow_redirects=False)
                url = auth.BASE + route + "/"
                response = (requests.get(url, params=data, **args) if route == "ledger"
                            else requests.post(url, data=data, **args))
                if response.status_code == 403:
                    result.put("Cierra sesión y vuelve a entrar para autorizar la gestión de QSOs.")
                elif response.status_code == 404:
                    result.put("Actualiza el servidor de QuendAward para usar la conciliación.")
                elif response.status_code != 200:
                    result.put("El servidor rechazó la operación. Comprueba permisos, reserva y versión del QSO.")
                else:
                    result.put(response.json())
            except (requests.RequestException, ValueError):
                result.put("Sin confirmación. Vuelve a comparar antes de repetir la operación.")

        def poll():
            if result.empty():
                self.window.after(100, poll)
                return
            self.busy = False
            reply = result.get()
            if isinstance(reply, dict) and self.valid():
                callback(reply)
            else:
                self.info.configure(text=reply if isinstance(reply, str) else "Sesión cambiada.")
            self.detail()
        Thread(target=worker, daemon=True).start()
        poll()

    def load(self, adif=False):
        if self.busy:
            return
        station = self.station.get().strip().upper()
        if not station:
            self.info.configure(text="Escribe el indicativo especial.")
            return
        imported, skipped = [], 0
        if adif:
            path = filedialog.askopenfilename(parent=self.window, filetypes=[("ADIF", "*.adi *.adif")])
            if not path:
                return
            try:
                with Path(path).open("rb") as stream:
                    imported, skipped = parse_adif(stream.read(20*1024*1024+1), station, self.owner)
            except (OSError, ValueError) as error:
                self.info.configure(text=str(error))
                return
        self.table.delete(*self.table.get_children())
        self.records.clear()

        def show(ledger):
            if ledger.get("owner") != self.owner or ledger.get("station") != station:
                self.info.configure(text="La consulta no corresponde al operador o al indicativo.")
                return
            self.locked = ledger["locked"]
            local = self.monitor.box.rows(self.owner, "Todos", -1)
            rows = list(compare(ledger, local, imported))
            counts = Counter(item[0] for item in rows)
            rows.sort(key=lambda item: list(LABELS).index(item[0]))
            for item in rows:
                status, body, _, _ = item
                key = self.table.insert("", "end", values=(LABELS[status], body["utc"].replace("T", " "),
                    body["call"], body["band"], body["mode"], body.get("origin", "QuendaSync")))
                self.records[key] = item
            text = (f"{station} · Faltan {counts['missing']} · Coinciden {counts['same']} · "
                    f"Solo servidor {counts['remote']} · ADIF omitidos {skipped}")
            self.info.configure(text=text + (" · Libro bloqueado" if self.locked else ""))
        self.request("ledger", {"station": station}, show)

    def selection(self):
        return [self.records[k] for k in self.table.selection() if k in self.records]

    def select_missing(self):
        self.table.selection_set([key for key, item in self.records.items() if item[0] == "missing"])

    def detail(self):
        items = self.selection()
        status = items[0][0] if len(items) == 1 else ""
        editable = not self.busy and not self.locked
        self.add.configure(state="normal" if editable and items and all(
            item[0] == "missing" for item in items) else "disabled")
        self.apply.configure(state="normal" if editable and status in ("edit", "delete") else "disabled",
                             text="Borrar del libro…" if status == "delete" else "Aplicar edición…")
        self.keep.configure(state="normal" if not self.busy and status in ("edit", "delete", "same")
                            and items[0][3] else "disabled")
        if status:
            _, row, remote, _ = items[0]
            self.preview.configure(text="Local     " + summary(None if status == "remote" else row)
                                   + "\nServidor " + summary(remote))
        else:
            self.preview.configure(text=f"{len(items)} seleccionados. Usa Ctrl o Mayús para elegir varias filas.")

    def discard(self, text):
        self.table.delete(*self.table.get_children())
        self.records.clear()
        self.info.configure(text=text + " Vuelve a comparar para actualizar la lista.")
        self.monitor.render()
        self.detail()

    def recover(self):
        items = self.selection()
        if not items or self.locked or any(i[0] != "missing" for i in items):
            return
        if not messagebox.askyesno("Recuperar QSOs",
                f"¿Enviar {len(items)} contactos a {items[0][1]['station']} con sus reservas originales?",
                parent=self.window) or not self.valid():
            return
        count = 0
        for _, body, _, before in items:
            count += self.monitor.box.reconcile(self.owner, before, "pending", body)
        self.discard(f"{count} en cola. {len(items)-count} cambiaron durante la revisión.")

    def accept(self):
        status, body, remote, before = self.selection()[0]
        if not messagebox.askyesno("Conservar servidor", "¿Descartar las diferencias locales en QuendaSync? "
                "El log de N1MM no cambiará.", parent=self.window) or not self.valid():
            return
        updated = dict(body)
        for field in ("call", "utc", "frequency", "band", "mode", "rst_sent", "rst_rcvd"):
            updated[field] = remote[field]
        ok = self.monitor.box.reconcile(self.owner, before, "sent", updated)
        self.discard("Copia local actualizada." if ok else "El registro local cambió.")

    def correct(self):
        status, body, remote, before = self.selection()[0]
        action = "delete" if status == "delete" else "replace"
        verb = "Borrar del libro" if status == "delete" else "Modificar en el libro"
        if not messagebox.askyesno(verb, f"{body['station']} · {summary(remote)}\n¿{verb.lower()} este QSO?",
                                   parent=self.window, default="no"):
            return
        current = self.monitor.box.db.execute("SELECT state,body FROM contacts WHERE owner=? AND event=?",
                                               (self.owner, body["event_id"])).fetchone()
        if not current or (current[0], json.loads(current[1])) != before:
            self.discard("El registro local cambió.")
            return
        def done(reply):
            if reply.get("event_id") != body["event_id"] or reply.get("action") != action:
                self.discard("Respuesta sin confirmar.")
                return
            ok = self.monitor.box.reconcile(self.owner, before, "resolved" if action=="delete" else "sent", body)
            self.discard("Cambio confirmado." if ok else "Cambio confirmado, hay otra edición local.")
        self.request("correct", dict(body, action=action, version=remote["version"], confirm=action), done)
