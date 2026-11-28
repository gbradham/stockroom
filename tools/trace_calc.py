#!/usr/bin/env python3
"""trace-calc: PCB trace width for a current, or the current a width can carry (IPC-2221), plus its
resistance, voltage drop and heat over a length, and how many vias a current needs.

    trace-calc 3A                          width for 3 A, 1 oz outer layer, 10 C rise
    trace-calc 17A --oz 2 --rise 20 --length 60mm
    trace-calc --width 2.5mm --oz 2        current a 2.5 mm, 2 oz outer track carries
    trace-calc 12A --inner                 inner layer (half the outer k)
    trace-calc 5A --vias                   also vias: count of 0.3 mm (and other) drills for 5 A

IPC-2221 is conservative for wide traces and pours and ignores nearby copper and planes, so treat the
result as a floor to check against IPC-2152 (or a thermal camera on the first board), not as a precise
number. It is the same formula KiCad's PCB Calculator uses.

Plain Python 3.6+, no packages.
"""
import argparse
import math
import re
import sys

MIL = 0.0254            # mm
OZ_UM = 34.79           # 1 oz/ft^2 of copper is 34.79 um (1.37 mil)
RHO_20C = 1.72e-8       # ohm m, copper at 20 C
ALPHA = 0.00393         # per C
K_OUTER, K_INNER = 0.048, 0.024
VIA_PLATING_UM = 25.0   # typical barrel plating (IPC class 2: 20 um min average)


def area_mil2(current, rise, inner=False):
    """Cross-section (mil^2) for `current` amps at `rise` C: I = k dT^0.44 A^0.725."""
    k = K_INNER if inner else K_OUTER
    return (current / (k * rise ** 0.44)) ** (1 / 0.725)


def current_for_area(area, rise, inner=False):
    k = K_INNER if inner else K_OUTER
    return k * rise ** 0.44 * area ** 0.725


def thickness_mil(oz):
    return oz * OZ_UM / 1000.0 / MIL


def width_mm(current, oz=1.0, rise=10.0, inner=False):
    return area_mil2(current, rise, inner) / thickness_mil(oz) * MIL


def current_a(width, oz=1.0, rise=10.0, inner=False):
    return current_for_area(width / MIL * thickness_mil(oz), rise, inner)


def resistance_ohm(width, length, oz=1.0, temp_c=20.0):
    """DC resistance of a track `width` x `length` mm at `temp_c`."""
    area_m2 = (width / 1000.0) * (oz * OZ_UM * 1e-6)
    return RHO_20C * (1 + ALPHA * (temp_c - 20.0)) * (length / 1000.0) / area_m2


def via_current_a(drill, rise=10.0, plating_um=VIA_PLATING_UM):
    """One via's current, treating the plated barrel as an inner-layer conductor (a common, conservative
    approximation): barrel cross-section = pi * (drill + plating) * plating."""
    t = plating_um / 1000.0
    area_mm2 = math.pi * (drill + t) * t
    return current_for_area(area_mm2 / MIL ** 2, rise, inner=True)


def parse_len(s):
    """'2.5mm', '100mil', '0.1in' or a bare number of mm."""
    m = re.fullmatch(r"\s*([0-9.]+)\s*(mm|mil|in|cm)?\s*", s)
    if not m:
        raise argparse.ArgumentTypeError("not a length: %r" % s)
    v = float(m.group(1))
    return v * {"mm": 1, None: 1, "cm": 10, "mil": MIL, "in": 25.4}[m.group(2)]


def parse_amps(s):
    m = re.fullmatch(r"\s*([0-9.]+)\s*(a|ma)?\s*", s, re.I)
    if not m:
        raise argparse.ArgumentTypeError("not a current: %r" % s)
    return float(m.group(1)) / (1000 if (m.group(2) or "").lower() == "ma" else 1)


def report(a):
    layer = "inner" if a.inner else "outer"
    lines = []
    if a.current is not None:
        w = width_mm(a.current, a.oz, a.rise, a.inner)
        lines.append("%.2f A, %g oz %s layer, %g C rise:  min width %.2f mm (%.0f mil)"
                     % (a.current, a.oz, layer, a.rise, w, w / MIL))
        cur, width = a.current, w
    else:
        cur = current_a(a.width, a.oz, a.rise, a.inner)
        lines.append("%.2f mm (%.0f mil), %g oz %s layer, %g C rise:  carries %.2f A"
                     % (a.width, a.width / MIL, a.oz, layer, a.rise, cur))
        width = a.width
    if a.length:
        temp = a.ambient + a.rise
        r = resistance_ohm(width, a.length, a.oz, temp)
        lines.append("over %.1f mm at %.0f C:  %.2f mohm, %.0f mV drop, %.2f W"
                     % (a.length, temp, r * 1000, r * cur * 1000, r * cur ** 2))
    if a.vias:
        lines.append("vias (%.0f um plating, %g C rise), for %.2f A:" % (a.plating, a.rise, cur))
        for d in (0.3, 0.4, 0.5, 0.6, 0.8, 1.0):
            per = via_current_a(d, a.rise, a.plating)
            lines.append("  %.1f mm drill: %.2f A each -> %d via(s)" % (d, per, max(1, math.ceil(cur / per))))
    lines.append("(IPC-2221; a floor, not a guarantee: see trace-calc --help)")
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(prog="trace-calc", description=__doc__.split("\n\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog="\n\n".join(__doc__.split("\n\n")[1:]))
    p.add_argument("current", nargs="?", type=parse_amps, help="current, e.g. 3A or 500mA")
    p.add_argument("--width", type=parse_len, help="track width (mm, or with mil/in) to rate instead")
    p.add_argument("--oz", type=float, default=1.0, help="copper weight, oz/ft^2 (default 1)")
    p.add_argument("--rise", type=float, default=10.0, help="allowed temperature rise, C (default 10)")
    p.add_argument("--ambient", type=float, default=25.0, help="ambient, C, for resistance (default 25)")
    p.add_argument("--inner", action="store_true", help="inner layer")
    p.add_argument("--length", type=parse_len, help="track length, for resistance, drop and heat")
    p.add_argument("--vias", action="store_true", help="also size vias for the current")
    p.add_argument("--plating", type=float, default=VIA_PLATING_UM, help="via plating, um (default 25)")
    a = p.parse_args(argv)
    if (a.current is None) == (a.width is None):
        p.error("give a current (e.g. 3A) or --width, not both")
    print(report(a))
    return 0


if __name__ == "__main__":
    sys.exit(main())
