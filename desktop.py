"""Interfaz de escritorio de QuendaSync."""
from queue import Empty, Queue
from threading import Event, Thread
import tkinter as tk
from tkinter import ttk

import quendasync as auth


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
        root.bind("<Return>", lambda event: self.button.invoke())
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.start("restore")

    def close(self):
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
