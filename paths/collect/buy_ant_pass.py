# The ticket dispenser is a short walk past the free dispenser, along the wall.
self.runPath("collect/ant_pass_dispenser")
self.keyboard.tileWalk("w", 4)
for _ in range(3):
    self.keyboard.tileWalk("a", 0.75)
    self.keyboard.tileWalk("w", 1.25)
