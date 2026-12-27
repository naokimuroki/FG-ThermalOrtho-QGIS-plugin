# -*- coding: utf-8 -*-
import os

from qgis.PyQt.QtGui import QIcon

try:
    from qgis.PyQt.QtGui import QAction      # Qt6
except ImportError:
    from qgis.PyQt.QtWidgets import QAction  # Qt5

NAME = "FG Thermal Ortho"


class FGThermalOrtho:
    def __init__(self, iface):
        self.iface, self.action, self.dialog = iface, None, None

    def initGui(self):
        icon = QIcon(os.path.join(os.path.dirname(__file__), "icon.png"))
        self.action = QAction(icon, NAME, self.iface.mainWindow())
        self.action.triggered.connect(self.show)
        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToMenu(NAME, self.action)

    def unload(self):
        if self.dialog:
            self.dialog.stop()
            self.dialog.close()
            self.dialog.deleteLater()
            self.dialog = None
        self.iface.removePluginMenu(NAME, self.action)
        self.iface.removeToolBarIcon(self.action)

    def show(self):
        if self.dialog is None:
            from .gui.dialog import ThermalDialog
            self.dialog = ThermalDialog(self.iface.mainWindow())
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()
        self.dialog.refresh_license()
