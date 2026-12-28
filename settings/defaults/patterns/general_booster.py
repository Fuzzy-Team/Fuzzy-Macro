scale = {"xs": 0.5, "s": 0.75, "m": 1.0, "l": 1.25, "xl": 1.5}.get(
    str(sizeword).lower(), 1.0
)
side = max(0.2, 0.18 * scale)
long = max(0.35, 0.18 * scale)

def walk(key, distance):
    self.keyboard.walk(key, distance * 0.22)

def phase():
    for _ in range(max(1, int(width))):
        walk(tcfbkey, long * 5)
        walk(tclrkey, side)
        walk(afcfbkey, long * 5)
        walk(tclrkey, side)
        walk(tcfbkey, long * 5)
        walk(afclrkey, side * 2)
        walk(afcfbkey, long * 5)
        walk(afclrkey, side)

phase()
