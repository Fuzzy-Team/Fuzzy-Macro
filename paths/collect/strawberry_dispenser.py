
self.keyboard.press(".")
self.keyboard.slowPress("e")
time.sleep(0.12)
self.keyboard.keyDown("w")
self.keyboard.slowPress("space")
self.keyboard.slowPress("space")
time.sleep(3.4)  # a bit early: the macro steps forward to the prompt, but flying past it ends in a corner
self.keyboard.slowPress(".")
time.sleep(0.1)
self.keyboard.keyUp("w")
self.keyboard.slowPress("space")
time.sleep(0.5)
self.keyboard.walk("d",1)




    
