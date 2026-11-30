"""Price steps of KRX stocks. A limit price off the step is refused by the exchange."""

# (below this price, step). Since January 2023 KOSPI and KOSDAQ share one table.
STEPS = ((2_000, 1), (5_000, 5), (20_000, 10), (50_000, 50), (200_000, 100), (500_000, 500))


def tick(price: float) -> int:
    for limit, step in STEPS:
        if price < limit:
            return step
    return 1_000


def floor_price(price: float) -> int:
    """The highest valid price not above `price`. For a buy limit: never pay more than intended."""
    step = tick(price)
    return int(price // step * step)


def ceil_price(price: float) -> int:
    """The lowest valid price not below `price`."""
    low = floor_price(price)
    return low if low >= price else low + tick(low)
