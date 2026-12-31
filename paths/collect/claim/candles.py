time.sleep(2)
# Stay in front of the candles: walking forward after a step right leads past them, into the gap beside the present
self.keyboard.walk('w',0.3)
self.keyboard.walk('a',0.2)
self.keyboard.walk('d',0.4)
