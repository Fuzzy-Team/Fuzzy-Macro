self.keyboard.slowPress(".")
self.keyboard.slowPress(".")
# a fast character flies further: the later glider that slower ones need takes it past Polar Bear
fast = self.keyboard.getMoveSpeed() > 58
self.keyboard.slowPress("e")
sleep(0.08)
self.keyboard.keyDown("w")
sleep(0.73 if fast else 0.9)
self.keyboard.slowPress("space")
self.keyboard.slowPress("space")
sleep(0.7)
self.keyboard.slowPress("space")
# drop straight down: a fast player who keeps moving lands on the ledge or past it, in Strawberry Field
self.keyboard.keyUp("w")
sleep(1)
if fast:
    route = [("a", 1)]
else:
    # a long glide ends right of Polar Bear, against the steps: go around them
    route = [("a", 1.5), ("w", 1.5), ("a", 0.5)]
for key, distance in [("w", 3)] + route + [("d", 0.3), ("s", 0.3)]:
    if is_stopped():
        break
    self.keyboard.walk(key, distance)
