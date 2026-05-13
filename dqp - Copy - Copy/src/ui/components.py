from typing import Any

import streamlit as st
import pandas as pd
import plotly.express as px


def dq_card(
    title: str,
    value: Any,
    delta: str | None = None,
    delta_color: str = "green",
):
    """Renders a custom DQ metric card."""
    with open("assets/components/dq_card.html", "r") as f:
        html_template = f.read()

    delta_html = (
        "<div style='visibility: hidden; font-size: 0.85rem; margin-top: 8px;'>&nbsp;</div>"
    )
    if delta:
        color = (
            "var(--primary-green)" if delta_color == "green" else "var(--score-critical)"
        )
        arrow = "▲" if delta_color == "green" else "▼"
        delta_html = (
            f"<div style='color: {color}; font-size: 0.85rem; "
            f"font-weight: 600; margin-top: 8px;'>{arrow} {delta}</div>"
        )

    html_template = (
        html_template.replace("{title}", str(title))
        .replace("{value}", str(value))
        .replace("{delta_html}", delta_html)
    )
    st.markdown(html_template, unsafe_allow_html=True)
