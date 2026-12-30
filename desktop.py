"""Interfaz de escritorio de QuendaSync."""
from queue import Empty, Queue
from threading import Event, Thread
import time
import sqlite3
import tkinter as tk
from outbox import Outbox, deliver
from tkinter import ttk

import quendasync as auth
from n1mm import Receiver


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


class Monitor:
    def __init__(self, panel):
        self.receiver = self.timer = None
        bar = ttk.Frame(panel)
        bar.pack(fill="x", pady=(16, 6))
        ttk.Label(bar, text="N1MM+  ·  UDP local").pack(side="left")
        self.port = ttk.Entry(bar, width=7)
        self.port.insert(0, "12060")
        self.port.pack(side="left", padx=8)
        self.toggle = ttk.Button(bar, text="Escuchar", command=self.start)
        self.toggle.pack(side="right")
        self.output = ttk.Label(panel, width=48, wraplength=350, justify="left")
        self.output.pack(anchor="w")
        self.box = Outbox()
        self.profile = None
        self.results = Queue()
        self.sending = False
        self.retry = 0
        self.counts = ttk.Label(panel)
        self.counts.pack(anchor="w", pady=8)
        ttk.Button(panel, text="Revisar contactos", command=self.review).pack(anchor="w")
        self.pump()
        self.start()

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
        if not self.profile:
            self.counts.configure(text="Solo recepción local · Inicia sesión para enviar")
            return
        owner = self.profile["operator_id"]
        waiting = self.retry > time.monotonic() or not session
        self.counts.configure(text=self.box.status(owner) +
                              ("\nEsperando reconexión" if waiting else ""))
        if self.sending or waiting or time.monotonic() >= session[2]:
            return
        body = self.box.next(owner)
        if body:
            self.sending = True
            Thread(target=self.send, args=(body, session[1]), daemon=True).start()

    def review(self):
        if not self.profile:
            return
        window = tk.Toplevel(self.output)
        window.title("Contactos para revisar en N1MM y QuendAward")
        reasons = dict(reservation="Reserva no coincidente", stale="Fuera de reserva",
                       frequency="Frecuencia incorrecta", duplicate="Posible duplicado",
                       conflict="Datos distintos", invalid="Datos no válidos",
                       contactdelete="Borrado en N1MM", contactreplace="Editado en N1MM")
        view = tk.Text(window, width=76, height=16, padx=12, pady=12)
        view.pack(fill="both", expand=True)
        view.insert("end", "Revisión manual · Estos cambios no se envían automáticamente.\n\n")
        for reason, row in self.box.review(self.profile["operator_id"]):
            view.insert("end", "{utc} UTC   {station}   {call}   {band} {mode}\n".format(**row))
            view.insert("end", reasons.get(reason, reason) + "\n\n")
        view.configure(state="disabled")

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
        self.port.configure(state="disabled")
        self.toggle.configure(text="Detener", command=self.stop)
        self.output.configure(text="Esperando contactos de N1MM")
        self.tick()

    def tick(self):
        self.timer = None
        try:
            if self.receiver.read(self.capture):
                rows = list(self.receiver.recent.values())[:3]
                self.output.configure(text="Últimos contactos de N1MM\n\n" +
                                      "\n\n".join(row.summary() for row in rows))
        except sqlite3.Error:
            self.stop()
            self.output.configure(text="Error de almacenamiento. Revisa el log de N1MM.")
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
        root.resizable(False, False)
        panel = ttk.Frame(root, padding=26)
        panel.pack(fill="both", expand=True)
        ttk.Label(panel, text="QuendaSync", font=("TkDefaultFont", 20, "bold"),
                  foreground="#126659").pack(anchor="w")
        self.status = ttk.Label(panel, font=("TkDefaultFont", 13, "bold"))
        self.status.pack(anchor="w", pady=(22, 6))
        self.detail = ttk.Label(panel, width=48, wraplength=330, justify="left")
        self.detail.pack(anchor="w", pady=(0, 20))
        self.button = ttk.Button(panel)
        self.button.pack(fill="x", ipady=5)
        self.monitor = Monitor(panel)
        root.bind("<Return>", lambda event: self.button.invoke())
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
        self.button.focus_set()


if __name__ == "__main__":
    window = tk.Tk()
    Desktop(window)
    window.mainloop()
