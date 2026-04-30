#!/usr/bin/env python3
"""
gen_memdiagram.py — Generate draw.io memory map diagram from YAML schema.

Usage:
    python gen_memdiagram.py <schema.yaml> [output.drawio]

If output is omitted, writes to stdout.
"""

import math
import sys
from typing import List, Dict, Optional

# ── Layout constants ──────────────────────────────────────────────────────────
RECT_X  = 120   # memory rect left edge within group
RECT_W  = 120   # memory rect width
GROUP_W = 360   # total group width  (label | rect | label)
LABEL_W = RECT_X  # left / right label width

LOG_K   = 5     # block height = max(MIN_H, round(LOG_K * log2(size_bytes)))
MIN_H   = 40    # minimum block height, px

SEP_H      = 25  # separator row height
HEADER_H   = 30  # bus-name header height
ADDR_H     = 14  # address text cell height
ADDR_LINE_W = 78 # dashed line width = address text width (12 chars × ~6.5 px, Courier New 9px)
BLOCK_GAP  = 20  # vertical gap between adjacent memory blocks (fits address labels)

CANVAS_X = 50
CANVAS_Y = 50

# ── Colours ───────────────────────────────────────────────────────────────────
def _color(name: str) -> str:
    n = name.upper()
    if 'ROM'    in n: return '#ffe6cc'   # warm orange
    if 'CACHE'  in n: return '#e1d5e7'   # purple
    if 'RTC'    in n: return '#d5e8d4'   # green
    return '#dae8fc'                      # blue  (SRAM, FLASH, …)

# ── Utilities ─────────────────────────────────────────────────────────────────
_id_n = [2]

def _nid() -> str:
    _id_n[0] += 1
    return f'm{_id_n[0]}'

def _xe(s: str) -> str:
    """XML-escape a plain string."""
    return (s.replace('&', '&amp;')
              .replace('<', '&lt;')
              .replace('>', '&gt;')
              .replace('"', '&quot;'))

def parse_size(s: str) -> int:
    s = s.strip()
    mult = {'k': 1024, 'K': 1024, 'm': 1 << 20, 'M': 1 << 20,
            'g': 1 << 30, 'G': 1 << 30}
    if s and s[-1] in mult:
        return int(float(s[:-1]) * mult[s[-1]])
    return int(s, 0)

def fmt_size(n: int) -> str:
    if n >= 1 << 20:
        return f'{n >> 20} MB'  if n % (1 << 20) == 0  else f'{n / 2**20:.1f} MB'
    if n >= 1024:
        return f'{n >> 10} kB'  if n % 1024 == 0        else f'{n / 1024:.1f} kB'
    return f'{n} B'

def fmt_addr(a: int) -> str:
    h = f'{a & 0xFFFFFFFF:08X}'
    return f'0x{h[:4]}_{h[4:]}'

def blk_h(size: int) -> int:
    return max(MIN_H, round(LOG_K * math.log2(size)))

# ── Schema parser (handles duplicate YAML keys) ───────────────────────────────
def parse_schema(text: str) -> List[Dict]:
    items: List[Dict] = []
    mem: Optional[Dict] = None
    bus: Optional[Dict] = None

    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip() or line.strip().startswith('#'):
            continue
        ind = len(line) - len(line.lstrip())
        c   = line.strip()

        if ind == 0:
            bus = None
            if c == 'memory:':
                mem = {'type': 'memory', 'buses': []}
                items.append(mem)
            elif c == 'separator:':
                mem = {'type': 'separator'}
                items.append(mem)
        elif ind == 2 and mem is not None:
            if c == 'bus:':
                bus = {}
                mem.setdefault('buses', []).append(bus)
            else:
                k, _, v = c.partition(':')
                mem[k.strip()] = v.strip()
        elif ind == 4 and bus is not None:
            k, _, v = c.partition(':')
            bus[k.strip()] = v.strip()

    return items

# ── draw.io XML helpers ───────────────────────────────────────────────────────
_DASH = 'endArrow=none;dashed=1;html=1;rounded=0;'
_ADDR = ('text;html=1;fontFamily=Courier New;fontStyle=3;fontSize=9;'
         'labelBackgroundColor=#E6E6E6;')

def _vertex(id_: str, parent: str, style: str,
            x: int, y: int, w: int, h: int, value: str = '') -> str:
    conn = ' connectable="0"' if 'group' in style else ''
    return (f'<mxCell id="{id_}" value="{value}" style="{style}"'
            f' vertex="1"{conn} parent="{parent}">'
            f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry" />'
            f'</mxCell>')

def _dash_line(parent: str, x1: int, y1: int, x2: int, y2: int) -> str:
    eid = _nid()
    return (f'<mxCell id="{eid}" value="" style="{_DASH}" edge="1" parent="{parent}">'
            f'<mxGeometry relative="1" as="geometry">'
            f'<mxPoint x="{x1}" y="{y1}" as="sourcePoint" />'
            f'<mxPoint x="{x2}" y="{y2}" as="targetPoint" />'
            f'</mxGeometry></mxCell>')

def _addr_label(parent: str, text: str,
                x: int, y: int, w: int, align: str) -> str:
    style = _ADDR + f'align={align};verticalAlign=bottom;'
    return _vertex(_nid(), parent, style, x, y, w, ADDR_H, value=_xe(text))

# ── Main generator ────────────────────────────────────────────────────────────
def generate(items: List[Dict]) -> str:
    _id_n[0] = 2  # reset so output is deterministic

    cells = ['<mxCell id="0" />', '<mxCell id="1" parent="0" />']

    # Total diagram height
    total_h = HEADER_H
    for item in items:
        if item['type'] == 'memory':
            total_h += blk_h(parse_size(item.get('size', '4k'))) + BLOCK_GAP
        else:
            total_h += SEP_H

    # Main group
    gid = _nid()
    cells.append(_vertex(gid, '1', 'group',
                         CANVAS_X, CANVAS_Y, GROUP_W, total_h))

    # Bus header: two labels left/right
    bus_style = ('text;fontStyle=3;align=%s;fontSize=14;textShadow=1;'
                 'labelBackgroundColor=none;whiteSpace=wrap;')
    cells.append(_vertex(_nid(), gid, bus_style % 'left',
                         4, 0, LABEL_W, HEADER_H, value='IBUS'))
    cells.append(_vertex(_nid(), gid, bus_style % 'right',
                         RECT_X + RECT_W, 0, LABEL_W, HEADER_H, value='DBUS'))

    y = HEADER_H

    for item in items:
        if item['type'] == 'separator':
            sep_val = f'── {_xe(item.get("name", ""))} ──'
            cells.append(_vertex(_nid(), gid,
                                 'text;align=center;fontStyle=1;fontSize=10;',
                                 0, y, GROUP_W, SEP_H, value=sep_val))
            y += SEP_H
            continue

        name  = item.get('name', 'MEM')
        size  = parse_size(item.get('size', '4k'))
        h     = blk_h(size)
        buses = item.get('buses', [])
        clr   = _color(name)

        # Memory group
        mgid = _nid()
        cells.append(_vertex(mgid, gid, 'group', 0, y, GROUP_W, h))

        # Memory rectangle (HTML label: name + size)
        rect_style = (f'rounded=0;whiteSpace=wrap;html=1;'
                      f'fillColor={clr};strokeColor=#000000;strokeWidth=2;')
        lbl = f'{_xe(name)}&lt;br&gt;({_xe(fmt_size(size))})'
        cells.append(_vertex(_nid(), mgid, rect_style,
                             RECT_X, 0, RECT_W, h, value=lbl))

        # Address markers for each bus mapping
        for bus in buses:
            start    = int(bus.get('start', '0x0'), 16)
            end      = start + size - 1
            side     = bus.get('display', 'left')
            rev      = bus.get('reversed', '').strip().lower() == 'true'
            sa, ea   = fmt_addr(start), fmt_addr(end)
            # reversed bus: start address is at the bottom, end at the top
            top_lbl  = ea if rev else sa
            bot_lbl  = sa if rev else ea

            if side == 'left':
                lx = RECT_X - ADDR_LINE_W
                cells.append(_dash_line(mgid, lx,  0, RECT_X, 0))
                cells.append(_dash_line(mgid, lx,  h, RECT_X, h))
                cells.append(_addr_label(mgid, top_lbl, lx,    -ADDR_H, ADDR_LINE_W, 'left'))
                cells.append(_addr_label(mgid, bot_lbl, lx, h-ADDR_H, ADDR_LINE_W, 'left'))
            else:
                rx = RECT_X + RECT_W
                cells.append(_dash_line(mgid, rx,  0, rx + ADDR_LINE_W, 0))
                cells.append(_dash_line(mgid, rx,  h, rx + ADDR_LINE_W, h))
                cells.append(_addr_label(mgid, top_lbl, rx,    -ADDR_H, ADDR_LINE_W, 'left'))
                cells.append(_addr_label(mgid, bot_lbl, rx, h-ADDR_H, ADDR_LINE_W, 'left'))

        y += h + BLOCK_GAP

    body = '\n    '.join(cells)
    return (
        '<mxfile host="gen_memdiagram.py" version="1.0">\n'
        '  <diagram name="Memory Map">\n'
        '    <mxGraphModel dx="1118" dy="768" grid="1" gridSize="10" guides="1"\n'
        '      tooltips="1" connect="1" arrows="1" fold="1" page="1" pageScale="1"\n'
        '      pageWidth="850" pageHeight="1100" math="0" shadow="0">\n'
        '      <root>\n'
        f'    {body}\n'
        '      </root>\n'
        '    </mxGraphModel>\n'
        '  </diagram>\n'
        '</mxfile>\n'
    )

# ── CLI ───────────────────────────────────────────────────────────────────────
def main() -> None:
    if len(sys.argv) < 2:
        print(f'Usage: {sys.argv[0]} <schema.yaml> [output.drawio]', file=sys.stderr)
        sys.exit(1)

    with open(sys.argv[1]) as f:
        schema = f.read()

    items = parse_schema(schema)
    xml   = generate(items)

    if len(sys.argv) >= 3:
        with open(sys.argv[2], 'w') as f:
            f.write(xml)
        print(f'Written → {sys.argv[2]}', file=sys.stderr)
    else:
        sys.stdout.write(xml)

if __name__ == '__main__':
    main()
