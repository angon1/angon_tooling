"""Trivial worker: totals the value of a list of items. No contract with the api."""


def total(items):
    return round(sum(i["price"] for i in items), 2)
