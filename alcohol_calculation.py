
import numpy as np

rho_etoh = 0.789
FOOD = {"empty": (6.0, 1.0), "snack": (3.0, 0.9), "meal": (1.5, 0.78)}   # (ka [1/h], F)
DURATIONS = {"beer": 20/60, "wine": 30/60, "shot": 1/60} #h

class Drink():
    def __init__(self, drink_type, volume, alcohol_percent, start_time):
        if drink_type not in DURATIONS:
            raise ValueError(f"Unknown drink type: {drink_type}")
        self.drink_type = drink_type
        self.volume = volume
        self.abv_fraction = alcohol_percent/100
        self.start_drinking_time = start_time

    @property
    def alcohol_content(self):
        # gives the amount of alcohol in gram
        x = self.volume * self.abv_fraction * rho_etoh
        return x

    @property
    def drinking_duration(self):
        if DURATIONS[self.drink_type] <= 0:
            raise ValueError(f"Drinking duration for {self.drink_type} must be positive")    
        return DURATIONS[self.drink_type]

    def grams_between(self, t, dt):
        end_time = self.start_drinking_time + self.drinking_duration
        rate = self.alcohol_content / self.drinking_duration
        overlap_start = max(t, self.start_drinking_time)
        overlap_end = min(t + dt, end_time)
        if overlap_start < overlap_end:
            return rate * (overlap_end - overlap_start)
        else:
            return 0

class Person():
    def __init__(self, age, sex, height, weight, food_in_stomach):
        self.age = age
        if sex not in ["male", "female"]:
            raise ValueError("Sex must be 'male' or 'female'")
        self.sex = sex
        self.height = height
        self.weight = weight
        self.food_in_stomach = food_in_stomach

    @property
    def tbw(self):
        if self.sex == "male":
            x = 2.447-0.09516*self.age+0.1074*self.height+0.3362*self.weight
        else:
            x = -2.097+0.1069*self.height+0.2466*self.weight
        return x
    
    @property
    def r(self):
        r = self.tbw / (0.8 * self.weight)
        return min(0.85, max(0.45, r))

    @property
    def ka(self):
        return FOOD[self.food_in_stomach][0]

    @property
    def F(self):
        return FOOD[self.food_in_stomach][1]



def simulate(person, drinks, beta=0.15, t_start=None, dt=1/60):
    if t_start is None:
        t_start = min(d.start_drinking_time for d in drinks) - 0.5
    t_end=t_start + 24
    F, W, r, ka = person.F, person.weight, person.r, person.ka
    S, B = 0.0, 0.0                       # g
    times, bac = [], []

    for t in np.arange(t_start, t_end, dt):
        S += F*sum(drink.grams_between(t, dt) for drink in drinks)  #drink enters the stomach
        absorbed = S*(1 - np.exp(-ka*dt)) #empting rate of stomach into blood
        S -= absorbed
        B += absorbed
        eliminated = min(B,beta*r*W*dt) #elimination by liver
        B -= eliminated
        times.append(t)
        bac.append(B/(W*r))                   

    return np.array(times), np.array(bac)

if __name__ == "__main__":
    import matplotlib
    matplotlib.use("Agg")          # must come before importing pyplot
    import matplotlib.pyplot as plt
    # your tests and plotting here
    one_drink = Drink("beer", 500, 4.9, 0)
    second_drink = Drink("wine", 150, 12, 0)
    drinks = [one_drink, second_drink]
    print(one_drink.abv_fraction)
    print(one_drink.alcohol_content)
    print(one_drink.drinking_duration)
    female_me = Person(23, "female", 164, 63, "empty")
    print(female_me.tbw)
    print(female_me.r)
    print(female_me.F)
    print(female_me.ka)

    me = Person(23, "female", 164, 63, "empty")
    beer = Drink("beer", 500, 4.9, 0.0)
    t, c = simulate(me, [beer])
    print(c.max(), t[c.argmax()])        # expect ~0.38–0.40 ‰ at ~0.5 h
    print(t[(t > 1) & (c < 0.001)][0])   # expect ~3.5–3.7 h


    beer = Drink("beer", 500, 4.9, 21.0)
    dt = 0.5
    total = sum(beer.grams_between(t, dt) for t in np.arange(20, 26, dt))
    print(total)  

    plt.plot(t, c)
    plt.xlabel("time [h]")
    plt.ylabel("BAC [‰]")
    plt.savefig("bac.png", dpi=150)