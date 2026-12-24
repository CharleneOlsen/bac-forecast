"""Glue between the page (index.html) and the model (alcohol_calculation.py)."""

import html
import json
import math

import numpy as np
from js import Date, ResizeObserver, localStorage
from pyodide.ffi import create_proxy
from pyscript import document, when

from alcohol_calculation import Drink, Person, simulate, clear_time

BETAS = {"fast": 0.19, "avg": 0.15, "slow": 0.12}   # liver elimination [permille/h]
SAVE_KEY = "bac-forecast.v1"
KEEP_DRINKS_HOURS = 16       # drinks older than this are from another night

drinks = []                  # the whole night lives here
sex = "female"
history = []                 # undo snapshots
last = None                  # data the chart needs, kept for redraws and hover


# ---------- small helpers ----------

def el(id_):
    return document.getElementById(id_)


def set_text(id_, text):
    el(id_).innerText = text


def now_hours():
    d = Date.new()
    h = d.getHours() + d.getMinutes() / 60
    return h + 24 if h < 12 else h          # after midnight still counts as tonight


def clock_to_hours(s):
    """'21:30' -> 21.5, '01:15' -> 25.25, '' -> None"""
    if not s or ":" not in s:
        return None
    hh, mm = s.split(":")[:2]
    h = int(hh) + int(mm) / 60
    return h + 24 if h < 12 else h


def hours_to_clock(h):
    total = round(h * 60) % (24 * 60)
    hh, mm = divmod(total, 60)
    return f"{hh:02d}:{mm:02d}"


def permille(v):
    if v < 0.005:
        return "0.0 ‰"
    return f"{v:.2f} ‰" if v < 1 else f"{v:.1f} ‰"


def bac_at(t, c, hour):
    """BAC at a clock time; 0 outside the simulated window"""
    if hour is None:
        return None
    return float(np.interp(hour, t, c, left=0.0, right=0.0))


# ---------- saving, undo ----------

def drink_to_dict(d):
    return {"type": d.drink_type, "ml": d.volume, "abv": d.abv_fraction * 100,
            "t": d.start_drinking_time, "dur": d.duration, "name": d.name, "dark": d.congeners}


def drink_from_dict(x):
    return Drink(x["type"], x["ml"], x["abv"], x["t"], duration=x["dur"],
                 name=x["name"], congeners=x["dark"])


def snapshot():
    history.append([drink_to_dict(d) for d in drinks])
    del history[:-30]
    el("undo").disabled = False


def save():
    state = {"sex": sex, "saved": Date.now(),
             "drinks": [drink_to_dict(d) for d in drinks]}
    for k in ("age", "weight", "height", "food", "water", "bedT", "wakeT"):
        state[k] = el(k).value
    try:
        localStorage.setItem(SAVE_KEY, json.dumps(state))
    except Exception:
        pass                      # private mode etc.: the app still works without saving


def load():
    global sex
    try:
        state = json.loads(localStorage.getItem(SAVE_KEY) or "{}")
    except Exception:
        return
    for k in ("age", "weight", "height", "food", "water", "bedT", "wakeT"):
        if state.get(k):
            el(k).value = state[k]
    set_sex(state.get("sex", "female"), redraw=False)
    age_h = (Date.now() - state.get("saved", 0)) / 3.6e6
    if age_h < KEEP_DRINKS_HOURS:
        for x in state.get("drinks", []):
            try:
                drinks.append(drink_from_dict(x))
            except (KeyError, ValueError):
                pass


# ---------- drink list ----------

def render_drinks():
    box = el("drinks")
    if not drinks:
        box.innerHTML = '<div class="empty">No drinks logged yet. Tap a preset above to add one.</div>'
        return
    rows = []
    for i, d in enumerate(drinks):
        name = html.escape(d.name)
        rows.append(f"""
        <div class="drow">
          <div class="dtop">
            <span class="dname">{name}<span class="dmeta">{d.alcohol_content:.0f} g · {d.kcal:.0f} kcal</span></span>
            <button class="x" type="button" data-del="{i}" aria-label="Remove {name}">✕</button>
          </div>
          <div class="dgrid">
            <label>ml<input type="number" inputmode="decimal" min="1" data-i="{i}" data-k="ml" value="{d.volume:g}"></label>
            <label>% ABV<input type="number" inputmode="decimal" step="0.1" min="0" data-i="{i}" data-k="abv" value="{d.abv_fraction * 100:g}"></label>
            <label>Start<input type="time" data-i="{i}" data-k="t" value="{hours_to_clock(d.start_drinking_time)}"></label>
            <label>Minutes<input type="number" inputmode="numeric" min="1" data-i="{i}" data-k="min" value="{d.duration * 60:.0f}"></label>
          </div>
        </div>""")
    box.innerHTML = "".join(rows)


def sort_drinks():
    drinks.sort(key=lambda d: d.start_drinking_time)


@when("click", "#presets button")
def add_preset(event):
    b = event.currentTarget
    snapshot()
    drinks.append(Drink(
        b.dataset.type,
        float(b.dataset.ml),
        float(b.dataset.abv),
        now_hours(),
        duration=float(b.dataset.min) / 60,
        name=b.dataset.name,
        congeners=b.dataset.dark == "1",
    ))
    sort_drinks()
    render_drinks()
    update()


@when("input", "#drinks")
def edit_drink(event):
    """typing in a row changes that drink; no re-render, so the cursor stays put"""
    tgt = event.target
    i, k = tgt.getAttribute("data-i"), tgt.getAttribute("data-k")
    if i is None:
        return
    d = drinks[int(i)]
    try:
        if k == "ml":
            v = float(tgt.value)
            if v <= 0:
                return
            d.volume = v
        elif k == "abv":
            v = float(tgt.value)
            if not 0 <= v <= 96:
                return
            d.abv_fraction = v / 100
        elif k == "min":
            v = float(tgt.value)
            if v <= 0:
                return
            d.duration = v / 60
        elif k == "t":
            h = clock_to_hours(tgt.value)
            if h is None:
                return
            d.start_drinking_time = h
    except ValueError:
        return                    # half-typed number like "" or "-"
    update()


@when("change", "#drinks")
def edit_done(event):
    """after a time edit, re-sort; after any edit, refresh grams/kcal labels"""
    sort_drinks()
    render_drinks()


@when("click", "#drinks")
def delete_drink(event):
    btn = event.target.closest("[data-del]")
    if btn is None:
        return
    snapshot()
    del drinks[int(btn.getAttribute("data-del"))]
    render_drinks()
    update()


@when("click", "#clearAll")
def clear_all(event):
    if not drinks:
        return
    snapshot()
    drinks.clear()
    render_drinks()
    update()


@when("click", "#undo")
def undo(event):
    if not history:
        return
    drinks[:] = [drink_from_dict(x) for x in history.pop()]
    el("undo").disabled = not history
    render_drinks()
    update()


@when("click", "#spread")
def spread(event):
    a, b = clock_to_hours(el("spreadA").value), clock_to_hours(el("spreadB").value)
    n = len(drinks)
    if a is None or b is None or b < a or n == 0:
        set_text("clearRange", "Set first and last drink times to spread them.")
        return
    snapshot()
    for i, d in enumerate(drinks):
        d.start_drinking_time = a + (b - a) * i / (n - 1) if n > 1 else a
    render_drinks()
    update()


# ---------- you ----------

def set_sex(value, redraw=True):
    global sex
    sex = value
    el("sexF").setAttribute("aria-pressed", "true" if sex == "female" else "false")
    el("sexM").setAttribute("aria-pressed", "true" if sex == "male" else "false")
    if redraw:
        update()


@when("click", "#sexF")
def pick_female(event):
    set_sex("female")


@when("click", "#sexM")
def pick_male(event):
    set_sex("male")


@when("input", "#age, #weight, #height, #water, #bedT, #wakeT")
def profile_changed(event):
    update()


@when("change", "#food")
def food_changed(event):
    update()


def read_person():
    return Person(
        int(float(el("age").value)),
        sex,
        float(el("height").value),
        float(el("weight").value),
        el("food").value,
    )


# ---------- morning outlook ----------

def outlook(peak, bed_c, wake_c, sleep_h, water, n, dark, food):
    """rule-of-thumb hangover score; returns (score, [(label, points), ...])"""
    f = []
    f.append((f"Peak {permille(peak)}",
              0 if peak < .5 else 1 if peak < .8 else 2 if peak < 1.1 else 3.5 if peak < 1.5 else 5))
    if wake_c is not None:
        f.append(("Alcohol left at wake-up", 3 if wake_c > .3 else 2 if wake_c > .005 else 0))
    if bed_c is not None:
        f.append((f"Going to bed at {permille(bed_c)}", 1 if bed_c > .5 else 0))
    if sleep_h is not None:
        f.append((f"Sleep window {sleep_h:.1f} h", 1 if sleep_h < 6 else 0))
    f.append((f"Water: {water} glass{'es' if water != 1 else ''} for {n} drink{'s' if n != 1 else ''}",
              -0.5 if water >= n else 1 if water < n / 2 else 0))
    f.append(("Dark drinks (congeners)", 1 if dark > n / 2 else 0.5 if dark else 0))
    f.append((f"Stomach: {food}", 0.5 if food == "empty" else 0))
    return max(0.0, sum(p for _, p in f)), f


VERDICTS = [
    (1.5, "Fresh-ish", "Probably fine, maybe a bit slow."),
    (3.5, "Groggy", "Tired and a bit dry, but functional."),
    (6.0, "Rough morning likely", "Headache and low energy are likely."),
    (math.inf, "Hangover very likely", "Plan a slow morning."),
]


# ---------- the main recalculation ----------

def show_empty():
    global last
    last = None
    set_text("clear", "--:--")
    set_text("clearRange", "Tap a drink to start")
    for k in ("peak", "now", "bed", "wake"):
        set_text(k, "–")
    set_text("peakT", "peak")
    set_text("kcal", "0 kcal")
    set_text("kcalSub", "from tonight's drinks")
    set_text("std", "0")
    set_text("verdict", "Fresh")
    el("verdict").className = "verdict"
    set_text("verdictSub", "No alcohol logged.")
    el("meter").style.width = "2%"
    el("factors").innerHTML = ""
    el("tips").innerHTML = "<li>Add drinks as you go, or log tonight's plan in advance to see where it lands.</li>"
    el("dangerCard").hidden = True
    el("chart").innerHTML = ""
    mark_level(0)


def mark_level(peak):
    """highlight the highest level the peak reaches"""
    rows = document.querySelectorAll("#levels li")
    hit = None
    for i in range(rows.length):
        if peak >= float(rows.item(i).getAttribute("data-min")):
            hit = i
    for i in range(rows.length):
        rows.item(i).className = "hit" if i == hit else ""


def update():
    global last
    save()
    if not drinks:
        show_empty()
        return
    try:
        person = read_person()
    except ValueError as e:
        set_text("clearRange", str(e))
        return

    runs = {k: simulate(person, drinks, beta=b) for k, b in BETAS.items()}
    t, c = runs["avg"]
    t_clear = clear_time(t, c)
    t_fast = clear_time(*runs["fast"])
    t_slow = clear_time(*runs["slow"])

    i_peak = int(c.argmax())
    peak, t_peak = float(c[i_peak]), float(t[i_peak])
    bed_h, wake_h = clock_to_hours(el("bedT").value), clock_to_hours(el("wakeT").value)
    bed_c, wake_c = bac_at(t, c, bed_h), bac_at(t, c, wake_h)
    now_h = now_hours()

    # --- readouts
    set_text("clear", hours_to_clock(t_clear) if t_clear else "24 h+")
    if t_fast and t_slow:
        set_text("clearRange", f"Somewhere between {hours_to_clock(t_fast)} and {hours_to_clock(t_slow)}, depending on your liver.")
    else:
        set_text("clearRange", "Not back to zero within 24 hours of your first drink.")
    set_text("peak", permille(peak))
    set_text("peakT", f"peak at {hours_to_clock(t_peak)}")
    set_text("now", permille(bac_at(t, c, now_h)) if t[0] <= now_h <= t[-1] else "–")
    set_text("bed", permille(bed_c) if bed_h else "–")
    set_text("wake", permille(wake_c) if wake_h else "–")

    # --- kcal and standard drinks
    kcal = sum(d.kcal for d in drinks)
    std = sum(d.standard_drinks for d in drinks)
    set_text("kcal", f"{kcal:,.0f} kcal".replace(",", " "))
    set_text("kcalSub", f"from tonight's drinks, about {kcal / 285:.1f} slices of pizza")
    set_text("std", f"{std:.1f}")

    # --- morning outlook
    water = int(float(el("water").value or 0))
    n = len(drinks)
    dark = sum(1 for d in drinks if d.congeners)
    sleep_h = (wake_h - bed_h) if bed_h and wake_h and wake_h > bed_h else None
    score, factors = outlook(peak, bed_c, wake_c, sleep_h, water, n, dark, el("food").value)
    title, sub = next((v, s) for lim, v, s in VERDICTS if score < lim)
    set_text("verdict", title)
    el("verdict").className = "verdict bad" if score >= 3.5 else "verdict"
    set_text("verdictSub", sub + " Rule of thumb, not a promise.")
    el("meter").style.width = f"{min(100, 4 + score / 10 * 96):.0f}%"
    el("factors").innerHTML = "".join(
        f"<li><span>{html.escape(lab)}</span><span>{'+' if p > 0 else ''}{p:g}</span></li>" for lab, p in factors)

    # --- which "feels like" row matches tonight's peak
    mark_level(peak)

    # --- tips
    tips = []
    need = max(0, n - water)
    tips.append(f"Drink {need} glass{'es' if need > 1 else ''} of water now, then a big glass before bed. Aim for one glass per drink."
                if need else "You're matching drinks with water. Keep a glass by the bed too.")
    clear_per_h = BETAS["avg"] * person.r * person.weight / 10        # standard drinks per hour
    hours_drinking = max(1.0, drinks[-1].start_drinking_time - drinks[0].start_drinking_time + 0.5)
    pace = std / hours_drinking
    tip = f"Your liver clears about {clear_per_h:.1f} standard drinks per hour. Tonight you're averaging {pace:.1f} per hour"
    tips.append(tip + (", so the level keeps climbing. Slowing down or alternating with water would flatten the curve."
                       if pace > clear_per_h * 1.3 else "."))
    if wake_h and t_clear and t_clear > wake_h:
        fewer = math.ceil((t_clear - wake_h) * clear_per_h)
        tips.append(f"You'll probably still have alcohol in your blood at {hours_to_clock(wake_h)} (about {permille(wake_c)}). "
                    f"Roughly {fewer} fewer standard drink{'s' if fewer > 1 else ''} would get you to zero by then.")
    if el("food").value == "empty":
        tips.append("Eat something now. Food slows absorption and lowers the peak.")
    if bed_c and bed_c > 0.5:
        tips.append("Going to bed above 0.5 ‰ makes the second half of the night restless, so you wake up less rested.")
    tips.append("Don't drive or ride a bike the next morning on this estimate. Czech law allows 0.0 ‰, and real clearance can be hours later.")
    el("tips").innerHTML = "".join(f"<li>{html.escape(x)}</li>" for x in tips)

    # --- danger
    danger = el("dangerCard")
    if peak >= 2.5:
        danger.hidden = False
        danger.className = "card alert"
        danger.innerHTML = ("<h2>This level is dangerous</h2><p class='small'>An estimated peak above 2.5 ‰ can mean "
                            "alcohol poisoning. Stop drinking. If someone is confused, vomiting while drowsy, breathing "
                            "slowly or can't be woken, call 155 or 112, keep them on their side and don't leave them alone.</p>")
    else:
        danger.hidden = True

    last = {"runs": runs, "t_clear": t_clear, "t_slow": t_slow, "bed": bed_h, "wake": wake_h,
            "peak": peak, "t_peak": t_peak}
    draw_chart()


# ---------- chart (SVG drawn in real pixels, redrawn on resize) ----------

chart_map = {}     # data<->pixel mapping, reused by the hover tooltip


def draw_chart(*_):
    svg = el("chart")
    if last is None:
        svg.innerHTML = ""
        return
    W, H = svg.clientWidth, svg.clientHeight
    if W == 0 or H == 0:
        return
    L, R, T, B = 52, 14, 18, 46        # room for tick labels + axis titles

    t, c = last["runs"]["avg"]
    t0 = float(t[0])
    t1 = max(last["t_slow"] or t[-1], last["wake"] or 0) + 0.5
    t1 = min(t1, float(t[-1]))
    y_max = max(0.6, math.ceil(last["peak"] * 5 + 1) / 5)

    def x(v): return L + (v - t0) / (t1 - t0) * (W - L - R)
    def y(v): return T + (1 - v / y_max) * (H - T - B)

    def points(tt, cc):
        m = tt <= t1
        return " ".join(f"{x(a):.1f},{y(b):.1f}" for a, b in zip(tt[m][::4], cc[m][::4]))

    s = []
    # background zones: how drunk you feel
    zones = [(0.5, 1.0, "tipsy", "var(--accent)", 0.10),
             (1.0, 2.0, "drunk", "var(--bad)", 0.07),
             (2.0, 99, "danger", "var(--bad)", 0.16)]
    for lo, hi, label, colour, alpha in zones:
        if lo >= y_max:
            continue
        top = y(min(hi, y_max))
        s.append(f'<rect x="{L}" y="{top:.1f}" width="{W - L - R}" height="{y(lo) - top:.1f}" '
                 f'fill="{colour}" opacity="{alpha}"/>')
        s.append(f'<text x="{W - R - 6}" y="{y(lo) - 6:.1f}" text-anchor="end" style="fill:{colour}">{label}</text>')
    # horizontal gridlines + labels
    step = 0.5 if y_max > 2 else 0.25 if y_max > 1 else 0.2
    v = 0.0
    while v <= y_max + 1e-9:
        s.append(f'<line x1="{L}" x2="{W - R}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="var(--line)"/>')
        s.append(f'<text x="{L - 6}" y="{y(v) + 4:.1f}" text-anchor="end">{v:g}</text>')
        v += step
    # hour labels
    h_step = max(1, math.ceil((t1 - t0) / (W / 70)))
    for hour in range(math.ceil(t0), math.floor(t1) + 1, h_step):
        s.append(f'<text x="{x(hour):.1f}" y="{y(0) + 18:.1f}" text-anchor="middle">{hours_to_clock(hour)}</text>')
    # axis titles
    s.append(f'<text x="{(L + W - R) / 2:.1f}" y="{H - 4}" text-anchor="middle" style="fill:var(--ink)">time of day</text>')
    s.append(f'<text transform="translate(14 {(T + y(0)) / 2:.1f}) rotate(-90)" text-anchor="middle" '
             f'style="fill:var(--ink)">blood alcohol (‰)</text>')
    # area + main curve
    p = points(t, c)
    s.append(f'<polygon points="{p} {x(t1):.1f},{y(0):.1f} {x(t0):.1f},{y(0):.1f}" fill="var(--rose)" opacity=".25"/>')
    for k in ("fast", "slow"):
        tk, ck = last["runs"][k]
        s.append(f'<polyline points="{points(tk, ck)}" fill="none" stroke="var(--mute)" stroke-width="1.5" stroke-dasharray="4 4" opacity=".7"/>')
    s.append(f'<polyline points="{p}" fill="none" stroke="var(--rose)" stroke-width="2.5" stroke-linejoin="round"/>')
    # drinks as dots on the baseline
    for d in drinks:
        if t0 <= d.start_drinking_time <= t1:
            s.append(f'<circle cx="{x(d.start_drinking_time):.1f}" cy="{y(0):.1f}" r="4" fill="var(--ink)"/>')

    # vertical markers
    def marker(hour, label, colour, row):
        if hour is None or not t0 <= hour <= t1:
            return
        xx = x(hour)
        right = xx > W - 90
        s.append(f'<line x1="{xx:.1f}" x2="{xx:.1f}" y1="{T}" y2="{y(0):.1f}" stroke="{colour}" stroke-width="1.5"/>')
        s.append(f'<text x="{xx + (-5 if right else 5):.1f}" y="{T + 12 + row * 16}" '
                 f'text-anchor="{"end" if right else "start"}" style="fill:{colour}">{label}</text>')

    marker(last["bed"], "bed", "var(--mute)", 0)
    marker(last["wake"], "wake", "var(--accent)", 1)
    marker(last["t_clear"], "0.0 ‰", "var(--rose)", 2)
    # peak: red dot + label
    s.append(f'<circle cx="{x(last["t_peak"]):.1f}" cy="{y(last["peak"]):.1f}" r="5" fill="var(--bad)" '
             f'stroke="var(--panel)" stroke-width="2"/>')
    px = min(x(last["t_peak"]) + 9, W - R - 70)
    py = max(y(last["peak"]) - 10, T + 14)
    s.append(f'<text x="{px:.1f}" y="{py:.1f}" style="fill:var(--bad);font-weight:600">peak {permille(last["peak"])}</text>')
    # hover line (moved by the pointer handler)
    s.append(f'<line id="hx" y1="{T}" y2="{y(0):.1f}" stroke="var(--ink)" opacity="0"/>')

    svg.innerHTML = "".join(s)
    chart_map.update(L=L, R=R, W=W, t0=t0, t1=t1)


@when("pointermove", "#chart")
def hover(event):
    if last is None or not chart_map:
        return
    m = chart_map
    px = event.clientX - el("chart").getBoundingClientRect().left
    hour = m["t0"] + (px - m["L"]) / (m["W"] - m["L"] - m["R"]) * (m["t1"] - m["t0"])
    tip, hx = el("tip"), el("hx")
    if hour < m["t0"] or hour > m["t1"] or hx is None:
        tip.style.display = "none"
        return
    t, c = last["runs"]["avg"]
    hx.setAttribute("x1", px)
    hx.setAttribute("x2", px)
    hx.setAttribute("opacity", ".5")
    tip.innerText = f"{hours_to_clock(hour)} · {permille(bac_at(t, c, hour))}"
    tip.style.display = "block"
    tip.style.left = f"{min(px + 8, m['W'] - 110)}px"
    tip.style.top = "4px"


@when("pointerleave", "#chart")
def hover_end(event):
    el("tip").style.display = "none"
    hx = el("hx")
    if hx is not None:
        hx.setAttribute("opacity", "0")


# ---------- start ----------

resize_observer = ResizeObserver.new(create_proxy(draw_chart))
resize_observer.observe(el("chart"))

load()
render_drinks()
update()
el("undo").disabled = True
