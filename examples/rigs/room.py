"""A part of our own: a room that cools down by itself and warms up with the heater."""

from superinstance.rig import Part


class Room(Part):
    inputs = ()
    optional = ("heat",)
    outputs = ("temp_C",)
    settings = {"outside": 8.0, "start_at": 15.0, "heater": 0.6, "leak": 0.02}
    always = True

    def start(self):
        self._temp, self._then, self._heat = self.start_at, self.now, 0.0

    def step(self, heat=0.0):
        passed, self._then = self.now - self._then, self.now
        self._temp += passed * (self.heater * heat - self.leak * (self._temp - self.outside))
        return {"temp_C": self._temp}
