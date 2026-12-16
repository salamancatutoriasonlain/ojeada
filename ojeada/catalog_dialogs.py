"""Diálogos del catálogo de páginas: tamaño de página, dividir páginas,
fusionar páginas y exportar como imágenes (al estilo de PDF Arranger)."""

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

MM = 72 / 25.4

PAPERS = [("A0", 841, 1189), ("A1", 594, 841), ("A2", 420, 594), ("A3", 297, 420), ("A4", 210, 297),
          ("A5", 148, 210), ("A6", 105, 148), ("B4", 250, 353), ("B5", 176, 250),
          ("Carta (Letter)", 215.9, 279.4), ("Legal", 215.9, 355.6), ("Tabloide", 279.4, 431.8)]
MODES = [("scale", "Escala (conserva las proporciones)"), ("stretch", "Estirar hasta llenar el papel"),
         ("none", "Sin escalar (añade o quita márgenes)")]


def _dialog(parent, title, ok="Vale"):
    d = Gtk.Dialog(title=title, transient_for=parent, modal=True)
    d.add_buttons("Cancelar", Gtk.ResponseType.CANCEL, ok, Gtk.ResponseType.OK)
    d.set_default_response(Gtk.ResponseType.OK)
    box = d.get_content_area()
    box.set_spacing(10)
    for side in ("start", "end", "top", "bottom"):
        getattr(box, f"set_margin_{side}")(14)
    return d, box


def _spin(lo, hi, step, value, digits=0):
    s = Gtk.SpinButton.new_with_range(lo, hi, step)
    s.set_digits(digits)
    s.set_value(value)
    s.set_activates_default(True)
    return s


def _frame(title, child):
    f = Gtk.Frame(label=title)
    child.set_margin_start(10)
    child.set_margin_end(10)
    child.set_margin_top(6)
    child.set_margin_bottom(10)
    f.add(child)
    return f


# -- tamaño de página ----------------------------------------------------------------

def page_size(parent, w_pt, h_pt):
    """Devuelve {"w", "h", "mode"} (pt) o {"scale": f}, o None si se cancela."""
    d, box = _dialog(parent, "Tamaño de página")
    top = Gtk.Box(spacing=40, halign=Gtk.Align.CENTER)
    r_fit = Gtk.RadioButton.new_with_label(None, "Ajustar al papel")
    r_rel = Gtk.RadioButton.new_with_label_from_widget(r_fit, "Relativo")
    top.pack_start(r_fit, False, False, 0)
    top.pack_start(r_rel, False, False, 0)
    box.pack_start(top, False, False, 4)

    stack = Gtk.Stack()
    box.pack_start(stack, True, True, 0)

    g = Gtk.Grid(column_spacing=12, row_spacing=10)
    stack.add_named(g, "fit")
    paper = Gtk.ComboBoxText()
    for name, _w, _h in PAPERS:
        paper.append(name, name)
    paper.append("custom", "Personalizado")
    wmm = _spin(1, 5000, 1, w_pt / MM, 2)
    hmm = _spin(1, 5000, 1, h_pt / MM, 2)
    link = Gtk.CheckButton()
    link.set_tooltip_text("Mantener las proporciones al cambiar la anchura o la altura")
    portrait = Gtk.RadioButton.new_with_label(None, "Retrato")
    landscape = Gtk.RadioButton.new_with_label_from_widget(portrait, "Paisaje")
    mode = Gtk.ComboBoxText()
    for key, name in MODES:
        mode.append(key, name)
    mode.set_active_id("scale")
    g.attach(Gtk.Label(label="Tamaño del papel", xalign=0), 0, 0, 1, 1)
    g.attach(paper, 1, 0, 2, 1)
    g.attach(Gtk.Label(label="Anchura", xalign=0), 0, 1, 1, 1)
    g.attach(wmm, 1, 1, 1, 1)
    g.attach(Gtk.Label(label="mm"), 3, 1, 1, 1)
    g.attach(Gtk.Label(label="Altura", xalign=0), 0, 2, 1, 1)
    g.attach(hmm, 1, 2, 1, 1)
    g.attach(Gtk.Label(label="mm"), 3, 2, 1, 1)
    lk = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    lk.pack_start(Gtk.Label(label="┐"), False, False, 0)
    lk.pack_start(link, False, False, 0)
    lk.pack_start(Gtk.Label(label="┘"), False, False, 0)
    g.attach(lk, 2, 1, 1, 2)
    orient = Gtk.Box(spacing=24)
    orient.pack_start(portrait, False, False, 0)
    orient.pack_start(landscape, False, False, 0)
    g.attach(Gtk.Label(label="Orientación", xalign=0), 0, 3, 1, 1)
    g.attach(orient, 1, 3, 3, 1)
    g.attach(Gtk.Label(label="Modo de ajuste", xalign=0), 0, 4, 1, 1)
    g.attach(mode, 1, 4, 3, 1)

    rel = Gtk.Grid(column_spacing=12, row_spacing=10, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
    scale = _spin(1, 1000, 5, 100, 1)
    rel.attach(Gtk.Label(label="Escala", xalign=0), 0, 0, 1, 1)
    rel.attach(scale, 1, 0, 1, 1)
    rel.attach(Gtk.Label(label="%"), 2, 0, 1, 1)
    info = Gtk.Label(xalign=0)
    info.get_style_context().add_class("dim-label")
    rel.attach(info, 0, 1, 3, 1)
    stack.add_named(rel, "rel")

    busy = [False]
    ratio = [w_pt / h_pt]

    def match_paper():
        w, h = sorted((wmm.get_value(), hmm.get_value()))
        for name, pw, ph in PAPERS:
            if abs(w - pw) < 0.6 and abs(h - ph) < 0.6:
                return name
        return "custom"

    def sync_from_size(*_a):
        if busy[0]:
            return
        busy[0] = True
        paper.set_active_id(match_paper())
        (landscape if wmm.get_value() > hmm.get_value() else portrait).set_active(True)
        busy[0] = False

    def on_w(*_a):
        if busy[0]:
            return
        if link.get_active():
            busy[0] = True
            hmm.set_value(wmm.get_value() / ratio[0])
            busy[0] = False
        sync_from_size()
        if not link.get_active():
            ratio[0] = wmm.get_value() / hmm.get_value()

    def on_h(*_a):
        if busy[0]:
            return
        if link.get_active():
            busy[0] = True
            wmm.set_value(hmm.get_value() * ratio[0])
            busy[0] = False
        sync_from_size()
        if not link.get_active():
            ratio[0] = wmm.get_value() / hmm.get_value()

    def on_paper(*_a):
        if busy[0]:
            return
        pid = paper.get_active_id()
        for name, pw, ph in PAPERS:
            if name == pid:
                busy[0] = True
                if landscape.get_active():
                    pw, ph = ph, pw
                wmm.set_value(pw)
                hmm.set_value(ph)
                ratio[0] = pw / ph
                busy[0] = False

    def on_orient(btn):
        if busy[0] or not btn.get_active():
            return
        w, h = wmm.get_value(), hmm.get_value()
        if (landscape.get_active() and w < h) or (portrait.get_active() and w > h):
            busy[0] = True
            wmm.set_value(h)
            hmm.set_value(w)
            ratio[0] = h / w
            busy[0] = False

    def on_link(*_a):
        ratio[0] = wmm.get_value() / hmm.get_value()

    def on_scale(*_a):
        f = scale.get_value() / 100
        info.set_text(f"Resultado: {w_pt * f / MM:.1f} × {h_pt * f / MM:.1f} mm")

    wmm.connect("value-changed", on_w)
    hmm.connect("value-changed", on_h)
    paper.connect("changed", on_paper)
    portrait.connect("toggled", on_orient)
    landscape.connect("toggled", on_orient)
    link.connect("toggled", on_link)
    scale.connect("value-changed", on_scale)
    r_fit.connect("toggled", lambda b: stack.set_visible_child_name("fit" if b.get_active() else "rel"))
    sync_from_size()
    on_scale()
    d.show_all()
    r = d.run()
    res = None
    if r == Gtk.ResponseType.OK:
        if r_fit.get_active():
            res = {"w": wmm.get_value() * MM, "h": hmm.get_value() * MM, "mode": mode.get_active_id() or "scale"}
        else:
            res = {"scale": scale.get_value() / 100}
    d.destroy()
    return res


# -- dividir páginas --------------------------------------------------------------

def _parts_box(title_n, title_col, title_pct, unit):
    """Número de partes + tabla de porcentajes. Devuelve (widget, función que da las fracciones)."""
    v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    h = Gtk.Box(spacing=10)
    n = _spin(1, 20, 1, 2 if unit == "col" else 1)
    h.pack_start(Gtk.Label(label=title_n), False, False, 0)
    h.pack_end(n, False, False, 0)
    v.pack_start(h, False, False, 0)
    equal = Gtk.CheckButton(label=("Columnas" if unit == "col" else "Filas") + " con proporciones iguales")
    equal.set_active(True)
    v.pack_start(equal, False, False, 0)
    store = Gtk.ListStore(int, float)
    tree = Gtk.TreeView(model=store)
    tree.append_column(Gtk.TreeViewColumn(title_col, Gtk.CellRendererText(), text=0))
    rt = Gtk.CellRendererText(editable=False)
    col = Gtk.TreeViewColumn(title_pct, rt, text=1)
    col.set_cell_data_func(rt, lambda c, cell, m, it, d: cell.set_property("text", f"{m[it][1]:g}"))
    tree.append_column(col)
    sw = Gtk.ScrolledWindow(min_content_height=110)
    sw.add(tree)
    v.pack_start(sw, True, True, 0)

    def fill(*_a):
        k = int(n.get_value())
        old = [r[1] for r in store]
        store.clear()
        if equal.get_active() or len(old) != k:
            vals = [round(100 / k, 4)] * k
        else:
            vals = old
        for i, p in enumerate(vals, 1):
            store.append([i, p])
        rt.set_property("editable", not equal.get_active())

    def edited(cell, path, text):
        try:
            val = float(text.replace(",", "."))
        except ValueError:
            return
        if 0 < val < 100:
            store[path][1] = val

    rt.connect("edited", edited)
    n.connect("value-changed", fill)
    equal.connect("toggled", fill)
    fill()

    def fractions():
        vals = [max(r[1], 0.01) for r in store]
        tot = sum(vals)
        acc, out = 0.0, []
        for p in vals:
            out.append((acc / tot, (acc + p) / tot))
            acc += p
        return out
    return v, fractions


def split_pages(parent):
    """Devuelve (fracciones de columnas, fracciones de filas) o None."""
    d, box = _dialog(parent, "Dividir las páginas")
    h = Gtk.Box(spacing=14, homogeneous=True)
    cw, cols = _parts_box("Número de columnas", "#Col", "Anchura en %", "col")
    rw, rows = _parts_box("Número de filas", "#Fil", "Altura en %", "row")
    h.pack_start(_frame("Columnas", cw), True, True, 0)
    h.pack_start(_frame("Filas", rw), True, True, 0)
    box.pack_start(h, True, True, 0)
    hint = Gtk.Label(label="Con las proporciones desiguales, haga doble clic en un porcentaje para cambiarlo.",
                     xalign=0, wrap=True)
    hint.get_style_context().add_class("dim-label")
    box.pack_start(hint, False, False, 0)
    d.show_all()
    r = d.run()
    res = (cols(), rows()) if r == Gtk.ResponseType.OK else None
    d.destroy()
    if res and len(res[0]) == 1 and len(res[1]) == 1:
        return None
    return res


# -- fusionar páginas ------------------------------------------------------------------

def merge_pages(parent, cell_w, cell_h, count):
    """Devuelve {"margin" (pt), "cols", "rows", "horizontal", "ltr", "ttb"} o None."""
    d, box = _dialog(parent, "Fusionar páginas")
    g = Gtk.Grid(column_spacing=14, row_spacing=10, halign=Gtk.Align.CENTER)
    margin = _spin(0, 200, 1, 0, 1)
    cols = _spin(1, 20, 1, 2)
    rows = _spin(1, 20, 1, max(1, -(-count // 2)) if count <= 4 else 1)
    g.attach(Gtk.Label(label="Margen", xalign=0), 0, 0, 1, 1)
    g.attach(margin, 1, 0, 1, 1)
    g.attach(Gtk.Label(label="mm", xalign=0), 2, 0, 1, 1)
    g.attach(Gtk.Label(label="Columnas", xalign=0), 0, 1, 1, 1)
    g.attach(cols, 1, 1, 1, 1)
    g.attach(Gtk.Label(label="Filas", xalign=0), 0, 2, 1, 1)
    g.attach(rows, 1, 2, 1, 1)
    box.pack_start(g, False, False, 0)

    og = Gtk.Grid(column_spacing=30, row_spacing=12)
    hor = Gtk.RadioButton.new_with_label(None, "Horizontal")
    ver = Gtk.RadioButton.new_with_label_from_widget(hor, "Vertical")
    ltr = Gtk.RadioButton.new_with_label(None, "De izquierda a derecha")
    rtl = Gtk.RadioButton.new_with_label_from_widget(ltr, "De derecha a izquierda")
    ttb = Gtk.RadioButton.new_with_label(None, "De arriba a abajo")
    btt = Gtk.RadioButton.new_with_label_from_widget(ttb, "De abajo a arriba")
    for r_, (a, b) in enumerate(((hor, ver), (ltr, rtl), (ttb, btt))):
        og.attach(a, 0, r_, 1, 1)
        og.attach(b, 1, r_, 1, 1)
    box.pack_start(_frame("Orden de páginas", og), False, False, 6)
    info = Gtk.Label(xalign=0)
    box.pack_start(info, False, False, 6)

    def update(*_a):
        m = margin.get_value() * MM
        c, r_ = int(cols.get_value()), int(rows.get_value())
        W = c * cell_w + (c + 1) * m
        H = r_ * cell_h + (r_ + 1) * m
        sheets = -(-count // (c * r_))
        info.set_text(f"Tamaño de la página fusionada: {W / MM:.1f} mm × {H / MM:.1f} mm"
                      f"   ·   {count} páginas → {sheets} hoja{'s' if sheets != 1 else ''}")
    for w in (margin, cols, rows):
        w.connect("value-changed", update)
    update()
    d.show_all()
    r = d.run()
    res = None
    if r == Gtk.ResponseType.OK:
        res = {"margin": margin.get_value() * MM, "cols": int(cols.get_value()), "rows": int(rows.get_value()),
               "horizontal": hor.get_active(), "ltr": ltr.get_active(), "ttb": ttb.get_active()}
    d.destroy()
    return res


# -- exportar como imágenes ---------------------------------------------------------

def parse_ranges(spec, n):
    """«1-3, 7, 10-» → índices (desde 0). ValueError si no es válido."""
    out = []
    for part in spec.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        a, dash, b = part.partition("-")
        a = int(a) - 1 if a.strip() else 0
        b = (int(b) - 1 if b.strip() else n - 1) if dash else a
        if a > b:
            a, b = b, a
        out += [i for i in range(a, b + 1) if 0 <= i < n]
    if not out:
        raise ValueError(spec)
    return out


def export_images(parent, n, selected):
    """Devuelve {"pages": [índices], "fmt": "png"|"jpg", "dpi", "quality"} o None."""
    d, box = _dialog(parent, "Exportar páginas como imágenes", ok="Exportar…")
    grid = Gtk.Grid(column_spacing=12, row_spacing=8)
    r_sel = Gtk.RadioButton.new_with_label(None, f"Las seleccionadas ({len(selected)})")
    r_all = Gtk.RadioButton.new_with_label_from_widget(r_sel, f"Todas ({n})")
    r_rng = Gtk.RadioButton.new_with_label_from_widget(r_sel, "Intervalo:")
    rng = Gtk.Entry(placeholder_text="p. ej. 1-5, 8, 12-", hexpand=True)
    r_odd = Gtk.RadioButton.new_with_label_from_widget(r_sel, "Alternadas: impares (1, 3, 5…)")
    r_even = Gtk.RadioButton.new_with_label_from_widget(r_sel, "Alternadas: pares (2, 4, 6…)")
    r_step = Gtk.RadioButton.new_with_label_from_widget(r_sel, "Una de cada")
    step = _spin(2, 100, 1, 3)
    start = _spin(1, max(n, 1), 1, 1)
    sh = Gtk.Box(spacing=6)
    sh.pack_start(step, False, False, 0)
    sh.pack_start(Gtk.Label(label="empezando en la"), False, False, 0)
    sh.pack_start(start, False, False, 0)
    if not selected:
        r_sel.set_sensitive(False)
        r_all.set_active(True)
    rng.connect("changed", lambda e: r_rng.set_active(True))
    grid.attach(r_sel, 0, 0, 2, 1)
    grid.attach(r_all, 0, 1, 2, 1)
    grid.attach(r_rng, 0, 2, 1, 1)
    grid.attach(rng, 1, 2, 1, 1)
    grid.attach(r_odd, 0, 3, 2, 1)
    grid.attach(r_even, 0, 4, 2, 1)
    grid.attach(r_step, 0, 5, 1, 1)
    grid.attach(sh, 1, 5, 1, 1)
    box.pack_start(_frame("Páginas", grid), False, False, 0)

    g2 = Gtk.Grid(column_spacing=12, row_spacing=8)
    fmt = Gtk.ComboBoxText()
    fmt.append("png", "PNG (sin pérdidas)")
    fmt.append("jpg", "JPEG (más pequeño)")
    fmt.set_active_id("png")
    dpi = _spin(36, 1200, 10, 150)
    q = _spin(10, 100, 5, 90)
    g2.attach(Gtk.Label(label="Formato", xalign=0), 0, 0, 1, 1)
    g2.attach(fmt, 1, 0, 2, 1)
    g2.attach(Gtk.Label(label="Resolución", xalign=0), 0, 1, 1, 1)
    g2.attach(dpi, 1, 1, 1, 1)
    g2.attach(Gtk.Label(label="ppp", xalign=0), 2, 1, 1, 1)
    ql = Gtk.Label(label="Calidad JPEG", xalign=0)
    g2.attach(ql, 0, 2, 1, 1)
    g2.attach(q, 1, 2, 1, 1)
    fmt.connect("changed", lambda c: (q.set_sensitive(c.get_active_id() == "jpg"),
                                      ql.set_sensitive(c.get_active_id() == "jpg")))
    q.set_sensitive(False)
    ql.set_sensitive(False)
    box.pack_start(_frame("Imagen", g2), False, False, 0)
    d.show_all()
    while True:
        r = d.run()
        if r != Gtk.ResponseType.OK:
            d.destroy()
            return None
        try:
            if r_sel.get_active():
                pages = list(selected)
            elif r_all.get_active():
                pages = list(range(n))
            elif r_rng.get_active():
                pages = parse_ranges(rng.get_text(), n)
            elif r_odd.get_active():
                pages = list(range(0, n, 2))
            elif r_even.get_active():
                pages = list(range(1, n, 2))
            else:
                pages = list(range(int(start.get_value()) - 1, n, int(step.get_value())))
            if not pages:
                raise ValueError
        except ValueError:
            m = Gtk.MessageDialog(transient_for=d, modal=True, message_type=Gtk.MessageType.WARNING,
                                  buttons=Gtk.ButtonsType.CLOSE, text="Intervalo de páginas no válido.")
            m.run()
            m.destroy()
            continue
        res = {"pages": pages, "fmt": fmt.get_active_id(), "dpi": dpi.get_value(), "quality": int(q.get_value())}
        d.destroy()
        return res
