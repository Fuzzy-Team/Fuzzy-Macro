self.keyboard.slowPress(".")
self.keyboard.slowPress(".")
# a fast character flies further: the later glider that slower ones need takes it past Polar Bear
fast = self.keyboard.currentSpeed() > 58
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
self.keyboard.walk("w",3)
if fast:
    self.keyboard.walk("a",1)
else:
    # a long glide ends right of Polar Bear, against the steps: go around them
    self.keyboard.walk("a",1.5)
    self.keyboard.walk("w",1.5)
    self.keyboard.walk("a",0.5)
self.keyboard.walk("d",0.3)
self.keyboard.walk("s",0.3)
