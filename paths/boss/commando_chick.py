# Starts at the cannon, before it fires. Ends on the edge of the hideout's last stair.
# The vines in front of the hideout must already be cut by hand (they never regrow).
# A tile is 4 studs, so n tiles take n / 7 seconds at the base speed of 28.
def tiles(n):
    return n / 7

# fly: forward-left the whole way, a second jump in the air, then left only, then turn left twice
self.keyboard.slowPress("e")
sleep(0.4)
self.keyboard.keyDown("a")
try:
    self.keyboard.keyDown("w")
    try:
        sleep(1.05)
        self.keyboard.slowPress("space")
        self.keyboard.slowPress("space")
        sleep(5.85)
    finally:
        self.keyboard.keyUp("w")
    sleep(0.75)
    self.keyboard.slowPress("space")
    self.keyboard.press(",")
    self.keyboard.press(",")
    sleep(1.5)
finally:
    self.keyboard.keyUp("a")
self.keyboard.walk("s", tiles(4))
self.keyboard.walk("a", tiles(4.5))

# lined up with the stairs
self.keyboard.walk("a", tiles(10))
sleep(0.05)
self.keyboard.walk("d", tiles(6))
sleep(0.05)
self.keyboard.walk("a", tiles(2))
sleep(0.05)
self.keyboard.walk("w", tiles(7))
sleep(0.75)

# up the stairs, one jump per flight. Below 34 movespeed each flight is a tile longer.
firstFlight = 5.5 if ws < 34 else 4.5
flight = 6 if ws < 34 else 5
self.keyboard.press("space")
self.keyboard.walk("w", tiles(firstFlight))
sleep(0.75)
for _ in range(3):
    self.keyboard.press("space")
    self.keyboard.walk("w", tiles(flight))
    sleep(0.75)
self.keyboard.walk("w", tiles(1))
self.keyboard.press("space")
self.keyboard.walk("w", tiles(6))
sleep(0.75)

# step into the hideout, back out, and settle on the edge of the last stair
self.keyboard.walk("w", tiles(5))
sleep(0.05)
self.keyboard.walk("s", tiles(9))
sleep(4)
self.keyboard.press("space")
self.keyboard.walk("s", tiles(0.5))
sleep(1.5)
