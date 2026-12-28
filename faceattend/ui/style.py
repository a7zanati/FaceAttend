from PySide6.QtGui import QColor, QPalette

LIGHT = """
QWidget { font-family: 'Segoe UI', 'Tahoma', 'Arial'; font-size: 10.5pt; color: #1F2A44; }
QMainWindow, QDialog { background: #F4F6FA; color: #1F2A44; }
QLabel { color: #1F2A44; background: transparent; }
QCheckBox, QRadioButton, QGroupBox { color: #1F2A44; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1.5px solid #5D6D7E; border-radius: 3px; background: white; }
QCheckBox::indicator:checked { background: #2F5597; border-color: #2F5597; }
QListWidget { background: white; color: #1F2A44; border: 1px solid #C9D2E3; border-radius: 5px; }
QListWidget#nav { background: #1F2A44; color: #E8ECF4; border: none; border-radius: 0px; font-size: 11pt; }
QListWidget#nav::item { padding: 10px 14px; color: #E8ECF4; }
QListWidget#nav::item:selected { background: #2F5597; color: white; }
QPushButton { background: #2F5597; color: white; border-radius: 6px; padding: 7px 14px; }
QPushButton:hover { background: #3B66B3; }
QPushButton:disabled { background: #9AA7BF; color: #EEF2F7; }
QPushButton[danger="true"] { background: #C0392B; color: white; }
QPushButton[secondary="true"] { background: #5D6D7E; color: white; }
QFrame#card { background: white; border-radius: 10px; border: 1px solid #DDE3EE; }
QLabel#cardValue { font-size: 24pt; font-weight: bold; color: #2F5597; background: transparent; }
QLabel#title { font-size: 16pt; font-weight: bold; color: #1F2A44; background: transparent; }
QLabel#banner { background: #C0392B; color: white; font-size: 15pt; font-weight: bold; padding: 14px; border-radius: 8px; }
QLabel#okbanner { background: #1E8449; color: white; font-size: 15pt; font-weight: bold; padding: 14px; border-radius: 8px; }
QLabel#infobanner { background: #2471A3; color: white; font-size: 14pt; padding: 12px; border-radius: 8px; }
QLabel#warnbar { background: #F5B041; color: #1F2A44; font-weight: bold; padding: 6px; }
QLabel#dangerbar { background: #C0392B; color: white; font-weight: bold; padding: 6px; }
QTableWidget { background: white; alternate-background-color: #F8FAFD; color: #1F2A44; gridline-color: #E5E8EE; selection-background-color: #D6E4FF; selection-color: #000000; }
QHeaderView::section { background: #E9EEF7; color: #1F2A44; padding: 5px; border: none; font-weight: bold; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QTimeEdit, QDateTimeEdit, QTextEdit {
  background: white; color: #1F2A44; border: 1px solid #C9D2E3; border-radius: 5px; padding: 4px; }
QComboBox QAbstractItemView { background: white; color: #1F2A44; selection-background-color: #D6E4FF; selection-color: #1F2A44; }
QTabWidget::pane { border: 1px solid #DDE3EE; background: #F4F6FA; }
QTabBar::tab { background: #E9EEF7; color: #1F2A44; padding: 7px 14px; border-top-left-radius: 5px; border-top-right-radius: 5px; }
QTabBar::tab:selected { background: white; font-weight: bold; }
QScrollArea { background: #F4F6FA; border: none; }
"""

DARK = """
QWidget { font-family: 'Segoe UI', 'Tahoma', 'Arial'; font-size: 10.5pt; color: #E6E9EF; background: #1B1F27; }
QMainWindow, QDialog { background: #1B1F27; color: #E6E9EF; }
QLabel { color: #E6E9EF; background: transparent; }
QCheckBox, QRadioButton, QGroupBox { color: #E6E9EF; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1.5px solid #6B768A; border-radius: 3px; background: #252B36; }
QCheckBox::indicator:checked { background: #2F5597; border-color: #7FA7F5; }
QListWidget#nav { background: #11141A; color: #E6E9EF; border: none; font-size: 11pt; }
QListWidget#nav::item { padding: 10px 14px; color: #E6E9EF; }
QListWidget#nav::item:selected { background: #2F5597; color: white; }
QPushButton { background: #2F5597; color: white; border-radius: 6px; padding: 7px 14px; }
QPushButton:hover { background: #3B66B3; }
QPushButton:disabled { background: #4A5468; color: #9EA8BA; }
QPushButton[danger="true"] { background: #C0392B; color: white; }
QPushButton[secondary="true"] { background: #4A5468; color: white; }
QFrame#card { background: #252B36; border-radius: 10px; border: 1px solid #343C4B; }
QLabel#cardValue { font-size: 24pt; font-weight: bold; color: #7FA7F5; background: transparent; }
QLabel#title { font-size: 16pt; font-weight: bold; color: #E6E9EF; background: transparent; }
QLabel#banner { background: #C0392B; color: white; font-size: 15pt; font-weight: bold; padding: 14px; border-radius: 8px; }
QLabel#okbanner { background: #1E8449; color: white; font-size: 15pt; font-weight: bold; padding: 14px; border-radius: 8px; }
QLabel#infobanner { background: #2471A3; color: white; font-size: 14pt; padding: 12px; border-radius: 8px; }
QLabel#warnbar { background: #B9770E; color: white; font-weight: bold; padding: 6px; }
QLabel#dangerbar { background: #C0392B; color: white; font-weight: bold; padding: 6px; }
QTableWidget { background: #222833; alternate-background-color: #272E3B; color: #E6E9EF; gridline-color: #343C4B; selection-background-color: #2F5597; selection-color: white; }
QHeaderView::section { background: #2B3240; color: #E6E9EF; padding: 5px; border: none; font-weight: bold; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QTimeEdit, QDateTimeEdit, QTextEdit {
  background: #252B36; color: #E6E9EF; border: 1px solid #3A4354; border-radius: 5px; padding: 4px; }
QComboBox QAbstractItemView { background: #252B36; color: #E6E9EF; selection-background-color: #2F5597; selection-color: white; }
"""


def _palette(dark: bool) -> QPalette:
    """Explicit palette so Windows Dark Mode never bleeds white text onto light widgets."""
    p = QPalette()
    if dark:
        p.setColor(QPalette.Window, QColor("#1B1F27"))
        p.setColor(QPalette.WindowText, QColor("#E6E9EF"))
        p.setColor(QPalette.Base, QColor("#252B36"))
        p.setColor(QPalette.AlternateBase, QColor("#272E3B"))
        p.setColor(QPalette.ToolTipBase, QColor("#252B36"))
        p.setColor(QPalette.ToolTipText, QColor("#E6E9EF"))
        p.setColor(QPalette.Text, QColor("#E6E9EF"))
        p.setColor(QPalette.Button, QColor("#2B3240"))
        p.setColor(QPalette.ButtonText, QColor("#E6E9EF"))
        p.setColor(QPalette.BrightText, QColor("#FFFFFF"))
        p.setColor(QPalette.Link, QColor("#7FA7F5"))
        p.setColor(QPalette.Highlight, QColor("#2F5597"))
        p.setColor(QPalette.HighlightedText, QColor("#FFFFFF"))
    else:
        p.setColor(QPalette.Window, QColor("#F4F6FA"))
        p.setColor(QPalette.WindowText, QColor("#1F2A44"))
        p.setColor(QPalette.Base, QColor("#FFFFFF"))
        p.setColor(QPalette.AlternateBase, QColor("#F8FAFD"))
        p.setColor(QPalette.ToolTipBase, QColor("#FFFFFF"))
        p.setColor(QPalette.ToolTipText, QColor("#1F2A44"))
        p.setColor(QPalette.Text, QColor("#1F2A44"))
        p.setColor(QPalette.Button, QColor("#E9EEF7"))
        p.setColor(QPalette.ButtonText, QColor("#1F2A44"))
        p.setColor(QPalette.BrightText, QColor("#FFFFFF"))
        p.setColor(QPalette.Link, QColor("#2F5597"))
        p.setColor(QPalette.Highlight, QColor("#2F5597"))
        p.setColor(QPalette.HighlightedText, QColor("#FFFFFF"))
    return p


def apply(app, theme: str = "light") -> None:
    dark = theme == "dark"
    app.setPalette(_palette(dark))
    app.setStyleSheet(DARK if dark else LIGHT)
