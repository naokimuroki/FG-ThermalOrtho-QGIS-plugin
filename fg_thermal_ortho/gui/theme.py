# -*- coding: utf-8 -*-
"""ForestGeo Studio と同じ配色"""
QSS = """
* { font-family: "Noto Sans JP", "Yu Gothic UI", "Hiragino Sans", "Meiryo", sans-serif; }
QDialog { background-color: #FFFDF6; color: #1e3a2f; }
QWidget { color: #1e3a2f; }
QLabel { background: transparent; }
QLabel#hint { color: #4a7c65; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox { background-color: #FFFFFF; border: 1px solid #BEDFC2;
  border-radius: 4px; padding: 3px 6px; selection-background-color: #6ABC6E; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus { border: 1px solid #43A28C; }
QPushButton { background-color: #6ABC6E; color: #FFFDF6; border: none; border-radius: 4px;
  padding: 6px 14px; font-weight: 600; }
QPushButton:hover { background-color: #43A28C; }
QPushButton:pressed { background-color: #1e3a2f; }
QPushButton:disabled { background-color: #BEDFC2; color: #4a7c65; }
QPushButton#sub { background-color: #BEDFC2; color: #1e3a2f; font-weight: normal; padding: 4px 10px; }
QPushButton#sub:hover { background-color: #6ABC6E; color: #FFFDF6; }
QPushButton#run { background-color: #43A28C; font-size: 14px; font-weight: bold; padding: 9px 24px;
  border-radius: 6px; }
QPushButton#run:hover { background-color: #1e3a2f; }
QPushButton#run:disabled { background-color: #BEDFC2; color: #4a7c65; }
QGroupBox { background-color: #FFFCDA; border: 1px solid #BEDFC2; border-radius: 6px;
  margin-top: 14px; padding: 10px 8px 6px 8px; font-weight: bold; }
QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top left; left: 12px; padding: 0 8px;
  color: #43A28C; background-color: #FFFDF6; }
QTableWidget { background-color: #FFFFFF; border: 1px solid #BEDFC2; alternate-background-color: #FFFCDA;
  gridline-color: #BEDFC2; }
QTableWidget::item:selected { background-color: #BEDFC2; color: #1e3a2f; }
QHeaderView::section { background-color: #43A28C; color: #FFFDF6; padding: 4px 6px; border: none;
  border-right: 1px solid #6ABC6E; font-weight: bold; }
QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }
QTabWidget::pane { border: 1px solid #BEDFC2; border-radius: 4px; }
QTabBar::tab { background: #BEDFC2; color: #1e3a2f; padding: 7px 18px; margin-right: 3px;
  border-top-left-radius: 5px; border-top-right-radius: 5px; }
QTabBar::tab:selected { background: #43A28C; color: #FFFDF6; font-weight: bold; }
QProgressBar { border: 1px solid #BEDFC2; border-radius: 4px; background: #FFFFFF; text-align: center; }
QProgressBar::chunk { background-color: #6ABC6E; }
QPlainTextEdit, QTextBrowser { background: #FFFFFF; border: 1px solid #BEDFC2; border-radius: 4px; }
"""
