"""QuendaSync desktop interface."""
from queue import Empty, Queue
from threading import Event, Thread
import time
import sqlite3
import tkinter as tk
from outbox import Outbox, deliver
from tkinter import ttk, messagebox, filedialog
from pathlib import Path

import quendasync as auth
from n1mm import Receiver
from reconcile_ui import Review
from radio import station_updates


def run_action(action, cancel, results):
    try:
        result = auth.connect(logout=action == "logout", silent=action in ("restore", "poll"), poll=action == "poll",
                              cancel=cancel)
    except auth.keyring.errors.KeyringError:
        results.put((None, "Desbloquea el almacén de credenciales del sistema."))
    except auth.requests.RequestException:
        results.put((None, "No se pudo contactar con QuendAward. Comprueba la conexión."))
    except OSError:
        results.put((None, "Comprueba que el puerto local 48921 esté disponible."))
    except auth.AuthorizationRequired as error:
        results.put(("Autorización pendiente", str(error)))
    except RuntimeError as error:
        results.put((None, str(error)))
    except Exception:
        results.put((None, "No se pudo validar la sesión. Vuelve a intentarlo."))
    else:
        results.put((result, None))


LABELS = dict(sent="Enviado", pending="Pendiente", review="Revisar", resolved="Resuelto")
REASONS = dict(deleted="El QSO ya se borró en QuendAward.", disabled="El gestor ha desactivado QuendaSync en este indicativo.", reservation="La reserva no coincide. Comprueba el indicativo, la banda y el modo.",
               stale="Reserva cerrada o fecha fuera de la reserva. Revisa el libro.",
               frequency="La frecuencia no corresponde a la banda. Comprueba el log.",
               duplicate="Posible duplicado. Comprueba el libro antes de marcarlo como resuelto.",
               conflict="El contacto original tiene datos distintos. Revisa ambas versiones.",
               invalid="Datos no válidos. Comprueba el indicativo y los reportes.",
               contactdelete="Borrado en N1MM. Comprueba el libro manualmente.",
               contactreplace="Editado en N1MM. Comprueba el libro manualmente.")


SHORT = dict(deleted="Ya borrado", disabled="Sync desactivada", none="Sin reserva activa", station="Indicativo distinto", band="Banda distinta",
             mode="Modo distinto", reservation="Reserva distinta", stale="Fuera de reserva",
             frequency="Frecuencia", duplicate="Posible duplicado", conflict="Conflicto",
             invalid="Datos no válidos", contactdelete="Borrado en N1MM", contactreplace="Editado en N1MM")


def send_presence(updates, token, results):
    ok = False
    try:
        for slot, mode, hz in updates:
            response = auth.requests.post(
                auth.BASE + "presence/", data={"reservation": slot, "mode": mode, "hz": hz},
                headers={"Authorization": "Bearer " + token}, timeout=5, allow_redirects=False,
            )
            if response.status_code != 200 or response.json().get("reservation") != slot:
                return
        ok = True
    except (auth.requests.RequestException, ValueError, AttributeError):
        pass
    finally:
        results.put(ok)


class Presence:
    def __init__(self):
        self.results = Queue()
        self.busy = False
        self.last = None
        self.sent_at = 0
        self.status = ""

    def update(self, session, radio, share):
        now = time.monotonic()
        if not self.results.empty():
            self.busy = False
            if self.results.get_nowait():
                self.status = ("Frecuencia compartida" if self.last and any(x[2] for x in self.last)
                               else "Presencia confirmada")
            else:
                self.status = "Presencia sin confirmar"
        if not session or now >= session[2]:
            self.last = None
            self.status = ""
            return "Sin conexión activa"
        updates = station_updates(session[0], radio, share)
        if not updates:
            self.last = None
            self.status = ""
            return "Sin reserva activa"
        delay = 20 if self.last == updates else 3
        if not self.busy and (self.last is None or now - self.sent_at >= delay):
            if self.last != updates:
                self.status = "Actualizando…"
            self.last, self.sent_at, self.busy = updates, now, True
            Thread(target=send_presence, args=(updates, session[1], self.results), daemon=True).start()
        return self.status


class Monitor:
    def __init__(self, panel):
        self.receiver = self.timer = None
        self.box = Outbox()
        self.profile = None
        self.results = Queue()
        self.sending = False
        self.retry = 0
        self.offset = 0
        self.cache = None
        self.items = {}
        self.priority = None
        bar = ttk.Frame(panel)
        bar.pack(fill="x", pady=(14, 8))
        ttk.Label(bar, text="Registro UDP", style="Strong.TLabel").pack(side="left")
        self.output = ttk.Label(bar, foreground="#126659")
        self.output.pack(side="left", padx=12)
        self.toggle = ttk.Button(bar, text="Escuchar", command=self.start)
        self.toggle.pack(side="right")
        self.port = ttk.Entry(bar, width=7, justify="center")
        self.port.insert(0, self.box.udp_port())
        self.port.pack(side="right", padx=8)
        ttk.Label(bar, text="UDP local").pack(side="right")
        self.radio = ttk.Label(panel, wraplength=760, style="Strong.TLabel")
        self.radio.pack(anchor="w")
        self.presence = Presence()
        self.share = tk.BooleanVar(value=False)
        presence_bar = ttk.Frame(panel)
        presence_bar.pack(fill="x", pady=4)
        ttk.Checkbutton(presence_bar, text="Compartir frecuencia TX de N1MM en QuendAward",
                        variable=self.share).pack(side="left")
        self.connection = ttk.Label(presence_bar)
        self.connection.pack(side="right")
        ttk.Separator(panel).pack(fill="x", pady=6)
        tools = ttk.Frame(panel)
        tools.pack(fill="x", pady=8)
        self.counts = ttk.Label(tools, style="Strong.TLabel")
        self.counts.pack(side="left")
        self.group = ttk.Combobox(tools, state="readonly", width=13,
                                  values=("Todos", "Pendientes", "Revisar", "Enviados", "Resueltos"))
        self.group.current(0)
        self.group.pack(side="right")
        self.review_btn = ttk.Button(tools, text="Conciliar · ADIF", command=lambda: Review(self))
        self.review_btn.pack(side="right", padx=8)
        self.group.bind("<<ComboboxSelected>>", lambda e: self.page(0))
        grid = ttk.Frame(panel)
        grid.pack(fill="both", expand=True)
        cols = ("UTC", "Estación", "Corresponsal", "Banda", "Modo", "kHz", "Estado", "Motivo")
        self.table = ttk.Treeview(grid, columns=cols, show="headings", selectmode="browse", height=8)
        for col, width in zip(cols, (130, 94, 115, 64, 65, 88, 96, 165)):
            self.table.heading(col, text=col)
            self.table.column(col, width=width, minwidth=42, anchor="center")
        scroll = ttk.Scrollbar(grid, command=self.table.yview)
        scroll.pack(side="right", fill="y")
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(fill="both", expand=True)
        self.table.bind("<<TreeviewSelect>>", lambda e: self.selection())
        for tag, color in (("pending", "#855100"), ("sent", "#126659"), ("review", "#ad342c"),
                           ("resolved", "#53667a")):
            self.table.tag_configure(tag, foreground=color)
        self.hint = ttk.Label(panel, wraplength=705)
        self.hint.pack(anchor="w", pady=10)
        actions = ttk.Frame(panel)
        actions.pack(fill="x")
        self.retry_btn = ttk.Button(actions, text="Reintentar", command=lambda: self.change("pending"))
        self.resolve_btn = ttk.Button(actions, text="Marcar resuelto", command=lambda: self.change("resolved"))
        self.export_btn = ttk.Button(actions, text="Exportar pendientes · ADIF", command=self.export)
        for b in (self.retry_btn, self.resolve_btn, self.export_btn):
            b.pack(side="left", padx=(0, 6))
        self.forward = ttk.Button(actions, text="Siguiente", command=lambda: self.page(1))
        self.back = ttk.Button(actions, text="Anterior", command=lambda: self.page(-1))
        for b in (self.forward, self.back):
            b.pack(side="right", padx=2)
        self.pump()
        self.start()

    def page(self, step):
        self.offset = max(0, self.offset + step * 100) if step else 0
        self.render()

    def render(self):
        owner = self.profile["operator_id"] if self.profile else None
        stamp = (owner, self.box.db.total_changes, self.group.get(), self.offset)
        if stamp == self.cache:
            return
        if not self.cache or owner != self.cache[0]:
            self.offset = 0
            self.priority = None
        self.cache = stamp
        rows = self.box.rows(owner, self.group.get(), 101, self.offset) if owner else []
        if not rows and self.offset:
            self.page(-1)
            return
        selected = self.table.selection()
        pos = self.table.yview()[0]
        self.table.delete(*self.table.get_children())
        self.items.clear()
        for state, body in rows[:100]:
            key = body["event_id"]
            self.items[key] = (state, body)
            tag = state if state in ("sent", "pending", "resolved") else "review"
            freq = f"{float(body['frequency']) * 1000:.2f}" if body["frequency"] else "—"
            values = (body["utc"][5:].replace("T", " "), body["station"], body["call"],
                      body["band"], body["mode"], freq, LABELS[tag],
                      SHORT.get(body.get("reason", state), "Revisión manual") if tag == "review" else "")
            self.table.insert("", "end", iid=key, values=values, tags=(tag,))
        if selected and selected[0] in self.items:
            self.table.selection_set(selected[0])
            self.table.yview_moveto(pos)
        self.back.configure(state="normal" if self.offset else "disabled")
        self.forward.configure(state="normal" if len(rows) > 100 else "disabled")
        self.review_btn.configure(state="normal" if owner else "disabled")
        self.export_btn.configure(state="normal" if owner and self.box.next(owner) else "disabled")
        self.selection()

    def selected(self):
        keys = self.table.selection()
        return self.items.get(keys[0]) if keys else None

    def selection(self):
        state, body = self.selected() or ("", {})
        retry = state == "pending" or (state in ("disabled", "reservation", "stale", "frequency", "invalid")
                                        and body.get("reservation"))
        self.retry_btn.configure(state="normal" if retry else "disabled")
        self.resolve_btn.configure(state="normal" if state in REASONS else "disabled")
        if state == "reservation" and body.get("reason"):
            expected = body.get("expected") or "Ninguna"
            self.hint.configure(text=f"No enviado · Reserva al recibir el QSO: {expected}.")
            return
        self.hint.configure(text=REASONS.get(state, LABELS.get(state,
            "Selecciona un contacto para ver el detalle." if self.items else "Sin contactos en esta vista.")))

    def change(self, action):
        item = self.selected()
        if not self.profile or not item:
            return
        state, body = item
        owner = self.profile["operator_id"]
        if action == "resolved" and not messagebox.askyesno(
                "Resolver contacto", f"¿Has comprobado {body['call']} en el libro? "
                "Solo se marcará como resuelto en este equipo."):
            return
        if not self.profile or owner != self.profile["operator_id"]:
            return
        if state != "pending" and not self.box.change(owner, body, state, action):
            self.hint.configure(text="El contacto ha cambiado. Vuelve a seleccionarlo.")
            return
        if action == "pending":
            self.priority = body["event_id"]
            self.retry = 0
        self.render()

    def export(self):
        if not self.profile:
            return
        data = self.box.export(self.profile["operator_id"])
        if not data:
            return
        path = filedialog.asksaveasfilename(defaultextension=".adi", initialfile="QuendaSync.adi",
                                            filetypes=[("ADIF", "*.adi")])
        if path:
            try:
                Path(path).write_text(data, encoding="utf-8")
                messagebox.showinfo("ADIF", "Copia guardada. La cola sigue activa.")
            except OSError:
                messagebox.showerror("ADIF", "No se pudo guardar el archivo.")

    def capture(self, row):
        if self.profile:
            self.box.record(row, self.profile)

    def send(self, body, token):
        self.results.put((body, deliver(auth.BASE + "contacts/", token, body)))

    def pump(self):
        try:
            self.process()
        except sqlite3.Error:
            self.counts.configure(text="Error en la cola local. Comprueba el disco.")
        self.counts.after(350, self.pump)

    def process(self):
        if not self.results.empty():
            body, result = self.results.get_nowait()
            self.sending = False
            if result == "retry":
                self.retry = time.monotonic() + 15
            else:
                self.box.finish(body, result)
                self.retry = 0
        session = auth.current
        if session:
            self.profile = session[0]
        reading = self.receiver.radio if self.receiver else None
        status = self.presence.update(session, reading, self.share.get())
        device = self.profile.get("device") if self.profile else None
        self.connection.configure(text=f"Equipo #{device} · {status}" if device else status)
        if self.receiver and self.receiver.radio:
            text, color = self.receiver.radio.banner(self.profile if session else None)
            self.radio.configure(text=text, foreground=color)
        self.render()
        if not self.profile:
            self.counts.configure(text="Solo recepción local · Inicia sesión para enviar")
            return
        owner = self.profile["operator_id"]
        waiting = self.retry > time.monotonic() or not session
        self.counts.configure(text=self.box.status(owner) +
                              ("\nEsperando reconexión" if waiting else ""))
        if self.sending or waiting or time.monotonic() >= session[2]:
            return
        body = self.box.next(owner, self.priority)
        self.priority = None
        if body:
            self.sending = True
            Thread(target=self.send, args=(body, session[1]), daemon=True).start()

    def start(self):
        try:
            port = int(self.port.get())
            if not 1 <= port <= 65535:
                raise ValueError
            self.receiver = Receiver(port)
        except ValueError:
            self.output.configure(text="Elige un puerto del 1 al 65535.")
            return
        except OSError:
            self.output.configure(text="Puerto no disponible. Elige otro en ambos programas.")
            return
        try:
            self.box.save_port(port)
        except sqlite3.Error:
            self.stop()
            self.output.configure(text="No se pudo guardar el puerto.")
            return
        self.port.configure(state="disabled")
        self.toggle.configure(text="Detener", command=self.stop)
        self.output.configure(text="Esperando N1MM+, WSJT-X o JTDX")
        self.tick()

    def tick(self):
        self.timer = None
        try:
            if self.receiver.read(self.capture):
                last = next(iter(self.receiver.recent.values()))
                self.output.configure(text=f"Recibido · {last.call} · {last.time:%H:%M:%S} UTC")
        except sqlite3.Error:
            self.stop()
            self.output.configure(text="Error de almacenamiento. Revisa el log original.")
            return
        except OSError:
            self.stop()
            self.output.configure(text="Error UDP. Vuelve a iniciar la escucha.")
            return
        self.timer = self.output.after(150, self.tick)

    def stop(self):
        if self.timer is not None:
            self.output.after_cancel(self.timer)
            self.timer = None
        if self.receiver:
            self.receiver.close()
            self.receiver = None
        self.radio.configure(text="")
        self.port.configure(state="normal")
        self.toggle.configure(text="Escuchar", command=self.start)
        self.output.configure(text="Escucha detenida")


class Desktop:
    def __init__(self, root):
        self.root = root
        self.results = Queue()
        self.timer = None
        self.operator = None
        self.busy = False
        root.title("QuendaSync")
        root.minsize(920, 580)
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(".", background="#f4f7fa", foreground="#172d43", font=("Segoe UI", 10))
        style.configure("Strong.TLabel", font=("Segoe UI", 11, "bold"))
        style.configure("Treeview", background="white", fieldbackground="white", rowheight=30)
        style.configure("Treeview.Heading", background="#e3ebf2", padding=6)
        style.map("Treeview", background=[("selected", "#164968")], foreground=[("selected", "white")])
        style.configure("TButton", padding=(9, 6), borderwidth=0, background="#e3ebf2")
        style.map("TButton", background=[("active", "#c7dae7")])
        header = tk.Frame(root, bg="#132e45", padx=20, pady=12)
        header.pack(fill="x")
        tk.Label(header, text="QuendaSync", bg="#132e45", fg="white",
                 font=("Segoe UI", 16, "bold")).pack(side="left")
        self.button = ttk.Button(header)
        self.button.pack(side="right")
        self.status = tk.Label(header, bg="#132e45", fg="#9fe7d7", font=("Segoe UI", 10, "bold"))
        self.status.pack(side="right", padx=16)
        panel = ttk.Frame(root, padding=18)
        panel.pack(fill="both", expand=True)
        self.detail = ttk.Label(panel, style="Strong.TLabel", wraplength=735, justify="left")
        self.detail.pack(anchor="w")
        self.monitor = Monitor(panel)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.start("restore")

    def close(self):
        self.monitor.stop()
        if self.busy:
            self.cancel.set()
            self.button.configure(state="disabled", text="Cerrando…")
            self.closing = True
        else:
            self.root.destroy()

    def start(self, action):
        if self.busy:
            return
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None
        self.busy = True
        self.closing = False
        self.cancel = Event()
        self.action = action
        if action == "poll":
            self.button.configure(state="disabled")
        else:
            self.show_progress(action)
        Thread(target=run_action, args=(action, self.cancel, self.results),
               daemon=True).start()
        self.root.after(80, self.poll)

    def show_progress(self, action):
        self.status.configure(text={"restore": "Comprobando sesión…",
                                    "login": "Esperando autorización…",
                                    "logout": "Cerrando sesión…"}[action])
        self.detail.configure(text="Autoriza QuendaSync en el navegador."
                              if action == "login" else "QuendAward Plus")
        self.button.configure(text="Cancelar" if action == "login" else "Espera…",
                              state="normal" if action == "login" else "disabled",
                              command=self.cancel.set)

    def refresh(self):
        self.timer = None
        self.start("poll")

    def poll(self):
        try:
            result, error = self.results.get_nowait()
        except Empty:
            self.root.after(80, self.poll)
            return
        self.busy = False
        if self.closing:
            self.root.destroy()
            return
        if not error or result:
            self.operator = None if self.action == "logout" else result
        if not self.operator or self.operator == "Autorización pendiente":
            self.monitor.profile = None
            self.monitor.share.set(False)
        connected = bool(self.operator)
        title, _, slots = (self.operator or "Sin sesión").partition("\n")
        self.status.configure(text=title)
        self.detail.configure(text=error or slots or
                              "Usa tu cuenta de QuendAward en el navegador.")
        if connected and self.operator != "Autorización pendiente":
            self.timer = self.root.after(30000, self.refresh)
        action = "logout" if connected else "login"
        self.button.configure(text="Cerrar sesión" if self.operator else "Iniciar sesión",
                              state="normal", command=lambda: self.start(action))
        if self.action != "poll":
            self.button.focus_set()


if __name__ == "__main__":
    import sys
    window = tk.Tk()
    if sys.platform == "win32":
        icon = Path(__file__).with_name("QuendaSync.ico")
        if getattr(sys, "frozen", False) or icon.is_file():
            window.iconbitmap(default=str(icon))
    if "--smoke-test" in sys.argv:
        from unittest.mock import patch
        window.withdraw()
        with patch.object(Desktop, "start"), patch.object(Monitor, "start"), \
                patch(__name__ + ".Outbox", return_value=Outbox(":memory:")):
            app = Desktop(window)
            window.update()
            app.monitor.box.db.close()
            window.destroy()
    else:
        Desktop(window)
        window.mainloop()
