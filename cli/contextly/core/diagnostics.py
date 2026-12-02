from typing import List, Dict
from dataclasses import dataclass, field
import threading
from ..utils.console import error_console

@dataclass
class DiagnosticMessage:
    component: str
    message: str
    severity: str = "WARNING"

class DiagnosticsContext:
    """
    Aggregates non-fatal errors, warnings, and parser failures across the repository.
    Ensures the CLI does not silently drop data or crash abruptly.
    
    WARNING: This is an in-process singleton. Do NOT call `DiagnosticsContext().add_warning(...)` 
    from within a ProcessPoolExecutor worker function, as those warnings will be stored in the 
    worker's local memory space and silently lost when the process terminates. Route worker 
    diagnostics via DTO return values instead.
    """
    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(DiagnosticsContext, cls).__new__(cls)
                cls._instance._messages = []
                cls._instance._msg_lock = threading.Lock()
        return cls._instance

    def add_warning(self, component: str, message: str) -> None:
        with self._msg_lock:
            self._messages.append(DiagnosticMessage(component, message, "WARNING"))

    def add_error(self, component: str, message: str) -> None:
        with self._msg_lock:
            self._messages.append(DiagnosticMessage(component, message, "ERROR"))

    def add_info(self, component: str, message: str) -> None:
        with self._msg_lock:
            self._messages.append(DiagnosticMessage(component, message, "INFO"))

    def has_errors(self) -> bool:
        with self._msg_lock:
            return any(m.severity == "ERROR" for m in self._messages)

    def get_messages(self) -> List[DiagnosticMessage]:
        """Returns a copy of all current diagnostic messages."""
        with self._msg_lock:
            return list(self._messages)

    def report(self) -> None:
        """Prints all collected diagnostics to the console."""
        import sys
        is_verbose = "--verbose" in sys.argv or "-v" in sys.argv # NOTE: -v is currently mapped to version
        
        with self._msg_lock:
            if not self._messages:
                return
                
            msgs_to_print = [m for m in self._messages if m.severity == "ERROR" or is_verbose]
            
            if not msgs_to_print:
                return
                
            error_console.print("\n[bold]Diagnostic Report:[/bold]")
            for msg in msgs_to_print:
                if msg.severity == "ERROR":
                    error_console.print(f"[red][{msg.component}] ERROR:[/red] {msg.message}")
                elif msg.severity == "WARNING":
                    error_console.print(f"[yellow][{msg.component}] WARNING:[/yellow] {msg.message}")
                else:
                    error_console.print(f"[blue][{msg.component}] INFO:[/blue] {msg.message}")

    def clear(self) -> None:
        """Clears all diagnostics."""
        with self._msg_lock:
            self._messages.clear()
