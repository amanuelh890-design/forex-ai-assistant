COLORS = {
    "bg_canvas": "#0B0F19",
    "bg_sidebar": "#0F1524",
    "bg_card": "#131B2E",
    "bg_input": "#1A233A",
    "border": "#24304D",
    "text_primary": "#F1F5F9",
    "text_secondary": "#94A3B8",
    "accent_blue": "#3B82F6",
    "accent_blue_hover": "#2563EB",
    "bullish": "#10B981",
    "bearish": "#EF4444",
    "warning": "#F59E0B",
    "neutral": "#64748B",
}

DARK_FINANCIAL_QSS = f"""
QMainWindow, QWidget {{
    background-color: {COLORS["bg_canvas"]};
    color: {COLORS["text_primary"]};
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
}}

QFrame#Sidebar {{
    background-color: {COLORS["bg_sidebar"]};
    border-right: 1px solid {COLORS["border"]};
}}

QFrame#TopBar {{
    background-color: {COLORS["bg_sidebar"]};
    border-bottom: 1px solid {COLORS["border"]};
}}

QFrame#Card {{
    background-color: {COLORS["bg_card"]};
    border: 1px solid {COLORS["border"]};
    border-radius: 8px;
}}

QPushButton#NavButton {{
    background-color: transparent;
    color: {COLORS["text_secondary"]};
    text-align: left;
    padding: 10px 14px;
    border: none;
    border-radius: 6px;
    font-weight: 600;
}}

QPushButton#NavButton:hover {{
    background-color: {COLORS["bg_input"]};
    color: {COLORS["text_primary"]};
}}

QPushButton#NavButton[active="true"] {{
    background-color: {COLORS["accent_blue"]};
    color: #FFFFFF;
}}

QPushButton#PrimaryButton {{
    background-color: {COLORS["accent_blue"]};
    color: #FFFFFF;
    border: none;
    border-radius: 6px;
    padding: 8px 16px;
    font-weight: 600;
}}

QPushButton#PrimaryButton:hover {{
    background-color: {COLORS["accent_blue_hover"]};
}}

QPushButton#PrimaryButton:disabled {{
    background-color: {COLORS["neutral"]};
    color: #CBD5E1;
}}

QComboBox, QLineEdit, QTextEdit, QPlainTextEdit {{
    background-color: {COLORS["bg_input"]};
    color: {COLORS["text_primary"]};
    border: 1px solid {COLORS["border"]};
    border-radius: 6px;
    padding: 6px 10px;
}}

QComboBox::drop-down {{
    border: none;
    width: 24px;
}}

QTableWidget {{
    background-color: {COLORS["bg_card"]};
    alternate-background-color: {COLORS["bg_sidebar"]};
    gridline-color: {COLORS["border"]};
    border: 1px solid {COLORS["border"]};
    border-radius: 6px;
    selection-background-color: {COLORS["accent_blue"]};
}}

QHeaderView::section {{
    background-color: {COLORS["bg_sidebar"]};
    color: {COLORS["text_secondary"]};
    padding: 8px;
    border: none;
    border-bottom: 1px solid {COLORS["border"]};
    font-weight: 600;
}}

QScrollBar:vertical {{
    background: {COLORS["bg_canvas"]};
    width: 8px;
    margin: 0px;
}}

QScrollBar::handle:vertical {{
    background: {COLORS["border"]};
    border-radius: 4px;
    min-height: 24px;
}}
"""