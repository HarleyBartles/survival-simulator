import random


def snapshot(rng: random.Random) -> list:
    version, internal, gaussian = rng.getstate()
    return [version, list(internal), gaussian]


def restore(state: list) -> random.Random:
    rng = random.Random()
    rng.setstate((state[0], tuple(state[1]), state[2]))
    return rng
