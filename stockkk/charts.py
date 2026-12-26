"""The dashboard's charts (Altair). One y-axis each, thin lines, names at the line ends, values on hover.
Colours: the first two slots of a colour-blind-checked palette for the two series, grey for context lines,
and the reserved 'critical' red only for the safety-exit level, always with its label."""
import altair as alt
import pandas as pd

LIGHT = {"a": "#257de0", "b": "#f47230", "muted": "#9c9c9c", "ink": "#191919", "ink2": "#666666",
         "grid": "#e7e7e7", "bad": "#dc3c3d"}
DARK = {"a": "#338ced", "b": "#e76624", "muted": "#7a7a7a", "ink": "#efefef", "ink2": "#9c9c9c",
        "grid": "#303030", "bad": "#dc3c3d"}


def _axes(p, fmt="%b %Y"):
    grid = dict(gridColor=p["grid"], domainColor=p["grid"], tickColor=p["grid"], labelColor=p["ink2"],
                titleColor=p["ink2"], gridDash=[])
    return alt.Axis(title=None, format=fmt, grid=False, **{k: v for k, v in grid.items() if k != "gridColor"}), grid


def lines(df: pd.DataFrame, value_title: str, dark: bool = False, money: bool = True, height: int = 300) -> alt.Chart:
    """df: a date column 'date' plus one column per line (at most two). Same unit, one axis."""
    p = DARK if dark else LIGHT
    names = [c for c in df.columns if c != "date"][:2]
    long = df.melt("date", names, "line", "value").dropna()
    xaxis, grid = _axes(p, "%d %b" if (df["date"].max() - df["date"].min()).days < 120 else "%b %Y")
    fmt = ",.0f" if money else ",.1f"  # d3 number formats take no ₹ sign: the unit sits in the axis title
    color = alt.Color("line:N", scale=alt.Scale(domain=names, range=[p["a"], p["b"]][:len(names)]),
                      legend=alt.Legend(title=None, orient="top", labelColor=p["ink"]) if len(names) > 1 else None)
    base = alt.Chart(long).encode(
        x=alt.X("date:T", axis=xaxis),
        y=alt.Y("value:Q", axis=alt.Axis(title=value_title, format=fmt, **grid), scale=alt.Scale(zero=False)),
        color=color)
    line = base.mark_line(strokeWidth=2)
    ends = long.sort_values("date").groupby("line").tail(1)
    labels = alt.Chart(ends).mark_text(align="left", dx=6, color=p["ink"], fontSize=12).encode(
        x="date:T", y="value:Q", text=alt.Text("value:Q", format=fmt))
    hover = alt.selection_point(fields=["date"], nearest=True, on="pointerover", empty=False)
    wide = df[["date", *names]]
    rule = alt.Chart(wide).mark_rule(color=p["muted"]).encode(
        x="date:T", opacity=alt.condition(hover, alt.value(0.6), alt.value(0)),
        tooltip=[alt.Tooltip("date:T", title="Date", format="%d %b %Y"),
                 *[alt.Tooltip(f"{n}:Q", format=fmt) for n in names]]).add_params(hover)
    return (line + labels + rule).properties(height=height, padding={"right": 70, "left": 5, "top": 5, "bottom": 5})


def price(df: pd.DataFrame, stop: float | None = None, entry: float | None = None, dark: bool = False,
          height: int = 280) -> alt.Chart:
    """df: date, close, and optionally avg200 (the 200-day average). stop / entry draw labelled levels."""
    p = DARK if dark else LIGHT
    xaxis, grid = _axes(p)
    y = alt.Y("close:Q", axis=alt.Axis(title="Price (₹)", format=",.0f", **grid), scale=alt.Scale(zero=False))
    tips = [alt.Tooltip("date:T", title="Date", format="%d %b %Y"), alt.Tooltip("close:Q", title="Price (₹)", format=",.2f")]
    layers = []
    if "avg200" in df and df["avg200"].notna().any():
        tips.append(alt.Tooltip("avg200:Q", title="200-day average (₹)", format=",.2f"))
        avg = df.dropna(subset=["avg200"])
        layers.append(alt.Chart(avg).mark_line(strokeWidth=1.5, color=p["muted"]).encode(x="date:T", y="avg200:Q"))
        layers.append(alt.Chart(avg.tail(1)).mark_text(align="left", dx=6, color=p["ink2"], fontSize=11,
                                                       text="200-day average").encode(x="date:T", y="avg200:Q"))
    layers.append(alt.Chart(df).mark_line(strokeWidth=2, color=p["a"]).encode(x=alt.X("date:T", axis=xaxis), y=y))
    layers.append(alt.Chart(df.tail(1)).mark_text(align="left", dx=6, dy=-8, color=p["ink"], fontSize=12).encode(
        x="date:T", y="close:Q", text=alt.Text("close:Q", format=",.0f")))
    for level, label, colour in ((stop, "Safety exit", p["bad"]), (entry, "Buy price", p["ink2"])):
        if level is not None and not pd.isna(level):
            lv = pd.DataFrame({"y": [level], "date": [df["date"].iloc[0]], "label": [f"{label} ₹{level:,.0f}"]})
            layers.append(alt.Chart(lv).mark_rule(color=colour, strokeWidth=1).encode(y="y:Q"))
            layers.append(alt.Chart(lv).mark_text(align="left", dx=4, dy=-6, color=p["ink"], fontSize=11).encode(
                x="date:T", y="y:Q", text="label:N"))
    hover = alt.selection_point(fields=["date"], nearest=True, on="pointerover", empty=False)
    layers.append(alt.Chart(df).mark_rule(color=p["muted"]).encode(
        x="date:T", opacity=alt.condition(hover, alt.value(0.6), alt.value(0)), tooltip=tips).add_params(hover))
    return alt.layer(*layers).properties(height=height, padding={"right": 85, "left": 5, "top": 5, "bottom": 5})
