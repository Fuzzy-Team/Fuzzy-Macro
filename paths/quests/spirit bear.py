# Fly toward Pepper and follow its route up past the Coconut palm.
self.keyboard.press(".")
self.keyboard.slowPress("e")
sleep(0.12)
self.keyboard.keyDown("w")
self.keyboard.slowPress("space")
self.keyboard.slowPress("space")
sleep(4.2)
self.keyboard.slowPress(",")
sleep(1.5)
self.keyboard.keyUp("w")
self.keyboard.slowPress("space")
sleep(0.5)
self.keyboard.walk("d",2.5)
self.keyboard.walk("w",0.6)
for _ in range(3):
    self.keyboard.keyDown("w")
    self.keyboard.slowPress('space')
    sleep(0.2)
    self.keyboard.keyUp("w")
self.keyboard.walk('w',2)
self.keyboard.keyDown("w")
self.keyboard.slowPress('space')
sleep(0.2)
self.keyboard.keyUp("w")
sleep(0.5)
# Spirit Bear's white disk is on the ledge to the right of the palm: hop right onto the ledge
# in haste-compensated steps so high movespeed (Haste/Oil/Bear Morph) cannot vault past the disk.
for _ in range(24):
    if is_stopped() or self.isBesideE(["talk", "spirit"]) or is_stopped():
        break
    self.keyboard.press("space", 0.08)
    self.keyboard.tileWalk("d", 1.5)
    # His prompt can take a second to slide in after landing, and checking sooner hops past him.
    sleep(1.2)
