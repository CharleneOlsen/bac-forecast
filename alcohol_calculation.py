"""Blood-alcohol model: two compartments (stomach S -> body B), first-order
absorption, zero-order liver elimination, Watson/Widmark distribution volume.
Units: time in hours, alcohol in grams, BAC in permille (g/kg)."""

import numpy as np

RHO_ETOH = 0.789          # g/ml
KCAL_PER_G_ETOH = 7.0     # kcal per gram of ethanol

# (ka [1/h], F [-]) - absorption rate and bioavailability by stomach content
FOOD = {"empty": (6.0, 1.0), "snack": (3.0, 0.9), "meal": (1.5, 0.78)}

# default drinking duration per type [h]
DURATIONS = {
    "beer": 20 / 60,
    "cider": 20 / 60,
    "wine": 30 / 60,
    "cocktail": 30 / 60,
    "shot": 1 / 60,
    "liqueur": 1 / 60,
}

# extra energy from sugars/carbs, kcal per ml of drink (typical values)
CARB_KCAL_PER_ML = {
    "beer": 0.14,      # ~3.5 g carbs / 100 ml
    "cider": 0.20,     # ~5 g sugar / 100 ml
    "wine": 0.12,      # residual sugar + glycerol
    "cocktail": 0.40,  # juice, syrup, mixers
    "shot": 0.0,       # vodka, gin, rum, whisky, slivovice: ~no sugar
    "liqueur": 0.40,   # Becherovka & co: ~10 g sugar / 100 ml
}


class Drink:
    def __init__(self, drink_type, volume, alcohol_percent, start_time,
                 duration=None, name=None, congeners=False):
        if drink_type not in DURATIONS:
            raise ValueError(f"Unknown drink type: {drink_type}")
        if duration is None:
            duration = DURATIONS[drink_type]
        elif duration <= 0:
            raise ValueError("Drinking duration must be positive")
        self.drink_type = drink_type
        self.volume = volume                       # ml
        self.abv_fraction = alcohol_percent / 100  # -
        self.start_drinking_time = start_time      # h
        self.duration = duration                   # h
        self.name = name if name is not None else drink_type
        self.congeners = congeners                 # dark drink: red wine, whisky, rum, fruit brandy

    @property
    def drinking_duration(self):
        return self.duration

    @property
    def alcohol_content(self):
        """grams of pure ethanol"""
        return self.volume * self.abv_fraction * RHO_ETOH

    @property
    def standard_drinks(self):
        """European standard drink = 10 g ethanol"""
        return self.alcohol_content / 10

    @property
    def kcal(self):
        return (self.alcohol_content * KCAL_PER_G_ETOH
                + self.volume * CARB_KCAL_PER_ML[self.drink_type])

    def grams_between(self, t, dt):
        """raw grams entering the stomach during [t, t+dt] (exact interval overlap)"""
        end_time = self.start_drinking_time + self.duration
        rate = self.alcohol_content / self.duration
        overlap_start = max(t, self.start_drinking_time)
        overlap_end = min(t + dt, end_time)
        if overlap_start < overlap_end:
            return rate * (overlap_end - overlap_start)
        return 0.0


class Person:
    def __init__(self, age, sex, height, weight, food_in_stomach):
        if sex not in ("male", "female"):
            raise ValueError("Sex must be 'male' or 'female'")
        if food_in_stomach not in FOOD:
            raise ValueError(f"Unknown stomach state: {food_in_stomach}")
        if not 30 <= weight <= 250:
            raise ValueError("Weight should be between 30 and 250 kg")
        if not 120 <= height <= 230:
            raise ValueError("Height should be between 120 and 230 cm")
        self.age = age
        self.sex = sex
        self.height = height
        self.weight = weight
        self.food_in_stomach = food_in_stomach

    @property
    def tbw(self):
        """total body water [L], Watson formula"""
        if self.sex == "male":
            return 2.447 - 0.09516 * self.age + 0.1074 * self.height + 0.3362 * self.weight
        return -2.097 + 0.1069 * self.height + 0.2466 * self.weight

    @property
    def r(self):
        """Widmark factor, clamped to a physiological range"""
        r = self.tbw / (0.8 * self.weight)
        return min(0.85, max(0.45, r))

    @property
    def ka(self):
        return FOOD[self.food_in_stomach][0]

    @property
    def F(self):
        return FOOD[self.food_in_stomach][1]


def simulate(person, drinks, beta=0.15, t_start=None, hours=24, dt=1 / 60):
    """Returns (times [h], BAC [permille]) on a grid of step dt."""
    if not drinks:
        raise ValueError("No drinks to simulate")
    if t_start is None:
        t_start = min(d.start_drinking_time for d in drinks) - 0.5
    F, W, r, ka = person.F, person.weight, person.r, person.ka
    absorb_frac = 1 - np.exp(-ka * dt)   # same every step, compute once
    elim_max = beta * r * W * dt          # g per step
    S, B = 0.0, 0.0
    times = np.arange(t_start, t_start + hours, dt)
    bac = np.empty_like(times)

    for i, t in enumerate(times):
        S += F * sum(d.grams_between(t, dt) for d in drinks)
        absorbed = S * absorb_frac
        S -= absorbed
        B += absorbed
        B -= min(B, elim_max)
        bac[i] = B / (W * r)

    return times, bac


def clear_time(t, c, threshold=0.001):
    """Time when BAC last drops below threshold (None if never within the window).
    Robust to several separate peaks: looks at the LAST moment above threshold."""
    above = np.nonzero(c >= threshold)[0]
    if len(above) == 0:
        return None
    last = above[-1]
    return t[last + 1] if last + 1 < len(t) else None


if __name__ == "__main__":
    me = Person(23, "female", 164, 63, "empty")
    beer = Drink("beer", 500, 4.9, 0.0)
    t, c = simulate(me, [beer])
    print(f"r = {me.r:.3f}")
    print(f"beer: {beer.alcohol_content:.1f} g, {beer.kcal:.0f} kcal")
    print(f"peak {c.max():.3f} at {t[c.argmax()]:.2f} h")      # ~0.37 at ~0.67 h
    print(f"clear at {clear_time(t, c):.2f} h")                 # ~3.3 h

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.plot(t, c)
    plt.xlabel("time [h]")
    plt.ylabel("BAC [‰]")
    plt.savefig("bac.png", dpi=150)
