self.keyboard.slowPress(".")
self.keyboard.slowPress(".")
self.keyboard.slowPress("e")
sleep(0.08)
self.keyboard.keyDown("w")
sleep(0.73)
self.keyboard.slowPress("space")
self.keyboard.slowPress("space")
sleep(0.7)
self.keyboard.slowPress("space")
# drop straight down: a fast player who keeps moving lands on the ledge or past it, in Strawberry Field
self.keyboard.keyUp("w")
sleep(1)
self.keyboard.walk("w",3)
self.keyboard.walk("a",1)
self.keyboard.walk("d",0.3)
self.keyboard.walk("s",0.3)

    
