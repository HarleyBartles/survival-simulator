"""Deterministic, no-provider policies for bounded clock comparisons."""


def calm_hotel_choice(request):
    """Choose an offered time-advancing option using stable person-ID preferences.

    People continue an interrupted activity when offered. Otherwise, a person's
    numeric ID rotates their preference among meal, drink and leisure offerings;
    the script chooses only from options the engine currently provides. When no
    offering is available, it prefers purposeful waiting, then downtime.
    """
    options = request['options']
    option_ids = {option['id'] for option in options}
    if 'continue' in option_ids:
        return 'continue'

    try:
        person_number = int(request['person_id'].rsplit('_', 1)[-1])
    except (AttributeError, ValueError):
        person_number = 0
    preferred_offerings = (
        ('restaurant_meal', 'restaurant_drink', 'lounge_drink'),
        ('restaurant_drink', 'lounge_drink', 'restaurant_meal'),
        ('lounge_television', 'lounge_games', 'reading'),
    )[person_number % 3]
    for offering in preferred_offerings:
        match = next((option for option in options
                      if (option.get('offering_id') == offering
                          or offering == 'reading' and option.get('offering_id', '').endswith('_reading'))
                      and option.get('kind') in ('offering_use', 'offering_travel')),
                     None)
        if match:
            return match['id']

    for kind in ('wait', 'offering_use', 'offering_travel', 'recreation',
                 'work_task_resume', 'work_task_claim', 'work_task_defer'):
        match = next((option for option in options if option.get('kind') == kind), None)
        if match:
            return match['id']
    for option_id in ('abandon', 'complete', 'hide'):
        if option_id in option_ids:
            return option_id
    return options[0]['id']
