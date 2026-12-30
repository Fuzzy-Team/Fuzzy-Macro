# The ticket dispenser is a few steps to the right of the free one.
self.runPath("collect/robo_pass_dispenser")
for _ in range(14):
    if is_stopped() or "ticket" in (self.getTextBesideE() or ""):
        break
    self.keyboard.tileWalk("d", 0.75)
