# From where collect() ends at the Blueberry Dispenser, facing east, through the Blue Portal to the Red Cannon, so the next field needs no reset.
# Ends at the cannon prompt facing south, ready for cannon_to_field. result is False when a prompt never showed.
# The portal needs 4 types of blue bees and the cannon 25 bees.
result = False

# north until level with the portal, then east onto it
# collect() may already have stepped this way to find the dispenser's prompt, 5.6 studs at a time
north = 6 - 1.4 * self.collectSteps
self.keyboard.tileWalk("a" if north > 0 else "s", abs(north))
self.keyboard.tileWalk("w", 2)
self.keyboard.tileWalk("a", 1)
for _ in range(5):
    if is_stopped() or self.isBesideE(["portal"]):
        break
    self.keyboard.tileWalk("a", 1)

if not is_stopped() and self.isBesideE(["portal"]):
    self.keyboard.slowPress("e")
    sleep(1.5) # drop from the portal's exit to the roof the cannon stands on
    # the roof is open from the exit to the cannon: north, then east until its prompt shows
    self.keyboard.tileWalk("a", 8.5)
    self.keyboard.tileWalk("w", 8)
    for _ in range(8):
        if is_stopped() or self.isBesideEImage("cannon"):
            break
        self.keyboard.tileWalk("w", 1)
    if not is_stopped() and self.isBesideEImage("cannon"):
        for _ in range(2):
            self.keyboard.press(".")
        result = True
