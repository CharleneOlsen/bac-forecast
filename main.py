from pyscript import document, when
from alcohol_calculation import Person, Drink, simulate

@when("click", "#run")
def simulate_button_click(event):
    age = int(document.getElementById("age").value)
    sex = document.getElementById("sex").value
    height = float(document.getElementById("height").value)
    weight = float(document.getElementById("weight").value)
    food_in_stomach = document.getElementById("food_in_stomach").value

    person = Person(age, sex, height, weight, food_in_stomach)

    drink_type = document.getElementById("drink_type").value
    volume = float(document.getElementById("volume").value)
    alcohol_percent = float(document.getElementById("alcohol_percent").value)
    start_time = float(document.getElementById("start_time").value)

    drink = Drink(drink_type, volume, alcohol_percent, start_time)

    time_points, bac_values = simulate(person, [drink])

    i_peak = bac_values.argmax()
    peak = bac_values[i_peak]
    t_peak = time_points[i_peak]

    after_peak = time_points > t_peak
    cleared = time_points[after_peak & (bac_values < 0.001)]

    #display
    result_div = document.getElementById("results")
    if len(cleared) > 0:
        clear_text = f"Back to 0.0 ‰ at {cleared[0]:.2f} h"
    else:
        clear_text = "Not clear within 24 h"
    result_div.innerText = f"Peak: {peak:.2f} ‰ at {t_peak:.2f} h\n{clear_text}"
    
document.getElementById("results").innerText = "Ready, press Simulate"