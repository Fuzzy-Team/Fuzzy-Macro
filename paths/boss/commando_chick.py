# Starts at the cannon, before it fires. Ends on the edge of the hideout's last stair.
# The vines in front of the hideout must already be cut by hand (they never regrow).

# fly to the Wealth Clock
self.runPath("collect/wealth_clock")

# Times below were walked at 29.7 movespeed.
# walk() counts in seconds at 28 movespeed
def walked(seconds):
    return seconds * 29.7 / 28

# hold forward, jumping partway through. Both times stretch for a slower character so the
# jump starts and ends at the same spots.
def jump(hold, delay, keyboard=self.keyboard, scale=29.7 / ws):
    keyboard.keyDown("w", False)
    try:
        sleep(delay * scale)
        keyboard.press("space", 0.12)
        sleep(max(0, (hold - delay) * scale - 0.12))
    finally:
        keyboard.keyUp("w", False)

# off the ledge corner into the blue wall, which lines the character up
self.keyboard.press(".")
self.keyboard.walk("w", walked(2.78))

# face the stairs and walk up to the lava gap
self.keyboard.press(".")
self.keyboard.press(".")
sleep(0.5)
self.keyboard.walk("w", walked(0.88))
sleep(0.35)
self.keyboard.walk("w", walked(0.17))
sleep(0.3)
self.keyboard.walk("w", walked(0.08))
sleep(0.85)

# up the stairs
jump(0.38, 0.08)
sleep(1.05)
jump(0.81, 0.23)
sleep(0.15)
self.keyboard.walk("w", walked(0.15))
sleep(0.3)
jump(0.45, 0.09)
sleep(0.3)
self.keyboard.walk("w", walked(0.15))
sleep(0.3)
jump(0.65, 0.09)
sleep(0.35)
jump(1.0, 0.26)
sleep(0.75)

# step into the hideout, back out, and settle on the edge of the last stair
self.keyboard.walk("w", 5 / 7)
sleep(0.05)
self.keyboard.walk("s", 5 / 7)
sleep(4)
self.keyboard.press("space")
self.keyboard.walk("s", 0.5 / 7)
sleep(1.5)
