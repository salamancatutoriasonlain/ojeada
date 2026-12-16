"""Curva suave para los trazos a mano alzada.

Traducción del algoritmo de Skim (+[PDFAnnotation setPoints:ofSkimNotePath:],
PDFAnnotation_SKNExtensions.m, licencia BSD): une los puntos con curvas de
Bézier cuyos puntos de control se calculan a partir de los vecinos, así el
trazo se ve igual de suave que en Skim.
"""

import math


def smooth_segments(points):
    """Lista de segmentos: ('M', p), ('L', p) o ('C', c1, c2, p)."""
    pts = [tuple(p) for p in points]
    n = len(pts)
    if n == 0:
        return []
    segs = [("M", pts[0])]
    if n == 1:
        return segs
    cp1 = pts[0]
    diff = (0.0, 0.0)
    d2 = 0.0
    was_edge = True
    point = pts[0]
    for i in range(1, n):
        prev = point
        point = pts[i]
        if i == 1:
            diff = (point[0] - prev[0], point[1] - prev[1])
            d2 = math.hypot(*diff)
            cp1 = prev
            continue
        diff1, d1 = diff, d2
        diff = (point[0] - prev[0], point[1] - prev[1])
        d2 = math.hypot(*diff)
        cp2 = prev
        d0 = 0.0
        if d1 > 0 and d2 > 0:
            diff1 = (d2 * diff1[0] + d1 * diff[0], d2 * diff1[1] + d1 * diff[1])
            d0 = math.sqrt(d1 * d2)
            cp2 = (prev[0] - diff1[0] / (3 * (d0 + d2)), prev[1] - diff1[1] / (3 * (d0 + d2)))
        if d1 <= 0 or (d2 <= 0 and was_edge):
            segs.append(("L", prev))
        else:
            segs.append(("C", cp1, cp2, prev))
        cp1 = prev
        if d1 > 0 and d2 > 0:
            cp1 = (prev[0] + diff1[0] / (3 * (d0 + d1)), prev[1] + diff1[1] / (3 * (d0 + d1)))
        was_edge = d1 <= 0
    if n == 2 or d2 <= 0 or was_edge:
        segs.append(("L", point))
    else:
        segs.append(("C", cp1, point, point))
    return segs


def simplify(points, tol):
    """Ramer-Douglas-Peucker: quita puntos redundantes (tol en las mismas unidades)."""
    pts = list(points)
    if len(pts) < 3:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        ax, ay = pts[a]
        bx, by = pts[b]
        dx, dy = bx - ax, by - ay
        L = math.hypot(dx, dy)
        best, bi = -1.0, -1
        for k in range(a + 1, b):
            px, py = pts[k]
            d = abs(dy * (px - ax) - dx * (py - ay)) / L if L > 0 else math.hypot(px - ax, py - ay)
            if d > best:
                best, bi = d, k
        if bi > 0 and best > tol:
            keep[bi] = True
            stack.append((a, bi))
            stack.append((bi, b))
    return [p for p, k in zip(pts, keep) if k]


def smooth_input(points, window=2):
    """Suavizado ligero de la entrada (media móvil) para quitar el temblor del lápiz."""
    n = len(points)
    if n < 5:
        return list(points)
    out = []
    for i in range(n):
        if i == 0 or i == n - 1:
            out.append(points[i])
            continue
        a, b = max(0, i - window), min(n, i + window + 1)
        xs = [p[0] for p in points[a:b]]
        ys = [p[1] for p in points[a:b]]
        out.append((sum(xs) / len(xs), sum(ys) / len(ys)))
    return out
