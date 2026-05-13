import streamlit as st


def inject_dimension_tooltip_styles() -> None:
    """Inject global CSS for dimension scorecard hover tooltips AND KPI card tooltips.
    Call once at the top of the dashboard page — NOT inside a column.
    """
    st.markdown("""
    <style>
    /* ── shared wrapper ── */
    .dq-dim-wrapper, .dq-kpi-wrapper {
        position: relative;
        display: block;
    }
    /* ── shared tooltip base ── */
    .dq-dim-tooltip, .dq-kpi-tooltip {
        visibility: hidden;
        opacity: 0;
        pointer-events: none;
        position: absolute;
        bottom: calc(100% + 12px);
        left: 50%;
        transform: translateX(-50%) translateY(4px);
        width: 260px;
        background: linear-gradient(135deg, #1F2937 0%, #374151 100%);
        color: white;
        padding: 13px 15px;
        border-radius: 9px;
        box-shadow: 0 12px 28px rgba(0,0,0,0.28), 0 4px 10px rgba(0,0,0,0.15);
        z-index: 99999;
        border: 1px solid #4B5563;
        transition: opacity 0.2s ease, visibility 0.2s ease, transform 0.2s ease;
    }
    .dq-dim-tooltip::after, .dq-kpi-tooltip::after {
        content: "";
        position: absolute;
        top: 100%;
        left: 50%;
        margin-left: -8px;
        border-width: 8px;
        border-style: solid;
        border-color: #374151 transparent transparent transparent;
    }
    .dq-dim-wrapper:hover .dq-dim-tooltip,
    .dq-kpi-wrapper:hover .dq-kpi-tooltip {
        visibility: visible;
        opacity: 1;
        transform: translateX(-50%) translateY(0px);
    }
    .dq-dim-tooltip-title, .dq-kpi-tooltip-title {
        font-size: 0.87rem;
        font-weight: 700;
        color: #F9FAFB;
        margin-bottom: 7px;
        padding-bottom: 7px;
        border-bottom: 1px solid #4B5563;
        display: flex;
        align-items: center;
        gap: 7px;
    }
    .dq-dim-tooltip-body, .dq-kpi-tooltip-body {
        font-size: 0.76rem;
        color: #D1D5DB;
        line-height: 1.55;
    }

    </style>
    """, unsafe_allow_html=True)


def inline_kpi_card(
    title: str,
    value: str,
    delta: float | None = None,
    delta_label: str = "vs scan précédent",
    description: str | None = None,
    icon: str = "📊",
) -> None:
    """Primary KPI card with hover tooltip description."""
    if delta is None:
        delta_html = "<div style='height:18px;'></div>"
    else:
        color  = "#166534" if delta >= 0 else "#991B1B"
        bg     = "#F0FDF4" if delta >= 0 else "#FEF2F2"
        symbol = "+" if delta >= 0 else ""
        delta_html = (
            f'<div style="margin-top:5px;">'
            f'<span style="background:{bg};color:{color};padding:1px 8px;'
            f'font-size:0.7rem;font-weight:600;">'
            f'{symbol}{delta:+.1f} pp</span>'
            f'<span style="font-size:0.68rem;color:#9CA3AF;margin-left:6px;">{delta_label}</span>'
            f'</div>'
        )
    tooltip_html = ""
    info_badge = ""
    if description:
        tooltip_html = (
            f'<div class="dq-kpi-tooltip">'
            f'<div class="dq-kpi-tooltip-title"><span>{icon}</span>{title}</div>'
            f'<div class="dq-kpi-tooltip-body">{description}</div>'
            f'</div>'
        )
        info_badge = '&nbsp;<span style="font-size:0.6rem;color:#9CA3AF;">ⓘ</span>'

    st.markdown(
        f'<div class="dq-kpi-wrapper">'
        f'{tooltip_html}'
        f'<div style="background:white;border:1px solid #E5E7EB;border-top:2px solid #009639;'
        f'padding:16px;margin-bottom:12px;cursor:{"help" if description else "default"};">'
        f'<div style="font-size:0.68rem;color:#6B7280;text-transform:uppercase;'
        f'font-weight:600;letter-spacing:.08em;margin-bottom:6px;">{title}{info_badge}</div>'
        f'<div style="font-size:1.9rem;font-weight:700;color:#111827;line-height:1;">{value}</div>'
        f'{delta_html}'
        f'</div></div>',
        unsafe_allow_html=True,
    )


def small_kpi(
    label: str,
    value,
    color: str = "#111827",
    description: str | None = None,
    icon: str = "📊",
) -> None:
    """Compact secondary KPI with hover tooltip description."""
    tooltip_html = ""
    info_badge = ""
    if description:
        tooltip_html = (
            f'<div class="dq-kpi-tooltip">'
            f'<div class="dq-kpi-tooltip-title"><span>{icon}</span>{label}</div>'
            f'<div class="dq-kpi-tooltip-body">{description}</div>'
            f'</div>'
        )
        info_badge = '&nbsp;<span style="font-size:0.6rem;color:#9CA3AF;">ⓘ</span>'

    st.markdown(
        f'<div class="dq-kpi-wrapper">'
        f'{tooltip_html}'
        f'<div style="background:white;border:1px solid #E5E7EB;padding:12px 14px;margin-bottom:8px;'
        f'cursor:{"help" if description else "default"};">'
        f'<div style="font-size:0.68rem;color:#6B7280;text-transform:uppercase;'
        f'font-weight:600;letter-spacing:.08em;margin-bottom:4px;">{label}{info_badge}</div>'
        f'<div style="font-size:1.4rem;font-weight:700;color:{color};">{value}</div>'
        f'</div></div>',
        unsafe_allow_html=True,
    )


# DIMENSION DEFINITIONS IN FRENCH
DIMENSION_DEFINITIONS_FR = {
    "Complétude": {
        "title": "Complétude",
        "description": "Mesure si toutes les valeurs de données requises sont présentes. Les valeurs manquantes ou nulles réduisent le score de complétude.",
        "icon": "📋"
    },
    "Unicité": {
        "title": "Unicité",
        "description": "Mesure si les enregistrements de données sont exempts de doublons. Les entrées dupliquées indiquent des problèmes de qualité des données.",
        "icon": "🔑"
    },
    "Cohérence": {
        "title": "Cohérence",
        "description": "Mesure si les valeurs de données sont cohérentes dans l'ensemble du jeu de données. Les formats incohérents ou les valeurs contradictoires réduisent le score.",
        "icon": "🔗"
    },
    "Validité": {
        "title": "Validité",
        "description": "Mesure si les données sont conformes aux formats, plages et règles métier définis. Les entrées invalides échouent aux contrôles de validation.",
        "icon": "✓"
    },
    "Actualité": {
        "title": "Actualité",
        "description": "Mesure si les données sont disponibles quand nécessaire et reflètent l'état actuel. Les données obsolètes ou retardées réduisent l'actualité.",
        "icon": "⏱"
    },
    "Exactitude": {
        "title": "Exactitude",
        "description": "Mesure si les données représentent correctement les valeurs du monde réel. Les données inexactes conduisent à des décisions métier incorrectes.",
        "icon": "🎯"
    },
}


def dimension_scorecard(dim: str, pct: float | None, delta: float | None) -> str:
    """Dimension scorecard — horizontal bar + percentage, with styled hover tooltip card in French."""
    import math
    # Treat float NaN as None (no data available)
    if pct is None or (isinstance(pct, float) and math.isnan(pct)):
        pct = None
    if delta is not None and isinstance(delta, float) and math.isnan(delta):
        delta = None

    if pct is None:
        bar_color, text_color, vstr = "#E5E7EB", "#9CA3AF", "N/A"
        bar_w = "0%"
    elif pct >= 90:
        bar_color, text_color = "#009639", "#166534"
        vstr, bar_w = f"{pct:.1f}%", f"{pct:.0f}%"
    elif pct >= 75:
        bar_color, text_color = "#D97706", "#92400E"
        vstr, bar_w = f"{pct:.1f}%", f"{pct:.0f}%"
    else:
        bar_color, text_color = "#DC2626", "#991B1B"
        vstr, bar_w = f"{pct:.1f}%", f"{pct:.0f}%"

    if delta is not None and abs(delta) >= 0.05:
        arrow = "▲" if delta >= 0 else "▼"
        dc    = "#166534" if delta >= 0 else "#991B1B"
        dbg   = "#F0FDF4" if delta >= 0 else "#FEF2F2"
        dhtml = (f'<span style="background:{dbg};color:{dc};padding:1px 6px;'
                 f'font-size:0.65rem;font-weight:600;">{arrow} {abs(delta):.1f}</span>')
    else:
        dhtml = ""

    dim_info = DIMENSION_DEFINITIONS_FR.get(dim, {
        "title": dim,
        "description": "Dimension de qualité des données",
        "icon": "📊"
    })
    
    # Build card using global CSS classes (injected once via inject_dimension_tooltip_styles)
    # CSS :hover works in Streamlit; JS event handlers do not.
    tooltip_html = (
        f'<div class="dq-dim-tooltip">'
        f'<div class="dq-dim-tooltip-title">'
        f'<span>{dim_info["icon"]}</span>{dim_info["title"]}'
        f'</div>'
        f'<div class="dq-dim-tooltip-body">{dim_info["description"]}</div>'
        f'</div>'
    )
    return (
        f'<div class="dq-dim-wrapper">'
        f'{tooltip_html}'
        f'<div style="background:white;border:1px solid #E5E7EB;'
        f'border-left:3px solid {bar_color};padding:12px 14px;margin-bottom:8px;cursor:help;">'
        f'<div style="display:flex;justify-content:space-between;align-items:baseline;margin-bottom:8px;">'
        f'<div style="font-size:0.68rem;color:#6B7280;text-transform:uppercase;'
        f'font-weight:600;letter-spacing:.07em;">'
        f'{dim}&nbsp;<span style="font-size:0.6rem;color:#9CA3AF;">ⓘ</span></div>'
        f'<div style="display:flex;align-items:center;gap:6px;">'
        f'<div style="font-size:1.1rem;font-weight:700;color:{text_color};">{vstr}</div>'
        f'{dhtml}</div></div>'
        f'<div style="height:3px;background:#F3F4F6;">'
        f'<div style="height:3px;background:{bar_color};width:{bar_w};"></div>'
        f'</div></div></div>'
    )
