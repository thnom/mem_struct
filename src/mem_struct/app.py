"""Application entry point."""

import sys

from PySide6.QtWidgets import QApplication

from mem_struct.ui.main_window import MemStructFormApp


def main() -> None:
    """Run the mem_struct viewer."""
    app = QApplication(sys.argv)
    window = MemStructFormApp()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
